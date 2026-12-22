"""One run: ingest, build and test the models, write the report. Every run is logged."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from traceline.db import init_schema
from traceline.ingest import IngestResult, ingest_folder
from traceline.report import write_report

log = logging.getLogger("traceline")
DBT_DIR = Path(os.environ.get("TRACELINE_DBT_DIR", "dbt"))
LOCK_KEY = 590_725  # any fixed number; it names the "one run at a time" lock


class PipelineError(Exception):
    pass


def run(conn: psycopg.Connection, folder: Path, report_path: Path) -> IngestResult:
    init_schema(conn)
    if not conn.execute("select pg_try_advisory_lock(%s)", [LOCK_KEY]).fetchone()[0]:
        raise PipelineError("another run is in progress")
    try:
        # We hold the lock, so a run still marked 'running' must have died.
        conn.execute(
            "update ops.pipeline_runs set status = 'failed', finished_at = now(), "
            "error = 'process stopped before finishing' where status = 'running'"
        )
        run_id = conn.execute(
            "insert into ops.pipeline_runs default values returning run_id"
        ).fetchone()[0]
        try:
            result = ingest_folder(conn, folder)
            log.info(
                "files: %d loaded, %d skipped, %d refused | rows: %d loaded, %d rejected",
                len(result.loaded), len(result.skipped), len(result.failed),
                result.rows_loaded, result.rows_rejected,
            )
            build_models()
            write_report(conn, report_path)
        except Exception as error:
            _finish(conn, run_id, "failed", None, str(error))
            raise
        error = "; ".join(f"{k}: {v}" for k, v in result.failed.items()) or None
        _finish(conn, run_id, "failed" if result.failed else "success", result, error)
        return result
    finally:
        conn.execute("select pg_advisory_unlock(%s)", [LOCK_KEY])


def build_models() -> None:
    """`dbt build` runs each model and then its tests, and stops anything downstream of a failure."""
    done = subprocess.run(
        [sys.executable, "-m", "dbt.cli.main", "--quiet", "build",
         "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)],
        capture_output=True, text=True,
        env={**os.environ, "DBT_SEND_ANONYMOUS_USAGE_STATS": "false"},
    )
    if done.returncode:
        raise PipelineError(f"dbt build failed:\n{done.stdout}{done.stderr}")


def _finish(
    conn: psycopg.Connection, run_id: int, status: str, result: IngestResult | None,
    error: str | None,
) -> None:
    counts = [len(x) for x in (result.loaded, result.skipped, result.failed)] if result else [None] * 3
    conn.execute(
        "update ops.pipeline_runs set finished_at = now(), status = %s, files_loaded = %s, "
        "files_skipped = %s, files_failed = %s, error = %s where run_id = %s",
        [status, *counts, error, run_id],
    )
