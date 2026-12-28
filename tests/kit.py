"""What many tests share: load the ferry company with a fault, investigate it, and read the answer."""
import json
import re
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

import fleet
from faultline.connectors.base import Fact
from faultline.engine.detect import same_weekdays
from faultline.engine.evidence import EvidenceLog, result_hash
from faultline.engine.replay import replay
from faultline.formats import Detection, Suspect
from faultline.investigate import investigate
from faultline.sandbox import SandboxError
from fleet import READER_URL, TODAY, Fleet
from fleet_faults import load

CODE = Path(__file__).parent.parent / "faultline"
METRIC = "in_time_pct"
NO_SANDBOX = "postgresql://sandbox:sandbox@127.0.0.1:1/sandbox"
__all__ = ["load", "fleet", "Fleet", "READER_URL", "TODAY"]


def change(*statements: str, rerun: bool = False) -> None:
    """What the company, or an accident, does to its own database."""
    with fleet.connect() as conn:
        for statement in statements:
            conn.execute(statement)
        if rerun:
            fleet.run(conn)


@contextmanager
def saved_copy(table: str):
    """Put a small table back afterwards."""
    change(f"CREATE TABLE fleet_ops.keep_it AS TABLE {table}")
    try:
        yield
    finally:
        change(f"TRUNCATE {table}", f"INSERT INTO {table} SELECT * FROM fleet_ops.keep_it", "DROP TABLE fleet_ops.keep_it")


def look(folder, **options):
    """One investigation. Every claim in it cites something that was retrieved."""
    with Fleet(READER_URL) as connector:
        run = investigate(connector, METRIC, folder, **options)
    check_evidence(folder / f"{run.incident_id}.json")
    return run


def blamed(run) -> list[str]:
    """The company's own IDs of the changes that we blamed."""
    return sorted(s.change_ref for s in run.suspects if run.verdict and s.suspect_id in run.verdict.cause_ids)


def answer_of(run) -> tuple:
    return run.verdict and (run.verdict.verdict, run.verdict.finding)


def story(run) -> str:
    return "\n".join(claim.text for claim in run.verdict.causal_chain)


def contents() -> dict:
    """A fingerprint of every table of the company."""
    with fleet.connect() as conn:
        names = [n for n, in conn.execute("SELECT schemaname || '.' || tablename FROM pg_tables WHERE schemaname IN ('fleet_ops', 'fleet_dwh') ORDER BY 1")]
        return {n: conn.execute(f"SELECT count(*), sum(hashtextextended(t::text, 0)) FROM {n} t").fetchone() for n in names}


def results() -> dict[str, tuple[str, str]]:
    """Every crossing that was due today, read from the company's own tables: {crossing: (class, result)}."""
    with fleet.connect() as conn:
        return {number: (kind, {None: "missing", True: "good", False: "bad"}[in_time]) for number, kind, in_time in conn.execute(
            "SELECT c.crossing, c.class, a.in_time FROM fleet_ops.crossings c LEFT JOIN fleet_dwh.arrivals a ON a.crossing = c.crossing WHERE c.due_on = %s", (TODAY,))}


def cited_ids(value) -> list[str]:
    """Every evidence ID used anywhere in the report."""
    if isinstance(value, list):
        return [i for item in value for i in cited_ids(item)]
    if isinstance(value, dict):
        own = value.get("evidence_ids", []) + ([value["evidence_id"]] if "evidence_id" in value else [])
        return own + [i for item in value.values() for i in cited_ids(item)]
    return []


