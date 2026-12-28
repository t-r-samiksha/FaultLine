"""Look at a company's tables and write a first connector, for `faultline new-connector`.

look() reads the names, the types and a few rows of every table, with the read-only login. guess() decides from that what each table is for, and needs
no database. write() makes the file. Only names go into it, never a value from a record. Each guess is marked GUESS with its reason, and what was not
found is marked CHANGE with an example. Nothing is assumed silently, and nothing runs before a person has read it."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from .connectors.base import PlatformError
from .connectors.company import quoted
from .connectors.duck import DuckDbConnector
from .connectors.postgres import PostgresConnector, tables_read
from .hints import HINTS

ROWS = 2000                 # how many rows of a table are looked at
IS_SQL = re.compile(r"^\s*(?:--[^\n]*\n\s*)*(?:with|select)\b", re.IGNORECASE)
PERSONAL = re.compile(r"(?:^|_)(?:name|email|mail|phone|mobile|address|birth\w*|passport|account|card|iban|user|author|person)(?:_|$)", re.IGNORECASE)
GOOD_STATES, BAD_STATES = {"success", "succeeded", "ok", "done", "completed", "finished", "passed"}, {"failed", "failure", "error", "errored"}
VERSION = r"version|(?:^|_)rev(?:ision)?(?:_|$)"
LENGTH = re.compile(r"(?:^|_)(second|minute|hour)s?(?:_|$)|duration|waiting", re.IGNORECASE)
OWN = {"pg_catalog", "information_schema", "pg_toast"}


@dataclass
class Table:
    schema: str
    name: str
    columns: dict[str, str]             # column -> text, number, whole, bool, date, time or other
    rows: list[dict] = field(default_factory=list)      # the first rows. They stay in memory
    several: bool = False               # another schema has a table with this name too

    @property
    def called(self) -> str:
        return f"{safe(self.schema)}.{safe(self.name)}" if self.several else safe(self.name)

    def of(self, *kinds: str) -> list[str]:
        return [name for name, kind in self.columns.items() if kind in kinds]

    def values(self, column: str) -> list:
        return [row[column] for row in self.rows if row[column] is not None]

    def unique(self, column: str) -> bool:
        values = self.values(column)
        return len(values) > 20 and len(set(values)) == len(values)

    def named(self, pattern: str, *kinds: str) -> str | None:
        """The first column of these kinds whose name fits."""
        return next((name for name in self.of(*kinds) if re.search(pattern, name, re.IGNORECASE)), None)


@dataclass
class Part:
    code: list[str]
    why: str | None = None              # why we guessed this. None: not found


def safe(name: str) -> str:
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else quoted(name)


def as_name(column: str, name: str) -> str:
    return name if column == name else f"{safe(column)} AS {name}"


def kind_of(type_name: str) -> str:
    text = type_name.lower()
    for kind, pattern in (("bool", r"^bool"), ("time", r"^timestamp|^datetime"), ("date", r"^date$"), ("whole", r"^(?:big|small|huge|tiny)?int(?:\d+|eger)?\b|^(?:big)?serial"),
                          ("number", r"^numeric|^decimal|^double|^real|^float"), ("text", r"char|text|string|uuid")):
        if re.search(pattern, text):
            return kind
    return "other"


# --- Look ---

def look(url: str) -> tuple[list[Table], type]:
    """Every table that the login can read. A login that can write is refused, exactly as at every start."""
    base = DuckDbConnector if is_file(url) else PostgresConnector
    first = type("Look", (base,), {"name": "look", "title": "The platform", "schema": "main" if is_file(url) else "public"})
    with first._connect(url) as conn:
        found = conn.execute("SELECT table_catalog, table_schema, table_name, column_name, data_type FROM information_schema.columns ORDER BY table_schema, table_name, ordinal_position").fetchall()
    tables: dict[tuple[str, str], Table] = {}
    for _, schema, name, column, type_name in found:
        if schema not in OWN:
            tables.setdefault((schema, name), Table(schema, name, {})).columns[column] = kind_of(type_name)
    if not tables:
        raise PlatformError("This login sees no tables. Give it the right to read them: " + HINTS["Read-only login"].example)
    names = [name for _, name in tables]
    for table in tables.values():
        table.several = names.count(table.name) > 1
    one = next(iter(tables.values()))
    opened = type("Look", (base,), {"name": "look", "title": "The platform", "schema": list(dict.fromkeys(schema for schema, _ in tables)), "raw_table": one.name if base is DuckDbConnector else f"{one.schema}.{one.name}"})
    with opened(url) as platform:       # tries one write, which must be refused
        for table in tables.values():
            columns = ", ".join(map(quoted, table.columns))
            table.rows = platform._ask(f"SELECT {columns} FROM {quoted(found[0][0])}.{quoted(table.schema)}.{quoted(table.name)} LIMIT {ROWS}").result
    return list(tables.values()), base


# --- Guess ---

def guess(tables: list[Table]) -> dict[str, Part]:
    parts: dict[str, Part] = {}
    steps = next((t for t in tables for c in t.of("text") if sum(bool(IS_SQL.match(v)) for v in t.values(c)) * 2 > max(len(t.rows), 1)), None)
    body = step = None
    if steps:
        body = next(c for c in steps.of("text") if sum(bool(IS_SQL.match(v)) for v in steps.values(c)) * 2 > len(steps.rows))
        others = [c for c in steps.of("text") if c != body]
        step = steps.named(r"^(?:step|job|task|model|name)", "text") if others else None
        step = step if step and step != body else next(iter(sorted(others, key=lambda c: len(set(steps.values(c))))), None)
    version = steps and (steps.named(VERSION, "whole") or next(iter(steps.of("whole")), None))
    if not (steps and step and version):
        steps = None
        parts["steps"] = Part(['steps = Steps("SELECT step, version, body AS sql FROM your_table")'])
    else:
        parts["steps"] = Part([f'steps = Steps("SELECT {as_name(step, "step")}, {as_name(version, "version")}, {as_name(body, "sql")} FROM {steps.called}")'], f"{steps.name}.{body} holds SQL")
    names = set(steps.values(step)) if steps else set()
    made = [t for t in tables if t.name in names]

    runs = next((r for t in tables if t is not steps and t not in made and (r := runs_in(t, names))), None)
    parts["runs"] = runs[1] if runs else Part(['runs = Runs("SELECT run_no AS run, step, version, status, started_at, finished_at FROM your_table")'])
    log = next((r for t in tables if t is not steps and t not in made and not (runs and t is runs[0]) and (r := changes_in(t, names, parts["steps"]))), None)
    parts["changes"] = log[1] if log else Part(['changes = Changes("SELECT ref, layer, target, summary, before_ref, after_ref, went_live AS effective_at FROM your_table")'])

    number = next((found for t in sorted(made, key=lambda t: len(t.columns)) if (found := number_in(t))), None)
    parts["number"] = number or Part(['number = TheNumber("your_number", "Your number", step="your_last_step", kind="percent", bad="lower", sql="SELECT day, value FROM your_table")'])

    known = [t for t in (steps, runs and runs[0], log and log[0]) if t]
    sources = [t for t in tables if t not in made and t not in known]
    parts["records"], record, source = records_in(sources, made)
    parts["copies"] = copies_of(sources, steps.values(body) if steps else [], source, record)
    parts["schemas"] = Part([f"schemas = {list(dict.fromkeys(t.schema for t in tables if t in known or t in made or t in sources)) or ['public']}"], "every schema with tables that this login can read. Put them in the order of your pipeline's search_path")
    return parts


def runs_in(table: Table, steps: set) -> tuple[Table, Part] | None:
    step = next((c for c in table.of("text") if steps & set(table.values(c))), None)
    times = table.of("time")
    state = table.named(r"^(?:status|state|result|outcome)", "text")
    if not (step and times and state):
        return None
    run = table.named(r"run|build|batch", "whole", "text") or table.named(r"id$|no$", "whole", "text")
    version = table.named(VERSION, "whole")
    if not (run and version):
        return None
    start, end = table.named(r"start|began|begin|begun", "time") or times[0], table.named(r"finish|(?:^|_)end|complet|done", "time") or times[-1]
    message = table.named(r"message|error", "text")
    chosen = [f"{as_name(run, "run")}", f"{as_name(step, "step")}", f"{as_name(version, "version")}", f"{as_name(state, "status")}", f"{as_name(start, "started_at")}", f"{as_name(end, "finished_at")}"]
    chosen += [f"{as_name(message, "message")}"] if message else []
    seen = {str(value) for value in table.values(state)}
    words = [f'{name}="{found[0]}"' for name, known in (("success", GOOD_STATES), ("failed", BAD_STATES)) if (found := sorted(v for v in seen if v.lower() in known)) and found[0] != name and '"' not in found[0]]
    return table, Part([f'runs = Runs("SELECT {", ".join(chosen)} FROM {table.called}"{"".join(", " + word for word in words)})'],
                       f"{table.name} names your steps, with a state and a time. Check the words for a state that is over, and give them in ended=(...)")


def changes_in(table: Table, steps: set, kept: Part) -> tuple[Table, Part] | None:
    before, after, when = table.named(r"before|old|previous|from|^was", "text", "whole"), table.named(r"after|new|to_|^became|^now", "text", "whole"), next(iter(table.of("time")), None)
    target = next((c for c in table.of("text") if steps & set(table.values(c))), None) or table.named(r"target|item|object|what", "text")
    if not (before and after and when and target) or before == after:
        return None
    ref = next((c for c in table.columns if table.columns[c] in ("text", "whole") and re.search(r"ref|id|no$|number", c, re.IGNORECASE)), None) or target
    summary, layer = table.named(r"summary|title|text|descr|comment|reason", "text") or target, table.named(r"layer|area|kind|type", "text")
    otherwise = f"CAST({as_name(layer, "text")})" if layer else "'config'"
    is_code = f"CASE WHEN {safe(target)} IN (SELECT step FROM ({kept.code[0].split(chr(34))[1]}) kept) THEN 'code' ELSE {otherwise} END" if kept.why else otherwise
    chosen = [f"{as_name(ref, "ref")}", f"{is_code} AS layer", f"{as_name(target, "target")}", f"{as_name(summary, "summary")}", f"{as_name(before, "before_ref")}", f"{as_name(after, "after_ref")}", f"{as_name(when, "effective_at")}"]
    return table, Part([f'changes = Changes("""SELECT {", ".join(chosen)}', f'FROM {table.called}""")'],
                       f"{table.name} has a value from before and after, and a time. A change of SQL must have the layer 'code', and before_ref and after_ref must be its versions")


def number_in(table: Table) -> Part | None:
    day = next((c for c in table.of("date", "time") if table.values(c) and len(set(table.values(c))) == len(table.values(c))), None)
    numbers = [c for c in table.of("number") + table.of("whole")]
    if not (day and numbers):
        return None
    column = numbers[0]
    values = [float(v) for v in table.values(column)]
    length = LENGTH.search(column)
    percent = re.search(r"pct|percent|perc", column, re.IGNORECASE)
    kind = "percent" if percent else "duration" if length else "rate" if values and max(values) <= 1 and min(values) >= 0 else "count" if table.columns[column] == "whole" else "amount"
    unit = f', unit="{length[1].lower()}s"' if kind == "duration" and length[1] else ""
    title = column.replace("_", " ").strip().capitalize().replace('"', "'")
    more = f". Other numbers there: {', '.join(numbers[1:])}" if numbers[1:] else ""
    return Part([f'number = TheNumber({column!r}, "{title}", step={table.name!r}, kind="{kind}"{unit}, bad="{'higher' if kind == 'duration' else 'lower'}",', f'                   sql="SELECT {as_name(day, "day")}, {as_name(column, "value")} FROM {table.called}")'],
                f"{table.name} has one row for each day{more}. Check the kind, add unit=\"...\" for an amount, and say whether lower or higher is bad")


def records_in(sources: list[Table], made: list[Table]) -> tuple[Part, str | None, Table | None]:
    """The source table with one row for each record. Best is one whose ID a step uses together with yes or no."""
    found = []
    for table in sources:
        day = next(iter(table.of("date") or table.of("time")), None)
        for record in table.of("text", "whole"):
            if day and table.unique(record):
                judged = next(((t, yes) for t in made if record in t.columns for yes in t.of("bool")), None)
                found.append((judged is not None, any(record in t.columns for t in made), len(table.rows), table, record, day, judged))
    if not found:
        return Part(['records = Records("records", good="good", bad="bad", groups=[], sql="""', "SELECT day, record, 'good' AS result, happened_at FROM your_table\"\"\")"]), None, None
    *_, table, record, day, judged = max(found, key=lambda one: one[:3])
    is_day = safe(day) if table.columns[day] == "date" else None
    when = next(iter(table.of("time")), day)
    groups = [c for c in table.of("text") if c != record and not PERSONAL.search(c) and 2 <= len(set(table.values(c))) <= 50]
    code = [f'records = Records({table.name!r}, good="good", bad="bad", groups={groups!r}, sql="""',
            f"SELECT {'s.' + is_day if is_day else f'CAST(s.{as_name(day, "date")})'} AS day, s.{as_name(record, "record")}, CAST(s.{as_name(when, "timestamp")} with time zone) AS happened_at{''.join(f', s.{safe(c)}' for c in groups)},"]
    if judged:
        result, yes = judged
        code += [f"       CASE WHEN r.{safe(record)} IS NULL THEN 'missing' WHEN r.{safe(yes)} THEN 'good' ELSE 'bad' END AS result",
                 f"FROM {table.called} s LEFT JOIN {result.called} r ON r.{safe(record)} = s.{safe(record)}\"\"\", step={result.name!r})"]
        why = f"{record} is different in every row of {table.name}, and {result.name}.{yes} says yes or no for it. Check that yes means good, and call the results by your words"
    else:
        code += ["       'good' AS result        -- CHANGE: good, bad or missing for each record. Without it no record is ever bad", f'FROM {table.called} s""")']
        why = f"{record} is different in every row of {table.name}. No step says yes or no for it, so the result is not guessed"
    return Part(code, why + ". Leave out records that the number does not count"), record, table


