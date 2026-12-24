import { NOT_AVAILABLE } from "../format";
import type { Report } from "../types";
import { Tags } from "./Evidence";

export function Why({ report }: { report: Report }) {
  const chain = report.verdict?.causal_chain ?? [];
  const proven = report.verdict?.verdict === "PROVEN";
  return (
    <section className="panel">
      <h2>{proven ? "Why" : "What we know"}</h2>
      {report.verdict?.finding && <p>Finding: <strong>{report.verdict.finding}</strong></p>}
      {chain.length === 0 && <p>{NOT_AVAILABLE}</p>}
      <ol className="chain">
        {chain.map((c) => <li key={c.text}>{c.text} <Tags ids={c.evidence_ids} /></li>)}
      </ol>
    </section>
  );
}

export function Impact({ report }: { report: Report }) {
  const shared = report.location?.shared_by_affected[0];
  const priority = report.location?.priority_bad;
  return (
    <section className="panel">
      <h2>Impact</h2>
      <dl>
        <dt>Total records wrongly counted</dt>
        <dd>{NOT_AVAILABLE}</dd>
        <dt>Bad records in the affected group{shared && <> (<code>{shared.field} = {shared.value}</code>)</>}</dt>
        <dd>{shared ? <>{shared.bad} of {shared.records} <Tags ids={shared.evidence_ids} /></> : NOT_AVAILABLE}</dd>
        <dt>Bad priority records in that group</dt>
        <dd>{priority !== null && priority !== undefined ? <>{priority} {shared && <Tags ids={shared.evidence_ids} />}</> : NOT_AVAILABLE}</dd>
      </dl>
    </section>
  );
}

export function OtherNumbers({ report }: { report: Report }) {
  return (
    <section className="panel">
      <h2>Also in this report</h2>
      <dl>
        <dt>Other numbers checked</dt>
        <dd>
          {!report.watched ? NOT_AVAILABLE : report.watched.length === 0 ? "None" : report.watched.map((w) => (
            <div key={w.metric}><code>{w.metric}</code> {w.actual ?? "no number"}, normally {w.expected ?? NOT_AVAILABLE}: {w.status} <Tags ids={w.evidence_ids} /></div>
          ))}
        </dd>
        <dt>Reasoning trace</dt>
        <dd>{NOT_AVAILABLE}</dd>
      </dl>
    </section>
  );
}
