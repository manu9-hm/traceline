select serial_number, component, lot_number
from {{ source('raw', 'component_usage') }}
