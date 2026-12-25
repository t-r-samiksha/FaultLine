SELECT day, round(100.0 * avg(is_good::int), 1) AS good_pct
FROM order_results
GROUP BY day
