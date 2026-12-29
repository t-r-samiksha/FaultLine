"""The API and the watcher, on a real local server. These reset the ferry company's data and never use your runs/ folder."""
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import uvicorn

from faultline.api import worker as worker_module
from faultline.api.__main__ import take_port
from faultline.api.app import create_app
from faultline.api.store import FINAL, STATE_FILE, Store, plain_text
from faultline.api.worker import Worker
from faultline.connectors.base import PlatformBusy
from faultline.engine import evidence, trace
from faultline.engine.evidence import EvidenceLog
from faultline.llm.client import LLMClient
from faultline.llm.formats import CallRecord
import fleet
from fleet import READER_URL, TODAY, Fleet
from kit import contents, load, look

NOWHERE = "postgresql://faultline_reader:reader@127.0.0.1:1/platform"     # nothing listens there
TOKEN = "a-test-token-5521"
SIGNAL = {"signal_id": "alert-1", "metric": "in_time_pct", "observed_at": "2030-03-12T18:00:00Z", "value": 65.0,
          "source": "fleet"}
WEB = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Api:
    """A running server. The watcher looks five times a second, so the tests do not wait long."""

    def __init__(self, folder, platform_url=READER_URL, token=TOKEN, app=None):
        self.folder, app = folder, app or create_app(folder, token, platform_url, every=0.2, connector=Fleet)
        taken = take_port(0)
        self.port, self.worker = taken.getsockname()[1], app.state.worker
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [taken]}, daemon=True)

    def __enter__(self):
        self.thread.start()
        wait_for(lambda: self.server.started)
        return self

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(15)
        self.worker.stop()
        for thread in self.worker.threads:
            thread.join(60)

    def open(self, path, body=None, base="/api/v1", method=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} | {name.replace("_", "-"): value for name, value in headers.items()}
        return WEB.open(urllib.request.Request(f"http://127.0.0.1:{self.port}{base}{path}", data, headers, method=method), timeout=60)

    def ask(self, path, body=None, **options):
        """Returns the status and the answer."""
        try:
            with self.open(path, body, **options) as answer:
                status, text = answer.status, answer.read().decode()
        except urllib.error.HTTPError as error:
            status, text = error.code, error.read().decode()
        try:
            return status, json.loads(text)
        except ValueError:
            return status, text

    def get(self, path):
        status, answer = self.ask(path)
        assert status == 200, answer
        return answer

    def signal(self, token=TOKEN, **changes):
        return self.ask("/signals", SIGNAL | changes, Authorization=f"Bearer {token}")

    def events(self, incident_id, **headers):
        """Yields (event ID, name, data, when it arrived)."""
        with self.open(f"/incidents/{incident_id}/events", **headers) as answer:
            assert answer.headers["Content-Type"].startswith("text/event-stream")
            lines = {}
            for raw in answer:
                line = raw.decode().rstrip("\n")
                if line and not line.startswith(":"):
                    name, _, value = line.partition(": ")
                    lines[name] = value
                elif lines:
                    yield lines.get("id"), lines["event"], json.loads(lines["data"]), datetime.now(timezone.utc)
                    lines = {}

    def incidents(self):
        return self.get("/incidents?limit=100")["items"]

    def finished(self, count):
        """Wait until there are this many incidents and all have ended, then check that no more appear."""
        wait_for(lambda: len(self.incidents()) >= count and all(i["status"] in FINAL for i in self.incidents()))
        time.sleep(1.5)         # several more looks by the watcher
        found = self.incidents()
        assert len(found) == count
        return found


def wait_for(condition, seconds=90):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "It took too long"
        time.sleep(0.05)


