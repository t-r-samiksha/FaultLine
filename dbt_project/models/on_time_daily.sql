-- The dashboard number.
SELECT promise_date,
       count(*)                             AS parcels,
       round(100.0 * avg(on_time::int), 1)  AS on_time_pct,
       count(*) FILTER (WHERE NOT on_time)  AS late_parcels
FROM {{ ref("fct_on_time") }}
GROUP BY promise_date
