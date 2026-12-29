"""A disposable copy of the platform's inputs, where the pipeline can be re-run safely."""
import os
import secrets
from datetime import date

import psycopg
from psycopg import sql

from faultline.connectors.base import Fact, Undo
from faultline.names import Layout, Places, own_schemas

SANDBOX_URL = os.getenv("SANDBOX_DB_URL", "postgresql://sandbox:sandbox@127.0.0.1:5435/sandbox")


MAX_ROWS = 5_000_000        # of one table. More would fill the disk and take longer than anybody waits
MAX_BYTES = 1_000_000_000   # of all tables together


class SandboxError(Exception):
    """The sandbox could not be used, or one run failed. step and error say where and why a run failed."""

    def __init__(self, message: str, step: str | None = None, error: str | None = None):
        super().__init__(message)
        self.step, self.error = step, error


class Sandbox:
    def __init__(self, url: str = SANDBOX_URL):
        try:
            self.conn = psycopg.connect(url, connect_timeout=5, options="-c statement_timeout=30000")
        except psycopg.OperationalError as error:
            raise SandboxError(f"Cannot reach the sandbox: {error}") from None
        self.places = Places()                              # the company's schemas. load asks the connector
        self.inputs = f"inputs_{secrets.token_hex(6)}"      # so two investigations never mix
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.inputs)))
        self.conn.commit()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.conn.rollback()
            for schema in {self.inputs, *own_schemas(self.places, self.inputs).values()}:
                self.conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
            self.conn.commit()
        finally:
            self.conn.close()

    def stop(self) -> None:
        """Called from another thread when a run takes too long. The run then fails."""
        self.conn.cancel()

    def contents_of(self, step: str) -> str:
        """A question for `run`: one number that is different when anything in this step's table is different."""
        return f"SELECT NULL::date, coalesce(sum(hashtext(whole::text)::bigint), 0) FROM {step} whole"

    def contents_for(self, step: str, records: list[str]) -> str:
        """The same for the rows that belong to these records. Their IDs come from data, so each is one quoted text."""
        return f"{self.contents_of(step)} WHERE {rows_of(records)}"

    def load(self, connector, tables: list[str], days: list[date]) -> Fact:
        """Copy the raw tables. The evidence keeps only the row counts."""
        not_too_big(connector, tables, days)
        counts, copied, self.places = [], 0, places_of(connector)
        for schema in own_schemas(self.places, self.inputs).values():
            self.conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        for table in tables:
            columns, blocks = connector.copy_table(table, days)
            name = self._create(table, columns)
            with self.conn.cursor() as cursor:
                with cursor.copy(sql.SQL("COPY {} FROM STDIN").format(name)) as copy:
                    for block in blocks:
                        copied += len(block)
                        if copied > MAX_BYTES:
                            raise SandboxError(f"The copy was stopped at {table}, because the tables hold more than {MAX_BYTES // 1_000_000} MB for these days. Nothing was replayed")
                        copy.write(block)
                counts.append({"table": table, "rows": cursor.rowcount})
            self.conn.execute(sql.SQL("ANALYZE {}").format(name))
        self.conn.commit()
        return Fact(f"{connector.title} database",
                    f"Copy raw tables to the sandbox for {[d.isoformat() for d in days]}, record IDs replaced",
                    counts)

    def _create(self, table: str, columns: list[tuple[str, str]]) -> sql.Identifier:
        schema, plain = self.places.find(table) or (self.places.schemas[0], table)
        name = sql.Identifier(own_schemas(self.places, self.inputs)[schema], plain)
        try:
            self.conn.execute(sql.SQL("CREATE TABLE {} ({})").format(name, sql.SQL(", ").join(
                sql.SQL("{} {}").format(sql.Identifier(column), sql.SQL(kind)) for column, kind in columns)))
        except psycopg.Error as error:
            raise SandboxError(f"The table {table} cannot be copied to the sandbox: {error.diag.message_primary}") from error
        return name

    def load_needed(self, undos) -> list[Fact]:
        """Rows of the company's other systems that a repair joins. One fact for each, with only the row count."""
        facts = []
        for need in [need for undo in undos for need in undo.needs]:
            name = self._create(need.name, need.columns)
            with self.conn.cursor() as cursor:
                with cursor.copy(sql.SQL("COPY {} FROM STDIN").format(name)) as copy:
                    for row in need.rows:
                        copy.write_row(row)
            self.conn.execute(sql.SQL("ANALYZE {}").format(name))
            facts.append(Fact(need.source, f"Copy {need.name} to the sandbox, for undoing a change of this system", [{"table": need.name, "rows": len(need.rows)}]))
        self.conn.commit()
        return facts

    def run(self, steps: list[tuple[str, str]], repairs: list[Undo],
            metrics: dict[str, str], records: str, day: date) -> tuple[dict[str, dict[date, float]], list | None]:
        """Run the pipeline once in its own schema, read each metric and record, then roll everything back.

        The records are None when they could not be read. That never makes the run itself fail."""
        step, layout = None, lay_out(self.places, self.inputs, steps, repairs)
        try:
            for schema in layout.run.values():
                self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            self.conn.execute(sql.SQL("SET LOCAL search_path = {}").format(sql.SQL(", ").join(map(sql.Identifier, layout.path))))
            for schema, table in sorted({layout.places.find(r.name) for r in repairs}):     # change a copy, never the inputs
                self.conn.execute(sql.SQL("CREATE TABLE {} AS TABLE {}").format(
                    sql.Identifier(layout.run[schema], table), sql.Identifier(layout.inputs[schema], table)))
            for repair in repairs:
                self.conn.execute(layout.sql(repair.sql), repair.params)
            for step, select in steps:
                place = layout.places.find(step)
                # prepare=True makes the database refuse more than one statement.
                self.conn.execute(sql.SQL("CREATE TABLE {} AS ").format(sql.Identifier(layout.schema_of(place), place[1]))
                                  + sql.SQL(layout.sql(select)), prepare=True)
            step = None
            histories = {name: {when: float(value) for when, value in self.conn.execute(layout.sql(query)) if value is not None}
                         for name, query in metrics.items()}
            try:
                with self.conn.transaction():
                    return histories, self.conn.execute(layout.sql(records), (day,)).fetchall()
            except psycopg.Error:
                return histories, None
        except psycopg.Error as error:
            raise SandboxError(type(error).__name__, step, f"ERROR: {layout.in_company_words(error.diag.message_primary or str(error))}") from error
        finally:
            self.conn.rollback()


