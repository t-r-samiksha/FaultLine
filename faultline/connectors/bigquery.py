"""The same platform in Google BigQuery, in BigQuery's own SQL. Tested with an emulator, not yet on Google Cloud.

The company's dataset is only read. The pipeline is re-run in a second dataset, only with CREATE TABLE AS SELECT, so it also works in the free
sandbox of BigQuery, which allows no DML. Each query has a limit on the bytes that it may read, and each table that we make ends by itself.

CONNECT_BIGQUERY       project.company_dataset.replay_dataset
CONNECT_BIGQUERY_KEY   the file with the key of a service account that can only read the company's dataset
BIGQUERY_EMULATOR_HOST only for the emulator, on this computer"""
import hashlib
import os
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlsplit

from ..sandbox import SandboxError
from .base import Check, DomainCheck, Fact, LastRun, NotAvailable, PlatformError, PlatformUnavailable, SettingFix, Undo
from .postgres import CURRENT_TIME, describe_error, in_utc, tables_read, without_comments

MAX_BYTES = 200 * 1024 * 1024       # for one query. The free limit is 1 TB in a month
TIMEOUT = 60
NAME = re.compile(r"[a-z][a-z0-9-]{3,60}\.[A-Za-z_]\w{0,200}\.[A-Za-z_]\w{0,200}")
WRITES = ["bigquery.tables.updateData", "bigquery.tables.update", "bigquery.tables.delete"]
HOLDS_TRACKING_NUMBERS = {"shipments", "raw_scans"}
PRIORITY, STEP = "healthcare", "on_time_daily"

ON_TIME = "SELECT promise_date AS day, on_time_pct AS value FROM on_time_daily"
COUNTED = """SELECT d.promise_date AS day, 100 * d.parcels / s.due AS value
FROM on_time_daily d JOIN (SELECT promise_date, count(*) AS due FROM shipments GROUP BY 1) s ON s.promise_date = d.promise_date"""
# metric -> (its query, which records are bad, how shipments join to fct_on_time, where the station is)
METRICS = {"on_time_pct": (ON_TIME, "NOT f.on_time", "JOIN", "f.station_code"),
           "parcels_counted_pct": (COUNTED, "f.tracking_no IS NULL", "LEFT JOIN", "s.dest_station")}
