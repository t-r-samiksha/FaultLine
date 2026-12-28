"""Read an incident from files, when there is no system to connect to. The engine and its rules are the same as for a database.

A Plan says which file is what. It comes from the standard layout, or from a person who confirmed it (open_files.py). Every fact names the
file and the lines that it was read from. Nothing from the files is run, except the listed SQL, and only in the sandbox.
"""
import hashlib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from functools import reduce
from typing import Iterator, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from faultline.llm.fix_writer import not_one_select

from .base import Check, DomainCheck, Fact, LastRun, NotAvailable, Number, PlatformError, Undo
from .bundle import Bundle, Table
from ..names import Places, after_from, plain_name
from .postgres import CURRENT_TIME, describe_error, tables_read, without_comments

Role = Literal["metric", "runs", "changes", "records", "steps", "settings", "notes", "log", "sql", "table", "ignore"]
# What each kind of table must have, and what it may have. Our names, not the files'.
NEEDED = {"metric": ["day", "value"], "runs": ["job", "status", "started_at"], "changes": ["summary", "effective_at"],
          "records": ["day", "record", "result"], "steps": ["day", "step", "measure", "value"], "settings": ["ref", "table", "column", "row"],
          "notes": ["at", "text"]}
OPTIONAL = {"metric": ["metric", "first"], "runs": ["finished_at", "version", "message", "account"],
            "changes": ["ref", "layer", "target", "before_ref", "after_ref"], "records": ["priority", "at"], "steps": [], "settings": [], "notes": ["author", "ref"]}
STATES = {"success": "ok success succeeded successful done complete completed finished passed good 0",
          "failed": "failed failure error errored ko crashed aborted 1", "skipped": "skipped upstream_failed cancelled canceled not_run"}
STATES = {word: state for state, words in STATES.items() for word in words.split()}
RESULTS = {"good": "good ok yes true t 1 pass", "bad": "bad late no false f 0 fail", "missing": "missing none lost"}
RESULTS = {word: result for result, words in RESULTS.items() for word in words.split()}
LAYERS = {"code": "code sql model release deploy deployment", "config": "config configuration setting settings rule parameter limit quota",
          "schema": "schema column table ddl", "permission": "permission permissions access grant rights role", "infra": "infra infrastructure server servers service",
          "source": "source data feed", "network": "network location locations branch branches site sites"}
LAYERS = {word: layer for layer, words in LAYERS.items() for word in words.split()}
TYPE = re.compile(r"(?:text|integer|bigint|smallint|numeric(?:\(\d+(?:,\s*\d+)?\))?|double precision|real|boolean|date|time|timestamp|timestamptz|"
                  r"(?:time|timestamp) with(?:out)? time zone)", re.IGNORECASE)
NAME = r"^[A-Za-z_]\w{0,62}$"


class RecordsIn(BaseModel):
    """Where the pipeline's records are, so that replay can judge each one."""
    table: str = Field(pattern=NAME)            # an input with one row for each record that is due
    id: str = Field(pattern=NAME)
    day: str = Field(pattern=NAME)
    priority: str | None = Field(None, pattern=NAME)
    results: str = Field(pattern=NAME)          # the step that holds the result of each record
    good: str = Field(pattern=NAME)             # its true or false column


class About(BaseModel):
    """incident.json. Everything has a default, because messy files have none."""
    title: str = Field("Files", max_length=80)
    metric: str = Field("the_number", pattern=NAME)
    step: str = Field("the_number", pattern=NAME)       # the step or table that holds the number
    day_column: str = Field("day", pattern=NAME)
    value_column: str = Field("value", pattern=NAME)
    kind: Literal["percent", "rate", "count", "amount", "duration"] = "percent"
    unit: str | None = Field(None, max_length=20)       # such as EUR or minutes
    bad_when: Literal["lower", "higher"] | None = None
    timezone: str = "UTC"                               # of times without one
    words: dict[str, str] = {"records": "records", "good": "good", "bad": "bad"}
    plain_names: dict[str, str] = {}                    # plain words for the number and the steps
    priority: str | None = None                         # the value of the priority field that matters most
    priority_limit: int = 10
    records: RecordsIn | None = None
    private: list[str] = []                             # more columns whose values are replaced before the sandbox gets them


class FileRole(BaseModel):
    file: str
    role: Role
    columns: dict[str, str] = {}        # our name -> the name in the file
    name: str | None = None             # for SQL: the step. For a table: its name
    version: str | None = None          # for SQL


