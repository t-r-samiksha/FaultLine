"""Read script.md: the scenes in order, each with its paragraphs and the real values in them."""
import json
import os
from pathlib import Path

HERE = Path(__file__).parent
WORK = Path(os.getenv("VIDEO_WORK", HERE / "work"))        # frames and sound. Not in Git
MEDIA = HERE.parent / "docs" / "media"
GAP = 0.38          # seconds of silence after each paragraph


def values() -> dict:
    """The values that are spoken. film.py compares those of the run. The results are counted from the benchmark's own files."""
    rows = [r for path in sorted((HERE.parent / "bench").glob("results-*-seed-1.json")) for r in json.loads(path.read_text(encoding="utf-8"))]
    right = lambda method: sum(r[method]["grade"] == "right" for r in rows)
    return json.loads((HERE / "values.json").read_text(encoding="utf-8")) | {
        "incidents": len(rows), "right": right("faultline"), "llm_right": right("llm_alone")}


def scenes() -> dict[str, list[str]]:
    found, known = {}, values()
    for part in (HERE / "script.md").read_text(encoding="utf-8").split("\n## ")[1:]:
        name, _, text = part.partition("\n")
        found[name.strip()] = [line.strip().format(**known) for line in text.split("\n\n") if line.strip()]
    return found
