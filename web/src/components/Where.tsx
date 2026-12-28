import { NOT_AVAILABLE, stoppedStep, titleOf } from "../format";
import type { Detection, Location, Names } from "../types";
import { Tags } from "./Evidence";

function stepWord(ok: boolean | null, hasChecks = true) {
  return !hasChecks ? "No check for this step" : ok === null ? "Not checked" : ok ? "OK" : "Wrong";
}

/** The steps in order. Everything from the first bad step on sits lower, like ground after a fault. */
export function Where({ location, names, detection }: { location: Location | null; names?: Names | null; detection?: Detection | null }) {
  if (!location) return <section className="panel"><h2>Where it breaks</h2><p>{NOT_AVAILABLE}</p></section>;
  const stopped = stoppedStep(detection), breakAt = location.steps.findIndex((s) => s.name === (stopped ?? location.first_bad_step));
  const first = location.steps[breakAt];
  return (
    <section className="panel">
      <h2>Where it breaks</h2>
      <ol className="checked">
        {location.steps.map((s, i) => (
          <li key={s.name} className={`${s.ok === null ? "unknown" : s.ok ? "ok" : "bad"} ${breakAt >= 0 && i >= breakAt ? "after" : ""} ${i === breakAt ? "break" : ""}`}>
            <b>{titleOf(s.name, names)}</b> <code>{s.name}</code>
            <span>{i === breakAt ? (stopped ? "Stopped here" : "First wrong step") : stopped && breakAt >= 0 && i > breakAt ? "Did not run" : stepWord(s.ok, s.has_checks)}</span>
          </li>
        ))}
      </ol>
      {stopped ? <p>“{titleOf(stopped, names)}” stopped before it finished{detection?.job_error ? `: ${detection.job_error.text}` : "."}</p> : first ? (
        <>
          <h3>What changed at <code>{first.name}</code> <Tags ids={first.evidence_ids} /></h3>
          <ul className="plain">
            {first.finding?.split("; ").map((f) => <li key={f}>{f}</li>) ?? <li>{NOT_AVAILABLE}</li>}
          </ul>
        </>
      ) : <p>First wrong step: {NOT_AVAILABLE}</p>}
      <h3>Shared by the affected records</h3>
      {location.shared_by_affected.length === 0 && <p>No single shared value was found.</p>}
      {location.shared_by_affected.map((s) => (
        <p key={s.field + s.value}>
          <b>{names?.titles[s.field] ?? s.field} {s.value}</b>: {s.bad} of {s.records} {names?.records ?? "records"} are {names?.bad ?? "bad"}, which explains {s.explains_pct}% of the damage <Tags ids={s.evidence_ids} />
        </p>
      ))}
      <p>Bad priority records counted for severity: {location.priority_bad ?? NOT_AVAILABLE}</p>
      {location.missing.map((m) => <p key={m}>Missing: {m}</p>)}
    </section>
  );
}
