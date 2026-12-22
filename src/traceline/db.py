"""Database settings, taken from the same DB_* variables that the dbt profile reads."""

import csv
import os
from importlib import resources

import psycopg

DEFAULTS = {
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_NAME": "traceline",
    "DB_USER": "traceline",
    "DB_PASSWORD": "traceline",
}


def connect() -> psycopg.Connection:
    s = {key: os.environ.get(key, default) for key, default in DEFAULTS.items()}
    return psycopg.connect(
        host=s["DB_HOST"],
        port=s["DB_PORT"],
        dbname=s["DB_NAME"],
        user=s["DB_USER"],
        password=s["DB_PASSWORD"],
        autocommit=True,
        options="-c timezone=UTC",
    )


def init_schema(conn: psycopg.Connection) -> None:
    """Create the landing tables and refresh reference data. Safe to run repeatedly."""
    package = resources.files("traceline")
    with conn.transaction():
        conn.execute(package.joinpath("schema.sql").read_text())
        for table in ("products", "stations", "tests"):
            text = package.joinpath(f"reference/{table}.csv").read_text()
            rows = list(csv.DictReader(text.splitlines()))
            columns = list(rows[0])
            key, *others = columns
            updates = ", ".join(f"{c} = excluded.{c}" for c in others)
            marks = ", ".join(["%s"] * len(columns))
            with conn.cursor() as cur:
                cur.executemany(
                    f"insert into ref.{table} ({', '.join(columns)}) values ({marks}) "
                    f"on conflict ({key}) do update set {updates}",
                    [[row[c] or None for c in columns] for row in rows],
                )
