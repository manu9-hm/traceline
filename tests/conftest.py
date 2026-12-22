"""Tests run against a real PostgreSQL database, named by TEST_DB_NAME. It is wiped each time."""

import os
from datetime import date

import pytest

os.environ["DB_NAME"] = os.environ.get("TEST_DB_NAME", "traceline_test")

from traceline.db import connect, init_schema  # noqa: E402
from traceline.generate import generate  # noqa: E402
from traceline.pipeline import run  # noqa: E402


def wipe(conn):
    conn.execute("drop schema if exists raw, ref, ops, staging, marts cascade")
    init_schema(conn)


@pytest.fixture
def db():
    """An empty database for one test."""
    with connect() as conn:
        wipe(conn)
        yield conn


@pytest.fixture(scope="module")
def plant(tmp_path_factory):
    """Thirty simulated days taken through the whole pipeline once."""
    folder = tmp_path_factory.mktemp("plant")
    key = generate(folder, date(2026, 10, 1), days=30, units_per_line=100)
    with connect() as conn:
        wipe(conn)
        run(conn, folder, folder / "report.html")
        yield conn, folder, key
