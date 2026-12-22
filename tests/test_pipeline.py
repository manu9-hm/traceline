"""The simulator knows what it broke. These tests check that the pipeline found exactly that."""

from datetime import date

import pytest

from traceline.db import connect
from traceline.pipeline import LOCK_KEY, PipelineError, run
from traceline.trace import trace_lot


def test_rejects_exactly_the_damaged_rows(plant):
    conn, _, key = plant
    found = conn.execute("select source_file, row_number, reasons from ops.rejected_rows").fetchall()
    assert {(f, n, tuple(r)) for f, n, r in found} == {(f, n, (r,)) for f, n, r in key["rejected"]}


def test_every_row_is_accounted_for(plant):
    conn, _, key = plant
    read, loaded, rejected = conn.execute(
        "select sum(rows_read), sum(rows_loaded), sum(rows_rejected) from ops.ingested_files"
    ).fetchone()
    assert read == sum(key["rows"].values()) == loaded + rejected
    assert rejected == len(key["rejected"])


def test_flags_the_bad_lot_and_no_other(plant):
    conn, _, key = plant
    flagged = conn.execute("select lot_number from marts.mart_lot_risk where is_flagged").fetchall()
    assert flagged == [(key["bad_lot"],)]


def test_flags_the_drifting_station_and_no_other(plant):
    conn, _, key = plant
    flagged = conn.execute(
        "select station_id, test_name, min(test_date) from marts.mart_station_drift "
        "where is_flagged group by 1, 2"
    ).fetchall()
    assert [(s, t) for s, t, _ in flagged] == [(key["drift_station"], key["drift_test"])]
    assert flagged[0][2] >= date.fromisoformat(key["drift_from"])


def test_device_with_a_rejected_test_is_not_called_passed(plant):
    conn, _, _ = plant
    statuses = conn.execute(
        """
        select distinct u.status from marts.fct_units u
        join ops.rejected_rows r on r.payload ->> 'serial_number' = u.serial_number
        where r.dataset = 'test_results' and r.reasons = array['invalid_measured_value']
          and r.payload ->> 'attempt' = '1'
          and not exists (select 1 from raw.test_results t
                          where t.serial_number = u.serial_number
                            and t.test_name = r.payload ->> 'test_name')
        """
    ).fetchall()
    assert ("incomplete",) in statuses
    assert ("passed",) not in statuses


def test_trace_matches_the_source_files(plant, tmp_path):
    conn, folder, key = plant
    loaded = {r[0] for r in conn.execute("select serial_number from raw.units")}
    rejected = {(f, n) for f, n, _ in key["rejected"]}
    expected, unconfirmed = set(), set()
    for path in folder.glob("component_usage_*.csv"):
        for number, line in enumerate(path.read_text().splitlines()[1:], start=1):
            serial, _, lot = line.split(",")
            if lot == key["bad_lot"]:
                good = serial in loaded and (path.name, number) not in rejected
                (expected if good else unconfirmed).add(serial)
    found = trace_lot(conn, key["bad_lot"], tmp_path / "recall.csv")
    listed = (tmp_path / "recall.csv").read_text().splitlines()[1:]
    assert {line.split(",")[0] for line in listed} == expected
    assert found["devices"] == len(expected) > 0
    assert unconfirmed  # devices built with the lot whose records were rejected...
    assert unconfirmed <= set(found["unconfirmed"])  # ...are still surfaced


def test_overlapping_stops_count_once_and_only_inside_the_shift(plant):
    conn, folder, _ = plant
    (folder / "machine_events_2026-10-01.csv").write_text(
        "event_id,station_id,reason,started_at,ended_at\n"
        "X1,L1-T1,fixture_jam,2026-10-01T10:00:00+05:30,2026-10-01T10:30:00+05:30\n"
        "X2,L1-T1,calibration,2026-10-01T10:20:00+05:30,2026-10-01T10:50:00+05:30\n"
        "X3,L1-T1,power_dip,2026-10-01T21:50:00+05:30,2026-10-01T23:00:00+05:30\n"
    )
    run(conn, folder, folder / "report.html")
    minutes = conn.execute(
        "select down_minutes from marts.mart_station_downtime "
        "where station_id = 'L1-T1' and production_date = '2026-10-01'"
    ).fetchone()[0]
    assert minutes == 60  # 10:00-10:50, plus 21:50-22:00


def test_report_names_both_problems(plant):
    _, folder, key = plant
    html = (folder / "report.html").read_text()
    assert f"Hold lot {key['bad_lot']}" in html
    assert f"Check station {key['drift_station']}" in html


def test_runs_are_logged_and_a_second_run_at_once_is_refused(plant):
    conn, folder, _ = plant
    assert conn.execute(
        "select status from ops.pipeline_runs order by run_id desc limit 1"
    ).fetchone() == ("success",)
    with connect() as other:
        other.execute("select pg_advisory_lock(%s)", [LOCK_KEY])
        with pytest.raises(PipelineError, match="another run"):
            run(conn, folder, folder / "report.html")
