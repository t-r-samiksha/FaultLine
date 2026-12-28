import { Brand } from "../components/Top";
import { Guide } from "./Connect";

/** Shown on every address while no connector is loaded. The problem comes from the program, word for word. */
export function Setup({ problem, folder }: { problem: string; folder: string }) {
  return (
    <>
      <header className="top"><Brand /></header>
      <main>
        <header>
          <h1>Connect your platform first</h1>
          <p>FAULTLINE is running, but it watches nothing yet. It was started in <code>{folder}</code>.</p>
        </header>
        <section className="panel"><h2>What is missing</h2><p role="alert">{problem}</p></section>
        <section className="panel">
          <h2>Next steps</h2>
          <p>Stop FAULTLINE with Ctrl+C, and do this in that folder:</p>
          <ol className="steps">
            <li><b>Make the files.</b> <code>faultline new-connector</code> writes a commented starter connector, its test, a sandbox and the file <code>.env</code>. It replaces nothing.</li>
            <li><b>Give a login that can only read.</b> Put it in <code>.env</code> as <code>PLATFORM_DB_URL</code>. This page never asks for a password.</li>
            <li><b>Start the sandbox.</b> <code>docker compose -f faultline_sandbox/docker-compose.yml up -d --wait</code></li>
            <li><b>Change the queries</b> to your own tables, at every place marked CHANGE. <Guide /> explains each one.</li>
            <li><b>Check and start.</b> <code>faultline check</code>, and then <code>faultline start</code>.</li>
          </ol>
        </section>
      </main>
    </>
  );
}
