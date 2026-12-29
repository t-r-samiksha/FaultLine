"""Plain words: no codes, no "1 other batches", the same number of decimals, and a clock that differs is explained."""
from datetime import datetime, timedelta, timezone

import pytest

from faultline.engine.impact import differences_text
from faultline.engine.measure import show
from faultline.engine.story import how_many, no_number
from faultline.engine.timeline import explain_clock, timeline
from faultline.engine.trace import Tracer
from faultline.formats import Detection, Investigation, Measure, Suspect
from faultline.fixes import compare


def run_of(records, value=97.1):
    return {"error": None, "value": value, "shown": f"{value}%", "is_bad": False, "records": records, "histories": {"m": {}}}


def test_one_record_is_not_written_like_many():
    right, words = [("a", "x", "good"), ("b", "x", "good"), ("c", "x", "bad")], {"records": "batches", "good": "dry", "bad": "slow"}
    broken = [("a", "x", "bad"), ("b", "x", "good"), ("c", "x", "good")]
    tests = compare(run_of([("a", "x", "bad"), ("b", "x", "bad"), ("c", "x", "good")]), run_of(right) | {"past_change": {"m": .1}}, words, run_of(broken))
    assert tests["contained"].text == "1 of the other batches changed" and tests["honest"].text == "1 of the batches that really were slow is hidden"
    assert tests["repaired"].text == "2 batches still have a wrong result"
    assert how_many(1, "batches") == "1 of the batches" and how_many(0, "batches") == "0 batches"


def test_two_possible_totals_are_one_sentence():
    hours = Measure(kind="duration", unit="hours")
    assert differences_text([206.0, 214.0], hours) == "The total is 206.00 hours or 214.00 hours higher than it should be, depending on the comparison"
    assert differences_text([-206.0], hours) == "The total is 206.00 hours lower than it should be"
    assert differences_text([-5.0, 3.0], hours) == "The total is 5.00 hours lower or 3.00 hours higher than it should be, depending on the comparison"


@pytest.mark.parametrize("value, measure, text", [(97, Measure(), "97.0%"), (97.12, Measure(), "97.1%"), (83.3333333, Measure(), "83.3%"), (.9, Measure(kind="rate"), "0.900"),
                                                  (29.7, Measure(kind="duration", unit="h"), "29.70 h"), (1200, Measure(kind="count"), "1,200")])
def test_the_same_number_of_decimals(value, measure, text):
    assert show(value, measure) == text


def test_a_number_without_a_name():
    assert no_number("The number") == "The number is missing" and no_number("Revenue") == "Revenue has no number"


def told(days):
    now = datetime.now(timezone.utc)
    run = Investigation(incident_id="INC-0001", detection=Detection(status="incident", metric="m", day=now.date(), actual=1, evidence_ids=["EV-0001"]), suspects=[
        Suspect(suspect_id="SUS-01", change_ref="A", summary="a", layer="code", target="t", effective_at=now + timedelta(days=days), replayable=True, evidence_ids=["EV-0001"])])
    Tracer(run.trace).rule("compare_with_past", metric="m")
    return explain_clock(timeline(run))


def test_another_clock_is_explained_in_one_line():
    kinds = [event.kind for event in told(8.1)]
    assert kinds == ["change", "clock", "detected"]
    assert next(e.text for e in told(8.1) if e.kind == "clock") == "The company's clock is 8 days ahead of this computer. From here on the times are of this computer"
    assert [event.kind for event in told(-2)] == ["change", "detected"]
