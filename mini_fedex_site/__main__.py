"""Demo Parcel Network's website, on this computer only.

    python -m mini_fedex_site         then open http://127.0.0.1:8010
"""
import argparse
import os
from pathlib import Path
from urllib.parse import parse_qs

import psycopg
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import controls as demo, data, pages
from .work import back_to_healthy, deploy_patch, run_pipeline, work

HERE = Path(__file__).parent
MAX_FORM = 200_000      # bytes

app = FastAPI(title="Demo Parcel Network", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def only_from_our_own_pages(request: Request, call_next):
    """A browser says which website a POST comes from. Another website must not be able to press our buttons."""
    if request.method not in ("GET", "HEAD"):
        if request.method != "POST" or request.headers.get("origin") != f"http://{request.headers.get('host')}":
            return PlainTextResponse("Only this website's own pages can do that", status_code=403)
        if int(request.headers.get("content-length") or MAX_FORM + 1) > MAX_FORM:
            return PlainTextResponse("That is too large", status_code=413)
    answer = await call_next(request)
    answer.headers["Content-Security-Policy"] = "default-src 'self'; img-src data:; form-action 'self'; frame-ancestors 'none'"
    answer.headers["X-Content-Type-Options"] = "nosniff"
    return answer


@app.exception_handler(data.Updating)
@app.exception_handler(psycopg.errors.LockNotAvailable)
def updating(request, _):
    return HTMLResponse(pages.updating(request.url.path), status_code=503)


@app.exception_handler(data.CannotRead)
def cannot_read(request, problem):
    return HTMLResponse(pages.message("This page cannot read its data", f"The database says: {problem}", request.url.path), status_code=503)


@app.exception_handler(data.Refused)
def refused(_, problem):
    return HTMLResponse(pages.refused(str(problem)), status_code=409)


async def form(request: Request) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs((await request.body()).decode("utf-8", "replace")).items()}


def begin(title: str, job, page: str):
    if not work.start(title, job):
        raise data.Refused(f"Something is still running: {work.title}. One thing at a time")
    return RedirectResponse(page, status_code=303)


def not_while_working() -> None:
    if work.busy:
        raise data.Refused("The pipeline is running, so parcels cannot change right now. Try again in a moment")


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return pages.dashboard(data.dashboard())


@app.get("/track", response_class=HTMLResponse)
def track(parcel: str = ""):
    number = parcel.strip().upper()[:40]
    if not number:
        return pages.track_start(data.track_examples())
    found = data.parcel(number)
    return pages.track(found) if found else HTMLResponse(pages.track_unknown(number), status_code=404)


@app.get("/parcels", response_class=HTMLResponse)
def parcels():
    return pages.parcels(data.bookings())


@app.post("/parcels/book")
async def book(request: Request):
    not_while_working()
    sent = await form(request)
    data.book(sent.get("hub", ""), sent.get("station", ""), sent.get("healthcare") == "yes")
    return RedirectResponse("/parcels", status_code=303)


@app.post("/parcels/scan")
async def scan(request: Request):
    not_while_working()
    sent = await form(request)
    data.scan(sent.get("parcel", ""), sent.get("event", ""), sent.get("at", ""))
    return RedirectResponse("/parcels", status_code=303)


@app.get("/pipeline", response_class=HTMLResponse)
def pipeline():
    return pages.pipeline(data.pipeline_page())


@app.post("/pipeline/run")
def run_now():
    return begin("Pipeline run", run_pipeline, "/pipeline")


@app.post("/pipeline/patch")
async def patch(request: Request):
    return begin("Deploying a patch", deploy_patch((await form(request)).get("patch", "").replace("\r\n", "\n")), "/pipeline")


@app.get("/controls", response_class=HTMLResponse)
def controls(answer: str = ""):
    try:
        done = demo.state()
    except data.Updating:
        if not work.busy:
            raise
        done = [{"name": "", "secret": False, "answer": None}]      # the tables are locked, so only the progress is known
    return pages.controls(done, answer == "yes")


@app.post("/controls/healthy")
def healthy():
    return begin("Back to healthy", back_to_healthy, "/controls")


@app.post("/controls/surprise")
def surprise():
    if not demo.possible("surprise", demo.state()):
        raise data.Refused("Another problem is in place. Go back to healthy first")
    name, seed = demo.surprise()
    return begin("A surprise problem", lambda tell: run_pipeline(tell, demo.cause(name, seed, secret=True)), "/controls")


@app.post("/controls/{name}")
def problem(name: str):
    chosen = demo.check(name)
    return begin(chosen.title, lambda tell: run_pipeline(tell, demo.cause(name)), "/controls")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/site.css")
def css():
    return FileResponse(HERE / "site.css")


@app.get("/site.js")
def js():
    return FileResponse(HERE / "site.js")


def read_token(path: Path = HERE.parent / ".env") -> None:
    """The token for alerts, from the same .env as FAULTLINE's. A value that is already set wins."""
    for line in path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else ():
        name, _, value = line.strip().partition("=")
        if name.strip() == "MONITOR_TOKEN":
            os.environ.setdefault("MONITOR_TOKEN", value.strip().strip("\"'"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Demo Parcel Network's website")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--host", choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1",
                        help="0.0.0.0 is only for a container, whose port Docker opens to this computer alone")
    args = parser.parse_args()
    read_token()
    print(f"Demo Parcel Network: http://127.0.0.1:{args.port}   Stop it with Ctrl+C")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
