"""Level 2: drafting, testing, approving and checking a fix. These reset the ferry company's data and never use your runs/ folder."""
import urllib.error
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest

from faultline.fixes import DEFAULT, CannotFix, Packages, as_markdown, check_recovery, make_patch, propose, sha
from test_api import Api, platform_contents
import fleet
from fleet import MIDNIGHT, STEPS, TODAY, Fleet
from kit import apply_patch, contents, load, look, patched

TESTS = ["recovered", "repaired", "honest", "contained", "reversible"]


def draft(report, **options):
    with Fleet() as connector:
        return propose(connector, report, **options)


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    """Two changes at once, investigated once, with the package."""
    load("two_changes")
    folder = tmp_path_factory.mktemp("runs")
    report = look(folder)
    before = contents()
    package = draft(report)
    assert contents() == before        # drafting and testing change nothing on the platform
    Packages(folder).save(package)
    return folder, report, package


def test_the_honest_fix_passes_and_the_cover_up_is_rejected(merged):
    _, report, package = merged
    assert package.status == "awaiting_approval" and package.version == 1
    fix, cover_up = package.chosen(), package.fixes[1]
    assert fix.fix_id == "FIX-A" and fix.file == "models/arrivals.sql" and list(fix.tests) == TESTS
    assert fix.result == "pass" and all(t.passed for t in fix.tests.values()) and fix.value == pytest.approx(96.4, abs=0.1)
    # The cover-up shows a better number than the right fix, and is still the wrong one.
    assert cover_up.result == "reject" and cover_up.value > fix.value and cover_up.tests["recovered"].passed
    assert not cover_up.tests["honest"].passed and cover_up.tests["honest"].records > 0
    assert not cover_up.tests["contained"].passed


def test_the_package_holds_what_a_person_needs(merged):
    _, report, package = merged
    known = {e.evidence_id for e in report.evidence} | {e.evidence_id for e in package.evidence}
    cited = {i for claim in package.causal_chain for i in claim["evidence_ids"]} | {fix.evidence_id for fix in package.fixes}
    assert cited <= known and len(package.causes) == 2
    assert len(known) == len(report.evidence) + len(package.evidence)       # no ID is used twice
    assert len(package.not_drafted) == 1 and "not a change of SQL" in package.not_drafted[0]
    text = as_markdown(package)
    for part in ("## Cause: PROVEN", "## Evidence", "RECOMMENDED", "## Patch of FIX-A", package.chosen().patch_sha256, "## Risks",
                 "## How to take it back", "## Past data", "## Unknown", "FAULTLINE has changed nothing"):
        assert part in text


def test_your_own_sql_must_pass_the_same_tests(merged):
    _, report, package = merged
    good = STEPS["arrivals"]
    everything_on_time = good.replace("t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' AS in_time", "true AS in_time")
    tries = [("arrivals", everything_on_time), ("arrivals", good + "; DROP TABLE fleet_ops.calls"), ("arrivals", good.replace("true", "now() > now() OR true"))]
    before = contents()
    fixes = [f for f in draft(report, own=tries).fixes if f.drafted_by == "person"]
    assert [f.result for f in fixes] == ["reject"] * 3
    assert not fixes[0].tests["honest"].passed
    assert "failed" in fixes[1].tests["recovered"].text
    assert "current time" in fixes[2].tests["recovered"].text
    assert contents() == before
    with pytest.raises(CannotFix, match="no step called"):
        draft(report, own=[("nothing", "SELECT 1")])


def test_a_decision_is_tied_to_the_patch_that_was_read_and_only_a_person_applies_it(merged):
    folder, _, package = merged
    incident, fix = package.incident_id, package.chosen()
    yes = {"decision": "approve", "name": "Test Engineer", "package_version": 1, "patch_sha256": fix.patch_sha256}
    with Api(folder) as api:
        path, before = f"/incidents/{incident}", contents()
        assert api.get(f"{path}/package")["recommended"] == "FIX-A" and len(api.get(f"{path}/fixes")["items"]) == len(package.fixes)
        assert api.get(f"{path}/package?format=md").startswith("# Fix for")
        assert api.ask(f"{path}/applied", {})[0] == 409                                    # not approved yet
        assert api.ask(f"{path}/verification")[0] == 409
        assert api.ask(f"{path}/package", {})[0] == 409                                    # there is one already
        for route in ("package", "decision", "applied"):                                   # what another website could send
            assert api.ask(f"{path}/{route}", yes, Content_Type="text/plain")[0] == 415
            with pytest.raises(urllib.error.HTTPError) as refused:
                api.open(f"{path}/{route}", method="OPTIONS", Origin="http://evil.example", Access_Control_Request_Method="POST",
                         Access_Control_Request_Headers="content-type")
            assert refused.value.code == 400
        for changed in ({"patch_sha256": "0" * 64}, {"package_version": 2}):
            status, answer = api.ask(f"{path}/decision", yes | changed)
            assert status == 409 and answer["error"]["code"] == "stale_package"
        for decision in ("reject", "send_back"):
            assert api.ask(f"{path}/decision", yes | {"decision": decision, "note": "  "})[0] == 422
        for nobody in ({"name": ""}, {"name": "   "}, {"name": None}):
            assert api.ask(f"{path}/decision", yes | nobody)[0] == 422
        assert api.ask(f"{path}/decision", {k: v for k, v in yes.items() if k != "name"})[0] == 422

        # Send back, then approve the next version. The approval of version 1 does not fit it.
        assert api.ask(f"{path}/decision", yes | {"decision": "send_back", "note": "Ask me again. password=hunter2secret"})[1]["status"] == "sent_back"
        status, second = api.ask(f"{path}/package", {})
        assert status == 201 and second["version"] == 2 and second["decisions"][0]["decision"] == "send_back"
        assert second["decisions"][0]["name"] == "Test Engineer" and second["decisions"][0]["at"]
        assert "hunter2secret" not in str(second)
        assert api.ask(f"{path}/decision", yes)[0] == 409
        assert api.ask(f"{path}/decision", yes | {"package_version": 2})[1]["status"] == "approved"
        assert api.ask(f"{path}/decision", yes | {"package_version": 2})[0] == 409          # only once
        with api.open(f"{path}/package/patch") as answer:
            patch = answer.read().decode()
            assert answer.headers["X-Patch-SHA256"] == sha(patch) == fix.patch_sha256
        assert api.ask(f"{path}/applied", {})[0] == 202
        assert api.get(f"{path}/verification")["result"] == "waiting"
        assert contents() == before                                               # nothing so far touched the platform

        with fleet.connect() as conn:                                                   # another run, without the patch
            fleet.run(conn)
        answer = api.get(f"{path}/verification")
        assert answer["result"] == "waiting" and "not the approved one" in answer["text"]

        with fleet.connect() as conn:                                                   # a person applies it
            assert apply_patch(conn, patch) == "arrivals"
            fleet.run(conn)
        answer = api.get(f"{path}/verification")
        assert answer["status"] == "resolved" and set(answer["checks"]) == {"recovered", "repaired", "honest", "contained", "matches_sandbox"}
        assert all(check["passed"] for check in answer["checks"].values())
    assert Packages(folder).read(incident).status == "resolved"


