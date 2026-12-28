"""Incident memory: a solved incident catches the same mistake later, however it is written. On the shop's DuckDB file, so no server is needed."""
import gzip
import json
import shutil

import pytest

from faultline.check_change import CannotCheck, as_text, check_change
from faultline.connectors.duck import Database
from faultline.investigate import investigate
from faultline.memory import Memories, remember
from tests.shop import DAILY, DAY, LINES, PAID, PAID_SHORT, Shop, make
from tests.test_heal import run_again
from test_api import Api

pytest.importorskip("duckdb")
WRITTEN_DIFFERENTLY = """WITH known AS (SELECT order_no, CASE state WHEN 'paid' THEN 1 ELSE 0 END AS ok FROM payments)
SELECT l.order_no, l.ordered_on, l.amount, k.ok = 1 AS paid FROM order_lines l JOIN known k USING (order_no)"""
HARMLESS = "SELECT o.order_no, o.ordered_on, o.amount, NOT (pay.state NOT IN ('settled', 'paid')) AS paid\nFROM payments pay JOIN order_lines o ON o.order_no = pay.order_no"
IMPROVED = PAID.replace("p.state IN ('paid', 'settled')", "p.state IN ('paid', 'settled') AND l.amount >= 12")


@pytest.fixture(scope="module")
def solved(tmp_path_factory):
    """The incident was proven, the company repaired it, and later its data moved on: nobody pays by bank transfer any more."""
    folder = tmp_path_factory.mktemp("memory")
    file, runs = folder / "shop.duckdb", folder / "runs"
    make("proven", file)
    with Shop(str(file)) as shop:
        report = investigate(shop, "revenue", folder=runs)
    memory = remember(runs, report, "")
    with Database(str(file), None, read_only=False) as db:
        db.execute("SET search_path = 'shop'")
        db.execute("UPDATE payments SET state = 'paid' WHERE state = 'settled'")
    run_again(file, PAID)
    return file, runs, report, memory


def check(solved, sql, step="order_payment"):
    with Shop(str(solved[0])) as shop:
        return check_change(shop, solved[1], step, sql)


def test_a_solved_incident_is_saved_as_a_small_test(solved):
    file, runs, report, memory = solved
    assert memory.usable and memory.active and memory.why_not is None and memory.last_used is None
    assert memory.catches == ["order_payment"] and memory.wrong == 223 and not memory.whole_copy and not memory.data_repaired
    place = runs / "memory" / report.incident_id
    assert memory.bytes < sum(f.stat().st_size for f in (runs / "copies" / report.incident_id).iterdir()) / 3
    for table in place.glob("day-*.gz"):
        text = gzip.decompress(table.read_bytes()).decode()
        assert "O00" not in text                    # no real order number


def test_the_mistake_changes_nothing_today_but_memory_catches_it(solved):
    found = check(solved, PAID_SHORT)
    today, incident = found.parts
    assert today.result == "same" and today.records == 0
    assert found.result == incident.result == "brings_back" and found.headline == "This brings back INC-0001"
    assert incident.repeats == incident.records == 223 and "223 of the 223 orders" in incident.text and len(incident.examples) == 3
    assert incident.examples[0].priority == "business" and incident.examples[0].before.startswith("paid, ") and incident.examples[0].after.startswith("unpaid")
    assert found.text == "On today's data nothing changes. On the data of the incident, the old mistake is there again"
    assert Memories(solved[1]).read("INC-0001").last_used


def test_the_same_mistake_written_differently_is_caught(solved):
    assert check(solved, WRITTEN_DIFFERENTLY).result == "brings_back"


def test_a_harmless_rewrite_passes_and_nobody_says_safe(solved):
    found = check(solved, HARMLESS)
    assert found.result == "no_known_problem" and found.headline == "No known problem found" and not found.same_sql
    assert "knows only today's data and 1 past incident" in found.text and "safe" not in as_text(found).lower()
    assert check(solved, PAID + ";").same_sql


def test_a_real_improvement_is_a_change_and_not_an_incident(solved):
    found = check(solved, IMPROVED)
    assert found.result == "changes" and [part.result for part in found.parts] == ["changes", "changes"]
    assert found.parts[0].records and found.parts[0].number_before != found.parts[0].number_after and found.parts[0].examples


def test_a_mistake_that_no_single_record_shows_is_seen_in_the_number(solved):
    found = check(solved, DAILY.replace("CASE WHEN paid THEN amount ELSE 0 END", "amount"), "daily_revenue")
    assert found.result == "changes" and found.parts[0].records == 0 and "although no single one of the orders changes" in found.parts[0].text


def test_a_record_that_is_counted_twice_is_seen(solved):
    found = check(solved, LINES + " UNION ALL " + LINES.replace("NOT cancelled", "NOT cancelled AND country = 'NL'"), "order_lines")
    assert found.result == "changes" and any("counted 2 times" in e.after for e in found.parts[0].examples)


@pytest.mark.parametrize("sql, says", [("SELECT l.order_no, l.nothing FROM order_lines l", "nothing"), ("SELECT order_no, ordered_on, amount FROM order_lines", "The step after it")])
def test_broken_sql_gives_a_clear_error(sql, says, solved):
    found = check(solved, sql)
    assert found.result == "does_not_run" and says in found.text


@pytest.mark.parametrize("sql, step, says", [("DROP TABLE payments", "order_payment", "one SELECT"), (PAID, "orders_paid", "The steps are: order_lines"),
                                            ("SELECT *, now() AS t FROM order_lines", "order_payment", "current time")])
def test_what_cannot_be_checked_is_refused(sql, step, says, solved):
    with pytest.raises(CannotCheck, match=says):
        check(solved, sql, step)


