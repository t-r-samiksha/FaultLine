"""Where does it break, when no check of the connector shows the wrong step? Then the sandbox compares the steps with and without the cause."""
import time

import psycopg
import pytest

from faultline.connectors.duck import DuckSandbox
from faultline.investigate import investigate
from faultline.sandbox import SANDBOX_URL, Sandbox, SandboxError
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


@pytest.mark.parametrize("kind", ["postgres", "duckdb"])
def test_the_comparison_is_quick_on_many_rows_and_takes_ids_as_plain_text(kind):
    """Each row is read once, not once for each record. Otherwise a busy computer reaches the time limit, and the step stays unknown."""
    ids = [f"P-{n:06d}" for n in range(1, 199)] + ["a.b(c)*d", "ü|x", "it's nowhere"]
    if kind == "postgres":
        conn, box = psycopg.connect(SANDBOX_URL), Sandbox
        made = "SELECT 'P-' || lpad(n::text, 6, '0') AS id, repeat('x', 80) AS more, n FROM generate_series(1, 150000) n"
    else:
        conn, box = pytest.importorskip("duckdb").connect(), DuckSandbox
        made = "SELECT 'P-' || lpad(CAST(n AS text), 6, '0') AS id, repeat('x', 80) AS more, n FROM generate_series(1, 150000) t(n)"
    conn.execute(f"CREATE TEMP TABLE parcels AS {made}")
    conn.execute("INSERT INTO parcels VALUES ('a.b(c)*d', '', 0), ('aXb(c)*d', '', 0), ('ü|x', '', 0), ('ü', '', 0)")
    where = box.contents_for(box.__new__(box), "parcels", ids).partition(" WHERE ")[2]
    began = time.monotonic()
    found = conn.execute(f"SELECT count(*) FROM parcels whole WHERE {where}").fetchone()[0]
    seconds = time.monotonic() - began
    conn.close()
    assert found == 200 and seconds < 15, (found, seconds)       # it was 94 seconds, and the database stops after 30


def test_a_comparison_that_fails_is_in_the_trace_and_changes_nothing_else(tmp_path, monkeypatch):
    real = DuckSandbox.run

    def run(self, steps, repairs, metrics, *rest):
        if "order_payment" in metrics:
            raise SandboxError("stopped after 30 seconds")
        return real(self, steps, repairs, metrics, *rest)

    monkeypatch.setattr(DuckSandbox, "run", run)
    report = look(tmp_path, "proven")
    assert report.verdict.verdict == "PROVEN" and report.location.first_bad_step is None
    assert any("stopped after 30 seconds" in str(item.detail) for item in report.trace.items)
