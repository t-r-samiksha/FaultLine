"""The other systems of the ferry company: its radios in MongoDB, its timetable in MySQL, and its SQL in Git. Each part has the company's side, which writes, and the
connector's side, which only reads."""
import re
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import fleet
from faultline.connectors.base import Fact, NeededRows, Undo
from faultline.connectors.code_history import CodeHistory
from faultline.connectors.mongo import MongoSystem
from faultline.connectors.mysql import MySqlSystem, in_utc
from faultline.connectors.others import WithOtherSystems
from fleet import MIDNIGHT, STEPS, TODAY, Fleet

RADIOS_OWNER, RADIOS = "mongodb://radio_owner:radio_owner@127.0.0.1:27018/radios", "mongodb://faultline_reader:reader@127.0.0.1:27018/radios"
TIMES_OWNER, TIMES = "mysql://timetable_owner:timetable_owner@127.0.0.1:3307/timetable", "mysql://faultline_reader:reader@127.0.0.1:3307/timetable"
SERVER_TIME = STEPS["trips"].replace("max(called_at) FILTER (WHERE kind = 'arrived') AS arrived_at", "max(received_at) FILTER (WHERE kind = 'arrived') AS arrived_at")
MOST = 200_000


# --- What the company does ---

def forget_radios() -> None:
    import pymongo
    with pymongo.MongoClient(RADIOS_OWNER) as client:
        db = client.get_default_database()
        for name in ("radio_settings", "radio_changes", "radio_events", "kinds_of_settings"):
            db[name].delete_many({})
        db.kinds_of_settings.insert_many([{"_id": "send_mode", "changes_fields": ["received_at"]}, {"_id": "volume", "changes_fields": []}])
        db.radio_settings.insert_many([{"_id": f"{h}-send_mode", "value": "at once"} for h in fleet.HARBOURS])


def send_in_the_evening(conn, harbour: str) -> None:
    """The radio of one harbour keeps its calls and sends them all at 21:00. The time of each call stays right."""
    import pymongo
    calls = conn.execute("SELECT k.call_no, k.called_at, k.received_at FROM fleet_ops.calls k JOIN fleet_ops.crossings c USING (crossing) WHERE c.due_on = %s AND k.harbour = %s", (TODAY, harbour)).fetchall()
    evening, at = MIDNIGHT + timedelta(hours=21), MIDNIGHT + timedelta(hours=1)
    conn.execute("UPDATE fleet_ops.calls k SET received_at = %s FROM fleet_ops.crossings c WHERE c.crossing = k.crossing AND c.due_on = %s AND k.harbour = %s", (evening, TODAY, harbour))
    with pymongo.MongoClient(RADIOS_OWNER) as client:
        db = client.get_default_database()
        db.radio_changes.insert_many([{"ticket": "RAD-7", "harbour": harbour, "setting": "send_mode", "before": "at once", "after": "in the evening", "changed_at": at},
                                      {"ticket": "RAD-8", "harbour": harbour, "setting": "volume", "before": 5, "after": 7, "changed_at": at}])
        db.radio_events.insert_many([{"call_no": n, "harbour": harbour, "send_mode": "in the evening", "made_at": made, "ready_at": ready, "sent_at": evening} for n, made, ready in calls])


def use_server_time(conn) -> None:
    """Harmless while every radio sends at once."""
    fleet.deploy(conn, "trips", SERVER_TIME, MIDNIGHT)
    fleet.log(conn, "FC-71", "code", "trips", "Use the time of our own server for arrivals", MIDNIGHT, "v1", "v2")


def timetable_owner():
    import pymysql
    return pymysql.connect(host="127.0.0.1", port=3307, user="timetable_owner", password="timetable_owner", database="timetable", autocommit=True, init_command="SET time_zone = '+00:00'")