HISTORY = """
WITH clock AS (SELECT DATE(greatest((SELECT max(received_at) FROM raw_scans), (SELECT max(started_at) FROM job_runs))) AS today),
due AS (SELECT max(promise_date) AS day FROM shipments CROSS JOIN clock WHERE promise_date <= today),
numbers AS ({numbers}),
last_run AS (SELECT status FROM job_runs WHERE job = 'on_time_daily' ORDER BY run_id DESC LIMIT 1),
all_days AS (SELECT coalesce(n.day, d.day) AS day, IF(d.day IS NULL OR (SELECT status FROM last_run) = 'success', n.value, NULL) AS value
             FROM numbers n FULL JOIN due d ON d.day = n.day)
SELECT day, value FROM all_days WHERE day > (SELECT DATE_SUB(max(day), INTERVAL {days} DAY) FROM all_days) ORDER BY day"""
SIZE = """
SELECT s.promise_date AS day, 100 * count(x.tracking_no) / count(DISTINCT s.tracking_no) AS number
FROM shipments s LEFT JOIN {step} x ON x.tracking_no = s.tracking_no WHERE s.promise_date IN UNNEST(?) GROUP BY day ORDER BY day"""
SHARE = """
SELECT s.promise_date AS day, coalesce(CAST(x.{column} AS STRING), '(empty)') AS value,
       100 * count(*) / sum(count(*)) OVER (PARTITION BY s.promise_date) AS number
FROM shipments s JOIN {step} x ON x.tracking_no = s.tracking_no WHERE s.promise_date IN UNNEST(?) GROUP BY day, value ORDER BY day, value"""
PERCENT = "SELECT promise_date AS day, 100 * countif(on_time) / count(*) AS number FROM fct_on_time WHERE promise_date IN UNNEST(?) GROUP BY day ORDER BY day"
SHOWN = "SELECT promise_date AS day, on_time_pct AS number FROM on_time_daily WHERE promise_date IN UNNEST(?) ORDER BY day"
RESULTS = """
SELECT s.tracking_no AS record, s.priority, CASE WHEN f.tracking_no IS NULL THEN 'missing' WHEN f.on_time THEN 'good' WHEN NOT f.on_time THEN 'bad' ELSE 'unknown' END AS result
FROM shipments s LEFT JOIN fct_on_time f ON f.tracking_no = s.tracking_no WHERE s.promise_date = ?"""
LOGGED = """
SELECT change_id AS ref, layer, target, summary, before_ref, after_ref, effective_at, TRUE AS logged FROM change_log
WHERE effective_at >= ? AND effective_at < ?
UNION ALL
SELECT CONCAT('unlogged ', m.model, ' v', CAST(m.version AS STRING)), 'code', m.model, CONCAT('Version ', CAST(m.version AS STRING), ' was deployed but is not in the change log'),
       CONCAT('v', CAST(m.version - 1 AS STRING)), CONCAT('v', CAST(m.version AS STRING)), m.deployed_at, FALSE
FROM deployed_models m LEFT JOIN change_log c ON c.layer = 'code' AND c.target = m.model AND c.after_ref = CONCAT('v', CAST(m.version AS STRING))
WHERE m.deployed_at >= ? AND m.deployed_at < ? AND m.version > 1 AND c.change_id IS NULL
ORDER BY effective_at, ref"""
NEW_SETTINGS = """
SELECT * FROM (SELECT table_name, key, setting, value, valid_from, lag(value) OVER (PARTITION BY table_name, key, setting ORDER BY valid_from) AS before
               FROM settings_history)
WHERE before IS NOT NULL AND value <> before AND valid_from >= ? AND valid_from < ? ORDER BY valid_from, table_name, key"""


def library():
    try:
        from google.api_core import exceptions
        from google.cloud import bigquery
    except ImportError:
        raise PlatformUnavailable("The library google-cloud-bigquery is not installed. See requirements-connectors.txt") from None
    return bigquery, exceptions


def emulator() -> str | None:
    """The address of the emulator. It has no logins, so it may only be on this computer or in its own Docker network."""
    host = os.getenv("BIGQUERY_EMULATOR_HOST")
    if host and urlsplit(host).hostname not in ("127.0.0.1", "localhost", "bigquery-emulator"):
        raise PlatformError("BIGQUERY_EMULATOR_HOST must be on this computer")
    return host or None


def open_client(project: str, key: str | None):
    bigquery, _ = library()
    if host := emulator():
        from google.auth.credentials import AnonymousCredentials
        return bigquery.Client(project, credentials=AnonymousCredentials(), client_options={"api_endpoint": host})
    if not key or not os.path.isfile(key):
        raise PlatformUnavailable("There is no key file for BigQuery. See docs/BIGQUERY.md")
    try:
        return bigquery.Client.from_service_account_json(key, project=project)
    except ValueError:
        raise PlatformUnavailable("The key file for BigQuery cannot be used") from None


def as_parameter(bigquery, value):
    """A Python value as a parameter of a query."""
    kinds = {bool: "BOOL", int: "INT64", float: "FLOAT64", str: "STRING", datetime: "TIMESTAMP", date: "DATE"}
    if isinstance(value, (list, tuple)):
        return bigquery.ArrayQueryParameter(None, kinds[type(value[0])] if value else "STRING", list(value))
    return bigquery.ScalarQueryParameter(None, kinds[type(value)], value)


def plain(value):
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    return round(float(value), 4) if isinstance(value, (Decimal, float)) else value


