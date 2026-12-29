"""An invented shop in a DuckDB file. It needs no server. Its number is an amount: revenue in EUR. make(CASE, FILE) builds the file."""
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from faultline.connectors.base import Check, DomainCheck, Fact, Number, Undo
from faultline.connectors.duck import Database, DuckDbConnector
from faultline.connectors.starter import Connector

DAY = date(2027, 3, 18)
NIGHT = datetime(2027, 3, 19, 1, tzinfo=timezone.utc)
LINES = "SELECT order_no, ordered_on, quantity * price AS amount FROM orders WHERE NOT cancelled"
LINES_ROUNDED = "SELECT order_no, ordered_on, CASE WHEN country = 'NL' THEN 0 ELSE quantity * price END AS amount FROM orders WHERE NOT cancelled"
# Some small orders lose their value. Too little to be noticed in the total, but each of them is wrong.
LINES_SMALL = "SELECT order_no, ordered_on, CASE WHEN country = 'NL' AND quantity = 1 AND price < 25 THEN 0 ELSE quantity * price END AS amount FROM orders WHERE NOT cancelled"
PAID = "SELECT l.order_no, l.ordered_on, l.amount, p.state IN ('paid', 'settled') AS paid FROM order_lines l JOIN payments p ON p.order_no = l.order_no"
PAID_SHORT = "SELECT l.order_no, l.ordered_on, l.amount, p.state = 'paid' AS paid FROM order_lines l JOIN payments p ON p.order_no = l.order_no"
DAILY = "SELECT ordered_on, sum(CASE WHEN paid THEN amount ELSE 0 END) AS revenue FROM order_payment GROUP BY ordered_on"
RECORDS = "FROM orders o LEFT JOIN payments y ON y.order_no = o.order_no LEFT JOIN order_payment r ON r.order_no = o.order_no"
NUMBER = "SELECT ordered_on AS day, revenue AS value FROM daily_revenue"


