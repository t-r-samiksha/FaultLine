"""The buttons of the Demo controls page. Each one makes the same real change as `python manage.py break`, but after today's
first run. The answers stay in a schema that FAULTLINE's login cannot open."""
import json
import random
from dataclasses import dataclass

from psycopg.rows import tuple_row

from injector import faults
from mini_fedex import healthy, pipeline

from .data import Refused, reading


@dataclass
class Problem:
    title: str          # what the button says
    story: str          # what happens in the company
    steps: list         # the functions that do it
    fault: str          # its name in the injector, which knows the right answer
    needs: tuple = ()   # what may be in place already


TEAM_A, TEAM_B = "merge", "cleanup"
PROBLEMS = {
    TEAM_A: Problem("Merge two stations", "Stations S07 and S08 join and send one new code, S70.", [faults.merge_stations], "station_merge", (TEAM_B,)),
    TEAM_B: Problem("Tidy up the SQL", "Someone removes a lookup that seems to do nothing.", [faults.clean_up_sql], "station_merge", (TEAM_A,)),
    "storm": Problem("Storm at a hub", "Every parcel of one hub really is 90 minutes late.", [faults.hub_storm], "hub_storm"),
    "clock": Problem("Scanner clock wrong", "The scanners of one station run 90 minutes fast.", [faults.fast_clock], "fast_clock"),
    "column": Problem("Column renamed", "A source column gets a new name, so a job fails.", [faults.rename_column], "renamed_column"),
    "permission": Problem("Permission removed", "The pipeline may no longer read one table, so a job fails.", [faults.revoke_permission], "revoked_permission"),
    "batch": Problem("Batch sent twice", "A station sends its scans again with wrong times, and new SQL keeps the newest copy.",
                     [faults.resend_batch, faults.keep_newest_copy], "resent_batch"),
    "timezone": Problem("Wrong timezone", "One station gets the timezone of another place.", [faults.wrong_timezone], "wrong_timezone"),
    "sleeping": Problem("Wake a sleeping change", "The SQL was tidied up 12 days ago and nothing happened. Today two stations merge.",
                        [faults.clean_up_sql_long_ago, faults.merge_stations], "sleeping_cleanup"),
    "unlogged": Problem("Merge that nobody logged", "The same sleeping change. But today nobody writes down that the stations merged.",
                        [faults.clean_up_sql_long_ago, faults.merge_without_a_log], "sleeping_unlogged"),
    "service": Problem("Service does not answer", "A service that the pipeline calls moves to a new server and does not answer.", [faults.stop_service], "gateway_down"),
    "service_unlogged": Problem("Service does not answer, not logged", "The same, but nobody writes down that the service moved.",
                                [faults.stop_service_unlogged], "gateway_down_unlogged"),
    "quota": Problem("Limit used up", "The pipeline may make fewer calls to a service than it needs, so a job fails.", [faults.cut_quota], "quota_cut"),
    "quota_unlogged": Problem("Limit used up, not logged", "The same, but nobody writes down that the limit was lowered.",
                              [faults.cut_quota_unlogged], "quota_cut_unlogged"),
}
# Three that have no button of their own, so a surprise is not always one of the list above.
HIDDEN = {
    "both_teams": Problem("Two teams, one problem", "Two stations were merged, and someone removed the lookup for their old codes.",
                          [faults.merge_stations, faults.clean_up_sql], "station_merge"),
    "code": Problem("New scan code", "One station sends a new code instead of DELIVERED, so its parcels disappear.", [faults.new_scan_code], "new_scan_code"),
    "strict": Problem("Stricter comparison", "New SQL counts a parcel as late 30 minutes before its promise.", [faults.tighten_promise], "earlier_promise"),
}
SINGLE = [name for name in PROBLEMS if name not in (TEAM_A, TEAM_B)]
SURPRISES = SINGLE + list(HIDDEN)
SEEDS = (1, 2, 3)       # which station or column it hits. Every surprise was tested with each of these


def in_place(conn) -> list[dict]:
    """What the buttons did since the last reset, oldest first."""
    if not healthy.exists(conn):
        return []
    return [{"name": n, "secret": s, "answer": a} for n, s, a in
            conn.execute(f"SELECT name, secret, answer FROM {healthy.PRIVATE}.problems ORDER BY number").fetchall()]


def state() -> list[dict]:
    with reading() as conn:
        conn.row_factory = tuple_row
        return in_place(conn)


def possible(name: str, done: list[dict]) -> bool:
    """Only combinations that were tested: one problem at a time, or the two teams in either order."""
    allowed = PROBLEMS[name].needs if name in PROBLEMS else ()
    return all(d["name"] in allowed and not d["secret"] for d in done)


def new_id(conn) -> str:
    used = {row[0] for row in conn.execute("SELECT change_id FROM change_log")}
    return random.choice([i for i in (f"CHG-{n}" for n in range(100, 1000)) if i not in used])


def cause(name: str, seed: int = 1, secret: bool = False):
    """Returns the work: make the change in the database and write down the true answer."""
    problem = (PROBLEMS | HIDDEN)[name]

    def change(conn) -> None:
        if not healthy.exists(conn):
            raise ValueError("Press Back to healthy first, so there is a healthy start to go back to")
        if not possible(name, in_place(conn)):
            raise ValueError("Another problem is in place. Go back to healthy first")
        pick, causes, places = random.Random(f"place-{seed}"), [], []
        for step in problem.steps:
            blamed, place = step(conn, new_id(conn), pick, pipeline.now(conn))
            causes += [blamed] if blamed else []
            places += [place] if place else []
        faults.write_note(conn, problem.fault, causes, places)
        verdict, finding = faults.EXPECTED[problem.fault]
        conn.execute(f"INSERT INTO {healthy.PRIVATE}.problems (name, secret, answer) VALUES (%s, %s, %s)", (name, secret, json.dumps(
            {"title": problem.title, "story": problem.story, "causes": causes, "place": places[0] if places else None, "verdict": verdict, "finding": finding})))
    return change


def surprise() -> tuple[str, int]:
    return random.choice(SURPRISES), random.choice(SEEDS)


def check(name: str) -> Problem:
    if name not in PROBLEMS:
        raise Refused("There is no such button")
    if not possible(name, state()):
        raise Refused("Another problem is in place. Go back to healthy first")
    return PROBLEMS[name]