class FoundInLog(BaseModel):
    """A change that a messy log describes. Our code found the exact quote in this line."""
    file: str
    line: int
    quote: str
    layer: str
    target: str
    at: datetime
    found_by: Literal["rules", "ai"]


class Plan(BaseModel):
    about: About = About()
    files: list[FileRole] = []
    found: list[FoundInLog] = []
    confirmed_by: str | None = None     # who confirmed what each file is. None: the standard layout


class BadFiles(PlatformError):
    """A file cannot be used as the plan says. The message names the file and the line."""


# --- Reading values ---

MOMENT = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d(?::\d\d)?)(?:[.,]\d+)?\s*(Z|UTC|[+-]\d\d:?\d\d|[+-]\d\d)?(?![\w:])")
OTHER_MOMENTS = [(re.compile(r"(\d\d/[A-Z][a-z]{2}/\d{4}:\d\d:\d\d:\d\d)(?: ([+-]\d{4}))?"), "%d/%b/%Y:%H:%M:%S"),
                 (re.compile(r"(\d{1,2} [A-Z][a-z]{2} \d{4},? \d\d:\d\d)(?::\d\d)?()"), "%d %b %Y %H:%M")]


def moment(text: str | None, zone) -> datetime | None:
    """The first time in a text. Without a time zone it is in the zone of the files. A date such as 01/02/2027 is refused, not guessed."""
    if found := MOMENT.search(text or ""):
        offset = {"Z": "+00:00", "UTC": "+00:00"}.get(found[3], found[3])
        when = datetime.fromisoformat(f"{found[1]}T{found[2]}{offset or ''}")
        return when if when.tzinfo else when.replace(tzinfo=zone)
    for pattern, form in OTHER_MOMENTS:
        if found := pattern.search(text or ""):
            when = datetime.strptime(found[1].replace(",", ""), form)
            return datetime.strptime(f"{when:%Y-%m-%d %H:%M:%S} {found[2]}", "%Y-%m-%d %H:%M:%S %z") if found[2] else when.replace(tzinfo=zone)
    return None


def the_day(text: str | None) -> date | None:
    if found := re.match(r"\s*(\d{4}-\d\d-\d\d)", text or ""):
        return date.fromisoformat(found[1])
    for form in ("%d %b %Y", "%d %B %Y", "%d.%m.%Y", "%Y%m%d"):
        try:
            return datetime.strptime((text or "").strip(), form).date()
        except ValueError:
            continue
    return None


def number(text: str | None) -> float | None:
    try:
        return float((text or "").replace("%", "").replace(",", ".").strip())
    except ValueError:
        return None


def in_order(versions: list[str]) -> list[str]:
    """v2 comes before v10."""
    return sorted(versions, key=lambda v: [int(part) if part.isdigit() else -1 for part in re.split(r"(\d+)", v)])


# --- Messy logs ---

LEVEL = re.compile(r"\b(?:ERROR|FATAL|CRITICAL|FAILED)\b")
JOB = re.compile(r"\b(?:job|step|task|model)[\s=:]+[\"']?([A-Za-z]\w*)", re.IGNORECASE)
ACCOUNT = re.compile(r"\b(?:account|user|role)[\s=:]+[\"']?(\w+)", re.IGNORECASE)
STARTED = re.compile(r"\b(?:start(?:ed|ing)?|running)\b", re.IGNORECASE)
ENDED = re.compile(r"\b(?:succeeded|finished|completed|done|success)\b", re.IGNORECASE)


def readable(line: str) -> str:
    """One entry of a log in JSON lines, as Google Cloud and others export it, written as an ordinary line. Any other line stays as it is."""
    if not line.lstrip().startswith("{"):
        return line
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):
        return line
    inside = lambda *path: reduce(lambda found, name: found.get(name) if isinstance(found, dict) else None, path, entry)      # noqa: E731
    first = lambda *paths: next((found for path in paths if isinstance(found := inside(*path), (str, int)) and found != ""), None)      # noqa: E731
    at, text = first(("timestamp",), ("time",), ("receiveTimestamp",)), first(("textPayload",), ("jsonPayload", "message"), ("protoPayload", "status", "message"), ("message",), ("msg",))
    if at is None or text is None:
        return line
    job = first(("resource", "labels", "job_name"), ("resource", "labels", "service_name"), ("resource", "labels", "function_name"), ("labels", "job"), ("job",))
    account = first(("protoPayload", "authenticationInfo", "principalEmail"), ("account",))
    return " ".join(str(part) for part in (at, first(("severity",), ("level",)), job and f"job={job}", account and f"account={account}", " ".join(str(text).split())) if part)


