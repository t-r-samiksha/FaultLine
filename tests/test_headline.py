"""The first sentence of an incident, for a person who knows nothing. The same templates must work for every company. No database is needed."""
from types import SimpleNamespace

import pytest

from faultline.engine.story import headline, names_of
from faultline.formats import CheckResult, Impact, ImpactGroup, ImpactResult
from test_explained import DAY, a_run, change

SHOP = SimpleNamespace(record_words={"records": "orders", "good": "paid", "bad": "unpaid"}, plain_names={"revenue": "Revenue", "totals": "The daily total"})
WARD = SimpleNamespace(record_words={"records": "samples", "good": "ready in time", "bad": "ready too late"})


def group(name, records):
    return ImpactGroup(name=name, label=name, records=records, by_priority={})


def told(company, verdict="PROVEN", groups=(), results=(), metric="revenue", **more) -> str:
    run = a_run([change()] if verdict in ("PROVEN", "SUPPORTED") else [], verdict)
    run.names, run.detection.metric = names_of(company), metric
    run.detection.expected, run.detection.change = 100.0, -20.0
    for key, value in more.items():
        setattr(run.detection, key, value)
    if groups or results:
        run.impact = Impact(day=DAY, available=True, evidence_ids=["EV-0001"], groups=list(groups),
                            results=[ImpactResult(undone=[], label="", run_id="RUN-01", groups=list(g)) for g in results])
    return headline(run)


def test_the_same_template_for_a_shop_and_a_hospital():
    assert told(SHOP, groups=[group("wrongly_bad", 240)]) == "240 orders were counted as unpaid, but they were paid"
    assert told(WARD, groups=[group("wrongly_bad", 1200)]) == "1,200 samples were counted as ready too late, but they were ready in time"


def test_every_wrong_record_is_told_the_most_common_damage_first():
    assert told(SHOP, groups=[group("wrongly_bad", 2), group("wrongly_good", 9)]) == \
        "11 orders have a wrong result: 9 were counted as paid, but they were unpaid, and 2 were counted as unpaid, but they were paid"
    assert told(SHOP, groups=[group("wrongly_bad", 223), group("wrong_value", 114), group("correct", 411)]) == \
        "337 orders have a wrong result: 223 were counted as unpaid, but they were paid, and 114 have a wrong value"
    assert told(SHOP, groups=[group("only_in_bad_run", 3)]) == "3 orders were counted, but should not be"
    assert told(SHOP, groups=[group("missing", 9)]) == "9 orders are missing from the count"
    assert told(SHOP, groups=[group("wrong_value", 9)]) == "9 orders have a wrong value"


def test_different_answers_give_a_range():
    assert told(SHOP, results=[[group("wrongly_bad", 216)], [group("wrongly_bad", 222)]]) == "216 to 222 orders were counted as unpaid, but they were paid"


def test_a_range_of_several_kinds_adds_up():
    assert told(SHOP, results=[[group("wrongly_bad", 5), group("missing", 1)], [group("wrongly_bad", 7), group("missing", 1)]]) == \
        "6 to 8 orders have a wrong result: 5 to 7 were counted as unpaid, but they were paid, and 1 is missing from the count"


def test_nothing_is_claimed_that_was_not_counted():
    assert told(SHOP) == "Revenue is wrong, and a change caused it"
    assert told(SHOP, groups=[group("truly_bad", 9)]) == "Revenue is wrong, and a change caused it"
    assert told(SHOP, "SUPPORTED") == "Revenue is not normal, and one change is the likely cause"


@pytest.mark.parametrize("real, expected", [(True, "The orders really were unpaid"), (False, "The pipeline is right, but its source data is wrong"),
                                            (None, "Revenue is not normal, and no recorded change caused it")])
def test_a_real_event_is_only_told_if_the_connector_says_that_it_is_one(real, expected):
    run = a_run(verdict="NOT_CAUSED_BY_KNOWN_CHANGE")
    run.names, run.detection.metric, run.verdict.finding = names_of(SHOP), "revenue", "found"
    run.checks = [CheckResult(kind="x", result="supports", text="", finding="found", real=real, evidence_ids=["EV-0001"])]
    assert headline(run) == expected


def test_open_missing_normal_and_too_new():
    assert told(SHOP, "INSUFFICIENT_EVIDENCE") == "Revenue is lower than normal, and the cause is not settled yet"
    assert told(SHOP, "INSUFFICIENT_EVIDENCE", change=20.0) == "Revenue is higher than normal, and the cause is not settled yet"
    assert told(SHOP, "INSUFFICIENT_EVIDENCE", actual=None, change=None) == "Revenue is missing, and the cause is not settled yet"
    assert told(SHOP, "SUPPORTED", actual=None, change=None) == "Revenue is missing, and one change is the likely cause"
    assert told(SHOP, "PROVEN", actual=None, change=None) == "Revenue is missing, and a change caused it"
    assert told(SHOP, "INSUFFICIENT_EVIDENCE", status="normal") == "Revenue is normal"
    assert told(SHOP, "INSUFFICIENT_EVIDENCE", status="uncertain") == "Revenue cannot be judged yet"


def test_names_without_help_from_the_connector_are_readable():
    assert names_of(WARD).titles == {}
    assert told(WARD, "INSUFFICIENT_EVIDENCE", metric="same_day_pct") == "Same day is lower than normal, and the cause is not settled yet"
