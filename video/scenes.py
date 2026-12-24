"""Read script.md: the scenes in order, each with its paragraphs."""
import os
from pathlib import Path

HERE = Path(__file__).parent
WORK = Path(os.getenv("VIDEO_WORK", HERE / "work"))        # frames and sound. Not in Git
MEDIA = HERE.parent / "docs" / "media"
GAP = 0.45          # seconds of silence after each paragraph


def scenes() -> dict[str, list[str]]:
    found = {}
    for part in (HERE / "script.md").read_text(encoding="utf-8").split("\n## ")[1:]:
        name, _, text = part.partition("\n")
        found[name.strip()] = [line.strip() for line in text.split("\n\n") if line.strip()]
    return found
