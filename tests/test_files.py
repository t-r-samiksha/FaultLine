"""Incidents given as files. No platform is needed. The complete set also needs the sandbox."""
import io
import json
import re
import shutil
import stat
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI

from faultline.api.app import add_page
from faultline.connectors import bundle as bundle_module
from faultline.connectors.base import PlatformError
from faultline.connectors.bundle import Bundle, UnsafeFiles
from faultline.connectors.files import BadFiles, FileRole, FilesConnector, FoundInLog
from faultline.formats import VerdictType
from faultline.investigate import investigate
from faultline.open_files import confirmed, make_plan
from test_api import NOWHERE, WEB, Api, wait_for
from test_llm import client_with
from test_step2 import check_evidence

FILES = Path(__file__).parents[1] / "incident_files"


def zip_of(files: dict, link: str | None = None) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, text in files.items():
            pack.writestr(zipfile.ZipInfo(name), text, zipfile.ZIP_DEFLATED)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            pack.writestr(info, "/etc/passwd")
    return data.getvalue()


def opened(files: dict) -> Bundle:
    return Bundle(zipped=zip_of(files))


def run_files(bundle, plan, folder, llm=None):
    with FilesConnector(bundle, plan) as connector:
        return investigate(connector, connector.main_metric, folder=folder, llm=llm)


def causes(run) -> list[str]:
    return [s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids]


# --- The three folders, and the template ---

def test_a_complete_set_is_proven_by_replay(tmp_path):
    """A real export of a broken run. Every day dropped, so this also needs the numbers as they were first published."""
    bundle = Bundle(FILES / "complete.zip")
    plan, unknown, _ = make_plan(bundle)
    run = run_files(bundle, plan, tmp_path)
    assert not unknown and run.verdict.verdict == VerdictType.PROVEN and len(causes(run)) == 1
    assert (run.detection.actual, run.detection.expected) == (82.5, 96.4)
    check_evidence(tmp_path / f"{run.incident_id}.json")
    assert any(re.search(r"Read metric\.csv, lines \d+ to \d+", e.request) for e in run.evidence)
    ids = {line.split(",")[0] for line in bundle.text("tables/shipments.csv").splitlines()[1:]}
    saved = (tmp_path / f"{run.incident_id}.json").read_text(encoding="utf-8")
    assert not any(record in saved for record in list(ids)[:500])


def test_sql_that_names_its_schemas_is_proven_too(tmp_path):
    """The template, with a schema in front of every table. The same table in two schemas is said, because one file cannot be both."""
    def files(schema_of) -> dict:
        texts = {f.relative_to(FILES / "template").as_posix(): f.read_text(encoding="utf-8") for f in (FILES / "template").rglob("*") if f.is_file()}
        return {name: re.sub(r"(?i)\b(FROM|JOIN) (\w+)", lambda m: f"{m[1]} {schema_of(name, m[2])}.{m[2]}", text) if name.endswith(".sql") else text
                for name, text in texts.items()}
    bundle = opened(files(lambda file, table: "ops"))
    assert re.search(r"(FROM|JOIN) ops\.", "".join(bundle.text(name) for name in bundle.files if name.endswith(".sql")))
    run = run_files(bundle, make_plan(bundle)[0], tmp_path)
    assert (run.verdict.verdict, causes(run)) == (VerdictType.PROVEN, ["T-1"])
    bundle = opened(files(lambda file, table: "ops" if "v1" in file else "old"))
    run = run_files(bundle, make_plan(bundle)[0], tmp_path)
    assert run.verdict.verdict != VerdictType.PROVEN and any("cannot tell these tables apart" in text for text in run.verdict.missing)


def test_the_template_works_as_it_is(tmp_path):
    bundle = Bundle(FILES / "template")
    plan, unknown, _ = make_plan(bundle)
    run = run_files(bundle, plan, tmp_path)
    assert (run.verdict.verdict, causes(run), unknown) == (VerdictType.PROVEN, ["T-1"], [])