def copies_of(sources: list[Table], texts: list[str], source: Table | None, record: str | None) -> Part:
    read = {name.lower() for text in texts for name in tables_read(text)}
    chosen = [t for t in sources if t.name.lower() in read] or ([source] if source else [])
    if not chosen:
        return Part(["copies = {\"your_source_table\": Copy(private=[\"your_id\"])}"])
    code = ["copies = {"]
    date_column = source and next(iter(source.of("date")), None)
    clock = source and next(iter(source.of("time")), None)
    on_days = f"{safe(date_column)} = ANY(%s)" if date_column else f"CAST({safe(clock)} AS date) = ANY(%s)" if clock else None
    for table in chosen:
        private = [c for c in table.columns if c == record or PERSONAL.search(c) and table.columns[c] in ("text", "whole")]
        said = [f"private={private!r}"] if private else []
        if table is source and on_days:
            said.append(f"day={date_column!r}" if date_column else f'where="{on_days}"')
        elif on_days and record in table.columns:
            said.append(f'where="{safe(record)} IN (SELECT {safe(record)} FROM {source.called} WHERE {on_days})"')
        name = f"{table.schema}.{table.name}" if table.several else table.name
        code.append(f"    {name!r}: Copy({', '.join(said)}),")
    return Part(code + ["}"], "these source tables are read by your steps. PLEASE READ: every private column must be in private=[...]. We looked only at the names of the columns")


