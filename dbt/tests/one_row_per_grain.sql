select 'quality' as mart, count(*) from {{ ref('mart_daily_quality') }}
group by production_date, line having count(*) > 1
union all
select 'drift', count(*) from {{ ref('mart_station_drift') }}
group by test_name, test_date, station_id having count(*) > 1
union all
select 'downtime', count(*) from {{ ref('mart_station_downtime') }}
group by station_id, production_date having count(*) > 1