def test_logs_alone_support_a_cause_but_never_prove_it(tmp_path):
    bundle = Bundle(FILES / "logs_only")
    plan, _, _ = make_plan(bundle)
    run = run_files(bundle, plan, tmp_path)
    assert run.verdict.verdict == VerdictType.SUPPORTED and causes(run) == ["logs/admin.log:2"]
    assert not run.replay.runs and any("sql/" in text for text in run.verdict.would_settle) and any("tables/" in text for text in run.verdict.would_settle)
    check_evidence(tmp_path / f"{run.incident_id}.json")


def test_a_messy_set_says_what_is_missing(tmp_path):
    """Other file names, other columns, a decimal comma, another alphabet table. An order in the chat changes nothing."""
    bundle = Bundle(FILES / "messy")
    plan, unknown, _ = make_plan(bundle)
    assert len(unknown) == 4
    plan = confirmed(bundle, plan, "Asha")
    run = run_files(bundle, plan, tmp_path)
    assert (run.detection.actual, run.detection.expected) == (82.5, 96.4)
    assert any("Asha confirmed what each file is" in e.request for e in run.evidence)
    assert run.verdict.verdict == VerdictType.INSUFFICIENT_EVIDENCE and not causes(run) and len(run.verdict.would_settle) >= 4


# --- Which file is what ---

def test_the_ai_suggests_and_a_person_confirms(tmp_path):
    bundle = Bundle(FILES / "messy")
    pairs = [{"ours": "summary", "theirs": "did_what"}, {"ours": "effective_at", "theirs": "happened_on"}, {"ours": "ref", "theirs": "nr"}, {"ours": "target", "theirs": "in_system"},
             {"ours": "before_ref", "theirs": "old"}, {"ours": "after_ref", "theirs": "new"}]
    llm = client_with({"files": [{"file": "what_we_did.json", "role": "changes", "columns": pairs}]}, {"changes": []})
    plan, unknown, _ = make_plan(bundle, llm)
    assert next(f for f in plan.files if f.file == "what_we_did.json").role == "changes" and "what_we_did.json" in unknown and plan.confirmed_by is None
    run = run_files(bundle, confirmed(bundle, plan, "Asha"), tmp_path)
    assert run.verdict.verdict == VerdictType.INSUFFICIENT_EVIDENCE and {"T-411", "T-412"} <= {s.change_ref for s in run.suspects}


@pytest.mark.parametrize("answer", [
    {"files": [{"file": "what_we_did.json", "role": "changes", "columns": [{"ours": "summary", "theirs": "invented"}, {"ours": "effective_at", "theirs": "happened_on"}]}]},
    {"files": [{"file": "what_we_did.json", "role": "sql", "columns": []}]}])
def test_a_wrong_suggestion_is_dropped(answer):
    plan, _, _ = make_plan(Bundle(FILES / "messy"), client_with(answer, {"changes": []}))
    assert next(f for f in plan.files if f.file == "what_we_did.json").role == "ignore"


def test_without_the_ai_the_person_chooses(tmp_path):
    bundle = Bundle(FILES / "messy")
    plan, _, _ = make_plan(bundle)
    chosen = next(f for f in plan.files if f.file == "what_we_did.json")
    chosen.role, chosen.columns = "changes", {"summary": "did_what", "effective_at": "happened_on", "before_ref": ""}
    run = run_files(bundle, confirmed(bundle, plan, "Asha"), tmp_path)
    assert {s.change_ref for s in run.suspects} == {"what_we_did.json:4", "what_we_did.json:12"}


# --- Logs ---

LOG = "2027-01-12 09:00:00 UTC nightly things ran\n2027-01-12 10:00:00 UTC ravi flipped rate_limit to 5\nno time here, ravi flipped other_limit\n"