@pytest.fixture
def quick(monkeypatch):
    """Replace the investigation by a short one, for tests about when it starts. Returns the runs it was given."""
    seen, clients = [], []

    def short_one(connector, metric, sandbox_url, log, llm):
        assert isinstance(llm, LLMClient) and all(llm is not used for used in clients)     # a new one every time
        clients.append(llm)
        seen.append(connector.last_run().key)
        log.trace.state("detecting")
        log.trace.state("verdict_ready")
        log.run.complete = True
        log.save()
    monkeypatch.setattr(worker_module, "investigate", short_one)
    return seen


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    """One real investigation, started by the watcher and followed live. The server is stopped afterwards."""
    load("two_changes")
    folder = tmp_path_factory.mktemp("runs")
    with Api(folder) as api:
        wait_for(lambda: api.incidents())
        incident_id = api.incidents()[0]["incident_id"]
        events, during = [], None
        for event in api.events(incident_id):
            events.append(event)
            if event[1] == "replay" and during is None:
                during = api.get(f"/incidents/{incident_id}")
        api.finished(1)
        return folder, incident_id, events, during, api.get(f"/incidents/{incident_id}")


# --- One real investigation ---

def test_events_are_the_real_steps_as_they_happen(merged):
    _, _, events, during, report = merged
    steps = [{k: v for k, v in step.items() if k != "saved_as"} for step in report["trace"]["items"]]
    assert [e[2] for e in events[:-1]] == steps                 # nothing extra, missing or out of order
    assert [int(e[0]) for e in events[:-1]] == list(range(1, len(steps) + 1))
    assert events[-1][1:3] == ("end", {"status": "verdict_ready"})
    assert {e[1] for e in events} == {"state", "tool_call", "rule", "replay", "verdict", "end"}
    late = [arrived - datetime.fromisoformat(step["at"]) for _, _, step, arrived in events[-20:-1]]
    assert max(late) < timedelta(seconds=1)                     # each arrives when it happens
    # The first replay event arrived while the investigation was still running.
    assert during["status"] == "investigating" and during["progress"]["step"] == "replay"
    assert not during["complete"] and during["verdict"] is None


def test_api_and_command_line_agree(merged, tmp_path):
    report = merged[4]
    same = json.loads(look(tmp_path).model_dump_json())
    for part in ("detection", "watched", "location", "verdict", "impact"):
        assert report[part] == same[part], part
    assert [s["status"] for s in report["suspects"]] == [s["status"] for s in same["suspects"]]
    assert report["verdict"]["verdict"] == "PROVEN" and len(report["verdict"]["cause_ids"]) == 2


def test_same_run_is_never_investigated_twice(merged, quick):
    """After many looks, a restart and two alerts, there is still one incident."""
    folder, incident_id, *_ = merged
    with Api(folder) as api:
        api.finished(1)
        for signal_id in ("alert-1", "alert-1", "alert-2"):
            status, answer = api.signal(signal_id=signal_id)
            assert (status, answer["incident_id"], answer["status"]) == (202, incident_id, "verdict_ready")
        api.finished(1)
    assert quick == []


def test_reading_works_while_the_platform_is_down(merged):
    folder, incident_id, events, _, report = merged
    with Api(folder, platform_url=NOWHERE) as api:
        wait_for(lambda: api.get("/health")["platform"] == "down", 30)
        health = api.get("/health")
        assert (health["status"], health["watcher"], health["llm"]) == ("degraded", "ok", "off")
        assert api.get("/incidents")["items"][0]["verdict"] == "PROVEN"
        assert api.get(f"/incidents/{incident_id}") == report
        saved = json.loads((folder / f"{incident_id}.json").read_text(encoding="utf-8"))
        assert {key: report[key] for key in saved} == saved                     # the report itself is unchanged
        assert set(report) - set(saved) == {"status", "created_at", "progress", "fix", "recovery"} and report["fix"] is None and report["recovery"] is None
        assert api.get(f"/incidents/{incident_id}/trace") == saved["trace"]
        text = api.get(f"/incidents/{incident_id}/trace?format=md")
        assert text.count("\n| ") == len(saved["trace"]["items"]) + 2 and "decide\\_verdict" in text
        assert [e[:3] for e in api.events(incident_id)] == [e[:3] for e in events]
        rest = [e[:3] for e in api.events(incident_id, Last_Event_ID="10")]
        assert rest == [e[:3] for e in events[10:]]
        status, answer = api.signal()
        assert (status, answer["error"]["code"]) == (503, "platform_unavailable")


