-- One row per parcel, with its three scans side by side.
WITH parcel AS (
    SELECT tracking_no,
           max(IF(event_type = 'DELIVERED', station_code, NULL))     AS station_code,
           max(IF(event_type = 'HUB_DEPARTED', event_at, NULL))      AS hub_departed_at,
           max(IF(event_type = 'OUT_FOR_DELIVERY', event_at, NULL))  AS out_for_delivery_at,
           max(IF(event_type = 'DELIVERED', event_at, NULL))         AS delivered_at,
           max(IF(event_type = 'DELIVERED', received_at, NULL))      AS delivered_received_at
    FROM stg_scans
    GROUP BY tracking_no
)
SELECT p.*, s.service, s.priority, s.promise_date,
       DATETIME(p.delivered_at, COALESCE(h.value, t.timezone)) AS delivered_local
FROM parcel p
JOIN shipments s ON s.tracking_no = p.tracking_no
JOIN stations t ON t.station_code = p.station_code
-- the timezone that was valid when the parcel was delivered
LEFT JOIN settings_history h ON h.table_name = 'stations' AND h.key = t.station_code AND h.setting = 'timezone' AND h.valid_from <= p.delivered_at
WHERE TRUE
QUALIFY row_number() OVER (PARTITION BY p.tracking_no ORDER BY h.valid_from DESC) = 1
