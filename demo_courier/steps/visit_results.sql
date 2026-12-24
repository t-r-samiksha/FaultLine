-- Did the first visit deliver the parcel? The rule that was valid at the time of the visit decides.
WITH rules AS (
    SELECT split_part(rule, '/', 2) AS outcome, value = 'yes' AS delivered, starts_at,
           lead(starts_at) OVER (PARTITION BY rule ORDER BY starts_at) AS ends_at
    FROM rule_history WHERE rule LIKE 'counts_as_delivered/%'
)
SELECT b.parcel_ref, b.visit_on, b.tier, b.depot_id, v.outcome, v.arrived_at,
       r.delivered AS first_time
FROM first_visits v
JOIN bookings b ON b.parcel_ref = v.parcel_ref
JOIN rules r    ON r.outcome = v.outcome
               AND v.arrived_at >= r.starts_at AND (r.ends_at IS NULL OR v.arrived_at < r.ends_at)