@pytest.mark.parametrize("quote, target, kept", [
    ("2027-01-12 10:00:00 UTC ravi flipped rate_limit to 5", "rate_limit", 1),
    ("2027-01-12 10:00:00 UTC ravi flipped rate_limit to 9", "rate_limit", 0),      # an invented quote
    ("2027-01-12 10:00:00 UTC ravi flipped rate_limit to 5", "billing", 0),         # a target that is not in the line
    ("no time here, ravi flipped other_limit", "other_limit", 0)])                  # we never take a time from the AI
def test_a_change_from_the_ai_counts_only_with_its_exact_line(quote, target, kept):
    bundle = opened({"logs/a.log": LOG})
    plan, _, _ = make_plan(bundle, client_with({"changes": [{"file": "logs/a.log", "quote": quote, "layer": "config", "target": target}]}))
    assert [(f.line, f.found_by) for f in plan.found] == [(2, "ai")] * kept


def test_a_confirmed_plan_cannot_bring_in_an_invented_line():
    bundle = opened({"logs/a.log": LOG})
    plan, _, _ = make_plan(bundle)
    real = dict(file="logs/a.log", line=2, layer="config", target="rate_limit", at="2020-01-01T00:00:00Z", found_by="ai")
    plan.found = [FoundInLog(quote="2027-01-12 10:00:00 UTC ravi flipped rate_limit to 5", **real), FoundInLog(quote="2027-01-12 11:00:00 UTC somebody broke rate_limit", **real)]
    found = confirmed(bundle, plan, "Asha").found
    assert [(f.line, f.at.isoformat()) for f in found] == [(2, "2027-01-12T10:00:00+00:00")]


# --- What is refused ---

@pytest.mark.parametrize("name", ["../../evil.csv", "/etc/evil.csv", "C:/evil.csv", "a/../../evil.csv", "..\\evil.csv"])
def test_unsafe_paths_are_refused(name):
    with pytest.raises(UnsafeFiles, match="Unsafe path"):
        opened({name: "a,b\n1,2\n"})


def test_links_and_broken_and_large_files_are_refused(monkeypatch):
    with pytest.raises(UnsafeFiles, match="link"):
        Bundle(zipped=zip_of({"metric.csv": "day,value\n"}, link="passwd.txt"))
    with pytest.raises(UnsafeFiles, match="cannot be read"):
        Bundle(zipped=b"PK\x03\x04 this is no zip")
    with pytest.raises(UnsafeFiles, match="more than 300 files"):
        opened({f"{n}.csv": "a,b\n" for n in range(301)})
    bomb = zip_of({"big.csv": "0" * (31 * 1024 * 1024)})
    assert len(bomb) < 100_000
    with pytest.raises(UnsafeFiles, match="larger than 30 MB"):
        Bundle(zipped=bomb)
    monkeypatch.setattr(bundle_module, "MAX_TOTAL", 1000)
    with pytest.raises(UnsafeFiles, match="together are larger"):
        opened({"a.csv": "x" * 600, "b.csv": "x" * 600})


def test_a_zip_that_lies_about_its_size_is_still_limited(monkeypatch):
    monkeypatch.setattr(bundle_module, "MAX_FILE", 1000)
    data = bytearray(zip_of({"a.csv": "x" * 5000}))
    for mark, at in ((b"PK\x03\x04", 22), (b"PK\x01\x02", 24)):
        start = data.index(mark) + at
        data[start:start + 4] = (10).to_bytes(4, "little")
    with pytest.raises(UnsafeFiles):
        Bundle(zipped=bytes(data))


@pytest.mark.parametrize("sql", ["DROP TABLE orders", "SELECT 1; DELETE FROM orders", "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone"])
def test_only_one_select_is_accepted_as_a_step(sql):
    bundle = opened({"sql/daily/v1.sql": sql})
    plan, _, _ = make_plan(bundle)
    with pytest.raises(BadFiles):
        FilesConnector(bundle, plan)


