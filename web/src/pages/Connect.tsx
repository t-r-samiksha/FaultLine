import { useCallback, useEffect, useState } from "react";
import { Top } from "../components/Top";
import { get } from "../data";
import type { Connection } from "../types";

const WORDS = { ready: "Ready", missing: "Missing", "not possible": "Not possible" };
const STATES = { connected: ["ok-text", "Connected"], "not connected": ["quiet", "Not connected"], "cannot be read": ["bad-text", "Cannot be read"] };

/** What FAULTLINE can read right now, and what that makes possible. The API asks the platform each time. No login is typed here. */
export function ConnectPage() {
  const [found, setFound] = useState<Connection | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const check = useCallback(() => {
    setBusy(true); setProblem("");
    get<Connection>("/connection").then(setFound, (error: Error) => setProblem(error.message)).finally(() => setBusy(false));
  }, []);
  useEffect(check, [check]);
  return <><Top isSaved={false} connected={!problem} /><Connect {...{ found, problem, busy, check }} /></>;
}

export const Guide = () => <a href="https://github.com/t-r-samiksha/FaultLine/blob/main/docs/INTEGRATION.md" rel="noreferrer">The guide</a>;

export function Connect({ found, problem, busy, check }: { found: Connection | null; problem: string; busy: boolean; check: () => void }) {
  return (
    <main>
      <header className="page-head">
        <h1>{found ? `${found.platform_title} is ${found.can_start ? "connected" : "not ready yet"}` : problem ? "The connection does not answer" : "Checking the connection"}</h1>
        <p>FAULTLINE can only read. Works today: pipelines whose steps are SQL, in PostgreSQL, dbt or DuckDB. A developer writes one connector file for each system.</p>
      </header>
      <section className="panel">
        <h2>{found ? <>The connection to {found.platform_title} now</> : "The connection now"}</h2>
        {problem && <p role="alert" className="bad-text">The check could not run: {problem}</p>}
        {found && (
          <div className="wide"><table className="connection">
            <tbody>{found.items.map((item) => (
              <tr key={item.name}>
                <td><b className={item.state === "ready" ? "ok-text" : item.state === "missing" ? "warn-text" : "bad-text"}>{WORDS[item.state]}</b></td>
                <th scope="row">{item.name}</th>
                <td>{item.text}{item.hint && <details><summary>What to write</summary><p>{item.hint.good_for}.</p><p>{item.hint.write.split("`").map((part, n) => n % 2 ? <code key={n}>{part}</code> : part)}.</p><pre className="hint">{item.hint.example}</pre></details>}</td>
              </tr>))}</tbody>
          </table></div>
        )}
        <p><button disabled={busy} onClick={check}>{busy ? "Asking the platform" : "Check again"}</button></p>
      </section>
      {found && <section className="panel"><h2>Best verdict that is possible</h2><ul className="plain">{found.best.map((text) => <li key={text}>{text}</li>)}</ul></section>}
      {found && (
        <section className="panel">
          <h2>Every connector</h2>
          <p>Each one can only read. Connect the ones you need. An investigation works without the others.</p>
          <div className="wide"><table className="connection">
            <thead><tr><th scope="col">State</th><th scope="col">System</th><th scope="col">Now</th><th scope="col">Tested with</th><th scope="col">Best verdict</th></tr></thead>
            <tbody>{found.systems.map((system) => (
              <tr key={system.name}>
                <td><span className={STATES[system.state][0]}>{STATES[system.state][1]}</span></td>
                <th scope="row">{system.name}<br /><span className="quiet">{system.kind}</span></th>
                <td>{system.text}</td><td>{system.tested}</td><td>{system.best}</td>
              </tr>))}</tbody>
          </table></div>
        </section>
      )}
      <section className="panel">
        <h2>Connect your own system</h2>
        <ol className="steps">
          <li><b>Give a read-only login.</b> Put its address in <code>.env</code> on the computer that runs FAULTLINE. This page never asks for a password.</li>
          <li><b>Add one connector file.</b> <code>faultline new-connector</code> makes a commented one with its test, in your own folder. Change its queries. <Guide /> explains each one.</li>
          <li><b>Check and start.</b> <code>faultline check</code> says what works, and <code>faultline start</code> runs the watcher and this page. It sees every new pipeline run by itself.</li>
        </ol>
      </section>
    </main>
  );
}