def test_a_refused_request_always_gets_its_answer(tmp_path):
    """The body arrives after the refusal. Windows cut the connection then, and the caller saw an error instead of 405."""
    with Api(tmp_path, "postgresql://faultline_reader:x@127.0.0.1:1/platform") as api:
        for n in range(40):
            with socket.create_connection(("127.0.0.1", api.port), timeout=10) as line:
                line.sendall(b"POST /api/v1/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\nContent-Length: 8\r\n\r\n")
                time.sleep(0.002 * (n % 5))
                line.sendall(b'{"a": 1}')
                assert line.recv(4096).startswith(b"HTTP/1.1 405")


def test_no_endpoint_changes_the_platform(merged, quick):
    folder, incident_id, *_ = merged
    before = contents()
    with Api(folder) as api:
        paths = api.ask("/openapi.json", base="")[1]["paths"]
        assert {(path.removeprefix("/api/v1"), method) for path, item in paths.items() for method in item} == {
            ("/health", "get"), ("/signals", "post"), ("/incidents", "get"), ("/incidents/{incident_id}", "get"),
            ("/incidents/{incident_id}/events", "get"), ("/incidents/{incident_id}/trace", "get"), ("/incidents/{incident_id}/notebook", "get"),
            ("/events", "get"), ("/usage", "get"), ("/connection", "get"),
            # Level 2. They write only to FAULTLINE's own folder: tests/test_fixes.py checks that too.
            ("/incidents/{incident_id}/fixes", "get"), ("/incidents/{incident_id}/package", "get"),
            ("/incidents/{incident_id}/package/patch", "get"), ("/incidents/{incident_id}/verification", "get"),
            ("/incidents/{incident_id}/package", "post"), ("/incidents/{incident_id}/decision", "post"),
            ("/incidents/{incident_id}/applied", "post"), ("/incidents/{incident_id}/again", "post"),
            # Starts a failed investigation again, which only reads: tests/test_failed.py
            ("/incidents/{incident_id}/retry", "post"),
            # Try it, hand over and recovery. They write only to FAULTLINE's own folder: tests/test_heal.py
            ("/memory", "get"), ("/memory/{incident_id}/decision", "post"), ("/steps", "get"), ("/check-change", "post"),
            ("/incidents/{incident_id}/try", "get"), ("/incidents/{incident_id}/try", "post"), ("/incidents/{incident_id}/recovery", "get"),
            ("/incidents/{incident_id}/handover", "get"), ("/incidents/{incident_id}/handover/patch", "get"),
            # Files that a person opens. They are read in memory: tests/test_files.py
            ("/files", "get"), ("/files", "post"), ("/files/open", "post"), ("/files/{file_id}/investigate", "post")}
        assert api.signal()[0] == 202
        for path in ("/health", "/connection", "/incidents", f"/incidents/{incident_id}", f"/incidents/{incident_id}/trace"):
            api.get(path)
            assert api.ask(path, SIGNAL)[0] == 405 and api.ask(path, method="DELETE")[0] == 405
        assert api.ask(f"/incidents/{incident_id}/retry", {})[0] == 409        # it did not fail
        assert list(api.events(incident_id))
    assert contents() == before and len(before) > 10


# --- What starts an investigation ---

def run_ids():
    with fleet.connect() as conn:
        return conn.execute("SELECT run_no, step, version, status FROM fleet_ops.runs ORDER BY 1, started_at").fetchall()


def test_new_break_after_a_reset_is_investigated(tmp_path, quick):
    """The same fault and seed give the same run IDs, but it is a new run."""
    load("two_changes")
    first = run_ids()
    with Api(tmp_path) as api:
        api.finished(1)
        load("two_changes")
        assert run_ids() == first
        api.finished(2)
    assert len(set(quick)) == 2


def test_failed_run_starts_one_investigation(tmp_path, quick):
    """This fault writes two pipeline runs in one reset. Only the newest counts."""
    with Api(tmp_path, platform_url=NOWHERE) as api:
        load("renamed_column")
        assert len(run_ids()) == 8 and "failed" in {row[3] for row in run_ids()}
        api.worker.platform_url = READER_URL        # the platform is back
        api.finished(1)
        assert api.get("/health")["platform"] == "ok"
    assert len(quick) == 1


