"""What every connector to a platform in a DuckDB file shares, and a sandbox that is a second, temporary DuckDB file.

It makes DuckDB answer the calls that the PostgreSQL connector uses, so a company writes its class in the same way for both."""
import csv
import io
import os
import re
import secrets
import tempfile
import threading
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

from psycopg import sql

from ..names import Places, own_schemas
from ..sandbox import SandboxError, any_of, lay_out, places_of
from .base import Fact, PlatformBusy, PlatformError, PlatformUnavailable, Undo
from .postgres import PostgresConnector

SECONDS = 30            # for one query
MEMORY = "1GB"
ATTACHED = "the_company_file"


def library():
    try:
        import duckdb
    except ImportError:
        raise PlatformUnavailable("The library duckdb is not installed. Install FAULTLINE with the extra [duckdb]") from None
    return duckdb


class Cursor:
    def __init__(self, found):
        self.description = [SimpleNamespace(name=column[0]) for column in found.description or []]
        self.fetchall, self.fetchone = found.fetchall, found.fetchone

    def __iter__(self):
        return iter(self.fetchall())


class Database:
    """One DuckDB connection with the calls of a PostgreSQL one. A query that takes too long is stopped."""

    def __init__(self, file: str, schema: str | None, read_only: bool):
        self.duckdb = library()
        # A program that opens one file twice gets one shared DuckDB, and `lock` for one reader would then refuse the next one.
        # So each reader gets its own empty DuckDB in memory, and the file is attached to it.
        self.raw = self.duckdb.connect(":memory:" if read_only else file, config={"memory_limit": MEMORY, "threads": 2})
        try:
            if read_only:
                self.raw.execute("ATTACH '{}' AS {} (READ_ONLY)".format(file.replace("'", "''"), ATTACHED))
                self.raw.execute(f"USE {ATTACHED}")
                schema = schema and ",".join(f"{ATTACHED}.{name}" for name in re.findall(r'"(?:[^"]|"")*"|[^,"]+', schema))
            self.raw.execute("SET TimeZone = 'UTC'")
            if schema:
                self.raw.execute("SET search_path = '{}'".format(schema.replace("'", "''")))
        except self.duckdb.Error:
            self.raw.close()
            raise

    def lock(self) -> None:
        """From now on no SQL can read or write another file, use the network, or change this setting."""
        self.raw.execute("SET enable_external_access = false")
        self.raw.execute("SET lock_configuration = true")

    def execute(self, query, params=None) -> Cursor:
        text = query if isinstance(query, str) else query.as_string()
        if params:
            text = text.replace("%s", "?")
        timer = threading.Timer(SECONDS, self.raw.interrupt)
        timer.start()
        try:
            return Cursor(self.raw.execute(text, list(params or ())))
        finally:
            timer.cancel()

    @contextmanager
    def transaction(self):
        """The file is open for reading only, so there is nothing to undo."""
        yield

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class DuckDbConnector(PostgresConnector):
    default_url = os.getenv("CONNECT_DUCKDB", "")       # the path of the file
    kind, tested = "DuckDB", "A real DuckDB 2.0 file, replayed in a second one"

    def __init__(self, url: str | None = None, hold: bool = False):
        super().__init__(url)       # nobody can change the file while it is open, so there is nothing to hold

    @classmethod
    def _connect(cls, url: str, options: str = "", tries: int = 3) -> Database:
        if not Path(url).is_file():
            raise PlatformUnavailable("There is no DuckDB file. Set CONNECT_DUCKDB")
        duckdb = library()
        try:
            opened = Database(url, cls.search_path(), read_only=True)
            opened.lock()
            return opened
        except duckdb.IOException:
            raise PlatformBusy("The DuckDB file is in use by a program that writes to it, or it is no DuckDB file") from None
        except duckdb.Error as error:
            if "already attached" in str(error):        # the same, when that program is this one
                raise PlatformBusy("The DuckDB file is in use by a program that writes to it") from None
            raise PlatformUnavailable(f"The DuckDB file cannot be read ({type(error).__name__})") from None

    def _refuse_if_writable(self) -> None:
        duckdb = library()
        try:
            self.conn.execute(f"DELETE FROM {self.raw_table} WHERE false")
        except duckdb.InvalidInputException as error:
            if "read-only" in str(error):
                return
            raise
        except (duckdb.CatalogException, duckdb.BinderException):
            raise PlatformUnavailable(f"There is no table {self.raw_table} in {self.schema_words()}, or the platform has no data yet.") from None
        raise PlatformError("This DuckDB file is open for writing. FAULTLINE needs it read-only.")

    def writable_tables(self) -> list[str]:
        return []                   # the whole file is open for reading only

    def server_started(self) -> str:
        return f"file {Path(self.default_url).resolve()}"

    def _ask(self, query: str, params: tuple = ()) -> Fact:
        duckdb = library()
        try:
            return super()._ask(query, params)
        except (duckdb.BinderException, duckdb.CatalogException, duckdb.ConversionException) as error:
            return Fact(f"{self.title} database", f"{self._prepare(query).strip()}\n-- not available: {str(error).splitlines()[0]}", [])

    def _columns(self, table: str) -> list[tuple[str, str]]:
        return self.conn.execute("SELECT column_name, lower(data_type) FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
                                 "ORDER BY ordinal_position", self._place(table)).fetchall()

    def _copy_rows(self, query: str, params: tuple = ()) -> Iterator[bytes]:
        """For copy_table: the answer as the sandbox wants it. Let the query replace the record IDs, so the real ones never reach this program."""
        return as_csv(self.conn.execute(query, params).fetchall())

    def open_sandbox(self) -> "DuckSandbox":
        return DuckSandbox()


