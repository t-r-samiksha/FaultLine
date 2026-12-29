"""A second, smaller mistake next to the main cause. Alone it stays inside the normal range, but its records are wrong all the same.

FAULTLINE must show it, count it, and never say "right again" while it is still there. On the shop's DuckDB file, so no server is needed."""
import shutil
from datetime import datetime, timezone

import pytest

from faultline.fixes import Decision, check_recovery, propose
from faultline.formats import Detection, Investigation
from faultline.engine.replay import replay
from faultline.engine.evidence import EvidenceLog
from faultline.engine.story import how_causes_work
from faultline.investigate import investigate
from faultline.memory import remember
from faultline.recovery import States, look_at_all
from faultline.try_it import Desk
from test_chains import DAY as COMPANY_DAY, NORMAL, Company, status, verdict
from test_heal import run_again
from tests.shop import LINES, PAID, Shop, make

pytest.importorskip("duckdb")
WRONG = ("wrongly_bad", "wrongly_good", "missing", "wrong_value", "only_in_bad_run")


@pytest.fixture(scope="module")
def also(tmp_path_factory):
    folder = tmp_path_factory.mktemp("also")
    make("also", folder / "shop.duckdb")
    with Shop(str(folder / "shop.duckdb")) as shop:
        report = investigate(shop, "revenue", folder=folder / "runs")
        return folder, report, propose(shop, report)


def ref(report, ids) -> list[str]:
    return [s.change_ref for s in report.suspects if s.suspect_id in ids]


def wrong_in(groups) -> int:
    return sum(g.records for g in groups if g.name in WRONG)


# --- What the report says ---

def test_the_smaller_mistake_is_named_apart_from_the_cause(also):
    report = also[1]
    assert report.verdict.verdict == "PROVEN" and ref(report, report.verdict.cause_ids) == ["REL-33"]
    assert [ref(report, ids) for ids in report.replay.also_harm] == [["REL-34"]] and report.replay.also_harm_checked
    harmful = next(s for s in report.suspects if s.change_ref == "REL-34")
    assert harmful.status == "also_harm" and "cleared" not in harmful.reason
    assert report.story.also == [f"Small orders wait for the new tax rule: {report.impact.also[0].records} orders"]


def test_every_wrong_record_is_counted_and_the_counts_add_up(also):
    impact = also[1].impact
    total = wrong_in(impact.groups)
    assert impact.also[0].records > 10 and impact.causes[0].records > 50
    assert total == impact.overlap.total == impact.causes[0].records + impact.also[0].records - impact.overlap.several + impact.overlap.only_together - impact.overlap.only_alone
    assert sum(g.records for g in impact.groups) == impact.due
    assert str(total) in also[1].story.headline and also[1].story.counts
    assert next(g.label for g in impact.groups if g.name == "truly_bad") == "genuinely unpaid in both runs"


def test_the_number_is_not_called_right_without_the_cause_alone(also):
    report = also[1]
    text = how_causes_work(report)
    assert "the number is right" not in text and f"{report.impact.left_wrong} orders are still wrong" in text


def test_switching_the_cause_off_still_shows_the_other_wrong_records(also):
    folder, report, _ = also
    desk, everything = Desk(folder / "runs", ""), {s.suspect_id for s in report.suspects if s.replayable}
    try:
        only = desk.choose(report, everything - set(report.verdict.cause_ids), "me")
        assert only.is_bad is False and only.wrong == report.impact.left_wrong > 0
        assert desk.choose(report, everything - set(report.verdict.cause_ids) - set(report.replay.also_harm[0]), "me").wrong == 0
    finally:
        desk.close()


# --- The fix, one after the other ---

def approve(package):
    package.status = "approved"
    package.decisions.append(Decision(decision="approve", name="Ann", package_version=package.version, patch_sha256=package.chosen().patch_sha256, note=None, at=datetime.now(timezone.utc)))
    return package


def test_the_first_fix_says_what_it_leaves_wrong(also):
    _, report, package = also
    fix = package.chosen()
    assert fix and fix.step == "order_payment" and fix.healed.still_wrong == report.impact.left_wrong
    assert "Small orders wait" in package.left and str(report.impact.left_wrong) in package.left
    said = " ".join(test.text for test in fix.tests.values())
    assert "0 orders still have a wrong result" not in said and f"{report.impact.left_wrong} orders" in said


def test_one_repair_after_the_other(also, tmp_path):
    folder, report, package = also
    file, package = tmp_path / "shop.duckdb", approve(package.model_copy(deep=True))
    shutil.copytree(folder / "runs", tmp_path / "runs")
    shutil.copy(folder / "shop.duckdb", file)
    run_again(file, PAID)
    with Shop(str(file)) as shop:
        first = check_recovery(shop, report, package)
        assert first.result == "partly" and "right again" not in first.text
        assert f"{report.impact.left_wrong} orders are still wrong because of “Small orders wait for the new tax rule”" in first.text
        second = propose(shop, report, earlier=package)
        assert second.version == 2 and second.chosen().step == "order_lines" and second.chosen().healed.still_wrong == 0 and second.left is None
    run_again(file, second.chosen().after, step="order_lines", number=4)
    with Shop(str(file)) as shop:
        assert check_recovery(shop, report, approve(second)).result == "resolved"
        with pytest.raises(Exception, match="not there any more"):
            propose(shop, report, earlier=second)


