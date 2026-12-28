import { NOT_AVAILABLE, titleOf } from "../format";
import type { Location, Names } from "../types";
import { Tags } from "./Evidence";

function stepWord(ok: boolean | null, hasChecks = true) {
  return !hasChecks ? "No check for this step" : ok === null ? "Not checked" : ok ? "OK" : "Wrong";
}

/** The steps in order. Everything from the first bad step on sits lower, like ground after a fault. */
export function Where({ location, names }: { location: Location | null; names?: Names | null }) {
  if (!location) return <section className="panel"><h2>Where it breaks</h2><p>{NOT_AVAILABLE}</p></section>;
  const breakAt = location.steps.findIndex((s) => s.name === location.first_bad_step);
  const first = location.steps[breakAt];
  return (
    <section className="panel">
      <h2>Where it breaks</h2>
      <ol className="checked">
        {location.steps.map((s, i) => (
          <li key={s.name} className={`${s.ok === null ? "unknown" : s.ok ? "ok" : "bad"} ${breakAt >= 0 && i >= breakAt ? "after" : ""} ${i === breakAt ? "break" : ""}`}>
            <b>{titleOf(s.name, names)}</b> <code>{s.name}</code>
            <span>{i === breakAt ? "First wrong step" : stepWord(s.ok, s.has_checks)}</span>
          </li>
        ))}
      </ol>
      {first ? (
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
          <code>{s.field} = {s.value}</code>: {s.bad} of {s.records} are bad, which explains {s.explains_pct}% of the extra bad records <Tags ids={s.evidence_ids} />
        </p>
      ))}
      <p>Bad priority records counted for severity: {location.priority_bad ?? NOT_AVAILABLE}</p>
      {location.missing.map((m) => <p key={m}>Missing: {m}</p>)}
    </section>
  );
}
