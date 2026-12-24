import { isOver } from "../live";
import type { Report } from "../types";

// The step names in the trace, and the stage each belongs to.
const STAGE: Record<string, string> = {
  jobs: "Locate", locate: "Locate", suspects: "Suspects", replay: "Replay", notes: "Suspects",
  checks: "Verdict", next_checks: "Verdict", verdict: "Verdict", impact: "Verdict", report: "Verdict",
};

/** The stage of the newest state in the trace, or null when the investigation is over. */
export function currentStage(report: Report): string | null {
  if (report.status === undefined || isOver(report.status)) return null;
  const states = (report.trace?.items ?? []).filter((s) => s.kind === "state");
  const last = states[states.length - 1];
  if (isOver(last?.name)) return "Verdict"; // the report is being saved
  return STAGE[String(last?.detail.step)] ?? "Detect";
}

/** Each stage is marked from what the report contains. */
export function Progress({ report }: { report: Report }) {
  const normal = report.detection?.status === "normal", now = currentStage(report);
  const skipped = now ? "Waiting" : normal ? "Not needed" : "Not done";
  const stages: [string, string][] = [
    ["Detect", report.detection ? "Done" : skipped],
    ["Locate", report.location ? "Done" : skipped],
    ["Suspects", report.suspects?.length ? "Done" : skipped],
    ["Replay", report.replay?.ran ? "Done" : report.replay ? "Did not run" : skipped],
    ["Verdict", report.verdict ? "Done" : skipped],
  ];
  const runs = report.replay?.runs.length;
  return (
    <div className="progress">
      <ol aria-label="Progress">
        {stages.map(([name, state]) => {
          const word = name === now ? "Running" : state;
          return (
            <li key={name} className={word === "Running" ? "now" : word === "Done" ? "done" : ""}>
              <strong>{name}</strong> <span>{word}</span>
            </li>
          );
        })}
      </ol>
      {runs !== undefined && <p>{runs} replay {runs === 1 ? "run" : "runs"}</p>}
    </div>
  );
}
