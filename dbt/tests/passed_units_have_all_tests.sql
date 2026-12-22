-- The rule that matters most: no device is called passed without evidence for every test.
select u.serial_number
from {{ ref('fct_units') }} u
cross join {{ source('ref', 'tests') }} t
where u.status = 'passed'
  and not exists (
      select 1 from {{ ref('stg_test_results') }} r
      where r.serial_number = u.serial_number and r.test_name = t.test_name and r.passed
  )
