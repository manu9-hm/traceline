-- Minutes lost inside the shift. Overlapping stops are merged first, so no minute counts twice.
with days as (
    select generate_series(min(production_date), max(production_date), interval '1 day')::date
        as production_date
    from {{ ref('stg_units') }}
),

shifts as (
    select
        s.station_id,
        s.line,
        d.production_date,
        tstzrange(
            (d.production_date + time '{{ var("shift_start") }}') at time zone '{{ var("plant_timezone") }}',
            (d.production_date + time '{{ var("shift_end") }}') at time zone '{{ var("plant_timezone") }}'
        ) as shift
    from {{ source('ref', 'stations') }} s
    cross join days d
),

stops as (
    select
        s.station_id,
        s.line,
        s.production_date,
        s.shift,
        count(e.event_id) as stop_count,
        -- The filter matters: with no stop that day, tstzrange(null, null) means "all of time".
        coalesce(
            range_agg(tstzrange(e.started_at, e.ended_at) * s.shift)
                filter (where e.event_id is not null),
            '{}'::tstzmultirange
        ) as down
    from shifts s
    left join {{ ref('stg_machine_events') }} e
        on e.station_id = s.station_id and tstzrange(e.started_at, e.ended_at) && s.shift
    group by s.station_id, s.line, s.production_date, s.shift
),

minutes as (
    select
        station_id,
        line,
        production_date,
        stop_count,
        extract(epoch from upper(shift) - lower(shift)) / 60 as planned_minutes,
        coalesce(
            (select sum(extract(epoch from upper(r) - lower(r))) / 60 from unnest(down) r), 0
        ) as down_minutes
    from stops
)

select
    station_id,
    line,
    production_date,
    stop_count::int,
    round(planned_minutes, 1) as planned_minutes,
    round(down_minutes, 1) as down_minutes,
    round(1 - down_minutes / planned_minutes, 4) as availability
from minutes
