"""Try it: a person switches changes on and off, and the sandbox really runs the pipeline on the kept copy. No server is needed, because the shop is a DuckDB file."""
import json
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from faultline import copies
from faultline.copies import NoCopy, SavedCopy, clear_old, looks_private, pack, unpack
from faultline.formats import VerdictType
from faultline.investigate import investigate
from faultline.try_it import CannotTry, Desk, Session, overview
from tests.shop import Shop, make

pytest.importorskip("duckdb")


@pytest.fixture(scope="module")
def separate(tmp_path_factory):
    """Two problems at the same time: each change alone makes the revenue wrong."""
    folder = tmp_path_factory.mktemp("shop")
    make("separate", folder / "shop.duckdb")
    with Shop(str(folder / "shop.duckdb")) as shop:
        report = investigate(shop, "revenue", folder=folder / "runs")
    assert report.verdict.verdict == VerdictType.PROVEN and len(report.verdict.cause_ids) == 2
    (folder / "shop.duckdb").unlink()       # from here on, the company cannot be asked any more
    return folder / "runs", report


@pytest.fixture
def desk(separate):
    desk = Desk(separate[0], "")
    yield desk
    desk.close()


def test_the_copy_is_kept_and_holds_no_real_record_id(separate):
    folder, report = separate
    assert report.no_copy is None
    seen = overview(folder, report)
    assert seen["available"] and {s["suspect_id"] for s in seen["switches"] if s["is_cause"]} == set(report.verdict.cause_ids)
    text = "".join(block.decode() for table in SavedCopy(folder, report.incident_id).tables for block in SavedCopy(folder, report.incident_id).copy_table(table, [])[1])
    assert text and "O00" not in text


def test_switching_shows_the_proof_again(separate, desk):
    _, report = separate
    one, two = report.verdict.cause_ids
    everything = {s.suspect_id for s in report.suspects if s.replayable}
    today = desk.choose(report, everything, "me")
    assert today.value == pytest.approx(report.detection.actual, abs=0.01) and today.is_bad and today.shown.endswith("EUR")
    assert today.wrong == report.impact.overlap.total and today.example.now == today.example.today and today.broken_step == "order_lines"
    healed = desk.choose(report, everything - {one, two}, "me")
    assert healed.is_bad is False and healed.wrong == 0 and healed.broken_step is None and healed.example.now == healed.example.right
    for only in (one, two):
        half = desk.choose(report, everything - {only}, "me")
        assert half.is_bad and 0 < half.wrong < today.wrong
    steps = {desk.choose(report, everything - {only}, "me").broken_step for only in (one, two)}
    assert steps == {"order_lines", "order_payment"}        # the break moves to the step that is still wrong


def test_the_report_and_its_evidence_stay_as_they_are(separate, desk):
    folder, report = separate
    file = folder / f"{report.incident_id}.json"
    before = file.read_bytes()
    desk.choose(report, set(), "me")
    assert file.read_bytes() == before
    assert json.loads((folder / "tries" / f"{report.incident_id}.json").read_text(encoding="utf-8"))["runs"]


def test_an_identical_run_is_not_repeated_and_says_so(separate, desk):
    report = separate[1]
    first = desk.choose(report, set(), "me")
    again = desk.choose(report, set(), "me")
    assert again.earlier and again.at == first.at


def test_a_state_that_never_existed_is_refused(separate):
    folder, report = separate
    one, two = report.verdict.cause_ids
    chained = report.model_copy(deep=True)
    next(s for s in chained.suspects if s.suspect_id == one).replaced_by = two
    session = Session(folder, chained, "")
    try:
        with pytest.raises(CannotTry, match="was built on"):
            session.choose({two})
        with pytest.raises(CannotTry, match="not a change"):
            session.choose({"SUS-99"})
    finally:
        session.close()


