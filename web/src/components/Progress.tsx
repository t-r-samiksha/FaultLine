import type { Report } from "../types";

/** Each stage is marked from what the report contains. */
export function Progress({ report }: { report: Report }) {
  const normal = report.detection?.status === "normal";
  const skipped = normal ? "Not needed" : "Not done";
  const stages: [string, string][] = [
    ["Detect", report.detection ? "Done" : "Not done"],
    ["Locate", report.location ? "Done" : skipped],
    ["Suspects", report.suspects?.length ? "Done" : skipped],
    ["Replay", report.replay?.ran ? "Done" : report.replay ? "Did not run" : skipped],
    ["Verdict", report.verdict ? "Done" : skipped],
  ];
  const runs = report.replay?.runs.length;
  return (
    <div className="progress">
      <ol aria-label="Progress">
        {stages.map(([name, state]) => (
          <li key={name} className={state === "Done" ? "done" : ""}>
            <strong>{name}</strong> <span>{state}</span>
          </li>
        ))}
      </ol>
      {runs !== undefined && <p>{runs} replay {runs === 1 ? "run" : "runs"}</p>}
    </div>
  );
}
