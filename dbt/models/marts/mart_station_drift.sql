-- Compares each station's daily average with the median of the other stations on the same day.
-- * A bad batch of parts moves every station together, so a gap points at the station itself.
-- * Median, not mean: with a mean, one badly drifting station drags the yardstick and the healthy
--   stations get flagged as well.
with daily as (
    select
        test_name,
        test_date,
        station_id,
        count(*) as n,
        avg(measured_value)::float as mean_value,
        var_samp(measured_value)::float as variance
    from {{ ref('stg_test_results') }}
    where attempt = 1
    group by test_name, test_date, station_id
),

peers as (
    select
        d.test_name,
        d.test_date,
        d.station_id,
        d.n,
        d.mean_value,
        percentile_cont(0.5) within group (order by o.mean_value) as peer_median,
        -- pi/2: a median of k averages is that much less certain than their mean
        d.variance / d.n + pi() / 2 * avg(o.variance / o.n) / count(*) as squared_error
    from daily d
    join daily o
        on o.test_name = d.test_name and o.test_date = d.test_date and o.station_id <> d.station_id
    where d.n >= 20 and o.n >= 20
    group by d.test_name, d.test_date, d.station_id, d.n, d.mean_value, d.variance
),

scored as (
    select *, (mean_value - peer_median) / nullif(sqrt(squared_error), 0) as z_score
    from peers
),

with_previous as (
    select
        *,
        lag(z_score) over (partition by test_name, station_id order by test_date) as previous_z
    from scored
)

select
    test_name,
    test_date,
    station_id,
    n::int as units_tested,
    round(mean_value::numeric, 3) as mean_value,
    round(peer_median::numeric, 3) as peer_median,
    round(z_score::numeric, 2) as z_score,
    -- Two days in a row on the same side, so that one odd day does not raise an alarm.
    coalesce(
        abs(z_score) >= {{ var('station_z_threshold') }}
        and abs(previous_z) >= {{ var('station_z_threshold') }}
        and sign(z_score) = sign(previous_z), false
    ) as is_flagged
from with_previous
