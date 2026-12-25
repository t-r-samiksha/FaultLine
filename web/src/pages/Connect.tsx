import { useCallback, useEffect, useState } from "react";
import { Top } from "../components/Top";
import { get } from "../data";
import type { Connection } from "../types";

const WORDS = { ready: "Ready", missing: "Missing", "not possible": "Not possible" };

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

export function Connect({ found, problem, busy, check }: { found: Connection | null; problem: string; busy: boolean; check: () => void }) {
  return (
    <main>
      <header>
        <h1>Connect your own system</h1>
        <p>Works today: PostgreSQL-compatible systems whose pipeline steps are SQL. A developer writes one connector file for each system.</p>
      </header>
      <section className="panel">
        <h2>Three steps</h2>
        <ol className="steps">
          <li><b>Give a read-only login.</b> Put its address in <code>.env</code> on the computer that runs FAULTLINE. This page never asks for a password.</li>
          <li><b>Add one connector file.</b> Copy <code>faultline/connectors/starter.py</code> and its test, and change the queries. <code>docs/INTEGRATION.md</code> explains each one.</li>
          <li><b>Start.</b> The watcher sees every new pipeline run by itself. Or your system sends a signal after each run, as <code>docs/INTEGRATION.md</code> shows.</li>
        </ol>
      </section>
      <section className="panel">
        <h2>{found ? <>The connection to <code>{found.platform}</code> now</> : "The connection now"}</h2>
        {problem && <p role="alert" className="bad-text">The check could not run: {problem}</p>}
        {found && (
          <div className="wide"><table className="connection">
            <tbody>{found.items.map((item) => (
              <tr key={item.name}>
                <td><b className={item.state === "ready" ? "ok-text" : item.state === "missing" ? "warn-text" : "bad-text"}>{WORDS[item.state]}</b></td>
                <th scope="row">{item.name}</th><td>{item.text}</td>
              </tr>))}</tbody>
          </table></div>
        )}
        <p><button disabled={busy} onClick={check}>{busy ? "Asking the platform" : "Check again"}</button></p>
      </section>
      {found && <section className="panel"><h2>Best verdict that is possible</h2><ul className="plain">{found.best.map((text) => <li key={text}>{text}</li>)}</ul></section>}
    </main>
  );
}
