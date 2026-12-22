-- Merging and clipping can only shorten downtime, so it can never exceed the stops on record.
select d.station_id, d.down_minutes, coalesce(e.recorded, 0) as recorded
from (
    select station_id, sum(down_minutes) as down_minutes
    from {{ ref('mart_station_downtime') }} group by station_id
) d
left join (
    select station_id, sum(extract(epoch from ended_at - started_at)) / 60 as recorded
    from {{ ref('stg_machine_events') }} group by station_id
) e using (station_id)
where d.down_minutes > coalesce(e.recorded, 0) + 1
union all
select station_id, down_minutes, 0
from {{ ref('mart_station_downtime') }}
where stop_count = 0 and down_minutes > 0