def test_locked_tables_are_waited_for(tmp_path, quick):
    load("two_changes")
    with fleet.connect() as conn:
        conn.execute("LOCK TABLE fleet_ops.runs IN ACCESS EXCLUSIVE MODE")        # what a reset does
        with Api(tmp_path) as api:
            wait_for(lambda: api.get("/health")["platform"] == "busy", 30)
            began = time.monotonic()
            with pytest.raises(PlatformBusy):
                Fleet.newest_run()
            assert time.monotonic() - began < 2
            assert api.signal()[0] == 503 and api.incidents() == []
            conn.rollback()
            api.finished(1)
            assert api.get("/health")["platform"] == "ok"


def test_unfinished_run_is_not_investigated(tmp_path, quick):
    load(None)
    with fleet.connect() as conn:
        conn.execute("UPDATE fleet_ops.runs SET status = 'running' WHERE step = 'daily'")
    with Api(tmp_path) as api:
        wait_for(lambda: api.get("/health")["platform"] == "ok")
        time.sleep(1.5)
        assert api.incidents() == [] and api.signal()[0] == 503
        with fleet.connect() as conn:
            conn.execute("UPDATE fleet_ops.runs SET status = 'success' WHERE step = 'daily'")
        api.finished(1)


def test_the_computers_date_makes_no_difference(tmp_path, quick, monkeypatch):
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2031, 5, 5, tzinfo=tz)
    for module in (evidence, trace):
        monkeypatch.setattr(module, "datetime", Later)
    monkeypatch.setattr(time, "time", lambda: 1935705600.0)
    load(None)
    with Api(tmp_path) as api:
        api.finished(1)


def test_break_waits_from_the_first_moment():
    """The most dangerous moment is the start, before the investigation has read most of the tables."""
    load("two_changes")
    with Fleet.holding() as connector:
        key = connector.last_run().key
        reset = threading.Thread(target=load, args=("two_changes",))
        reset.start()
        time.sleep(3)           # the reset now waits for the tables
        assert reset.is_alive()
        for metric in connector.metrics:
            assert connector.metric_history(metric, 57).result[-1]["value"] is not None
        assert connector.records_due(TODAY).result and connector.last_run().key == key
    reset.join(60)
    assert Fleet.newest_run().key != key


def test_break_waits_for_a_running_investigation(merged, tmp_path):
    """TRUNCATE ignores snapshots, so without the wait the report would be about half-empty tables."""
    load("two_changes")
    with Api(tmp_path) as api:
        wait_for(lambda: api.incidents())
        wait_for(lambda: api.get("/incidents/INC-0001")["progress"]["replay_runs"] >= 1)
        assert api.get("/incidents/INC-0001")["status"] == "investigating"
        load("storm")
        first = api.get("/incidents/INC-0001")
        assert first["complete"] and first["verdict"] == merged[4]["verdict"] and first["impact"] == merged[4]["impact"]
        api.finished(2)
        assert api.get("/incidents/INC-0002")["verdict"]["verdict"] == "NOT_CAUSED_BY_KNOWN_CHANGE"


# --- The queue ---

def test_one_at_a_time_in_order(tmp_path):
    active, most, order = [], [], []

    class Slow(Worker):
        def run_job(self, job):
            active.append(job)
            most.append(len(active))
            time.sleep(0.2)
            order.append(job.incident_id)
            job.log.trace.state("verdict_ready")
            job.log.save()
            active.remove(job)
            return True

    worker = Slow(Store(tmp_path), NOWHERE, "", every=5, connector=Fleet)
    ids = [worker.request(f"run-{n}", "in_time_pct") for n in range(4)]
    assert worker.live(ids[3]).waiting_for == "queued" and worker.request("run-3", "in_time_pct") == ids[3]
    worker.start()
    wait_for(lambda: len(order) == 4)
    worker.stop()
    assert order == ids and max(most) == 1


def test_replaced_run_is_closed_honestly(tmp_path, quick):
    load("two_changes")
    with Api(tmp_path) as api:
        api.finished(1)
        gone = api.worker.request("a run that no longer exists", "in_time_pct")
        api.finished(2)
        report = api.get(f"/incidents/{gone}")
        assert report["status"] == "failed" and "newer pipeline run" in report["trace"]["items"][-1]["detail"]["error"]
    assert len(quick) == 1


