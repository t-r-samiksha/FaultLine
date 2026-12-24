"""Demo Courier and its faults. These reset Demo Courier only. They never touch Mini FedEx or need the sandbox."""
import json
import re
from datetime import timedelta

import psycopg
import pytest

from demo_courier import generate, pipeline, settings
from faultline.engine.detect import compare
from injector import demo_courier_faults as faults

READER_URL = "postgresql://faultline_reader:reader@127.0.0.1:5436/courier"
SAME_WEEKDAY = [settings.TODAY - timedelta(weeks=n) for n in range(1, 9)]


@pytest.fixture(scope="module")
def platform():
    """Eight weeks of history, with today loaded but not run. Built once, and left healthy at the end."""
    with settings.connect() as conn:
        generate.generate(conn)
        conn.commit()
        yield conn
        conn.rollback()
        pipeline.run(conn)


@pytest.fixture
def conn(platform):
    """Everything a test does is rolled back, so tests cannot affect each other."""
    with platform.transaction(force_rollback=True):
        yield platform


@pytest.fixture
def break_it(conn, tmp_path, monkeypatch):
    """Inject a fault, run today, and return the saved answer."""
    monkeypatch.setattr(faults, "ANSWER", tmp_path / "answer.json")

    def go(name: str, seed: int = 1) -> dict:
        faults.inject(conn, name, seed)
        pipeline.run(conn)
        return json.loads(faults.ANSWER.read_text(encoding="utf-8"))
    return go


def numbers(conn) -> dict:
    """The table the dashboard would show."""
    return {day: float(pct) for day, pct in conn.execute("SELECT visit_on, first_visit_pct FROM first_visit_daily")}


def first_published(conn) -> dict:
    """What the business was told when each day was new."""
    return {day: float(pct) for day, pct in conn.execute(
        "SELECT DISTINCT ON (day) day, first_visit_pct FROM published_results ORDER BY day, run_no")}


def is_abnormal(history: dict, today: float) -> bool:
    return compare(today, [history[d] for d in SAME_WEEKDAY]).abnormal


def undo(conn, release_no: str) -> None:
    """Take one release back out."""
    kind, touches, at = conn.execute(
        "SELECT kind, touches, went_live FROM releases WHERE release_no = %s", (release_no,)).fetchone()
    table, column, start = {"rule": ("rule_history", "rule", "starts_at"), "sql": ("sql_library", "step", "live_from")}[kind]
    assert conn.execute(f"DELETE FROM {table} WHERE {column} = %s AND {start} = %s", (touches, at)).rowcount == 1


def test_healthy_data_is_normal(conn):
    pipeline.run(conn)
    now = numbers(conn)
    assert len(now) == settings.HISTORY_DAYS and not is_abnormal(now, now[settings.TODAY])
    assert conn.execute("SELECT DISTINCT state FROM run_log").fetchall() == [("ok",)]
    assert conn.execute("SELECT DISTINCT parcels FROM first_visit_daily").fetchall() == [(settings.PARCELS_PER_DAY,)]


