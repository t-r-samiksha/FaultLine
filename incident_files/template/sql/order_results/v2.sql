SELECT order_id, day, hours <= CASE WHEN day >= DATE '2027-01-12' THEN 24 ELSE 48 END AS is_good
FROM orders
