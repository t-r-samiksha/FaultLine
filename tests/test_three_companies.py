"""FAULTLINE is a framework: three companies that have nothing in common work with a connector alone. The whole way from the number to "Recovered", through the API that the page uses."""
import json

import pytest

from faultline.api.app import create_app
from faultline.connect import check_connection
from fleet import READER_URL
from test_api import TOKEN, Api, wait_for
from three_companies import Laboratory, School, TeaShop
from three_connectors import LaboratoryConnector, SchoolConnector, TeaShopConnector

# company, connector, the words on the page, the change that is wrong alone, the two that are wrong together
COMPANIES = {
    "shop": (TeaShop, TeaShopConnector, ("Tea Shop", "Revenue", "EUR", "orders", "unpaid"), ["TEA-3"], ["TEA-1", "TEA-2"]),
    "laboratory": (Laboratory, LaboratoryConnector, ("City Laboratory", "Average wait", "minutes", "samples", "slow"), ["LAB-3"], ["LAB-1", "LAB-2"]),
    "school": (School, SchoolConnector, ("Hill School", "Pupils present", "", "entries", "absent"), ["SCH-3"], ["SCH-1", "SCH-2"])}


@pytest.fixture(params=list(COMPANIES))
def one(request, tmp_path, monkeypatch):
    made, connector, *rest = COMPANIES[request.param]
    place = {"shop": tmp_path / "repository", "school": tmp_path / "school.duckdb"}.get(request.param)
    company = made(place) if place else made()
    if request.param == "shop":
        monkeypatch.setenv("CONNECT_CODE", str(place))
    yield company, connector, str(place) if request.param == "school" else READER_URL, *rest
    company.remove()


def newest(api, count: int) -> dict:
    """The watcher starts by itself after each run."""
    wait_for(lambda: len(rows := api.get("/incidents")["items"]) >= count and rows[0]["status"] in ("verdict_ready", "closed_false_alarm", "closed_report_only", "failed"), 120)
    return api.get(f"/incidents/{api.get('/incidents')['items'][0]['incident_id']}")


def blamed(run: dict) -> list[str]:
    return sorted(s["change_ref"] for s in run["suspects"] if s["suspect_id"] in run["verdict"]["cause_ids"])


def test_the_connection_is_ready_for_a_proof(one):
    _, connector, url, *_ = one
    found = check_connection(connector, url)
    assert found.can_start and any("PROVEN" in text for text in found.best), found


@pytest.mark.parametrize("half", ["first_half", "second_half"])
def test_a_harmless_change_is_normal(one, half, tmp_path):
    company, connector, url, *_ = one
    before = company.value()
    getattr(company, half)()
    company.run()
    assert company.value() == pytest.approx(before)
    with Api(tmp_path / "runs", app=create_app(tmp_path / "runs", TOKEN, url, every=0.2, connector=connector)) as api:
        run = newest(api, 1)
    assert run["detection"]["status"] == "normal" and run["verdict"] is None


@pytest.mark.parametrize("together", [False, True])
def test_from_the_number_to_recovered(one, together, tmp_path):
    company, connector, url, words, alone, both = one
    healthy = company.value()
    for change in ("first_half", "second_half") if together else ("one_mistake",):
        getattr(company, change)()
    company.run()
    assert company.value() != pytest.approx(healthy, rel=.02)
    with Api(tmp_path / "runs", app=create_app(tmp_path / "runs", TOKEN, url, every=0.2, connector=connector)) as api:
        run = newest(api, 1)
        number, wanted = run["incident_id"], both if together else alone
        assert (run["verdict"]["verdict"], blamed(run)) == ("PROVEN", wanted), run["verdict"]
        shown = json.dumps([run["names"], run["platform_title"], run["story"], run["detection"]])
        assert all(word in shown for word in words) and "parcel" not in shown.lower()

        # Try it: without the cause it is normal, with everything in place it is wrong again
        switches = api.get(f"/incidents/{number}/try")["switches"]
        causes = [s["suspect_id"] for s in switches if s["is_cause"]]
        assert len(causes) == len(wanted)
        for off in causes:
            status, tried = api.ask(f"/incidents/{number}/try", {"on": [s["suspect_id"] for s in switches if s["suspect_id"] != off], "viewer": "test-viewer"})
            assert status == 200 and tried["is_bad"] is False and tried["wrong"] == 0, tried
        assert api.ask(f"/incidents/{number}/try", {"on": [s["suspect_id"] for s in switches], "viewer": "test-viewer"})[1]["is_bad"] is True

        # A person approves, applies it in the company's own way, and the next run shows whether it is right again
        status, package = api.ask(f"/incidents/{number}/package", {})
        assert status == 201 and package["recommended"], package
        fix = next(f for f in package["fixes"] if f["fix_id"] == package["recommended"])
        assert api.ask(f"/incidents/{number}/decision", {"decision": "approve", "name": "Test Engineer", "package_version": 1, "patch_sha256": fix["patch_sha256"]})[1]["status"] == "approved"
        handed = api.get(f"/incidents/{number}/handover")
        with api.open(f"/incidents/{number}/handover/patch") as answer:
            patch = answer.read().decode()
        if company.__class__ is TeaShop:
            assert (handed["with_git"]["path"], handed["with_git"]["path_from"]) == ("sql/paid_orders.sql", "repository")
        company.apply(handed, patch)
        company.run()
        wait_for(lambda: api.get(f"/incidents/{number}")["fix"] in ("resolved", "not_recovered"), 120)
        assert api.get(f"/incidents/{number}")["fix"] == "resolved", api.get(f"/incidents/{number}/verification")
    assert company.value() == pytest.approx(healthy)
