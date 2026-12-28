"""Save the page's own examples in web/sample/: exact reports about the test company, which the page can show without any server, and which its tests read.

    python -m bench.samples        It resets the test company's data. The AI is off, so the same data gives the same report."""
import json
import tempfile
from pathlib import Path

from bench.run import fleet, fleet_faults
from faultline.investigate import investigate
from fleet import Fleet

OUT = Path(__file__).parent.parent / "web" / "sample"


def change(statement: str) -> None:
    """Something happens to the company's data, and the pipeline runs again."""
    with fleet.connect() as conn:
        conn.execute(statement)
        fleet.run(conn)


def lost_calls() -> None:
    """The arrivals of one harbour are gone, and no change explains it."""
    fleet_faults.load(None, yesterday=True)
    change(f"DELETE FROM fleet_ops.calls k USING fleet_ops.crossings c WHERE c.crossing = k.crossing AND c.due_on = '{fleet.TODAY}' AND k.kind = 'arrived' AND k.harbour = 'H5'")


def two_limits() -> None:
    """Two harbours had different limits before they became one, so the count depends on which change was intended."""
    with fleet.connect() as conn:
        fleet.build(conn)
        conn.execute("UPDATE fleet_ops.settings SET value = '25' WHERE harbour = 'H4' AND name = 'allowed'")
        fleet.run_yesterday(conn)
        fleet_faults.inject(conn, "two_changes", 1)
        fleet.run(conn)


def fault(name: str | None):
    return lambda: fleet_faults.load(name, yesterday=True)


SAMPLES = {"INC-0029": fault(None), "INC-0032": fault("storm"), "INC-0040": fault("new_kind"), "INC-0042": fault("two_changes"), "INC-0045": lost_calls,
           "INC-0047": fault("wrong_clock_setting"), "INC-0049": two_limits}


def main() -> None:
    for name, prepare in SAMPLES.items():
        prepare()
        with tempfile.TemporaryDirectory() as folder:
            with Fleet() as connector:
                run = investigate(connector, Fleet.main_metric, folder=Path(folder))
            text = (Path(folder) / f"{run.incident_id}.json").read_text(encoding="utf-8").replace(run.incident_id, name)
        (OUT / f"{name}.json").write_text(json.dumps(json.loads(text), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(name, run.detection.metric, run.detection.actual, run.verdict and (run.verdict.verdict.value, run.verdict.finding, len(run.verdict.cause_ids)), run.impact and run.impact.available, flush=True)


if __name__ == "__main__":
    main()
