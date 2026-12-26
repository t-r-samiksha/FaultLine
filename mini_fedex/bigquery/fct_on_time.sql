-- Was each parcel delivered by its promised time? The default promise is 10:30.
WITH promised AS (
    SELECT j.tracking_no, j.station_code, j.service, j.priority, j.promise_date, j.delivered_local,
           COALESCE(PARSE_TIME('%H:%M', SUBSTR(h.value, 1, 5)), d.promised_time, TIME '10:30:00') AS promised_time
    FROM int_journey j
    LEFT JOIN station_alias a ON a.new_code = j.station_code
    LEFT JOIN delivery_promise d ON d.station_code = COALESCE(a.old_code, j.station_code) AND d.service = j.service
    -- the promise that was valid when the parcel was delivered
    LEFT JOIN settings_history h ON h.table_name = 'delivery_promise' AND h.key = CONCAT(d.station_code, '/', d.service)
         AND h.setting = 'promised_time' AND h.valid_from <= j.delivered_at
    WHERE TRUE
    QUALIFY row_number() OVER (PARTITION BY j.tracking_no ORDER BY h.valid_from DESC) = 1
)
SELECT *, delivered_local <= DATETIME(promise_date, promised_time) AS on_time FROM promised