def rows_of(records: list[str]) -> str:
    """True for a row that holds the ID of one of these records, in whatever column."""
    listed = ", ".join("'" + str(record).replace("'", "''").replace("\0", "") + "'" for record in records)
    return f"EXISTS (SELECT 1 FROM (SELECT unnest(ARRAY[{listed}]) AS id) ids WHERE strpos(CAST(whole AS text), ids.id) > 0)"


def not_too_big(connector, tables: list[str], days: list[date]) -> None:
    """Say it before the copy starts, if the connector can count. Otherwise the copy itself stops at a limit."""
    count = getattr(connector, "rows_to_copy", None)
    for table in tables if count else ():
        rows = count(table, days)
        if rows is not None and rows > MAX_ROWS:
            raise SandboxError(f"{table} has about {rows:,} rows for these days, and at most {MAX_ROWS:,} are copied to the sandbox. Nothing was copied, so nothing was replayed")


def places_of(connector) -> Places:
    """The company's schemas. A connector without any, such as one in a test, has one schema without a name."""
    ask = getattr(connector, "table_places", None)
    return ask() if ask else Places()


def lay_out(places: Places, inputs: str, steps: list[tuple[str, str]], repairs: list[Undo]) -> Layout:
    """The schemas of one run. A repair that would change another table than it says is refused."""
    places = places.with_steps([step for step, _ in steps], [text for _, text in steps])
    places = places.with_steps([repair.name for repair in repairs], [repair.sql for repair in repairs])
    layout = Layout(places, inputs, f"run_{secrets.token_hex(6)}", {places.find(name) for name in [s for s, _ in steps] + [r.name for r in repairs]})
    for repair in repairs:
        if not layout.changes(repair.sql, places.find(repair.name)):
            raise SandboxError(f"The undo of {repair.name} changes a table with the same name in another schema. It must name the schema")
    return layout


def open_sandbox(connector, url: str):
    """The connector's own sandbox if it has one. Otherwise ours."""
    own = getattr(connector, "open_sandbox", None)
    return own() if own else Sandbox(url)


def pipeline_with(order: list[str], code: dict[str, str], undos: dict[str, Undo],
                  on: set[str]) -> tuple[list[tuple[str, str]], list[Undo]]:
    """The SQL of each step, and the data repairs, when only the changes in `on` are kept. The repairs keep the order of `undos`, newest first."""
    code = dict(code)
    edits = sorted((item for item in undos.items() if item[1].version is not None),
                   key=lambda item: item[1].version, reverse=True)
    kept = set()        # steps whose newest edit stays, so its older edits stay inside it too
    for suspect_id, undo in edits:
        if suspect_id in on:
            kept.add(undo.name)
        elif undo.name not in kept:
            code[undo.name] = undo.sql
    repairs = [u for suspect_id, u in undos.items() if u.version is None and suspect_id not in on]
    repairs.sort(key=lambda undo: not undo.changes_shape)
    return [(step, code[step]) for step in order if step in code], repairs
