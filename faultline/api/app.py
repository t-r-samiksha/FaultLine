"""The local API. It reads reports, streams progress and accepts alerts. Nothing here can change the platform."""
import asyncio
import hmac
import json
import re
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from faultline.again import CannotLookAgain, prepare as prepare_again
from faultline.api.files import add_files
from faultline.api.heal import add_heal
from faultline.api.memory import add_memory
from faultline.api.store import FINAL, STATES, Store, progress_of, status_of, steps_of, trace_markdown, usage_of, why_failed
from faultline.api.worker import Live, Worker
from faultline.connect import Connection, check_connection
from faultline.connectors.base import PlatformError, PlatformUnavailable
from faultline.engine.timeline import of_package
from faultline.formats import Investigation, Trace
from faultline.fixes import CannotFix, Decision, Package, Packages, as_markdown, check_recovery, new_round_since, propose
from faultline.investigate import RUNS
from faultline.llm.client import LLMClient
from faultline.notebook import notebook
from faultline.security.masking import mask
from faultline.sandbox import SANDBOX_URL, SandboxError

BASE = "/api/v1"
PAGE = Path(__file__).parents[1] / "page"        # the built page. `npm --prefix web run build:package` makes it
WEB_PAGE = ["http://localhost:5173", "http://127.0.0.1:5173"]       # the only pages that may read this from a browser
KEEP_ALIVE = 15     # seconds. An empty comment, so a closed connection is noticed
EVENT_NAMES = {"replay_run": "replay", "decide_verdict": "verdict"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


class Signal(BaseModel):
    """An alert. FAULTLINE measures the number itself, so the value and time are never trusted."""
    signal_id: str = Field(min_length=1, max_length=200)
    metric: str = Field(max_length=100)
    observed_at: datetime
    value: float | None = None
    source: str = Field(max_length=100)


class Choice(BaseModel):
    """What the engineer decides. The version and the hash say exactly which patch they have read."""
    decision: Literal["approve", "reject", "send_back"]
    name: str = Field(min_length=1, max_length=100)     # who decides. Saved, and not verified
    package_version: int
    patch_sha256: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=2000)


class Note(BaseModel):
    """What an engineer knows about an incident. It only chooses which recorded changes are tested."""
    note: str = Field(min_length=1, max_length=2000)
    name: str = Field(min_length=1, max_length=100)


