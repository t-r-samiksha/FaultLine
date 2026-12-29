"""After a proof: the healed copy next to today, the hand-over of an approved fix, and whether the incident recovered. On the shop's DuckDB file, so no server is needed."""
import shutil
import subprocess
import time
from datetime import datetime, timezone

import pytest

from faultline.api.app import create_app
from faultline.connectors.duck import Database
from faultline.fixes import Decision, Packages, as_markdown, propose
from faultline.formats import Commit, Moved
from faultline.handover import WrongPath, hand_over, plain
from faultline.investigate import investigate
from faultline.recovery import States, healed, look_at_all
from test_api import Api
from tests.shop import DAY, NIGHT, PAID, Shop, make

pytest.importorskip("duckdb")


def look(folder, case):
    make(case, folder / "shop.duckdb")
    with Shop(str(folder / "shop.duckdb")) as shop:
        report = investigate(shop, "revenue", folder=folder / "runs")
        return report, propose(shop, report) if case == "proven" else None


@pytest.fixture(scope="module")
def proven(tmp_path_factory):
    folder = tmp_path_factory.mktemp("proven")
    return folder, *look(folder, "proven")


@pytest.fixture
def approved(proven):
    package = proven[2].model_copy(deep=True)
    package.status = "approved"
    return package


def run_again(file, body=None, step="order_payment", number=3, day=DAY):
    """The company's next pipeline run. body: SQL that somebody put in place."""
    with Database(str(file), None, read_only=False) as db:
        db.execute("SET search_path = 'shop'")
        if body:
            db.execute("INSERT INTO sql_versions VALUES (%s, %s, %s)", (step, 9, body))
        for name in ("order_lines", "order_payment", "daily_revenue"):
            version, sql = db.execute("SELECT version, body FROM sql_versions WHERE step = %s ORDER BY version DESC LIMIT 1", (name,)).fetchone()
            db.execute(f"DELETE FROM {name} WHERE ordered_on = DATE '{day}'")
            db.execute(f"INSERT INTO {name} SELECT * FROM ({sql}) WHERE ordered_on = DATE '{day}'")
            db.execute("INSERT INTO runs VALUES (%s, %s, %s, 'success', %s, %s, NULL)", (name, number, version, NIGHT.replace(hour=5 + number), NIGHT.replace(hour=5 + number)))


# --- See it healed ---

def test_the_healed_copy_stands_next_to_today(proven):
    _, report, package = proven
    fix = package.chosen()
    assert fix.healed.today != fix.healed.shown and fix.healed.shown.endswith("EUR")
    wrong = sum(g.records for g in report.impact.groups if g.name in ("wrongly_bad", "wrongly_good", "missing", "wrong_value"))
    assert fix.healed.repaired == wrong and fix.healed.stay_bad == next(g.records for g in report.impact.groups if g.name == "truly_bad")
    assert fix.healed.example.today == "bad" and fix.healed.example.now == "good" == fix.healed.example.right


def test_a_rejected_fix_says_in_one_sentence_what_it_would_do(proven):
    folder, report, _ = proven
    everything = PAID.replace("p.state IN ('paid', 'settled')", "true")
    with Shop(str(folder / "shop.duckdb")) as shop:
        package = propose(shop, report, own=[("order_payment", everything)])
    fix = next(f for f in package.fixes if f.drafted_by == "person")
    assert fix.result == "reject" and fix.would.startswith("It would hide ") and "really were unpaid" in fix.would


# --- Hand over ---

def test_nothing_is_handed_over_before_the_approval(proven):
    assert hand_over(proven[2], proven[1]).by_hand is None


def test_by_hand_gives_the_whole_sql_and_how_to_take_it_back(proven, approved):
    found = hand_over(approved, proven[1])
    assert found.by_hand.text == PAID and found.take_back and found.check and len(found.by_hand.steps) == 4


@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
def test_git_accepts_the_patch_at_the_path_that_the_person_types(proven, approved, tmp_path):
    fix = approved.chosen()
    found = hand_over(approved, proven[1], "sql/steps/payment.sql").with_git
    (tmp_path / "sql/steps").mkdir(parents=True)
    (tmp_path / found.path).write_text(fix.before, encoding="utf-8", newline="\n")
    (tmp_path / "x.patch").write_text(found.patch, encoding="utf-8", newline="\n")
    git = lambda *words: subprocess.run(["git", "-C", str(tmp_path), "-c", "core.autocrlf=false", *words], check=True, capture_output=True)      # noqa: E731
    git("init", "-q")
    git("apply", "x.patch")
    assert (tmp_path / found.path).read_text(encoding="utf-8") == fix.after
    git("check-ref-format", "--branch", found.branch)


