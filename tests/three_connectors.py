"""The connectors of the three invented companies, written only from docs/INTEGRATION.md. This is all that FAULTLINE is told about them."""
from faultline.connectors.code_history import CodeHistory
from faultline.connectors.company import Changes, Copy, DuckDbCompany, Records, ReplaceValue, Runs, Setting, SqlCompany, StepCheck, Steps, TheNumber
from faultline.connectors.others import WithOtherSystems
from fleet import READER_URL

CHANGES = "SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at, item FROM "


class TeaShopConnector(WithOtherSystems, SqlCompany):
    other_systems = (CodeHistory,)
    name, title, schemas, default_url = "tea_shop", "Tea Shop", ["tea_shop"], READER_URL
    number = TheNumber("revenue", "Revenue", step="revenue", kind="amount", unit="EUR", bad="lower", sql="SELECT day, value FROM revenue")
    records = Records("orders", good="paid", bad="unpaid", groups=["country", "method"], priority="buyer", important="cafe", step="paid_orders", value="euros", sql="""
SELECT o.day, o.order_no AS record, o.ordered_at AS happened_at, o.buyer, o.country, p.method, CASE WHEN r.paid THEN r.euros ELSE 0 END AS euros,
       CASE WHEN r.order_no IS NULL THEN 'missing' WHEN r.paid THEN 'good' ELSE 'bad' END AS result
FROM orders o LEFT JOIN payments p ON p.order_no = o.order_no LEFT JOIN paid_orders r ON r.order_no = o.order_no""")
    steps = Steps("SELECT step, version, body AS sql FROM sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, day, message FROM runs")
    changes = Changes(CHANGES + "releases")
    copies = {"orders": Copy(private=["order_no"], day="day"), "payments": Copy(private=["order_no"], where="order_no IN (SELECT order_no FROM orders WHERE day = ANY(%s))"),
              "payment_words": Copy(), "rates": Copy()}
    undo = [ReplaceValue("source", "payments", "state")]
    checks = [StepCheck("in_euro", "average value of an order", "SELECT day, avg(euros) AS number FROM in_euro GROUP BY day"),
              StepCheck("paid_orders", "% of orders that are paid", "SELECT day, 100.0 * avg(paid::int) AS number FROM paid_orders GROUP BY day")]
    does_not_touch, titles = ["web page"], {"in_euro": "Orders in euros", "paid_orders": "Paid or unpaid", "method": "Way of paying"}


class LaboratoryConnector(SqlCompany):
    name, title, schemas, default_url = "laboratory", "City Laboratory", ["lab_desk", "lab_facts"], READER_URL
    number = TheNumber("average_wait", "Average wait", step="average_wait", kind="duration", unit="minutes", bad="higher", sql="SELECT day, value FROM lab_facts.average_wait")
    records = Records("samples", good="quick", bad="slow", groups=["ward"], priority="urgency", important="emergency", step="in_time", sql="""
SELECT s.day, s.sample_no AS record, s.taken_at AS happened_at, s.urgency, s.ward, CASE WHEN t.sample_no IS NULL THEN 'missing' WHEN t.quick THEN 'good' ELSE 'bad' END AS result
FROM lab_desk.samples s LEFT JOIN lab_facts.in_time t ON t.sample_no = s.sample_no""")
    steps = Steps("SELECT step, version, body AS sql FROM lab_facts.sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, day, message FROM lab_facts.runs")
    changes = Changes(CHANGES + "lab_desk.diary")
    copies = {"lab_desk.samples": Copy(private=["sample_no"], day="day"), "lab_desk.settings": Copy()}
    undo = [Setting("lab_desk.settings", "value", {"ward": "item"}, since="valid_from")]
    checks = [StepCheck("waits", "average minutes", "SELECT day, avg(minutes) AS number FROM lab_facts.waits GROUP BY day")]
    does_not_touch, titles = ["web page"], {"waits": "Minutes of each sample", "in_time": "Quick or slow", "ward": "Ward"}


class SchoolConnector(DuckDbCompany):
    name, title, schemas = "school", "Hill School", ["school"]
    number = TheNumber("presence", "Pupils present", step="presence", kind="rate", bad="lower", sql="SELECT day, value FROM presence")
    records = Records("entries", good="present", bad="absent", groups=["form"], priority="help", important="extra help", step="marks", sql="""
SELECT r.day, r.entry AS record, r.lesson_at AS happened_at, r.help, r.form, CASE WHEN m.entry IS NULL THEN 'missing' WHEN m.present THEN 'good' ELSE 'bad' END AS result
FROM register r LEFT JOIN marks m ON m.entry = r.entry""")
    steps = Steps("SELECT step, version, body AS sql FROM sql_versions")
    runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at, day, message FROM runs")
    changes = Changes(CHANGES + "decisions")
    copies = {"register": Copy(private=["entry"], day="day"), "forms": Copy()}
    undo = [Setting("forms", "closes_at", {"form": "item"})]
    checks = [StepCheck("marks", "% of pupils present", "SELECT day, 100.0 * avg(CASE WHEN present THEN 1 ELSE 0 END) AS number FROM marks GROUP BY day")]
    does_not_touch, titles = ["web page"], {"marks": "Present or absent", "form": "Form"}
