import { inWords } from "../format";
import { Tags } from "./Evidence";
import type { Report } from "../types";

/** The further checks of an open case, made before the verdict. Who chose each one, and what it changed. */
export function Rounds({ report }: { report: Report }) {
  const rounds = report.rounds ?? [];
  if (!rounds.length && !report.rounds_stopped) return null;
  return (
    <section className="panel rounds">
      <h2>What we checked next</h2>
      <p className="quiet">The case was still open. The AI can choose what to check next. It never decides the verdict: our code runs each check, and fixed rules look at the result.</p>
      <ol>
        {rounds.map((r) => (
          <li key={r.number}>
            <h3>{r.question} <span className="who">{r.chosen_by === "ai" ? "Chosen by the AI" : "Chosen by the fixed order"}</span></h3>
            <dl>
              <dt>Unknown</dt><dd>{inWords(r.unknown, report)}</dd>
              <dt>Why this check</dt><dd>{r.why}</dd>
              <dt>What came back</dt><dd>{r.check_id.startsWith("test_") ? r.came_back : `${r.rows} rows`} <Tags ids={r.evidence_ids} /></dd>
              <dt>What it changed</dt><dd><b>{inWords(r.changed, report)}</b></dd>
            </dl>
          </li>
        ))}
      </ol>
      {report.rounds_stopped && <p>{report.rounds_stopped}</p>}
    </section>
  );
}