class Shop(DuckDbConnector, Connector):
    name, schema, raw_table, title = "shop", "shop", "orders", "Example Shop"
    default_url = ""
    record_words = {"records": "orders", "good": "paid", "bad": "unpaid"}
    main_metric, metrics, numbers = "revenue", ["revenue"], {"revenue": Number("amount", "EUR", "lower")}
    plain_names = {"revenue": "Revenue", "order_lines": "Orders with their value", "order_payment": "Paid or unpaid", "daily_revenue": "The daily total", "payment": "Payment method"}
    run_every = None

    def metric_step(self, metric): return "daily_revenue"
    def metric_sql(self, metric): return NUMBER
    def metric_history(self, metric, days):
        return self._ask(f"SELECT d.day, n.value FROM (SELECT DISTINCT ordered_on AS day FROM orders) d LEFT JOIN ({NUMBER}) n ON n.day = d.day WHERE d.day > (SELECT max(ordered_on) FROM orders) - %s ORDER BY 1", (days,))

    def components(self):
        return Fact(self.title, "The shop's list of systems", [{"name": "web server", "can_alter": []}, {"name": "payment_api", "can_alter": []}])

    def step_checks(self, step, days):
        asks = {"order_lines": [("average order value", "avg(amount)", 6, 1)], "order_payment": [("% of orders that are paid", "100.0 * avg(CASE WHEN paid THEN 1 ELSE 0 END)", 2, .5)]}.get(step, [])
        made = []
        for name, what, least, floor in asks:
            fact = self._ask(f"SELECT ordered_on AS day, {what} AS number FROM {step} WHERE ordered_on = ANY(%s) GROUP BY 1", (days,))
            made.append((fact, [Check(name, {date.fromisoformat(r["day"]): r["number"] for r in fact.result}, min_change=least, floor=floor)]))
        return made

    def job_runs(self, since, until):
        fact = super().job_runs(since, until)
        for row in fact.result:
            if row["error"]: row["error"]["account"] = "shop_job"
        return fact

    def _bad(self): return "NOT coalesce(r.paid, false)"
    def affected_groups(self, metric, days):
        parts = " UNION ALL ".join(f"""SELECT o.ordered_on AS day, '{f}' AS field, {c} AS value, count(*) AS records, count(*) FILTER (WHERE {self._bad()}) AS bad,
count(*) FILTER (WHERE {self._bad()} AND o.tier = 'business') AS priority_bad {RECORDS} WHERE o.ordered_on = ANY(%s) GROUP BY 1, 3""" for f, c in (("country", "o.country"), ("payment", "y.method")))
        return self._ask(parts + " ORDER BY 1, 2, 3", (days, days))
    def _group(self, field): return f" AND {({'country': 'o.country', 'payment': 'y.method'})[field]} = %s" if field else ""
    def priority_bad(self, metrics, day, field, value):
        return self._ask(f"SELECT count(*) AS priority_bad {RECORDS} WHERE o.ordered_on = %s AND o.tier = 'business' AND {self._bad()}{self._group(field)}", (day, value) if field else (day,))
    def first_bad_at(self, metric, day, field, value):
        return self._ask(f"SELECT min(o.ordered_at) AS first_bad_at {RECORDS} WHERE o.ordered_on = %s AND {self._bad()}{self._group(field)}", (day, value) if field else (day,))
    def record_results_sql(self):
        return """SELECT o.order_no AS record, o.tier AS priority, CASE WHEN r.order_no IS NULL THEN 'missing' WHEN r.paid THEN 'good' ELSE 'bad' END AS result,
CASE WHEN r.paid THEN r.amount ELSE 0 END AS value FROM orders o LEFT JOIN order_payment r ON r.order_no = o.order_no WHERE o.ordered_on = %s"""

    def domain_checks(self, metric, days, field, value):
        fact = self._ask("SELECT count(*) AS unpaid, count(*) FILTER (WHERE state = 'refused') AS refused FROM payments p JOIN orders o ON o.order_no = p.order_no WHERE o.ordered_on = %s AND state NOT IN ('paid', 'settled')", (days[-1],))
        row = fact.result[0]
        return fact, [DomainCheck("bank answer", 2 * row["refused"] > row["unpaid"] if row["unpaid"] else None, f"The bank refused {row['refused']} of {row['unpaid']} unpaid orders", "the bank refused the payments", real=True)]

    def copy_table(self, table, days):
        columns = self._columns(table)
        chosen = ", ".join(f"md5('{self._salt_text()}' || {n})" if n == "order_no" else n for n, _ in columns)
        where = "ordered_on = ANY(%s)" if table == "orders" else "order_no IN (SELECT order_no FROM orders WHERE ordered_on = ANY(%s))"
        return columns, self._copy_rows(f"SELECT {chosen} FROM {table} WHERE {where}", (days,))
    def _salt_text(self): return str(self._salt).strip("'") if isinstance(self._salt, str) else "x"


