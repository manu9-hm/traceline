select * from {{ ref('mart_station_downtime') }} where availability not between 0 and 1
