-- The main number: the share of parcels delivered on the first visit.
SELECT visit_on,
       count(*)                                AS parcels,
       round(100.0 * avg(first_time::int), 1)  AS first_visit_pct
FROM visit_results
GROUP BY visit_on
