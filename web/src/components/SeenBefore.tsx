import { titleOf } from "../format";
import type { Report } from "../types";

/** A solved incident that looked the same. It says what was the same, and that this proves nothing. */
export function SeenBefore({ report, stopped = false }: { report: Report; stopped?: boolean }) {
  const seen = report.seen_before;
  if (!seen) return null;
  const alike = (report.suspects ?? []).filter((s) => seen.suspect_ids.includes(s.suspect_id));
  return (
    <section className="panel" aria-labelledby="seen-before">
      <h2 id="seen-before">This looks like <a href={`/incidents/${seen.incident_id}`}>{seen.incident_id}</a></h2>
      <p>{seen.title}. The cause then: {seen.causes.join(" + ")}.</p>
      <ul className="plain">
        {seen.step && <li>The same first wrong step: {titleOf(seen.step, report.names)}</li>}
        {seen.groups.map((g) => { const [field, value] = g.split(" = "); return <li key={g}>The same group of {report.names?.records ?? "records"}: {titleOf(field, report.names)} {value}</li>; })}
        {alike.map((s) => <li key={s.suspect_id}>The same kind of change: {s.summary}{!stopped && ". It was tested first"}</li>)}
      </ul>
      <p className="quiet">This is only a hint. It is no evidence, and it never decides the verdict.</p>
    </section>
  );
}
