select event_id, station_id, reason, started_at, ended_at
from {{ source('raw', 'machine_events') }}