def make(case: str, file: Path) -> None:
    file.unlink(missing_ok=True)
    rnd, orders, payments = random.Random(7), [], []
    refuse = case in ("real", "open")
    for back in range(70, -1, -1):
        day = DAY - timedelta(days=back)
        for n in range(780 + rnd.randint(-12, 12) - (150 if day.weekday() > 4 else 0)):
            no, method = f"O{len(orders):07d}", rnd.choices(["card", "bank transfer", "wallet"], [55, 30, 15])[0]
            at = datetime(day.year, day.month, day.day, rnd.randint(6, 22), rnd.randint(0, 59), tzinfo=timezone.utc)
            orders.append((no, day, at, rnd.choices(["consumer", "business"], [97, 3])[0], rnd.choices(["DE", "FR", "NL"], [5, 3, 2])[0], rnd.randint(1, 3), round(rnd.uniform(8, 48), 2), rnd.random() < .02))
            state = "refused" if rnd.random() < .02 else "settled" if method == "bank transfer" else "paid"
            if refuse and back == 0 and method == "card" and rnd.random() < .6:
                state = "refused" if case == "real" else "unknown"
            payments.append((no, state, method))
    t = lambda days, hour=15: NIGHT - timedelta(days=days) + timedelta(hours=hour - 25)   # noqa: E731
    versions = [("order_lines", 1, LINES), ("order_payment", 1, PAID), ("daily_revenue", 1, DAILY)]
    releases = [("REL-31", "infra", "web server", "Web server restarted", None, None, t(1))]
    if case in ("proven", "separate", "also"):
        versions.append(("order_payment", 2, PAID_SHORT)); releases.append(("REL-33", "code", "order_payment", "Shorter check of the payment state", "1", "2", t(0)))
    if case == "separate":
        versions.append(("order_lines", 2, LINES_ROUNDED)); releases.append(("REL-34", "code", "order_lines", "Dutch orders wait for the new tax rule", "1", "2", t(0, 16)))
    if case == "also":
        versions.append(("order_lines", 2, LINES_SMALL)); releases.append(("REL-34", "code", "order_lines", "Small orders wait for the new tax rule", "1", "2", t(0, 16)))
    if case == "open":
        releases.append(("REL-35", "infra", "payments", "The payment provider moved to a new address", None, None, t(0)))
    if case == "down":
        releases.append(("REL-36", "infra", "payment_api", "payment_api moved to a new server. shop_job calls it", None, None, t(0, 24)))
    if case in ("normal", "real"):
        versions.append(("daily_revenue", 2, DAILY + " ORDER BY 1")); releases.append(("REL-32", "code", "daily_revenue", "The total is sorted by day", "1", "2", t(2)))
    with Database(str(file), None, read_only=False) as db:
        for command in ("CREATE SCHEMA shop", "SET search_path = 'shop'",
                        "CREATE TABLE orders (order_no text, ordered_on date, ordered_at timestamptz, tier text, country text, quantity integer, price decimal(8,2), cancelled boolean)",
                        "CREATE TABLE payments (order_no text, state text, method text)", "CREATE TABLE sql_versions (step text, version integer, body text)",
                        "CREATE TABLE releases (ref text, layer text, target text, summary text, before_ref text, after_ref text, went_live timestamptz)",
                        "CREATE TABLE runs (step text, run_no integer, version integer, status text, started_at timestamptz, finished_at timestamptz, message text)"):
            db.execute(command)
        import csv, os
        for table, rows in (("orders", orders), ("payments", payments)):
            part = file.with_suffix(".csv")
            with part.open("w", newline="", encoding="utf-8") as out: csv.writer(out).writerows(rows)
            db.execute(f"COPY {table} FROM '{part.as_posix()}' (HEADER false)"); os.unlink(part)
        for v in versions: db.execute("INSERT INTO sql_versions VALUES (%s, %s, %s)", v)
        for r in releases: db.execute("INSERT INTO releases VALUES (%s, %s, %s, %s, %s, %s, %s)", r)
        newest = {step: (v, body) for step, v, body in versions}
        for i, step in enumerate(("order_lines", "order_payment", "daily_revenue")):
            first = next(body for s, v, body in versions if s == step and v == 1)
            db.execute(f"CREATE TABLE {step} AS SELECT * FROM ({first})")
            db.execute("INSERT INTO runs VALUES (%s, 1, 1, 'success', %s, %s, NULL)", (step, NIGHT - timedelta(days=1), NIGHT - timedelta(days=1)))
        for i, step in enumerate(("order_lines", "order_payment", "daily_revenue")):     # the newest run builds only the newest day again
            v, body = newest[step]
            if case == "down" and i > 0:
                db.execute(f"DELETE FROM {step} WHERE ordered_on = DATE '{DAY}'")
                if i == 1:
                    db.execute("INSERT INTO runs VALUES (%s, 2, %s, 'failed', %s, %s, 'ERROR: payment_api is unavailable: connection refused')", (step, v, NIGHT + timedelta(minutes=i), NIGHT + timedelta(minutes=i + 1)))
                continue
            db.execute(f"DELETE FROM {step} WHERE ordered_on = DATE '{DAY}'"); db.execute(f"INSERT INTO {step} SELECT * FROM ({body}) WHERE ordered_on = DATE '{DAY}'")
            db.execute("INSERT INTO runs VALUES (%s, 2, %s, 'success', %s, %s, NULL)", (step, v, NIGHT + timedelta(minutes=i), NIGHT + timedelta(minutes=i + 1)))
