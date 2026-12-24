"""Break Demo Courier on purpose.

FAULTLINE must never import this folder or read injector/answers.
"""
import json
import random
from datetime import timedelta
from pathlib import Path

from demo_courier import pipeline, settings

ANSWER = Path(__file__).parent / "answers" / "demo_courier_latest.json"

HARMLESS = [
    ("servers", "nightly pipeline", "Moved to a larger server"),
    ("servers", "archive", "Weekly archive now starts at 02:00"),
    ("access", "staff logins", "Quarterly password change"),
    ("rule", "pager", "Out-of-hours contact list updated"),
]


def _release(conn, release_no, kind, touches, note, at, was=None, became=None) -> None:
    conn.execute("INSERT INTO releases VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 (release_no, kind, touches, note, was, became, at))


def _early_today(pick: random.Random):
    """Before the first visit of the day, which is at 07:00."""
    return settings.midnight(settings.TODAY) + timedelta(minutes=pick.randint(0, 360))


def _change_rule(conn, release_no, pick, rule, value, note) -> None:
    at = _early_today(pick)
    was = pipeline.change_rule(conn, rule, value, at)
    _release(conn, release_no, "rule", rule, note, at, was, value)


def _change_sql(conn, release_no, pick, step, old, new, note) -> None:
    at, good = _early_today(pick), settings.step_sql(step)
    if good.count(old) != 1:
        raise RuntimeError(f"{step}.sql changed; update this fault to match")
    was = pipeline.newest_build(conn, step)[0]
    became = pipeline.deploy(conn, step, good.replace(old, new), at)
    _release(conn, release_no, "sql", step, note, at, was, became)


# Each fault gets the connection, an ID for its release note and a random picker.

def stop_counting_lockers(conn, release_no: str, pick: random.Random) -> None:
    """From today, a parcel left in a locker no longer counts as delivered. Past days keep the old rule."""
    _change_rule(conn, release_no, pick, "counts_as_delivered/LOCKER", "no", "Locker rule reviewed")


def shorten_visit_window(conn, release_no: str, pick: random.Random) -> None:
    """From today, only taps within 2 minutes are one visit, so a correction no longer joins the first tap.

    Harmless while the SQL leaves out corrected taps."""
    _change_rule(conn, release_no, pick, "visit_window_minutes", "2", "Visit window tuned")


def keep_corrected_taps(conn, release_no: str, pick: random.Random) -> None:
    """The SQL keeps taps that were corrected. Harmless while the visit window joins them to the right one."""
    _change_sql(conn, release_no, pick, "clean_taps", "\nWHERE NOT corrected", "", "Simplified the tap clean-up")


def stop_counting_neighbours(conn, release_no: str, pick: random.Random) -> None:
    """New SQL ignores deliveries to a neighbour. Past days are rebuilt too, so every day drops together."""
    _change_sql(conn, release_no, pick, "visit_results", "r.delivered AS first_time",
                "r.delivered AND v.outcome <> 'NEIGHBOUR' AS first_time", "Tidied the visit results")


FAULTS = {
    "locker_rule": [stop_counting_lockers],                     # one setting, today only
    "double_tap": [shorten_visit_window, keep_corrected_taps],  # breaks only together, today only
    "window_only": [shorten_visit_window],                      # harmless alone
    "taps_only": [keep_corrected_taps],                         # harmless alone
    "neighbour_sql": [stop_counting_neighbours],                # one SQL change, every day including the past
}
HARMLESS_ALONE = {"window_only", "taps_only"}


def inject(conn, name: str, seed: int = 1) -> None:
    """Apply a fault, hide it among harmless releases and save the answer."""
    rng, pick = random.Random(seed), random.Random(f"place-{seed}")
    steps = FAULTS[name] + HARMLESS
    ids = [f"REL-{n}" for n in rng.sample(range(1000, 10000), len(steps))]
    for release_no, step in zip(ids, steps):
        if callable(step):
            step(conn, release_no, pick)
        else:
            _release(conn, release_no, *step, settings.midnight(settings.TODAY) + timedelta(minutes=rng.randint(-600, 1200)))

    incident = name not in HARMLESS_ALONE
    ANSWER.parent.mkdir(exist_ok=True)
    ANSWER.write_text(json.dumps({
        "fault": name, "seed": seed, "incident": incident,
        "causes": sorted(ids[:len(FAULTS[name])]) if incident else [],
        "verdict": "PROVEN" if incident else None,
        "past_days_shifted": name == "neighbour_sql"}, indent=2), encoding="utf-8")
