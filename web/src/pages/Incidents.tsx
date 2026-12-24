import { useEffect, useState } from "react";
import { Top } from "../components/Top";
import { listIncidents } from "../data";
import { dayText, metricName, metricValue, verdictWords } from "../format";
import type { IncidentRow } from "../types";

export function IncidentsPage() {
  const [loaded, setLoaded] = useState<{ rows: IncidentRow[]; isSaved: boolean } | null>(null);
  const [failed, setFailed] = useState(false);
  const load = () => {
    setFailed(false);
    listIncidents().then(setLoaded, () => setFailed(true));
  };
  useEffect(load, []);

  if (failed)
    return (
      <main className="message" role="alert">
        <h1>Could not load the incidents</h1>
        <p>The connection may be lost.</p>
        <button type="button" onClick={load}>Retry</button>
      </main>
    );
  if (!loaded) return <main className="message" role="status">Loading incidents</main>;
  return <Incidents {...loaded} />;
}

function whatWasFound(row: IncidentRow): string {
  if (row.causes.length) return row.causes.join(" + ");
  if (row.finding) return `Finding: ${row.finding}`;
  return row.detection?.status === "normal" ? "The number is within its normal range" : "No cause named";
}

export function Incidents({ rows, isSaved }: { rows: IncidentRow[]; isSaved: boolean }) {
  return (
    <>
      <Top isSaved={isSaved} />
      <main>
        <h1>Incidents</h1>
        {rows.length === 0 ? <p className="panel">No incidents yet. The platform is being watched.</p> : (
          <table className="incidents panel">
            <thead>
              <tr>
                <th scope="col">Incident</th><th scope="col">Number</th><th scope="col">Severity</th>
                <th scope="col">Verdict</th><th scope="col">What was found</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const d = row.detection;
                const verdict = verdictWords(row.verdict, d?.status);
                return (
                  <tr key={row.incident_id}>
                    <td>
                      <a href={`/incidents/${row.incident_id}`}>{row.incident_id}</a>
                      {d && <span className="quiet">{dayText(d.day)}</span>}
                    </td>
                    <td>
                      {d ? [d, ...row.also_wrong].map((n) => (
                        <div key={n.metric}>
                          {metricName(n.metric)} <b className={n.status === "incident" ? "bad-text" : ""}>{metricValue(n.actual, n.metric)}</b>
                          <span className="quiet"> normally {metricValue(n.expected, n.metric)}</span>
                        </div>
                      )) : "not available"}
                    </td>
                    <td>{d?.severity ? <b>{d.severity}</b> : d?.status === "normal" ? "None" : "not available"}</td>
                    <td><span className={`verdict ${verdict.look}`}>{verdict.text}</span></td>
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
