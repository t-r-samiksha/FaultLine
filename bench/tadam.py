"""Tadam for the benchmark. Tadam and its connector come from its own repository, see docker-compose.yml. Start them first: docker compose up -d --build

The changes are made inside Tadam's container, with Tadam's own code, by tadam_driver.py. FAULTLINE only reads."""
import importlib.util
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
FAULTS = re.findall(r"\w+", re.search(r"for f in \((.*?)\)\}", (HERE / "tadam_driver.py").read_text(encoding="utf-8"))[1])
OLD_SQL = "SELECT step, 'v' || version, sql_text FROM step_versions ORDER BY step, version"
# The answer that a good investigator can give. The rest follows from the true answer.
OPEN = {"vans_late"}


def compose(*command: str, stdin: str = "") -> str:
    done = subprocess.run(["docker", "compose", *command], cwd=HERE.parent, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=600)
    if done.returncode:
        raise SystemExit(f"Tadam did not answer. Start it with: docker compose up -d --build\n{done.stderr[-1500:]}")
    return done.stdout


def in_tadam(case: str) -> str:
    return compose("exec", "-T", "-e", "PYTHONPATH=/app", "tadam-web", "python", "-", case, stdin=(HERE / "tadam_driver.py").read_text(encoding="utf-8"))


def load(case: str, seed: int) -> dict:
    """Tadam's data is always the same, so there is no seed."""
    truth = json.loads(in_tadam(case).strip().splitlines()[-1])
    return truth | {"verdict": None if not truth["incident"] else "INSUFFICIENT_EVIDENCE" if case in OPEN else "PROVEN"}


def connector():
    """Tadam's own file, taken from the running container, so nothing of it is copied into this repository."""
    os.environ["PLATFORM_DB_URL"] = "postgresql://tadam_reader@127.0.0.1:5440/tadam_bench"
    os.environ["PGPASSWORD"] = os.getenv("TADAM_READER_PASSWORD") or "local-demo-reader"
    file = Path(tempfile.mkdtemp()) / "tadam_connector.py"
    file.write_text(compose("exec", "-T", "faultline", "cat", "tadam_connector.py"), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("tadam_connector", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Connector


def remove() -> None:
    in_tadam("remove")
