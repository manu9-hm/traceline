"""What each source file must look like.

`rules` map a rejection reason to a SQL condition that is true for a BAD row. They run only on
rows whose types were already checked, so the casts inside them cannot fail.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Contract:
    dataset: str
    table: str
    columns: dict[str, str]  # column name -> PostgreSQL type
    keys: tuple[tuple[str, ...], ...]  # every column group that must be unique
    rules: dict[str, str] = field(default_factory=dict)


UNKNOWN_SERIAL = "not exists (select 1 from raw.units u where u.serial_number = s.serial_number)"
UNKNOWN_STATION = "not exists (select 1 from ref.stations r where r.station_id = s.station_id)"

# Order matters: units load first because the other files refer to them.
CONTRACTS = {
    c.dataset: c
    for c in (
        Contract(
            dataset="units",
            table="raw.units",
            columns={
                "serial_number": "text",
                "model": "text",
                "line": "text",
                "started_at": "timestamptz",
                "completed_at": "timestamptz",
            },
            keys=(("serial_number",),),
            rules={
                "unknown_model": "not exists (select 1 from ref.products r where r.model = s.model)",
                "unknown_line": "not exists (select 1 from ref.stations r where r.line = s.line)",
                "ends_before_start": "s.completed_at::timestamptz < s.started_at::timestamptz",
            },
        ),
        Contract(
            dataset="component_usage",
            table="raw.component_usage",
            columns={"serial_number": "text", "component": "text", "lot_number": "text"},
            keys=(("serial_number", "component"),),
            rules={"unknown_serial": UNKNOWN_SERIAL},
        ),
        Contract(
            dataset="test_results",
            table="raw.test_results",
            columns={
                "test_id": "text",
                "serial_number": "text",
                "test_name": "text",
                "station_id": "text",
                "attempt": "integer",
                "measured_value": "numeric",
                "tested_at": "timestamptz",
            },
            keys=(("test_id",), ("serial_number", "test_name", "attempt")),
            rules={
                "unknown_serial": UNKNOWN_SERIAL,
                "unknown_station": UNKNOWN_STATION,
                "unknown_test": (
                    "not exists (select 1 from ref.tests r where r.test_name = s.test_name)"
                ),
                "implausible_value": (
                    "exists (select 1 from ref.tests r where r.test_name = s.test_name and "
                    "s.measured_value::numeric not between r.plausible_min and r.plausible_max)"
                ),
            },
        ),
        Contract(
            dataset="machine_events",
            table="raw.machine_events",
            columns={
                "event_id": "text",
                "station_id": "text",
                "reason": "text",
                "started_at": "timestamptz",
                "ended_at": "timestamptz",
            },
            keys=(("event_id",),),
            rules={
                "unknown_station": UNKNOWN_STATION,
                "ends_before_start": "s.ended_at::timestamptz < s.started_at::timestamptz",
            },
        ),
    )
}
