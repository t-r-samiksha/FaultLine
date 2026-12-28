"""The counts of separate causes must add up for the reader. No database is needed."""

import pytest

from faultline.engine.impact import overlap
from faultline.engine.story import how_counts_add_up
from faultline.engine.verdict import what_happened
from faultline.formats import CauseImpact, Detection, Impact, Measure, Names, SharedValue
from test_explained import DAY, a_run, change


def rows(wrong="", values=None):
    """Ten records, a to j. The ones in `wrong` are bad, although they were good."""
    return [(name, "p", "bad" if name in wrong else "good", *(() if values is None else (values.get(name, 10.0),))) for name in "abcdefghij"]


def two_causes(both, only_a, only_b, healed=None):
    run = a_run([change("A"), change("B")])
    run.replay.cause_sets = [["A"], ["B"]]
    results = {frozenset("AB"): both, frozenset("A"): only_a, frozenset("B"): only_b, frozenset(): healed or rows()}
    found = overlap(run, results, ["A", "B"])
    causes = [CauseImpact(cause_ids=[name], records=0, run_id="RUN-01") for name in "AB"]
    run.names = Names(records="orders")
    run.impact = Impact(day=DAY, available=True, evidence_ids=["EV-0001"], causes=causes, overlap=found)
    return found, how_counts_add_up(run)


def test_a_record_that_only_both_make_wrong():
    """A percentage: 3 + 2 = 5, but 6 are wrong."""
    found, said = two_causes(rows("abcdef"), rows("abc"), rows("de"))
    assert (found.total, found.several, found.only_together, found.only_alone) == (6, 0, 1, 0)
    assert said == "6 orders are wrong in total. 1 of them is wrong only because both problems came together, so neither count includes it."


def test_a_record_that_each_makes_wrong():
    """An amount: c is wrong because of its state and because of its value."""
    healed = rows(values={})
    found, said = two_causes(rows("abc", {"a": 0, "b": 0, "c": 0, "d": 5}), rows("abc", {"a": 0, "b": 0, "c": 0}), rows(values={"c": 5, "d": 5}), healed)
    assert (found.total, found.several, found.only_together, found.only_alone) == (4, 1, 0, 0)
    assert said == "4 orders are wrong in total. 1 of them is wrong because of both problems, so both counts include it."


def test_two_problems_can_hide_each_other():
    found, said = two_causes(rows("ab"), rows("abc"), rows())
    assert (found.total, found.only_alone) == (2, 1) and said.endswith("1 other would be wrong with one problem alone, but is right with both.")


def test_counts_that_simply_add_up_need_no_explanation_but_a_total():
    assert two_causes(rows("abc"), rows("ab"), rows("c"))[1] == "3 orders are wrong in total."


@pytest.mark.parametrize("measure, metric, actual, expected, said", [
    (Measure(), "on_time_share", 87.7, 96.8, "On time was 87.7% on 12 January 2027; normal is 96.8%"),
    (Measure(kind="amount", unit="EUR"), "revenue", 30212.4, 41890.33, "Revenue was 30,212.40 EUR on 12 January 2027; normal is 41,890.33 EUR")])
def test_the_evidence_speaks_the_words_of_the_company(measure, metric, actual, expected, said):
    run = a_run([change()])
    run.names = Names(records="orders", bad="late", titles={"on_time_share": "On time", "site": "Shop"})
    run.detection = Detection(status="incident", metric=metric, day="2027-01-12", actual=actual, expected=expected, measure=measure, evidence_ids=["EV-0001"])
    run.location.shared_by_affected = [SharedValue(field="site", value="S1", records=444, bad=186, explains_pct=90, evidence_ids=["EV-0001"])]
    texts = [claim.text for claim in what_happened(run)]
    assert texts[0].startswith(said) and texts[-1] == "186 of the 444 orders with shop S1 are late"
    run.location.shared_by_affected[0].field = "site_code"
    assert what_happened(run)[-1].text == "186 of the 444 orders with site_code S1 are late"