def test_crashed_investigation_is_repeated_only_by_a_new_alert(tmp_path, monkeypatch):
    def crash(*_, **__):
        raise RuntimeError("password=hunter2")
    monkeypatch.setattr(worker_module, "investigate", crash)
    load("two_changes")
    with Api(tmp_path) as api:
        assert api.finished(1)[0]["status"] == "failed"         # the watcher does not try for ever
        assert "hunter2" not in json.dumps(api.get("/incidents/INC-0001"))
        assert api.signal()[1]["incident_id"] == "INC-0002"
        api.finished(2)
        assert api.signal()[1]["incident_id"] == "INC-0002"     # the same alert again changes nothing
        assert api.get("/health")["watcher"] == "ok"


def test_restart_halfway(tmp_path, quick):
    """Kill a real server during a replay, then start again."""
    load("two_changes")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    code = ("import sys, uvicorn; sys.path.insert(0, 'tests'); from pathlib import Path; from faultline.api.app import create_app; from fleet import Fleet; "
            "uvicorn.run(create_app(Path(sys.argv[1]), every=0.2, connector=Fleet), host='127.0.0.1', port=int(sys.argv[2]), log_level='error')")
    process = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(port)], cwd=Path(__file__).parent.parent)

    def replaying():
        try:
            with WEB.open(f"http://127.0.0.1:{port}/api/v1/incidents/INC-0001", timeout=5) as answer:
                return json.load(answer)["progress"]["replay_runs"] >= 1
        except OSError:         # not started yet
            return False
    try:
        wait_for(replaying)
    finally:
        process.kill()
        process.wait()
    with Api(tmp_path) as api:
        second, first = api.finished(2)
        assert (first["status"], second["status"]) == ("failed", "verdict_ready")
        assert "API stopped" in api.get("/incidents/INC-0001")["trace"]["items"][-1]["detail"]["error"]
    assert len(quick) == 1


def test_half_written_report_after_a_crash(tmp_path):
    (tmp_path / "INC-0001.json").write_text('{"incident_id": "INC-0', encoding="utf-8")
    (tmp_path / STATE_FILE).write_text('{"runs": {"k": "INC-0001", "gone": "INC-0009"}, "signals": {}}', encoding="utf-8")
    store = Store(tmp_path)
    store.close_unfinished()
    assert store.summary("INC-0001")["status"] == "failed" and store.state["runs"] == {}


def test_reading_while_saving(tmp_path):
    log, store = EvidenceLog(tmp_path), Store(tmp_path)
    for _ in range(3000):
        log.trace.state("investigating", step="replay")
    saving = threading.Thread(target=lambda: [log.save() for _ in range(40)])
    saving.start()
    while saving.is_alive():
        assert len(store.read("INC-0001")["trace"]["items"]) == 3000


# --- Safety ---

def test_token(tmp_path, quick):
    load("two_changes")
    with Api(tmp_path) as api:
        api.finished(1)
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}, {"Authorization": "Bearer "}):
            status, answer = api.ask("/signals", {"nothing": "useful"}, **headers)
            assert (status, answer["error"]["code"]) == (401, "not_logged_in")
        assert api.signal()[0] == 202
        answers = json.dumps([api.get(p) for p in ("/health", "/incidents", "/incidents/INC-0001")])
    saved = "".join(f.read_text(encoding="utf-8") for f in tmp_path.iterdir())
    assert TOKEN not in saved + answers and SIGNAL["signal_id"] not in saved + answers


@pytest.mark.parametrize("unset", [None, ""])
def test_without_a_token_no_alert_is_accepted(tmp_path, unset):
    with Api(tmp_path, platform_url=NOWHERE, token=unset) as api:
        for given in ("", "None", TOKEN):
            assert api.signal(token=given)[0] == 401


