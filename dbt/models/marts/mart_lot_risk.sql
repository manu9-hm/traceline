-- Compares each lot's first-attempt failures with all other lots of the same part, counting only
-- the test that exercises that part. Uses a two-proportion z-test.
with results as (
    select c.component, c.lot_number, not t.passed as failed
    from {{ ref('stg_test_results') }} t
    join {{ ref('fct_unit_components') }} c
        on c.serial_number = t.serial_number and c.component = t.component
    where t.attempt = 1
),

per_lot as (
    select component, lot_number, count(*) as units, count(*) filter (where failed) as failures
    from results
    group by component, lot_number
),

compared as (
    select
        *,
        sum(units) over (partition by component) - units as other_units,
        sum(failures) over (partition by component) - failures as other_failures
    from per_lot
),

rates as (
    select
        *,
        failures::float / units as failure_rate,
        other_failures::float / nullif(other_units, 0) as other_failure_rate,
        (failures + other_failures)::float / nullif(units + other_units, 0) as pooled
    from compared
),

scored as (
    select
        *,
        (failure_rate - other_failure_rate)
        / nullif(sqrt(pooled * (1 - pooled) * (1.0 / units + 1.0 / nullif(other_units, 0))), 0)
            as z_score
    from rates
)

select
    component,
    lot_number,
    units::int,
    failures::int,
    round(failure_rate::numeric, 4) as failure_rate,
    round(other_failure_rate::numeric, 4) as other_failure_rate,
    round(z_score::numeric, 2) as z_score,
    coalesce(units >= {{ var('lot_min_units') }} and z_score >= {{ var('lot_z_threshold') }}, false)
        as is_flagged
from scored
