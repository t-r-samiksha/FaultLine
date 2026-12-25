"""One company, several systems. The main connector reads the number and its pipeline. Here it also asks the company's other systems what changed.

Each system answers with its own source, request and time, so each gets its own evidence. A system without an address is not connected, and then
nothing is different. One that has an address but cannot be read is named in the report, and never stops the investigation.
"""
import hashlib
import os
from datetime import date, datetime
from typing import Protocol

from .base import Fact, PlatformError, Undo


class OtherSystem(Protocol):
    name: str           # its ID
    title: str          # what the company calls it
    kind: str           # the product, such as MongoDB
    address: str        # the name of the setting that holds its address, always CONNECT_...
    can_prove: str      # the best verdict for its changes, for the Connect page
    tested: str         # how we tested it, for the same page

    def __init__(self, url: str, disguise):
        """Must refuse a login that can write. disguise(id) replaces a record ID the same way as the main connector does."""

    def changes(self, since: datetime, until: datetime) -> Fact:
        """The same rows as Connector.changes, and also `fills`: the source tables of the pipeline that the change reaches.
        An empty list means that the system itself says it reaches none. None means that we cannot tell."""

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """The same as Connector.undo. Undo.needs holds the rows that the repair joins."""

    def about(self) -> str:
        """One line for the Connect page: what can be read now."""

    def close(self) -> None: ...


class WithOtherSystems:
    """Put this before the main connector's own base class."""
    other_systems: tuple[type, ...] = ()

    def _opened(self) -> None:
        super()._opened()
        self.others, self.not_read = {}, []
        for system in self.other_systems:
            if not (address := os.getenv(system.address)):
                continue
            try:
                self.others[system.name] = system(address, self.disguise)
            except PlatformError as problem:
                self.not_read.append(f"{system.title} ({system.kind}) could not be read: {problem}")

    def __exit__(self, *problem):
        for system in self.others.values():
            system.close()
        return super().__exit__(*problem)

    def code_behind(self, change: dict) -> Fact | None:
        """The commit behind a change of SQL, when a repository is connected. The main connector gives the SQL with sql_of."""
        history = self.others.get("code_history")
        if history is None or change["layer"] != "code" or (ran := self.sql_of(change["target"], change["after_ref"])) is None:
            return None
        try:
            return history.behind(change["target"], ran, self.sql_of(change["target"], change["before_ref"]))
        except PlatformError as problem:
            return Fact(f"{history.title} ({history.kind})", f"Find the commit behind {change['ref']}", [{"found": False, "why": str(problem)}])

    def disguise(self, record: str) -> str:
        """The same replacement as copy_table makes, so records of two systems still match."""
        return "P" + hashlib.md5(f"{self._salt}{record}".encode()).hexdigest()

    def other_changes(self, since: datetime, until: datetime) -> list[Fact]:
        """One answer for each other system. Each row says which system it came from."""
        found = []
        for name, system in list(self.others.items()):
            if not hasattr(system, "changes"):      # it explains changes, and lists none
                continue
            try:
                fact = system.changes(since, until)
            except PlatformError as problem:        # it stopped answering after it was opened
                system.close()
                del self.others[name]
                self.not_read.append(f"{system.title} ({system.kind}) could not be read: {problem}")
                continue
            for row in fact.result:
                row["system"] = name
            found.append(fact)
        return found

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        if change.get("system") is None:
            return super().undo(change, days)
        if change["system"] not in self.others:
            return None, "Its system does not answer any more", None
        try:
            return self.others[change["system"]].undo(change, days)
        except PlatformError as problem:
            return None, f"Its system stopped answering: {problem}", None
