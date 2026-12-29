"""Where does it break? When no check of the connector shows the wrong step, the sandbox can tell it after a proof.

It runs the pipeline with and without what did the harm, and compares every step for the wrong records. The first step that differs is where it breaks."""
from faultline.connectors.base import Fact
from faultline.engine.chains import with_later
from faultline.engine.impact import wrong_records
from faultline.formats import Names
from faultline.sandbox import SandboxError, pipeline_with

MOST = 200          # records that are compared. More would only take longer
UNKNOWN = "No step differs from normal"         # how the sentence in the location begins


def find_break(run, log, connector, sandbox, order: list[str], code: dict[str, str], undos: dict, results: dict) -> None:
    where, replay = run.location, run.replay
    if where.first_bad_step or not replay.proven or run.detection.actual is None or not hasattr(sandbox, "contents_for"):
        return
    everything = max(results, key=len)
    right = everything - set(with_later(run.suspects, replay.cause_ids + [i for harm in replay.also_harm for i in harm]))
    if not results.get(everything) or not results.get(right):
        return
    records = sorted(map(str, wrong_records(results[everything], results[right])))[:MOST]
    if not records:
        return
    steps, tables = [step for step in order if step in code], []
    asked = {step: sandbox.contents_for(step, records) for step in steps}
    try:
        for on in (everything, right):
            found, _ = sandbox.run(*pipeline_with(order, code, undos, set(on)), asked, connector.record_results_sql(), run.detection.day)
            tables.append({step: found[step].get(None) for step in steps})
    except SandboxError as error:       # then the sentence stays that the step is unknown
        log.trace.add("tool_call", "compare_steps", {"error": str(error)})
        return
    first = next((step for step in steps if tables[0][step] != tables[1][step]), None)
    log.trace.rule("compare_steps", records=len(records), result=first)
    if first is None:
        return
    evidence_id = log.record(Fact("sandbox", f"Compare every step for {len(records)} wrong records, with and without what caused it",
                                  [{"step": step, "same": tables[0][step] == tables[1][step]} for step in steps]))
    where.first_bad_step, where.missing = first, [text for text in where.missing if not text.startswith(UNKNOWN)]
    where.evidence_ids.append(evidence_id)
    step = next((s for s in where.steps if s.name == first), None)
    if step:
        step.ok, step.finding = False, f"the results of the wrong {(run.names or Names()).records} are different here without the cause. The sandbox showed it, because no check of this step did"
        step.evidence_ids.append(evidence_id)
