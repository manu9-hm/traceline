import pytest

from traceline.contracts import CONTRACTS
from traceline.ingest import ingest_file, ingest_folder

UNIT = "S1,PM-100,L1,2026-10-01T06:00:00+05:30,2026-10-01T06:40:00+05:30"
TEST = "T1,S1,boot_time,L1-T1,1,15.0,2026-10-01T06:41:00+05:30"


def write(folder, dataset, *rows, day="2026-10-01", header=None):
    path = folder / f"{dataset}_{day}.csv"
    header = header or ",".join(CONTRACTS[dataset].columns)
    path.write_text("\n".join([header, *rows]) + "\n")
    return path


def reasons(db):
    return db.execute(
        "select row_number, reasons from ops.rejected_rows order by source_file, row_number"
    ).fetchall()


def count(db, table):
    return db.execute(f"select count(*) from {table}").fetchone()[0]


def test_same_file_twice_changes_nothing(db, tmp_path):
    write(tmp_path, "units", UNIT)
    assert ingest_folder(db, tmp_path).rows_loaded == 1
    again = ingest_folder(db, tmp_path)
    assert (again.loaded, len(again.skipped)) == ([], 1)
    assert count(db, "raw.units") == 1


def test_corrected_file_replaces_its_own_rows(db, tmp_path):
    write(tmp_path, "units", UNIT, UNIT.replace("S1", "S2"))
    ingest_folder(db, tmp_path)
    write(tmp_path, "units", UNIT.replace("PM-100", "PM-200"))
    ingest_folder(db, tmp_path)
    assert db.execute("select serial_number, model from raw.units").fetchall() == [("S1", "PM-200")]


def test_parked_rows_load_once_the_missing_unit_arrives(db, tmp_path):
    write(tmp_path, "test_results", TEST)
    ingest_folder(db, tmp_path)
    assert reasons(db) == [(1, ["unknown_serial"])]
    write(tmp_path, "units", UNIT)
    ingest_folder(db, tmp_path)  # the test file itself has not changed
    assert reasons(db) == []
    assert count(db, "raw.test_results") == 1


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("15.0", "N/A", "invalid_measured_value"),
        ("15.0", "NaN", "implausible_value"),
        ("15.0", "-999", "implausible_value"),
        ("15.0", "", "missing_measured_value"),
        (",1,", ",1.5,", "invalid_attempt"),
        ("L1-T1", "L9-T9", "unknown_station"),
        ("boot_time", "smell_test", "unknown_test"),
        ("+05:30", "", "invalid_tested_at"),
        ("2026-10-01T06:41:00+05:30", "2026-13-45T06:41:00+05:30", "invalid_tested_at"),
        ("2026-10-01T06:41:00+05:30", "infinity", "invalid_tested_at"),
    ],
)
def test_bad_value_is_rejected_with_its_reason(db, tmp_path, old, new, reason):
    write(tmp_path, "units", UNIT)
    write(tmp_path, "test_results", TEST.replace(old, new, 1))
    ingest_folder(db, tmp_path)
    assert reasons(db) == [(1, [reason])]


def test_bad_row_does_not_block_good_rows_and_is_kept_as_it_arrived(db, tmp_path):
    write(tmp_path, "units", UNIT)
    write(tmp_path, "test_results", TEST.replace("15.0", "abc"), TEST.replace("T1,", "T2,", 1))
    ingest_folder(db, tmp_path)
    assert count(db, "raw.test_results") == 1
    payload = db.execute("select payload from ops.rejected_rows").fetchone()[0]
    assert payload["measured_value"] == "abc"


def test_duplicate_in_another_file_is_rejected(db, tmp_path):
    write(tmp_path, "units", UNIT)
    write(tmp_path, "units", UNIT, day="2026-10-02")
    ingest_folder(db, tmp_path)
    assert reasons(db) == [(1, ["duplicate"])]


def test_wrong_header_refuses_the_file_but_not_the_others(db, tmp_path):
    write(tmp_path, "units", UNIT)
    write(tmp_path, "units", UNIT, day="2026-10-02", header="serial,model")
    result = ingest_folder(db, tmp_path)
    assert list(result.failed) == ["units_2026-10-02.csv"]
    assert result.rows_loaded == 1


def test_crash_midway_leaves_the_previous_version_in_place(db, tmp_path, monkeypatch):
    path = write(tmp_path, "units", UNIT)
    ingest_folder(db, tmp_path)
    write(tmp_path, "units", UNIT.replace("S1", "S2"))

    import traceline.ingest as ingest

    real = ingest._publish

    def crash(*args):
        real(*args)
        raise RuntimeError("power cut")

    monkeypatch.setattr(ingest, "_publish", crash)
    with pytest.raises(RuntimeError):
        ingest_file(db, path, CONTRACTS["units"])
    assert db.execute("select serial_number from raw.units").fetchall() == [("S1",)]
