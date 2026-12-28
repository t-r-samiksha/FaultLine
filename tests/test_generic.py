"""The framework is the same for every company. No word of one business may be in it, or on its page."""
import ast
import builtins
import inspect
import re
from pathlib import Path

import pytest

import fleet
from faultline.api import worker as worker_module
from faultline.api.app import create_app
from faultline.connectors.base import PlatformError
from fleet_faults import FAULTS

ROOT = Path(__file__).parents[1]
WORDS = r"parcel|station|shipment|courier|fedex|tadam|raw_scan|\bscanner|\bscans\b|healthcare|delivery|\bhub\b|ferry|\bon_time"


def test_no_word_of_one_business_in_the_framework_or_its_page():
    files = [*(ROOT / "faultline").rglob("*.py"), *(f for kind in ("ts", "tsx", "css") for f in (ROOT / "web/src").rglob(f"*.{kind}") if ".test." not in f.name)]
    assert len(files) > 60
    found = [f"{file.relative_to(ROOT)}: {hit[0]}" for file in files for hit in re.finditer(WORDS, file.read_text(encoding="utf-8"), re.IGNORECASE)]
    assert not found, found


def test_every_name_in_the_code_exists():
    """A forgotten import only shows when that line runs, and some lines run only with the AI."""
    for file in (ROOT / "faultline").rglob("*.py"):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        known = {*dir(builtins), "__file__"}
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                known |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
                known.add(node.name)
            elif isinstance(node, ast.arg):
                known.add(node.arg)
            elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                known.add(node.id)
        missing = [(node.lineno, node.id) for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id not in known]
        assert not missing, f"{file} uses names that do not exist: {missing}"


def test_faultline_knows_no_test_incident_and_no_secret_answer():
    """The names of our test incidents, their changes, places and columns, and everything of the first demo companies, whose names were once known here."""
    words = ["injector", "station_alias", "mini_fedex", "demo_courier", r"\bCHG-\d", r"\bFC-\d", "PIPELINE_DB_URL", "pipeline:pipeline", "fleet_ops", "fleet_dwh", "new_names", r"\bpier\b", "harbour", *(rf"\b{name}\b" for name in FAULTS if "_" in name and name != "every_day")]     # two ordinary words are allowed: every day, and quota
    exact = [r"\bDLV\b", r"\bPOD\b", "DELIVERED_OK", "scanned_at", r"scan_type\b", "ingested_at", "service_type", "due_date", r"\bS\d\d\b", r"\bH\d\b", "New_York", "Chicago"]
    files = [f for f in (ROOT / "faultline").rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    assert len(files) > 5
    for file in files:
        text = file.read_text(encoding="utf-8", errors="replace" if file.suffix == ".woff2" else "strict")     # the page's font is not text
        for word in words:
            assert not re.search(word, text, re.IGNORECASE), f"{file} contains {word}"
        for word in exact if file.suffix == ".py" else []:
            assert not re.search(word, text), f"{file} contains {word}"


def test_the_framework_imports_nothing_from_a_company_or_a_test():
    own = {path.stem for path in (ROOT / "tests").glob("*.py")} | {"tests", "bench", "tadam_connector"}
    for file in (ROOT / "faultline").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
            assert not own & {name.split(".")[0] for name in names}, f"{file} imports a company or a test"


def test_a_login_that_can_write_is_refused():
    with fleet.connect():
        pass
    with pytest.raises(PlatformError, match="can write"):
        fleet.Fleet(fleet.OWNER_URL)


def test_the_engine_has_no_words_of_one_kind_of_check():
    """What a real delay or a wrong clock looks like is said by the connector."""
    for file in (ROOT / "faultline/engine").glob("*.py"):
        assert not re.search(r"\bhub|\bscan|deliver|storm|real delay|bad source data", file.read_text(encoding="utf-8"), re.IGNORECASE), file


def test_no_company_is_the_default():
    assert all(inspect.signature(made).parameters["connector"].default is inspect.Parameter.empty for made in (create_app, worker_module.Worker))
