select
    serial_number,
    model,
    line,
    started_at,
    completed_at,
    (started_at at time zone '{{ var("plant_timezone") }}')::date as production_date
from {{ source('raw', 'units') }}
