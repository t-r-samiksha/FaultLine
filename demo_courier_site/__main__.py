"""Demo Courier's website, on this computer only.

    python -m demo_courier_site         then open http://127.0.0.1:8020/ops
"""
import argparse
import sys
from pathlib import Path

import psycopg
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from demo_courier import settings

from . import data, pages

HERE = Path(__file__).parent
app = FastAPI(title="Demo Courier", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def only_our_own_files(request, call_next):
    answer = await call_next(request)
    answer.headers["Content-Security-Policy"] = "default-src 'self'; img-src data:; frame-ancestors 'none'"
    return answer


@app.exception_handler(data.Updating)
def updating(request, _):
    return HTMLResponse(pages.updating(request.url.path), status_code=503)


@app.get("/")
def start():
    return RedirectResponse("/track")


@app.get("/ops", response_class=HTMLResponse)
def ops():
    return pages.ops(data.ops())


@app.get("/track", response_class=HTMLResponse)
def track(parcel: str = ""):
    ref = parcel.strip().upper()[:40]
    if not ref:
        return pages.track_start(data.examples())
    found = data.parcel(ref)
    return pages.track(found) if found else HTMLResponse(pages.track_unknown(ref), status_code=404)


@app.get("/site.css")
def css():
    return FileResponse(HERE / "site.css")


@app.get("/site.js")
def js():
    return FileResponse(HERE / "site.js")


def main() -> None:
    parser = argparse.ArgumentParser(description="Demo Courier's website")
    parser.add_argument("--port", type=int, default=8020)
    port = parser.parse_args().port
    try:
        with settings.connect() as owner:       # only to create the website's own login, which can read and nothing else
            data.make_login(owner)
    except psycopg.OperationalError:
        sys.exit("Demo Courier's database is not running. Start it: docker compose -f demo_courier/docker-compose.yml up -d --wait")
    print(f"Demo Courier: http://127.0.0.1:{port}/ops and http://127.0.0.1:{port}/track   Stop it with Ctrl+C")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
