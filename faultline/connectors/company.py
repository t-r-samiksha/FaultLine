"""The short way to connect a company. It says what it has, and this file writes the queries.

    class Shop(SqlCompany):                 # or DuckDbCompany for a DuckDB file
        name, title, schemas = "shop", "Example Shop", ["shop"]
        number  = TheNumber(...)            # the number that people look at
        records = Records(...)              # one row for each record behind it, with its result
        steps, runs, changes = Steps(...), Runs(...), Changes(...)
        copies  = {"orders": Copy(...)}     # what may go to the sandbox, and which columns are private

The number of bad records, their groups, the first bad one, the impact and the history all come from `number` and `records`.
Every SQL text is written as it runs in the company's database. A % needs no special care. %s stands only where the text below says so.
A class can still replace any function of base.py, for a special case."""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Iterator

from ..formats import Layer
from .base import Check, DomainCheck, Fact, NotAvailable, Number, PlatformError, SettingFix, Undo
from .duck import DuckDbConnector
from .postgres import PostgresConnector, describe_error

COUNTED = "counted_pct"         # the share of the records that have any result. It falls when records disappear


@dataclass
class TheNumber:
    name: str                   # its ID, such as revenue
    title: str                  # as people call it
    step: str                   # the pipeline step that makes it
    sql: str                    # day, value
    kind: str = "percent"       # percent, rate, count, amount or duration
    unit: str | None = None
    bad: str = "lower"          # in which direction it gets worse: lower or higher


@dataclass
class Records:
    """One row for each record that is due, also when it has no result yet."""
    word: str                   # such as orders
    good: str                   # what a good result is called, and a bad one
    bad: str
    sql: str                    # day, record, result (good, bad or missing), happened_at, and the columns named below
    groups: list[str] = field(default_factory=list)     # columns that bad records could have in common
    priority: str | None = None         # a column, such as the kind of customer
    important: str | None = None        # the value of that column which matters most
    value: str | None = None            # what the record adds to the number, such as its price
    step: str | None = None             # the step that gives each record its result. Default: the step of the number


@dataclass
class Steps:
    sql: str                    # step, version, sql: every version that is kept


@dataclass
class Runs:
    sql: str                    # run, step, version, status, started_at, finished_at. Optional: message, account, day (the newest day that the run counted)
    success: str = "success"    # the words of the company for the state of a step
    failed: str = "failed"
    ended: tuple[str, ...] = ("success", "failed", "skipped")


@dataclass
class Changes:
    sql: str                    # ref, layer, target, summary, before_ref, after_ref, effective_at. More columns are kept for `undo`


@dataclass
class Notes:
    sql: str                    # ref, at, author, text


@dataclass
class Published:
    """The numbers as each run has published them, if the company keeps them."""
    sql: str                    # day, run, value


@dataclass
class Copy:
    """A source table that may go to the sandbox. The private columns are replaced, and equal values stay equal."""
    private: list[str] = field(default_factory=list)
    day: str | None = None      # the column with the day, to copy only the days that are needed
    where: str | None = None    # or a condition in which %s is the list of days. With neither, the whole table is copied


@dataclass
class StepCheck:
    """A measurement of one step for each day. It shows where the number goes wrong first."""
    step: str
    name: str
    sql: str                    # day, number
    min_change: float = 2       # smaller changes are ignored
    floor: float = 0.5          # the smallest normal change from day to day


@dataclass
class Question:
    """Only the company can ask this about its bad records, such as "did the bank refuse them?". More than half must be explained."""
    name: str
    sql: str                    # one row: bad, explained. %s is the day
    text: str                   # such as "The bank refused {explained} of {bad} orders"
    finding: str                # what it means
    real: bool | None = None    # True: the records really are bad. False: the source data is wrong


