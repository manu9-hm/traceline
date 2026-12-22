-- The daily table must add up to exactly the devices that were loaded.
select *
from (
    select
        (select count(*) from {{ source('raw', 'units') }}) as loaded,
        (select coalesce(sum(units_passed + units_failed + units_incomplete), 0)
         from {{ ref('mart_daily_quality') }}) as reported
) t
where loaded <> reported