def test_a_number_that_does_not_recover_is_reported():
    """The approved SQL runs, but another change breaks the number at the same time."""
    load("two_changes")
        with tempfile.TemporaryDirectory() as folder:
        report = look(Path(folder))
        package = draft(report)
        with fleet.connect() as conn:
            apply_patch(conn, package.chosen().patch)
            conn.execute("UPDATE fleet_ops.calls SET called_at = called_at + interval '3 hours' WHERE harbour = 'H1' AND called_at >= %s", (MIDNIGHT,))
            fleet.run(conn)
        with Fleet() as connector:
            recovery = check_recovery(connector, report, package)
    assert recovery.result == "not_recovered" and not recovery.checks["recovered"].passed


def test_a_repair_in_another_way_is_judged_by_its_results(tmp_path):
    """The approval belongs to one SQL text. Whatever else runs is judged by what it gives, and "not recovered" is not final."""
    load("two_changes")
    report = look(tmp_path)
    package = draft(report)
    good = STEPS["arrivals"]
    everything_on_time = good.replace("t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' AS in_time", "true AS in_time")
    assert everything_on_time != good and package.chosen().before_sha256 != sha(good)

    def deployed(text: str):
        with fleet.connect() as conn:
            fleet.deploy(conn, "arrivals", text, MIDNIGHT + timedelta(hours=20))
            fleet.run(conn)
        with Fleet() as connector:
            return check_recovery(connector, report, package)

    hidden = deployed(everything_on_time)               # looks better, and is not right
    assert hidden.result == "not_recovered" and hidden.another_way
    package.recovery = hidden
    with Fleet() as connector:
        assert check_recovery(connector, report, package) == hidden         # the same run is not judged twice
    right = deployed(good + "\n-- by another hand")
    assert right.result == "resolved" and right.another_way and "approval does not count" in right.text
    assert set(right.checks) == {"recovered", "repaired", "honest", "contained"} and all(c.passed for c in right.checks.values())


@pytest.mark.parametrize("fault, words", [("storm", "Only a proven cause"), ("renamed_column", "failed job")])
def test_no_fix_without_proof_or_for_a_failed_job(tmp_path, fault, words):
    load(fault)
    with pytest.raises(CannotFix, match=words):
        draft(look(tmp_path))


def test_a_cause_that_is_no_sql_gets_no_patch(tmp_path):
    load("forgotten_sql")       # only the merge of two harbours is found, which is neither SQL nor a setting
    package = draft(look(tmp_path))
    assert package.status == "no_fix" and package.recommended is None and package.rollback == []
    assert "company's decision" in package.not_drafted[0]
    assert all(fix.result == "reject" for fix in package.fixes)


def test_an_incident_that_is_over_gets_no_fix(tmp_path):
    load("two_changes")
    report = look(tmp_path)
    load(None)
    with pytest.raises(CannotFix):
        draft(report)


def test_a_patch_fits_only_the_sql_it_was_made_for():
    for before, after in (("a\nb\nc", "a\nB\nc"), ("a\nb\nc\n", "a\nc\n"), ("a", "b"), ("1\n2\n3\n4\n5\n6\n7\n8\n9\n10\n", "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\nten")):
        patch = make_patch("x", before, after)
        assert patched(before, patch) == after
        with pytest.raises(ValueError):
            patched("something else\n" + before, patch)


def test_a_file_that_is_no_patch_changes_nothing():
    before = contents()
    with fleet.connect() as conn:
        for text in ('{"error": "not found"}', make_patch("no_such_step", "a\n", "b\n"), make_patch("arrivals", "a\n", "b\n")):
            with pytest.raises(ValueError, match="nothing was changed"):
                apply_patch(conn, text)
    assert contents() == before


def test_only_a_whole_column_with_a_fixed_value_counts_as_a_default():
    assert DEFAULT.search("SELECT a, COALESCE(p.t, TIME '10:30') AS t").groups() == ("TIME '10:30'", "t")
    assert DEFAULT.search("SELECT a <= b + COALESCE(p.t, TIME '10:30') AS ok") is None
