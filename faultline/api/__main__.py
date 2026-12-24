"""Start the API and the watcher on this computer only.

python -m faultline.api
"""
import argparse
import os
import socket
import sys

import uvicorn

from faultline.api.app import BASE, create_app
from faultline.env import load_env
from faultline.llm.client import LLMClient

HOST = "127.0.0.1"      # fixed on purpose: nobody else on the network can reach it


def take_port(port: int) -> socket.socket:
    """Take the port before anything starts, so a second copy cannot watch the same platform."""
    taken = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    elif os.name == "posix":        # otherwise a restart must wait a minute for the old port
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        taken.bind((HOST, port))
    except OSError:
        sys.exit(f"Port {port} is already in use. Is the API already running?")
    return taken


def main() -> None:
    parser = argparse.ArgumentParser(description="The FAULTLINE API")
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args().port
    load_env()
    taken, token = take_port(port), os.getenv("MONITOR_TOKEN")
    print(f"FAULTLINE API: http://{HOST}:{port}{BASE}/health   Stop it with Ctrl+C")
    print("Alerts: on" if token else "Alerts: off, because MONITOR_TOKEN is not set. The watcher still works")
    llm = LLMClient.from_env()
    print(f"LLM: {llm.why_off or llm.settings.model}")
    config = uvicorn.Config(create_app(token=token, new_llm=LLMClient.from_env), log_level="warning", timeout_graceful_shutdown=2)
    uvicorn.Server(config).run(sockets=[taken])


if __name__ == "__main__":
    main()