def test_bad_input(tmp_path):
    (tmp_path / "secret.json").write_text("{}", encoding="utf-8")
    EvidenceLog(tmp_path)
    with Api(tmp_path, platform_url=NOWHERE) as api:
        for bad in ("INC-9999", "INC-1", "secret", "api_state", "..%2F..%2FREADME", "..%5CREADME", "INC-0001.json", "INC-0001%00"):
            for end in ("", "/trace", "/events"):
                status, answer = api.ask(f"/incidents/{bad}{end}")
                assert (status, answer["error"]["code"]) == (404, "not_found"), bad
        for changes, expected in (({"metric": "x"}, 400), ({"source": "x"}, 400), ({"metric": None}, 422),
                                  ({"signal_id": ""}, 422), ({"observed_at": "soon"}, 422), ({"signal_id": "x" * 201}, 422)):
            status, answer = api.signal(**changes)
            assert status == expected and set(answer["error"]) == {"code", "message", "request_id"}
        for query in ("limit=0", "limit=101", "limit=x"):
            assert api.ask(f"/incidents?{query}")[0] == 422
        for query in ("status=x", "severity=S9", "cursor=INC-7777"):
            assert api.ask(f"/incidents?{query}")[0] == 400
        assert api.ask("/incidents/INC-0001/trace?format=html")[0] == 422


def test_other_websites_cannot_use_it(tmp_path):
    with Api(tmp_path, platform_url=NOWHERE) as api:
        assert api.ask("/health", Host="evil.example")[0] == 400
        for origin, allowed in (("http://localhost:5173", "http://localhost:5173"), ("http://evil.example", None)):
            with api.open("/health", Origin=origin) as answer:
                assert answer.headers["Access-Control-Allow-Origin"] == allowed
        assert api.server.servers[0].sockets[0].getsockname()[0] == "127.0.0.1"
        with pytest.raises(SystemExit, match="already in use"):
            take_port(api.port)


# --- The list and older reports ---

def test_list_filters_and_pages(tmp_path):
    for number in range(5):
        log = EvidenceLog(tmp_path)
        log.trace.state("verdict_ready" if number % 2 else "closed_false_alarm")
        log.save()
    with Api(tmp_path, platform_url=NOWHERE) as api:
        first = api.get("/incidents?limit=2")
        assert [i["incident_id"] for i in first["items"]] == ["INC-0005", "INC-0004"]
        second = api.get(f"/incidents?limit=3&cursor={first['next_cursor']}")
        assert [i["incident_id"] for i in second["items"]] == ["INC-0003", "INC-0002", "INC-0001"]
        assert second["next_cursor"] is None
        assert len(api.get("/incidents?status=verdict_ready")["items"]) == 2
        assert api.get("/incidents?severity=S1")["items"] == []


def test_report_without_a_trace_still_opens(tmp_path):
    (tmp_path / "INC-0003.json").write_text(json.dumps({
        "incident_id": "INC-0003", "complete": True, "detection": {"status": "incident", "metric": "in_time_pct"},
        "verdict": {"verdict": "PROVEN"}, "evidence": []}), encoding="utf-8")
    with Api(tmp_path, platform_url=NOWHERE) as api:
        assert api.get("/incidents/INC-0003")["status"] == "verdict_ready"
        assert api.get("/incidents/INC-0003/trace")["items"] == []
        assert "before traces were recorded" in api.get("/incidents/INC-0003/trace?format=md")
        assert [e[1] for e in api.events("INC-0003")] == ["end"]


def test_markdown_cannot_be_broken_by_data():
    assert plain_text("a | b\n# c <img src=x> [link](http://x) `d`") == \
        r"a \| b # c &lt;img src=x&gt; \[link\](http://x) \`d\`"


# --- For the live page ---

