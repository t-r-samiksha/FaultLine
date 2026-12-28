"""Step 2 is done when these pass. They reset the Mini FedEx data."""
import ast
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from faultline.connectors.base import Fact
from demo_connectors.mini_fedex import READER_URL, MiniFedexConnector, PlatformError
from faultline.engine.detect import detect, severity
from faultline.engine.evidence import EvidenceLog, result_hash
from faultline.engine.locate import find_shared, locate
from faultline.investigate import investigate
from injector import faults
from mini_fedex import generate, pipeline, settings

METRIC = "on_time_pct"
CODE = Path(__file__).parent.parent / "faultline"


def load(fault: str | None) -> None:
    with settings.connect() as conn:
        generate.generate(conn)
        pipeline.deploy_all(conn)
        if fault:
            faults.inject(conn, fault)
        pipeline.run(conn)


def run_it(folder):
    with MiniFedexConnector(READER_URL) as connector:
        return investigate(connector, METRIC, folder)


@pytest.mark.parametrize("fault", [None, "merge_only", "cleanup_only"])
def test_no_incident(fault, tmp_path):
    load(fault)
    run = run_it(tmp_path)
    assert run.detection.status == "normal"
    assert run.detection.severity is None
    assert run.location is None and run.suspects == [] and run.replay is None

    # Ask Locate anyway. A new station code may be noted, but no step may be called bad.
    with MiniFedexConnector(READER_URL) as connector:
        where = locate(connector, EvidenceLog(tmp_path), METRIC, run.detection.day)
    assert where.first_bad_step is None
    assert all(step.ok for step in where.steps)
    assert where.shared_by_affected == []
    notes = " ".join(note for step in where.steps for note in step.notes)
    assert ("S70" in notes) == (fault == "merge_only")


def test_station_merge(tmp_path):
    load("station_merge")
    run = run_it(tmp_path)
    assert run.detection.status == "incident"
    assert run.detection.severity == "S2"       # 9.1%, and only 3 healthcare parcels
    assert run.location.first_bad_step == "fct_on_time"
    assert [(s.name, s.ok) for s in run.location.steps[:2]] == [("stg_scans", True), ("int_journey", True)]
    assert [(s.field, s.value) for s in run.location.shared_by_affected] == [("station_code", "S70")]
    check_evidence(tmp_path / f"{run.incident_id}.json")

    # The same incident with another code: the answer must come from the data.
    with settings.connect() as conn:
        for table, column in (("stations", "station_code"), ("raw_scans", "station_code")):
            conn.execute(f"UPDATE {table} SET {column} = 'Q12' WHERE {column} = 'S70'")
        pipeline.run(conn)
    again = run_it(tmp_path)
    assert again.incident_id != run.incident_id
    assert again.location.first_bad_step == "fct_on_time"
    assert [(s.field, s.value) for s in again.location.shared_by_affected] == [("station_code", "Q12")]


def cited_ids(value) -> list[str]:
    """Every evidence ID used anywhere in the report."""
    if isinstance(value, list):
        return [i for item in value for i in cited_ids(item)]
    if isinstance(value, dict):
        own = value.get("evidence_ids", []) + ([value["evidence_id"]] if "evidence_id" in value else [])
        return own + [i for item in value.values() for i in cited_ids(item)]
    return []


def check_evidence(path: Path) -> None:
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["complete"]
    known = {e["evidence_id"]: e for e in saved["evidence"]}
    cited = cited_ids({key: value for key, value in saved.items() if key != "evidence"})
    assert set(cited) == set(known)
    assert all(e["request"] and e["result_sha256"] == result_hash(e["result"]) for e in known.values())
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"T\d{13}|postgresql://", text)    # no tracking numbers or logins


def test_refuses_a_login_that_can_write():
    with pytest.raises(PlatformError, match="can write"):
        MiniFedexConnector(settings.PIPELINE_URL)


class FakeConnector:
    """Weekly values only, newest last."""
    def __init__(self, values):
        self.values = values

    def metric_history(self, metric, days):
        last = date(2030, 1, 8)
        weeks = len(self.values) - 1
        return Fact("fake", "none", [{"day": (last - timedelta(weeks=weeks - n)).isoformat(), "value": v}
                                     for n, v in enumerate(self.values)])


@pytest.mark.parametrize("values, expected", [
    ([96.0] * 8 + [94.1], "normal"),            # score 3.8
    ([96.0] * 8 + [93.0], "incident"),
    ([90, 94, 98, 91, 99, 92, 97, 95, 88], "normal"),   # a big change, but the past is just as noisy
    ([96.0] * 3 + [50.0], "uncertain"),         # too little history
])
def test_detect_rules(values, expected, tmp_path):
    assert detect(FakeConnector(values), EvidenceLog(tmp_path), "x").status == expected


def test_severity_rules():
    assert [severity(p, 0) for p in (20, 19.9, 5, 4.9)] == ["S1", "S2", "S2", "S3"]
    assert [severity(1, n, 10) for n in (9, 10)] == ["S3", "S1"]
    assert severity(9, None) == "S2"


def test_nothing_shared_when_every_group_gets_worse():
    today = date(2030, 1, 8)
    rows = [{"day": (today - timedelta(weeks=w)).isoformat(), "field": "f", "value": v,
             "records": 100, "bad": 30 if w == 0 else 3, "priority_bad": 0}
            for w in range(9) for v in "abcd"]
    assert find_shared(rows, today) == ([], None)


def test_faultline_has_no_forbidden_knowledge():
    words = ["injector", "S70", "station_alias", r"CHG-\d", "PIPELINE_DB_URL", "pipeline:pipeline", *faults.FAULTS]
    files = [f for f in CODE.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    assert len(files) > 5
    for file in files:
        text = file.read_text(encoding="utf-8", errors="replace" if file.suffix == ".woff2" else "strict")     # the page's font is not text
        for word in words:
            assert not re.search(word, text, re.IGNORECASE), f"{file} contains {word}"
        if file.suffix == ".py":
            for node in ast.walk(ast.parse(text)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                assert not any(n.split(".")[0] == "mini_fedex" for n in names), f"{file} imports the platform"


def test_engine_has_no_platform_words():
    for file in (CODE / "engine").glob("*.py"):
        assert not re.search(r"station|parcel|healthcare|on_time", file.read_text(encoding="utf-8"), re.IGNORECASE), file