def check_evidence(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    saved = json.loads(text)
    assert saved["complete"]
    known = {e["evidence_id"]: e for e in saved["evidence"]}
    assert set(cited_ids({key: value for key, value in saved.items() if key != "evidence"})) == set(known)
    assert all(e["request"] and e["result_sha256"] == result_hash(e["result"]) for e in known.values())
    assert not re.search(r"F\d{6}-\d|postgresql://", text)      # no crossing numbers or logins


class FakeConnector:
    """Weekly values only, newest last."""
    def __init__(self, values):
        self.values = values

    def metric_history(self, metric, days):
        last, weeks = date(2030, 1, 8), len(self.values) - 1
        return Fact("fake", "none", [{"day": (last - timedelta(weeks=weeks - n)).isoformat(), "value": v} for n, v in enumerate(self.values)])


# --- The search alone, with a pretend pipeline ---

DAY = date(2030, 1, 8)


def search(tmp_path, count, broken_by, fails=lambda on: False):
    """broken_by lists the sets that each break the number."""
    calls = []

    def run(on):
        calls.append(frozenset(on))
        if fails(on):
            raise SandboxError("failed")
        bad = any(needed <= on for needed in broken_by)
        return dict.fromkeys(same_weekdays(DAY), 96.0) | {DAY: 80.0 if bad else 96.0}

    suspects = [Suspect(suspect_id=f"C{n}", change_ref=f"r{n}", summary="", layer="code", target="t", effective_at="2030-01-08T00:00:00Z",
                        feeds_metric=True, replayable=True, evidence_ids=["EV-0001"]) for n in range(count)]
    detection = Detection(status="incident", metric="m", day=DAY, actual=80.0, expected=96.0, change=-16.0, evidence_ids=["EV-0001"])
    outcome = replay(suspects, run, detection, EvidenceLog(tmp_path))
    assert len(calls) == len(set(calls)) == len(outcome.runs)       # no set is run twice
    return outcome, suspects


# --- What a person at the company does with an approved patch. FAULTLINE has no login that could do this ---

def patched(before: str, patch: str) -> str:
    """Apply a normal diff of one file. Every unchanged and removed line must be exactly as the patch says."""
    lines, result, at = before.splitlines(True), [], 0
    parts = re.split(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@.*\n", patch, flags=re.MULTILINE)[1:]
    for start, body in zip(map(int, parts[::2]), parts[1::2]):
        result += lines[at:start - 1]
        at = start - 1
        for line, no_newline in re.findall(r"(.*\n)(\\ No newline at end of file\n)?", body):
            line = line[:-1] if no_newline else line
            if line[0] in " -":
                if at >= len(lines) or lines[at] != line[1:]:
                    raise ValueError("The patch does not fit, so nothing was changed")
                at += 1
            if line[0] in " +":
                result.append(line[1:])
    return "".join(result + lines[at:])


def apply_patch(conn, patch: str) -> str:
    """Deploy the patched SQL as a new version, or correct a setting from the moment on which its wrong value counts. Both are logged."""
    at = conn.execute("SELECT max(finished_at) FROM fleet_ops.runs").fetchone()[0]
    if setting := re.search(r"^\+\+\+ b/settings/fleet_ops\.settings/value/(\w+)/(\w+)$", patch, re.MULTILINE):
        before, since = conn.execute("SELECT value, valid_from FROM fleet_ops.settings WHERE harbour = %s AND name = %s ORDER BY valid_from DESC LIMIT 1", setting.groups()).fetchone()
        after = patched(f"{before}\nvalid from {since.isoformat()}\n", patch).splitlines()[0]
        conn.execute("INSERT INTO fleet_ops.settings VALUES (%s, %s, %s, %s)", (*setting.groups(), after, since + timedelta(microseconds=1)))
        fleet.log(conn, f"FIX-{at:%d%H%M}", "config", f"settings.{setting[1]}.{setting[2]}", "Applied an approved patch", at, before, after)
        return setting[1]
    found = re.search(r"^\+\+\+ b/(?:.*/)?(\w+)\.sql$", patch, re.MULTILINE)
    row = found and conn.execute("SELECT body, version FROM fleet_ops.sql_versions WHERE step = %s ORDER BY version DESC LIMIT 1", (found[1],)).fetchone()
    if not row:
        raise ValueError("This file is not a patch for a step of this pipeline, so nothing was changed")
    new = fleet.deploy(conn, found[1], patched(row[0], patch), at)
    fleet.log(conn, f"FIX-{found[1]}-{new}", "code", found[1], "Applied an approved patch", at, f"v{row[1]}", f"v{new}")
    return found[1]
