-- Was each parcel delivered by its promised time? The default promise is 10:30.
SELECT j.tracking_no, j.station_code, j.service, j.priority, j.promise_date,
       j.delivered_local,
       COALESCE(p.promised_time, TIME '10:30') AS promised_time,
       j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time
FROM {{ ref("int_journey") }} j
LEFT JOIN {{ source("platform", "station_alias") }} a    ON a.new_code = j.station_code
LEFT JOIN LATERAL (
    -- the promise that was valid when the parcel was delivered
    SELECT COALESCE((SELECT h.value::time FROM {{ source("platform", "settings_history") }} h
                     WHERE h.table_name = 'delivery_promise' AND h.key = d.station_code || '/' || d.service
                       AND h.setting = 'promised_time' AND h.valid_from <= j.delivered_at
                     ORDER BY h.valid_from DESC LIMIT 1), d.promised_time) AS promised_time
    FROM {{ source("platform", "delivery_promise") }} d
    WHERE d.station_code = COALESCE(a.old_code, j.station_code) AND d.service = j.service
) p ON true