def log_text(bundle: Bundle, file: str) -> str:
    """A log with one ordinary line for each line of the file, so that line numbers stay right."""
    return "\n".join(map(readable, bundle.text(file).splitlines()))


def runs_in_log(table: str, text: str, zone) -> list[dict]:
    """What a log says about each job: when it started, how it ended, and its error. Only lines with a time and a job count."""
    runs: dict[str, dict] = {}
    for line_number, line in enumerate(text.splitlines(), 1):
        at, job = moment(line, zone), JOB.search(line)
        if at is None or not job:
            continue
        failed = LEVEL.search(line)
        if not (failed or STARTED.search(line) or ENDED.search(line)):
            continue
        row = runs.get(job[1])
        if row is None or (STARTED.search(line) and not failed and row["status"] != "running"):
            row = runs[job[1]] = {"job": job[1], "status": "running", "started_at": at.isoformat(), "finished_at": None, "error": None,
                                  "from": f"{table}:{line_number}"}
        if failed and row["error"] is None:
            account = ACCOUNT.search(line)
            row |= {"status": "failed", "finished_at": at.isoformat(), "from": f"{row['from']}, {table}:{line_number}" if row["status"] == "running" else row["from"],
                    "error": describe_error(line[LEVEL.search(line).start():], account and account[1])}
        elif ENDED.search(line) and row["status"] == "running":
            row |= {"status": "success", "finished_at": at.isoformat()}
    return list(runs.values())


