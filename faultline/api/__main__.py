"""Start the API and the watcher on this computer only.

faultline start [--connector company_connector:Connector]

Without a connector it still starts, and the page says what to do next.
"""
import argparse
import os
import socket
import sys
from pathlib import Path

import uvicorn

from faultline.api.app import BASE, PAGE, create_app, create_setup_app
from faultline.env import load_env
from faultline.llm.client import LLMClient
from faultline.load import ConnectorProblem, load_connector

HOST = "127.0.0.1"      # nobody else on the network can reach it


def take_port(port: int, host: str = HOST) -> socket.socket:
    """Take the port before anything starts, so a second copy cannot watch the same platform."""
    taken = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    elif os.name == "posix":        # otherwise a restart must wait a minute for the old port
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        taken.bind((host, port))
    except OSError:
        sys.exit(f"Port {port} is already in use. Is the API already running?")
    return taken


def main() -> None:
    parser = argparse.ArgumentParser(description="Start the watcher and the web page")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", choices=[HOST, "0.0.0.0"], default=HOST,
                        help="0.0.0.0 is only for a container, whose port Docker opens to this computer alone. The page has no login")
    parser.add_argument("--connector", metavar="MODULE:CLASS", help="the company's connector, instead of the setting FAULTLINE_CONNECTOR")
    args = parser.parse_args()
    port = args.port
    load_env()
    taken, token = take_port(port, args.host), os.getenv("MONITOR_TOKEN")
    page = Path(os.getenv("FAULTLINE_PAGE") or PAGE)        # the demo has its own page, with saved runs
    try:
        connector = load_connector(args.connector)
    except ConnectorProblem as problem:
        print(f"Nothing is watched yet. {problem}\nPage: http://{HOST}:{port}/   Stop it with Ctrl+C")
        return serve(create_setup_app(str(problem), page), taken)
    print(f"FAULTLINE API: http://{HOST}:{port}{BASE}/health   Stop it with Ctrl+C")
    print(f"Watching: {connector.title}")
    if (page / "index.html").exists():
        print(f"Page: http://{HOST}:{port}/live")
    print("Alerts: on" if token else "Alerts: off, because MONITOR_TOKEN is not set. The watcher still works")
    llm = LLMClient.from_env()
    print(f"LLM: {llm.why_off or llm.settings.model}")
    serve(create_app(token=token, new_llm=LLMClient.from_env, page=page, connector=connector), taken)


def serve(app, taken: socket.socket) -> None:
    uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=2)).run(sockets=[taken])


if __name__ == "__main__":
    main()
