"""Any daily number, slow changes, problems that last, and days that were wrong. No database is needed."""
import json
from datetime import date, timedelta

import pytest

from faultline.connectors.base import Fact, Number
from faultline.engine.detect import compare_with, detect, severity_share, wrong_days_of
from faultline.engine.evidence import EvidenceLog
from faultline.engine.impact import compare_records, difference_text
from faultline.engine.measure import measure_of, moved_by, show
from faultline.fixes import compare as fix_tests
from faultline.formats import Measure

DAY = date(2030, 1, 8)
RATE, MONEY, COUNT, WAIT = Number("rate", bad_when="lower"), Number("amount", "EUR", "lower"), Number("count", "orders"), Number("duration", "minutes", "higher")


class Company:
    """Weekly values only, newest last. It holds more history than it is usually asked for."""
    name = "company"

    def __init__(self, values, number=None):
        self.values, self.asked = values, []
        if number:
            self.numbers = {"x": number}

    def metric_history(self, metric, days):
        self.asked.append(days)
        rows = [(DAY - timedelta(weeks=n), v) for n, v in enumerate(reversed(self.values))]
        return Fact("fake", "none", [{"day": d.isoformat(), "value": v} for d, v in reversed(rows) if d > DAY - timedelta(days=days)])


def found(values, number=None, folder=None, **more):
    return detect(Company(values, number), EvidenceLog(folder), "x", **more)


# --- The five situations of the plan, and their opposites ---

@pytest.mark.parametrize("values, number, expected", [
    ([0.96] * 8 + [0.60], RATE, "incident"),
    ([0.96] * 8 + [0.95], RATE, "normal"),
    ([2_000_000] * 8 + [1_999_990], MONEY, "normal"),
    ([2_000_000] * 8 + [1_800_000], MONEY, "incident"),
    ([2_000_000, 1_700_000, 2_300_000, 1_900_000] * 2 + [1_800_000], MONEY, "normal"),       # its past is just as noisy
    ([20] * 8 + [19], COUNT, "normal"),                 # one order less is chance
    ([20] * 8 + [9], COUNT, "incident"),
    ([0] * 8 + [0], COUNT, "normal"),
    ([0] * 8 + [50], COUNT, "incident"),
    ([12.0] * 8 + [31.0], WAIT, "incident"),
    ([96.0] * 8 + [94.1], None, "normal"),              # a percentage stays the default, with the same limits as before
    ([96.0] * 8 + [93.0], None, "incident")])
def test_each_kind_has_its_own_limits(values, number, expected, tmp_path):
    assert found(values, number, tmp_path).status == expected


def test_a_percentage_keeps_its_limits():
    m = measure_of(object(), "x", 96.0)
    assert (m.kind, m.min_change, m.min_spread, m.past_change, m.gap, m.digits) == ("percent", 2.0, 0.5, 0.1, 0.5, 2)


def test_a_rate_keeps_enough_digits(tmp_path):
    d = found([0.9641] * 8 + [0.6012], RATE, tmp_path)
    assert (d.actual, d.expected, d.change) == (0.6012, 0.9641, -0.3629)


def test_better_can_be_wrong_too(tmp_path):
    assert found([80.0] * 8 + [99.0], Number(bad_when="lower"), tmp_path).looks_better is True
    assert found([80.0] * 8 + [60.0], Number(bad_when="lower"), tmp_path).looks_better is False
    assert found([12.0] * 8 + [2.0], WAIT, tmp_path).looks_better is True
    assert found([80.0] * 8 + [99.0], None, tmp_path).looks_better is None      # the connector did not say which way is bad


def test_words_with_units():
    assert show(87.7, Measure()) == "87.7%" and moved_by(-1.5, Measure()) == "-1.5 points"
    assert show(1800000.0, Measure(kind="amount", unit="EUR")) == "1,800,000 EUR" and moved_by(-10.0, Measure(kind="amount", unit="EUR")) == "-10 EUR"
    assert show(30212.4, Measure(kind="amount", unit="EUR")) == "30,212.40 EUR" and show(12.5, Measure(kind="duration", unit="minutes")) == "12.5 minutes"
    assert show(0.96, Measure(kind="rate")) == "0.96" and show(None, Measure()) == "missing"


