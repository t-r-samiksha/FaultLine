"""Investigate an incident again, because an engineer sent it back with a note.

faultline again INC-0007 --name "Asha" --note "The lookup in order_results was removed about six weeks ago"

The note only chooses what is tested. Our code looks for the changes it points to in the company's own records, the sandbox tests them, and
the same fixed rules decide. This works without the AI. The earlier report is kept in runs/earlier/.
"""
import argparse
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from faultline.assistant import match, midnight, sentences, words
from faultline.connectors.base import Fact, PlatformError
from faultline.engine.evidence import FILE_LOCK, EvidenceLog
from faultline.engine.suspects import LOOK_BACK_FOR_A_NOTE
from faultline.env import load_env
from faultline.formats import EarlierResult, Investigation, NotedChange, SentBack
from faultline.investigate import RUNS, investigate, show
from faultline.llm.client import LLMClient
from faultline.load import ConnectorProblem, connector_of
from faultline.security.masking import mask

MAX_ROUNDS = 3
MAX_CHANGES = 5         # that one note can point to


class CannotLookAgain(Exception):
    """The message says why. No round was used."""


def pointed_to(note: str, rows: list[dict]) -> list[dict]:
    """The recorded changes that a note is about. By its ID, by the exact name of what it changed, or by the same rule as for team notes."""
    said, found = {w.lower() for w in re.findall(r"[\w.-]+", note)} | {w.lower() for w in words(note)}, []
    said |= {w.strip(".-") for w in said}
    for row in rows:
        parts = [part.lower() for part in re.split(r"[./]", row["target"])]
        # A step called "arrivals" has no underscore. A setting of one place is meant when the note names both the place and the setting.
        if has_id(note, row["ref"]) or {part for part in parts if "_" in part} & said or set(parts[1:] or parts) <= said:
            found.append(row)
    for text in sentences(note):
        # Written long after the change, so the time says nothing here. Every row is compared as if it had just happened.
        row = match(text, datetime.now(timezone.utc), [row | {"effective_at": datetime.now(timezone.utc).isoformat()} for row in rows])
        found += [r for r in rows if row and r["ref"] == row["ref"]]
    exact = [row for row in found if has_id(note, row["ref"])]
    return list({row["ref"]: row for row in exact or found}.values())


def has_id(note: str, ref: str) -> bool:
    """The whole ID, so that a short ID is not found inside a longer one."""
    return bool(re.search(rf"(?<![\w-]){re.escape(ref)}(?![\w-])", note, re.IGNORECASE))


def prepare(connector, report: Investigation, note: str, name: str) -> tuple[SentBack, Fact]:
    """Everything that can go wrong without starting: too many rounds, a newer pipeline run, or a note that points to nothing."""
    if len(report.earlier) >= MAX_ROUNDS:
        raise CannotLookAgain(f"This incident was already investigated again {MAX_ROUNDS} times. That is the limit")
    if not report.complete or report.verdict is None:
        raise CannotLookAgain("Only a finished investigation of a wrong number can be sent back")
    newest = connector.last_run()
    if report.run_key and newest and newest.key != report.run_key:
        raise CannotLookAgain("The pipeline has run again since. That run has its own investigation")
    start = midnight(report.detection.day)
    fact = connector.changes(start - LOOK_BACK_FOR_A_NOTE, start + timedelta(days=2))
    more = getattr(connector, "other_changes", lambda *_: [])(start - LOOK_BACK_FOR_A_NOTE, start + timedelta(days=2))
    rows = pointed_to(note, [row for one in [fact, *more] for row in one.result])
    if not rows:
        raise CannotLookAgain("The note points to no change in the company's records, so there is nothing new to test. "
                              "Name a change ID, a step, a table or a setting")
    if len(rows) > MAX_CHANGES:
        raise CannotLookAgain(f"The note fits {len(rows)} changes. Name one, for example {rows[0]['ref']}")
    return SentBack(round=len(report.earlier) + 1, note=mask(note), name=mask(name), at=datetime.now(timezone.utc),
                    points_to=[NotedChange(change_ref=mask(row["ref"]), summary=mask(row["summary"])) for row in rows]), fact


def start(folder: Path, report: Investigation, asked: SentBack, on_step=None) -> EvidenceLog:
    """Keep the earlier report, and open a new one under the same ID."""
    kept = keep_path(folder, report.incident_id, asked.round)
    kept.parent.mkdir(exist_ok=True)
    path = folder / f"{report.incident_id}.json"
    with FILE_LOCK:
        kept.write_bytes(path.read_bytes())
    causes = [s.summary for s in report.suspects if s.suspect_id in report.verdict.cause_ids]
    return EvidenceLog.again(path, Investigation(
        incident_id=report.incident_id, sent_back=asked, earlier=report.earlier + [EarlierResult(
            round=asked.round - 1, verdict=report.verdict.verdict.value, causes=causes, file=f"earlier/{kept.name}")]), on_step)


def keep_path(folder: Path, incident_id: str, round_number: int) -> Path:
    return folder / "earlier" / f"{incident_id}-{round_number - 1}.json"


def put_back(folder: Path, report: dict) -> bool:
    """After a round that did not finish: the earlier report counts again. False when there is none."""
    asked = report.get("sent_back")
    kept = keep_path(folder, report["incident_id"], asked["round"]) if asked else None
    if not kept or not kept.exists():
        return False
    with FILE_LOCK:
        os.replace(kept, folder / f"{report['incident_id']}.json")
    return True


def look_again(connector, log: EvidenceLog, metric: str, **options) -> Investigation:
    """The whole investigation, from the start. The note is in the report, but not in its evidence: it only chose what is tested."""
    asked = log.run.sent_back
    log.trace.rule("sent_back", round=asked.round, points_to=[c.change_ref for c in asked.points_to])
    return investigate(connector, metric, log=log, **options)


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate an incident again with an engineer's note")
    parser.add_argument("incident_id")
    parser.add_argument("--note", required=True)
    parser.add_argument("--name", required=True, help="who sends it back. It is saved, and not verified")
    args = parser.parse_args()
    path = RUNS / f"{args.incident_id}.json"
    if not re.fullmatch(r"INC-\d{4,9}", args.incident_id) or not path.exists():
        sys.exit("No such incident in runs/")
    report = Investigation.model_validate_json(path.read_text(encoding="utf-8"))
    if report.platform == "files":
        sys.exit("This incident came from files. Add what is missing to the files, and open them again")
    load_env()
    try:
        with connector_of(report)() as connector:
            asked, _ = prepare(connector, report, args.note, args.name)
            log = start(RUNS, report, asked)
            try:
                run = look_again(connector, log, connector.main_metric, llm=LLMClient.from_env())
            except BaseException:
                put_back(RUNS, log.run.model_dump(mode="json"))
                raise
    except (ConnectorProblem, CannotLookAgain, PlatformError) as error:
        sys.exit(str(error))
    show(run)


if __name__ == "__main__":
    main()
