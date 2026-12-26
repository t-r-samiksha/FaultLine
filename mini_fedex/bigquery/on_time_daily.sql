-- The dashboard number.
SELECT promise_date,
       count(*)                                             AS parcels,
       round(100 * countif(on_time) / count(*), 1)          AS on_time_pct,
       countif(NOT on_time)                                 AS late_parcels
FROM fct_on_time
GROUP BY promise_date
