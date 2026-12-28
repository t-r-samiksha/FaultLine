"""The agent's notebook, and the AI's first suspicion. On the shop's DuckDB file, so no server is needed. No test calls a real model."""
import json
import threading

import pytest

from faultline.formats import VerdictType
from faultline.investigate import investigate
from faultline.llm.client import LLMClient, Reply, Settings
from faultline.notebook import notebook
from tests.shop import Shop, make

pytest.importorskip("duckdb")
FAKE = Settings("groq", "fake", "no-key")


class Guesses:
    """Names one change first, and answers nothing else."""
    library = "fake"

    def __init__(self, wanted, wait=None, reason="It came last, and it touches the step that looks wrong"):
        self.wanted, self.wait, self.reason, self.sent = wanted, wait, reason, []

    def send(self, system, user, schema, timeout):
        if schema["title"] != "FirstGuess":
            return Reply("{}", "end_turn", "fake", 10, 1, "r")
        self.sent.append(user)
        if self.wait:
            self.wait.wait(20)
        facts = json.loads(user.split("<untrusted_data>")[1].split("</untrusted_data>")[0])
        wanted = next(f["kind"].split()[1] for f in facts if self.wanted in f["text"]) if self.wanted else "SUS-77"
        return Reply(json.dumps({"suspect_id": wanted, "reason": self.reason, "evidence_ids": facts[0]["evidence_ids"], "suspicious_instructions": []}), "end_turn", "fake", 100, 20, "r")


def look(folder, case, model=None):
    make(case, folder / "shop.duckdb")
    llm = LLMClient(model, FAKE) if model else None
    with Shop(str(folder / "shop.duckdb")) as shop:
        run = investigate(shop, "revenue", folder=folder / "runs", llm=llm)
    return run


def story(run):
    return notebook(run.model_dump(mode="json"), [s.model_dump(mode="json") for s in run.trace.items])


def decided(run):
    return json.dumps([run.detection.model_dump(mode="json"), run.verdict.model_dump(mode="json"), [s.status for s in run.suspects],
                       [(r.purpose, r.changes_on, r.metric_value, r.is_bad) for r in run.replay.runs]])


@pytest.mark.parametrize("case, verdict", [("proven", "PROVEN"), ("separate", "PROVEN"), ("real", "NOT_CAUSED_BY_KNOWN_CHANGE"), ("open", "INSUFFICIENT_EVIDENCE"), ("down", "SUPPORTED")])
def test_without_ai_the_notebook_tells_the_whole_story(case, verdict, tmp_path):
    run = look(tmp_path, case)
    assert run.verdict.verdict == VerdictType(verdict)
    lines = story(run)
    steps, evidence = {s.step_id for s in run.trace.items}, {e.evidence_id for e in run.evidence}
    assert all(line.step_id in steps and set(line.evidence_ids) <= evidence for line in lines)
    assert [line.step_id for line in lines] == sorted(line.step_id for line in lines)       # in the order in which it happened
    assert {line.by for line in lines} == {"code"}
    assert {"noticed", "suspects", "stopped"} <= {line.kind for line in lines}
    text = " ".join(line.text for line in lines)
    assert "Stopped here, because" in text and "SUS-" not in text and "_" not in text.replace("payment_api", "").replace("shop_job", ""), text


def test_it_works_in_the_middle_of_an_investigation(tmp_path):
    run = look(tmp_path, "separate")
    report, steps = run.model_dump(mode="json"), [s.model_dump(mode="json") for s in run.trace.items]
    early = report | {"verdict": None, "impact": None, "replay": None, "location": None, "suspects": [], "watched": [], "detection": None, "story": None, "names": None}
    for known in range(len(steps) + 1):
        notebook(early, steps[:known])
        notebook(report, steps[:known])
    kept = [line.text for line in notebook(report, steps[:45])]
    assert kept == [line.text for line in story(run)][:len(kept)]       # a line does not change afterwards


def test_a_first_suspicion_that_was_right(tmp_path):
    run = look(tmp_path, "proven", Guesses("payment state"))
    lines = story(run)
    guess = next(line for line in lines if line.by == "AI" and line.kind == "suspects")
    assert "Shorter check of the payment state" in guess.text and "It came last" in guess.text and guess.evidence_ids
    assert any(line.text == "The AI's first suspicion was right" for line in lines)


def test_a_line_never_ends_with_two_full_stops(tmp_path):
    run = look(tmp_path, "proven", Guesses("payment state", reason="It came last."))
    assert run.first_suspicion and not any(line.text.endswith(".") for line in story(run))


def test_a_first_suspicion_that_was_wrong_changes_nothing(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    without, wrong = look(tmp_path / "a", "proven"), look(tmp_path / "b", "proven", Guesses("Web server"))
    assert decided(without) == decided(wrong)
    line = next(line for line in story(wrong) if line.kind == "wrong" and "first suspicion" in line.text)
    assert "It was not “Web server restarted” but “Shorter check of the payment state”" in line.text and line.by == "code"


def test_the_ai_sees_no_result_of_a_test(tmp_path):
    model = Guesses("payment state")
    run = look(tmp_path, "proven", model)
    assert "replay" not in model.sent[0].lower() and str(run.replay.runs[1].metric_value) not in model.sent[0]


def test_the_investigation_does_not_wait_for_it(tmp_path):
    never = threading.Event()
    try:
        run = look(tmp_path, "proven", Guesses("payment state", wait=never))
        assert run.verdict.verdict == VerdictType.PROVEN and run.first_suspicion is None
        assert any("did not answer before the end" in line.text for line in story(run))
    finally:
        never.set()


@pytest.mark.parametrize("model", [Guesses(None), Guesses("payment state", reason="It is the root cause, 95% confidence"), Guesses("payment state", reason="x" * 400)])
def test_a_guess_that_breaks_a_rule_is_not_kept(model, tmp_path):
    run = look(tmp_path, "proven", model)
    assert run.first_suspicion is None and run.verdict.verdict == VerdictType.PROVEN


def test_with_one_change_nothing_is_asked(tmp_path):
    from faultline.first_suspicion import FirstSuspicion
    run = look(tmp_path, "proven")
    run.suspects, model, guess = run.suspects[:1], Guesses("payment"), FirstSuspicion()
    guess.start(type("Log", (), {"run": run, "trace": run.trace})(), LLMClient(model, FAKE))
    guess.take(last=True)
    assert model.sent == []
