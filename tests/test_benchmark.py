"""The benchmark: it counts only the exact causes as right, and the LLM alone gets the same evidence as FAULTLINE, without secrets."""
import pytest

from bench import tadam
from bench.run import PLATFORMS, evidence_for_llm, grade, share
from fleet import Fleet
from fleet_faults import FAULTS, PASSWORD
from kit import load, look


@pytest.mark.parametrize("given, wanted", [
    ({"said": "changes", "causes": ["A", "B"]}, "right"), ({"said": "changes", "causes": ["A"]}, "wrong"),
    ({"said": "changes", "causes": ["A", "B", "C"]}, "wrong"), ({"said": "nothing_wrong", "causes": []}, "wrong"),
    ({"said": "cannot_tell", "causes": []}, "cannot tell"), ({"result": "no answer"}, "no answer")])
def test_the_benchmark_grades_the_exact_causes(given, wanted):
    assert grade(given, {"incident": True, "causes": ["A", "B"], "finding": None}) == wanted
    assert grade({"said": "real_delay", "causes": []}, {"incident": True, "causes": [], "finding": "real delay"}) == "right"
    assert grade({"said": "nothing_wrong", "causes": []}, {"incident": False, "causes": [], "finding": None}) == "right"
    nobody_knows = {"incident": True, "causes": [], "finding": None}        # nobody recorded why a service stopped
    assert grade({"said": "cannot_tell", "causes": []}, nobody_knows) == "right"
    assert grade({"said": "changes", "causes": ["A"]}, nobody_knows) == grade({"said": "real_delay", "causes": []}, nobody_knows) == "wrong"


def test_a_question_that_the_free_limit_stopped_is_no_miss():
    stopped = {"result": "no answer", "why": "the provider's limit was reached, and waiting for it would take too long"}
    truth = {"incident": True, "causes": ["A"], "finding": None}
    assert grade(stopped, truth) == "not asked"
    rows = [{"llm_alone": {"grade": g}} for g in ("right", "wrong", "not asked")]
    assert share(rows, "llm_alone").startswith("1 of 2 (1 not asked") and share(rows, "llm_alone", "wrong") == "1 of 2"


def test_the_benchmark_gives_the_llm_the_evidence_but_no_secret(tmp_path):
    load("two_changes")
    run = look(tmp_path)
    text = evidence_for_llm(run, Fleet, PLATFORMS["ferry"].old_sql)
    for part in (str(run.detection.actual), "Simplified the SQL of the arrivals", "H9", "n.old_name", "Quiet week"):
        assert part in text, part
    assert PASSWORD not in text and len(text) < 12_000


def test_the_benchmark_has_every_incident_of_the_test_company_and_never_tells_faultline_the_answer():
    assert PLATFORMS["ferry"].faults == list(FAULTS) and len(FAULTS) == 22
    assert {"merge_and_sql", "wrong_promised_time", "vans_late"} <= set(tadam.FAULTS) and tadam.OPEN <= set(tadam.FAULTS)
