"""Incident memory and the check of a change. These routes write only to FAULTLINE's own folder. None changes anything in the company's system."""
import sys
import threading

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from faultline.check_change import MAX_SQL, Answer, CannotCheck, check_change
from faultline.connectors.base import PlatformError
from faultline.engine.locate import steps_in_order
from faultline.engine.story import names_of, title_of
from faultline.formats import Investigation
from faultline.memory import Memories, Memory, remember
from faultline.sandbox import SandboxError
from faultline.security.masking import mask


class NewSql(BaseModel):
    step: str = Field(min_length=1, max_length=200)
    sql: str = Field(min_length=1, max_length=MAX_SQL)


class Retire(BaseModel):
    """A person says whether a test still counts. The name is saved, and not verified."""
    active: bool
    name: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)


def add_memory(api: APIRouter, store, packages, states, connect, sandbox_url: str, worker, from_our_page, error):
    """Returns what to do after every pipeline run: make a test of each incident that was proven and is now repaired."""
    memories, one_at_a_time = Memories(store.folder), threading.Lock()

    def ask_company(work):
        try:
            with connect() as platform:
                return work(platform)
        except CannotCheck as problem:
            raise error(422, "invalid_input", str(problem)) from None
        except (PlatformError, SandboxError):
            raise error(503, "platform_unavailable", "The platform or the sandbox cannot be used right now. Try again") from None

    @api.get("/memory")
    def saved_tests() -> dict:
        found = memories.all()
        return {"items": found, "bytes": sum(memory.bytes for memory in found)}

    @api.post("/memory/{incident_id}/decision", dependencies=[Depends(from_our_page)])
    def decide(incident_id: str, choice: Retire) -> Memory:
        """Retire a test because the rule was changed on purpose, or use it again. Nothing is deleted."""
        if not choice.name.strip() or not choice.reason.strip():
            raise error(422, "invalid_input", "Missing or wrong: name or reason")
        memory = memories.decide(incident_id, choice.active, choice.name, choice.reason) if store.read(incident_id) else None
        if memory is None:
            raise error(404, "not_found", "There is no test of this incident")
        return memory

    @api.get("/steps")
    def steps() -> dict:
        """The steps that feed the number, in order, each with the SQL that runs now."""
        def read(platform):
            code, names = platform.code_that_ran(), names_of(platform)
            order = steps_in_order(platform.lineage().result, platform.metric_step(platform.main_metric))
            return {"items": [{"step": step, "title": title_of(step, names), "sql": mask(code[step])} for step in order if step in code]}
        return ask_company(read)

    @api.post("/check-change", dependencies=[Depends(from_our_page)])
    def check(new: NewSql) -> Answer:
        """Run new SQL for one step in the sandbox, on today's data and on every saved incident."""
        if not one_at_a_time.acquire(blocking=False):
            raise error(409, "wrong_state", "Another change is being checked right now. Try again in a minute")
        try:
            return ask_company(lambda platform: check_change(platform, store.folder, new.step, new.sql, sandbox_url))
        finally:
            one_at_a_time.release()

    def after_run() -> None:
        known = {memory.incident_id for memory in memories.all()}
        for incident_id in store.ids():
            line = store.summary(incident_id)
            if incident_id in known or not line or line["verdict"] != "PROVEN" or worker.live(incident_id):
                continue
            state = states.read(incident_id)
            if packages.status(incident_id) != "resolved" and not (state and state.result == "resolved"):
                continue
            try:
                if remember(store.folder, Investigation.model_validate(store.read(incident_id)), sandbox_url):
                    worker.news.changed()
            except Exception as problem:        # the next run is a new chance, and the watcher must go on
                print(f"Incident memory: {type(problem).__name__}", file=sys.stderr)
    return after_run