def test_every_day_was_published_by_a_real_run_and_never_moved(conn):
    pipeline.run(conn)
    # Run 1 knew one day, run 2 knew two, and so on.
    assert conn.execute("SELECT count(*), count(DISTINCT run_no) FROM published_results").fetchone() == (57 * 58 // 2, 57)
    assert conn.execute("SELECT count(*) FROM (SELECT day FROM published_results GROUP BY day "
                        "HAVING count(DISTINCT (first_visit_pct, parcels_counted)) > 1) d").fetchone()[0] == 0


@pytest.mark.parametrize("command", ["UPDATE published_results SET first_visit_pct = 99",
                                     "DELETE FROM published_results", "TRUNCATE published_results"])
def test_published_results_cannot_be_rewritten(conn, command):
    for role, error in (("courier_owner", "append-only"), ("courier_job", "permission denied")):
        with pytest.raises(psycopg.Error, match=error), conn.transaction():
            conn.execute(f"SET LOCAL ROLE {role}")
            conn.execute(command)


def test_a_new_run_only_adds_rows(conn, break_it):
    before = conn.execute("SELECT * FROM published_results ORDER BY run_no, day").fetchall()
    break_it("neighbour_sql")
    after = conn.execute("SELECT * FROM published_results ORDER BY run_no, day").fetchall()
    assert after[:len(before)] == before and len(after) == len(before) + settings.HISTORY_DAYS


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("fault", ["locker_rule", "double_tap"])
def test_these_break_today_only_and_every_cause_is_needed(conn, break_it, fault, seed):
    answer = break_it(fault, seed)
    now, told = numbers(conn), first_published(conn)
    assert is_abnormal(now, now[settings.TODAY])
    assert all(now[day] == told[day] for day in now)            # no past day moved
    assert len(answer["causes"]) == (2 if fault == "double_tap" else 1)
    for release_no in answer["causes"]:                         # undoing any one of them fixes it
        with conn.transaction(force_rollback=True):
            undo(conn, release_no)
            pipeline.run(conn)
            fixed = numbers(conn)
            assert not is_abnormal(fixed, fixed[settings.TODAY])


@pytest.mark.parametrize("fault", sorted(faults.HARMLESS_ALONE))
def test_half_of_the_pair_changes_nothing(conn, break_it, fault):
    answer = break_it(fault)
    broken = numbers(conn)
    assert not answer["incident"] and answer["causes"] == []
    with conn.transaction(force_rollback=True):
        for release_no, in conn.execute("SELECT release_no FROM releases WHERE kind = 'sql' OR touches = 'visit_window_minutes'").fetchall():
            undo(conn, release_no)
        pipeline.run(conn)
        assert numbers(conn) == broken


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_neighbour_sql_moves_every_day_so_only_published_results_show_it(conn, break_it, seed):
    answer = break_it("neighbour_sql", seed)
    now, told = numbers(conn), first_published(conn)
    past = [day for day in now if day != settings.TODAY]
    assert all(told[day] - now[day] > 5 for day in past)
    assert not is_abnormal(now, now[settings.TODAY])            # the rebuilt table looks healthy
    assert is_abnormal(told, now[settings.TODAY])               # what was published says otherwise
    undo(conn, *answer["causes"])
    pipeline.run(conn)
    assert all(numbers(conn)[day] == told[day] for day in past)


def test_a_failed_step_publishes_nothing(conn):
    before = conn.execute("SELECT count(*) FROM published_results").fetchone()
    pipeline.deploy(conn, "first_visits", "SELECT no_such_column FROM clean_taps", settings.midnight(settings.TODAY))
    run_no = pipeline.run(conn)
    states = conn.execute("SELECT state, count(*) FROM run_log WHERE run_no = %s GROUP BY 1 ORDER BY 1", (run_no,)).fetchall()
    assert states == [("error", 1), ("not run", 2), ("ok", 1)]
    assert conn.execute("SELECT count(*) FROM published_results").fetchone() == before


def test_the_reader_can_read_everything_and_change_nothing(platform):
    with psycopg.connect(READER_URL, options="-c search_path=courier") as reader:
        tables = [name for name, in reader.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'courier'")]
        assert len(tables) == 13
        for table in tables:
            reader.execute(f"SELECT 1 FROM {table} LIMIT 1")
            for command in (f"DELETE FROM {table}", f"DROP TABLE {table}"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), reader.transaction():
                    reader.execute(command)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), reader.transaction():
            reader.execute("CREATE TABLE courier.mine (n int)")


def test_the_platform_knows_nothing_about_the_other_parts():
    for file in settings.FOLDER.rglob("*.*"):
        if file.suffix in (".py", ".sql", ".yml"):
            text = file.read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import) (injector|faultline|mini_fedex)", text, re.MULTILINE), file
