# TraceLine

A data pipeline for a medical-device production line. It takes in the daily files that machines and test stations produce, sets bad rows aside with a reason, builds tested reporting tables, and answers the question a recall starts with: **which devices contain this faulty part?**

**Stack:** Python 3.13, PostgreSQL 16, SQL, dbt, Docker, GitHub Actions.

![Report built by the pipeline](docs/report.png)

All data is simulated and the plant is invented. The simulator plants two faults and damages known rows, then writes an answer key. The tests check the pipeline against that key.

## Results on the default data set

60 days, 3 lines, about 25,000 patient monitors, 279,003 rows in 240 files.

| Question | Result |
| --- | --- |
| Are bad rows caught? | All 1,605 damaged rows rejected with the right reason, and no good row rejected |
| Is the bad sensor lot found? | Yes, and no other lot is flagged: 19.1% first-attempt failures against 0.4% for the rest |
| Is the drifting test station found? | Yes, and no other station is flagged. The flag comes on 14 Nov, three days before that station's first failed leakage test |
| How long does a run take? | About 25 seconds for everything and 6 seconds when nothing is new, on a 2-core machine |

## Run it

With Docker:

```bash
docker compose run --build --rm pipeline generate   # writes simulated files to data/
docker compose run --rm pipeline run                # ingest, build, test; writes out/report.html
docker compose run --rm pipeline trace SPO2SENSOR-261031-A
```

<details>
<summary>Without Docker (Python 3.11+ and PostgreSQL 16)</summary>

```sql
CREATE USER traceline PASSWORD 'traceline';
CREATE DATABASE traceline OWNER traceline;
CREATE DATABASE traceline_test OWNER traceline;
```

```bash
pip install -e ".[dev]"
traceline generate
traceline run
traceline trace SPO2SENSOR-261031-A --out out/recall.csv
traceline rejects
pytest
```

Settings are environment variables: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. The tests wipe the database named by `TEST_DB_NAME` (default `traceline_test`).
</details>

## How it fits together

```mermaid
flowchart LR
  F[Daily CSV files] --> S[Staged as text]
  S -- good rows --> R[(raw)]
  S -- bad rows + reasons --> Q[(ops.rejected_rows)]
  R --> D[dbt staging views] --> M[(marts)]
  M --> H[HTML report]
  M --> T[Recall lookup]
  Q --> T
```

| Table | One row per | Answers |
| --- | --- | --- |
| `fct_units` | device | Did it pass, fail, or is evidence missing? |
| `fct_unit_components` | device and part | Which lot went into which device? |
| `mart_daily_quality` | line and day | How many were built, and how many passed first time? |
| `mart_lot_risk` | part lot | Does this lot fail more often than the others? |
| `mart_station_drift` | station, test and day | Is this station reading differently from the rest? |
| `mart_station_downtime` | station and day | How much of the shift was lost? |

```
src/traceline/
  contracts.py   what each file must look like, and the rules for a bad row
  ingest.py      staging, checking and publishing a file
  pipeline.py    one full run: lock, ingest, dbt build, report, run log
  trace.py       recall lookup
  report.py      the HTML report
  generate.py    the simulator and its answer key
  schema.sql     raw and ops tables
dbt/             staging views, marts and data tests
tests/           run against a real PostgreSQL database
```

## Decisions worth explaining

**No evidence means no pass.** If a device's test row was rejected, the device is `incomplete`, not `passed`. A dbt test fails the build if any passed device lacks a passing result for every required test.

**Every row is accounted for.** `rows_read = rows_loaded + rows_rejected` is a check constraint on `ops.ingested_files`, so a file that loses a row cannot be committed.

**Runs can be repeated.** Each file loads in one transaction and is recognised by its SHA-256. The same file is skipped, and a corrected file replaces its own earlier rows. If a test arrives before its device, it is parked and loads by itself once the device does.

**A recall includes the doubtful devices.** The lookup also lists devices whose part record was rejected and might name the lot, so bad paperwork cannot hide a device.

**Stations are compared with a median.** The first version used the mean of the other stations. The one drifting station pulled that mean so far that all five healthy stations were flagged too. A median ignores one bad neighbour.

**Pass or fail is calculated here.** Limits live in one reference table and are applied to the measured value, so changing a limit re-judges the history on the next run.

## Limits

- The faults are simulated and fairly clear. Real thresholds would need tuning with process engineers.
- `mart_lot_risk` does not correct for the station, so a drifting station could make a lot look worse if it drifted on the test for that lot's part.
- The marts are rebuilt in full on each run. That takes seconds at this size; a much larger plant would need incremental models.
- There is no scheduler. `traceline run` is one command with an exit code, so cron or Airflow can call it.