def plan_an_hour_earlier(conn, harbour: str) -> None:
    """Somebody moves the plan of one harbour in the timetable system. The pipeline's table of crossings gets the new plan."""
    moved = [row[0] for row in conn.execute("UPDATE fleet_ops.crossings SET planned_local = planned_local - interval '60 minutes' WHERE due_on = %s AND harbour = %s RETURNING crossing", (TODAY, harbour)).fetchall()]
    with timetable_owner() as mysql, mysql.cursor() as cursor:
        cursor.execute("DROP TABLE IF EXISTS plans, plan_changes")
        cursor.execute("CREATE TABLE plans (crossing varchar(40) PRIMARY KEY, harbour varchar(10), minutes_moved int, due_on date)")
        cursor.execute("CREATE TABLE plan_changes (change_no int, ticket varchar(20), harbour varchar(10), field varchar(20), old_value varchar(20), new_value varchar(20), changed_at datetime)")
        cursor.executemany("INSERT INTO plans VALUES (%s, %s, -60, %s)", [(crossing, harbour, TODAY) for crossing in moved])
        at = in_utc(MIDNIGHT - timedelta(hours=3))
        cursor.executemany("INSERT INTO plan_changes VALUES (%s, %s, %s, %s, %s, %s, %s)", [(1, "TT-41", harbour, "minutes_moved", "0", "-60", at), (2, "TT-42", harbour, "sign_colour", "blue", "green", at)])


def write_repository(conn, folder: Path, leave_out: set[tuple[str, int]] = frozenset()) -> None:
    """Every deployed version as one commit, with the change ID in its message. leave_out: what somebody deployed by hand and never committed."""
    rows = conn.execute("""SELECT v.step, v.version, v.body, v.deployed_at, c.ref, c.summary FROM fleet_ops.sql_versions v
LEFT JOIN fleet_ops.change_log c ON c.layer = 'code' AND c.target = v.step AND c.after_ref = 'v' || v.version ORDER BY v.deployed_at, v.step, v.version""").fetchall()
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(folder)], check=True)
    stream = b"reset refs/heads/main\n"
    for step, version, text, at, ref, summary in rows:
        if (step, version) in leave_out:
            continue
        message, data = (f"{summary} ({ref})" if ref else f"Add {step}").encode(), text.encode()
        person = f"Asha Iyer <asha@example.com> {int(at.timestamp()) - 600} +0000"
        stream += f"commit refs/heads/main\nauthor {person}\ncommitter {person}\ndata {len(message)}\n".encode() + message + f"\nM 100644 inline models/{step}.sql\ndata {len(data)}\n".encode() + data + b"\n"
    subprocess.run(["git", "-C", str(folder), "fast-import", "--quiet", "--force"], input=stream, check=True)


# --- What FAULTLINE reads ---

