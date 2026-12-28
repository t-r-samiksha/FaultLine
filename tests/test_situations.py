"""Difficult situations: cloud logs, a program with an error, tiny days, wrong times, and copies that are too big. No database is needed."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from faultline.connectors.base import Fact
from faultline.connectors.bundle import Bundle
from faultline.connectors.files import FilesConnector, readable
from faultline.connectors.postgres import describe_error
from faultline.engine.detect import same_weekdays
from faultline.engine.evidence import EvidenceLog
from faultline.engine.locate import few_records
from faultline.engine.suspects import list_suspects
from faultline.formats import Location
from faultline.investigate import investigate
from faultline.open_files import make_plan
from faultline.sandbox import SandboxError, not_too_big

FILES = Path(__file__).parents[1] / "incident_files"
DAY = date(2030, 1, 8)


def opened(name, folder):
    bundle = Bundle(FILES / name)
    with FilesConnector(bundle, make_plan(bundle)[0]) as connector:
        return investigate(connector, connector.main_metric, folder=folder, sandbox_url="postgresql://sandbox:sandbox@127.0.0.1:1/sandbox")


def test_cloud_logs_support_the_quota_change_and_prove_nothing(tmp_path):
    run = opened("cloud_logs", tmp_path)
    assert run.verdict.verdict == "SUPPORTED" and run.verdict.confidence == "Medium"
    cause = next(s for s in run.suspects if s.suspect_id in run.verdict.cause_ids)
    assert "lowered from 3000 to 300" in cause.summary and cause.change_ref == "logs/admin.jsonl:2"
    assert (run.detection.job_error.kind, run.detection.job_error.object) == ("quota", "bigquery")
    assert "cloud service" in [d.name for d in run.domains] and not (run.replay and run.replay.runs)
    assert run.next_steps and all(step.startswith("Not tested") for step in run.next_steps)


def test_a_program_with_an_error_is_linked_to_its_commit(tmp_path):
    run = opened("program_error", tmp_path)
    assert run.verdict.verdict == "SUPPORTED"
    assert [s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids] == ["9f31c2a"]
    assert [d.name for d in run.domains] == ["application code"] and run.detection.failed_step is None
    kinds = {c.kind for c in run.checks if c.suspect_id == run.verdict.cause_ids[0] and c.result == "supports"}
    assert kinds == {"timing", "audit"}


def test_a_json_log_line_becomes_a_plain_line():
    line = '{"timestamp": "2030-02-05T01:01:31Z", "severity": "ERROR", "resource": {"labels": {"job_name": "load"}}, "jsonPayload": {"message": "it\\nstopped"}}'
    assert readable(line) == "2030-02-05T01:01:31Z ERROR job=load it stopped"
    assert readable("2030-02-05 plain text") == "2030-02-05 plain text" and readable("{broken") == "{broken" and readable("[1]") == "[1]"


@pytest.mark.parametrize("line, kind, thing", [
    ("ERROR: Quota exceeded for quota metric 'Reads' and limit 'Reads per minute' of service 'storage.googleapis.com'", "quota", "storage"),
    ("ERROR: quota exceeded for geocoder", "quota", "geocoder"),
    ("ValueError in app/price.py line 3: bad", "code", "price"),
    ("ERROR File \"/srv/app/tax.js\", line 9, TypeError: x", "code", "tax"),
    ("ERROR: permission denied for table price", "denial", "price"),
    ("ERROR: something else", "other", None)])
def test_what_an_error_names(line, kind, thing):
    found = describe_error(line, None)
    assert (found["kind"], found["object"]) == (kind, thing)


# --- A day with few records ---

def rows_of(today: int, usual: int = 400) -> list[dict]:
    return [{"day": d.isoformat(), "field": f, "value": "x", "records": n, "bad": 1, "priority_bad": 0}
            for d, n in [*((d, usual) for d in same_weekdays(DAY)), (DAY, today)] for f in ("a", "b") if n]


@pytest.mark.parametrize("today, expected", [(400, None), (180, None), (60, "Only 60 records"), (0, "No record")])
def test_few_records_are_named(today, expected):
    found = few_records(rows_of(today), DAY)
    assert found is None if expected is None else expected in found and "400" in found


def test_a_small_company_is_not_called_unusual():
    assert few_records(rows_of(12, 12), DAY) is None and few_records([], DAY) is None


# --- A change with a time in the future ---

class Changes:
    title = "Company"

    def __init__(self, rows):
        self.rows = rows

    def components(self):
        return Fact("x", "components", [])

    def changes(self, since, until):
        return Fact("x", f"changes {since} {until}", [r for r in self.rows if since <= datetime.fromisoformat(r["effective_at"]) < until])

    def first_bad_at(self, *_):
        return Fact("x", "first", [{"first_bad_at": "2030-01-08T03:00:00+00:00"}])

    def undo(self, change, days):
        return None, "No earlier version", None


def test_a_change_with_a_future_time_is_still_looked_at(tmp_path):
    row = {"layer": "source", "target": "orders", "summary": "", "before_ref": None, "after_ref": None, "logged": True, "ran": None}
    log = EvidenceLog(tmp_path)
    platform = Changes([row | {"ref": "late", "effective_at": "2031-01-08T02:00:00+00:00"}, row | {"ref": "now", "effective_at": "2030-01-08T02:00:00+00:00"}])
    suspects, _ = list_suspects(platform, log, "m", DAY, Location(), [["orders", "totals"]], ["totals"])
    found = {s.change_ref: s for s in suspects}
    assert set(found) == {"late", "now"} and found["late"].status == "open"
    assert "its recorded time is in the future" in found["late"].reason


# --- A table that is too big ---

def test_a_copy_that_would_be_too_big_is_refused_before_it_starts():
    class Big:
        def rows_to_copy(self, table, days):
            return {"orders": 90_000_000, "types": 12}[table]
    with pytest.raises(SandboxError, match=r"orders has about 90,000,000 rows .* at most"):
        not_too_big(Big(), ["types", "orders"], [DAY])
    not_too_big(Big(), ["types"], [DAY])
    not_too_big(object(), ["orders"], [DAY])        # a connector that cannot tell is not stopped here
