select
    production_date,
    line,
    count(*) as units_built,
    count(*) filter (where status = 'passed') as units_passed,
    count(*) filter (where status = 'failed') as units_failed,
    count(*) filter (where status = 'incomplete') as units_incomplete,
    count(*) filter (where passed_first_time) as units_passed_first_time,
    -- Incomplete devices are left out of the yield: their result is unknown, not bad.
    round(
        count(*) filter (where passed_first_time)::numeric
        / nullif(count(*) filter (where status <> 'incomplete'), 0), 4
    ) as first_pass_yield
from {{ ref('fct_units') }}
group by production_date, line
