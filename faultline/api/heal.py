"""Try it, hand over an approved fix, and see whether an incident recovered. These routes write only to FAULTLINE's own folder."""
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from faultline.connectors.base import PlatformError
from faultline.copies import NoCopy
from faultline.fixes import Packages
from faultline.formats import Investigation
from faultline.handover import Handover, WrongPath, hand_over
from faultline.recovery import States, look_at_all
from faultline.sandbox import SandboxError
from faultline.try_it import CannotTry, Desk, overview

DECIDED = ("approved", "verifying", "resolved", "partly", "not_recovered")      # these have the stricter check of an approved fix


class Chosen(BaseModel):
    """Which changes stay in place. viewer is a random word of the page, so that a quick second click replaces the first."""
    on: list[str] = Field(max_length=200)
    viewer: str = Field(min_length=1, max_length=40)


def add_heal(api: APIRouter, find, store, packages: Packages, connect, sandbox_url: str, worker, from_our_page, error):
    """Returns the check to make after every pipeline run, and the desk, so that its sandbox can be closed at the end."""
    folder: Path = store.folder
    desk, states = Desk(folder, sandbox_url), States(folder)

    def report_of(incident_id: str) -> Investigation:
        found = Investigation.model_validate(find(incident_id))
        if not found.complete or worker.live(incident_id):
            raise error(409, "wrong_state", "This incident is being investigated right now. Wait for the result")
        return found

    @api.get("/incidents/{incident_id}/try")
    def what_can_be_tried(incident_id: str) -> dict:
        return overview(folder, report_of(incident_id))

    @api.post("/incidents/{incident_id}/try", dependencies=[Depends(from_our_page)])
    def try_it(incident_id: str, chosen: Chosen) -> dict:
        """Run the pipeline once on the kept copy. The report, its verdict and its evidence stay as they are."""
        report = report_of(incident_id)
        try:
            found = desk.choose(report, set(chosen.on), chosen.viewer)
        except (CannotTry, NoCopy) as problem:
            raise error(409, "wrong_state", str(problem)) from None
        except SandboxError:
            raise error(503, "platform_unavailable", "The sandbox cannot be used right now. Try again") from None
        return {"replaced": True} if found is None else {"replaced": False} | found.model_dump(mode="json")

    def handover_of(incident_id: str, path: str | None) -> Handover:
        find(incident_id)
        package = packages.read(incident_id)
        if package is None:
            raise error(404, "not_found", "No fix was drafted for this incident yet")
        try:
            return hand_over(package, report_of(incident_id), path)
        except WrongPath as problem:
            raise error(422, "invalid_input", str(problem)) from None

    @api.get("/incidents/{incident_id}/handover")
    def handover(incident_id: str, path: str | None = Query(None, max_length=300)) -> Handover:
        return handover_of(incident_id, path)

    @api.get("/incidents/{incident_id}/handover/patch")
    def handover_patch(incident_id: str, path: str | None = Query(None, max_length=300)):
        """The approved change as a patch for the file in the company's own repository."""
        found = handover_of(incident_id, path)
        if found.with_git is None:
            raise error(409, "wrong_state", "There is no approved fix to hand over")
        return PlainTextResponse(found.with_git.patch, media_type="text/x-diff", headers={
            "X-Content-Type-Options": "nosniff", "Content-Disposition": f'attachment; filename="{incident_id}.patch"'})

    @api.get("/incidents/{incident_id}/recovery")
    def recovery(incident_id: str) -> dict:
        """What the newest pipeline run showed for this incident. result is null until a new run has ended."""
        find(incident_id)
        state = states.read(incident_id)
        return state.model_dump(mode="json") if state else {"incident_id": incident_id, "result": None}

    def after_run() -> None:
        desk.close_if_idle()
        reports = []
        for incident_id in store.ids():
            line = store.summary(incident_id)
            if line and line["result"] == "incident" and packages.status(incident_id) not in DECIDED and (found := store.read(incident_id)) and found.get("complete"):
                reports.append(Investigation.model_validate(found))
            if len(reports) == 20:
                break
        try:
            with connect() as platform:
                if look_at_all(platform, [r for r in reports if r.platform == platform.name], states):
                    worker.news.changed()
        except (PlatformError, SandboxError) as problem:        # the next run is a new chance
            print(f"Recovery: {type(problem).__name__}", file=sys.stderr)
    return after_run, desk, states
