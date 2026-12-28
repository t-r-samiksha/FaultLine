"""Never "normal" when the newest run failed, or when the newest expected day has no number. Also when the connector leaves that day out. No database."""
from datetime import date, datetime, timedelta, timezone

import pytest

from faultline.connect import no_day_left_out
from faultline.connectors.base import Fact, Number
from faultline.engine.checks import read_jobs
from faultline.engine.detect import detect
from faultline.engine.evidence import EvidenceLog
from faultline.engine.newest import Runs

DAY = date(2030, 1, 8)
KINDS = [(None, 96.0, 96.4), (Number("amount", "EUR", "lower"), 30_000.0, 30_212.4)]       # a percentage, and an amount
both = pytest.mark.parametrize("number, usual, today", KINDS)


def at(day: date, hour: float) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(hours=hour)


class Company:
    """A number for every day up to DAY. The pipeline runs at two o'clock in the night after each day. It leaves out a day without a number."""
    name, record_words, main_metric = "company", {"records": "orders"}, "x"
    plain_names = {"totals": "The daily total"}

    def __init__(self, number, usual, today, runs, only_weekdays=False, says_null=()):
        self.values = {DAY - timedelta(days=n): usual for n in range(1, 57)} | {DAY: today}
        if only_weekdays:
            self.values = {d: v for d, v in self.values.items() if d.weekday() < 5}
        self.values |= {day: None for day in says_null}
        self.runs = runs
        if number:
            self.numbers = {"x": number}

    def metric_step(self, metric):
        return "totals"

    def metric_history(self, metric, days):
        return Fact("fake", "none", [{"day": d.isoformat(), "value": v} for d, v in sorted(self.values.items())])

    def job_runs(self, since, until):
        rows = []
        for began, broken in self.runs:
            if since <= began < until:
                rows += [row("load", began, "failed" if broken == "load" else "success"), row("totals", began + timedelta(minutes=5), "failed" if broken == "totals" else "skipped" if broken == "load" else "success"),
                         row("export", began + timedelta(minutes=9), "failed" if broken == "export" else "skipped" if broken else "success")]
        return Fact("fake", "runs", rows)


def row(job, began, status):
    return {"job": job, "status": status, "started_at": began.isoformat(), "error": {"kind": "other", "object": None, "account": None, "text": "ERROR: it broke"} if status == "failed" else None}


def nightly(until: date, broken=None, days=5):
    """One run in the night after each day. The newest one can fail."""
    return [(at(until - timedelta(days=n), 26), broken if n == 0 else None) for n in range(days, -1, -1)]


def look(company, tmp_path, earlier=()):
    log = EvidenceLog(tmp_path)
    runs = Runs(company, list(earlier))
    found = detect(company, log, "x", runs=runs)
    return found, log, runs


@both
def test_a_healthy_day_is_normal(number, usual, today, tmp_path):
    found, log, _ = look(Company(number, usual, today, nightly(DAY)), tmp_path)
    assert found.status == "normal" and found.actual == today and len(log.run.evidence) == 1


@both
def test_a_failed_run_whose_day_is_left_out_is_an_incident(number, usual, today, tmp_path):
    """The day before looks fine, and it is not the newest day."""
    company = Company(number, usual, today, nightly(DAY + timedelta(days=1), "load"))
    found, log, runs = look(company, tmp_path)
    assert (found.status, found.day, found.actual, found.expected) == ("incident", DAY + timedelta(days=1), None, usual)
    read_jobs(company, log, found, runs.until)
    assert found.stopped_step == "load" and found.job_error.job == "load"


@both
def test_a_day_that_is_missing_without_any_failure_is_an_incident(number, usual, today, tmp_path):
    """Yesterday the number came 26 hours after its day began. The run of today was as late, and brought no number."""
    earlier = [{"run_at": at(DAY, 26).isoformat(), "numbers": [{"metric": "x", "day": DAY.isoformat(), "actual": today}]}]
    found, log, _ = look(Company(number, usual, today, nightly(DAY + timedelta(days=1))), tmp_path, earlier)
    assert (found.status, found.day, found.actual) == ("incident", DAY + timedelta(days=1), None)
    assert log.run.evidence[1].request == "runs" and log.run.evidence[1].evidence_id in found.evidence_ids


