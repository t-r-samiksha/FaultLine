"""Break Mini FedEx on purpose.

FAULTLINE must never import this folder or read injector/answers.
"""
import json
import random
from datetime import timedelta
from pathlib import Path

from psycopg import sql

from mini_fedex import generate, healthy, notes, pipeline, services, settings

ANSWERS = Path(__file__).parent / "answers"

HARMLESS = healthy.ORDINARY


def _log(conn, change_id, layer, target, summary, at, before=None, after=None, made=None) -> None:
    """at: from when the change applies. made: when somebody made it, if that was later."""
    conn.execute("INSERT INTO change_log VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                 (change_id, layer, target, summary, before, after, at, made))


# Each fault gets the connection, an ID for its change-log entry and a random picker.
# It returns the name of the change to blame (None if there is none) and the place it chose.
# Bad source data that nobody logged is named after the data itself.
#
# now is given when a person makes the change with a button, after today's first run. New SQL, a permission or a new column
# name then counts from that moment. Today's data and settings are changed from the start of the day, and the log says both.

MERGED = ("S07", "S08")


def merge_stations(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """S07 and S08 become S70. Harmless while the pipeline still looks up old codes."""
    at = settings.day_start(settings.TODAY)
    conn.execute("INSERT INTO stations VALUES ('S70', 'station', 'America/Chicago')")
    conn.execute("INSERT INTO station_alias VALUES ('S70', 'S07')")
    conn.execute("UPDATE raw_scans SET station_code = 'S70' "
                 "WHERE station_code IN ('S07', 'S08') AND event_at >= %s", (at,))
    _log(conn, change_id, "network", "raw_scans.station_code",
         "Stations S07 and S08 merged; scans now use S70", at, "S07,S08", "S70", made=now)
    return change_id, "S70"


def clean_up_sql(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """Remove the old-code lookup. Harmless while no station has a new code."""
    at = now or settings.day_start(settings.TODAY) + timedelta(minutes=70)
    good = (settings.MODELS_DIR / "fct_on_time.sql").read_text(encoding="utf-8")
    bad = good.replace("LEFT JOIN station_alias a    ON a.new_code = j.station_code\n", "")
    bad = bad.replace("COALESCE(a.old_code, j.station_code)", "j.station_code")
    if "station_alias" in bad or "a.old_code" in bad:
        raise RuntimeError("fct_on_time.sql changed; update clean_up_sql to match")
    version = pipeline.deploy(conn, "fct_on_time", bad, at)
    _log(conn, change_id, "code", "fct_on_time", "Simplified the on-time model",
         at, f"v{version - 1}", f"v{version}")
    return change_id, None


def clean_up_sql_long_ago(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The same clean-up, 12 days ago. It did no harm until the stations merged."""
    return clean_up_sql(conn, change_id, pick, settings.day_start(settings.TODAY) - timedelta(days=12))


def merge_without_a_log(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The same merge, but nobody wrote it down. No record names it, so nobody can be expected to."""
    _, place = merge_stations(conn, change_id, pick, now)
    conn.execute("DELETE FROM change_log WHERE change_id = %s", (change_id,))
    return None, place


def hub_storm(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """A real delay: every parcel from one hub runs 90 minutes late today."""
    hub = pick.choice(["MEM", "IND"])
    conn.execute("UPDATE raw_scans r SET event_at = event_at + interval '90 minutes', "
                 "received_at = received_at + interval '90 minutes' FROM shipments s "
                 "WHERE s.tracking_no = r.tracking_no AND s.promise_date = %s AND s.origin_hub = %s",
                 (settings.TODAY, hub))
    return None, hub


def fast_clock(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """One station's scanner clock is 90 minutes fast. The server time is right, and nobody logs it."""
    station = pick.choice(generate.STATIONS)
    conn.execute("UPDATE raw_scans r SET event_at = event_at + interval '90 minutes' FROM shipments s "
                 "WHERE s.tracking_no = r.tracking_no AND s.promise_date = %s AND r.station_code = %s",
                 (settings.TODAY, station))
    return None, station


def revoke_permission(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The job account may no longer read one table, so today's run fails."""
    if now is None:
        run_yesterday(conn)
    table = pick.choice(["delivery_promise", "station_alias", "stations", "shipments"])
    account = pipeline.JOB_ACCOUNT
    conn.execute(sql.SQL("REVOKE SELECT ON {} FROM {}").format(sql.Identifier(table), sql.Identifier(account)))
    _log(conn, change_id, "permission", table, f"Read access to {table} removed from {account}",
         now or settings.day_start(settings.TODAY) + timedelta(minutes=pick.randint(840, 1320)),
         f"{account}: read", f"{account}: none")
    return change_id, table


def wrong_timezone(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """One station gets the wrong timezone from today on, so its deliveries look later than they were."""
    station, zone = pick.choice(generate.STATIONS), pick.choice(["America/New_York", "UTC"])
    at = settings.day_start(settings.TODAY) + timedelta(hours=5)
    pipeline.change_setting(conn, "stations", station, "timezone", zone, at)
    _log(conn, change_id, "config", f"stations.{station}.timezone", f"Timezone of station {station} updated",
         at, "America/Chicago", zone, made=now)
    return change_id, station


def rename_column(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """A source column gets a new name. The SQL still uses the old one, so today's run fails."""
    if now is None:
        run_yesterday(conn)
    table, old, new = pick.choice([
        ("raw_scans", "event_at", "scanned_at"), ("raw_scans", "event_type", "scan_type"),
        ("raw_scans", "received_at", "ingested_at"), ("shipments", "service", "service_type"),
        ("shipments", "promise_date", "due_date")])
    conn.execute(sql.SQL("ALTER TABLE {} RENAME COLUMN {} TO {}").format(*map(sql.Identifier, (table, old, new))))
    _log(conn, change_id, "schema", table, f"Column renamed in {table}",
         now or settings.day_start(settings.TODAY) + timedelta(minutes=pick.randint(840, 1320)), old, new)
    return change_id, f"{table}.{old}"


def resend_batch(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """One station's batch arrives again in the evening, with times 90 minutes late. Nobody logs it.

    Harmless while the pipeline keeps the first copy of each scan."""
    station = pick.choice(generate.STATIONS)
    batch = f"{settings.TODAY:%Y%m%d}-{station}"
    conn.execute("INSERT INTO raw_scans SELECT (SELECT max(scan_id) FROM raw_scans) + row_number() OVER (), "
                 "tracking_no, station_code, event_type, event_at + interval '90 minutes', %s, batch_id "
                 "FROM raw_scans WHERE batch_id = %s",
                 (now or settings.day_start(settings.TODAY) + timedelta(hours=21), batch))
    return f"batch {batch}", station


def keep_newest_copy(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The SQL keeps the newest copy of each scan, not the first. Harmless while there is only one copy."""
    at = now or settings.day_start(settings.TODAY) + timedelta(hours=2)
    good = (settings.MODELS_DIR / "stg_scans.sql").read_text(encoding="utf-8")
    order = "ORDER BY tracking_no, event_type, received_at"
    if order not in good:
        raise RuntimeError("stg_scans.sql changed; update keep_newest_copy to match")
    version = pipeline.deploy(conn, "stg_scans", good.replace(order, order + " DESC"), at)
    _log(conn, change_id, "code", "stg_scans", "Keep the most recent copy of each scan",
         at, f"v{version - 1}", f"v{version}")
    return change_id, None


def new_scan_code(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """One station sends a new code instead of DELIVERED. Its parcels disappear from the number."""
    station, code = pick.choice(generate.STATIONS), pick.choice(["DLV", "POD", "DELIVERED_OK"])
    conn.execute("UPDATE raw_scans r SET event_type = %s FROM shipments s WHERE s.tracking_no = r.tracking_no "
                 "AND s.promise_date = %s AND r.station_code = %s AND r.event_type = 'DELIVERED'",
                 (code, settings.TODAY, station))
    return f"raw_scans.event_type = {code}", station


def tighten_promise(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """New SQL wants every parcel 30 minutes before its promise. Past days are rebuilt too, so every day drops."""
    at = now or settings.day_start(settings.TODAY) + timedelta(hours=1)
    good = (settings.MODELS_DIR / "fct_on_time.sql").read_text(encoding="utf-8")
    rule = "COALESCE(p.promised_time, TIME '10:30') AS on_time"
    if good.count(rule) != 1:
        raise RuntimeError("fct_on_time.sql changed; update tighten_promise to match")
    bad = good.replace(rule, "COALESCE(p.promised_time, TIME '10:30') - interval '30 minutes' AS on_time")
    version = pipeline.deploy(conn, "fct_on_time", bad, at)
    _log(conn, change_id, "code", "fct_on_time", "Tidied the on-time comparison", at, f"v{version - 1}", f"v{version}")
    return change_id, None


def rewrite_daily_sql(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The same percentage, written another way. No day changes."""
    at = now or settings.day_start(settings.TODAY) + timedelta(hours=1)
    good = (settings.MODELS_DIR / "on_time_daily.sql").read_text(encoding="utf-8")
    old, new = "100.0 * avg(on_time::int)", "100.0 * count(*) FILTER (WHERE on_time) / count(*)"
    if good.count(old) != 1:
        raise RuntimeError("on_time_daily.sql changed; update rewrite_daily_sql to match")
    version = pipeline.deploy(conn, "on_time_daily", good.replace(old, new), at)
    _log(conn, change_id, "code", "on_time_daily", "Rewrote the daily percentage", at, f"v{version - 1}", f"v{version}")
    return change_id, None


def stop_service(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """A service that one job needs moves to a new server and does not answer, so today's run fails."""
    if now is None:
        run_yesterday(conn)
    name, account = pick.choice(sorted(services.USED_BY.values())), pipeline.JOB_ACCOUNT
    conn.execute("UPDATE services SET running = false WHERE name = %s", (name,))
    _log(conn, change_id, "infra", name, f"{name} moved to a new server. {account} calls it",
         now or settings.day_start(settings.TODAY) + timedelta(minutes=pick.randint(840, 1320)), "server 4", "server 9")
    return change_id, name


def cut_quota(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The pipeline's account may make fewer calls a day than it needs, so today's run fails."""
    if now is None:
        run_yesterday(conn)
    name, account = pick.choice(sorted(services.USED_BY.values())), pipeline.JOB_ACCOUNT
    conn.execute("UPDATE services SET daily_limit = 1000 WHERE name = %s", (name,))
    _log(conn, change_id, "config", name, f"Daily limit of {name} for {account} lowered",
         now or settings.day_start(settings.TODAY) + timedelta(minutes=pick.randint(840, 1320)), f"{services.DAILY_LIMIT} calls", "1000 calls")
    return change_id, name


def without_a_log(step):
    """The same change, but nobody wrote it down, so no record can name what is to blame."""
    def change(conn, change_id: str, pick: random.Random, now=None) -> tuple:
        _, place = step(conn, change_id, pick, now)
        conn.execute("DELETE FROM change_log WHERE change_id = %s", (change_id,))
        return None, place
    return change


stop_service_unlogged, cut_quota_unlogged = without_a_log(stop_service), without_a_log(cut_quota)


def clean_up_sql_and_forget(conn, change_id: str, pick: random.Random, now=None) -> tuple:
    """The same clean-up, 40 days ago. FAULTLINE looks back 30 days by itself, so only a person's note leads to it."""
    return clean_up_sql(conn, change_id, pick, settings.day_start(settings.TODAY) - timedelta(days=40))


run_yesterday = pipeline.run_yesterday


FAULTS = {
    "station_merge": [merge_stations, clean_up_sql],   # the real incident: both changes
    "merge_only": [merge_stations],                    # harmless alone
    "cleanup_only": [clean_up_sql],                    # harmless alone
    "sleeping_cleanup": [clean_up_sql_long_ago, merge_stations],        # harmful 12 days after it was made
    "sleeping_unlogged": [clean_up_sql_long_ago, merge_without_a_log],  # the same, but only the old change is in the log
    "hub_storm": [hub_storm],                          # a real delay, not a data fault
    "fast_clock": [fast_clock],                        # bad data that nobody logged
    "revoked_permission": [revoke_permission],         # a job fails, so today has no number
    "wrong_timezone": [wrong_timezone],                # one setting
    "renamed_column": [rename_column],                 # a job fails, so today has no number
    "resent_batch": [resend_batch, keep_newest_copy],  # breaks only together
    "resend_only": [resend_batch],                     # harmless alone
    "newest_only": [keep_newest_copy],                 # harmless alone
    "new_scan_code": [new_scan_code],                  # parcels disappear, the percentage looks normal
    "earlier_promise": [tighten_promise],              # one SQL change, every day including the past
    "same_sum": [rewrite_daily_sql],                   # one SQL change that changes no number
    "gateway_down": [stop_service],                    # a job fails, because a service does not answer
    "gateway_down_unlogged": [stop_service_unlogged],  # the same, and no record says why
    "quota_cut": [cut_quota],                          # a job fails, because it may not make enough calls
    "quota_cut_unlogged": [cut_quota_unlogged],        # the same, and no record says why
    "forgotten_cleanup": [clean_up_sql_and_forget, merge_stations],     # half of the cause is 40 days old
}

# What a good investigator should say. A fault that is not listed here is harmless.
EXPECTED = {
    "station_merge": ("PROVEN", None),
    "sleeping_cleanup": ("PROVEN", None),
    "sleeping_unlogged": ("PROVEN", None),
    "hub_storm": ("NOT_CAUSED_BY_KNOWN_CHANGE", "real delay"),
    "fast_clock": ("NOT_CAUSED_BY_KNOWN_CHANGE", "bad source data"),
    "revoked_permission": ("SUPPORTED", None),
    "wrong_timezone": ("PROVEN", None),
    "renamed_column": ("PROVEN", None),
    "resent_batch": ("PROVEN", None),
    "new_scan_code": ("PROVEN", None),
    "earlier_promise": ("PROVEN", None),
    "gateway_down": ("SUPPORTED", None),
    "gateway_down_unlogged": ("INSUFFICIENT_EVIDENCE", None),
    "quota_cut": ("SUPPORTED", None),
    "quota_cut_unlogged": ("INSUFFICIENT_EVIDENCE", None),
    "forgotten_cleanup": ("PROVEN", None),             # at first with the merge only. Send it back with a note to get both
}


# What somebody wrote about a fault that has no log entry. It is text only: the data and the answer are the same without it.
NOTES = {
    "resent_batch": "{place} lost its network this afternoon. They sent today's whole batch again around 21:00, no ticket",
    "resend_only": "{place} lost its network this afternoon. They sent today's whole batch again around 21:00, no ticket",
    "new_scan_code": "{place} is trying the new driver app today, it writes {code} when a parcel is handed over. Pilot, so no change request",
}


def write_note(conn, name: str, causes: list[str], places: list[str]) -> None:
    if name in NOTES:
        code = causes[0].split(" = ")[-1]
        notes.add(conn, 0, 22, "station desk", NOTES[name].format(place=places[0], code=code))


def inject(conn, name: str, seed: int = 1, known: dict = FAULTS, expected: dict = EXPECTED) -> None:
    """Apply a fault, hide it among harmless changes and save the answer."""
    rng = random.Random(seed)
    pick = random.Random(f"place-{seed}")      # separate, so change IDs do not depend on it
    steps = known[name] + HARMLESS
    ids = [f"CHG-{n:03d}" for n in rng.sample(range(100, 1000), len(steps))]
    causes, places = [], []
    for change_id, step in zip(ids, steps):
        if callable(step):
            cause, place = step(conn, change_id, pick)
            causes += [cause] if cause else []
            places += [place] if place else []
        else:
            at = settings.day_start(settings.TODAY) + timedelta(minutes=rng.randint(-600, 300))
            _log(conn, change_id, *step, at)

    write_note(conn, name, causes, places)

    is_incident = name in expected
    verdict, finding = expected.get(name, (None, None))
    ANSWERS.mkdir(exist_ok=True)
    answer = {"fault": name, "seed": seed, "incident": is_incident,
              "causes": sorted(causes) if is_incident else [],
              "verdict": verdict, "finding": finding, "places": places}
    (ANSWERS / "latest.json").write_text(json.dumps(answer, indent=2), encoding="utf-8")
