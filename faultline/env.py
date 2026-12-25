"""Read the LLM settings and the addresses of connected systems from a .env file in the project folder. Only the commands do this, never the tests."""
import os
from pathlib import Path

FILE = Path(__file__).parent.parent / ".env"
WANTED = ("LLM_", "MONITOR_TOKEN", "CONNECT_")


def load_env(path: Path = FILE, env=os.environ) -> None:
    """A value that is already set wins. Nothing is printed, because the file holds a key."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, found, value = line.strip().partition("=")
        if found and name.strip().startswith(WANTED):
            env.setdefault(name.strip(), value.strip().strip("\"'"))
