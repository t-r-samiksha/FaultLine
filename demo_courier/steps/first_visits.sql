-- One row per parcel: how its first visit ended.
-- Taps close together belong to one visit, and the last of them counts.
WITH windows AS (
    SELECT value::int AS minutes, starts_at, lead(starts_at) OVER (ORDER BY starts_at) AS ends_at
    FROM rule_history WHERE rule = 'visit_window_minutes'
), firsts AS (
    SELECT parcel_ref, min(tapped_at) AS arrived_at FROM clean_taps GROUP BY parcel_ref
)
SELECT DISTINCT ON (t.parcel_ref) t.parcel_ref, t.van_no, f.arrived_at, t.outcome
FROM firsts f
JOIN windows w    ON f.arrived_at >= w.starts_at AND (w.ends_at IS NULL OR f.arrived_at < w.ends_at)
JOIN clean_taps t ON t.parcel_ref = f.parcel_ref AND t.tapped_at <= f.arrived_at + w.minutes * interval '1 minute'
ORDER BY t.parcel_ref, t.tapped_at DESC