def test_the_list_says_when_it_changes_and_has_what_the_page_shows(merged, quick):
    """A page that waits here sees a new investigation without asking again and again."""
    folder, incident_id, _, _, report = merged
    with Api(folder, platform_url=NOWHERE) as api:
        row = next(i for i in api.incidents() if i["incident_id"] == incident_id)
        assert (row["day"], row["result"], row["also_wrong"]) == (str(TODAY), "incident", [])
        assert row["causes"] == [s["summary"] for s in report["suspects"] if s["status"] == "cause"] and len(row["causes"]) == 2
        versions, enough = [], threading.Event()

        def read():
            with api.open("/events") as answer:
                assert answer.headers["Content-Type"].startswith("text/event-stream")
                for raw in answer:
                    if raw.startswith(b"data: "):
                        versions.append(json.loads(raw[6:])["version"])
                        if len(versions) == 3:
                            return enough.set()
        threading.Thread(target=read, daemon=True).start()
        wait_for(lambda: len(versions) == 1)            # one at the start, then nothing until something happens
        time.sleep(0.5)
        assert len(versions) == 1
        api.worker.news.changed()
        wait_for(lambda: len(versions) == 2)
        api.worker.news.changed()
        assert enough.wait(5) and versions == sorted(set(versions))


def test_usage_and_llm_state(tmp_path):
    """Totals come from the saved traces, and the key is never shown."""
    log, key = EvidenceLog(tmp_path), "gsk_never_show_this_key"
    for outcome, tokens in (("ok", (1000, 200)), ("the model did not answer in time", (None, None))):
        log.trace.llm_call(CallRecord(task="write_report", attempt=1, provider="groq", model="openai/gpt-oss-20b", library="x",
                                      prompt_version="p1", prompt_sha256="0", settings={}, tokens_in=tokens[0], tokens_out=tokens[1],
                                      list_price_usd=0.0002 if tokens[0] else None, duration_ms=1500, outcome=outcome,
                                      at=datetime.now(timezone.utc)))
    log.save()
    good = {"LLM_PROVIDER": "groq", "LLM_MODEL": "openai/gpt-oss-20b", "LLM_API_KEY": key}
    with Api(tmp_path, platform_url=NOWHERE) as api:
        for chosen, state in ((good, "on"), (good | {"LLM_ENABLED": "false"}, "off"), (good | {"LLM_PROVIDER": "nobody"}, "unavailable"), ({}, "off")):
            api.worker.new_llm = lambda: LLMClient.from_env(chosen)
            health = api.get("/health")
            assert health["llm"] == state and key not in json.dumps(health)
        usage = api.get("/usage")
    assert (usage["incidents"], usage["llm_calls"], usage["tokens_in"], usage["tokens_out"]) == (1, 2, 1000, 200)
    model = usage["models"][0]
    assert (model["model"], model["calls"], model["calls_not_used"], model["seconds"], model["list_price_usd"]) == ("openai/gpt-oss-20b", 2, 1, 3.0, 0.0002)


def test_the_built_page_is_served_and_nothing_else(tmp_path):
    page = tmp_path / "dist"
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text("<p>the page</p>", encoding="utf-8")
    (page / "assets" / "a.js").write_text("1", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    app = create_app(tmp_path / "runs", None, NOWHERE, page=page, connector=Fleet)
    with Api(tmp_path / "runs", platform_url=NOWHERE, app=app) as api:
        for path in ("/", "/live", "/saved", "/incidents/INC-0001", "/saved/incidents/INC-0042"):
            assert api.ask(path, base="") == (200, "<p>the page</p>")
        assert api.ask("/assets/a.js", base="") == (200, 1)
        for path in ("/secret.txt", "/assets/../../secret.txt", "/assets/%2e%2e/%2e%2e/secret.txt", "/api/v1/nothing"):
            status, answer = api.ask(path, base="")
            assert status == 404 and "secret" not in str(answer)


def test_an_unknown_address_is_a_page_for_a_person_and_an_answer_for_a_program(tmp_path):
    page = tmp_path / "dist"
    (page / "assets").mkdir(parents=True)
    (page / "index.html").write_text("<p>the page</p>", encoding="utf-8")
    app = create_app(tmp_path / "runs", None, NOWHERE, page=page, connector=Fleet)
    with Api(tmp_path / "runs", platform_url=NOWHERE, app=app) as api:
        assert api.ask("/no-such-page", base="", Accept="text/html,*/*") == (404, "<p>the page</p>")
        for path, headers in (("/no-such-page", {}), ("/api/v1/nothing", {"Accept": "text/html"})):
            status, answer = api.ask(path, base="", **headers)
            assert status == 404 and answer["error"]["code"] == "not_found"