@dataclass
class ReplaceValue:
    """Undo a change of the source data: put the old value back in one column. old and new are columns of `changes`."""
    layer: str
    table: str
    column: str
    old: str = "before_ref"
    new: str = "after_ref"

    def make(self, company, change: dict) -> Undo | None:
        if None in (change.get(self.old), change.get(self.new)):
            return None
        return Undo(f"Use {change[self.old]} again instead of {change[self.new]}", self.table,
                    f"UPDATE {self.table} SET {self.column} = %s WHERE {self.column} = %s", params=(change[self.old], change[self.new]))


@dataclass
class Setting:
    """Undo a change of one setting. keys: which row it is, as {column of the table: column of `changes`}."""
    table: str
    column: str
    keys: dict[str, str]
    layer: str = "config"
    as_text: str | None = None  # how to write the value of the column as `changes` writes it, if that is different
    since: str | None = None    # the column with the time from which a value counts, if the table keeps every earlier value too

    def make(self, company, change: dict) -> Undo | None:
        keys = [change.get(name) for name in self.keys.values()]
        if None in (*keys, change.get("before_ref"), change.get("after_ref")):
            return None
        where, which = " AND ".join(f"{column} = %s" for column in [*self.keys, self.column]), (*keys, change["after_ref"])
        if self.since:          # the same value of an earlier time stays as it is
            where, which = f"{where} AND {self.since} = (SELECT max({self.since}) FROM {self.table} WHERE {where})", which * 2
        file = "/".join(["settings", self.table, self.column, *map(str, keys)])
        return Undo(f"Set {self.column} of {' '.join(map(str, keys))} to {change['before_ref']} again instead of {change['after_ref']}", self.table,
                    f"UPDATE {self.table} SET {self.column} = %s WHERE {where}", params=(change["before_ref"], *which),
                    changes_shape=bool(change.get("newest")),       # of two changes of one setting, the newer one is undone first
                    setting=SettingFix(file, str(change["after_ref"]), str(change["before_ref"]), change["effective_at"]))

    def now(self, company, file: str) -> str | None:
        parts = file.split("/")
        if parts[:3] != ["settings", self.table, self.column] or len(parts) != 3 + len(self.keys):
            return None
        row = company.conn.execute(company._safe(f"SELECT {self.as_text or self.column} FROM {self.table} WHERE ") + " AND ".join(f"{column} = %s" for column in self.keys) + (f" ORDER BY {self.since} DESC LIMIT 1" if self.since else ""), tuple(parts[3:])).fetchone()
        return None if row is None else str(row[0])


@dataclass
class ChangedColumn:
    """Undo a new name or a new type of a source column. target is the table. before_ref and after_ref are `name`, or `name type`."""
    layer: str = "schema"

    def make(self, company, change: dict) -> Undo | None:
        table = re.fullmatch(r"\w+(\.\w+)?", change["target"])
        old, new = (re.fullmatch(r"(\w+)(?: ([a-z][a-z ]*(?:\(\d+(?:, ?\d+)?\))?))?", str(change.get(ref) or "")) for ref in ("before_ref", "after_ref"))
        if not (table and old and new):
            return None
        if old[1] != new[1]:
            return Undo(f"Name the column {old[1]} again instead of {new[1]}", table[0], f"ALTER TABLE {table[0]} RENAME COLUMN {quoted(new[1])} TO {quoted(old[1])}", changes_shape=True)
        if not old[2] or old[2] == new[2]:
            return None
        return Undo(f"Store {old[1]} as {old[2]} again", table[0], f"ALTER TABLE {table[0]} ALTER COLUMN {quoted(old[1])} TYPE {old[2]} USING {quoted(old[1])}::{old[2]}", changes_shape=True)


NEEDED = {"number": TheNumber, "records": Records, "steps": Steps, "runs": Runs, "changes": Changes}
COLUMNS = {"number": ["day", "value"], "records": ["day", "record", "result", "happened_at"], "steps": ["step", "version", "sql"],
           "runs": ["run", "step", "version", "status", "started_at", "finished_at"], "changes": ["ref", "layer", "target", "summary", "before_ref", "after_ref", "effective_at"],
           "published": ["day", "run", "value"], "notes": ["ref", "at", "author", "text"]}
