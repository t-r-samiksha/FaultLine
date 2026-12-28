"""The parts of FAULTLINE stay apart, and the page about the inside names only files that exist."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
CODE = ROOT / "faultline"
NOT_FOR_THE_ENGINE = ("psycopg", "duckdb", "pymysql", "pymongo", "fastapi", "faultline.api", "faultline.llm", "faultline.fixes", "faultline.memory")


def imports(file: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add(("faultline." if node.level else "") + (node.module or ""))
    return found


def test_the_engine_knows_no_database_no_page_and_no_ai():
    wrong = [f"{file.name}: {name}" for file in (CODE / "engine").glob("*.py") for name in imports(file) if name.startswith(NOT_FOR_THE_ENGINE)]
    connectors = {name for file in (CODE / "engine").glob("*.py") for name in imports(file) if name.startswith("faultline.connectors")}
    assert not wrong and connectors <= {"faultline.connectors.base"}


def test_every_file_in_the_page_about_the_inside_exists():
    named = set(re.findall(r"[\w/]+\.py", (ROOT / "docs" / "INSIDE.md").read_text(encoding="utf-8")))
    there = {file.relative_to(base).as_posix() for base in (CODE, CODE / "engine", CODE / "connectors", ROOT) for file in base.rglob("*.py") if ".venv" not in file.parts and "node_modules" not in file.parts}
    assert len(named) > 20 and not named - there


def test_the_hints_say_the_real_limits():
    from faultline.engine.detect import MIN_PAST_VALUES
    from faultline.hints import HINTS
    assert MIN_PAST_VALUES == 4 and "Four earlier values" in HINTS["The number"].good_for
