"""The copy that the sandbox used, kept for "Try it". With it, a person can run the pipeline again after the company's own data has moved on.

It is recorded while it goes to the sandbox, so the company is not asked twice, and the connector has replaced the record IDs already.
A copy with something that looks like an e-mail address, a phone number or a secret is not kept."""
import copy
import gzip
import hashlib
import json
import re
import shutil
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from faultline.connectors.base import NeededRows, Undo
from faultline.names import Places
from faultline.security.masking import PATTERNS

KEEP_DAYS = 30
KEEP_BYTES = 500_000_000        # of all copies together, compressed. The oldest go first
PHONE = re.compile(r"\+\d[\d ().-]{8,}\d")      # only with a plus in front. Without it, a long record number would look the same
WAYS = {"date": date, "datetime": datetime, "time": time, "Decimal": Decimal}


class NoCopy(Exception):
    """This incident cannot be tried again. The message says why."""


def looks_private(text: str) -> bool:
    return any(pattern.search(text) for pattern, _ in PATTERNS) or bool(PHONE.search(text))


def pack(value):
    """For values that JSON does not know, such as a date. It says its kind, so that it comes back as the same thing."""
    kind = type(value).__name__
    if isinstance(value, (list, tuple)):
        return {"list": [pack(item) for item in value]}
    if value is None or kind in ("str", "int", "float", "bool"):
        return value
    if kind not in WAYS:
        raise NoCopy(f"A value of the kind {kind} cannot be kept")
    return {kind: str(value) if kind == "Decimal" else value.isoformat()}


def unpack(value):
    if not isinstance(value, dict):
        return value
    [(kind, text)] = value.items()
    if kind == "list":
        return [unpack(item) for item in text]
    return Decimal(text) if kind == "Decimal" else WAYS[kind].fromisoformat(text)


def fingerprint(records: list[tuple] | None) -> str | None:
    """The same for the same records with the same results, in any order."""
    return None if records is None else hashlib.sha256("\n".join(sorted(repr([str(part) for part in row]) for row in records)).encode()).hexdigest()


class Recorder:
    """Stands between the connector and the sandbox, and writes down each table that passes."""

    def __init__(self, connector, folder: Path, incident_id: str):
        self.connector, self.place, self.tables, self.problem = connector, folder / "copies" / incident_id, [], None
        self.forget()       # what an earlier round kept

    def forget(self) -> None:
        shutil.rmtree(self.place, ignore_errors=True)

    def __getattr__(self, name):
        return getattr(self.connector, name)

    def copy_table(self, table: str, days: list[date]):
        columns, blocks = self.connector.copy_table(table, days)
        return columns, self.write(table, columns, blocks, self.tables)

    def copy_the_day(self, day: date) -> list[dict] | None:
        """The same tables for the affected day alone, for incident memory. It is small, and it is only made when a cause was proven.

        None when the connector could not give it. Then the memory uses the whole copy."""
        made = []
        try:
            for table in list(self.tables):
                columns, blocks = self.connector.copy_table(table["name"], [day])
                for _ in self.write(table["name"], columns, blocks, made, "day"):
                    pass
        except Exception:       # any database's own error. The investigation has its result already
            return None
        return made

    def write(self, table: str, columns, blocks, tables: list[dict], prefix: str = "table"):
        """A disk problem or private text only means that there is no copy later. The investigation goes on."""
        file, name = None, f"{prefix}-{len(tables) + 1}.gz"
        try:
            self.place.mkdir(parents=True, exist_ok=True)
            file = gzip.open(self.place / name, "wb", compresslevel=3)
            tables.append({"name": table, "columns": [list(column) for column in columns], "file": name})
        except OSError as error:
            self.problem = f"The copy could not be saved ({type(error).__name__})"
        try:
            for block in blocks:
                if not self.problem:
                    self.keep(table, file, bytes(block))
                yield block
        finally:
            if file:
                file.close()

    def keep(self, table: str, file, block: bytes) -> None:
        if looks_private(block.decode("utf-8", "replace")):
            self.problem = f"The copy was not kept, because {table} holds something that looks private. The connector should replace it"
            return
        try:
            file.write(block)
        except OSError as error:
            self.problem = f"The copy could not be saved ({type(error).__name__})"

    def finish(self, sandbox, undos: dict[str, Undo], results: dict, proven_day: date | None = None, **what) -> str | None:
        """Save what is needed to run it again. Returns why there is no copy, or None if there is one."""
        try:
            day_tables = self.copy_the_day(proven_day) if proven_day and not self.problem else None
            if self.problem:
                raise NoCopy(self.problem)
            if type(sandbox).__name__ not in ("Sandbox", "DuckSandbox"):
                raise NoCopy("This company uses a sandbox of its own, and its copies are not kept")
            as_it_is = next((rows for on, rows in results.items() if set(undos) <= on), None)
            text = json.dumps({
                "made": datetime.now(timezone.utc).isoformat(), "sandbox": type(sandbox).__name__, "tables": self.tables, "day_tables": day_tables,
                "places": {"schemas": sandbox.places.schemas, "tables": sorted(sandbox.places.tables), "steps": sandbox.places.steps},
                "undos": {name: {"label": undo.label, "name": undo.name, "sql": undo.sql, "version": undo.version, "params": pack(undo.params), "changes_shape": undo.changes_shape,
                                 "needs": [{"source": n.source, "name": n.name, "columns": n.columns, "rows": pack(n.rows)} for n in undo.needs]} for name, undo in undos.items()},
                "records_as_it_is": fingerprint(as_it_is)} | what)
            if looks_private(text):
                raise NoCopy("The copy was not kept, because the way to undo a change holds something that looks private")
            (self.place / "copy.json").write_text(text, encoding="utf-8")
        except (NoCopy, OSError, TypeError) as problem:
            self.forget()
            return str(problem) if isinstance(problem, NoCopy) else f"The copy could not be saved ({type(problem).__name__})"
        clear_old(self.place.parent)
        return None if self.place.exists() else "The copy was not kept, because it is larger than all copies together may be"


