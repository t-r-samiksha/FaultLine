"""What a company installs: only the framework, no demo company, and clear messages when its connector is missing or wrong. Needs no database."""
import ast
import hashlib
import os
import re
import threading
import tomllib
import urllib.error
from pathlib import Path

import pytest
import uvicorn

from demo_connectors import CONNECTORS
from faultline import cli, new_connector
from faultline.api.__main__ import take_port
from faultline.api.app import PAGE, create_setup_app
from faultline.connectors.starter import Connector as Starter
from faultline.load import ConnectorProblem, connector_of, load_connector, what_is_missing
from test_api import WEB

ROOT = Path(__file__).parents[1]
CODE = ROOT / "faultline"
FILES = [file for file in CODE.rglob("*") if file.is_file() and "__pycache__" not in file.parts]
OURS = ["demo_connectors", "demo_courier", "mini_fedex", "mini_fedex_site", "injector", "bench", "tests", "manage"]
DEMO = r"fedex|courier|parcel|shipment|tracking_no|\bon_time|station|depot|scanner|booking|\bhubs?\b|van_taps|healthcare|first_visit|promise_date"


def test_no_demo_company_in_the_framework():
    for file in FILES:
        text = file.read_text(encoding="utf-8", errors="replace" if file.suffix == ".woff2" else "strict")     # the page's font is not text
        found = re.search(DEMO, text, re.IGNORECASE) if "page" not in file.parts else re.search(r"fedex|demo parcel|courier_|INC-00\d\d", text, re.IGNORECASE)
        assert not found, f"{file} contains {found[0]}"
        if file.suffix == ".py":
            for node in ast.walk(ast.parse(text)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                assert not {name.split(".")[0] for name in names} & set(OURS), f"{file} imports a demo"


def test_only_the_framework_is_installed():
    told = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert told["tool"]["setuptools"]["packages"]["find"] == {"include": ["faultline*"]}
    assert "pytest" not in str(told["project"]["dependencies"])
    line = lambda file: {re.sub(r"\s*#.*", "", text).strip() for text in (ROOT / file).read_text(encoding="utf-8").splitlines()} - {""}      # noqa: E731
    assert set(told["project"]["dependencies"]) == {text for text in line("requirements.txt") if not text.startswith("pytest")}
    assert {text for more in told["project"]["optional-dependencies"].values() for text in more} == line("requirements-connectors.txt")


def test_the_installed_page_is_as_new_as_its_source():
    web = ROOT / "web"
    files = [f.relative_to(web).as_posix() for f in (web / "src").rglob("*") if f.suffix in (".ts", ".tsx", ".css") and ".test." not in f.name]
    text = hashlib.sha256()
    for file in sorted([*files, "index.html", "package-lock.json", "vite.config.ts"]):
        text.update(f"{file}\n".encode() + (web / file).read_bytes().replace(b"\r\n", b"\n"))
    assert text.hexdigest() == (web / "page-source.sha256").read_text().strip(), "Run: npm --prefix web run build:package"
    for name in re.findall(r'(?:src|href)="(/assets/[^"]+)"', (PAGE / "index.html").read_text(encoding="utf-8")):
        assert (PAGE / name[1:]).exists()


# The connector is found by its name

@pytest.fixture
def folder(tmp_path, monkeypatch):
    """An empty folder. The commands read its .env, so every setting is put back at the end."""
    before = dict(os.environ)
    monkeypatch.chdir(tmp_path)
    os.environ.pop("FAULTLINE_CONNECTOR", None)
    yield tmp_path
    os.environ.clear()
    os.environ.update(before)


@pytest.mark.parametrize("name", CONNECTORS.values())
def test_the_demo_connectors_are_loaded_like_any_other(name, monkeypatch):
    monkeypatch.setenv("FAULTLINE_CONNECTOR", name)
    assert load_connector().__name__ == name.split(":")[1]


@pytest.mark.parametrize("name, text, said", [
    (None, "", "No connector is set. Set FAULTLINE_CONNECTOR=company_connector:Connector in the file .env"),
    ("company", "", "must be module:Class"),
    ("shop_a:Connector", None, "There is no module shop_a. FAULTLINE looked in"),
    ("shop_b:Connector", "import not_installed_here", "shop_b needs the module not_installed_here, which is not installed"),
    ("shop_c:Connector", "class Other: pass", "shop_c has no class Connector. It has: Other"),
    ("shop_d:Connector", "class Connector(", "shop_d cannot be loaded. SyntaxError"),
    ("shop_e:Connector", "class Connector: pass", "shop_e:Connector is not complete. Missing: default_url, main_metric"),
])
def test_a_wrong_connector_is_explained(folder, name, text, said):
    if text is not None and name:
        (folder / f"{name.split(':')[0]}.py").write_text(text, encoding="utf-8")
    with pytest.raises(ConnectorProblem) as problem:
        load_connector(name)
    assert said in str(problem.value)


def test_each_missing_part_has_its_name():
    assert what_is_missing(Starter) == []

    class Half(Starter):
        undo = None
        metrics = ["another"]
    assert what_is_missing(Half) == ["undo()"]
    Half.undo = Starter.undo
    assert "main_metric" in what_is_missing(Half)[0]


def test_a_report_of_another_platform_is_refused(folder, monkeypatch):
    monkeypatch.setenv("FAULTLINE_CONNECTOR", CONNECTORS["demo_courier"])
    report = type("Report", (), {"platform": "mini_fedex", "incident_id": "INC-0001"})
    with pytest.raises(ConnectorProblem, match="INC-0001 is about mini_fedex, but"):
        connector_of(report)


# The commands

def run(monkeypatch, capsys, *words) -> str:
    monkeypatch.setattr("sys.argv", ["faultline", *words])
    try:
        cli.main()
        return capsys.readouterr().out
    except SystemExit as ended:
        return capsys.readouterr().out + str(ended.code)


def test_new_connector_makes_a_complete_start_and_replaces_nothing(folder, monkeypatch, capsys):
    said = run(monkeypatch, capsys, "new-connector", "bakery_link")
    files = {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}
    assert files == {"bakery_link.py", "test_bakery_link.py", ".env", "faultline_sandbox/docker-compose.yml", "faultline_sandbox/sandbox.sql"}
    assert all(file in said for file in files) and "faultline check" in said
    assert load_connector("bakery_link:Connector").name == "your_company"
    assert "FAULTLINE_CONNECTOR=bakery_link:Connector" in (folder / ".env").read_text(encoding="utf-8")
    compile((folder / "test_bakery_link.py").read_text(encoding="utf-8"), "test", "exec")
    (folder / "bakery_link.py").write_text("mine", encoding="utf-8")
    assert "Nothing was written" in run(monkeypatch, capsys, "new-connector", "bakery_link")
    assert (folder / "bakery_link.py").read_text(encoding="utf-8") == "mine"
    (folder / ".env").write_text("MINE=1", encoding="utf-8")
    assert "Your .env was not changed" in run(monkeypatch, capsys, "new-connector")
    assert (folder / ".env").read_text(encoding="utf-8") == "MINE=1"
    for wrong in ("json", "faultline", "../up", "Two Words"):
        assert "cannot be the name" in run(monkeypatch, capsys, "new-connector", wrong)


def test_check_says_what_is_missing(folder, monkeypatch, capsys):
    monkeypatch.setenv("PLATFORM_DB_URL", "")
    assert "No connector is set" in run(monkeypatch, capsys, "check")
    run(monkeypatch, capsys, "new-connector", "shop_link")
    monkeypatch.setenv("FAULTLINE_CONNECTOR", "shop_link:Connector")
    assert "Put PLATFORM_DB_URL" in run(monkeypatch, capsys, "check")
    assert "There is no command nonsense" in run(monkeypatch, capsys, "nonsense") and "0.1.0" in run(monkeypatch, capsys, "--version")


def test_without_a_connector_the_page_says_what_to_do():
    taken = take_port(0)
    port, server = taken.getsockname()[1], uvicorn.Server(uvicorn.Config(create_setup_app("No connector is set. Do this", PAGE), log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [taken]}, daemon=True)
    thread.start()
    try:
        ask = lambda path: WEB.open(f"http://127.0.0.1:{port}{path}", timeout=5).read().decode()       # noqa: E731
        assert '"not_connected"' in ask("/api/v1/health") and "No connector is set. Do this" in ask("/api/v1/health")
        assert ask("/") == ask("/live") == (PAGE / "index.html").read_text(encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError):
            ask("/api/v1/incidents")
    finally:
        server.should_exit = True
        thread.join(10)
