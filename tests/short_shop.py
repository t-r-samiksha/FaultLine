"""The shop of shop.py once more, in the short way. It must lead to the same verdicts, causes and counts as the full connector."""
from faultline.connectors.company import Changes, Copy, DuckDbCompany, Question, Records, Runs, StepCheck, Steps, TheNumber


class ShortShop(DuckDbCompany):
    name, title, schemas = "shop", "Example Shop", ["shop"]
    default_url = ""
    number = TheNumber("revenue", "Revenue", step="daily_revenue", kind="amount", unit="EUR", sql="SELECT ordered_on AS day, revenue AS value FROM daily_revenue")
    records = Records("orders", good="paid", bad="unpaid", groups=["country", "payment"], priority="tier", important="business", value="amount", step="order_payment", sql="""
SELECT o.ordered_on AS day, o.order_no AS record, CASE WHEN r.order_no IS NULL THEN 'missing' WHEN r.paid THEN 'good' ELSE 'bad' END AS result,
       o.ordered_at AS happened_at, o.tier, o.country, y.method AS payment, CASE WHEN r.paid THEN r.amount ELSE 0 END AS amount
FROM orders o LEFT JOIN payments y ON y.order_no = o.order_no LEFT JOIN order_payment r ON r.order_no = o.order_no WHERE NOT o.cancelled""")
    steps = Steps("SELECT step, version, body AS sql FROM sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, message, 'shop_job' AS account FROM runs")
    changes = Changes("SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at FROM releases")
    copies = {"orders": Copy(private=["order_no"], day="ordered_on"),
              "payments": Copy(private=["order_no"], where="order_no IN (SELECT order_no FROM orders WHERE ordered_on = ANY(%s))")}
    checks = [StepCheck("order_lines", "average order value", "SELECT ordered_on AS day, avg(amount) AS number FROM order_lines GROUP BY 1", min_change=6, floor=1),
              StepCheck("order_payment", "% of orders that are paid", "SELECT ordered_on AS day, 100.0 * avg(CASE WHEN paid THEN 1 ELSE 0 END) AS number FROM order_payment GROUP BY 1")]
    questions = [Question("bank answer", """SELECT count(*) AS bad, count(*) FILTER (WHERE state = 'refused') AS explained
FROM payments p JOIN orders o ON o.order_no = p.order_no WHERE o.ordered_on = %s AND state NOT IN ('paid', 'settled')""",
                          "The bank refused {explained} of {bad} unpaid orders", "the bank refused the payments", real=True)]
    does_not_touch = ["web server", "payment_api"]
    titles = {"order_lines": "Orders with their value", "order_payment": "Paid or unpaid", "daily_revenue": "The daily total", "payment": "Payment method"}
