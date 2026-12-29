"""Where does it break, when no check of the connector shows the wrong step? Then the sandbox compares the steps with and without the cause."""
import pytest

from faultline.investigate import investigate
from tests.shop import Shop, make

pytest.importorskip("duckdb")


class Quiet(Shop):
    def step_checks(self, step, days):
        return []


def look(tmp_path, case, connector=Quiet):
    make(case, tmp_path / "shop.duckdb")
    with connector(str(tmp_path / "shop.duckdb")) as shop:
        return investigate(shop, "revenue", folder=tmp_path / "runs")


def test_the_sandbox_finds_the_step_that_no_check_shows(tmp_path):
    report = look(tmp_path, "proven")
    where = report.location
    assert report.verdict.verdict == "PROVEN" and where.first_bad_step == "order_payment"
    step = next(s for s in where.steps if s.name == "order_payment")
    assert step.ok is False and "wrong orders" in step.finding and step.evidence_ids[-1] in {e.evidence_id for e in report.evidence}
    assert not any("first bad step is unknown" in text for text in where.missing)
    assert any("It first shows at" in claim.text for claim in report.verdict.causal_chain)


def test_with_an_earlier_mistake_the_earlier_step_is_shown(tmp_path):
    assert look(tmp_path, "separate").location.first_bad_step == "order_lines"


def test_without_a_proof_the_sentence_stays(tmp_path):
    report = look(tmp_path, "real")
    assert report.location.first_bad_step is None and any("first bad step is unknown" in text for text in report.location.missing)


def test_what_a_check_shows_is_not_replaced(tmp_path):
    assert "% of orders that are paid" in next(s for s in look(tmp_path, "proven", Shop).location.steps if s.name == "order_payment").finding
