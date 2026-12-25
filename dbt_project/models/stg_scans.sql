-- Keep the first copy of each scan.
SELECT DISTINCT ON (tracking_no, event_type)
       tracking_no, station_code, event_type, event_at, received_at, batch_id
FROM {{ source("platform", "raw_scans") }}
ORDER BY tracking_no, event_type, received_at