@pytest.mark.parametrize("path", ["../x.sql", "/etc/x", "C:/x.sql", "a b.sql", "x.sql\n+++ b/other", "-rf", "a/../b.sql", "$(id).sql"])
def test_a_path_that_could_do_something_else_is_refused(proven, approved, path):
    with pytest.raises(WrongPath):
        hand_over(approved, proven[1], path)


@pytest.mark.parametrize("file, wanted", [("settings/forms/closes_at/Form 1", "settings/forms/closes_at/Form-1"), ("settings/rates/value/€/../-x", "settings/rates/value/x"), ("settings/a/b/Zürich $(id)", "settings/a/b/Z-rich-id")])
def test_a_guessed_path_is_made_safe_and_the_fix_is_still_handed_over(proven, approved, file, wanted):
    """The key of a setting is the company's own word. It can have spaces and signs."""
    package = approved.model_copy(deep=True)
    package.chosen().file = file
    found = hand_over(package, proven[1])
    assert (found.with_git.path, found.with_git.path_from) == (wanted, "guess") and f"+++ b/{wanted}\n" in found.with_git.patch and found.by_hand.text


@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
def test_git_accepts_the_patch_for_a_file_that_ends_with_a_line_break(proven, approved, tmp_path):
    """Most files in Git end with one. The same SQL in a table does not. Without this, Git refuses the patch."""
    fix, report = approved.chosen(), proven[1].model_copy(deep=True)
    cause = next(s for s in report.suspects if s.target == fix.step and s.layer == "code")
    cause.commit = Commit(found=True, file="sql/payment.sql", ends_with_line_break=True, evidence_id="EV-0001")
    found = hand_over(approved, report).with_git
    assert (found.path, found.path_from) == ("sql/payment.sql", "repository")
    (tmp_path / "sql").mkdir()
    (tmp_path / found.path).write_text(fix.before + "\n", encoding="utf-8", newline="\n")
    (tmp_path / "x.patch").write_text(found.patch, encoding="utf-8", newline="\n")
    for words in (["init", "-q"], ["apply", "x.patch"]):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "core.autocrlf=false", *words], check=True, capture_output=True)
    assert (tmp_path / found.path).read_text(encoding="utf-8") == fix.after + "\n"


def test_a_title_cannot_become_a_command():
    assert not set(plain('Fix "; rm -rf / #`$(id)`\n--amend')) & set('"`$;#\n\\')


# --- Recovery ---

def after(proven, tmp_path, **how):
    folder, report, _ = proven
    file = tmp_path / "shop.duckdb"
    shutil.copy(folder / "shop.duckdb", file)
    run_again(file, **how)
    states = States(tmp_path / "runs")
    with Shop(str(file)) as shop:
        look_at_all(shop, [report], states)
        first = states.read(report.incident_id)
        assert look_at_all(shop, [report], states) == []        # the same run is not judged twice
    return first


def test_it_recovers_whatever_the_company_did(proven, tmp_path):
    other_way = PAID.replace("p.state IN ('paid', 'settled')", "NOT p.state = 'refused'")
    state = after(proven, tmp_path, body=other_way)
    assert state.result == "resolved" and state.records_compared and state.shown == state.right


def test_a_new_run_without_a_repair_has_not_recovered(proven, tmp_path):
    state = after(proven, tmp_path)
    assert state.result == "not_recovered" and "healed copy shows" in state.text


def test_a_right_number_from_wrong_records_has_not_recovered(proven, tmp_path):
    """The number is as it should be, but it stands on other orders."""
    right = proven[1].healed.numbers["revenue"]
    forged = f"SELECT l.order_no, l.ordered_on, CASE WHEN row_number() OVER (PARTITION BY l.ordered_on ORDER BY l.order_no) = 1 THEN {right} ELSE 0 END AS amount, true AS paid FROM order_lines l"
    state = after(proven, tmp_path, body=forged)
    assert state.result == "not_recovered" and "looks right" in state.text


def smaller_mistake(proven):
    """The report as it would be if a second, smaller mistake was still in the healed copy: some paid orders count as unpaid there."""
    report = proven[1].model_copy(deep=True)
    right = report.healed.model_copy(deep=True)
    report.healed.numbers["revenue"] -= 500
    report.healed.without_small = right
    return proven[0], report, proven[2]


def test_a_complete_repair_has_recovered_also_when_the_healed_copy_kept_a_small_mistake(proven, tmp_path):
    state = after(smaller_mistake(proven), tmp_path, body=PAID)
    assert state.result == "resolved" and state.shown == state.right and state.records_compared
    assert "without the smaller mistake" in state.text and "healed copy" not in state.text


def test_a_new_run_without_a_repair_fits_neither_copy(proven, tmp_path):
    assert after(smaller_mistake(proven), tmp_path).result == "not_recovered"


