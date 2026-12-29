"""Tadam's connector for FAULTLINE, in the short way. It only reads, with the login tadam_reader."""
import os

from faultline.connectors.company import Changes, Copy, Published, Records, ReplaceValue, Runs, Setting, SqlCompany, StepCheck, Steps, TheNumber

# The change log says "station" for three different things. station_code_map and settings_history tell which one it was.
# Closing a day is in the log too, as a setting. It changes nothing in the pipeline, so it is left out.
CHANGES = r"""
SELECT l.change_id AS ref, l.summary, l.before_value AS before_ref, l.after_value AS after_ref, l.changed_at AS effective_at,
       CASE WHEN l.area = 'pipeline' THEN 'code' WHEN m.new_code IS NOT NULL THEN 'network' ELSE 'config' END AS layer,
       CASE WHEN l.area = 'pipeline' THEN l.target
            WHEN m.new_code IS NOT NULL THEN 'scans.station_code ' || l.target
            WHEN h.item IS NOT NULL THEN 'delivery_promises.' || replace(h.item, ' ', '.') || '.promised_time'
            WHEN l.area = 'station' THEN 'opening hours'
            WHEN l.area = 'service' AND l.summary NOT LIKE '%: days is now %' THEN 'prices'
            WHEN l.area = 'user' THEN 'staff users' WHEN l.area = 'setting' THEN 'help texts' ELSE l.area || 's.' || l.target END AS target,
       m.old_code, m.new_code, split_part(h.item, ' ', 1) AS station, split_part(h.item, ' ', 2) AS service
FROM change_log l
LEFT JOIN station_code_map m ON l.area = 'station' AND m.new_code = l.target AND l.after_value = l.target
LEFT JOIN (settings_history h JOIN services v ON v.service_code = split_part(h.item, ' ', 2))
       ON l.area = 'station' AND h.setting = 'promised_time' AND h.valid_from = l.changed_at AND h.old_value = l.before_value
      AND h.new_value = l.after_value AND l.summary LIKE '%: ' || v.name || ' is now promised by %'
WHERE NOT (l.area = 'setting' AND l.target = 'company date')"""


class Connector(SqlCompany):
    name, title, schemas = "tadam", "Tadam", ["pipeline", "ops"]
    default_url = os.getenv("PLATFORM_DB_URL", "")
    priority_limit = 100
    number = TheNumber("on_time_pct", "On-time delivery", step="daily_on_time", sql="SELECT day, on_time_pct AS value FROM daily_on_time")
    records = Records("parcels", good="on time", bad="late", groups=["station", "service"], priority="service", important="SUNRISE", step="delivery_results", sql="""
SELECT p.promise_date AS day, p.tracking_no AS record, r.delivered_at AS happened_at, coalesce(r.delivery_station, p.dest_station) AS station, p.service_code AS service,
       CASE WHEN r.tracking_no IS NULL THEN 'missing' WHEN r.on_time THEN 'good' ELSE 'bad' END AS result
FROM parcels p LEFT JOIN delivery_results r ON r.tracking_no = p.tracking_no""")
    steps = Steps("SELECT step, version, sql_text AS sql FROM step_versions")
    runs = Runs("""SELECT r.run_id AS run, s.step, s.version, s.status, coalesce(s.started_at, r.started_at) AS started_at, s.finished_at, r.business_date AS day
FROM runs r JOIN step_runs s USING (run_id)""")
    changes = Changes(CHANGES)
    published = Published("SELECT day, run_id AS run, on_time_pct AS value FROM published_results")
    copies = {"scans": Copy(private=["tracking_no", "recorded_by"], where="tracking_no IN (SELECT tracking_no FROM parcels WHERE promise_date = ANY(%s))"),
              "parcels": Copy(private=["tracking_no"], day="promise_date"),
              "station_code_map": Copy(), "delivery_promises": Copy(), "services": Copy(), "stations": Copy()}
    undo = [ReplaceValue("network", "scans", "station_code", old="old_code", new="new_code"),
            Setting("delivery_promises", "promised_time", {"station_code": "station", "service_code": "service"}, as_text="to_char(promised_time, 'HH24:MI')")]
    checks = [StepCheck("parcel_promises", "parcels promised by 10:30, per 100", """SELECT j.promise_date AS day, 100.0 * avg((x.promised_time = TIME '10:30')::int) AS number
FROM parcel_journeys j JOIN parcel_promises x USING (tracking_no) GROUP BY 1""", min_change=3, floor=1)]
    does_not_touch = ["opening hours", "prices", "staff users", "help texts"]
    history = ["published_results", "step_runs"]