@both
def test_the_first_look_does_not_say_normal_when_a_day_may_be_missing(number, usual, today, tmp_path):
    """Nobody has told us how long a number takes. The next day was over long before the run, so we ask."""
    found, _, _ = look(Company(number, usual, today, nightly(DAY + timedelta(days=2))), tmp_path)
    assert found.status == "uncertain" and "9 January 2030" in found.why and found.may_miss == DAY + timedelta(days=1)


@both
def test_a_company_whose_number_always_takes_long_is_normal_again(number, usual, today, tmp_path):
    before = DAY - timedelta(days=1)
    earlier = [{"run_at": at(before, 74).isoformat(), "numbers": [{"metric": "x", "day": before.isoformat(), "actual": usual}]}]
    assert look(Company(number, usual, today, nightly(DAY + timedelta(days=2))), tmp_path, earlier)[0].status == "normal"


@both
def test_looking_again_at_the_same_run_teaches_nothing(number, usual, today, tmp_path):
    newest = DAY + timedelta(days=2)
    earlier = [{"run_at": at(newest, 26).isoformat(), "numbers": [{"metric": "x", "day": DAY.isoformat(), "actual": today}]}]
    assert look(Company(number, usual, today, nightly(newest)), tmp_path, earlier)[0].status == "uncertain"


@both
@pytest.mark.parametrize("broken", ["totals", "export"])
def test_a_failed_second_run_of_the_same_day_is_an_incident(number, usual, today, broken, tmp_path):
    """The number of the first run is still there. It looks normal and may be old."""
    company = Company(number, usual, today, nightly(DAY) + [(at(DAY, 35), broken)])
    found, log, runs = look(company, tmp_path)
    assert (found.status, found.day, found.actual, found.shown) == ("incident", DAY, None, today)
    read_jobs(company, log, found, runs.until)
    assert found.stopped_step == broken


@both
def test_a_repeated_run_that_worked_is_normal(number, usual, today, tmp_path):
    assert look(Company(number, usual, today, nightly(DAY, "load") + [(at(DAY, 29), None)]), tmp_path)[0].status == "normal"


@both
def test_a_wrong_number_stays_a_wrong_number(number, usual, today, tmp_path):
    """The run failed after the number was written, and the number is wrong. Then the wrong number is the incident, with its own replay."""
    found, _, _ = look(Company(number, usual, today * .8, nightly(DAY) + [(at(DAY, 35), "export")]), tmp_path)
    assert found.status == "incident" and found.actual is not None


def test_a_weekend_without_numbers_is_no_missing_day(tmp_path):
    friday = date(2030, 1, 4)
    company = Company(None, 96.0, 96.4, nightly(friday + timedelta(days=2)), only_weekdays=True)
    company.values = {d: v for d, v in company.values.items() if d <= friday}
    earlier = [{"run_at": at(friday, 26).isoformat(), "numbers": [{"metric": "x", "day": friday.isoformat(), "actual": 96.0}]}]
    assert look(company, tmp_path, earlier)[0].status == "normal"


@pytest.mark.parametrize("hour", [30, 46])
def test_two_runs_a_day_are_no_missing_day(hour, tmp_path):
    """The evening run brings the number of its own day after 22 hours. A run in the morning brings nothing new, and that is right."""
    earlier = [{"run_at": at(DAY, 22).isoformat(), "numbers": [{"metric": "x", "day": DAY.isoformat(), "actual": 96.4}]}]
    found = look(Company(None, 96.0, 96.4, [(at(DAY, 22), None), (at(DAY, hour), None)]), tmp_path, earlier)[0]
    assert found.status == ("normal" if hour == 30 else "incident")


def test_a_connector_that_says_null_is_read_as_before(tmp_path):
    company = Company(None, 96.0, 96.4, nightly(DAY + timedelta(days=1), "load"), says_null=[DAY + timedelta(days=1)])
    found, _, _ = look(company, tmp_path)
    assert (found.status, found.day, found.actual) == ("incident", DAY + timedelta(days=1), None)


@both
def test_the_check_warns_about_a_connector_that_leaves_days_out(number, usual, today):
    from faultline.connect import Missing
    ask = lambda company: no_day_left_out(company, {"day": DAY, "values": company.values})      # noqa: E731
    assert "Every day has a row" in ask(Company(number, usual, today, nightly(DAY)))
    with pytest.raises(Missing, match="9 January 2030.*null"):
        ask(Company(number, usual, today, nightly(DAY + timedelta(days=1), "load")))
    gap = Company(number, usual, today, nightly(DAY))
    del gap.values[DAY - timedelta(days=3)]
    with pytest.raises(Missing, match="5 January 2030.*null"):
        ask(gap)