def test_only_the_newest_choice_runs(separate, desk, monkeypatch):
    report, ran, inside, go = separate[1], [], threading.Event(), threading.Event()

    def slow(self, on):
        ran.append(on)
        inside.set()
        go.wait(10)
        return on
    desk.choose(report, set(), "me")
    monkeypatch.setattr(Session, "choose", slow)
    answers = {}
    ask = lambda name, viewer="me": threading.Thread(target=lambda: answers.update({name: desk.choose(report, {name}, viewer)}))    # noqa: E731
    threads = [ask("first")]
    threads[0].start()
    assert inside.wait(10)
    for name in ("second", "third"):
        threads.append(ask(name))
        threads[-1].start()
        time.sleep(0.2)
    go.set()
    for thread in threads:
        thread.join(10)
    assert ran == [{"first"}, {"third"}] and answers["second"] is None and answers["third"] == {"third"}


def test_a_run_that_takes_too_long_is_stopped(separate, monkeypatch):
    folder, report = separate
    session = Session(folder, report, "")
    try:
        monkeypatch.setattr("faultline.try_it.MAX_SECONDS", 0.2)
        session.saved.code["order_lines"] = "SELECT count(*) AS order_no FROM range(100000000) a, range(100000) b"
        session.done.clear()
        began = time.monotonic()
        histories, records, error = session.run(set(session.saved.undos))
        assert error and time.monotonic() - began < 10
    finally:
        session.close()


def test_a_copy_that_gives_another_result_is_not_used(separate):
    folder, report = separate
    other = report.model_copy(deep=True)
    other.detection.actual += 5000
    with pytest.raises(NoCopy, match="no longer gives"):
        Session(folder, other, "")


def test_old_copies_go_first(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    for number, days in ((1, 31), (2, 20), (3, 10), (4, 1)):
        place = tmp_path / f"INC-000{number}"
        place.mkdir()
        (place / "table-1.gz").write_bytes(b"x" * 1000)
        (place / "copy.json").write_text("{}")
        when = (now - timedelta(days=days)).timestamp()
        os.utime(place / "copy.json", (when, when))
    clear_old(tmp_path, now)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["INC-0002", "INC-0003", "INC-0004"]
    monkeypatch.setattr(copies, "KEEP_BYTES", 2500)
    clear_old(tmp_path, now)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["INC-0003", "INC-0004"]


def test_a_copy_that_is_gone_says_so(tmp_path, separate):
    seen = overview(tmp_path, separate[1])
    assert not seen["available"] and "is gone" in seen["why"]


@pytest.mark.parametrize("text, private", [("a\tanna@example.org\t3", True), ("+49 170 1234567", True), ("password=hunter2x", True),
                                           ("12345678901234\t2027-01-12 05:00:00+00\t48.20", False), ("9f86d081884c7d659a2feaa0c55ad015,2027-01-12,3", False)])
def test_text_that_looks_private_is_never_kept(text, private):
    assert looks_private(text) is private


@pytest.mark.parametrize("value", [None, 3, 2.5, "text", True, Decimal("4.20"), date(2027, 1, 2), datetime(2027, 1, 2, 3, tzinfo=timezone.utc), [1, date(2027, 1, 2)]])
def test_a_value_comes_back_as_the_same_thing(value):
    assert unpack(json.loads(json.dumps(pack(value)))) == value


def test_everything_on_again_breaks_where_the_report_says(separate, desk):
    """A harmless change of an earlier step makes its table different too. That is not where the number breaks."""
    report = separate[1].model_copy(deep=True)
    report.location.first_bad_step = "daily_revenue"
    everything = {s.suspect_id for s in report.suspects if s.replayable}
    assert desk.choose(report, everything, "me").broken_step == "daily_revenue"
    assert desk.choose(report, everything, "me").broken_step == "daily_revenue"         # also when the earlier run is shown again
    assert desk.choose(report, everything - {report.verdict.cause_ids[0]}, "me").broken_step in ("order_lines", "order_payment")
