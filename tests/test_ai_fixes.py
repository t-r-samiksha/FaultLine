"""Fixes that the AI writes, and fixes of settings. With fake models. These reset the Mini FedEx data."""
import json

import pytest

from demo_connectors.mini_fedex import MiniFedexConnector
from faultline.fixes import Packages, as_markdown, check_recovery, propose
from faultline.llm.client import LLMClient, ModelError
from faultline.llm.fix_writer import new_fixed_values, not_one_select
from mini_fedex import apply_patch, pipeline, settings
from test_api import Api, platform_contents
from test_assistant import FAKE, Pretend
from test_step4 import investigate_and_check, load

TESTS = ["recovered", "repaired", "honest", "contained", "reversible"]
RIGHT = (settings.MODELS_DIR / "fct_on_time.sql").read_text(encoding="utf-8")
COVER_UP = "TIME '12:10'"       # as a default promise it hides parcels that really were late
ALL_GOOD = RIGHT.replace("j.delivered_local <= j.promise_date + COALESCE(p.promised_time, TIME '10:30') AS on_time", "true AS on_time")


class Writer(Pretend):
    """Gives the prepared SQL drafts, one list for each call."""

    def __init__(self, *answers):
        super().__init__()
        self.answers = list(answers)

    def send(self, system, user, schema, timeout):
        if not self.answers:
            raise ModelError("the provider could not be reached", retry=False)
        self.drafts = self.answers.pop(0)
        return super().send(system, user, schema | {"title": "ReportText"}, timeout)

    def report(self, user):
        return {"drafts": [{"title": f"Draft {n}", "sql": sql} for n, sql in enumerate(self.drafts)]}


def draft(report, *answers):
    model = Writer(*answers)
    with MiniFedexConnector() as connector:
        return propose(connector, report, llm=LLMClient(model, FAKE)), model


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    load("station_merge")
    return investigate_and_check(tmp_path_factory.mktemp("runs"))


def test_a_harmful_draft_is_rejected_and_goes_back_once_with_the_reason(merged):
    assert ALL_GOOD != RIGHT
    before = platform_contents()
    with MiniFedexConnector() as connector:
        hiding = connector.code_that_ran()["fct_on_time"].replace("TIME '10:30'", COVER_UP)
    package, model = draft(merged, [hiding, "DELETE FROM raw_scans"], [RIGHT.replace("-- the promise", "-- The promise"), "SELECT 1 AS x; DROP TABLE shipments"])
    assert platform_contents() == before
    hides, deletes, right, drops = [fix for fix in package.fixes if fix.drafted_by == "ai"]
    assert hides.result == "reject" and hides.tests["recovered"].passed and not hides.tests["honest"].passed      # a normal number, for the wrong reason
    assert deletes.result == drops.result == "reject" and deletes.evidence_id is None and "not run" in deletes.tests["recovered"].text
    assert right.result == "pass" and list(right.tests) == TESTS and right.title.endswith("(second try)")
    assert (package.ai.status, package.ai.asked_again, package.ai.drafts, len(package.ai.calls)) == ("ok", True, 4, 2)
    assert "really were late are hidden" in model.sent[1] and "really were late" not in model.sent[0]
    # The fixed rules put the same lines back with a smaller or equal change, so theirs is recommended.
    assert package.chosen().drafted_by == "faultline" and package.chosen().changed_lines == min(f.changed_lines for f in package.fixes if f.result == "pass")
    assert "| AI |" in as_markdown(package) and "Written by" in as_markdown(package)


def test_only_two_drafts_and_no_third_try(merged):
    package, model = draft(merged, [ALL_GOOD], [ALL_GOOD.replace("true AS", "TRUE AS")], [RIGHT])
    assert len(model.sent) == 2 and all(fix.result == "reject" for fix in package.fixes if fix.drafted_by == "ai")
    package, model = draft(merged, [RIGHT, RIGHT, RIGHT], [RIGHT, RIGHT, RIGHT])        # three drafts are refused before anything is tested
    assert not [fix for fix in package.fixes if fix.drafted_by == "ai"] and package.ai.status == "unavailable"