def ask(client, dataset: str, query: str, params: tuple = ()) -> list[dict]:
    """One query. Names without a dataset are tables of this one. BigQuery refuses it when it would read too many bytes."""
    bigquery, exceptions = library()
    config = bigquery.QueryJobConfig(default_dataset=f"{client.project}.{dataset}", maximum_bytes_billed=MAX_BYTES,
                                     query_parameters=[as_parameter(bigquery, value) for value in params])
    try:
        return [dict(row.items()) for row in client.query(query, job_config=config, timeout=TIMEOUT).result(timeout=TIMEOUT)]
    except (exceptions.ServerError, exceptions.RetryError, exceptions.Forbidden, exceptions.Unauthorized, OSError) as error:
        raise PlatformUnavailable(f"BigQuery does not answer ({type(error).__name__})") from None


class BigQueryConnector:
    name, title = "mini_fedex_bigquery", "Demo Parcel Network"
    tested = "Tested with an emulator, not yet on Google Cloud"
    priority_limit, record_words = 10, {"records": "parcels", "good": "on time", "bad": "late"}
    main_metric, metrics, history_tables = "on_time_pct", list(METRICS), ["published_results"]
    run_every, run_grace = None, timedelta(hours=1)

    def __init__(self, url: str | None = None, hold: bool = False):
        address = url or os.getenv("CONNECT_BIGQUERY") or ""
        if not NAME.fullmatch(address):
            raise PlatformUnavailable("Set CONNECT_BIGQUERY to project.company_dataset.replay_dataset")
        project, self.dataset, self.replay = address.split(".")
        if self.dataset == self.replay:
            raise PlatformError("The replay needs its own dataset, not the company's")
        self.client = open_client(project, os.getenv("CONNECT_BIGQUERY_KEY"))
        self._salt = secrets.token_hex(16)
        try:
            if not emulator():
                self._refuse_if_writable()
            self._rows("SELECT 1 FROM shipments LIMIT 1")
        except BaseException:
            self.client.close()
            raise

    def _refuse_if_writable(self) -> None:
        """Ask Google which rights this key has on every table of the company. The emulator has no logins, so there is nothing to ask."""
        _, exceptions = library()
        try:
            for table in self.client.list_tables(self.dataset):
                if found := self.client.test_iam_permissions(table.reference, WRITES).get("permissions"):
                    raise PlatformError(f"This key may change {table.table_id} in BigQuery ({', '.join(sorted(found))}). FAULTLINE needs a read-only key")
        except exceptions.GoogleAPICallError as error:
            raise PlatformUnavailable(f"The rights of this key could not be read ({type(error).__name__})") from None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    @classmethod
    def holding(cls, url: str | None = None):
        return cls(url)

    @classmethod
    def newest_run(cls, url: str | None = None) -> LastRun | None:
        with cls(url) as connector:
            return connector.last_run()

    @classmethod
    def time_now(cls, url: str | None = None) -> datetime:
        return datetime.now(timezone.utc)

    def last_run(self) -> LastRun | None:
        rows = self._rows("SELECT job, run_id, version, status, started_at FROM job_runs WHERE TRUE QUALIFY row_number() OVER (PARTITION BY job ORDER BY run_id DESC) = 1 ORDER BY job")
        return LastRun(key=hashlib.sha256(repr(rows).encode()).hexdigest(), finished=all(row["status"] in ("success", "failed", "skipped") for row in rows),
                       at=max(row["started_at"] for row in rows)) if rows else None

    def _rows(self, query: str, params: tuple = ()) -> list[dict]:
        _, exceptions = library()
        try:
            return ask(self.client, self.dataset, query, params)
        except exceptions.GoogleAPICallError as error:
            raise NotAvailable(f"BigQuery refused a question: {str(error.message)[:200]}") from None

    def _ask(self, query: str, params: tuple = ()) -> Fact:
        request = query.strip() + (f"\n-- parameters: {[plain(v) if not isinstance(v, (list, tuple)) else [plain(x) for x in v] for v in params]}" if params else "")
        try:
            rows = [{name: plain(value) for name, value in row.items()} for row in self._rows(query, params)]
        except NotAvailable as problem:
            return Fact(f"{self.title} BigQuery", f"{request}\n-- not available: {problem}", [])
        return Fact(f"{self.title} BigQuery", request, rows)

    # --- The number ---

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric] + [name for name in METRICS if name != metric]

    def metric_step(self, metric: str) -> str:
        return STEP

    def metric_sql(self, metric: str) -> str:
        return METRICS[metric][0]

    def metric_history(self, metric: str, days: int) -> Fact:
        return self._ask(HISTORY.format(numbers=METRICS[metric][0], days=int(days)))

    def lineage(self, all_versions: bool = False) -> Fact:
        newest = "" if all_versions else " WHERE TRUE QUALIFY row_number() OVER (PARTITION BY model ORDER BY version DESC) = 1"
        query = f"SELECT model, sql_text FROM deployed_models{newest}"
        tables = {table.table_id for table in self.client.list_tables(self.dataset)}
        pairs = {(name, row["model"]) for row in self._rows(query) for name in tables_read(row["sql_text"]) if name in tables and name != row["model"]}
        return Fact(f"{self.title} deployed SQL", query + "\n-- then: table names after FROM and JOIN", [list(pair) for pair in sorted(pairs)])

    def components(self) -> Fact:
        return self._ask("SELECT name, can_alter FROM components ORDER BY name")

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        if step == STEP:
            return [self._one(SHOWN, days, "on-time %", 2, 0.5)]
        shares = {"stg_scans": [("event_type", "% of scans with type {}", True)], "int_journey": [("station_code", "% with station_code {}", True)],
                  "fct_on_time": [("promised_time", "% with promised_time {}", False), ("station_code", "% with station_code {}", True)]}
        if step not in shares:
            return []
        checks = [self._one(SIZE.format(step=step), days, "rows per 100 input records", 2, 0.5)]
        checks += [self._each(SHARE.format(step=step, column=column), days, name, note) for column, name, note in shares[step]]
        return checks + ([self._one(PERCENT, days, "on-time %", 2, 0.5)] if step == "fct_on_time" else [])

    def _one(self, query: str, days: list[date], name: str, min_change: float, floor: float) -> tuple[Fact, list[Check]]:
        fact = self._ask(query, (days,))
        return fact, [Check(name, {date.fromisoformat(row["day"]): row["number"] for row in fact.result if row["number"] is not None}, min_change, floor)]

    def _each(self, query: str, days: list[date], name: str, is_note: bool) -> tuple[Fact, list[Check]]:
        """One check for each value. A value that is absent on a day counts as 0."""
        fact, checks = self._ask(query, (days,)), []
        for value in sorted({row["value"] for row in fact.result}):
            numbers = {date.fromisoformat(row["day"]): 0.0 for row in fact.result}
            numbers |= {date.fromisoformat(row["day"]): row["number"] for row in fact.result if row["value"] == value}
            checks.append(Check(name.format(value), numbers, 2, 0.5, is_note))
        return fact, checks

    # --- The parcels ---

    def _fields(self, metric: str) -> dict[str, str]:
        return {"station_code": METRICS[metric][3], "origin_hub": "s.origin_hub", "service": "s.service", "priority": "s.priority"}

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        _, bad, join, _ = METRICS[metric]
        fields = ", ".join(f"STRUCT('{name}' AS field, {place} AS value)" for name, place in self._fields(metric).items())
        return self._ask(f"""SELECT s.promise_date AS day, g.field, g.value, count(*) AS records, countif({bad}) AS bad, countif({bad} AND s.priority = '{PRIORITY}') AS priority_bad
FROM shipments s {join} fct_on_time f ON f.tracking_no = s.tracking_no CROSS JOIN UNNEST([{fields}]) AS g
WHERE s.promise_date IN UNNEST(?) GROUP BY day, field, value ORDER BY day, field, value""", (days,))

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        first, *others = metrics
        bad = " OR ".join([f"({METRICS[first][1]}{f' AND {self._fields(first)[field]} = ?' if field else ''})"] + [f"({METRICS[name][1]})" for name in others])
        return self._ask(f"SELECT count(DISTINCT s.tracking_no) AS priority_bad FROM shipments s LEFT JOIN fct_on_time f ON f.tracking_no = s.tracking_no\n"
                         f"WHERE s.promise_date = ? AND s.priority = ? AND ({bad})", (day, PRIORITY) + ((value,) if field else ()))

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        _, bad, join, _ = METRICS[metric]
        group = f" AND {self._fields(metric)[field]} = ?" if field else ""
        return self._ask(f"SELECT min(r.event_at) AS first_bad_at FROM shipments s {join} fct_on_time f ON f.tracking_no = s.tracking_no\n"
                         f"JOIN raw_scans r ON r.tracking_no = s.tracking_no WHERE s.promise_date = ? AND {bad}{group}", (day,) + ((value,) if field else ()))

    def records_due(self, day: date) -> Fact:
        return self._ask("SELECT priority, count(*) AS records FROM shipments WHERE promise_date = ? GROUP BY priority ORDER BY priority", (day,))

    def record_results_sql(self) -> str:
        return RESULTS

    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        return None, []         # not written for BigQuery yet

    # --- The changes ---

    def changes(self, since: datetime, until: datetime) -> Fact:
        fact, found = self._ask(LOGGED, (since, until, since, until)), self._ask(NEW_SETTINGS, (since, until))
        ran = self._newest_versions()
        for row in fact.result:
            number = re.fullmatch(r"v(\d+)", row["after_ref"] or "")
            row["ran"] = int(number[1]) <= ran[row["target"]] if row["layer"] == "code" and number and row["target"] in ran else None
        for new in found.result:
            target = f"{new['table_name']}.{new['key']}.{new['setting']}"
            entry = next((row for row in fact.result if row["layer"] == "config" and row["target"] == target and row["after_ref"] in (None, new["value"])), None)
            if entry is None:
                entry = {"ref": f"unlogged {target}", "layer": "config", "target": target, "summary": f"{target} was changed but is not in the change log",
                         "after_ref": new["value"], "effective_at": new["valid_from"], "logged": False, "ran": None}
                fact.result.append(entry)
            entry |= {"before_ref": new["before"], "setting": [new["table_name"], new["key"], new["setting"], new["valid_from"]]}
        fact.request += f"\n-- and:\n{found.request}\n-- ran: compared with the version of each job in its newest run"
        fact.result.sort(key=lambda row: (datetime.fromisoformat(row["effective_at"]), row["ref"]))
        return fact

    def _newest_versions(self) -> dict[str, int]:
        return {row["job"]: row["version"] for row in self._rows("SELECT job, version FROM job_runs WHERE TRUE QUALIFY row_number() OVER (PARTITION BY job ORDER BY run_id DESC) = 1")}

    def kept_versions(self) -> Fact:
        return self._ask("SELECT 'code' AS kind, count(DISTINCT model) AS things, count(*) AS versions FROM deployed_models\nUNION ALL\n"
                         "SELECT 'config', count(DISTINCT CONCAT(table_name, key, setting)), count(*) FROM settings_history")

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask("SELECT job, status, started_at, finished_at, log_text FROM job_runs WHERE started_at >= ? AND started_at < ? ORDER BY run_id", (since, until))
        for row in fact.result:
            line = next((part for part in (row.pop("log_text") or "").splitlines() if part.startswith("ERROR")), None)
            row["error"] = describe_error(line, None) if line else None
        return fact

    def code_that_ran(self) -> dict[str, str]:
        ran = self._newest_versions()
        rows = self._rows("SELECT model, version, sql_text FROM deployed_models ORDER BY model, version")
        return {row["model"]: row["sql_text"] for row in rows if row["version"] <= ran.get(row["model"], row["version"])}

    def uses_current_time(self, code: str) -> bool:
        return bool(CURRENT_TIME.search(without_comments(code)) or re.search(r"\bcurrent_datetime\b", without_comments(code), re.IGNORECASE))

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """A repair is a SELECT that gives the whole table as it was, because the free BigQuery allows no UPDATE."""
        before, after = change["before_ref"], change["after_ref"]
        if change["layer"] == "code":
            code = {f"v{row['version']}": row["sql_text"] for row in self._rows("SELECT version, sql_text FROM deployed_models WHERE model = ?", (change["target"],))}
            if before not in code or after not in code:
                return None, f"The earlier version {before} of {change['target']} is no longer stored", None
            if self.uses_current_time(code[before]) or self.uses_current_time(code[after]):
                return None, f"Not reliably replayable: {change['target']} uses the current time", None
            return Undo(f"Run {change['target']} {before} instead of {after}", change["target"], code[before], int(after[1:])), "", None
        if change.get("setting"):
            table, key, setting, valid_from = change["setting"]
            return Undo(f"Use {before} instead of {after}", "settings_history",
                        "SELECT * REPLACE (IF(table_name = ? AND key = ? AND setting = ? AND valid_from = ?, ?, value) AS value) FROM settings_history",
                        params=(table, key, setting, datetime.fromisoformat(valid_from), before),
                        setting=SettingFix(f"settings/{table}/{key}/{setting}", after, before, in_utc(valid_from))), "", None
        if change["layer"] == "network" and change["target"] == "raw_scans.station_code" and before and after:
            old, new = ([code.strip() for code in ref.split(",") if code.strip()] for ref in (before, after))
            fact = self._ask("SELECT count(*) AS scans, countif(s.dest_station NOT IN UNNEST(?)) AS without_original FROM raw_scans r JOIN shipments s ON s.tracking_no = r.tracking_no\n"
                             "WHERE r.station_code IN UNNEST(?) AND s.promise_date IN UNNEST(?)", (old + new, new, days))
            if not fact.result or fact.result[0]["without_original"]:
                return None, "Some scans have no matching original station, so the old codes cannot be restored", fact
            return Undo(f"Put back {', '.join(old)} instead of {', '.join(new)}", "raw_scans",
                        "SELECT r.* REPLACE (IF(r.station_code IN UNNEST(?), coalesce(s.dest_station, r.station_code), r.station_code) AS station_code)\n"
                        "FROM raw_scans r LEFT JOIN shipments s ON s.tracking_no = r.tracking_no", params=(new,)), "", fact
        return None, "This kind of change cannot be undone in BigQuery yet", None

    def setting_now(self, file: str) -> str | None:
        table, _, rest = file.removeprefix("settings/").partition("/")
        key, _, setting = rest.rpartition("/")
        rows = self._rows("SELECT value FROM settings_history WHERE table_name = ? AND key = ? AND setting = ? ORDER BY valid_from DESC LIMIT 1", (table, key, setting))
        return rows[0]["value"] if rows else None

    # --- The sandbox ---

    def masked_copy(self, table: str, days: list[date]) -> tuple[str, tuple]:
        """A SELECT with replaced record IDs. BigQuery makes the copy itself, so no row passes through this program."""
        names = {field.name for field in self.client.get_table(f"{self.client.project}.{self.dataset}.{table}").schema}
        source = f"`{self.client.project}.{self.dataset}.{table}`"
        if table not in HOLDS_TRACKING_NUMBERS:
            return f"SELECT * FROM {source}", ()
        if "tracking_no" not in names:
            raise NotAvailable(f"The tracking number of {table} cannot be found, so its rows are not safe to copy")
        return (f"SELECT * REPLACE (CONCAT('P', TO_HEX(MD5(CONCAT(?, tracking_no)))) AS tracking_no) FROM {source}\nWHERE tracking_no IN "
                f"(SELECT tracking_no FROM `{self.client.project}.{self.dataset}.shipments` WHERE promise_date IN UNNEST(?))", (self._salt, days))

    def open_sandbox(self) -> "BigQuerySandbox":
        return BigQuerySandbox(self.client, self.replay)


