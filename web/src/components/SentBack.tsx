import { useState } from "react";
import { sendBack } from "../decide";
import { verdictWords } from "../format";
import type { Report } from "../types";

/** After an engineer sent the incident back: the note, what it points to, and the result before and now. */
export function SentBack({ report }: { report: Report }) {
  const asked = report.sent_back;
  if (!asked) return null;
  const causes = (report.suspects ?? []).filter((s) => report.verdict?.cause_ids.includes(s.suspect_id)).map((s) => s.summary);
  const rows = [...(report.earlier ?? []).map((e) => ({ name: e.round ? `Round ${e.round}` : "First result", verdict: e.verdict, causes: e.causes })),
    { name: `Round ${asked.round}, now`, verdict: report.verdict?.verdict ?? null, causes }];
  return (
    <section className="panel">
      <h2>Sent back by an engineer</h2>
      <p>&quot;{asked.note}&quot; <span className="quiet">{asked.name}, {asked.at.slice(0, 16).replace("T", " ")} UTC. The name is not verified. The note only chose what to test.</span></p>
      <ul className="plain">{asked.points_to.map((c) => <li key={c.change_ref}><b>{c.change_ref}</b> {c.summary}. {c.result}</li>)}</ul>
      <div className="wide"><table className="connection">
        <thead><tr><th scope="col">Result</th><th scope="col">Verdict</th><th scope="col">Causes</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.name}><th scope="row">{r.name}</th><td>{r.verdict ? verdictWords(r.verdict).text : "Investigating"}</td><td>{r.causes.join(" + ") || "none named"}</td></tr>)}</tbody>
      </table></div>
    </section>
  );
}

const MOST = 3;

/** For an incident without a fix: tell FAULTLINE what else to test. */
export function SendBackForm({ report }: { report: Report }) {
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState(report.progress?.again_problem ?? "");
  if ((report.earlier?.length ?? 0) >= MOST) return <p className="panel quiet">This incident was investigated again {MOST} times, which is the limit.</p>;
  const send = () => sendBack(report.incident_id, note, name).then(() => window.location.reload(), (error: Error) => setProblem(error.message));
  return (
    <details className="panel">
      <summary>Something is missing? Send it back with a note</summary>
      <p className="quiet">Name a change ID, a step, a table or a setting. FAULTLINE finds it in the company&apos;s records, tests it, and the same rules decide.</p>
      <label>Your name<input value={name} maxLength={100} autoComplete="name" onChange={(e) => setName(e.target.value)} /></label>
      <label>Note<textarea value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></label>
      <button disabled={!note.trim() || !name.trim()} onClick={send}>Investigate again</button>
      {problem && <p role="alert" className="bad-text">{problem}</p>}
    </details>
  );
}