def states_after(also, tmp_path, *repairs) -> list:
    folder, report, _ = also
    file, states, seen = tmp_path / "shop.duckdb", States(tmp_path / "runs"), []
    shutil.copy(folder / "shop.duckdb", file)
    for number, (step, body) in enumerate(repairs, 3):
        run_again(file, body, step=step, number=number)
        with Shop(str(file)) as shop:
            look_at_all(shop, [report], states)
        seen.append(states.read(report.incident_id))
    return seen


def test_without_an_approved_fix_the_same_is_said(also, tmp_path):
    report = also[1]
    half, whole = states_after(also, tmp_path, ("order_payment", PAID), ("order_lines", LINES))
    assert half.result == "partly" and f"{report.impact.left_wrong} orders are still wrong because of “Small orders wait" in half.text
    assert whole.result == "resolved"


def test_the_smaller_one_repaired_first_has_not_recovered(also, tmp_path):
    half, whole = states_after(also, tmp_path, ("order_lines", LINES), ("order_payment", PAID))
    assert half.result == "not_recovered" and whole.result == "resolved"


def test_the_memory_holds_what_is_right_without_any_mistake(also, tmp_path):
    folder, report, _ = also
    shutil.copytree(folder / "runs", tmp_path / "runs")
    memory = remember(tmp_path / "runs", report, "")
    assert memory.usable and memory.wrong == wrong_in(report.impact.groups) and memory.catches == ["order_lines", "order_payment"]


# --- The search, on a pretend pipeline ---

class WithRecords(Company):
    """results(state) gives the wrong records. The number follows from them."""

    def __init__(self, *changes, results, **more):
        super().__init__(*changes, damage=lambda s: len(results(s)) / 10, **more)
        self.results, self.seen = results, {}

    def run(self, on):
        found = super().run(on)
        wrong = self.results(self.states[-1])
        self.seen[frozenset(on)] = [(f"r{n}", "a", "bad" if n in wrong else "good") for n in range(200)]
        return found

    def search(self, folder):
        live = NORMAL - self.damage(self.now)
        found = Detection(status="incident", metric="m", day=COMPANY_DAY, actual=live, expected=NORMAL, change=live - NORMAL, score=9, evidence_ids=["EV-0001"])
        return replay(self.suspects, self.run, found, EvidenceLog(folder), records=self.seen.get)


def test_records_count_also_when_the_number_does_not_move(tmp_path):
    """One record is wrong. The number moves less than a rounding difference."""
    company = WithRecords(("big", "x", "0", "1"), ("tiny", "y", "0", "1"), ("fine", "z", "0", "1"),
                          results=lambda s: (set(range(80)) if s["x"] == "1" else set()) | ({150} if s["y"] == "1" else set()))
    outcome = company.search(tmp_path)
    assert verdict(outcome) == "PROVEN" and outcome.cause_ids == ["big"] and outcome.also_harm == [["tiny"]]
    assert status(company) == {"big": "cause", "tiny": "also_harm", "fine": "cleared"}


def test_two_changes_that_do_a_little_harm_only_together_are_named_together(tmp_path):
    company = WithRecords(("big", "x", "0", "1"), ("p", "p", "0", "1"), ("q", "q", "0", "1"), ("fine", "z", "0", "1"),
                          results=lambda s: (set(range(80)) if s["x"] == "1" else set()) | ({150, 151} if s["p"] == s["q"] == "1" else set()))
    outcome = company.search(tmp_path)
    assert outcome.cause_ids == ["big"] and sorted(map(sorted, outcome.also_harm)) == [["p", "q"]]


def test_a_small_mistake_that_was_put_back_did_no_harm(tmp_path):
    company = WithRecords(("wrong", "y", "0", "1"), ("back", "y", "1", "0"), ("big", "x", "0", "1"),
                          results=lambda s: (set(range(80)) if s["x"] == "1" else set()) | ({150} if s["y"] == "1" else set()))
    outcome = company.search(tmp_path)
    assert outcome.cause_ids == ["big"] and outcome.also_harm == [] and outcome.also_harm_checked


def test_in_a_chain_the_one_that_did_the_harm_is_named(tmp_path):
    """The small mistake came before the big one, in the same setting."""
    company = WithRecords(("small", "limit", "14", "12"), ("big", "limit", "12", "4"), ("fine", "z", "0", "1"),
                          results=lambda s: {"14": set(), "12": {150}, "4": set(range(80)) | {150}}[s["limit"]])
    outcome = company.search(tmp_path)
    assert outcome.cause_ids == ["big"] and outcome.also_harm == [["small"]]


def test_an_older_report_still_opens():
    old = Investigation.model_validate({"incident_id": "INC-0001", "replay": {"ran": True}})
    assert old.replay.also_harm == [] and not old.replay.also_harm_checked
