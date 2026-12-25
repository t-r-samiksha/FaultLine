"""The Demo controls: every button and every surprise, with the verdict that FAULTLINE should give. These reset the Mini FedEx data."""
import json

import psycopg
import pytest

from faultline.connectors.mini_fedex import READER_URL, MiniFedexConnector
from faultline.investigate import investigate
from injector import faults
from mini_fedex import healthy, pipeline, settings
from mini_fedex_site import controls, work as work_module
from mini_fedex_site.work import work
from test_api import TOKEN, Api, wait_for
from test_mini_site import healthy_day, ours, ready, reset, words      # noqa: F401  healthy_day starts the site


def start_again() -> None:
    """The healthy start with today's first run, as after the button. Undoes a renamed column too."""
    with settings.connect() as conn:
        healthy.restore(conn)
        pipeline.run(conn)


def press(name: str, seed: int = 1, secret: bool = False) -> dict:
    with settings.connect() as conn:
        controls.cause(name, seed, secret)(conn)
        pipeline.run(conn)
        return controls.in_place(conn)[-1]["answer"]


def verdict_of(folder) -> tuple:
    with MiniFedexConnector() as connector:
        run = investigate(connector, connector.main_metric, folder=folder)
    if run.verdict is None:
        return "normal", None, set(), run
    return run.verdict.verdict.value, run.verdict.finding, {s.change_ref for s in run.suspects if s.suspect_id in run.verdict.cause_ids}, run


@pytest.mark.parametrize("seed", controls.SEEDS)
@pytest.mark.parametrize("name", controls.SURPRISES)
def test_every_surprise_gets_the_verdict_it_should(tmp_path, name, seed):
    start_again()
    answer = press(name, seed, secret=True)
    verdict, finding, causes, _ = verdict_of(tmp_path)
    assert (verdict, finding, causes) == (answer["verdict"], answer["finding"], set(answer["causes"]))


@pytest.mark.parametrize("order", [(controls.TEAM_A, controls.TEAM_B), (controls.TEAM_B, controls.TEAM_A)])
def test_two_teams_break_it_only_together_in_either_order(tmp_path, order):
    start_again()
    first = press(order[0])
    assert verdict_of(tmp_path)[0] == "normal"
    second = press(order[1])
    verdict, _, causes, _ = verdict_of(tmp_path)
    assert (verdict, causes) == ("PROVEN", set(first["causes"] + second["causes"]))
    with settings.connect() as conn:            # what a button did is written down after the run before it
        times = conn.execute("SELECT recorded_at FROM change_log WHERE recorded_at IS NOT NULL ORDER BY 1").fetchall()
        runs = conn.execute("SELECT min(started_at), max(finished_at) FROM job_runs WHERE started_at::date = %s GROUP BY (run_id - 1) / 4 ORDER BY 1",
                            (settings.TODAY,)).fetchall()
        code = conn.execute("SELECT max(deployed_at) FROM deployed_models").fetchone()[0]
    assert len(runs) == 3 and all(before[1] < code for before in runs[:1])
    if order[0] == controls.TEAM_A:             # the merge has only the time it applies from as effective_at
        assert runs[0][1] < times[0][0] < runs[1][0] and runs[1][1] < code < runs[2][0]


def test_a_button_starts_faultline_and_the_answer_stays_hidden(tmp_path, monkeypatch):
    reset()
    monkeypatch.setattr(controls, "surprise", lambda: ("storm", 1))
    assert "Show the answer" not in words("/controls")
    with Api(tmp_path) as api:
        monkeypatch.setattr(work_module, "FAULTLINE", f"http://127.0.0.1:{api.port}")
        monkeypatch.setenv("MONITOR_TOKEN", TOKEN)
        assert ours.post("/controls/surprise").status_code == 303
        ready()
        page = ours.get("/controls").text
        assert "Show the answer" in page and "real delay" not in page and "FAULTLINE should say" not in page
        assert "It hit" in words("/controls?answer=yes") and "real delay" in words("/controls?answer=yes")
        incident = work.alert["incident"]
        wait_for(lambda: api.get(f"/incidents/{incident}")["status"] == "verdict_ready", 120)
        report = api.get(f"/incidents/{incident}")
        assert report["verdict"]["finding"] == "real delay"
        assert "problems" not in json.dumps(report["evidence"]) and healthy.PRIVATE not in json.dumps(report)
    assert "Go back to healthy first" in ours.post("/controls/merge").text and not work.busy
    with psycopg.connect(READER_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"SELECT answer FROM {healthy.PRIVATE}.problems")
    reset()
    assert "since the last reset" in words("/controls")


def test_only_tested_combinations_can_be_pressed():
    reset()
    assert ours.post("/controls/nonsense").status_code == 409
    assert ours.post("/controls/merge").status_code == 303
    ready()
    page = ours.get("/controls").text
    assert page.count("Done</p>") == 1 and "In place now: <b>merge two stations</b>" in page
    for name in controls.SINGLE + [controls.TEAM_A, "surprise"]:
        assert ours.post(f"/controls/{name}").status_code == 409, name
    assert ours.post("/controls/cleanup").status_code == 303
    ready()
    assert "87.7%" in words("/")
    reset()


def test_every_problem_knows_its_answer():
    for problem in (controls.PROBLEMS | controls.HIDDEN).values():
        assert problem.fault in faults.EXPECTED
        assert problem.steps == faults.FAULTS[problem.fault] or problem.needs
