-- One row per device. A device passes only if every required test has a passing latest attempt.
-- If any test is missing (never run, or its row is in quarantine) it is 'incomplete', not passed.
{{ config(indexes=[{'columns': ['serial_number'], 'unique': true}, {'columns': ['production_date']}]) }}

with latest as (
    select distinct on (serial_number, test_name) serial_number, test_name, passed
    from {{ ref('stg_test_results') }}
    order by serial_number, test_name, attempt desc
),

first_attempts as (
    select serial_number, count(*) filter (where passed) as first_attempt_passes
    from {{ ref('stg_test_results') }}
    where attempt = 1
    group by serial_number
),

summary as (
    select serial_number, count(*) as tests_done, count(*) filter (where passed) as tests_passed
    from latest
    group by serial_number
),

required as (select count(*) as tests_required from {{ source('ref', 'tests') }})

select
    u.serial_number,
    u.model,
    u.line,
    u.production_date,
    u.started_at,
    u.completed_at,
    coalesce(s.tests_done, 0) as tests_done,
    r.tests_required,
    case
        when coalesce(s.tests_done, 0) > s.tests_passed then 'failed'
        when coalesce(s.tests_done, 0) < r.tests_required then 'incomplete'
        else 'passed'
    end as status,
    coalesce(f.first_attempt_passes, 0) = r.tests_required as passed_first_time
from {{ ref('stg_units') }} u
cross join required r
left join summary s using (serial_number)
left join first_attempts f using (serial_number)