class FilesConnector:
    name, main_metric = "files", "the_number"
    history_tables: list[str] = []
    run_every, run_grace = None, timedelta(0)       # files do not go on

    def __init__(self, bundle: Bundle, plan: Plan):
        self.bundle, self.plan, self.about = bundle, plan, plan.about
        self.title, self.record_words, self.priority_limit = self.about.title, self.about.words, self.about.priority_limit
        self.main_metric, self.plain_names = self.about.metric, self.about.plain_names
        self.metrics = [self.about.metric]
        self.numbers = {self.about.metric: Number(self.about.kind, self.about.unit, self.about.bad_when)}
        self._salt = secrets.token_hex(16)
        try:
            self.zone = timezone.utc if self.about.timezone.upper() == "UTC" else ZoneInfo(self.about.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise BadFiles(f"incident.json: {self.about.timezone[:40]!r} is no time zone") from None
        self.sql: dict[str, dict[str, FileRole]] = {}
        for item in plan.files:
            if item.file not in bundle.files:
                raise BadFiles(f"There is no file {item.file[:100]!r}")
            if item.role in ("sql", "table") and not re.fullmatch(NAME, item.name or ""):       # it becomes a name in the sandbox
                raise BadFiles(f"{item.file}: say the name of the {'step' if item.role == 'sql' else 'table'}, in letters, digits and _")
            if item.role == "sql":
                if why := not_one_select(bundle.text(item.file)):
                    raise BadFiles(f"{item.file}: {why}, so it cannot be a step of the pipeline")
                self.sql.setdefault(item.name, {})[item.version or "1"] = item
        self.tables = {item.name: item for item in plan.files if item.role == "table"}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    # --- Reading with the place ---

    def _files(self, role: str) -> list[FileRole]:
        return [item for item in self.plan.files if item.role == role]

    def _rows(self, role: str) -> Iterator[tuple[dict, str, dict]]:
        """Each row with our names, its place, and the whole row as it is in the file."""
        for item in self._files(role):
            table = self.bundle.table(item.file)
            if table is None:
                raise BadFiles(f"{item.file} does not hold a table that can be read")
            missing = [name for name in NEEDED[role] if item.columns.get(name, name) not in table.columns]
            if missing:
                raise BadFiles(f"{item.file} has no column for: {', '.join(missing)}")
            for row, line in zip(table.rows, table.lines):
                yield {name: row.get(item.columns.get(name, name)) for name in NEEDED[role] + OPTIONAL[role]}, f"{item.file}:{line}", row

    def _fact(self, role: str, rows: list, places: list[str] = (), what: str = "") -> Fact:
        """The request names the files and the lines, so anybody can look it up."""
        files = [item.file for item in self._files(role)]
        lines = {}
        for place in places:
            file, _, line = place.rpartition(":")
            lines.setdefault(file, []).append(int(line))
        request = "; ".join(f"Read {file}, lines {min(lines[file])} to {max(lines[file])}" if file in lines else f"Read {file}, no line fits" for file in files) \
            or f"There is no file with {what or role}"
        if places := [f"{file} is {self.bundle.came_from[file]}" for file in files if file in self.bundle.came_from]:
            request += f". {'; '.join(places)}"
        if self.plan.confirmed_by:
            request += f". {self.plan.confirmed_by} confirmed what each file is"
        return Fact(f"{self.title} files", request + (f". {what}" if what and files else ""), rows)

    def _when(self, text: str | None, place: str) -> datetime:
        when = moment(text, self.zone)
        if when is None:
            day = the_day(text)
            if day is None:
                raise BadFiles(f"{place}: {(text or '')[:40]!r} is no time that can be read without guessing")
            when = datetime(day.year, day.month, day.day, tzinfo=self.zone)
        return when.astimezone(timezone.utc)

    # --- The number ---

    def last_run(self) -> LastRun | None:
        """The same files always give the same key."""
        everything = hashlib.sha256()
        for name in sorted(self.bundle.files):
            everything.update(name.encode() + b"\0" + self.bundle.files[name])
        return LastRun(key=everything.hexdigest(), finished=True)

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric]

    def metric_step(self, metric: str) -> str:
        return self.about.step

    def metric_history(self, metric: str, days: int) -> Fact:
        rows, places = {}, []
        for row, place, _ in self._rows("metric"):
            if row["metric"] not in (None, metric):
                continue
            day = the_day(row["day"])
            if day is None:
                raise BadFiles(f"{place}: {(row['day'] or '')[:40]!r} is no day that can be read without guessing")
            rows[day] = {"day": day.isoformat(), "value": number(row["value"])}
            places.append(place)
        if not rows:            # no history was given, so all we can say is that we do not have the number
            last = self._last_day()
            if last is None:
                raise BadFiles("The files hold no number and no time, so there is nothing to investigate")
            return Fact(f"{self.title} files", "There is no file with the history of the number. The day is that of the newest time in the files",
                        [{"day": last.isoformat(), "value": None}])
        found = [rows[day] for day in sorted(rows) if day > max(rows) - timedelta(days=days)]
        return self._fact("metric", found, places)

    def published_history(self, metric: str, days: int) -> Fact:
        """The column `first` holds the number as it was first published. Without it we cannot see that a past day changed."""
        rows = {}
        for row, place, _ in self._rows("metric"):
            day, first = the_day(row["day"]), number(row["first"])
            if row["metric"] in (None, metric) and day and first is not None:
                rows[day] = ({"day": day.isoformat(), "first": first, "now": number(row["value"]), "runs": 2}, place)
        found = [rows[day] for day in sorted(rows) if day > max(rows) - timedelta(days=days)]
        return self._fact("metric", [row for row, _ in found], [place for _, place in found], "The column first is the number as it was first published")

    def _last_day(self) -> date | None:
        times = [datetime.fromisoformat(row["started_at"]) for row in self._runs()] + [
            when for item in self._files("log") for line in log_text(self.bundle, item.file).splitlines() if (when := moment(line, self.zone))]
        return max(times).astimezone(timezone.utc).date() if times else None

    # --- The steps ---

    def _runs(self) -> list[dict]:
        rows = []
        for row, place, _ in self._rows("runs"):
            state = STATES.get((row["status"] or "").strip().lower().replace(" ", "_"), "skipped" if not row["status"] else None)
            if state is None:
                raise BadFiles(f"{place}: we do not know the state {row['status'][:30]!r}")
            started = self._when(row["started_at"], place).isoformat()
            message = row["message"] or ""
            account = row["account"] or ((found := ACCOUNT.search(message)) and found[1])
            rows.append({"job": row["job"], "status": state, "started_at": started, "version": row["version"], "from": place,
                         "finished_at": self._when(row["finished_at"], place).isoformat() if row["finished_at"] else None,
                         "error": describe_error(message, account) if state == "failed" and message else None})
        named = {row["job"] for row in rows}
        for item in self._files("log"):         # a log only adds what no table of runs says
            rows += [{**row, "version": None} for row in runs_in_log(item.file, log_text(self.bundle, item.file), self.zone) if row["job"] not in named]
        return sorted(rows, key=lambda row: row["started_at"])

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        rows = [row for row in self._runs() if since <= datetime.fromisoformat(row["started_at"]) < until]
        files = [item.file for item in self._files("runs") + self._files("log")]
        return Fact(f"{self.title} files", f"Read the runs of each job from {', '.join(files) or 'no file'}. The column `from` names the line", rows)

    def lineage(self, all_versions: bool = False) -> Fact:
        known, pairs, files = set(self.sql) | set(self.tables), set(), []
        for step, versions in self.sql.items():
            for version in versions if all_versions else in_order(list(versions))[-1:]:
                files.append(versions[version].file)
                pairs |= {(name, step) for name in tables_read(self.bundle.text(versions[version].file)) if name in known and name != step}
        return Fact(f"{self.title} files", f"Read the table names after FROM and JOIN in {', '.join(files) or 'no SQL file, because none was given'}",
                    [list(pair) for pair in sorted(pairs)])

    def components(self) -> Fact:
        return Fact(f"{self.title} files", "The files hold no list of the company's other systems", [])

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        found, places, rows = {}, [], []
        for row, place, _ in self._rows("steps"):
            day, value = the_day(row["day"]), number(row["value"])
            if row["step"] == step and day in days and value is not None:
                found.setdefault(row["measure"], {})[day] = value
                places.append(place)
                rows.append({"day": day.isoformat(), "measure": row["measure"], "value": value})
        return [(self._fact("steps", rows, places), [Check(name, values, min_change=2, floor=0.5) for name, values in sorted(found.items())])] if found else []

    # --- The records ---

    def _records(self, days: list[date]) -> Iterator[tuple[date, dict, dict, str]]:
        for row, place, whole in self._rows("records"):
            day = the_day(row["day"])
            if day in days:
                result = RESULTS.get((row["result"] or "missing").strip().lower())
                if result is None:
                    raise BadFiles(f"{place}: we do not know the result {row['result'][:30]!r}. Use good, bad or missing")
                yield day, row | {"result": result}, whole, place

    def _fields(self) -> list[str]:
        """Every column that is not one of ours describes the records."""
        found = []
        for item in self._files("records"):
            ours = {item.columns.get(name, name) for name in NEEDED["records"] + OPTIONAL["records"] if name != "priority"}
            found += [column for column in self.bundle.table(item.file).columns if column not in ours]
        return list(dict.fromkeys(found))

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        groups, places, fields = {}, [], self._fields()
        for day, row, whole, place in self._records(days):
            places.append(place)
            for field in fields:
                if (value := whole.get(field)) is None:
                    continue
                group = groups.setdefault((day.isoformat(), field, value), {"records": 0, "bad": 0, "priority_bad": 0})
                bad = row["result"] == "bad"
                group["records"] += 1
                group["bad"] += bad
                group["priority_bad"] += bad and self._first(row)
        return self._fact("records", [{"day": d, "field": f, "value": v} | group for (d, f, v), group in sorted(groups.items())], places,
                          "Count the bad records by each field")

    def _first(self, row: dict) -> bool:
        return self.about.priority is not None and row["priority"] == self.about.priority

    def _bad(self, day: date, field: str | None, value: str | None) -> list[tuple[dict, str]]:
        return [(row, place) for _, row, whole, place in self._records([day]) if row["result"] == "bad" and (not field or whole.get(field) == value)]

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        bad = self._bad(day, field, value)
        return self._fact("records", [{"priority_bad": sum(self._first(row) for row, _ in bad)}], [place for _, place in bad])

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        times = [(moment(row["at"], self.zone), place) for row, place in self._bad(day, field, value) if row["at"]]
        first = min((item for item in times if item[0]), default=None, key=lambda item: item[0])
        return self._fact("records", [{"first_bad_at": first[0].astimezone(timezone.utc).isoformat() if first else None}], [first[1]] if first else [],
                          "The earliest time among the bad records")

    def records_due(self, day: date) -> Fact:
        counts, places = {}, []
        for _, row, _, place in self._records([day]):
            counts[row["priority"] or "all"] = counts.get(row["priority"] or "all", 0) + 1
            places.append(place)
        return self._fact("records", [{"priority": name, "records": n} for name, n in sorted(counts.items())], places)

    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        return None, []

    # --- The changes ---

    def _changes(self) -> list[dict]:
        rows, ran = [], self._versions_that_ran()
        for number_, (row, place, _) in enumerate(self._rows("changes"), 1):
            layer = LAYERS.get((row["layer"] or "").strip().lower()) or guess_layer(row["summary"] or "")
            target = row["target"] or guess_target(row["summary"] or "", set(self.sql) | set(self.tables))
            rows.append({"ref": row["ref"] or place, "layer": layer, "target": target, "summary": row["summary"] or "(no text)", "before_ref": row["before_ref"],
                         "after_ref": row["after_ref"], "effective_at": self._when(row["effective_at"], place).isoformat(), "logged": True, "ran": None, "from": place})
        for found in self.plan.found:
            rows.append({"ref": f"{found.file}:{found.line}", "layer": found.layer, "target": found.target, "summary": found.quote, "before_ref": None, "after_ref": None,
                         "effective_at": found.at.astimezone(timezone.utc).isoformat(), "logged": True, "ran": None, "from": f"{found.file}:{found.line}",
                         "found_by": found.found_by})
        for step, versions in self.sql.items():
            order = in_order(list(versions))
            for before, after in zip(order, order[1:]):
                row = next((r for r in rows if r["layer"] == "code" and r["target"] == step and r["after_ref"] in (after, None)), None)
                first = next((run for run in self._runs() if run["job"] == step and run["version"] == after), None)
                if row is None and first:       # nobody wrote it down, but a run used it
                    row = {"ref": f"unlogged {step} {after}", "layer": "code", "target": step, "summary": f"{step} was changed, but no record mentions it",
                           "effective_at": first["started_at"], "logged": False, "from": first["from"]}
                    rows.append(row)
                if row:
                    row |= {"before_ref": before, "after_ref": after, "ran": order.index(after) <= order.index(ran.get(step, order[-1]))}
        settings = {row["ref"]: row for row, _, _ in self._rows("settings")}
        for row in rows:
            if row["ref"] in settings:
                row["setting"] = settings[row["ref"]]
        return sorted(rows, key=lambda row: (row["effective_at"], row["ref"]))

    def changes(self, since: datetime, until: datetime) -> Fact:
        rows = [row for row in self._changes() if since <= datetime.fromisoformat(row["effective_at"]) < until]
        files = [item.file for role in ("changes", "settings", "log", "sql") for item in self._files(role)]
        return Fact(f"{self.title} files", f"Read the changes between {since.isoformat()} and {until.isoformat()} from {', '.join(files) or 'no file'}. "
                    "The column `from` names the line", rows)

    def kept_versions(self) -> Fact:
        return Fact(f"{self.title} files", "Count the SQL files", [{"kind": "code", "things": len(self.sql), "versions": sum(map(len, self.sql.values()))}])

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        if change["layer"] == "code":
            versions = self.sql.get(change["target"], {})
            if change["before_ref"] not in versions:
                return None, f"The files hold no earlier SQL of {change['target']}", None
            order, code = in_order(list(versions)), self.bundle.text(versions[change["before_ref"]].file)
            if self.uses_current_time(code):
                return None, f"Not reliably replayable: version {change['before_ref']} of {change['target']} uses the current time", None
            return Undo(f"Run version {change['before_ref']} of {change['target']}", change["target"], code, version=order.index(change["after_ref"])), "", None
        if place := change.get("setting"):
            return self._undo_setting(change, place)
        thing = "this" if change["target"] == "unknown" else change["target"]
        return None, f"The files do not say how {thing} was before in a way that can be tested", None

    def _undo_setting(self, change: dict, place: dict) -> tuple[Undo | None, str, None]:
        """settings.csv says which row of which table holds the setting. We build the statement. No SQL is taken from the file."""
        where = [part.partition("=") for part in place["row"].split(";")]
        names = [place["table"], place["column"], *(name.strip() for name, _, _ in where)]
        if place["table"] not in self.tables or not change["before_ref"] or not all(re.fullmatch(NAME, name) for name in names):
            return None, f"The files do not hold the earlier value of {change['target']}, or not the table that holds it", None
        return Undo(f"Use {change['before_ref']} instead of {change['after_ref']}", place["table"],
                    f'UPDATE "{place["table"]}" SET "{place["column"]}" = %s WHERE ' + " AND ".join(f'"{name.strip()}" = %s' for name, _, _ in where),
                    params=(change["before_ref"], *(value.strip() for _, _, value in where))), "", None

    def notes(self, since: datetime, until: datetime) -> Fact:
        rows = [{"ref": row["ref"] or place, "at": when.isoformat(), "author": row["author"], "text": row["text"], "from": place}
                for row, place, _ in self._rows("notes") if since <= (when := self._when(row["at"], place)) < until]
        return self._fact("notes", sorted(rows, key=lambda row: row["at"]), [row["from"] for row in rows])

    # --- Replay ---

    def table_places(self) -> Places:
        """The schemas that the SQL names, if it names any. Each file in tables/ and sql/ belongs to one table."""
        named = self._named_schemas()
        if not named:
            return Places()
        return Places(("", *sorted({schema for there in named.values() for schema in there})),
                      frozenset((schema, name) for name in set(self.sql) | set(self.tables) for schema in named.get(name, {""})))

    def _named_schemas(self) -> dict[str, set[str]]:
        found, known = {}, set(self.sql) | set(self.tables)
        for versions in self.sql.values():
            for item in versions.values():
                for words in after_from(self.bundle.text(item.file)):
                    if len(words) > 1 and plain_name(words[-1]) in known:
                        found.setdefault(plain_name(words[-1]), set()).add(plain_name(words[-2]))
        return found

    def why_no_replay(self) -> str | None:
        """None when the files hold all that the sandbox needs."""
        if missing := [text for text, _ in self._gaps()]:
            return "; ".join(missing)
        return None

    def _gaps(self) -> list[tuple[str, str]]:
        """What is missing for a replay, and which file would settle it."""
        gaps = []
        if not self.sql:
            gaps.append(("The files hold no SQL of the pipeline", "sql/<step>/<version>.sql: the SQL of each step, before and after each change"))
        elif self.about.step not in self.sql:
            gaps.append((f"The files hold no SQL of {self.about.step}, which makes the number", f"sql/{self.about.step}/<version>.sql"))
        if not self.tables:
            gaps.append(("The files hold no copy of the input tables", "tables/<table>.csv: the inputs for the day and the same weekday of the 8 weeks before"))
        if self.about.records is None:
            gaps.append(("Nothing says where the pipeline keeps the result of each record", "incident.json with `records`, as in the template"))
        for name, schemas in sorted(self._named_schemas().items()):
            if len(schemas) > 1:
                gaps.append((f"The SQL reads {name} in the schemas {' and '.join(sorted(schemas))}, and the files cannot tell these tables apart",
                             f"tables/<another name>.csv for one of them, with the same name in the SQL"))
        used = {name for versions in self.sql.values() for item in versions.values() for name in tables_read(self.bundle.text(item.file))}
        inside = {name.lower() for versions in self.sql.values() for item in versions.values()
                  for name in re.findall(r"\b(\w+)\s+AS\s+\(", without_comments(self.bundle.text(item.file)), re.IGNORECASE)}
        for name in sorted(used - set(self.sql) - set(self.tables)):
            if self.tables and name.lower() not in inside and name.lower() not in ("unnest", "lateral", "generate_series"):
                gaps.append((f"The SQL reads {name}, and the files hold no such table", f"tables/{name}.csv"))
        return gaps

    def not_given(self) -> tuple[list[str], list[str]]:
        """What the files leave open, and the files that would settle it. For every verdict that is not a proof."""
        gaps = self._gaps()
        for role, text, file in (("metric", "The files hold no history of the number, so we cannot say how wrong it is", "metric.csv: the number for each day, eight weeks back"),
                                 ("runs", "The files hold no table of the pipeline's runs", "runs.csv: each step of each run, with its state, times and SQL version"),
                                 ("changes", "The files hold no list of changes", "changes.csv: what was changed, when, and the value before and after"),
                                 ("records", "The files do not say which records are bad", "records.csv: each record of the day and of the 8 weeks before, with its result")):
            if not self._files(role):
                gaps.append((text, file))
        return [text for text, _ in gaps], [f"This file: {file}" for _, file in gaps]

    def _versions_that_ran(self) -> dict[str, str]:
        """The version in the newest run of each step, when the files say it."""
        return {row["job"]: row["version"] for row in self._runs() if row["version"] in self.sql.get(row["job"], {})}

    def code_that_ran(self) -> dict[str, str]:
        ran = self._versions_that_ran()
        return {step: self.bundle.text(versions[ran.get(step, in_order(list(versions))[-1])].file) for step, versions in self.sql.items()}

    def uses_current_time(self, code: str) -> bool:
        return bool(CURRENT_TIME.search(without_comments(code)))

    def metric_sql(self, metric: str) -> str:
        return f"SELECT {self.about.day_column} AS day, {self.about.value_column} AS value FROM {self.about.step}"

    def record_results_sql(self) -> str:
        at = self.about.records
        priority = f"d.{at.priority}::text" if at.priority else "'all'"
        return f"""SELECT d.{at.id} AS record, {priority} AS priority,
       CASE WHEN r.{at.id} IS NULL THEN 'missing' WHEN r.{at.good} THEN 'good' WHEN NOT r.{at.good} THEN 'bad' ELSE 'unknown' END AS result
FROM {at.table} d LEFT JOIN {at.results} r ON r.{at.id} = d.{at.id} WHERE d.{at.day} = %s"""

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        """All rows of the file, with the record IDs replaced. The files hold only the days that somebody chose."""
        if table not in self.tables or self.about.records is None:
            raise NotAvailable(f"The files hold no table {table}, or do not say which column holds the record IDs")
        read = self.bundle.table(self.tables[table].file)
        if read is None or not all(re.fullmatch(NAME, column) for column in read.columns):
            raise NotAvailable(f"{self.tables[table].file} does not hold a table that can be read")
        private = {self.about.records.id, *self.about.private} & set(read.columns)
        told = self._types().get(table, {})
        types = {column: "text" if column in private else told.get(column) or guess_type([row[column] for row in read.rows]) for column in read.columns}

        def cell(column: str, value: str | None) -> str:
            if value is None:
                return r"\N"
            if column in private:
                return "R" + hashlib.sha256(f"{self._salt}{value}".encode()).hexdigest()[:24]
            return value.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")

        def rows() -> Iterator[bytes]:
            for start in range(0, len(read.rows), 1000):
                yield "".join("\t".join(cell(c, row[c]) for c in read.columns) + "\n" for row in read.rows[start:start + 1000]).encode()
        return list(types.items()), rows()

    def _types(self) -> dict[str, dict[str, str]]:
        """tables/types.json. Only plain types, because the text goes into a statement."""
        if "tables/types.json" not in self.bundle.files:
            return {}
        try:
            told = json.loads(self.bundle.text("tables/types.json"))
            wrong = [kind for columns in told.values() for kind in columns.values() if not TYPE.fullmatch(kind)]
        except (ValueError, AttributeError, TypeError):
            raise BadFiles("tables/types.json cannot be read") from None
        if wrong:
            raise BadFiles(f"tables/types.json: {str(wrong[0])[:40]!r} is no type that we allow")
        return told


