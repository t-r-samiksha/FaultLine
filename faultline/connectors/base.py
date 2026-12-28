"""What the engine needs from any platform. A new platform means a new connector."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterator, Protocol


@dataclass
class Fact:
    """One answer from the platform, with the exact request that produced it."""
    source: str
    request: str
    result: Any         # plain JSON values only

    def why_empty(self) -> str | None:
        """The error, if the first question of this fact could not be answered because a table or a column is not there."""
        _, failed, error = self.request.split("\n-- and:")[0].split("\n-- ran:")[0].partition("\n-- not available: ")
        return error.splitlines()[0] if failed else None


class PlatformError(Exception):
    """The platform cannot be read safely."""


class PlatformUnavailable(PlatformError):
    """It cannot be read right now. Trying again later may work."""


class PlatformBusy(PlatformUnavailable):
    """Its tables are locked, for example while the pipeline is writing."""


class NotAvailable(Exception):
    """The platform cannot provide this safely."""


@dataclass
class LastRun:
    """The newest pipeline run. The key is different for every run, even when the platform reuses its run IDs."""
    key: str
    finished: bool
    at: datetime | None = None      # when it started, for the warning about a missing run


@dataclass
class Number:
    """What kind of number a metric is. A connector that says nothing about a metric has a percentage from 0 to 100."""
    kind: str = "percent"           # percent, rate (from 0 to 1), count, amount or duration
    unit: str | None = None         # such as EUR or minutes. It is shown behind the number
    bad_when: str | None = None     # "lower" or "higher": in which direction the number gets worse


@dataclass
class Check:
    """One number per day. The engine compares the newest day with the earlier ones."""
    name: str
    values: dict[date, float]
    min_change: float           # smaller changes are ignored
    floor: float                # smallest normal day-to-day variation
    is_note: bool = False       # worth mentioning, but never a fault on its own


@dataclass
class SettingFix:
    """The earlier value of a setting, as a small file that a person can apply. A connector that has none gets no such fix."""
    file: str                   # such as settings/TABLE/KEY/SETTING
    now: str
    earlier: str
    since: str                  # from when the wrong value applies, and so also the correction


@dataclass
class NeededRows:
    """Rows of another system that a repair joins, such as the times that a device kept. Record IDs are replaced already."""
    source: str                 # for the evidence
    name: str                   # the table that the repair's SQL names
    columns: list[tuple[str, str]]
    rows: list[tuple]


@dataclass
class Undo:
    """How the sandbox removes one change. The SQL is never saved in the evidence."""
    label: str
    name: str                   # the step or raw table it applies to
    sql: str                    # step: its earlier SELECT. table: a statement that restores the data
    version: int | None = None  # set for steps, so several edits are undone newest first
    params: tuple = ()
    changes_shape: bool = False     # undone first, because the other repairs expect the old shape
    setting: SettingFix | None = None
    needs: list[NeededRows] = field(default_factory=list)


@dataclass
class DomainCheck:
    """A question only this platform can ask about its bad records."""
    kind: str
    found: bool | None          # None when there was nothing to check
    text: str
    finding: str                # what it means when found, such as "bad source data"
    domain: str | None = None   # the failure domain it belongs to, such as "data quality". Leave it out if you cannot tell
    real: bool | None = None    # what a yes means. True: the records really are bad. False: the source data is wrong. Leave it out if you cannot tell


# What a connector may leave out. An engine that does not find one says that the check was not possible, or leaves the part out.
OPTIONAL = {"numbers", "plain_names", "rows_to_copy", "history_tables", "published_history", "kept_versions", "notes", "release", "setting_now", "not_read", "other_changes", "code_behind",
            "open_sandbox", "why_no_replay", "not_given", "result_counts"}


class Connector(Protocol):
    name: str                       # its ID, in commands and saved files
    title: str                      # the company's name, as people see it
    priority_limit: int             # this many bad priority records make an incident S1
    record_words: dict[str, str]    # what to call the records, and a good and a bad result: {records, good, bad}

    plain_names: dict[str, str]     # plain words for steps, metrics and the fields that records share, for people who do not know the system: {name: words}

    history_tables: list[str]       # append-only records of earlier results. Writing to them changes no result

    main_metric: str                # the one to check when a pipeline run ends
    metrics: list[str]              # every metric that can be investigated

    numbers: dict[str, Number]      # what kind of number each metric is. Without it, every metric is a percentage

    default_url: str                # where the platform is, with a read-only login. From the environment, never written in the file

    run_every: timedelta | None     # how often the pipeline should run. None: no warning about a missing run
    run_grace: timedelta            # how late a run may start before we warn

    @classmethod
    def time_now(cls, url: str | None = None) -> datetime:
        """The platform's own time. A real platform uses the clock of this computer. Test data whose date stands still must not."""

    @classmethod
    def newest_run(cls, url: str | None = None) -> LastRun | None:
        """The same as last_run, for the watcher: one quick look with its own connection, that never blocks the pipeline."""

    @classmethod
    def holding(cls, url: str | None = None) -> "Connector":
        """Open the platform for one investigation, so that nothing can replace the tables until it has finished reading."""

    def last_run(self) -> LastRun | None:
        """The newest pipeline run, or None if there is none."""

    def watched_metrics(self, metric: str) -> list[str]:
        """The metric, and any others that must stay normal for it to be trusted."""

    def metric_step(self, metric: str) -> str:
        """The pipeline step that produces the metric."""

    def metric_history(self, metric: str, days: int) -> Fact:
        """Rows of {day, value}, oldest first. A day that is due but has no number has value None."""

    def published_history(self, metric: str, days: int) -> Fact:
        """Rows of {day, first, now, runs}, oldest first: the number each day had when it was first published, the
        number the platform shows now, and how many runs have published it. Leave this function out, or return
        no rows, if the platform keeps no such record. step_checks and affected_groups should use the first
        published values for past days too, if the platform has them."""

    def lineage(self, all_versions: bool = False) -> Fact:
        """Pairs of [input, step]. Old versions of a step may need inputs the newest one does not."""

    def components(self) -> Fact:
        """Rows of {name, can_alter}: the parts of the platform that are not tables or steps, and the
        tables each one can write to. Something that is not listed is treated as able to alter anything."""

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        """The health checks of one step. An empty list means the step has none."""

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        """Rows of {day, field, value, records, bad, priority_bad}."""

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        """One row {priority_bad}: priority records that are bad for any of these metrics, each counted once.

        A group, if given, limits only the first metric, because it was found for that one."""

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        """One row {first_bad_at}: the earliest event among the bad records, within a group if given."""

    def changes(self, since: datetime, until: datetime) -> Fact:
        """Rows of {ref, layer, target, summary, before_ref, after_ref, effective_at, logged, ran}.

        ran is False when a code version was deployed but not used by the last run.
        rewrites is True when the change alters earlier records, so its time proves nothing. Also when it was logged late:
        records from before the logged time already show it.
        clean is True for a source-data change whose records break no data rule."""

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """How to undo a change, or None with the reason, and any fact that was needed to decide."""

    def kept_versions(self) -> Fact:
        """Rows of {kind, things, versions}, for the connection check: how many steps (kind code) or settings (kind config) have
        their earlier versions kept, and how many versions there are. Leave out a kind that is not kept."""

    def notes(self, since: datetime, until: datetime) -> Fact:
        """Rows of {ref, at, author, text}, oldest first: what the team wrote down. Leave this out if there are none."""

    def release(self) -> None:
        """Stop holding the platform's tables, but stay able to read. Leave this out if nothing is held."""

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        """Rows of {job, status, started_at, finished_at, error}, oldest first.

        status is success, failed or skipped. error is None or {kind, object, account, text}."""

    def domain_checks(self, metric: str, days: list[date], field: str | None,
                      value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        """Checks on the bad records of the last day, within a group if given. Most serious first.

        No fact when the platform has no such checks for this metric."""

    def code_that_ran(self) -> dict[str, str]:
        """The SELECT each step used in its last run."""

    def setting_now(self, file: str) -> str | None:
        """Only with SettingFix: the value that is in force, for the check after a person applied the fix."""

    def uses_current_time(self, code: str) -> bool:
        """Would this code give another answer when it is run on another day?"""

    def metric_sql(self, metric: str) -> str:
        """A query for {day, value} that also works in the sandbox."""

    def rows_to_copy(self, table: str, days: list[date]) -> int | None:
        """About how many rows copy_table would give. Leave it out if you cannot tell quickly. Then the copy stops at a limit instead."""

    def record_results_sql(self) -> str:
        """A query, with the day as its parameter, for {record, priority, result} of every record due that day.
        result is good, bad or missing. It runs in the sandbox.
        A fourth column `value` is optional: what the record adds to the number, such as its price or its minutes. Then a
        record with a wrong value is found too, and the report shows the total difference in the unit of the number."""

    def records_due(self, day: date) -> Fact:
        """Rows of {priority, records}: how many records the metric should cover that day."""

    not_read: list[str]             # other systems of the company that have an address and do not answer. Leave this out if there are none

    def other_changes(self, since: datetime, until: datetime) -> list[Fact]:
        """The same rows as `changes`, one answer for each other system of the company. Leave this out if there is none. See others.py."""

    def code_behind(self, change: dict) -> Fact | None:
        """One row about the commit behind a change of SQL: {found, commit, author, at, message, file, diff, link}, or {found: False, why}.
        None when there is no repository, or no SQL to compare. Leave this out if there is no repository."""

    def result_counts(self, day: date) -> Fact:
        """How many records have each result now, for the recovery check: {priority, result, records}. Every connector for a database has it already."""

    def open_sandbox(self):
        """A place to re-run the pipeline, when the platform needs another database engine than PostgreSQL. It has load, load_needed and run,
        like Sandbox in faultline/sandbox.py. Leave this out to use that one."""

    def why_no_replay(self) -> str | None:
        """Why the sandbox has nothing to run, or None. Leave this out if the platform keeps its SQL."""

    def not_given(self) -> tuple[list[str], list[str]]:
        """What this source leaves open, and what would settle it. Leave this out if it can be asked anything."""

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        """Column names and types, and the rows of those days with record IDs replaced.

        Raises NotAvailable if the record IDs cannot be found, so they are never copied by mistake."""