class Radios(MongoSystem):
    name, title, address, checked_collection = "radio_platform", "Radio platform", "CONNECT_RADIOS", "radio_settings"
    can_prove = "PROVEN for the setting that decides when a radio sends"

    def changes(self, since: datetime, until: datetime) -> Fact:
        what, kinds = self._find("kinds_of_settings", {}, {"changes_fields": 1}, "_id")
        reaches = {kind["_id"]: ["fleet_ops.calls"] if kind["changes_fields"] else [] for kind in kinds}
        request, found = self._find("radio_changes", {"changed_at": {"$gte": since, "$lt": until}}, {"_id": 0}, "changed_at")
        return Fact(f"{self.title} (MongoDB)", f"{request}\n-- and, for what each setting changes:\n{what}", [{
            "ref": row["ticket"], "layer": "config", "target": f"radios.{row['harbour']}.{row['setting']}", "summary": f"Radio of {row['harbour']}: {row['setting']} set from {row['before']} to {row['after']}",
            "before_ref": str(row["before"]), "after_ref": str(row["after"]), "effective_at": row["changed_at"].astimezone(timezone.utc).isoformat(), "logged": True, "ran": None,
            "fills": reaches.get(row["setting"]), "radio": [row["harbour"], row["setting"]]} for row in found])

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """Each radio kept the time when a call was ready to send. Without the change the server would have received it then."""
        harbour, setting = change["radio"]
        if setting != "send_mode":
            return None, f"The radio platform does not record what {setting} would have given before", None
        until = datetime.combine(max(days), time(), timezone.utc) + timedelta(days=2)
        request, events = self._find("radio_events", {"harbour": harbour, "send_mode": change["after_ref"], "made_at": {"$lt": until}}, {"_id": 0, "call_no": 1, "ready_at": 1}, "call_no", MOST)
        fact = Fact(f"{self.title} (MongoDB)", request, [{"events": len(events)}])
        if not events:
            return None, "No call was recorded with this setting, so there is nothing to undo", fact
        name = re.sub(r"\W", "_", f"radio_{harbour}").lower()
        rows = [(event["call_no"], event["ready_at"].isoformat()) for event in events]
        return Undo(f"Let the radio of {harbour} send each call at once", "fleet_ops.calls", f'UPDATE fleet_ops.calls k SET received_at = e.ready_at FROM "{name}" e WHERE e.call_no = k.call_no',
                    needs=[NeededRows(f"{self.title} (MongoDB)", name, [("call_no", "bigint"), ("ready_at", "timestamptz")], rows)]), "", fact

    def about(self) -> str:
        return f"{len(self._find('kinds_of_settings', {}, {'_id': 1}, '_id')[1])} kinds of settings"


class Timetable(MySqlSystem):
    name, title, address, checked_table = "timetable", "Timetable", "CONNECT_TIMETABLE", "plans"
    can_prove = "PROVEN for the plan of a harbour"

    def changes(self, since: datetime, until: datetime) -> Fact:
        fact = self._fact("SELECT ticket, harbour, field, old_value, new_value, changed_at FROM plan_changes WHERE changed_at >= %s AND changed_at < %s ORDER BY changed_at, change_no", (in_utc(since), in_utc(until)))
        fact.result = [{"ref": row["ticket"], "layer": "config", "target": f"timetable.{row['harbour']}.{row['field']}", "summary": f"Timetable, harbour {row['harbour']}: {row['field']} set from {row['old_value']} to {row['new_value']}",
                        "before_ref": row["old_value"], "after_ref": row["new_value"], "effective_at": row["changed_at"], "logged": True, "ran": None,
                        "fills": ["fleet_ops.crossings"] if row["field"] == "minutes_moved" else [], "plan": [row["harbour"], row["field"]]} for row in fact.result]
        return fact

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """The crossings that were moved go back. Their IDs are replaced before they are copied."""
        harbour, field = change["plan"]
        if field != "minutes_moved":
            return None, f"The pipeline does not read {field}", None
        fact = self._fact(f"SELECT crossing FROM plans WHERE harbour = %s AND minutes_moved = %s AND due_on <= %s ORDER BY crossing LIMIT {MOST}", (harbour, int(change["after_ref"]), max(days)))
        rows = [(self.disguise(row["crossing"]),) for row in fact.result]
        fact.result = [{"crossings": len(rows)}]
        fact.request += "\n-- only the count is kept here. The IDs are replaced before they go to the sandbox"
        name = re.sub(r"\W", "_", f"moved_{harbour}").lower()
        return Undo(f"Plan harbour {harbour} as before", "fleet_ops.crossings", f'UPDATE fleet_ops.crossings c SET planned_local = planned_local + %s * interval \'1 minute\' FROM "{name}" m WHERE m.crossing = c.crossing',
                    params=(int(change["before_ref"]) - int(change["after_ref"]),), needs=[NeededRows(f"{self.title} (MySQL)", name, [("crossing", "text")], rows)]), "", fact

    def about(self) -> str:
        with self.errors():
            return f"{self._ask('SELECT count(*) AS plans FROM plans')[0]['plans']} plans can be read"


class FleetAndMore(WithOtherSystems, Fleet):
    """The same company with everything that it has."""
    other_systems = (Radios, Timetable, CodeHistory)