def create_app(folder: Path = RUNS, token: str | None = None, platform_url: str | None = None,
               sandbox_url: str = SANDBOX_URL, every: float = 3, new_llm=LLMClient.off, page: Path | None = None,
               *, connector: type) -> FastAPI:
    """connector is the class of the platform to watch. Without a platform_url it uses its own."""
    store, platform_url = Store(folder), platform_url or connector.default_url
    worker = Worker(store, platform_url, sandbox_url, every, new_llm, connector=connector)

    @asynccontextmanager
    async def lifespan(_):
        worker.start()
        yield
        worker.stop()
        desk.close()

    app = FastAPI(title="FAULTLINE", lifespan=lifespan)
    app.state.worker = worker
    app.add_middleware(CORSMiddleware, allow_origins=WEB_PAGE, allow_methods=["GET"], allow_headers=["Last-Event-ID"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    add_error_answers(app)
    api = APIRouter(prefix=BASE)

    packages, checking = Packages(folder), threading.Lock()      # one check at a time

    def find(incident_id: str) -> dict:
        report = store.read(incident_id)
        if report is None:
            raise ApiError(404, "not_found", "No such incident")
        return report

    @api.get("/health")
    def health() -> dict:
        sandbox, queued = sandbox_state(sandbox_url), [job.incident_id for job in list(worker.jobs)]
        good = worker.platform == sandbox == "ok"
        return {"status": "ok" if good else "degraded", "platform": worker.platform, "platform_name": connector.name, "platform_access": "read_only",
                "missing_run": worker.missing_run, "sandbox": sandbox, "watcher": "ok" if worker.threads[1].is_alive() else "down", "storage": "files",
                "llm": llm_state(worker.new_llm(), store), "investigating": queued[0] if queued else None, "queued": max(len(queued) - 1, 0)}

    @api.get("/connection")
    def connection() -> Connection:
        """Asks the platform and the sandbox now. Nothing is saved, and no login or address is shown."""
        with checking:
            return check_connection(connector, platform_url, sandbox_url)

    @api.get("/usage")
    def usage() -> dict:
        """What every saved investigation used, added up."""
        return usage_of([store.read(incident_id) for incident_id in store.ids()])

    def check_token(authorization: str = Header("")) -> None:
        """compare_digest takes the same time for every wrong token, so it gives no hints."""
        if not token or not hmac.compare_digest(authorization.encode("utf-8"), f"Bearer {token}".encode("utf-8")):
            raise ApiError(401, "not_logged_in", "A valid token is needed to send an alert")

    @api.post("/signals", status_code=202, dependencies=[Depends(check_token)])
    def signals(signal: Signal) -> dict:
        if signal.source != connector.name:
            raise ApiError(400, "bad_request", "Unknown source")
        if signal.metric not in connector.metrics:
            raise ApiError(400, "bad_request", "Unknown metric")
        try:
            run = connector.newest_run(platform_url)
        except PlatformUnavailable:
            run = None
        if run is None or not run.finished:
            raise ApiError(503, "platform_unavailable", "The platform cannot be read right now. Try again")
        incident_id = worker.request(run.key, signal.metric, signal.signal_id)
        return {"incident_id": incident_id, "status": status_of(find(incident_id)), "url": f"{BASE}/incidents/{incident_id}"}

    @api.get("/incidents")
    def incidents(status: str | None = None, severity: str | None = None, limit: int = Query(20, ge=1, le=100),
                  cursor: str | None = None) -> dict:
        if (status and status not in STATES) or (severity and severity not in ("S1", "S2", "S3")):
            raise ApiError(400, "bad_request", "Unknown filter")
        ids = store.ids()
        if cursor:
            if cursor not in ids:
                raise ApiError(400, "bad_request", "Unknown cursor")
            ids = ids[ids.index(cursor) + 1:]
        items = []
        for incident_id in ids:
            line = store.summary(incident_id)
            if line and status in (None, line["status"]) and severity in (None, line["severity"]):
                if len(items) == limit:         # one more exists, so there is a next page
                    return {"items": items, "next_cursor": items[-1]["incident_id"]}
                items.append(line | {"fix": packages.status(line["incident_id"]), "recovery": (state := states.read(line["incident_id"])) and state.result})
        return {"items": items, "next_cursor": None}

    @api.get("/events")
    def list_events() -> StreamingResponse:
        """Says that the list of incidents changed. Read the list again to see how."""
        return StreamingResponse(news_stream(worker.news), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    @api.get("/incidents/{incident_id}")
    def incident(incident_id: str) -> dict:
        live = worker.live(incident_id)     # asked first, so a run that ends now is read from its finished file
        report = find(incident_id)
        steps = live.read()[0] if live else steps_of(report)
        progress = progress_of(steps)
        if live and not steps:
            progress["step"] = live.waiting_for
        status = status_of({"trace": {"items": steps}})
        if live is None or status in FINAL:         # it has only ended when the file says so
            status = status_of(report)
        if incident_id in worker.again_problem:
            progress["again_problem"] = worker.again_problem[incident_id]
        package = packages.read(incident_id)
        decided = [event.model_dump(mode="json") for event in of_package(package)] if package else []
        return report | {"timeline": (report.get("timeline") or []) + decided, "status": status, "created_at": store.created_at(report), "progress": progress, "fix": package and package.status, "recovery": states.read(incident_id)} | (
            {"failed_because": why} if (why := why_failed(report)) else {})

    @api.get("/incidents/{incident_id}/trace")
    def trace(incident_id: str, format: Literal["json", "md"] = "json"):
        report = find(incident_id)
        if format == "md":
            return PlainTextResponse(trace_markdown(report), media_type="text/markdown",
                                     headers={"X-Content-Type-Options": "nosniff"})
        return report.get("trace") or Trace().model_dump()

    @api.get("/incidents/{incident_id}/notebook")
    def read_notebook(incident_id: str) -> dict:
        """The investigation in simple sentences, also while it runs. Every line names the step of the trace that it comes from."""
        live = worker.live(incident_id)
        report = find(incident_id)
        return {"incident_id": incident_id, "lines": notebook(report, live.read()[0] if live else steps_of(report))}

    @api.get("/incidents/{incident_id}/events")
    def events(incident_id: str, last_event_id: str | None = Header(None)) -> StreamingResponse:
        live = worker.live(incident_id)
        report = find(incident_id)
        after = int(last_event_id) if re.fullmatch("[0-9]{1,9}", last_event_id or "") else 0
        if live is None:                    # already over, so tell the story from the saved trace
            live = Live()
            live.steps = [{k: v for k, v in step.items() if k != "saved_as"} for step in steps_of(report)]
            live.done = True
        return StreamingResponse(stream(live, after, lambda: status_of(find(incident_id))),
                                 media_type="text/event-stream", headers={"Cache-Control": "no-store"})

    check_fixes = add_fixes(api, find, packages, lambda: connector(platform_url), sandbox_url, worker)
    check_incidents, desk, states = add_heal(api, find, store, packages, lambda: connector(platform_url), sandbox_url, worker, from_our_page, ApiError)
    learn = add_memory(api, store, packages, states, lambda: connector(platform_url), sandbox_url, worker, from_our_page, ApiError)

    def after_run() -> None:
        check_fixes()
        check_incidents()
        learn()             # last, because it needs to know which incidents are repaired
    worker.after_run, worker.when_idle = after_run, desk.close_if_idle
    add_files(api, worker, from_our_page, ApiError)
    app.include_router(api)
    if page and (page / "index.html").exists():
        add_page(app, page)
    return app


def create_setup_app(problem: str, page: Path) -> FastAPI:
    """Without a connector there is nothing to watch. The page then says what is wrong and what to do next."""
    app = FastAPI(title="FAULTLINE")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    add_error_answers(app)

    @app.get(f"{BASE}/health")
    def health() -> dict:
        return {"status": "not_connected", "problem": problem, "folder": str(Path.cwd())}
    if (page / "index.html").exists():
        add_page(app, page)
    return app


def from_our_page(content_type: str = Header("")) -> None:
    """A browser lets another website send a plain POST, but asks us first before it sends JSON, and we say no."""
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise ApiError(415, "bad_request", "Send this as application/json")


def add_fixes(api: APIRouter, find, packages: Packages, connect, sandbox_url: str, worker: Worker):
    """Level 2 (sections 14.14 to 14.19). These routes write only to FAULTLINE's own folder. None can apply a patch.

    Returns the check that the watcher makes after every pipeline run: has a person applied an approved patch?"""
    one_at_a_time = threading.Lock()        # for the sandbox, and so that two decisions never cross

    def package_of(incident_id: str) -> Package:
        find(incident_id)
        package = packages.read(incident_id)
        if package is None:
            raise ApiError(404, "not_found", "No fix was drafted for this incident yet")
        return package

    def ask_platform(work, incident_id: str):
        report = Investigation.model_validate(find(incident_id))
        if report.platform == "files":
            raise ApiError(409, "wrong_state", "This incident came from files, so there is no system to ask. Add to the files, and open them again")
        try:
            with connect() as platform:
                if report.platform != platform.name:
                    raise ApiError(409, "wrong_state", "This incident is about another platform")
                return work(platform, report)
        except (CannotFix, CannotLookAgain) as problem:
            raise ApiError(409, "wrong_state", str(problem)) from None
        except (PlatformError, SandboxError):
            raise ApiError(503, "platform_unavailable", "The platform or the sandbox cannot be used right now. Try again") from None

    def not_while_running(incident_id: str) -> None:
        if worker.live(incident_id):
            raise ApiError(409, "wrong_state", "This incident is being investigated right now. Wait for the result")

    def investigate_again(incident_id: str, note: str, name: str) -> dict:
        """Look for the changes the note points to, and queue a new round. Raises ApiError when there is nothing to test."""
        not_while_running(incident_id)
        asked = ask_platform(lambda platform, report: prepare_again(platform, report, note, name)[0], incident_id)
        worker.request_again(Investigation.model_validate(find(incident_id)), asked)
        return {"round": asked.round, "points_to": [change.model_dump() for change in asked.points_to]}

    @api.post("/incidents/{incident_id}/again", status_code=202, dependencies=[Depends(from_our_page)])
    def again(incident_id: str, asked: Note) -> dict:
        """Send back an incident without a fix. With a fix, the decision "send back" does this."""
        named(asked.name)
        with one_at_a_time:
            find(incident_id)
            if packages.status(incident_id) not in (None, "no_fix", "sent_back", "rejected", "partly", "not_recovered"):
                raise ApiError(409, "wrong_state", "There is a fix for this incident. Send that back instead")
            return {"incident_id": incident_id} | investigate_again(incident_id, asked.note, asked.name)

    @api.post("/incidents/{incident_id}/retry", status_code=202, dependencies=[Depends(from_our_page)])
    def retry(incident_id: str) -> dict:
        """Investigate again after a failure. The failed report stays, and the new one has an ID of its own."""
        report = find(incident_id)
        if status_of(report) != "failed" or worker.live(incident_id):
            raise ApiError(409, "wrong_state", "This investigation did not fail")
        if report.get("platform") == "files":
            raise ApiError(409, "wrong_state", "This incident came from files. Open them again")
        try:
            with one_at_a_time:
                new_id, started = worker.retry()
        except PlatformError:
            raise ApiError(503, "platform_unavailable", "The company's system cannot be read right now. Try again when it runs") from None
        return {"incident_id": new_id, "started": started}

    @api.post("/incidents/{incident_id}/package", status_code=201, dependencies=[Depends(from_our_page)])
    def make_package(incident_id: str) -> Package:
        """Draft and test fixes. After "send back" this makes the next version."""
        with one_at_a_time:
            not_while_running(incident_id)
            earlier = packages.read(incident_id)
            again = earlier and earlier.status == "rejected" and new_round_since(earlier, find(incident_id))
            if earlier and earlier.status == "rejected" and not again:
                raise ApiError(409, "wrong_state", "This fix was rejected. Have the incident investigated again with a note. Then a new fix can be drafted")
            if earlier and not again and earlier.status not in ("sent_back", "no_fix", "partly", "not_recovered"):
                raise ApiError(409, "wrong_state", "There is a package already. Send it back to get a new one")
            package = ask_platform(lambda platform, report: propose(platform, report, sandbox_url, earlier=earlier, llm=worker.new_llm()), incident_id)
            packages.save(package)
            return package

    @api.get("/incidents/{incident_id}/fixes")
    def fixes(incident_id: str) -> dict:
        return {"items": package_of(incident_id).fixes}

    @api.get("/incidents/{incident_id}/package")
    def read_package(incident_id: str, format: Literal["json", "md"] = "json"):
        package = package_of(incident_id)
        if format == "md":
            return PlainTextResponse(as_markdown(package), media_type="text/markdown", headers={"X-Content-Type-Options": "nosniff"})
        return package

    @api.get("/incidents/{incident_id}/package/patch")
    def patch(incident_id: str):
        chosen = package_of(incident_id).chosen()
        if chosen is None:
            raise ApiError(404, "not_found", "No fix passed the tests, so there is no patch")
        return PlainTextResponse(chosen.patch, media_type="text/x-diff", headers={
            "X-Patch-SHA256": chosen.patch_sha256, "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{incident_id}.patch"'})

    @api.post("/incidents/{incident_id}/decision", dependencies=[Depends(from_our_page)])
    def decide(incident_id: str, choice: Choice) -> dict:
        with one_at_a_time:
            package = package_of(incident_id)
            named(choice.name)
            if package.status != "awaiting_approval" and (package.status, choice.decision) != ("no_fix", "send_back"):
                raise ApiError(409, "wrong_state", f"This package is not waiting for a decision. It is: {package.status}")
            if choice.package_version != package.version or choice.patch_sha256 != (package.chosen() and package.chosen().patch_sha256):
                raise ApiError(409, "stale_package", "The package has changed since you opened it. Read the new version first")
            if choice.decision != "approve" and not (choice.note or "").strip():
                raise ApiError(422, "invalid_input", "Missing or wrong: note")
            package.decisions.append(Decision(**choice.model_dump() | {"note": mask(choice.note), "name": mask(choice.name.strip())}, at=datetime.now(timezone.utc)))
            package.status = {"approve": "approved", "reject": "rejected", "send_back": "sent_back"}[choice.decision]
            packages.save(package)
            again = None
            if choice.decision == "send_back":
                try:
                    again = {"started": True} | investigate_again(incident_id, choice.note, choice.name)
                except ApiError as problem:         # the decision is saved either way
                    again = {"started": False, "why": problem.message}
        return {"incident_id": incident_id, "status": package.status, "again": again, "next": {
            "approved": "Apply the patch yourself, then report it as applied", "rejected": "Nothing. The reason is saved",
            "sent_back": "Draft again to get a new version"}[package.status]}

    @api.post("/incidents/{incident_id}/applied", status_code=202, dependencies=[Depends(from_our_page)])
    def applied(incident_id: str) -> dict:
        """A person says that they applied the patch. This only starts a read-only check."""
        with one_at_a_time:
            package = package_of(incident_id)
            if package.status != "approved":
                raise ApiError(409, "wrong_state", "Only an approved patch can be reported as applied")
            package.status = "verifying"
            packages.save(package)
        return {"incident_id": incident_id, "status": package.status, "waiting_for": "A pipeline run that used what was approved"}

    @api.get("/incidents/{incident_id}/verification")
    def verification(incident_id: str) -> dict:
        with one_at_a_time:
            package = package_of(incident_id)
            if package.status == "verifying":
                look(package)
        if package.recovery is None:
            raise ApiError(409, "wrong_state", "Nobody has reported this patch as applied")
        return {"status": package.status} | package.recovery.model_dump(mode="json")

    def look(package: Package) -> None:
        """Read-only. An approved patch that nobody has applied yet stays as it is."""
        found = ask_platform(lambda platform, report: check_recovery(platform, report, package, sandbox_url), package.incident_id)
        if found.result != "waiting":
            package.status = found.result
        elif package.status != "verifying":     # nothing new to say
            return
        package.recovery = found
        packages.save(package)

    def after_run() -> None:
        with one_at_a_time:
            for incident_id in packages.waiting():
                try:
                    look(packages.read(incident_id))
                except ApiError:        # another platform, or it cannot be read now
                    continue
    return after_run


ONLY_HERE = {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:", "Cache-Control": "no-cache"}


def add_page(app: FastAPI, folder: Path) -> None:
    """Serve the built web page. It may load nothing from other websites."""
    app.mount("/assets", StaticFiles(directory=folder / "assets"))
    app.state.page = folder

    def show():
        return FileResponse(folder / "index.html", headers=ONLY_HERE)
    for path in ("/", "/live", "/connect", "/files", "/check", "/saved", "/incidents/{incident_id}", "/incidents/{incident_id}/approval", "/incidents/{incident_id}/apply", "/saved/incidents/{incident_id}"):
        app.get(path, include_in_schema=False)(show)


def named(name: str) -> None:
    if not name.strip():
        raise ApiError(422, "invalid_input", "Missing or wrong: name")


async def stream(live: Live, after: int, final_status):
    """Send each step once, when it happens. The ID is the step number, so a reader can continue later."""
    listener = live.listen()
    try:
        while True:
            listener[1].clear()
            steps, done = live.read()
            for step in steps[after:]:
                name = EVENT_NAMES.get(step["name"], step["kind"])
                yield f"id: {step['step_id']}\nevent: {name}\ndata: {json.dumps(step)}\n\n"
            after = max(after, len(steps))
            if done:
                yield f"event: end\ndata: {json.dumps({'status': await asyncio.to_thread(final_status)})}\n\n"
                return
            try:
                await asyncio.wait_for(listener[1].wait(), KEEP_ALIVE)
            except TimeoutError:
                yield ": still here\n\n"
    finally:
        live.leave(listener)


async def news_stream(news):
    """One event at the start, so a reader that was away reads the list again, and one after every change."""
    listener, sent = news.listen(), None
    try:
        while True:
            listener[1].clear()
            if news.version != sent:
                sent = news.version
                yield f"event: incidents\ndata: {json.dumps({'version': sent})}\n\n"
            try:
                await asyncio.wait_for(listener[1].wait(), KEEP_ALIVE)
            except TimeoutError:
                yield ": still here\n\n"
    finally:
        news.leave(listener)


def llm_state(llm: LLMClient, store: Store) -> str:
    """off, unavailable (a wrong setting, or the last investigation got no answer) or on. It calls no model."""
    if llm.model is None:
        return "off" if llm.is_off else "unavailable"
    for incident_id in store.ids()[:5]:
        part = (store.read(incident_id) or {}).get("assistant")
        if part and part["status"] != "off":
            return "unavailable" if part["status"] == "unavailable" else "on"
    return "on"


def sandbox_state(url: str) -> str:
    try:
        with psycopg.connect(url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return "ok"
    except psycopg.Error:
        return "down"


def add_error_answers(app: FastAPI) -> None:
    """Every error has the same shape (section 14.21). It never repeats what was sent."""
    def answer(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse({"error": {"code": code, "message": message, "request_id": f"req-{secrets.token_hex(4)}"}},
                            status_code=status)

    @app.exception_handler(ApiError)
    async def known(_: Request, error: ApiError):
        return answer(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError):
        fields = sorted({str(item["loc"][-1]) for item in error.errors() if item["loc"][0] != "body" or len(item["loc"]) > 1})
        return answer(422, "invalid_input", f"Missing or wrong: {', '.join(fields)[:200] or 'the request body'}")

    @app.exception_handler(HTTPException)
    async def http(request: Request, error: HTTPException):
        if error.status_code == 405:        # read what was sent, or Windows can cut the connection before the answer arrives
            size = 0
            async for part in request.stream():
                size += len(part)
                if size > 100_000:
                    break
        page = getattr(app.state, "page", None)
        if error.status_code == 404 and page and request.method == "GET" and not request.url.path.startswith("/api/") and "text/html" in request.headers.get("accept", ""):
            return FileResponse(page / "index.html", status_code=404, headers=ONLY_HERE)        # the page itself says that there is no such address
        code = {404: "not_found", 405: "not_allowed"}.get(error.status_code, "bad_request")
        return answer(error.status_code, code, str(error.detail))

    @app.exception_handler(Exception)
    async def unknown(_: Request, error: Exception):
        return answer(500, "internal_error", "Something went wrong inside FAULTLINE")
