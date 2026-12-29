"""An investigation that failed: a person can start it again, and the page says why it failed. The watcher never repeats it by itself."""
import json

import pytest

import faultline.api.worker as worker_module
from faultline.api.app import create_app
from test_api import Api
from tests.shop import Shop, make

pytest.importorskip("duckdb")


@pytest.fixture
def api(tmp_path):
    make("proven", tmp_path / "shop.duckdb")
    with Api(tmp_path, app=create_app(tmp_path / "runs", "", str(tmp_path / "shop.duckdb"), every=0.2, connector=Shop)) as api:
        yield api


def crash(*_, **__):
    raise RuntimeError("the disk is full, password=hunter2")


def test_a_failed_one_can_be_started_again_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_module, "investigate", crash)
    make("proven", tmp_path / "shop.duckdb")
    with Api(tmp_path, app=create_app(tmp_path / "runs", "", str(tmp_path / "shop.duckdb"), every=0.2, connector=Shop)) as api:
        assert api.finished(1)[0]["status"] == "failed"
        shown = api.get("/incidents/INC-0001")
        assert "the disk is full" in shown["failed_because"] and "hunter2" not in json.dumps(shown)
        assert api.get("/incidents")["items"][0]["failed_because"] == shown["failed_because"]
        monkeypatch.undo()
        assert api.ask("/incidents/INC-0001/retry", {}) == (202, {"incident_id": "INC-0002", "started": True})
        assert api.finished(2)[0]["verdict"] == "PROVEN"
        assert api.ask("/incidents/INC-0001/retry", {}) == (202, {"incident_id": "INC-0002", "started": False})     # this run has a result now
        status, answer = api.ask("/incidents/INC-0002/retry", {})
        assert status == 409 and "did not fail" in json.dumps(answer)


def test_a_stopped_server_says_so_in_plain_words(api):
    api.finished(1)
    api.worker.store.fail("INC-0001", "The API stopped before this investigation was finished")
    assert api.get("/incidents/INC-0001")["failed_because"] == "FAULTLINE was stopped before this investigation was finished"
