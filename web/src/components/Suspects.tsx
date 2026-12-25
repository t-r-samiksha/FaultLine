import { NOT_AVAILABLE, suspectStatus, timeText } from "../format";
import { isOver } from "../live";
import type { Commit, Report } from "../types";
import { Tags } from "./Evidence";

/** Who wrote the SQL. Every word is from the repository, so it is shown as plain text. */
function CommitLine({ commit }: { commit: Commit }) {
  if (!commit.found) return <p className="quiet">No commit: {commit.why} <Tags ids={[commit.evidence_id]} /></p>;
  return (
    <details>
      <summary>Commit {commit.commit?.slice(0, 8)} by {commit.author}{commit.at && `, ${timeText(commit.at)}`}</summary>
      <p className="quiet">{commit.message}</p>
      <pre className="look">{commit.diff}</pre>
      <p className="quiet">{commit.link && /^https:\/\/github\.com\//.test(commit.link) && <><a href={commit.link} rel="noreferrer">Open on GitHub</a>. </>}
        The pipeline ran exactly this SQL. A commit alone does not prove that <Tags ids={[commit.evidence_id]} /></p>
    </details>
  );
}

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
              {s.commit && <CommitLine commit={s.commit} />}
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