def test_the_copy_without_the_small_mistake_is_kept(proven):
    """The healed copy still has the small mistake B. The run without A and B is kept beside it."""
    report = proven[1].model_copy(deep=True)
    cause, day = report.verdict.cause_ids[0], report.detection.day
    report.suspects = [s.model_copy(update={"replaced_by": None}) for s in report.suspects if s.suspect_id == cause]
    report.suspects.append(report.suspects[0].model_copy(update={"suspect_id": "B"}))
    report.replay.also_moved = [Moved(suspect_ids=["B"], metric="revenue", before=1.0, after=2.0, evidence_ids=["EV-0001"])]
    runs = {frozenset({cause, "B"}): 1.0, frozenset({"B"}): 8.0, frozenset(): 9.0}
    found = healed(report, dict.fromkeys(runs), {on: {"revenue": {day: value}} for on, value in runs.items()})
    assert found.numbers == {"revenue": 8.0} and found.without_small.numbers == {"revenue": 9.0}


def test_the_run_of_the_incident_itself_is_not_judged(proven, tmp_path):
    folder, report, _ = proven
    with Shop(str(folder / "shop.duckdb")) as shop:
        assert look_at_all(shop, [report], States(tmp_path)) == []


def test_a_missing_number_that_comes_back_has_recovered(tmp_path):
    report, _ = look(tmp_path, "down")
    assert report.detection.actual is None and report.healed is None
    run_again(tmp_path / "shop.duckdb")
    states = States(tmp_path / "runs")
    with Shop(str(tmp_path / "shop.duckdb")) as shop:
        look_at_all(shop, [report], states)
    assert states.read(report.incident_id).result == "resolved"


# --- The API ---

def test_the_routes(proven, tmp_path):
    folder, report, package = proven
    shutil.copytree(folder / "runs", tmp_path / "runs")
    packages = Packages(tmp_path / "runs")
    packages.save(package)
    at = f"/incidents/{report.incident_id}"
    app = create_app(tmp_path / "runs", platform_url=str(folder / "shop.duckdb"), every=0.2, connector=Shop)
    with Api(tmp_path / "runs", app=app) as api:
        seen = api.get(f"{at}/try")
        assert seen["available"] and seen["switches"]
        ids = [s["suspect_id"] for s in seen["switches"]]
        causes = [s["suspect_id"] for s in seen["switches"] if s["is_cause"]]
        answer = api.ask(f"{at}/try", {"on": [i for i in ids if i not in causes], "viewer": "a"})[1]
        assert answer["is_bad"] is False and answer["wrong"] == 0 and answer["seconds"] < 5
        assert api.ask(f"{at}/try", {"on": ["SUS-99"], "viewer": "a"})[0] == 409
        assert api.ask(f"{at}/try", {"on": [], "viewer": "a"}, Content_Type="text/plain")[0] == 415
        assert api.ask(f"{at}/handover/patch")[0] == 409
        package = packages.read(report.incident_id)
        package.status = "approved"
        package.decisions.append(Decision(decision="approve", name="Ann", package_version=1, patch_sha256=package.chosen().patch_sha256, note=None, at=datetime.now(timezone.utc)))
        packages.save(package)
        assert api.get(f"{at}/handover?path=sql/a.sql")["with_git"]["path"] == "sql/a.sql"
        assert "+++ b/sql/a.sql" in api.ask(f"{at}/handover/patch?path=sql/a.sql")[1]
        assert api.ask(f"{at}/handover?path=../a")[0] == 422
        assert api.get(f"{at}/recovery")["result"] is None


def test_after_a_rejection_a_new_round_can_get_a_new_fix(proven, tmp_path):
    """A rejection is final for this result. When a person has the incident investigated again, that round may draft again."""
    folder, report, package = proven
    shutil.copytree(folder / "runs", tmp_path / "runs")
    Packages(tmp_path / "runs").save(package)
    at = f"/incidents/{report.incident_id}"
    no = {"decision": "reject", "name": "Ann", "note": "Not like this", "package_version": 1, "patch_sha256": package.chosen().patch_sha256}
    app = create_app(tmp_path / "runs", platform_url=str(folder / "shop.duckdb"), every=0.2, connector=Shop)
    with Api(tmp_path / "runs", app=app) as api:
        assert api.ask(f"{at}/decision", no)[1]["status"] == "rejected"
        status, refused = api.ask(f"{at}/package", {})
        assert status == 409 and "was rejected" in refused["error"]["message"]        # nothing new is known
        assert api.ask(f"{at}/again", {"name": "Ann", "note": "Look at REL-33"})[0] == 202
        for _ in range(300):
            if api.get(at)["status"] == "verdict_ready":
                break
            time.sleep(0.2)
        status, second = api.ask(f"{at}/package", {})
        assert status == 201 and second["version"] == 2 and second["decisions"][0]["decision"] == "reject"


def test_the_package_says_how_severe_it_is_and_what_failed(proven):
    text = as_markdown(proven[2])
    assert f"Severity: {proven[1].detection.severity}" in text and "What failed: SQL or transformation" in text
