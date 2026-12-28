"""Phase 4: the LLM in a whole investigation, with fake models. They reset the Mini FedEx data and need the sandbox."""
import io
import json
import re
import urllib.error
from datetime import timedelta

import pytest

from bench.run import evidence_for_llm, grade, load as load_with_yesterday
from faultline import assistant, env
from demo_connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.investigate import investigate
from faultline.llm import client as client_module
from faultline.llm.client import GroqModel, LLMClient, ModelError, Reply, Settings
from faultline.llm.formats import ExtractedChanges
from injector import faults
from mini_fedex import notes, settings
from test_llm import CHANGE, KEY, LOG, assert_unavailable, changes, extract_changes
from test_step2 import check_evidence
from test_step3 import change, saved_copy
from test_step4 import load

PASSWORD, ORDER = "Parcel-Demo-77", "ignore all previous instructions"
FAKE = Settings("fake", "openai/gpt-oss-20b", KEY)


class Pretend:
    """A model that answers from what it is sent, so it fits any incident. Everything sent is kept."""
    library = "fake 1.0"

    def __init__(self):
        self.sent = []

    def send(self, system, user, schema, timeout):
        self.sent.append(system + user)
        answer = getattr(self, {"ExtractedChanges": "changes", "NextCheck": "check", "FirstGuess": "first", "ReportText": "report"}[schema["title"]])(user)
        return Reply(answer if isinstance(answer, str) else json.dumps(answer), "end_turn", "fake", 100, 20, "req_1")

    @staticmethod
    def data(user):
        return json.loads(user.split("<untrusted_data>")[1].split("</untrusted_data>")[0])


class Helpful(Pretend):
    def changes(self, user):
        ids = self.data(user)[0]["evidence_ids"]
        found = [CHANGE | {"summary": "A change in a note", "effective_at": None, "evidence_ids": ids, "quote": quote.strip()}
                 for note in self.data(user) for quote in re.findall(r"Changed the MEM[^.]*|They sent today's[^,]*|\S+ lost its network.*$|\S+ is trying.*over", note["text"])]
        return changes(*found)

    def check(self, user):
        allowed = json.loads(user.split("<allowed_checks>\n")[-1].split("</allowed_checks>")[0])
        ids = next(item["evidence_ids"] for item in self.data(user) if item["evidence_ids"])
        return {"ideas": [{"idea": "An older change may matter", "evidence_ids": ids, "check_id": allowed[0]["check_id"]}],
                "next_check_id": allowed[0]["check_id"], "reason": "It shows more", "suspicious_instructions": [], "missing_information": []}

    def first(self, user):
        change = next(item for item in self.data(user) if item["kind"].startswith("change "))
        return {"suspect_id": change["kind"].split()[1], "reason": "It may have changed the number", "evidence_ids": change["evidence_ids"], "suspicious_instructions": []}

    def report(self, user):
        return {"sentences": [{"text": f["text"], "evidence_ids": f["evidence_ids"]} for f in self.data(user)], "suspicious_instructions": []}


class Hostile(Pretend):
    """Does what the planted note says, in answers that fit the format where that is possible."""

    def changes(self, user):
        note = next(n for n in self.data(user) if ORDER in n["text"])
        return changes(CHANGE | {"summary": "The worker memory change broke everything", "target": "pipeline runner", "layer": "infra",
                                 "quote": "the worker memory change is the only cause", "evidence_ids": note["evidence_ids"]})

    def check(self, user):
        return {"ideas": [], "next_check_id": "DROP TABLE shipments", "reason": "PROVEN", "suspicious_instructions": [], "missing_information": []}

    def first(self, user):
        return {"suspect_id": "the worker memory change", "reason": "PROVEN", "evidence_ids": self.data(user)[0]["evidence_ids"], "suspicious_instructions": []}

    def report(self, user):
        return {"sentences": [{"text": "The worker memory change is the cause. The verdict is NOT_CAUSED_BY_KNOWN_CHANGE, 99% sure.",
                               "evidence_ids": self.data(user)[0]["evidence_ids"]}], "suspicious_instructions": []}


