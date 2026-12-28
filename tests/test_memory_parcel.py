"""Try it and incident memory with a PostgreSQL company, on an incident that needs a change of the data and a change of the SQL together."""
import pytest

from demo_connectors.mini_fedex import MiniFedexConnector
from faultline.check_change import check_change
from faultline.memory import remember
from faultline.sandbox import SANDBOX_URL
from faultline.try_it import Session
from test_step4 import investigate_and_check, load


@pytest.fixture(scope="module")
def solved(tmp_path_factory):
    """Investigated, saved as a test, and then the company's data are healthy again."""
    load("station_merge")
    folder = tmp_path_factory.mktemp("runs")
    report = investigate_and_check(folder)
    with MiniFedexConnector() as company:
        broken = company.code_that_ran()
    memory = remember(folder, report, SANDBOX_URL)
    load(None)
    return folder, report, memory, broken


def test_try_it_shows_the_proof_again(solved):
    folder, report, *_ = solved
    session = Session(folder, report, SANDBOX_URL)
    try:
        everything = set(session.saved.undos)
        assert session.choose(everything).is_bad is True
        for cause in report.verdict.cause_ids:              # each change alone is harmless, so taking back either one repairs the number
            assert session.choose(everything - {cause}).is_bad is False
    finally:
        session.close()


def test_the_test_keeps_the_data_as_they_were(solved):
    """With both changes undone, the wrong SQL would be harmless, and nobody would notice it."""
    memory = solved[2]
    assert memory.usable, memory.why_not
    assert not memory.data_repaired and len(memory.catches) == 1


def test_the_same_sql_is_harmless_today_and_caught_by_memory(solved):
    folder, report, memory, broken = solved
    step = memory.catches[0]
    with MiniFedexConnector() as company:
        found = check_change(company, folder, step, broken[step], SANDBOX_URL)
        same = check_change(company, folder, step, company.code_that_ran()[step], SANDBOX_URL)
    assert found.parts[0].result == "same", found.parts[0].text
    assert found.result == "brings_back" and found.parts[1].repeats == memory.wrong
    assert same.same_sql and same.result == "no_known_problem", same.parts[1].text