def test_a_person_retires_a_test_and_nothing_is_deleted(solved):
    memories, files = Memories(solved[1]), sorted((solved[1] / "memory" / "INC-0001").iterdir())
    try:
        memory = memories.decide("INC-0001", False, "Priya", "Bank transfers now count when the money arrives")
        assert not memory.active and memory.decisions[0].name == "Priya" and sorted((solved[1] / "memory" / "INC-0001").iterdir()) == files
        found = check(solved, PAID_SHORT)
        assert found.result == "no_known_problem" and "0 past incidents" in found.text
    finally:
        assert memories.decide("INC-0001", True, "Priya", "Taken back").active
    assert len(memories.read("INC-0001").decisions) == 2


def test_what_todays_sql_does_already_is_not_blamed_on_the_change(solved, tmp_path):
    """The rule was changed on purpose after the incident. Then a harmless rewrite of the new rule must not look like a new change."""
    file = tmp_path / "shop.duckdb"
    shutil.copy(solved[0], file)
    run_again(file, IMPROVED, number=4)
    with Shop(str(file)) as shop:
        found = check_change(shop, solved[1], "order_payment", IMPROVED + " WHERE true")
    assert [part.result for part in found.parts] == ["same", "already"] and found.result == "no_known_problem" and "retire this test" in found.parts[1].text


def test_no_test_without_a_proof_or_without_a_copy(solved, tmp_path):
    _, runs, report, _ = solved
    other = report.model_copy(deep=True)
    other.incident_id = "INC-0009"
    memory = remember(runs, other, "")
    try:
        assert not memory.usable and "copy of this incident is gone" in memory.why_not
        assert len(check(solved, HARMLESS).parts) == 2          # it is only used for "seen before"
    finally:
        shutil.rmtree(runs / "memory" / "INC-0009")
    other.verdict.verdict = "SUPPORTED"
    assert remember(runs, other, "") is None


def test_seen_before_is_a_hint_and_changes_no_result(solved, tmp_path):
    file = tmp_path / "shop.duckdb"
    make("separate", file)
    shutil.copytree(solved[1] / "memory", tmp_path / "with" / "memory")
    shutil.move(tmp_path / "with" / "memory" / "INC-0001", tmp_path / "with" / "memory" / "INC-0090")
    note = tmp_path / "with" / "memory" / "INC-0090" / "memory.json"
    note.write_text(json.dumps(json.loads(note.read_text(encoding="utf-8")) | {"incident_id": "INC-0090"}), encoding="utf-8")
    reports = {}
    for name in ("with", "without"):
        with Shop(str(file)) as shop:
            reports[name] = investigate(shop, "revenue", folder=tmp_path / name)
    seen, plain = reports["with"], reports["without"]
    assert plain.seen_before is None and seen.seen_before.incident_id == "INC-0090" and len(seen.seen_before.suspect_ids) == 1
    assert seen.replay.runs[2].purpose == "Undo first what is like the cause of INC-0090"
    result = lambda r: (r.verdict.verdict, r.verdict.cause_ids, r.verdict.finding, r.replay.cause_sets, [s.status for s in r.suspects], [g.records for g in r.impact.groups])   # noqa: E731
    assert result(seen) == result(plain)
    cited = {i for claim in seen.verdict.causal_chain for i in claim.evidence_ids}
    assert "INC-0090" not in json.dumps([seen.verdict.model_dump(mode="json"), sorted(cited)])


# --- Through the API ---

@pytest.fixture
def app(solved, tmp_path):
    from faultline.api.app import create_app
    shutil.copytree(solved[1], tmp_path / "runs")
    shutil.copy(solved[0], tmp_path / "shop.duckdb")
    return create_app(tmp_path / "runs", platform_url=str(tmp_path / "shop.duckdb"), every=60, connector=Shop)


def test_the_watcher_saves_a_test_after_the_repair_was_seen(app, tmp_path):
    shutil.rmtree(tmp_path / "runs" / "memory")
    app.state.worker.after_run()
    [memory] = Memories(tmp_path / "runs").all()
    assert memory.incident_id == "INC-0001" and memory.usable and memory.catches == ["order_payment"]


def test_nothing_is_saved_before_a_repair(app, tmp_path):
    shutil.rmtree(tmp_path / "runs" / "memory")
    make("proven", tmp_path / "shop.duckdb")        # the company as it was during the incident
    app.state.worker.after_run()
    assert Memories(tmp_path / "runs").all() == []


def test_a_change_is_checked_and_a_test_retired_through_the_api(app, tmp_path):
    with Api(tmp_path / "runs", app=app) as api:
        steps = api.get("/steps")["items"]
        assert [s["step"] for s in steps] == ["order_lines", "order_payment", "daily_revenue"] and steps[1]["title"] == "Paid or unpaid" and steps[1]["sql"].strip() == PAID
        status, found = api.ask("/check-change", {"step": "order_payment", "sql": PAID_SHORT})
        assert status == 200 and found["result"] == "brings_back"
        assert api.ask("/check-change", {"step": "order_payment", "sql": "DELETE FROM payments"})[0] == 422
        assert api.ask("/check-change", {"step": "order_payment", "sql": PAID}, Content_Type="text/plain")[0] == 415
        choice = {"active": False, "name": "Priya", "reason": "New rule"}
        assert api.ask("/memory/INC-0001/decision", choice | {"name": " "})[0] == 422 and api.ask("/memory/INC-0777/decision", choice)[0] == 404
        assert api.ask("/memory/INC-0001/decision", choice)[1]["active"] is False
        assert api.ask("/check-change", {"step": "order_payment", "sql": PAID_SHORT})[1]["result"] == "no_known_problem"
        saved = api.get("/memory")
        assert len(saved["items"]) == 1 and saved["bytes"] > 0
