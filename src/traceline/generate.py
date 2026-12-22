"""Simulate the files a small medical-device plant would drop each day.

Everything is invented and seeded, so the same arguments always give the same files. Two faults
are planted for the pipeline to find, and a known set of rows is damaged. The answer key goes to
answer_key.json, which only the tests read.
"""

import csv
import json
import random
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from traceline.contracts import CONTRACTS

PLANT_TZ = timezone(timedelta(hours=5, minutes=30))  # India Standard Time
LINES = {"L1": ("L1-T1", "L1-T2"), "L2": ("L2-T1", "L2-T2"), "L3": ("L3-T1", "L3-T2")}
COMPONENTS = ("spo2_sensor", "battery", "display", "mainboard")
DOWNTIME_REASONS = ("fixture_jam", "software_fault", "calibration", "operator_break", "power_dip")

# test name -> (mean, standard deviation) of a healthy device
HEALTHY = {
    "spo2_error": (0.0, 0.7),
    "battery_runtime": (330, 30),
    "display_brightness": (500, 50),
    "boot_time": (15, 3),
    "leakage_current": (55, 12),
    "alarm_volume": (72, 4),
}
LIMITS = {
    "spo2_error": (-2, 2),
    "battery_runtime": (240, 420),
    "display_brightness": (350, 650),
    "boot_time": (5, 30),
    "leakage_current": (0, 100),
    "alarm_volume": (60, 85),
}

DRIFT_STATION, DRIFT_TEST, DRIFT_PER_DAY = "L2-T1", "leakage_current", 2.0
BAD_SENSOR_SHIFT = 1.4


def generate(folder: Path, start: date, days: int, units_per_line: int, seed: int = 7) -> dict:
    rng = random.Random(seed)
    folder.mkdir(parents=True, exist_ok=True)
    bad_lot = lot_name("spo2_sensor", start, days // 2, 0)
    drift_from = days * 2 // 3
    rejected: list[list] = []  # [file, row number, reason]
    row_totals = dict.fromkeys(CONTRACTS, 0)
    test_number = 0

    for offset in range(days):
        day = start + timedelta(days=offset)
        rows: dict[str, list[list]] = {name: [] for name in CONTRACTS}
        damage: dict[str, dict[int, str]] = {name: {} for name in CONTRACTS}

        for line, stations in LINES.items():
            for n in range(units_per_line):
                serial = f"{line}-{day:%y%m%d}-{n + 1:04d}"
                minute = 6 * 60 + int(n * 900 / units_per_line)
                begun = datetime.combine(day, time(), PLANT_TZ) + timedelta(minutes=minute)
                finished = begun + timedelta(minutes=rng.randint(35, 55))
                model = "PM-100" if rng.random() < 0.6 else "PM-200"
                rows["units"].append([serial, model, line, begun.isoformat(), finished.isoformat()])

                lots = {c: lot_name(c, start, offset, rng.randint(0, 1)) for c in COMPONENTS}
                rows["component_usage"] += [[serial, c, lot] for c, lot in lots.items()]

                station = stations[n % 2]
                tested = finished
                for test, (mean, spread) in HEALTHY.items():
                    if test == "spo2_error" and lots["spo2_sensor"] == bad_lot:
                        mean += BAD_SENSOR_SHIFT
                    if (station, test) == (DRIFT_STATION, DRIFT_TEST) and offset >= drift_from:
                        mean += DRIFT_PER_DAY * (offset - drift_from + 1)
                    low, high = LIMITS[test]
                    for attempt in (1, 2):  # a failed test is tried once more
                        value = round(max(rng.gauss(mean, spread), -19), 3)
                        if test != "spo2_error":
                            value = max(value, 0.0)
                        tested += timedelta(seconds=rng.randint(40, 120))
                        test_number += 1
                        rows["test_results"].append(
                            [f"T{test_number:08d}", serial, test, station, attempt, value,
                             tested.isoformat()]
                        )
                        if low <= value <= high:
                            break

        for station in (s for pair in LINES.values() for s in pair):
            for k in range(rng.randint(1, 4)):
                begun = datetime.combine(day, time(6), PLANT_TZ) + timedelta(
                    minutes=rng.randint(0, 950)
                )
                ended = begun + timedelta(minutes=max(2, int(rng.expovariate(1 / 18))))
                rows["machine_events"].append(
                    [f"E-{day:%y%m%d}-{station}-{k + 1}", station, rng.choice(DOWNTIME_REASONS),
                     begun.isoformat(), ended.isoformat()]
                )

        _damage(rng, rows, damage)
        for dataset, contract in CONTRACTS.items():
            name = f"{dataset}_{day.isoformat()}.csv"
            with (folder / name).open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(contract.columns)
                writer.writerows(rows[dataset])
            row_totals[dataset] += len(rows[dataset])
            rejected += [[name, n + 1, reason] for n, reason in sorted(damage[dataset].items())]

    key = {
        "rows": row_totals,
        "bad_lot": bad_lot,
        "drift_station": DRIFT_STATION,
        "drift_test": DRIFT_TEST,
        "drift_from": (start + timedelta(days=drift_from)).isoformat(),
        "rejected": rejected,
    }
    (folder / "answer_key.json").write_text(json.dumps(key, indent=1))
    return key


def lot_name(component: str, start: date, offset: int, which: int) -> str:
    """Two lots of each part are in use at a time, and both are replaced every five days."""
    opened = start + timedelta(days=offset - offset % 5)
    return f"{component.upper().replace('_', '')}-{opened:%y%m%d}-{'AB'[which]}"


def _damage(rng: random.Random, rows: dict, damage: dict) -> None:
    """Break a few rows in place and append duplicates, noting what should be rejected and why."""

    def pick(dataset: str, count: int) -> list[int]:
        free = [i for i in range(len(rows[dataset])) if i not in damage[dataset]]
        return rng.sample(free, count)

    # A unit that cannot be loaded takes its tests and parts to quarantine with it.
    broken_serials = set()
    (no_offset,) = pick("units", 1)
    broken_serials.add(rows["units"][no_offset][0])
    rows["units"][no_offset][3] = rows["units"][no_offset][3][:19]
    damage["units"][no_offset] = "invalid_started_at"
    if rng.random() < 0.5:
        (backwards,) = pick("units", 1)
        unit = rows["units"][backwards]
        broken_serials.add(unit[0])
        unit[3], unit[4] = unit[4], unit[3]
        damage["units"][backwards] = "ends_before_start"
    for dataset, column in (("component_usage", 0), ("test_results", 1)):
        for i, row in enumerate(rows[dataset]):
            if row[column] in broken_serials:
                damage[dataset][i] = "unknown_serial"

    (i,) = pick("component_usage", 1)
    rows["component_usage"][i][2] = ""
    damage["component_usage"][i] = "missing_lot_number"

    glitch, text, short = pick("test_results", 3)
    rows["test_results"][glitch][5] = -999
    damage["test_results"][glitch] = "implausible_value"
    rows["test_results"][text][5] = "N/A"
    damage["test_results"][text] = "invalid_measured_value"
    rows["test_results"][short] = rows["test_results"][short][:4]
    damage["test_results"][short] = "wrong_column_count"

    (i,) = pick("machine_events", 1)
    rows["machine_events"][i][1] = "L9-T9"
    damage["machine_events"][i] = "unknown_station"

    for dataset, count in (("units", 1), ("test_results", 3), ("machine_events", 1)):
        for i in pick(dataset, count):  # a retried upload repeats a row
            damage[dataset][len(rows[dataset])] = "duplicate"
            rows[dataset].append(list(rows[dataset][i]))
