"""The framework is the same for every company. No word of one business may be in it, or on its page."""
import ast
import builtins
import re
from pathlib import Path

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
