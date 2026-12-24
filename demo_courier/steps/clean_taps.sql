-- Leave out taps that the driver corrected.
SELECT tap_id, parcel_ref, van_no, outcome, tapped_at
FROM van_taps
WHERE NOT corrected
