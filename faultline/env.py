"""Read our settings and the addresses of connected systems from the file .env in the current folder. Only the commands do this, never the tests."""
import os
from pathlib import Path

FILE = Path(".env")
WANTED = ("FAULTLINE_", "PLATFORM_DB_URL", "SANDBOX_DB_URL", "LLM_", "MONITOR_TOKEN", "CONNECT_")


def load_env(path: Path = FILE, env=os.environ) -> None:
    """A value that is already set wins. Nothing is printed, because the file holds a key."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, found, value = line.strip().partition("=")
        if found and name.strip().startswith(WANTED):
            env.setdefault(name.strip(), value.strip().strip("\"'"))