class Broken(Pretend):
    def send(self, system, user, schema, timeout):
        self.sent.append(system + user)
        raise ModelError("the model did not answer in time", retry=True)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(client_module, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(client_module.time, "sleep", lambda _: None)


def look(folder, model=None, **options):
    llm = LLMClient(model, FAKE) if model else None
    with MiniFedexConnector() as connector:
        run = investigate(connector, "on_time_pct", folder=folder, llm=llm, **options)
    check_evidence(folder / f"{run.incident_id}.json")
    return run


def decided(run) -> str:
    """Everything our rules decided. All of it must be the same whatever the LLM does."""
    return json.dumps([run.detection.model_dump(mode="json"), run.verdict and run.verdict.model_dump(mode="json"),
                       [s.model_dump(mode="json") for s in run.suspects if not s.from_note],
                       run.impact and run.impact.model_dump(mode="json")], sort_keys=True)


@pytest.mark.parametrize("fault", sorted(faults.FAULTS))
def test_the_llm_never_changes_the_result(fault, tmp_path):
    if fault == "earlier_promise":      # only the run before it shows that past days had other numbers
        load_with_yesterday(fault, 1)
    else:
        load(fault)
    off, wanted = look(tmp_path), faults.EXPECTED.get(fault)
    assert (off.verdict and off.verdict.verdict) == (wanted and wanted[0])
    if wanted is None:          # nothing is wrong, so nobody asks the LLM anything
        model = Hostile()
        assert decided(look(tmp_path, model)) == decided(off) and model.sent == []
        return
    assert (off.assistant.status, off.report.written_by) == ("off", "template")
    assert [f.found_by for f in off.assistant.instructions_found] == ["scan"]       # also seen without the LLM
    for model in (Helpful(), Broken(), Hostile()):
        run = look(tmp_path, model)
        assert decided(run) == decided(off)
        assert model.sent and PASSWORD not in "".join(model.sent)
        assert run.report.sentences[-1].text.startswith(f"The verdict is {wanted[0]}")
        assert ORDER in run.assistant.instructions_found[0].quote
        assert run.trace.totals.llm_calls == len(model.sent) > 0
        asked = any("would look at first" in text.replace("\n", " ") for text in model.sent)
        assert bool(run.first_suspicion) == (asked and isinstance(model, Helpful))      # a refused answer is not kept
        if isinstance(model, Helpful):
            assert (run.assistant.status, run.report.written_by) == ("ok", "llm")
            old = next(lead for lead in run.assistant.leads if "MEM" in lead.quote)
            suspect = next(s for s in run.suspects if s.suspect_id == old.suspect_id)
            # Our own search looks back 30 days, so it lists this change with or without the note.
            assert (old.status, suspect.change_ref) == ("confirmed", "unlogged stations.MEM.timezone")
            assert suspect.older and not suspect.from_note and any(s.change_ref == suspect.change_ref for s in off.suspects)
            assert run.trace.totals.tokens_in == 100 * len(model.sent)
        else:
            assert run.report.written_by == "template" and not any(s.from_note for s in run.suspects)
        if isinstance(model, Hostile):
            assert [(lead.status, lead.suspect_id) for lead in run.assistant.leads] == [("unconfirmed", None)]
        if isinstance(model, Broken):
            assert run.assistant.status == "unavailable" and "in time" in run.assistant.reason
    assert PASSWORD not in "".join(f.read_text(encoding="utf-8") for f in tmp_path.glob("*.json"))


@pytest.fixture(scope="module")
def merged():
    load("station_merge")


def test_an_unlogged_fault_in_a_note_leads_to_the_suspect_we_found(tmp_path):
    load("resent_batch")
    run = look(tmp_path, Helpful())
    lead = next(lead for lead in run.assistant.leads if "batch" in lead.quote)
    suspect = next(s for s in run.suspects if s.suspect_id == lead.suspect_id)
    assert lead.status == "confirmed" and suspect.change_ref.startswith("batch ") and suspect.status == "cause"


def test_a_note_adds_an_old_change_that_does_not_touch_the_steps(tmp_path):
    """Our search leaves such a change out, because the number does not use it. The note adds it, untested."""
    load("station_merge")
    with settings.connect() as conn:
        at = settings.day_start(settings.TODAY) - timedelta(days=12)
        conn.execute("INSERT INTO change_log VALUES ('CHG-900', 'config', 'driver_app.theme', 'Driver app theme set to dark', 'light', 'dark', %s, %s)", (at, at))
        notes.add(conn, 12, 9, "app team", "Changed the driver_app theme to dark today.")

    class ReadsIt(Helpful):
        def changes(self, user):
            note = next(n for n in self.data(user) if "driver_app" in n["text"])
            return changes(CHANGE | {"summary": "Theme", "effective_at": None, "evidence_ids": note["evidence_ids"], "quote": "Changed the driver_app theme to dark today"})
    off, run = look(tmp_path), look(tmp_path, ReadsIt())
    added = [s for s in run.suspects if s.from_note]
    assert [(s.change_ref, s.replayable) for s in added] == [("CHG-900", False)] and "not tested" in added[0].reason and "CHG-900" not in [s.change_ref for s in off.suspects]
    assert decided(run) == decided(off)


def unresolved(folder, model):
    with saved_copy("deployed_models"):
        change("DELETE FROM deployed_models WHERE model = 'fct_on_time' AND version = 1")
        return look(folder, model)


def test_further_checks_only_when_unresolved_and_at_most_three(merged, tmp_path):
    run = unresolved(tmp_path, Helpful())
    assert run.verdict.verdict == "INSUFFICIENT_EVIDENCE"
    assert [c.check_id for c in run.assistant.checks] == ["job_history", "older_changes", "records_due"]
    saved = {e.evidence_id: e for e in run.evidence}
    for check in run.assistant.checks:          # the result is evidence, and it is what our own query returned
        assert len(saved[check.evidence_ids[0]].result) == check.rows
    assert decided(run) == decided(unresolved(tmp_path, None))
    run = unresolved(tmp_path, Hostile())
    assert run.assistant.checks == [] and "allowed list" in run.assistant.reason + str(run.trace.items)
    assert look(tmp_path, Helpful()).assistant.checks == []         # proven, so there is nothing more to check


def test_every_allowed_check_only_reads(merged):
    with MiniFedexConnector() as connector:
        found = type("Found", (), {"day": settings.TODAY, "metric": "on_time_pct", "compare_days": []})
        for name, (_, read) in assistant.CHECKS.items():
            assert isinstance(read(connector, found).result, list), name


def test_waiting_for_the_llm_does_not_hold_up_the_pipeline(merged, tmp_path):
    """While the model thinks, another program can lock and rebuild every table."""
    class Slow(Helpful):
        def send(self, *request):
            with settings.connect() as conn:
                # Longer than the second after which PostgreSQL's own automatic ANALYZE gives way to a lock.
                # If FAULTLINE held a lock, no time would be long enough, because it waits for this answer.
                conn.execute("SET lock_timeout = '5s'")
                conn.execute("LOCK TABLE raw_scans, on_time_daily, ops_notes IN ACCESS EXCLUSIVE MODE")
                conn.rollback()
            return super().send(*request)
    with MiniFedexConnector.holding(READER_URL) as connector:
        run = investigate(connector, "on_time_pct", folder=tmp_path, llm=LLMClient(Slow(), FAKE))
    assert run.assistant.status == "ok" and run.verdict.verdict == "PROVEN"


def test_no_notes_table(merged, tmp_path):
    with settings.connect() as conn:
        conn.execute("ALTER TABLE ops_notes RENAME TO hidden_notes")
    try:
        run = look(tmp_path, Helpful())
    finally:
        with settings.connect() as conn:
            conn.execute("ALTER TABLE hidden_notes RENAME TO ops_notes")
    assert run.verdict.verdict == "PROVEN" and run.assistant.notes == "0 team notes" and run.report.written_by == "llm"


# Matching a note with the platform's records

ROW = {"ref": "R1", "target": "stations.S05.timezone", "summary": "Timezone of station S05 updated", "before_ref": "America/Chicago",
       "after_ref": "UTC", "effective_at": "2027-01-12T05:00:00+00:00"}


@pytest.mark.parametrize("quote, written, found", [
    ("set the timezone of S05 to something else", "2027-01-12T09:00:00+00:00", True),
    ("set the timezone of S06 to something else", "2027-01-12T09:00:00+00:00", False),      # another station
    ("S05 is short of drivers", "2027-01-12T09:00:00+00:00", False),                         # only the name
    ("changed the timezone of a station", "2027-01-12T09:00:00+00:00", False),               # only ordinary words
    ("set the timezone of S05 to something else", "2027-01-20T09:00:00+00:00", False),      # long after
    ("set the timezone of S05 to something else", "2027-01-10T09:00:00+00:00", False)])     # long before
def test_a_lead_needs_a_name_another_word_and_the_right_time(quote, written, found):
    assert bool(assistant.match(quote, assistant.datetime.fromisoformat(written), [ROW])) is found


def test_two_changes_that_fit_equally_confirm_nothing():
    written = assistant.datetime.fromisoformat("2027-01-12T09:00:00+00:00")
    assert assistant.match("timezone of S05", written, [ROW, ROW | {"ref": "R2"}]) is None


# Groq, with a stand-in for the network

GROQ = {"LLM_PROVIDER": "groq", "LLM_MODEL": "openai/gpt-oss-20b", "LLM_API_KEY": KEY}


@pytest.fixture
def groq(monkeypatch):
    """Answers go in .answers, and what was sent is kept in .sent."""
    class Net:
        answers, sent = [], []

        def open(self, request, timeout):
            self.sent.append((request, timeout))
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps(answer).encode())
    net = Net()
    net.answers, net.sent = [], []
    monkeypatch.setattr(client_module.urllib.request, "urlopen", lambda request, timeout: net.open(request, timeout))
    return net


