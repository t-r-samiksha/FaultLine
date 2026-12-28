import { useEffect, useState } from "react";
import { Top } from "../components/Top";
import { get } from "../data";
import { investigateFiles, openExample, openZip } from "../decide";
import type { FileRole, Opened } from "../types";

/** Open an incident that was given as files. In an unknown layout a person confirms which file is what. */
export function FilesPage() {
  const [examples, setExamples] = useState<string[]>([]);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  useEffect(() => { get<{ items: string[] }>("/files").then((found) => setExamples(found.items), (error: Error) => setProblem(error.message)); }, []);
  const act = async (work: () => Promise<void>) => {
    setBusy(true); setProblem("");
    try { await work(); } catch (error) { setProblem((error as Error).message); }
    setBusy(false);
  };
  const open = (work: () => Promise<Opened>) => act(async () => { setOpened(null); setOpened(await work()); });
  const start = (files: Opened) => act(async () => {
    const { incident_id } = await investigateFiles(files.file_id, files.plan, name || "nobody, because the layout is the standard one");
    window.location.assign(`/incidents/${incident_id}`);
  });
  return <><Top isSaved={false} connected /><Files {...{ examples, opened, problem, busy, name, setName, open, start, setOpened }} /></>;
}

interface Shown {
  examples: string[]; opened: Opened | null; problem: string; busy: boolean; name: string; setName: (name: string) => void;
  open: (work: () => Promise<Opened>) => void; start: (files: Opened) => void; setOpened: (files: Opened) => void;
}

export function Files({ examples, opened, problem, busy, name, setName, open, start, setOpened }: Shown) {
  const change = (file: string, to: Partial<FileRole>) => opened && setOpened({
    ...opened, plan: { ...opened.plan, files: opened.plan.files.map((f) => (f.file === file ? { ...f, ...to } : f)) } });
  return (
    <main>
      <header className="page-head">
        <h1>Open incident files</h1>
        <p>For a system that you may not connect: give FAULTLINE a ZIP with the number, the runs, the changes, the logs and the SQL. The files are only read, and they are not saved.</p>
      </header>
      <section className="panel">
        <h2>Choose the files</h2>
        <label>A ZIP file from your computer<input type="file" accept=".zip" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; if (file) open(() => openZip(file)); }} /></label>
        {examples.length > 0 && <><p>Or files that are here already:</p>
          <p className="buttons">{examples.map((e) => <button key={e} disabled={busy} onClick={() => open(() => openExample(e))}>{e}</button>)}</p></>}
        <p className="quiet"><a href="https://github.com/t-r-samiksha/FaultLine/tree/main/incident_files/template" rel="noreferrer">The template in FAULTLINE's repository</a> shows the standard layout.</p>
        {busy && <p role="status">Reading</p>}
        {problem && <p role="alert" className="bad-text">{problem}</p>}
      </section>
      {opened && (
        <section className="panel">
          <h2>{opened.standard ? "The standard layout: every file is known" : "Please check which file is what"}</h2>
          {!opened.standard && <p>These names are not from the standard layout, so what you see is a suggestion. FAULTLINE starts only after you confirm it.</p>}
          {opened.said.map((text) => <p key={text} className="quiet">{text}</p>)}
          <div className="wide"><table className="connection">
            <thead><tr><th scope="col">File</th><th scope="col">It holds</th><th scope="col">Columns</th></tr></thead>
            <tbody>{opened.plan.files.map((f) => {
              const unknown = opened.unknown.includes(f.file), role = opened.roles[f.role];
              return (
                <tr key={f.file}>
                  <th scope="row">{f.file}{unknown && <pre className="look">{opened.looks[f.file]}</pre>}</th>
                  <td>{unknown ? <select aria-label={`What ${f.file} holds`} value={f.role} onChange={(e) => change(f.file, { role: e.target.value, columns: {} })}>
                    {[...(opened.columns[f.file] ? [...Object.keys(opened.roles), "table"] : []), ...(f.file.toLowerCase().endsWith(".sql") ? ["sql"] : []), "log", "ignore"].map((r) => <option key={r}>{r}</option>)}</select> : f.role}</td>
                  <td>{unknown && (f.role === "table" || f.role === "sql") && <label className="pair">{f.role === "sql" ? "Name of the step" : "Name of the table"}
                    <input value={f.name ?? ""} maxLength={63} onChange={(e) => change(f.file, { name: e.target.value })} /></label>}
                    {unknown && f.role === "sql" && <label className="pair">Version<input value={f.version ?? ""} maxLength={20} onChange={(e) => change(f.file, { version: e.target.value })} /></label>}
                    {unknown && role && [...role.needed, ...role.optional].map((ours) => (
                    <label key={ours} className="pair">{ours}{role.needed.includes(ours) && " (needed)"}{" "}
                      <select value={f.columns[ours] ?? (opened.columns[f.file]?.includes(ours) ? ours : "")} onChange={(e) => change(f.file, { columns: { ...f.columns, [ours]: e.target.value } })}>
                        <option value="">not in the file</option>{opened.columns[f.file]?.map((c) => <option key={c}>{c}</option>)}</select></label>))}</td>
                </tr>);
            })}</tbody>
          </table></div>
          {opened.plan.found.length > 0 && <><h3>Changes found in the logs</h3>
            <ul className="plain">{opened.plan.found.map((c) => <li key={`${c.file}:${c.line}`}><b>{c.file}, line {c.line}</b> {c.quote} <span className="who">{c.found_by === "ai" ? "Found by the AI, and checked word for word" : "Found by fixed rules"}</span></li>)}</ul></>}
          {!opened.standard && <label>Your name<input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></label>}
          <button disabled={busy || (!opened.standard && !name.trim())} onClick={() => start(opened)}>{opened.standard ? "Investigate" : "This is right. Investigate"}</button>
        </section>
      )}
    </main>
  );
}