@pytest.mark.parametrize("change, expected, kind, share", [(-9.0, 96.0, "percent", 9), (-0.36, 0.96, "rate", 36), (-500_000.0, 2_000_000.0, "amount", 25), (5.0, 0.0, "count", 100)])
def test_severity_is_the_same_for_every_kind(change, expected, kind, share):
    assert round(severity_share(change, expected, Measure(kind=kind)), 6) == share


# --- Slow, and lasting ---

SLOW = [96.4, 95.8, 95.2, 94.6, 94.0, 93.4, 92.8, 92.2, 91.6]
LASTS = [96.0, 96.2, 95.9, 88.0, 88.1, 87.9, 88.0, 88.2, 88.0]


def test_a_slow_change_is_a_warning_and_not_an_incident(tmp_path):
    d = found(SLOW, None, tmp_path)
    assert d.status == "normal" and d.warning.startswith("Slow change") and "95.8" in d.warning and "91.6" in d.warning
    assert found([v / 100 for v in SLOW], RATE, tmp_path).warning


@pytest.mark.parametrize("values", [[96.0] * 9, [90, 94, 98, 91, 99, 92, 97, 95, 88], [96.0, 95.5, 96.4, 95.8, 96.1, 95.6, 96.2, 95.9, 95.0], [96.0] * 8 + [94.1]])
def test_ordinary_noise_gives_no_warning(values, tmp_path):
    d = found(values, None, tmp_path)
    assert (d.status, d.warning, d.since) == ("normal", None, None)


def test_a_problem_that_lasts_is_not_the_new_normal(tmp_path):
    d = found(LASTS, None, tmp_path)
    assert d.status == "incident" and d.since == DAY - timedelta(weeks=5) and d.expected == 96.0
    assert d.compare_days == [DAY - timedelta(weeks=n) for n in (8, 7, 6)] and "since 4 December 2029" in d.warning


def test_older_values_are_used_when_the_company_has_them(tmp_path):
    d = found([96.0] * 9 + LASTS, None, tmp_path)
    assert d.status == "incident" and len(d.compare_days) == 8 and max(d.compare_days) < d.since


def test_a_level_that_became_better_and_stayed_is_accepted(tmp_path):
    d = found([88.0] * 4 + [96.0] * 5, Number(bad_when="lower"), tmp_path)
    assert d.status == "normal" and "better" in d.warning


def test_days_of_earlier_incidents_are_not_normal(tmp_path):
    """Four of the eight weeks were wrong, and FAULTLINE knew it."""
    wrong = [DAY - timedelta(weeks=n) for n in range(1, 5)]
    d = found([96.0] * 4 + [88.0, 90.0, 87.0, 89.0] + [88.0], None, tmp_path, wrong_days=wrong)
    assert d.status == "incident" and d.expected == 96.0 and not set(d.compare_days) & set(wrong) and d.wrong_days == sorted(wrong)


def test_an_earlier_report_names_its_wrong_day(tmp_path):
    def report(name, **more):
        run = {"incident_id": name, "platform": "company", "complete": True, "detection": {"status": "incident", "metric": "x", "day": "2030-01-01", "looks_better": None}} | more
        (tmp_path / f"{name}.json").write_text(json.dumps(run), encoding="utf-8")
    report("INC-0001")
    report("INC-0002", platform="another", detection={"status": "incident", "metric": "x", "day": "2029-12-25"})
    report("INC-0003", detection={"status": "normal", "metric": "x", "day": "2029-12-18"})
    report("INC-0004", detection={"status": "incident", "metric": "x", "day": "2029-12-11", "looks_better": True}, verdict={"verdict": "INSUFFICIENT_EVIDENCE"})
    report("INC-0005", detection={"status": "incident", "metric": "x", "day": "2029-12-04", "looks_better": True}, verdict={"verdict": "PROVEN"})
    (tmp_path / "INC-0006.json").write_text("half a rep", encoding="utf-8")
    assert wrong_days_of(tmp_path, "company") == {"x": {date(2030, 1, 1), date(2029, 12, 4)}}


# --- Too little history ---

def test_a_new_company_hears_why_and_from_when(tmp_path):
    d = found([96.0] * 3 + [50.0], None, tmp_path)
    assert d.status == "uncertain" and "3 earlier values" in d.why and "4 are needed" in d.why and "15 January 2030" in d.why


def test_a_gap_in_the_history_is_no_value(tmp_path):
    assert found([96.0, None, 96.0, None, 96.0, 96.0, 96.0, None, 88.0], None, tmp_path).status == "incident"


