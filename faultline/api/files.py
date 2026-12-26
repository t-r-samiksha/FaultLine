"""Incidents given as files, for the page. The files stay in memory and are never saved: only masked evidence reaches the report."""
import os
import secrets
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from faultline.connectors.base import PlatformError
from faultline.connectors.bundle import MAX_TOTAL, Bundle
from faultline.connectors.files import NEEDED, OPTIONAL, FilesConnector, Plan
from faultline.open_files import confirmed, from_storage, look, make_plan, storage
from faultline.security.masking import mask

EXAMPLES = Path(os.getenv("INCIDENT_FILES", "incident_files"))      # in the folder where FAULTLINE was started
MAX_UPLOAD = 30 * 1024 * 1024
KEPT = 5            # sets of files in memory. The oldest goes first


class Example(BaseModel):
    name: str = Field(max_length=100)


class Checked(BaseModel):
    """The plan as a person left it, and who checked it. The name is saved and not verified."""
    plan: Plan
    name: str = Field(min_length=1, max_length=100)


def add_files(api: APIRouter, worker, from_our_page, error) -> None:
    opened: OrderedDict[str, tuple[Bundle, Plan, bool]] = OrderedDict()
    lock = threading.Lock()

    def examples() -> dict[str, Path]:
        if not EXAMPLES.is_dir():
            return {}
        return {path.name: path for path in sorted(EXAMPLES.iterdir()) if (path.is_dir() or path.suffix == ".zip") and path.name != "template"}

    def show(bundle: Bundle) -> dict:
        try:
            plan, unknown, said = make_plan(bundle, worker.new_llm())
        except PlatformError as problem:
            raise error(422, "invalid_input", mask(str(problem))) from None
        with lock:
            file_id = f"files-{secrets.token_hex(6)}"
            opened[file_id] = bundle, plan, not unknown
            while len(opened) > KEPT:
                opened.popitem(last=False)
        return {"file_id": file_id, "standard": not unknown, "unknown": unknown, "said": said, "plan": plan.model_dump(mode="json"),
                "looks": {file: mask(look(bundle, file)) for file in unknown}, "columns": {file: table.columns for file in unknown if (table := bundle.table(file))},
                "roles": {role: {"needed": NEEDED[role], "optional": OPTIONAL[role]} for role in NEEDED}}

    @api.get("/files")
    def list_files() -> dict:
        """The sets of files on this computer, in the folder incident_files/, and in the file storage when one is connected."""
        items, why = list(examples()), None
        try:
            if connected := storage():
                items += [f"storage:{name}" for name in connected.incidents()]
                connected.close()
        except PlatformError as problem:        # the files on this computer still work
            why = mask(str(problem))
        return {"items": items, "storage_problem": why}

    @api.post("/files/open", dependencies=[Depends(from_our_page)])
    def open_example(example: Example) -> dict:
        if example.name.startswith("storage:"):
            try:
                return show(from_storage(example.name[8:]))
            except PlatformError as problem:
                raise error(422, "invalid_input", mask(str(problem))) from None
        path = examples().get(example.name)         # only a name from the list, so no path can be asked for
        if path is None:
            raise error(404, "not_found", "There are no such files")
        try:
            return show(Bundle(path))
        except PlatformError as problem:
            raise error(422, "invalid_input", mask(str(problem))) from None

    @api.post("/files")
    async def upload(request: Request) -> dict:
        """One ZIP file as the body. This content type makes a browser ask us first, and we say no to other websites."""
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/zip":
            raise error(415, "bad_request", "Send one ZIP file as application/zip")
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > min(MAX_UPLOAD, MAX_TOTAL):
                raise error(413, "too_large", f"The ZIP file is larger than {MAX_UPLOAD // 1024 // 1024} MB")
        try:
            return await run_in_threadpool(lambda: show(Bundle(zipped=bytes(data), name="uploaded files")))
        except PlatformError as problem:
            raise error(422, "invalid_input", mask(str(problem))) from None

    @api.post("/files/{file_id}/investigate", status_code=202, dependencies=[Depends(from_our_page)])
    def start(file_id: str, checked: Checked) -> dict:
        with lock:
            found = opened.get(file_id)
        if found is None:
            raise error(404, "not_found", "These files are no longer open. Open them again")
        if not checked.name.strip():
            raise error(422, "invalid_input", "Missing or wrong: name")
        bundle, plan, standard = found
        try:
            plan = plan if standard else confirmed(bundle, checked.plan, mask(checked.name.strip()))
            connector = FilesConnector(bundle, plan)
            connector.metric_history(connector.main_metric, 57)     # a wrong column is said now, and not after the start
        except PlatformError as problem:
            raise error(422, "invalid_input", mask(str(problem))) from None
        return {"incident_id": worker.request_files(connector)}
