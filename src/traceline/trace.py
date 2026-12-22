"""Recall lookup: which devices contain a given component lot, and what state are they in?"""

import csv
from pathlib import Path

import psycopg


def trace_lot(conn: psycopg.Connection, lot: str, out: Path | None = None) -> dict:
    rows = conn.execute(
        "select serial_number, model, line, production_date, status from marts.fct_unit_components "
        "where lot_number = %s order by serial_number",
        [lot],
    ).fetchall()
    # A recall must not miss a device because its paperwork was bad. So also list devices whose
    # record for this lot was rejected, or whose lot number for the same part is blank.
    unsure = conn.execute(
        """
        select distinct r.payload ->> 'serial_number'
        from ops.rejected_rows r
        where r.dataset = 'component_usage'
          and (r.payload ->> 'lot_number' = %(lot)s
               or (r.payload ->> 'lot_number' is null and r.payload ->> 'component' = (
                   select component from marts.fct_unit_components
                   where lot_number = %(lot)s limit 1)))
          and not exists (
              select 1 from marts.fct_unit_components c
              where c.serial_number = r.payload ->> 'serial_number' and c.lot_number = %(lot)s)
        order by 1
        """,
        {"lot": lot},
    ).fetchall()
    status_counts: dict[str, int] = {}
    for row in rows:
        status_counts[row[4]] = status_counts.get(row[4], 0) + 1
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["serial_number", "model", "line", "production_date", "status"])
            writer.writerows(rows)
    return {
        "lot": lot,
        "devices": len(rows),
        "by_status": status_counts,
        "first_built": min((r[3] for r in rows), default=None),
        "last_built": max((r[3] for r in rows), default=None),
        "unconfirmed": [r[0] for r in unsure if r[0]],
    }
