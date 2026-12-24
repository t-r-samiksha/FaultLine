"""Start the API and the watcher on this computer only.

python -m faultline.api [--platform demo_courier]
"""
import argparse
import os
import socket
import sys

import uvicorn

from faultline.api.app import BASE, PAGE, create_app
from faultline.connectors import CONNECTORS
from faultline.env import load_env
from faultline.llm.client import LLMClient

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
    parser = argparse.ArgumentParser(description="The FAULTLINE API")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", choices=[HOST, "0.0.0.0"], default=HOST,
                        help="0.0.0.0 is only for a container, whose port Docker opens to this computer alone")
    parser.add_argument("--platform", choices=list(CONNECTORS), default=os.getenv("PLATFORM") or "mini_fedex",
                        help="the platform to watch. PLATFORM in the environment does the same")
    args = parser.parse_args()
    port = args.port
    load_env()
    taken, token = take_port(port, args.host), os.getenv("MONITOR_TOKEN")
    print(f"FAULTLINE API: http://{HOST}:{port}{BASE}/health   Stop it with Ctrl+C")
    print(f"Watching: {args.platform}")
    if (PAGE / "index.html").exists():
        print(f"Page: http://{HOST}:{port}/live")
    print("Alerts: on" if token else "Alerts: off, because MONITOR_TOKEN is not set. The watcher still works")
    llm = LLMClient.from_env()
    print(f"LLM: {llm.why_off or llm.settings.model}")
    config = uvicorn.Config(create_app(token=token, new_llm=LLMClient.from_env, page=PAGE, connector=CONNECTORS[args.platform]),
                            log_level="warning", timeout_graceful_shutdown=2)
    uvicorn.Server(config).run(sockets=[taken])


if __name__ == "__main__":
    main()
