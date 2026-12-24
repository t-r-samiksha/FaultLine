import { NOT_AVAILABLE, suspectStatus, timeText } from "../format";
import { isOver } from "../live";
import type { Report } from "../types";
import { Tags } from "./Evidence";

export function Suspects({ report }: { report: Report }) {
  const suspects = report.suspects;
  const runs = report.replay?.runs ?? [];
  const running = report.status !== undefined && !isOver(report.status);
  if (!suspects?.length)
    return <section className="panel"><h2>Suspects</h2><p>{running ? "Not listed yet" : suspects ? "No recent changes were found." : NOT_AVAILABLE}</p></section>;
  const causesFirst = [...suspects].sort((a, b) => Number(b.status === "cause") - Number(a.status === "cause"));
  return (
    <section className="panel">
      <h2>Suspects</h2>
      <ul className="suspects">
        {causesFirst.map((s) => (
          <li key={s.suspect_id}>
            <span className={`status ${s.status}`}>{suspectStatus(s, runs)}</span>
            <div>
              <strong>{s.summary}</strong>
              <p>{s.reason ?? (running ? "Can be undone, so replay tests it" : `Reason: ${NOT_AVAILABLE}`)}</p>
              {s.status === "cause" && <Tags ids={s.evidence_ids} />}
              <details>
                <summary>{s.suspect_id} details{s.status !== "cause" && " and evidence"}</summary>
                <p className="quiet">{s.change_ref}, {s.layer}: {s.target}, {timeText(s.effective_at)}</p>
                {s.could_alter_reason && <p className="quiet">{s.could_alter_reason}</p>}
                {s.status !== "cause" && <Tags ids={s.evidence_ids} />}
              </details>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