# --- Write ---

WHY = {"schemas": "The schemas that your pipeline uses, in the order of its search_path",
       "records": "The records behind the number, each one good, bad or missing. They show who is affected, and what the bad ones share",
       "copies": HINTS["Test run in the sandbox"].good_for, "number": HINTS["The number"].good_for, "steps": HINTS["Steps and what they read"].good_for,
       "runs": HINTS["Pipeline runs"].good_for, "changes": HINTS["Change log"].good_for}


def write(parts: dict[str, Part], duck: bool, module: str) -> str:
    base, url = ("DuckDbCompany", "CONNECT_DUCKDB") if duck else ("SqlCompany", "PLATFORM_DB_URL")
    lines = [f'"""Your company\'s connector for FAULTLINE, a first version that was written by `faultline new-connector`. Everything that FAULTLINE knows about you is here.',
             "", "GUESS   we looked at your tables and think this is right. Read it, correct it, and then delete the mark",
             "CHANGE  we did not find this. Write it yourself. The guide shows how: https://github.com/t-r-samiksha/FaultLine/blob/main/docs/INTEGRATION.md",
             "", f'The login comes from {url} in the file .env, never from this file. FAULTLINE finds this class by FAULTLINE_CONNECTOR={module}:Connector"""',
             "import os", "", f"from faultline.connectors.company import Changes, Copy, {base}, Records, ReplaceValue, Runs, Setting, StepCheck, Steps, TheNumber    # noqa: F401", "", "",
             f"class Connector({base}):", '    name, title = "your_company", "Your company"      # CHANGE: a short name for saved reports, and the name on the pages',
             f'    default_url = os.getenv("{url}", "")']
    for name in ("schemas", "number", "records", "steps", "runs", "changes", "copies"):
        part = parts[name]
        lines.append("")
        lines.append(f"    # GUESS: {part.why}" if part.why else f"    # CHANGE: not found. {WHY[name]}")
        lines += [f"    {line}" if number == 0 or not in_text(part.code[:number]) else line for number, line in enumerate(part.code)]
    lines += ["", "    # CHANGE, if you have it. Each one makes a better answer possible, and `faultline check` says what it is good for:",
              '    # undo = [Setting("your_settings", "your_value", {"your_key": "target"})]                 a changed setting can then be proven',
              '    # checks = [StepCheck("your_step", "rows", "SELECT day, count(*) AS number FROM your_step GROUP BY 1")]      shows where it goes wrong first',
              '    # published = Published(...), notes = Notes(...), questions = [Question(...)]', ""]
    return "\n".join(lines)


def in_text(code: list[str]) -> bool:
    """Are we inside a text with three quotes?"""
    return "\n".join(code).count('"""') % 2 == 1


def nothing_seen() -> dict[str, Part]:
    """The same file when there is no login yet: every part is marked CHANGE."""
    return guess([]) | {"schemas": Part(['schemas = ["your_schema"]'])}


def is_file(url: str) -> bool:
    """A DuckDB platform is a file, and not an address."""
    return Path(url).suffix in (".duckdb", ".db", ".ddb") or Path(url).is_file()
