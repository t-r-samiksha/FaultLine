"""A disposable copy of the platform's inputs, where the pipeline can be re-run safely."""
import os
import secrets
from datetime import date

import psycopg
from psycopg import sql

from faultline.connectors.base import Fact, Undo

SANDBOX_URL = os.getenv("SANDBOX_DB_URL", "postgresql://sandbox:sandbox@127.0.0.1:5435/sandbox")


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
        self.inputs = f"inputs_{secrets.token_hex(6)}"      # so two investigations never mix
        self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.inputs)))
        self.conn.commit()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            self.conn.rollback()
            self.conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.inputs)))
            self.conn.commit()
        finally:
            self.conn.close()

    def load(self, connector, tables: list[str], days: list[date]) -> Fact:
        """Copy the raw tables. The evidence keeps only the row counts."""
        counts = []
        for table in tables:
            columns, blocks = connector.copy_table(table, days)
            name = self._create(table, columns)
            with self.conn.cursor() as cursor:
                with cursor.copy(sql.SQL("COPY {} FROM STDIN").format(name)) as copy:
                    for block in blocks:
                        copy.write(block)
                counts.append({"table": table, "rows": cursor.rowcount})
            self.conn.execute(sql.SQL("ANALYZE {}").format(name))
        self.conn.commit()
        return Fact(f"{connector.title} database",
                    f"Copy raw tables to the sandbox for {[d.isoformat() for d in days]}, record IDs replaced",
                    counts)

    def _create(self, table: str, columns: list[tuple[str, str]]) -> sql.Identifier:
        name = sql.Identifier(self.inputs, table)
        self.conn.execute(sql.SQL("CREATE TABLE {} ({})").format(name, sql.SQL(", ").join(
            sql.SQL("{} {}").format(sql.Identifier(column), sql.SQL(kind)) for column, kind in columns)))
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
        step = None
        schema = sql.Identifier(f"run_{secrets.token_hex(6)}")
        try:
            self.conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            self.conn.execute(sql.SQL("SET LOCAL search_path = {}, {}").format(
                schema, sql.Identifier(self.inputs)))
            for table in sorted({r.name for r in repairs}):     # change a copy, never the inputs
                self.conn.execute(sql.SQL("CREATE TABLE {}.{} AS TABLE {}").format(
                    schema, sql.Identifier(table), sql.Identifier(self.inputs, table)))
            for repair in repairs:
                self.conn.execute(repair.sql, repair.params)
            for step, select in steps:
                # prepare=True makes the database refuse more than one statement.
                self.conn.execute(sql.SQL("CREATE TABLE {}.{} AS ").format(schema, sql.Identifier(step))
                                  + sql.SQL(select), prepare=True)
            step = None
            histories = {name: {when: float(value) for when, value in self.conn.execute(query) if value is not None}
                         for name, query in metrics.items()}
            try:
                with self.conn.transaction():
                    return histories, self.conn.execute(records, (day,)).fetchall()
            except psycopg.Error:
                return histories, None
        except psycopg.Error as error:
            raise SandboxError(type(error).__name__, step, f"ERROR: {error.diag.message_primary}") from error
        finally:
            self.conn.rollback()


def open_sandbox(connector, url: str):
    """The connector's own sandbox if it has one. Otherwise ours."""
    own = getattr(connector, "open_sandbox", None)
    return own() if own else Sandbox(url)


def pipeline_with(order: list[str], code: dict[str, str], undos: dict[str, Undo],
                  on: set[str]) -> tuple[list[tuple[str, str]], list[Undo]]:
    """The SQL of each step, and the data repairs, when only the changes in `on` are kept."""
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
