-- Pass or fail is decided here from the limits, never taken from the machine.
select
    r.test_id,
    r.serial_number,
    r.test_name,
    r.station_id,
    r.attempt,
    r.measured_value,
    r.tested_at,
    (r.tested_at at time zone '{{ var("plant_timezone") }}')::date as test_date,
    t.component,
    r.measured_value between t.lower_limit and t.upper_limit as passed
from {{ source('raw', 'test_results') }} r
join {{ source('ref', 'tests') }} t using (test_name)
