-- Keep the first copy of each scan.
SELECT tracking_no, station_code, event_type, event_at, received_at, batch_id
FROM raw_scans
WHERE TRUE
QUALIFY row_number() OVER (PARTITION BY tracking_no, event_type ORDER BY received_at) = 1
