"""Load CSV files into the raw schema, one transaction per file.

* A file already loaded with the same contents is skipped.
* A file that comes back with new contents replaces its own earlier rows.
* A bad row goes to ops.rejected_rows with its reasons; the good rows still load.
* A file with the wrong header is refused whole, and the other files carry on.
"""

import csv
import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql

from traceline.contracts import CONTRACTS, Contract

log = logging.getLogger("traceline")
FILE_NAME = re.compile(r"^(?P<dataset>[a-z_]+)_\d{4}-\d{2}-\d{2}\.csv$")


class FileRefused(Exception):
    """The file as a whole does not match its contract."""


@dataclass
class IngestResult:
    loaded: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    rows_loaded: int = 0
    rows_rejected: int = 0


def ingest_folder(conn: psycopg.Connection, folder: Path) -> IngestResult:
    result = IngestResult()
    by_dataset: dict[str, list[Path]] = {name: [] for name in CONTRACTS}
    for path in sorted(folder.glob("*.csv")):
        match = FILE_NAME.match(path.name)
        if match and match["dataset"] in by_dataset:
            by_dataset[match["dataset"]].append(path)
        else:
            result.failed[path.name] = "file name does not match <dataset>_<YYYY-MM-DD>.csv"

    for dataset, paths in by_dataset.items():
        for path in paths:
            try:
                counts = ingest_file(conn, path, CONTRACTS[dataset])
            except (FileRefused, UnicodeDecodeError, csv.Error) as error:
                log.error("refused %s: %s", path.name, error)
                result.failed[path.name] = str(error)
                continue
            if counts is None:
                result.skipped.append(path.name)
            else:
                result.loaded.append(path.name)
                result.rows_loaded += counts[0]
                result.rows_rejected += counts[1]
    return result


def ingest_file(
    conn: psycopg.Connection, path: Path, contract: Contract
) -> tuple[int, int] | None:
    """Return (rows loaded, rows rejected), or None if there was nothing new to do."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with conn.transaction():
        if _is_current(conn, path.name, digest):
            return None
        _copy_to_stage(conn, path, contract)
        _check_rows(conn, path.name, contract)
        return _publish(conn, path.name, digest, contract)


def _is_current(conn: psycopg.Connection, name: str, digest: str) -> bool:
    """Same contents as last time, and no parked row whose missing unit has since arrived."""
    row = conn.execute(
        """
        select f.sha256 = %(digest)s and not exists (
            select 1
            from ops.rejected_rows r
            join raw.units u on u.serial_number = r.payload ->> 'serial_number'
            where r.source_file = f.source_file and 'unknown_serial' = any (r.reasons)
        )
        from ops.ingested_files f
        where f.source_file = %(name)s
        """,
        {"digest": digest, "name": name},
    ).fetchone()
    return bool(row and row[0])


def _copy_to_stage(conn: psycopg.Connection, path: Path, contract: Contract) -> None:
    """Stage every value as text, so a bad value is a rejected row and not a crash."""
    columns = list(contract.columns)
    conn.execute("drop table if exists stage")
    conn.execute(
        sql.SQL(
            "create temp table stage (row_number int, reasons text[], payload jsonb, {}) "
            "on commit drop"
        ).format(sql.SQL(", ").join(sql.SQL("{} text").format(sql.Identifier(c)) for c in columns))
    )
    copy = sql.SQL("copy stage (row_number, reasons, {}) from stdin").format(
        sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != columns:
            raise FileRefused(f"expected columns {columns}, found {header}")
        with conn.cursor() as cur, cur.copy(copy) as stream:
            for number, values in enumerate((v for v in reader if v), start=1):
                reasons = [] if len(values) == len(columns) else ["wrong_column_count"]
                cells = [v.strip().replace("\x00", "") or None for v in values[: len(columns)]]
                cells += [None] * (len(columns) - len(cells))
                stream.write_row([number, reasons, *cells])
    conn.execute("analyze stage")


def _check_rows(conn: psycopg.Connection, name: str, contract: Contract) -> None:
    # 1. Presence and type. pg_input_is_valid (PostgreSQL 16) tests a cast without raising.
    checks = []
    for column, kind in contract.columns.items():
        checks.append(f"case when s.{column} is null then 'missing_{column}' end")
        if kind == "timestamptz":
            # A time with no UTC offset is ambiguous, so it is refused rather than guessed.
            checks.append(
                f"case when not (pg_input_is_valid(s.{column}, 'timestamptz') and s.{column} ~ "
                rf"'^\d{{4}}-\d\d-\d\d[T ]\d\d:\d\d.*([+-]\d\d:?\d\d|Z)$') "
                f"then 'invalid_{column}' end"
            )
        elif kind != "text":
            checks.append(
                f"case when not pg_input_is_valid(s.{column}, '{kind}') "
                f"then 'invalid_{column}' end"
            )
    fields = ", ".join(f"'{c}', s.{c}" for c in contract.columns)
    conn.execute(
        f"""
        update stage s set
            payload = jsonb_build_object({fields}),
            reasons = case when cardinality(s.reasons) > 0 then s.reasons
                      else array_remove(array[{", ".join(checks)}], null) end
        """
    )

    # 2. Business rules, only for rows that passed step 1.
    if contract.rules:
        rules = ", ".join(
            f"case when {condition} then '{reason}' end"
            for reason, condition in contract.rules.items()
        )
        conn.execute(
            f"update stage s set reasons = array_remove(array[{rules}]::text[], null) "
            "where s.reasons = '{}'"
        )

    # 3. Duplicates: the first good row wins, within this file and against other files.
    for key in contract.keys:
        partition = ", ".join(key)
        same_key = " and ".join(f"t.{c} = s.{c}::{contract.columns[c]}" for c in key)
        conn.execute(
            f"""
            update stage s set reasons = array['duplicate']
            from (
                select row_number, row_number() over (partition by {partition} order by row_number)
                    as copy_number
                from stage where reasons = '{{}}'
            ) d
            where d.row_number = s.row_number and s.reasons = '{{}}' and (
                d.copy_number > 1
                or exists (select 1 from {contract.table} t
                           where {same_key} and t.source_file <> %(name)s)
            )
            """,
            {"name": name},
        )


def _publish(
    conn: psycopg.Connection, name: str, digest: str, contract: Contract
) -> tuple[int, int]:
    conn.execute(f"delete from {contract.table} where source_file = %s", [name])
    conn.execute("delete from ops.rejected_rows where source_file = %s", [name])
    columns = ", ".join(contract.columns)
    casts = ", ".join(f"{c}::{kind}" for c, kind in contract.columns.items())
    loaded = conn.execute(
        f"insert into {contract.table} ({columns}, source_file) "
        f"select {casts}, %s from stage where reasons = '{{}}'",
        [name],
    ).rowcount
    rejected = conn.execute(
        "insert into ops.rejected_rows (source_file, row_number, dataset, reasons, payload) "
        "select %s, row_number, %s, reasons, payload from stage where reasons <> '{}'",
        [name, contract.dataset],
    ).rowcount
    conn.execute(
        """
        insert into ops.ingested_files
            (source_file, dataset, sha256, rows_read, rows_loaded, rows_rejected)
        select %s, %s, %s, count(*), %s, %s from stage
        on conflict (source_file) do update set
            sha256 = excluded.sha256, rows_read = excluded.rows_read,
            rows_loaded = excluded.rows_loaded, rows_rejected = excluded.rows_rejected,
            loaded_at = now()
        """,
        [name, contract.dataset, digest, loaded, rejected],
    )
    return loaded, rejected
