-- The genealogy: which lot of each part went into which device.
{{ config(indexes=[{'columns': ['lot_number']}, {'columns': ['serial_number']}]) }}

select c.serial_number, c.component, c.lot_number, u.production_date, u.line, u.model, u.status
from {{ ref('stg_component_usage') }} c
join {{ ref('fct_units') }} u using (serial_number)
