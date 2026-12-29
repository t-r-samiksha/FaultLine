"""What every connector to a PostgreSQL platform shares: a login that cannot write, one snapshot, and exact requests."""
import hashlib
import re
import secrets
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Iterator

import psycopg
from psycopg import sql

from ..names import Places, after_from
from .base import Fact, LastRun, PlatformBusy, PlatformError, PlatformUnavailable

# Shorter than the second after which the database looks for deadlocks, so we always give way first.
LOCK_WAIT = "-c lock_timeout=500"

READABLE_TABLES = """
SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'p') AND has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT') ORDER BY 1, 2"""

NOT_OPEN = """
SELECT name FROM unnest(%s::text[]) AS name WHERE NOT EXISTS (
  SELECT 1 FROM pg_namespace n WHERE n.nspname = name AND has_schema_privilege(n.oid, 'USAGE')) ORDER BY 1"""

# Tables that this login could change, in any schema of the platform's database.
WRITABLE_TABLES = """
SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_t%'
  AND (has_any_column_privilege(c.oid, 'INSERT, UPDATE') OR has_table_privilege(c.oid, 'DELETE, TRUNCATE')) ORDER BY 1"""

# What an error of a job is about: (kind, pattern that finds the object).
ERRORS = [("schema", r"column \W?(?:\w+\.)?(\w+)\W? does not exist"),
          ("schema", r"relation \W?(?:\w+\.)?(\w+)\W? does not exist"),
          ("denial", r"permission denied for (?:table|view|relation|schema) \W?(\w+)"),
          ("quota", r"quota exceeded for .*?\bof service \W?(\w+)"),        # as Google Cloud writes it
          ("quota", r"quota exceeded for \W?(\w+)"),
          ("outage", r"(\w+)\W? is (?:unavailable|unreachable)"),
          # A program that is not SQL. The error names its file.
          ("code", r"(?:\w*(?:Error|Exception)\b.*?\W|\bFile \W(?=.*(?:Error|Exception))(?:[\w.-]*/)*)([\w-]+)\.(?:py|js|ts|java|kt|go|rb|cs|php|scala)\b")]

# The current time would give another answer in the sandbox. age() with one value also uses today.
CURRENT_TIME = re.compile(
    r"\b(?:now|clock_timestamp|statement_timestamp|transaction_timestamp|timeofday)\s*\("
    r"|\b(?:current_date|current_time|current_timestamp|localtime|localtimestamp)\b"
    r"|'\s*(?:now|today|yesterday|tomorrow)\s*'|\bage\s*\([^,()]*\)", re.IGNORECASE)


@contextmanager
def platform_errors():
    """Say why the platform could not be read, for callers that will try again."""
    try:
        yield
    except psycopg.errors.LockNotAvailable:
        raise PlatformBusy("The platform's tables are locked") from None
    except psycopg.Error as error:
        raise PlatformUnavailable(f"The platform cannot be read: {error}") from None


def without_comments(text: str) -> str:
    """Text inside quotes is matched first, so a quoted '--' does not start a comment."""
    return re.sub(r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text, flags=re.DOTALL)


def tables_read(text: str) -> list[str]:
    """The names after FROM and JOIN in a query, without their schema."""
    return [words[-1].strip('"') for words in after_from(text)]


def in_utc(when) -> str:
    """The same moment always as the same text, whatever time zone the database answers in."""
    return (datetime.fromisoformat(when) if isinstance(when, str) else when).astimezone(timezone.utc).isoformat()


def describe_error(line: str, account: str | None) -> dict:
    error = {"kind": "other", "object": None, "account": account, "text": line[:300]}
    for kind, pattern in ERRORS:
        if match := re.search(pattern, line, re.IGNORECASE):
            return error | {"kind": kind, "object": match[1]}
    return error


def plain(value):
    """Turn a database value into a JSON value."""
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Decimal):
        return round(float(value), 4)
    return value.isoformat() if isinstance(value, date) else value


