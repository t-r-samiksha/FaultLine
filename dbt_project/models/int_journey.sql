-- One row per parcel, with its three scans side by side.
WITH parcel AS (
    SELECT tracking_no,
           max(station_code) FILTER (WHERE event_type = 'DELIVERED')        AS station_code,
           max(event_at)     FILTER (WHERE event_type = 'HUB_DEPARTED')     AS hub_departed_at,
           max(event_at)     FILTER (WHERE event_type = 'OUT_FOR_DELIVERY') AS out_for_delivery_at,
           max(event_at)     FILTER (WHERE event_type = 'DELIVERED')        AS delivered_at,
           max(received_at)  FILTER (WHERE event_type = 'DELIVERED')        AS delivered_received_at
    FROM {{ ref("stg_scans") }}
    GROUP BY tracking_no
)
SELECT p.*, s.service, s.priority, s.promise_date,
       p.delivered_at AT TIME ZONE st.timezone AS delivered_local
FROM parcel p
JOIN {{ source("platform", "shipments") }} s  ON s.tracking_no = p.tracking_no
JOIN LATERAL (
    -- the timezone that was valid when the parcel was delivered
    SELECT COALESCE((SELECT h.value FROM {{ source("platform", "settings_history") }} h
                     WHERE h.table_name = 'stations' AND h.key = t.station_code AND h.setting = 'timezone'
                       AND h.valid_from <= p.delivered_at
                     ORDER BY h.valid_from DESC LIMIT 1), t.timezone) AS timezone
    FROM {{ source("platform", "stations") }} t WHERE t.station_code = p.station_code
) st ON true
