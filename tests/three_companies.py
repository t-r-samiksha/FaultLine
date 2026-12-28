"""Three invented companies that have nothing in common, as they are without FAULTLINE: a tea shop, a hospital laboratory and a school.

Each has its own tables and SQL. The newest run builds only the newest day again. Their connectors are in three_connectors.py."""
import random
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import psycopg

from faultline.connectors.duck import Database
from fleet import OWNER_URL

DAY = date(2029, 5, 16)                 # a Wednesday
NIGHT = datetime(2029, 5, 17, 1, tzinfo=timezone.utc)
DAYS = [DAY - timedelta(days=n) for n in range(63, -1, -1)]
RELEASES = "(ref text, layer text, target text, summary text, before_ref text, after_ref text, went_live timestamptz, item text)"


def at(day: date, hour: float) -> datetime:
    return datetime.combine(day, time(), timezone.utc) + timedelta(minutes=round(hour * 60))


class Company:
    """What all three do in the same way: keep versions, write a change log, and run their steps in order."""
    log = "releases"                    # its tables, with their schemas
    versions, runs = "sql_versions", "runs"
    steps: dict[str, str]
    build = ""                          # the schema in which the steps build, with its dot

    def deploy(self, step: str, body: str, ref: str | None = None, summary: str = "", when: datetime = NIGHT - timedelta(hours=8)) -> None:
        with self.open() as conn:
            version = conn.execute(f"SELECT coalesce(max(version), 0) + 1 FROM {self.versions} WHERE step = %s", (step,)).fetchone()[0]
            conn.execute(f"INSERT INTO {self.versions} VALUES (%s, %s, %s)", (step, version, body))
        if ref:
            self.write(ref, "code", step, summary, str(version - 1), str(version), when)

    def write(self, ref, layer, target, summary, before, after, when, item=None) -> None:
        with self.open() as conn:
            conn.execute(f"INSERT INTO {self.log} VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (ref, layer, target, summary, before, after, when, item))

    def run(self) -> None:
        with self.open() as conn:
            number = conn.execute(f"SELECT coalesce(max(run_no), 0) + 1 FROM {self.runs}").fetchone()[0]
            start = NIGHT + timedelta(minutes=10 * number)
            for i, step in enumerate(self.steps):
                version, body = conn.execute(f"SELECT version, body FROM {self.versions} WHERE step = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()
                if number == 1:
                    conn.execute(f"CREATE TABLE {self.build}{step} AS {body}")
                else:
                    conn.execute(f"DELETE FROM {self.build}{step} WHERE day = '{DAY}'")
                    conn.execute(f"INSERT INTO {self.build}{step} SELECT * FROM ({body}) fresh WHERE day = '{DAY}'")
                conn.execute(f"INSERT INTO {self.runs} VALUES (%s, %s, %s, 'success', %s, %s, %s, NULL)", (number, step, version, start + timedelta(seconds=i), start + timedelta(seconds=i + 1), DAY))

    def start(self) -> None:
        for step, body in self.steps.items():
            self.deploy(step, body)
        self.write("W-1", "infra", "web page", "New colours on the web page", None, None, NIGHT - timedelta(hours=30))
        self.run()

    def value(self) -> float:
        with self.open() as conn:
            return float(conn.execute(f"SELECT value FROM {self.build}{list(self.steps)[-1]} WHERE day = '{DAY}'").fetchone()[0])


class OnPostgres(Company):
    schemas: list[str]

    def open(self):
        return psycopg.connect(OWNER_URL, options=f"-c search_path={','.join(self.schemas)} -c timezone=UTC")

    def __init__(self):
        with self.open() as conn:
            for schema in self.schemas:
                conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE; CREATE SCHEMA {schema}; GRANT USAGE ON SCHEMA {schema} TO faultline_reader; ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT SELECT ON TABLES TO faultline_reader")
            conn.execute(f"CREATE TABLE {self.versions} (step text, version int, body text); CREATE TABLE {self.log} {RELEASES}")
            conn.execute(f"CREATE TABLE {self.runs} (run_no int, step text, version int, status text, started_at timestamptz, finished_at timestamptz, day date, message text)")
            self.fill(conn, random.Random(3))
        self.start()

    def remove(self) -> None:
        with self.open() as conn:
            for schema in self.schemas:
                conn.execute(f"DROP SCHEMA {schema} CASCADE")

    def many(self, conn, table: str, rows: list[tuple]) -> None:
        with conn.cursor().copy(f"COPY {table} FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)


# --- A tea shop. One schema. Its number is money: revenue for each day. Its SQL is in a Git repository. ---

class TeaShop(OnPostgres):
    schemas = ["tea_shop"]
    steps = {
        "in_euro": "SELECT o.day, o.order_no, round(o.amount * r.to_eur, 2) AS euros FROM orders o JOIN rates r ON r.currency = o.currency",
        "paid_orders": "SELECT e.day, e.order_no, e.euros, w.means_paid AS paid FROM in_euro e JOIN payments p ON p.order_no = e.order_no JOIN payment_words w ON w.word = p.state",
        "revenue": "SELECT day, sum(CASE WHEN paid THEN euros ELSE 0 END) AS value FROM paid_orders GROUP BY day"}
    ONE_WORD = "SELECT e.day, e.order_no, e.euros, p.state = 'paid' AS paid FROM in_euro e JOIN payments p ON p.order_no = e.order_no"
    NO_POUNDS = "SELECT e.day, e.order_no, e.euros, w.means_paid AND o.currency <> 'GBP' AS paid FROM in_euro e JOIN orders o ON o.order_no = e.order_no JOIN payments p ON p.order_no = e.order_no JOIN payment_words w ON w.word = p.state"

    def __init__(self, repository: Path):
        self.repository = repository
        super().__init__()
        (repository / "sql").mkdir(parents=True)
        self.git("init", "--quiet", "--initial-branch=main")
        for step, body in self.steps.items():
            self.commit(step, body, f"Add {step}")

    def git(self, *words: str) -> str:
        return subprocess.run(["git", "-C", str(self.repository), "-c", "user.name=Lena", "-c", "user.email=lena@example.com", "-c", "core.autocrlf=false", *words], check=True, capture_output=True, text=True).stdout

    def commit(self, step: str, body: str, message: str) -> None:
        (self.repository / f"sql/{step}.sql").write_text(body + "\n", encoding="utf-8", newline="\n")
        self.git("add", "."), self.git("commit", "--quiet", "-m", message)

    def fill(self, conn, rnd) -> None:
        conn.execute("CREATE TABLE orders (order_no text, day date, ordered_at timestamptz, country text, buyer text, currency text, amount numeric)")
        conn.execute("CREATE TABLE payments (order_no text, state text, method text); CREATE TABLE payment_words (word text, means_paid boolean); CREATE TABLE rates (currency text, to_eur numeric)")
        conn.execute("INSERT INTO payment_words VALUES ('paid', true), ('settled', true), ('refused', false); INSERT INTO rates VALUES ('EUR', 1), ('GBP', 1.2)")
        orders, payments = [], []
        for day in DAYS:
            for _ in range(300 + rnd.randint(-6, 6)):
                number, pound = f"T{len(orders):06d}", rnd.random() < .3
                orders.append((number, day, at(day, rnd.uniform(6, 22)), "Ireland" if not pound else "Britain", rnd.choices(["home", "cafe"], [95, 5])[0], "GBP" if pound else "EUR", round(rnd.uniform(18, 26), 2)))
                payments.append((number, "refused" if rnd.random() < .02 else "paid", rnd.choices(["card", "bank transfer"], [6, 4])[0]))
        self.many(conn, "orders", orders), self.many(conn, "payments", payments)

    def first_half(self) -> None:
        """The bank sends another word for the same thing."""
        with self.open() as conn:
            conn.execute(f"UPDATE payments p SET state = 'settled' FROM orders o WHERE o.order_no = p.order_no AND o.day = '{DAY}' AND p.method = 'bank transfer' AND p.state = 'paid'")
        self.write("TEA-1", "source", "payments", "The bank now writes settled instead of paid", "paid", "settled", at(DAY, 0))

    def second_half(self) -> None:
        self.deploy("paid_orders", self.ONE_WORD, "TEA-2", "Read the payment state directly")
        self.commit("paid_orders", self.ONE_WORD, "Read the payment state directly (TEA-2)")

    def one_mistake(self) -> None:
        self.deploy("paid_orders", self.NO_POUNDS, "TEA-3", "Orders in pounds wait for the new rate")
        self.commit("paid_orders", self.NO_POUNDS, "Orders in pounds wait for the new rate (TEA-3)")

    def apply(self, handed: dict, patch: str) -> None:
        """With Git: exactly the commands that the page shows, except the push."""
        (self.repository / f"{handed['incident_id']}.patch").write_text(patch, encoding="utf-8", newline="\n")
        way = handed["with_git"]
        for words in ([*command.split()] for command in way["commands"] if command.startswith("git ") and " commit " not in command and " push " not in command):
            self.git(*words[1:])
        self.git("commit", "--quiet", "-m", way["message"])
        self.deploy("paid_orders", (self.repository / way["path"]).read_text(encoding="utf-8").rstrip("\n"), "TEA-9", way["message"], NIGHT + timedelta(minutes=5))


# --- A hospital laboratory. Two schemas. Its number is a duration: the average wait. Its settings keep every earlier value. ---

class Laboratory(OnPostgres):
    schemas = ["lab_desk", "lab_facts"]
    log, versions, runs, build = "lab_desk.diary", "lab_facts.sql_versions", "lab_facts.runs", "lab_facts."
    steps = {
        "waits": """SELECT s.day, s.sample_no, s.ward, extract(epoch FROM s.ready_at - CASE WHEN w.value LIKE 'arriv%' THEN s.arrived_at ELSE s.taken_at END) / 60 AS minutes
FROM lab_desk.samples s JOIN LATERAL (SELECT value FROM lab_desk.settings h WHERE h.ward = s.ward AND h.name = 'count_from' AND h.valid_from <= s.taken_at ORDER BY h.valid_from DESC LIMIT 1) w ON true""",
        "in_time": "SELECT day, sample_no, minutes, minutes <= 90 AS quick FROM lab_facts.waits",
        "average_wait": "SELECT day, avg(minutes) AS value FROM lab_facts.in_time GROUP BY day"}
    EXACT_WORD = steps["waits"].replace("LIKE 'arriv%'", "= 'arrived'")

    def fill(self, conn, rnd) -> None:
        conn.execute("CREATE TABLE lab_desk.samples (sample_no text, day date, taken_at timestamptz, arrived_at timestamptz, ready_at timestamptz, ward text, urgency text)")
        conn.execute("CREATE TABLE lab_desk.settings (ward text, name text, value text, valid_from timestamptz)")
        rows = []
        for day in DAYS:
            for _ in range(200 + rnd.randint(-5, 5)):
                taken = at(day, rnd.uniform(5, 20))
                arrived = taken + timedelta(minutes=rnd.randint(50, 70))
                rows.append((f"S{len(rows):06d}", day, taken, arrived, arrived + timedelta(minutes=rnd.randint(40, 60)), rnd.choice(["North", "South", "East"]), rnd.choices(["planned", "emergency"], [95, 5])[0]))
        self.many(conn, "lab_desk.samples", rows)
        conn.execute("INSERT INTO lab_desk.settings SELECT w, 'count_from', 'arrived', '2029-01-01' FROM unnest(ARRAY['North', 'South', 'East']) w")

    def set(self, value: str, ref: str, when: datetime) -> None:
        with self.open() as conn:
            before = conn.execute("SELECT value FROM lab_desk.settings WHERE ward = 'North' ORDER BY valid_from DESC LIMIT 1").fetchone()[0]
            conn.execute("INSERT INTO lab_desk.settings VALUES ('North', 'count_from', %s, %s)", (value, when))
        self.write(ref, "config", "settings.North.count_from", f"Ward North counts from: {value}", before, value, when, "North")

    def first_half(self) -> None:
        self.set("arrival", "LAB-1", at(DAY, 0))        # another spelling

    def second_half(self) -> None:
        self.deploy("waits", self.EXACT_WORD, "LAB-2", "Compare the setting exactly")

    def one_mistake(self) -> None:
        self.set("taken", "LAB-3", at(DAY, 0))

    def apply(self, handed: dict, patch: str) -> None:
        """By hand: a person reads the page and types it in."""
        text = handed["by_hand"]["text"]
        if handed["kind"] == "sql":
            return self.deploy("waits", text, "LAB-9", handed["title"], NIGHT + timedelta(minutes=5))
        with self.open() as conn:
            conn.execute("UPDATE lab_desk.settings SET value = %s WHERE ward = 'North' AND valid_from = %s", (text, at(DAY, 0)))


# --- A school. A DuckDB file, no server. Its number is a rate from 0 to 1: how many pupils were there. ---

class School(Company):
    log = "decisions"
    steps = {
        "marks": "SELECT r.day, r.entry, r.mark IN ('P', 'L') AND r.seen_at <= f.closes_at AS present FROM register r JOIN forms f ON f.form = r.form",
        "presence": "SELECT day, avg(CASE WHEN present THEN 1.0 ELSE 0.0 END) AS value FROM marks GROUP BY day"}
    ONE_TIME = "SELECT r.day, r.entry, r.mark IN ('P', 'L') AND r.seen_at <= (SELECT min(closes_at) FROM forms) AS present FROM register r"
    ONLY_P = "SELECT r.day, r.entry, r.mark = 'P' AND r.seen_at <= f.closes_at AS present FROM register r JOIN forms f ON f.form = r.form"

    def __init__(self, file: Path):
        self.file = file
        with self.open() as conn:
            conn.execute("CREATE SCHEMA school")
        with self.open() as conn:
            conn.execute("CREATE TABLE sql_versions (step text, version integer, body text)")
            conn.execute(f"CREATE TABLE decisions {RELEASES}")
            conn.execute("CREATE TABLE runs (run_no integer, step text, version integer, status text, started_at timestamptz, finished_at timestamptz, day date, message text)")
            conn.execute("CREATE TABLE register (entry text, day date, form text, lesson_at timestamptz, seen_at time, mark text, help text)")
            conn.execute("CREATE TABLE forms (form text, closes_at time)")
            rnd, rows = random.Random(5), []
            for day in DAYS:
                for pupil in range(240):
                    form = f"Form {pupil % 4 + 1}"
                    minute = rnd.randint(20, 50) if form != "Form 1" else rnd.randint(0, 4)        # form 1 begins early
                    mark = "A" if rnd.random() < .05 else "L" if rnd.random() < .12 else "P"
                    rows.append((f"E{len(rows):06d}", day, form, at(day, 8), f"{'08' if form != 'Form 1' else '07'}:{minute:02d}", mark, "none" if pupil % 20 else "extra help"))
            part = file.with_suffix(".csv")
            part.write_text("\n".join(",".join(map(str, row)) for row in rows), encoding="utf-8")
            conn.execute(f"COPY register FROM '{part.as_posix()}' (HEADER false)")
            part.unlink()
            conn.execute("INSERT INTO forms VALUES ('Form 1', '09:00'), ('Form 2', '09:00'), ('Form 3', '09:00'), ('Form 4', '09:00')")
        self.start()

    def open(self):
        """The file can be busy for a moment while somebody reads it."""
        import time as clock
        for _ in range(200):
            try:
                exists = self.file.exists()
                return Database(str(self.file), "school" if exists else None, read_only=False)
            except Exception as problem:
                if "being used" not in str(problem) and "lock" not in str(problem).lower() and "different configuration" not in str(problem):
                    raise
                clock.sleep(.1)
        raise AssertionError("The file stayed busy")

    def remove(self) -> None:
        pass                            # the file is in the test's own folder

    def first_half(self) -> None:
        """Form 1 begins early, so its list closes early. Its pupils are there long before."""
        with self.open() as conn:
            conn.execute("UPDATE forms SET closes_at = '08:10' WHERE form = 'Form 1'")
        self.write("SCH-1", "config", "forms.Form 1.closes_at", "The list of form 1 closes earlier", "09:00:00", "08:10:00", at(DAY, 0), "Form 1")

    def second_half(self) -> None:
        self.deploy("marks", self.ONE_TIME, "SCH-2", "All forms have one closing time")

    def one_mistake(self) -> None:
        self.deploy("marks", self.ONLY_P, "SCH-3", "Count only the mark P")

    def apply(self, handed: dict, patch: str) -> None:
        text = handed["by_hand"]["text"]
        if handed["kind"] == "sql":
            return self.deploy("marks", text, "SCH-9", handed["title"], NIGHT + timedelta(minutes=5))
        with self.open() as conn:
            conn.execute("UPDATE forms SET closes_at = CAST(%s AS time) WHERE form = 'Form 1'", (text,))