class PostgresConnector:
    """A connector sets these, and adds the questions in base.py."""
    name: str
    title: str
    schema: str | list[str]     # one schema, or several in the order of the pipeline's search_path
    default_url: str            # the address with the read-only login. Take it from the environment, never write it in the file
    raw_table: str              # a source table that this login must not be able to change. With its schema if two schemas have it
    newest_run_sql: str         # one row for each step of the newest run, with its state in the column `status`
    ended: set[str]             # the states of a step that is over
    run_every: timedelta | None = None      # for example timedelta(days=1). Then a run that does not come is reported
    run_grace = timedelta(hours=1)
    time_now_sql: str | None = None         # only for test data whose date stands still. Otherwise this computer's clock is used
    role, kind, tested = "Main database", "PostgreSQL", "A real PostgreSQL 16 server in Docker"      # these and the next are for the Connect page
    can_prove = "PROVEN for the changes that the connector can undo"

    def __init__(self, url: str | None = None, hold: bool = False):
        """hold makes a reset wait until we have finished reading. A snapshot alone does not stop one."""
        self.conn = self._connect(url or self.default_url, LOCK_WAIT if hold else "")
        try:
            self._refuse_if_writable()
            tables = self.conn.execute(READABLE_TABLES, (self.schemas(),)).fetchall() if hold else []
            self.conn.rollback()
            # One read-only snapshot, so every fact comes from the same moment.
            self.conn.read_only = True
            self.conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            if tables:      # before the snapshot, or a reset could slip in between
                self.conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE").format(
                    sql.SQL(", ").join(sql.Identifier(*table) for table in tables)))
            self.conn.execute("SELECT 1")       # opens the snapshot, so later savepoints stay inside it
            self._opened()
        except BaseException:
            self.conn.close()
            raise
        self._salt = secrets.token_hex(16)      # makes the replacement IDs impossible to guess

    @classmethod
    def schemas(cls) -> list[str]:
        return [cls.schema] if isinstance(cls.schema, str) else list(cls.schema)

    @classmethod
    def schema_words(cls) -> str:
        return f"the schema{'s' if len(cls.schemas()) > 1 else ''} {', '.join(cls.schemas())}"

    @classmethod
    def search_path(cls) -> str:
        return ",".join(name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else '"' + name.replace('"', '""') + '"' for name in cls.schemas())

    def result_counts(self, day: date) -> Fact:
        return self._ask(f"SELECT priority, result, count(*) AS records FROM ({self.record_results_sql()}) every_record GROUP BY 1, 2 ORDER BY 1, 2", (day,))

    def table_places(self) -> Places:
        """Every table that this login can see in the company's schemas."""
        return Places(tuple(self.schemas()), frozenset(tuple(row) for row in self.conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema = ANY(%s)", (self.schemas(),)).fetchall()))

    def _place(self, table: str) -> tuple[str, str]:
        """The schema and the plain name of a table."""
        first = self.schemas()[0]
        return (first, table) if len(self.schemas()) == 1 else self.table_places().find(table) or (first, table)

    def _table(self, table: str) -> sql.Identifier:
        """For copy_table: the table with its schema, safely quoted."""
        return sql.Identifier(*self._place(table))

    def _opened(self) -> None:
        """For a connector that must look at the platform before its first question."""

    def _prepare(self, query: str) -> str:
        """For a connector that must adapt its queries."""
        return query

    @classmethod
    def holding(cls, url: str | None = None):
        with platform_errors():
            return cls(url, hold=True)

    @classmethod
    def newest_run(cls, url: str | None = None) -> LastRun | None:
        """One quick look for the watcher. It never waits long, and never blocks the pipeline."""
        with platform_errors(), cls._connect(url or cls.default_url, LOCK_WAIT, tries=1) as conn:
            return cls._read_last_run(conn)

    def last_run(self) -> LastRun | None:
        return self._read_last_run(self.conn)

    @classmethod
    def _read_last_run(cls, conn) -> LastRun | None:
        cursor = conn.execute(cls.newest_run_sql)
        names, rows = [column.name for column in cursor.description], cursor.fetchall()
        state = names.index("status")
        if not rows:
            return None
        started = [value for row in rows for name, value in zip(names, row) if name in ("started_at", "began") and value is not None]      # a skipped step never started
        return LastRun(key=hashlib.sha256(repr([[str(value) for value in row] for row in rows]).encode()).hexdigest(),
                       finished=all(row[state] in cls.ended for row in rows), at=max(started, default=None))

    @classmethod
    def time_now(cls, url: str | None = None) -> datetime:
        if cls.time_now_sql is None:
            return datetime.now(timezone.utc)
        with platform_errors(), cls._connect(url or cls.default_url, LOCK_WAIT, tries=1) as conn:
            return conn.execute(cls.time_now_sql).fetchone()[0]

    def release(self) -> None:
        """End the snapshot and its locks, so the pipeline can run. Later reads each see the newest data."""
        self.conn.rollback()
        self.conn.autocommit = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    @classmethod
    def _connect(cls, url: str, options: str = "", tries: int = 3):
        if not url:
            raise PlatformError("There is no address for the platform. Put PLATFORM_DB_URL with the read-only login in the file .env")
        path = cls.search_path().replace("\\", "\\\\").replace(" ", "\\ ")
        for attempt in range(tries):
            try:
                return psycopg.connect(url, connect_timeout=5,
                                       options=f"-c search_path={path} -c statement_timeout=30000 {options}")
            except psycopg.OperationalError as error:
                last = error
        raise PlatformUnavailable(f"Cannot reach the platform after {tries} tries: {last}")

    def _refuse_if_writable(self) -> None:
        """Try a write that would change no rows. It must be refused, and this login must have no right to write in any of the schemas."""
        if len(self.schemas()) > 1 and (closed := [name for name, in self.conn.execute(NOT_OPEN, (self.schemas(),))]):
            raise PlatformUnavailable(f"There is no schema {' and no schema '.join(closed)}, or this login has no right to use it.")
        try:
            self.conn.execute(sql.SQL("DELETE FROM {} WHERE false").format(sql.Identifier(*self.raw_table.split("."))))
        except psycopg.errors.InsufficientPrivilege:
            self.conn.rollback()
            if writable := [name for name in self.writable_tables() if name.split(".")[0] in self.schemas()]:
                raise PlatformError(f"This login can write to {', '.join(writable[:5])}. FAULTLINE needs a read-only login.") from None
            return
        except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
            raise PlatformUnavailable(f"There is no table {self.raw_table} in {self.schema_words()}, or the platform has no data yet.") from None
        finally:
            self.conn.rollback()
        raise PlatformError("This login can write to the platform. FAULTLINE needs a read-only login.")

    def writable_tables(self) -> list[str]:
        """For the connection check. The start tries one write; this looks at the rights to every table."""
        return [name for name, in self.conn.execute(WRITABLE_TABLES)]

    def server_started(self) -> str:
        """Tells two database servers apart, for the connection check."""
        return str(self.conn.execute("SELECT pg_postmaster_start_time()").fetchone()[0])

    def _ask(self, query: str, params: tuple = ()) -> Fact:
        """Run one query. If a table or column is gone, the answer is empty and the request says why."""
        query = self._prepare(query)
        request = query.strip()
        if params:
            request += f"\n-- parameters: {plain(params)}"
        try:
            with self.conn.transaction():       # a savepoint, so one failed query does not end the snapshot
                cursor = self.conn.execute(query, params or None)       # without parameters a percent sign is only a percent sign
                names = [column.name for column in cursor.description]
                rows = [dict(zip(names, map(plain, row))) for row in cursor]
        except (psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedTable, psycopg.errors.UndefinedFunction,
                psycopg.errors.DatatypeMismatch) as error:
            return Fact(f"{self.title} database", f"{request}\n-- not available: {error.diag.message_primary}", [])
        return Fact(f"{self.title} database", request, rows)

    def _columns(self, table: str) -> list[tuple[str, str]]:
        return self.conn.execute(
            "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = to_regclass(%s) AND attnum > 0 AND NOT attisdropped ORDER BY attnum",
            (self._table(table).as_string(),)).fetchall()

    def _lineage(self, query: str) -> Fact:
        """The inputs of each step, read from its SQL. The query gives (step, SQL). Only the pairs are kept."""
        steps = self.conn.execute(query).fetchall()
        places = self.table_places().with_steps(sorted({step for step, _ in steps}), [text for _, text in steps])
        pairs = {(places.called(place), step) for step, text in steps for place in places.read_by(text) if place != places.find(step)}
        return Fact(f"{self.title} deployed SQL", query + "\n-- then: table names after FROM and JOIN",
                    [list(pair) for pair in sorted(pairs)])

    def _copy_rows(self, query) -> Iterator[bytes]:
        """For copy_table: the rows of a query as the sandbox wants them. Let the query replace the record IDs."""
        with self.conn.cursor().copy(sql.SQL("COPY ({}) TO STDOUT").format(query)) as copy:
            yield from (bytes(block) for block in copy)

    def uses_current_time(self, code: str) -> bool:
        return bool(CURRENT_TIME.search(without_comments(code)))