def size(place: Path) -> int:
    return sum(file.stat().st_size for file in place.iterdir() if file.is_file())


def clear_old(copies: Path, now: datetime | None = None) -> None:
    """Delete copies that are older than 30 days, and then the oldest ones until all together are small enough. Only folders that this file made."""
    now, left = now or datetime.now(timezone.utc), []
    for file in copies.glob("INC-*/copy.json"):
        made = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
        if now - made > timedelta(days=KEEP_DAYS):
            shutil.rmtree(file.parent, ignore_errors=True)
        else:
            left.append((made, file.parent))
    total = 0
    for _, place in sorted(left, reverse=True):
        total += size(place)
        if total > KEEP_BYTES:
            shutil.rmtree(place, ignore_errors=True)


class SavedCopy:
    """A kept copy, which looks like a connector to the sandbox. It never asks the company."""
    title = "Saved copy of the"

    def __init__(self, folder: Path, incident_id: str, place: Path | None = None):
        """place: a copy that is kept somewhere else, such as in incident memory."""
        self.place = place or folder / "copies" / incident_id
        try:
            self.about = json.loads((self.place / "copy.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise NoCopy(f"The copy of this incident is gone. Copies are kept for {KEEP_DAYS} days, and the oldest go first when they need more than {KEEP_BYTES // 1_000_000} MB") from None
        except (OSError, ValueError):
            raise NoCopy("The copy of this incident cannot be read") from None
        self.made, self.order, self.code = self.about["made"], self.about["order"], self.about["code"]
        self.metrics, self.records, self.day = self.about["metrics"], self.about["records"], date.fromisoformat(self.about["day"])
        self.tables = {table["name"]: table for table in self.about["tables"]}
        self.undos = {name: Undo(**undo | {"params": tuple(unpack(undo["params"])), "needs": [NeededRows(**need | {
            "columns": [tuple(column) for column in need["columns"]], "rows": [tuple(row) for row in unpack(need["rows"])]}) for need in undo["needs"]]})
            for name, undo in self.about["undos"].items()}

    def only_the_day(self) -> "SavedCopy | None":
        """The same copy with nothing but the affected day in it."""
        if not self.about.get("day_tables"):
            return None
        small = copy.copy(self)
        small.about = self.about | {"tables": self.about["day_tables"]}
        small.tables = {table["name"]: table for table in small.about["tables"]}
        return small

    def save_to(self, place: Path) -> None:
        """A second copy for incident memory, which is kept after this one is deleted."""
        place.mkdir(parents=True)
        for table in self.tables.values():
            shutil.copyfile(self.place / table["file"], place / table["file"])
        (place / "copy.json").write_text(json.dumps(self.about | {"day_tables": None}), encoding="utf-8")

    def table_places(self) -> Places:
        found = self.about["places"]
        return Places(tuple(found["schemas"]), frozenset(map(tuple, found["tables"])), {step: tuple(place) for step, place in found["steps"].items()})

    def copy_table(self, table: str, days):
        found = self.tables[table]
        return [tuple(column) for column in found["columns"]], self.blocks(self.place / found["file"])

    def blocks(self, file: Path):
        with gzip.open(file, "rb") as saved:
            while block := saved.read(1_000_000):
                yield block

    def open_sandbox(self, url: str):
        if self.about["sandbox"] == "DuckSandbox":
            from faultline.connectors.duck import DuckSandbox
            return DuckSandbox()
        from faultline.sandbox import Sandbox
        return Sandbox(url)