def with_tables(query: str, names: dict[str, str]) -> str:
    """Put the full name of our copy in place of each table name after FROM or JOIN. A name that the query defines itself stays."""
    own = {name.lower() for name in re.findall(r"(?:\bWITH|,)\s*(\w+)\s+AS\s*\(", without_comments(query), re.IGNORECASE)}

    def change(found):
        name = found[2]
        return f"{found[1]}`{names[name]}`" if name in names and name.lower() not in own else found[0]
    return re.sub(r"(\b(?:FROM|JOIN)\s+)`?(\w+)`?(?![\w`]|\s*[.(])", change, query, flags=re.IGNORECASE)


class BigQuerySandbox:
    """Tables in the replay dataset, with a random name for each investigation. All are deleted at the end, and end by themselves after an hour."""

    def __init__(self, client, dataset: str):
        self.client, self.dataset, self.id, self.made, self.inputs = client, dataset, secrets.token_hex(5), [], {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._delete(self.made)
        self.made = []

    def _delete(self, tables: list[str]) -> None:
        for table in tables:
            self.client.delete_table(table, not_found_ok=True)

    def _make(self, name: str, select: str, params: tuple = ()) -> str:
        """CREATE TABLE AS SELECT. The brackets make BigQuery refuse anything that is not one SELECT."""
        full = f"{self.client.project}.{self.dataset}.r{self.id}_{name}"
        self.made.append(full)
        # The emulator does not know this option
        ends = "" if emulator() else " OPTIONS (expiration_timestamp = TIMESTAMP_ADD(CURRENT_TIMESTAMP(), INTERVAL 1 HOUR))"
        ask(self.client, self.dataset, f"CREATE TABLE `{full}`{ends} AS (\n{select}\n)", params)
        return full

    def load(self, connector, tables: list[str], days: list[date]) -> Fact:
        counts = []
        try:
            for table in tables:
                self.inputs[table] = self._make(f"in_{table}", *connector.masked_copy(table, days))
                counts.append({"table": table, "rows": ask(self.client, self.dataset, f"SELECT count(*) AS n FROM `{self.inputs[table]}`")[0]["n"]})
        except library()[1].GoogleAPICallError as error:
            raise SandboxError(f"{table} could not be copied: {str(error.message)[:200]}") from None
        return Fact(f"{connector.title} BigQuery", f"Copy raw tables to the dataset {self.dataset} for {[d.isoformat() for d in days]}, record IDs replaced", counts)

    def load_needed(self, undos) -> list[Fact]:
        return []               # no other system is read together with this one

    def run(self, steps: list[tuple[str, str]], repairs: list[Undo], metrics: dict[str, str], records: str, day: date) -> tuple[dict[str, dict[date, float]], list | None]:
        """Run the pipeline once, with its own table for each step and for each repaired input. Then delete them."""
        names, step, number, before = dict(self.inputs), None, secrets.token_hex(3), len(self.made)
        _, exceptions = library()
        try:
            for place, repair in enumerate(repairs):
                names[repair.name] = self._make(f"{number}_fix{place}_{repair.name}", with_tables(repair.sql, names), repair.params)
            for step, select in steps:
                names[step] = self._make(f"{number}_{step}", with_tables(select, names))
            step = None
            histories = {name: {row["day"]: float(row["value"]) for row in ask(self.client, self.dataset, with_tables(query, names)) if row["value"] is not None}
                         for name, query in metrics.items()}
            try:
                return histories, [tuple(row.values()) for row in ask(self.client, self.dataset, with_tables(records, names), (day,))]
            except exceptions.GoogleAPICallError:
                return histories, None
        except exceptions.GoogleAPICallError as error:
            raise SandboxError(type(error).__name__, step, f"ERROR: {str(error.message).splitlines()[0][:300]}") from None
        except PlatformError as error:
            raise SandboxError(str(error), step) from None
        finally:
            self._delete(self.made[before:])
            del self.made[before:]