def test_without_the_ai_the_fixes_are_the_same(merged):
    with MiniFedexConnector() as connector:
        alone = propose(connector, merged)
    broken, _ = draft(merged)
    assert alone.ai.status == "off" and broken.ai.status == "unavailable" and alone.chosen().fix_id == broken.chosen().fix_id == "FIX-A"
    assert [(f.title, f.result, f.value, f.patch) for f in alone.fixes] == [(f.title, f.result, f.value, f.patch) for f in broken.fixes]


def test_a_wrong_setting_is_corrected_from_start_to_finish(tmp_path):
    load("wrong_timezone")
    report, folder = investigate_and_check(tmp_path), tmp_path
    before = platform_contents()
    with MiniFedexConnector() as connector:
        package = propose(connector, report)
    assert platform_contents() == before and package.status == "awaiting_approval"
    fix, path = package.chosen(), f"/incidents/{report.incident_id}"
    assert fix.kind == "setting" and fix.file.startswith("settings/stations/") and "+America/Chicago\n" in fix.patch
    assert fix.result == "pass" and list(fix.tests) == TESTS
    assert all(other.result == "reject" for other in package.fixes if other is not fix)
    Packages(folder).save(package)
    with Api(folder) as api:
        assert api.ask(f"{path}/decision", {"decision": "approve", "name": "Test Engineer", "package_version": 1, "patch_sha256": fix.patch_sha256})[0] == 200
        assert api.ask(f"{path}/applied", {})[0] == 202
        with settings.connect() as conn:                # a run without the correction
            pipeline.run(conn)
        answer = api.get(f"{path}/verification")
        assert answer["result"] == "waiting" and "approved value" in answer["text"]
        with settings.connect() as conn:
            with pytest.raises(ValueError, match="nothing was changed"):
                apply_patch.apply_patch(conn, fix.patch.replace("-" + fix.patch.split("\n-")[1].split("\n")[0], "-Mars/Olympus"))
            apply_patch.apply_patch(conn, fix.patch)
            with pytest.raises(ValueError, match="nothing was changed"):        # not twice
                apply_patch.apply_patch(conn, fix.patch)
            pipeline.run(conn)
        answer = api.get(f"{path}/verification")
        assert answer["status"] == "resolved" and all(check["passed"] for check in answer["checks"].values())
    fix.after_sha256 = "another value was approved"         # then this is a repair in another way, and no copy to compare with is normal
    with MiniFedexConnector() as connector:
        other = check_recovery(connector, report, package)
    assert other.result == "resolved" and other.another_way and "could not be compared" in other.text and list(other.checks) == ["recovered"]


def test_a_refused_permission_gets_steps_that_say_they_are_not_tested(tmp_path):
    load("revoked_permission")
    run = investigate_and_check(tmp_path)
    assert run.next_steps and all(step.startswith("Not tested: ") for step in run.next_steps)
    assert run.detection.job_error.object in " ".join(run.next_steps)


@pytest.mark.parametrize("sql, ok", [
    ("SELECT a FROM b", True), ("WITH x AS (SELECT 1 AS a) SELECT a FROM x;", True), ("-- delete me\nSELECT 'drop; it' AS updated_at FROM b", True),
    ("SELECT 1; SELECT 2", False), ("DELETE FROM b", False), ("WITH x AS (DELETE FROM b RETURNING *) SELECT * FROM x", False), ("", False),
    ("SELECT * INTO c FROM b", False), ("/* SELECT */ DROP TABLE b", False), ("SELECT 1 /* ; */", True), ("EXPLAIN SELECT 1", False),
])
def test_only_one_select_is_run(sql, ok):
    assert (not_one_select(sql) is None) == ok


def test_new_fixed_values_are_pointed_out():
    assert new_fixed_values("SELECT 'a', 'B7' -- 'c'", "SELECT 'a'") == ["'B7'"]
