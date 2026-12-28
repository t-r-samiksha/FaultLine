import { useEffect, useState } from "react";
import { Top } from "../components/Top";
import { HAS_SAVED, listIncidents } from "../data";
import { dayText, FIX_WORDS, metricName, metricValue, verdictWords } from "../format";
import { isOver, useIncidents } from "../live";
import type { IncidentRow } from "../types";

/** The live list. A new investigation appears by itself. */
export function IncidentsPage() {
  const { rows, connected } = useIncidents();
  if (rows) return <Incidents rows={rows} isSaved={false} connected={connected} />;
  return (
    <>
      <Top isSaved={false} connected={connected} />
      <main className="message" role="status">
        {connected ? "Loading incidents" : <><h1>Connection lost</h1><p>Trying again. Is FAULTLINE running?{HAS_SAVED && <> You can also look at the <a href="/saved">saved runs</a>.</>}</p></>}
      </main>
    </>
  );
}

export function SavedIncidentsPage() {
  const [rows, setRows] = useState<IncidentRow[] | null>(null);
  useEffect(() => { listIncidents().then((found) => setRows(found.rows)); }, []);
  return rows ? <Incidents rows={rows} isSaved /> : <main className="message" role="status">Loading saved runs</main>;
}

function whatWasFound(row: IncidentRow): string {
  if (!isOver(row.status)) return "Investigating now";
  if (row.status === "failed") return "The investigation did not finish";
  if (row.causes.length) return row.causes.join(" + ");
  if (row.finding) return `Finding: ${row.finding}`;
  return row.result === "normal" ? "The number is within its normal range" : "No cause named";
}

export function Incidents({ rows, isSaved, connected }: { rows: IncidentRow[]; isSaved: boolean; connected?: boolean }) {
  return (
    <>
      <Top isSaved={isSaved} connected={connected} />
      <main>
        <h1>{isSaved ? "Saved runs" : "Incidents"}</h1>
        {rows.length === 0 ? <p className="panel">No incidents yet. The platform is being watched, and every new pipeline run appears here by itself.</p> : (
          <table className="incidents panel">
            <thead>
              <tr>
                <th scope="col">Incident</th><th scope="col">Number</th><th scope="col">Severity</th>
                <th scope="col">Verdict</th><th scope="col">What was found</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const running = !isOver(row.status);
                const verdict = running ? { text: "Investigating", look: "running" } : verdictWords(row.verdict, row.result ?? undefined);
                return (
                  <tr key={row.incident_id}>
                    <td>
                      <a href={`${isSaved ? "/saved/incidents" : "/incidents"}/${row.incident_id}`}>{row.incident_id}</a>
                      {row.day && <span className="quiet">{dayText(row.day)}</span>}
                    </td>
                    <td>
                      {row.metric ? [{ metric: row.metric, measure: row.measure, actual: row.actual, expected: row.expected, wrong: row.result === "incident" },
                        ...row.also_wrong.map((n) => ({ ...n, wrong: true }))].map((n) => (
                        <div key={n.metric}>
                          {metricName(n.metric)} <b className={n.wrong ? "bad-text" : ""}>{metricValue(n.actual, n)}</b>
                          <span className="quiet"> normally {metricValue(n.expected, n)}</span>
                        </div>
                      )) : running ? "being measured" : "not available"}
                    </td>
                    <td>{row.severity ? <b>{row.severity}</b> : row.result === "normal" ? "None" : running ? "" : "not available"}</td>
                    <td><span className={`verdict ${verdict.look}`}>{verdict.text}</span>{row.fix && <span className="quiet">Fix: {FIX_WORDS[row.fix] ?? row.fix}</span>}</td>
                    <td>{whatWasFound(row)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </main>
    </>
  );
}