def guess_layer(text: str) -> str:
    """From the words of a change that names no kind. infra is the kind that says least."""
    for layer, words in (("permission", r"grant|revok|permission|access|rights|may no longer read"), ("schema", r"column|renamed|schema"),
                         ("code", r"deploy|release|\bsql\b|model|\bversion\b|\bquery\b"), ("config", r"setting|config|limit|quota|timezone|time zone|parameter|\brule\b"),
                         ("network", r"network|\bsite\b|\bbranch\b"), ("source", r"re-?sent|feed|\bfile\b")):
        if re.search(words, text, re.IGNORECASE):
            return layer
    return "infra"


def guess_target(text: str, known: set[str]) -> str:
    """The name that the change is about: one that we know, or the first that looks like a name of a table, a service or a setting."""
    words = re.findall(r"[A-Za-z_][\w.]*\w", text)
    return next((w for w in words if w in known), None) or next((w for w in words if re.search(r"_|\w\.\w", w)), None) or "unknown"


def guess_type(values: list[str | None]) -> str:
    """The narrowest type that fits every value."""
    given = [value for value in values if value is not None]
    if not given:
        return "text"
    for kind, pattern in (("bigint", r"-?(?:0|[1-9]\d{0,17})"), ("numeric", r"-?\d+\.\d+|-?(?:0|[1-9]\d{0,17})"), ("boolean", r"true|false|t|f"), ("date", r"\d{4}-\d\d-\d\d"),
                          ("time", r"\d\d:\d\d(?::\d\d(?:\.\d+)?)?"), ("timestamptz", r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d(?::?\d\d)?)"),
                          ("timestamp", r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?")):
        if all(re.fullmatch(pattern, value, re.IGNORECASE) for value in given):
            return kind
    return "text"
