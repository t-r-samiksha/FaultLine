import { inWords, metricValue, NOT_AVAILABLE, titleOf } from "../format";
import type { Report } from "../types";
import { Tags } from "./Evidence";

export function Why({ report }: { report: Report }) {
  const chain = report.verdict?.causal_chain ?? [];
  return (
    <section className="panel">
      <h2>{report.verdict?.verdict === "PROVEN" ? "How we know" : "What we know"}</h2>
      {chain.length === 0 && <p>{NOT_AVAILABLE}</p>}
      <ol className="chain">
        {chain.map((c) => <li key={c.text}>{inWords(c.text, report)} <Tags ids={c.evidence_ids} /></li>)}
      </ol>
    </section>
  );
}

export function OtherNumbers({ report }: { report: Report }) {
  const past = report.detection?.past_check;
  return (
    <section className="panel">
      <h2>Other numbers checked</h2>
      {!report.watched ? <p>{NOT_AVAILABLE}</p> : report.watched.length === 0 ? <p>None</p> : report.watched.map((w) => (
        <p key={w.metric}>
          {titleOf(w.metric, report.names)} was {metricValue(w.actual, w)}, normally {metricValue(w.expected, w)}:{" "}
          <b>{{ incident: "wrong", normal: "normal", uncertain: "uncertain" }[w.status]}</b> <Tags ids={w.evidence_ids} />
        </p>
      ))}
      {past && <p>Past days: {past}</p>}
    </section>
  );
}
