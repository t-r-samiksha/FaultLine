"""The framework is the same for every company. No word of one business may be in it, or on its page."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORDS = r"parcel|station|shipment|courier|fedex|tadam|raw_scan|\bscanner|\bscans\b|healthcare|delivery|\bhub\b|ferry|\bon_time"


def test_no_word_of_one_business_in_the_framework_or_its_page():
    files = [*(ROOT / "faultline").rglob("*.py"), *(f for kind in ("ts", "tsx", "css") for f in (ROOT / "web/src").rglob(f"*.{kind}") if ".test." not in f.name)]
    assert len(files) > 60
    found = [f"{file.relative_to(ROOT)}: {hit[0]}" for file in files for hit in re.finditer(WORDS, file.read_text(encoding="utf-8"), re.IGNORECASE)]
    assert not found, found