def test_replay_judges_with_the_same_limits(tmp_path):
    d = found([2_000_000] * 8 + [1_800_000], MONEY, tmp_path)
    past = dict.fromkeys(d.compare_days or [DAY - timedelta(weeks=n) for n in range(8, 0, -1)], 2_000_000)
    assert compare_with(d, 1_800_000, past).abnormal and not compare_with(d, 1_999_990, past).abnormal


# --- Records with a value ---

WORDS = {"records": "orders", "good": "right", "bad": "wrong"}


def test_records_with_a_value_show_the_total_difference():
    broken = [("r1", "a", "good", 50.0), ("r2", "a", "good", 10), ("r3", "b", "missing", None), ("r4", "b", "bad", 5.0)]
    right = [("r1", "a", "good", 100.0), ("r2", "a", "good", 10.0000001), ("r3", "b", "good", 30.0), ("r4", "b", "bad", 5.0)]
    groups = {g.name: (g.records, g.difference) for g in compare_records(broken, right, WORDS) if g.records}
    assert groups == {"wrong_value": (1, -50.0), "missing": (1, -30.0), "correct": (1, 0.0), "truly_bad": (1, 0.0)}


def test_records_without_a_value_are_compared_as_before():
    groups = compare_records([("r1", "a", "bad")], [("r1", "a", "good")], WORDS)
    assert "wrong_value" not in [g.name for g in groups] and all(g.difference is None for g in groups)


def test_the_total_is_said_in_the_unit_of_the_company():
    money = Measure(kind="amount", unit="EUR", bad_when="lower")
    assert difference_text(-80_000.0, money) == "The total is 80,000 EUR lower than it should be"
    assert difference_text(12.5, money) == "The total is 12.50 EUR higher than it should be"
    assert difference_text(0.0, money) == "The total is right, although single records are not"


def test_a_fix_must_also_repair_the_values():
    def run(value, r1):
        return {"error": None, "is_bad": False, "value": value, "records": [("r1", "a", "good", r1), ("r2", "a", "good", 5)],
                "histories": {"x": {DAY: value}}, "past_change": {"x": 1}}
    tests = fix_tests(run(100, 50.0), run(100, 90.0), WORDS)
    assert not tests["repaired"].passed and tests["repaired"].records == 1
    assert fix_tests(run(100, 90.0), run(100, 90.0), WORDS)["repaired"].passed


# --- A company that builds only the newest day again. The sandbox builds the past days too, so a wrong change moves them all in there ---

def in_the_sandbox(folder, value, past):
    """What a sandbox run with these numbers counts as."""
    from faultline.engine.replay import Runner
    run = found([1000.0] * 8 + [700.0], MONEY, folder)
    history = {DAY - timedelta(weeks=n): past for n in range(1, 9)} | {DAY: value}
    return Runner(None, [], run, None, None, []).judge({"x": history})


def test_a_run_is_judged_against_the_companys_own_past(tmp_path):
    assert in_the_sandbox(tmp_path, 700.0, 700.0) is True             # the same wrong number as live, although every day is wrong in the sandbox
    assert in_the_sandbox(tmp_path, 1000.0, 1000.0) is False
    assert in_the_sandbox(tmp_path, 700.0, 1000.0) is True


def test_a_change_that_also_moved_the_past_can_still_be_undone(tmp_path):
    assert in_the_sandbox(tmp_path, 1100.0, 1100.0) is False          # without it every day is higher, and today fits to them
    assert in_the_sandbox(tmp_path, 1100.0, 1000.0) is None           # today alone is too high, which is another problem


def test_a_replay_that_does_not_match_says_both_numbers_in_the_unit():
    from types import SimpleNamespace
    from faultline.engine.replay import search
    from faultline.formats import Measure, ReplayOutcome
    runner = SimpleNamespace(try_set=lambda *_: SimpleNamespace(is_bad=True, metric_value=30212.4), matches_live=lambda _: False)
    outcome = ReplayOutcome(reproduced_live=False)
    search([], [], runner, SimpleNamespace(actual=28000.5, measure=Measure(kind="amount", unit="EUR")), outcome)
    assert outcome.missing == ["The sandbox gives 30,212.40 EUR but the live number is 28,000.50 EUR, so replay cannot be trusted"]