LAYERS = {layer.value for layer in Layer}
ALSO_FUNCTIONS = ("schemas", "changes", "undo", "notes")    # a company says these, and base.py has a function of the same name


class Described:
    """Answers every question of base.py from what the company says about itself."""
    said: dict = {}                         # what the company wrote under the names in ALSO_FUNCTIONS
    number: TheNumber
    records: Records
    steps: Steps
    runs: Runs
    copies: dict[str, Copy] = {}
    checks: list[StepCheck] = []
    questions: list[Question] = []
    published: Published | None = None
    does_not_touch: list[str] = []          # targets of changes that cannot alter what the pipeline reads, such as "prices"
    titles: dict[str, str] = {}             # plain words for steps and columns
    history: list[str] = []                 # tables that only grow and keep earlier results
    priority_limit = 10

    def __init_subclass__(cls, **more):
        """The names that the engine expects, from what the company said. A part that is missing is named at once."""
        super().__init_subclass__(**more)
        cls.said = dict(cls.said)
        for name in ALSO_FUNCTIONS:
            if name in cls.__dict__ and not callable(cls.__dict__[name]) and not isinstance(cls.__dict__[name], classmethod):
                cls.said[name] = cls.__dict__[name]
                delattr(cls, name)          # so that the function of the same name is there again
        found = {name: cls.said.get(name) or getattr(cls, name, None) for name in NEEDED}
        if not any(isinstance(found[name], kind) for name, kind in NEEDED.items()):
            return                          # a base class
        wrong = [name for name, kind in NEEDED.items() if not isinstance(found[name], kind)]
        if wrong or not cls.copies:
            raise PlatformError(f"{cls.__name__} does not say yet: {', '.join(wrong + ([] if cls.copies else ['copies']))}. The guide says what each one is")
        number, records = cls.number, cls.records
        cls.main_metric, cls.metrics = number.name, [number.name, COUNTED]
        cls.numbers = {number.name: Number(number.kind, number.unit, number.bad), COUNTED: Number("percent", None, "lower")}
        cls.record_words = {"records": records.word, "good": records.good, "bad": records.bad}
        cls.plain_names = {number.name: number.title, COUNTED: f"{records.word[:1].upper()}{records.word[1:]} with a result"} | cls.titles
        cls.raw_table, cls.history_tables, cls.ended = next(iter(cls.copies)), cls.history, set(cls.runs.ended)
        cls.newest_run_sql = f"SELECT step, run, version, status, started_at, finished_at FROM ({cls._newest_of_each_step()}) newest ORDER BY step"
        cls.schema = cls.said.get("schemas") or cls.schema
        if cls.published:                   # the engine asks only for what is there
            cls.published_history = Described._published_history
        if "notes" in cls.said:
            cls.notes = Described._notes

    @classmethod
    def _newest_of_each_step(cls) -> str:
        return f"SELECT * FROM (SELECT every_run.*, row_number() OVER (PARTITION BY step ORDER BY run DESC) AS place FROM ({cls.runs.sql}) every_run) placed WHERE place = 1"

    def _safe(self, text: str) -> str:
        """The company's own SQL, for a query that also has parameters."""
        return text.replace("%", "%%")

    def broken_parts(self) -> list[str]:
        """For the connection check: each part whose query does not run, or that has no column which is needed. Otherwise another part gets the blame."""
        found = []
        for name, needed in COLUMNS.items():
            part = self.said.get(name) or getattr(self, name, None)
            if not isinstance(getattr(part, "sql", None), str):
                continue
            try:
                with self.conn.transaction():
                    there = {column.name for column in self.conn.execute(f"SELECT * FROM ({part.sql}) part LIMIT 0").description}
            except Exception as error:      # each kind of database has its own
                found.append(f"`{name}` cannot be read: {str(error).splitlines()[0]}")
                continue
            if name == "records":
                needed = [*needed, *self.records.groups, *(more for more in (self.records.priority, self.records.value) if more)]
            if missing := [column for column in needed if column not in there]:
                found.append(f"`{name}` has no column {', '.join(missing)}")
        return found

    # --- The number ---

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric] + [name for name in self.metrics if name != metric]

    def metric_step(self, metric: str) -> str:
        return self.number.step if metric == self.number.name else self.records.step or self.number.step

    def metric_sql(self, metric: str) -> str:
        if metric == self.number.name:
            return self.number.sql
        # A day on which no record at all has a result has no number yet. That is not the same as 0%.
        return f"SELECT day, 100.0 * nullif(sum(CASE WHEN result <> 'missing' THEN 1 ELSE 0 END), 0) / count(*) AS value FROM ({self.records.sql}) every_record GROUP BY day"

    def _newest_day(self) -> str:
        """The newest day that a run should have counted. Without it a day that is still open would look like a missing number."""
        return f"SELECT max(day) FROM ({self.runs.sql}) every_run" if self._runs_have("day") else f"SELECT CAST(max(finished_at) AS date) FROM ({self.runs.sql}) every_run"

    def _runs_have(self, column: str) -> bool:
        if not hasattr(self, "_run_columns"):
            self._run_columns = {found.name for found in self.conn.execute(f"SELECT * FROM ({self.runs.sql}) every_run LIMIT 0").description}
        return column in self._run_columns

    def metric_history(self, metric: str, days: int) -> Fact:
        return self._ask(self._safe(f"""SELECT due.day, found.value FROM (SELECT DISTINCT day FROM ({self.records.sql}) every_record) due
LEFT JOIN ({self.metric_sql(metric)}) found ON found.day = due.day
WHERE due.day <= ({self._newest_day()}) AND due.day > ({self._newest_day()}) - """) + "%s ORDER BY 1", (days,))

    def _published_history(self, metric: str, days: int) -> Fact:
        if metric != self.number.name:
            return Fact(self.title, "This number is not published", [])
        return self._ask(self._safe(f"""SELECT day, (array_agg(value ORDER BY run))[1] AS first, (array_agg(value ORDER BY run DESC))[1] AS now, count(*) AS runs
FROM ({self.published.sql}) every_number WHERE day > ({self._newest_day()}) - """) + "%s GROUP BY 1 ORDER BY 1", (days,))

    # --- The pipeline ---

    def lineage(self, all_versions: bool = False) -> Fact:
        newest = "" if all_versions else " WHERE version = newest"
        return self._lineage(f"SELECT step, sql FROM (SELECT step, version, sql, max(version) OVER (PARTITION BY step) AS newest FROM ({self.steps.sql}) kept) every_version{newest} ORDER BY step, version DESC")

    def code_that_ran(self) -> dict[str, str]:
        return dict(self.conn.execute(f"SELECT kept.step, kept.sql FROM ({self.steps.sql}) kept JOIN ({self._newest_of_each_step()}) newest ON newest.step = kept.step AND newest.version = kept.version").fetchall())

    def kept_versions(self) -> Fact:
        """The earlier value of a setting is in the change log itself, so it is kept when the connector can put one back."""
        query = f"SELECT 'code' AS kind, count(DISTINCT step) AS things, count(*) AS versions FROM ({self.steps.sql}) kept"
        layers = sorted({way.layer for way in self.said.get("undo", []) if isinstance(way, Setting)})
        if layers:
            names = ", ".join("'" + layer.replace("'", "''") + "'" for layer in layers)
            query += f"\nUNION ALL SELECT 'config', count(DISTINCT target), count(*) FROM ({self.said['changes'].sql}) every_change WHERE layer IN ({names}) AND before_ref IS NOT NULL"
        return self._ask(query)

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        more = "".join(f", {name}" for name in ("message", "account") if self._runs_have(name))
        fact = self._ask(self._safe(f"SELECT step AS job, status, started_at, finished_at{more} FROM ({self.runs.sql}) every_run") + " WHERE started_at >= %s AND started_at < %s ORDER BY run, started_at", (since, until))
        words = {self.runs.success: "success", self.runs.failed: "failed"}
        for row in fact.result:
            message, account = row.pop("message", None), row.pop("account", None)
            row["status"] = words.get(row["status"], row["status"])
            row["error"] = describe_error(message or "", account) if row["status"] == "failed" else None
        return fact

    def components(self) -> Fact:
        return Fact(self.title, "What the company says cannot alter the data of the pipeline", [{"name": name, "can_alter": []} for name in self.does_not_touch])

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        found = []
        for check in self.checks:
            if check.step == step:
                fact = self._ask(self._safe(f"SELECT day, number FROM ({check.sql}) every_day") + " WHERE day = ANY(%s) ORDER BY 1", (days,))
                found.append((fact, [Check(check.name, {date.fromisoformat(row["day"]): row["number"] for row in fact.result if row["number"] is not None}, check.min_change, check.floor)]))
        return found

    # --- The records behind the number ---

    def _bad(self, metric: str) -> str:
        return "result = 'bad'" if metric == self.number.name else "result = 'missing'"

    def _important(self) -> str:
        priority, value = self.records.priority, self.records.important
        return "false" if priority is None or value is None else f"{priority} = '{str(value).replace(chr(39), chr(39) * 2)}'"

    def _in_group(self, name: str | None) -> str:
        if name is None:
            return ""
        if name not in self.records.groups:
            raise NotAvailable(f"{name} is not one of the groups")
        return f" AND CAST({name} AS text) = %s"

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        if not self.records.groups:
            return Fact(self.title, "The company names no groups of records", [])
        parts = [self._safe(f"""SELECT day, '{name}' AS field, CAST({name} AS text) AS value, count(*) AS records, count(*) FILTER (WHERE {self._bad(metric)}) AS bad,
count(*) FILTER (WHERE {self._bad(metric)} AND {self._important()}) AS priority_bad FROM ({self.records.sql}) every_record""") + f" WHERE day = ANY(%s) AND {name} IS NOT NULL GROUP BY 1, 3" for name in self.records.groups]
        return self._ask("\nUNION ALL ".join(parts) + "\nORDER BY 1, 2, 3", (days,) * len(parts))

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        first, *others = metrics
        bad = " OR ".join([self._bad(first) + self._in_group(field), *map(self._bad, others)])
        return self._ask(self._safe(f"SELECT count(*) AS priority_bad FROM ({self.records.sql}) every_record") + f" WHERE day = %s AND {self._safe(self._important())} AND ({bad})", (day, value) if field else (day,))

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        return self._ask(self._safe(f"SELECT min(happened_at) AS first_bad_at FROM ({self.records.sql}) every_record") + f" WHERE day = %s AND {self._bad(metric)}{self._in_group(field)}", (day, value) if field else (day,))

    def _priority(self) -> str:
        return f"CAST({self.records.priority} AS text)" if self.records.priority else "'all'"

    def records_due(self, day: date) -> Fact:
        return self._ask(self._safe(f"SELECT {self._priority()} AS priority, count(*) AS records FROM ({self.records.sql}) every_record") + " WHERE day = %s GROUP BY 1 ORDER BY 1", (day,))

    def record_results_sql(self) -> str:
        value = f", {self.records.value} AS value" if self.records.value else ""
        return self._safe(f"SELECT record, {self._priority()} AS priority, result{value} FROM ({self.records.sql}) every_record") + " WHERE day = %s"

    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        fact, found = None, []
        for question in self.questions if metric == self.number.name else ():
            fact = self._ask(question.sql, (days[-1],))
            row = fact.result[0] if fact.result else {"bad": 0, "explained": 0}
            found.append(DomainCheck(question.name, 2 * row["explained"] > row["bad"] if row["bad"] else None, question.text.format(**row), question.finding, real=question.real))
        return fact, found

    # --- The changes ---

    def _nobody_logged(self, since: datetime, until: datetime) -> tuple[str, list[dict]]:
        """New versions of SQL that ran and that no line of the change log is about. `steps` has every version, and `runs` says when each one ran first.

        Nothing is guessed: a step whose earlier runs are not kept says nothing, because then its first known run is not the first one."""
        ran = self._ask(f"SELECT step, version, min(started_at) AS at FROM ({self.runs.sql}) every_run WHERE started_at IS NOT NULL GROUP BY step, version")
        kept = self._ask(f"SELECT step, version FROM ({self.steps.sql}) kept")
        log = self._ask(f"SELECT target, after_ref, effective_at FROM ({self.said['changes'].sql}) every_change WHERE layer = 'code'")
        plain, found = lambda name: str(name).rpartition(".")[2].lower(), []        # noqa: E731
        runs: dict[str, dict[int, datetime]] = {}
        for row in ran.result:
            if (number := version_in(row["version"])) is not None:
                runs.setdefault(plain(row["step"]), {})[number] = moment(row["at"])
        versions: dict[str, tuple[str, list[int]]] = {}
        for row in kept.result:
            if (number := version_in(row["version"])) is not None:
                versions.setdefault(plain(row["step"]), (row["step"], []))[1].append(number)
        for key, (step, numbers) in versions.items():
            numbers, times = sorted(numbers), runs.get(key, {})
            for before, number in zip(numbers, numbers[1:]):
                later, earlier = [at for v, at in times.items() if v >= number], [at for v, at in times.items() if v < number]
                if not later or not earlier or not since <= min(later) < until:
                    continue
                first, last = min(later), max((at for at in earlier if at < min(later)), default=None)
                logged = [row for row in log.result if plain(row["target"]) == key and (version_in(row["after_ref"]) == number if version_in(row["after_ref"]) is not None else last is None or last < moment(row["effective_at"]) <= first)]
                if last is None or logged:
                    continue
                title = self.titles.get(step, step.replace("_", " "))
                found.append({"ref": f"unlogged {step} v{number}", "layer": "code", "target": step, "summary": f"New SQL for “{title}”, but nobody logged this", "before_ref": str(before), "after_ref": str(number),
                              "effective_at": first.isoformat(), "logged": False})
        return "\n".join(fact.request for fact in (ran, kept)), found

    def changes(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask(self._safe(f"SELECT * FROM ({self.said["changes"].sql}) every_change") + " WHERE effective_at >= %s AND effective_at < %s ORDER BY effective_at, ref", (since, until))
        ran = dict(self.conn.execute(self._safe(f"SELECT step, max(version) FROM ({self.runs.sql}) every_run") + " WHERE status = %s GROUP BY 1", (self.runs.success,)).fetchall())
        request, unlogged = self._nobody_logged(since, until)
        if unlogged:                # the evidence names every question that it rests on
            fact.request += "\n" + request
            fact.result = sorted(fact.result + unlogged, key=lambda change: moment(change["effective_at"]))
        newest = {change["target"]: change["ref"] for change in fact.result}        # oldest first, so the last one stays
        for change in fact.result:
            if change["layer"] not in LAYERS:       # careful: it counts as able to change anything, so it is never dropped wrongly
                change |= {"layer": "infra", "own_layer": str(change["layer"])}
            after = version_in(change.get("after_ref")) if change["layer"] == "code" else None
            change |= {"before_ref": change.get("before_ref"), "after_ref": change.get("after_ref"), "logged": change.get("logged", True),
                       "newest": newest[change["target"]] == change["ref"],
                       "ran": change.get("ran", None if after is None else after <= (ran.get(change["target"]) or 0))}
        return fact

    def _notes(self, since: datetime, until: datetime) -> Fact:
        return self._ask(self._safe(f"SELECT ref, at, author, text FROM ({self.said["notes"].sql}) every_note") + " WHERE at >= %s AND at < %s ORDER BY at", (since, until))

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """Never a guess: without the earlier version or value there is no undo."""
        if change["layer"] == "code":
            return self._earlier_version(change)
        for way in self.said.get("undo", []):
            if way.layer == change["layer"] and (found := way.make(self, change)):
                return found, "", None
        return None, "The connector has no way to undo this kind of change in the sandbox", None

    def _earlier_version(self, change: dict) -> tuple[Undo | None, str, Fact | None]:
        step, before, after = change["target"], version_in(change["before_ref"]), version_in(change["after_ref"])
        row = None if None in (before, after) else self.conn.execute(self._safe(f"SELECT sql FROM ({self.steps.sql}) kept") + " WHERE step = %s AND version = %s", (step, before)).fetchone()
        if row is None or self.uses_current_time(row[0]):
            return None, f"The version of {step} from before the change is not stored, or it uses the current time", None
        return Undo(f"Run version {before} of {step}", step, row[0], version=after), "", None

    def sql_of(self, step: str, version: str | None) -> str | None:
        """The text of one version, for finding the commit that holds it."""
        number = version_in(version)
        row = None if number is None else self.conn.execute(self._safe(f"SELECT sql FROM ({self.steps.sql}) kept") + " WHERE step = %s AND version = %s", (step, number)).fetchone()
        return row and row[0]

    def setting_now(self, file: str) -> str | None:
        return next((value for way in self.said.get("undo", []) if isinstance(way, Setting) and (value := way.now(self, file)) is not None), None)

    # --- Copies for the sandbox ---

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        copy = self.copies.get(table) or self.copies.get(".".join(self._place(table)))
        if copy is None:
            raise NotAvailable(f"The connector does not say in `copies` which columns of {table} are private")
        columns = self._columns(table)
        if missing := set(copy.private) - {name for name, _ in columns}:
            raise NotAvailable(f"{table} has no column {', '.join(sorted(missing))}, so nobody knows what is private in it")
        chosen = ", ".join(f"'P' || md5('{self._salt}' || CAST({quoted(name)} AS text)) AS {quoted(name)}" if name in copy.private else quoted(name) for name, _ in columns)
        where = copy.where or (f"{quoted(copy.day)} = ANY(%s)" if copy.day else None)
        query = f"SELECT {self._safe(chosen)} FROM {self._full_name(table)}" + (f" WHERE {where}" if where else "")
        return [(name, "text" if name in copy.private else kind) for name, kind in columns], self._rows(query, (days,) * where.count("%s") if where else ())

    def _full_name(self, table: str) -> str:
        return self._table(table).as_string()

    def _rows(self, query: str, params: tuple) -> Iterator[bytes]:
        with self.conn.cursor().copy(f"COPY ({query}) TO STDOUT", params) as copy:
            yield from (bytes(block) for block in copy)


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def version_in(text) -> int | None:
    """"v12" and 12 are both version 12."""
    found = re.search(r"\d+", str(text or ""))
    return int(found[0]) if found else None


def moment(value) -> datetime:
    at = datetime.fromisoformat(value) if isinstance(value, str) else value
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


class SqlCompany(Described, PostgresConnector):
    """A company with a PostgreSQL database."""


class DuckDbCompany(Described, DuckDbConnector):
    """A company with a DuckDB file."""

    def _safe(self, text: str) -> str:
        return text                 # DuckDB gives % no second meaning

    def _full_name(self, table: str) -> str:
        """With the name of the file in front. Without it, shop.orders is not clear when the file is called shop.duckdb."""
        return f"{quoted(self.conn.execute('SELECT current_database()').fetchone()[0])}.{self._table(table).as_string()}"

    def _rows(self, query: str, params: tuple) -> Iterator[bytes]:
        return self._copy_rows(query, params)