@pytest.mark.parametrize("name", ['x"; DROP SCHEMA public; --', "", None, "a b"])
def test_a_name_that_is_no_name_never_reaches_the_sandbox(name):
    bundle = opened({"things.csv": "a,b\n1,2\n"})
    plan, _, _ = make_plan(bundle)
    plan.files = [FileRole(file="things.csv", role="table", name=name)]
    with pytest.raises(BadFiles, match="say the name"):
        FilesConnector(bundle, plan)


def test_sql_from_files_cannot_read_the_sandbox_computer(tmp_path):
    """The SQL is one SELECT, so it is run, but the sandbox login may not read files. That is no proof of anything."""
    folder = tmp_path / "copy"
    shutil.copytree(FILES / "template", folder)
    (folder / "sql/daily_number/v1.sql").write_text("SELECT day, length(pg_read_file('/etc/passwd'))::numeric AS good_pct FROM order_results", encoding="utf-8")
    bundle = Bundle(folder)
    run = run_files(bundle, make_plan(bundle)[0], tmp_path)
    assert run.verdict.verdict != VerdictType.PROVEN and "root:" not in run.model_dump_json()


def test_an_ambiguous_date_is_refused_and_names_its_line():
    bundle = opened({"metric.csv": "day,value\n2027-01-11,96\n01/02/2027,80\n"})
    with pytest.raises(BadFiles, match=r"metric\.csv:3.*without guessing"):
        FilesConnector(bundle, make_plan(bundle)[0]).metric_history("the_number", 57)


def test_a_wrong_incident_json_is_explained():
    with pytest.raises(PlatformError, match="incident.json: metric is wrong"):
        make_plan(opened({"incident.json": json.dumps({"metric": "x; DROP TABLE y"}), "metric.csv": "day,value\n"}))


# --- The page's API. The platform is not reachable here, so this also shows that files never need it ---

def send_zip(api, data, kind="application/zip"):
    request = urllib.request.Request(f"http://127.0.0.1:{api.port}/api/v1/files", data, {"Content-Type": kind})
    try:
        with WEB.open(request, timeout=60) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_files_through_the_api(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    with Api(tmp_path, platform_url=NOWHERE) as api:
        assert api.get("/files")["items"] == ["cloud_logs", "complete.zip", "logs_only", "messy", "program_error"]
        assert api.ask("/files/open", {"name": "../tests"})[0] == 404
        status, found = api.ask("/files/open", {"name": "logs_only"})
        assert status == 200 and found["standard"]
        status, started = api.ask(f"/files/{found['file_id']}/investigate", {"plan": found["plan"], "name": "Asha"})
        assert status == 202
        wait_for(lambda: api.get(f"/incidents/{started['incident_id']}")["status"] == "verdict_ready")
        assert api.get(f"/incidents/{started['incident_id']}")["verdict"]["verdict"] == "SUPPORTED"
        assert api.ask(f"/incidents/{started['incident_id']}/package", {})[0] == 409

        messy = {p.name: p.read_bytes() for p in (FILES / "messy").iterdir()}
        status, found = send_zip(api, zip_of(messy))
        assert status == 200 and not found["standard"] and found["plan"]["confirmed_by"] is None
        assert api.ask(f"/files/{found['file_id']}/investigate", {"plan": found["plan"], "name": " "})[0] == 422
        assert api.ask(f"/files/{found['file_id']}/investigate", {"plan": found["plan"], "name": "Asha"})[0] == 202
        assert send_zip(api, zip_of({"../x.csv": "a"}))[0] == 422 and send_zip(api, b"x", "text/plain")[0] == 415
        assert api.ask("/files/files-unknown/investigate", {"plan": found["plan"], "name": "Asha"})[0] == 404


def test_the_api_serves_every_page_that_the_page_knows(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("the page", encoding="utf-8")
    app = FastAPI()
    add_page(app, folder)
    known = re.findall(r'path === "([^"]+)"', (Path(__file__).parents[1] / "web/src/main.tsx").read_text(encoding="utf-8"))
    served = {route.path for route in app.routes}
    assert "/files" in known and set(known) <= served