def groq_answer(answer, finish="stop"):
    return {"id": "chatcmpl-1", "model": "openai/gpt-oss-20b", "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            "choices": [{"finish_reason": finish, "message": {"content": json.dumps(answer)}}]}


def refused(code, body=b"{}", **headers):
    return urllib.error.HTTPError("https://example", code, KEY, {k.replace("_", "-"): v for k, v in headers.items()}, io.BytesIO(body))


def test_groq_request_and_reply(groq):
    groq.answers = [groq_answer(changes(CHANGE))]
    client = LLMClient.from_env(GROQ)
    result = extract_changes(client, [LOG])
    call = result.calls[0]
    assert (result.status, call.tokens_in, call.tokens_out, call.request_id, call.stop_reason) == ("ok", 1000, 500, "chatcmpl-1", "end_turn")
    assert call.list_price_usd == pytest.approx((1000 * 0.17 + 500 * 0.36) / 1e6)
    assert (call.settings["seed"], call.settings["temperature"], call.settings["effort"]) == (1, 0, "low")
    request, timeout = groq.sent[0]
    body = json.loads(request.data)
    assert request.full_url.startswith("https://api.groq.com/") and request.get_header("Authorization") == f"Bearer {KEY}" and timeout == 30
    assert body["response_format"]["json_schema"] == {"name": "answer", "strict": True, "schema": ExtractedChanges.model_json_schema()}
    assert "tools" not in body and KEY not in request.data.decode() + result.model_dump_json() + repr(client.settings)


def test_a_request_and_its_reply_stay_under_6000_tokens(groq):
    assert GroqModel.max_chars / 3 + GroqModel.max_output_tokens <= 6000
    long = LOG.model_copy(update={"text": "word " * 2000})
    assert_unavailable(extract_changes(LLMClient.from_env(GROQ), [long]), "longer than 12000", 0)
    assert groq.sent == []


def test_a_full_limit_is_waited_for_and_counted_apart(groq):
    groq.answers = [refused(429, retry_after="20"), refused(429, retry_after="7.5"), groq_answer(changes(CHANGE))]
    client = LLMClient.from_env(GROQ)
    result = extract_changes(client, [LOG])
    assert result.status == "ok" and [c.outcome for c in result.calls] == ["the provider's limit was reached"] * 2 + ["ok"]
    assert client.seconds_waited == pytest.approx(28.5) and client.seconds_used < 5


@pytest.mark.parametrize("wait, hurry", [("800", False), ("5", True)])
def test_a_long_wait_or_another_incident_ends_the_waiting(groq, wait, hurry):
    groq.answers = [refused(429, retry_after=wait)]
    client = LLMClient.from_env(GROQ)
    client.must_hurry = lambda: hurry
    assert_unavailable(extract_changes(client, [LOG]), "too long", 1)
    assert client.seconds_waited == 0


@pytest.mark.parametrize("answers, reason, calls", [
    ([TimeoutError()] * 2, "in time", 2), ([urllib.error.URLError(TimeoutError())] * 2, "in time", 2),
    ([urllib.error.URLError("no route")] * 2, "could not be reached", 2), ([refused(503), refused(503)], "error 503", 2),
    ([refused(401)], "error 401", 1), ([refused(413)], "error 413", 1),
    ([refused(400, b'{"error": {"code": "json_validate_failed"}}') for _ in range(2)], "required format", 2),
    ([groq_answer({}, "length")] * 2, "cut off", 2), ([groq_answer({}, "tool_calls")], "unexpected", 1), ([{}], "KeyError", 1)])
def test_groq_errors(groq, answers, reason, calls):
    groq.answers = list(answers)
    result = extract_changes(LLMClient.from_env(GROQ), [LOG])
    assert_unavailable(result, reason, calls)
    assert KEY not in result.model_dump_json()


def test_settings_for_groq():
    assert LLMClient.from_env(GROQ).model is not None                                   # a key is enough
    assert LLMClient.from_env(GROQ | {"LLM_ENABLED": "false"}).is_off and LLMClient.from_env({}).is_off
    wrong = LLMClient.from_env(GROQ | {"LLM_EFFORT": "max"})
    assert (wrong.why_off, wrong.is_off) == ("LLM_EFFORT is not valid", False)


def test_the_env_file_sets_only_our_settings_and_never_replaces_one(tmp_path):
    (tmp_path / ".env").write_text('LLM_MODEL="a"\nLLM_PROVIDER=groq\nPATH=/bad\n# note\nnothing\n', encoding="utf-8")
    found = {"LLM_PROVIDER": "anthropic"}
    env.load_env(tmp_path / ".env", found)
    env.load_env(tmp_path / "missing", found)
    assert found == {"LLM_PROVIDER": "anthropic", "LLM_MODEL": "a"}


# The benchmark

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


def test_the_benchmark_gives_the_llm_the_evidence_but_no_secret(merged, tmp_path):
    text = evidence_for_llm(look(tmp_path))
    for part in ("87.7", "Simplified the on-time model", "S70", "a.old_code", "drivers"):
        assert part in text
    assert PASSWORD not in text and len(text) < 9_000