def as_csv(rows: list[tuple]) -> Iterator[bytes]:
    """NULL becomes \\N without quotes."""
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    for row in rows:
        writer.writerow([r"\N" if value is None else f"[{', '.join(map(str, value))}]" if isinstance(value, list) else value for value in row])
    yield text.getvalue().encode()


class DuckSandbox:
    """The same three calls as the PostgreSQL sandbox: load, load_needed and run. Its file is deleted at the end."""

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="faultline-", ignore_cleanup_errors=True)
        self.db = Database(str(Path(self.folder.name) / "sandbox.duckdb"), None, read_only=False)
        self.db.execute("CREATE SCHEMA inputs")
        self.places, self.locked = Places(), False      # the company's schemas. load asks the connector

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()
        self.folder.cleanup()

    def stop(self) -> None:
        self.db.raw.interrupt()

    def contents_of(self, step: str) -> str:
        return f"SELECT NULL::date, coalesce(sum(hash(whole) % 4294967296), 0) FROM {step} whole"

    def contents_for(self, step: str, records: list[str]) -> str:
        return f"{self.contents_of(step)} WHERE regexp_matches(CAST(whole AS text), {any_of(records)})"

    def _fill(self, table: str, columns: list[tuple[str, str]], blocks) -> int:
        schema, plain = self.places.find(table) or (self.places.schemas[0], table)
        name = sql.Identifier(own_schemas(self.places, "inputs")[schema], plain).as_string()
        file = Path(self.folder.name) / f"{secrets.token_hex(6)}.csv"
        with file.open("wb") as out:
            for block in blocks:
                out.write(block)
        try:
            self.db.execute(f"CREATE TABLE {name} ({', '.join(f'{sql.Identifier(column).as_string()} {kind}' for column, kind in columns)})")
            self.db.execute(f"COPY {name} FROM '{file.as_posix()}' (FORMAT csv, HEADER false, NULL '\\N', AUTO_DETECT false, QUOTE '\"', ESCAPE '\"')")
            return self.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        except self.db.duckdb.Error as error:
            raise SandboxError(f"{table} could not be copied ({type(error).__name__})") from None
        finally:
            file.unlink()

    def load(self, connector, tables: list[str], days: list[date]) -> Fact:
        self.places = places_of(connector)
        for schema in own_schemas(self.places, "inputs").values():
            self.db.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        counts = [{"table": table, "rows": self._fill(table, *connector.copy_table(table, days))} for table in tables]
        return Fact(f"{connector.title} database", f"Copy raw tables to a separate DuckDB file for {[d.isoformat() for d in days]}, record IDs replaced", counts)

    def load_needed(self, undos) -> list[Fact]:
        facts = [Fact(need.source, f"Copy {need.name} to the sandbox, for undoing a change of this system",
                      [{"table": need.name, "rows": self._fill(need.name, need.columns, as_csv(need.rows))}]) for undo in undos for need in undo.needs]
        self.db.lock()              # everything is loaded. No SQL of the company runs before this
        self.locked = True
        return facts

    def run(self, steps: list[tuple[str, str]], repairs: list[Undo], metrics: dict[str, str], records: str,
            day: date) -> tuple[dict[str, dict[date, float]], list | None]:
        """Run the pipeline once in its own schema, read each metric and record, then roll everything back."""
        if not self.locked:
            raise SandboxError("The sandbox still can read files, so it runs nothing")
        duckdb, step, layout = self.db.duckdb, None, lay_out(self.places, "inputs", steps, repairs)
        self.db.execute("BEGIN")
        try:
            for schema in layout.run.values():
                self.db.execute(f"CREATE SCHEMA {schema}")
            for schema, table in sorted({layout.places.find(repair.name) for repair in repairs}):       # change a copy, never the inputs
                self.db.execute(f'CREATE TABLE {layout.run[schema]}."{table}" AS FROM {layout.inputs[schema]}."{table}"')
            self.db.execute(f"SET search_path = '{','.join(layout.path)}'")
            for repair in repairs:
                self.db.execute(layout.sql(repair.sql), repair.params)
            for step, select in steps:
                found = duckdb.extract_statements(select)
                if len(found) != 1 or found[0].type != duckdb.StatementType.SELECT:
                    raise SandboxError("SyntaxError", step, "ERROR: a step must be one SELECT")
                place = layout.places.find(step)
                self.db.execute(f'CREATE TABLE {layout.schema_of(place)}."{place[1]}" AS {re.sub(r";\s*$", "", layout.sql(select))}')
            step = None
            histories = {name: {when: float(value) for when, value in self.db.execute(layout.sql(query)) if value is not None} for name, query in metrics.items()}
            try:
                return histories, self.db.execute(layout.sql(records), (day,)).fetchall()
            except duckdb.Error:
                return histories, None
        except duckdb.Error as error:
            raise SandboxError(type(error).__name__, step, f"ERROR: {layout.in_company_words(str(error).splitlines()[0])}") from error
        finally:
            self.db.execute("ROLLBACK")
