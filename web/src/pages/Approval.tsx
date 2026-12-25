import { useEffect, useState } from "react";
import { Top } from "../components/Top";
import { NotFound } from "../data";
import { checkRecovery, chosenFix, decide, draftPackage, patchLink, readPackage, reportApplied } from "../decide";
import { FIX_WORDS } from "../format";
import type { FixTest, Package } from "../types";

const TESTS = ["recovered", "repaired", "honest", "contained", "reversible"];
const CHECK_MS = 5000;

/** Review the tested fixes, decide, and see whether the number recovered. FAULTLINE applies nothing. */
export function ApprovalPage({ id }: { id: string }) {
  const [pack, setPack] = useState<Package | null | undefined>();     // null: nothing was drafted yet
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const read = () => readPackage(id).then(setPack, (error) => (error instanceof NotFound ? setPack(null) : setProblem(String(error.message))));
  useEffect(() => { void read(); }, [id]);

  /** Do one thing, then read the package again, so the page always shows what is saved. */
  const act = async (work: () => Promise<unknown>) => {
    setBusy(true); setProblem("");
    try { await work(); setNote(""); } catch (error) { setProblem((error as Error).message); }
    await read(); setBusy(false);
  };
  // After the approval FAULTLINE looks at every new pipeline run by itself, so this page only reads what it found.
  const approved = pack?.status === "approved";
  useEffect(() => {
    if (!approved) return;
    const timer = setInterval(() => void read(), CHECK_MS);
    return () => clearInterval(timer);
  }, [approved, id]);
  const waiting = pack?.status === "verifying";
  useEffect(() => {
    if (!waiting) return;
    const look = () => checkRecovery(id).then(read, (error) => setProblem(error.message));
    void look();
    const timer = setInterval(look, CHECK_MS);
    return () => clearInterval(timer);
  }, [waiting, id]);

  return <Approval {...{ id, pack, problem, busy, note, setNote, act }} />;
}

interface Shown {
  id: string; pack: Package | null | undefined; problem: string; busy: boolean; note: string;
  setNote: (note: string) => void; act: (work: () => Promise<unknown>) => void;
}

export function Approval({ id, pack, problem, busy, note, setNote, act }: Shown) {
  const draft = <button disabled={busy} onClick={() => act(() => draftPackage(id))}>{busy ? "Testing fixes in the sandbox" : "Draft and test fixes"}</button>;
  const chosen = pack && chosenFix(pack);
  return (
    <>
      <Top isSaved={false} connected />
      <main>
        <header>
          <p className="quiet"><a href={`/incidents/${id}`}>Back to {id}</a>{pack && <>, package version {pack.version}</>}</p>
          <h1>{pack ? pack.summary : "Fixes for this incident"}</h1>
          {pack && <p>Status: <b>{FIX_WORDS[pack.status] ?? pack.status}</b></p>}
        </header>
        {pack?.status === "resolved" && <p className="panel recovered" role="status">Recovered. The number and the records are right again.</p>}
        {problem && <p role="alert" className="panel bad-text">{problem}</p>}
        {pack === null && <section className="panel"><p>FAULTLINE can draft fixes and test each one in its sandbox. It never applies one.</p>{draft}</section>}
        {pack && (
          <>
            <section className="panel">
              <h2>Fixes that were tested</h2>
              <div className="wide"><table className="fixes">
                <thead><tr><th scope="col">Fix</th><th scope="col">Number</th>{TESTS.map((t) => <th key={t} scope="col">{t}</th>)}<th scope="col">Result</th></tr></thead>
                <tbody>{pack.fixes.map((fix) => (
                  <tr key={fix.fix_id}>
                    <th scope="row">{fix.fix_id} {fix.title}</th>
                    <td>{fix.value ?? "none"}</td>
                    {TESTS.map((t) => <Cell key={t} test={fix.tests[t]} />)}
                    <td><b>{fix === chosen ? "Recommended" : fix.result === "pass" ? "Passed" : "Rejected"}</b></td>
                  </tr>
                ))}</tbody>
              </table></div>
              {pack.not_drafted.map((text) => <p key={text} className="quiet">No patch for {text}</p>)}
            </section>
            {chosen && (
              <section className="panel">
                <h2>Patch of {chosen.fix_id}</h2>
                <pre className="patch">{chosen.patch.split("\n").map((line, n) => (
                  <span key={n} className={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : ""}>{line + "\n"}</span>))}</pre>
                <p className="quiet">SHA-256 {chosen.patch_sha256}. <a href={patchLink(id)}>Download the patch</a></p>
              </section>
            )}
            <section className="panel">
              <h2>Before you decide</h2>
              <ul className="plain">
                {chosen?.risks.map((text) => <li key={text}><b>Risk:</b> {text}</li>)}
                <li><b>Past data:</b> {pack.past_data}</li>
                {pack.rollback.map((text) => <li key={text}><b>To take it back:</b> {text}</li>)}
                {pack.unknowns.map((text) => <li key={text}><b>Unknown:</b> {text}</li>)}
              </ul>
            </section>
            <section className="panel" aria-live="polite">
              <h2>Your decision</h2>
              {pack.status === "awaiting_approval" && (
                <>
                  <p>Approving changes nothing on the platform. You apply the patch yourself.</p>
                  <label>Note, needed to send back or reject<textarea value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></label>
                  <p className="buttons">
                    <button disabled={busy} onClick={() => act(() => decide(id, pack, "approve", note))}>Approve this patch</button>
                    <button disabled={busy || !note.trim()} onClick={() => act(() => decide(id, pack, "send_back", note))}>Send back</button>
                    <button disabled={busy || !note.trim()} onClick={() => act(() => decide(id, pack, "reject", note))}>Reject</button>
                  </p>
                </>
              )}
              {pack.status === "approved" && (
                <>
                  <p>Now apply it with your own system and run your pipeline. FAULTLINE cannot do that. It looks at every new run and shows here whether the number recovered.</p>
                  <p className="buttons"><a className="button" href={patchLink(id)}>Download the approved patch</a>
                    <button disabled={busy} onClick={() => act(() => reportApplied(id))}>I have applied this</button></p>
                </>
              )}
              {["no_fix", "sent_back", "not_recovered"].includes(pack.status) && draft}
              {pack.recovery && (
                <>
                  <p>{pack.recovery.text}</p>
                  <ul className="plain">{Object.entries(pack.recovery.checks).map(([name, check]) => (
                    <li key={name}><b className={check.passed ? "ok-text" : "bad-text"}>{check.passed ? "Passed" : "Failed"}, {name.replace("_", " ")}:</b> {check.text}</li>))}</ul>
                </>
              )}
              {pack.decisions.map((d) => <p key={d.at} className="quiet">Version {d.package_version}: {d.decision.replace("_", " ")}{d.note && `, "${d.note}"`}</p>)}
            </section>
          </>
        )}
      </main>
    </>
  );
}

function Cell({ test }: { test?: FixTest }) {
  if (!test) return <td className="quiet">Not run</td>;
  return <td><b className={test.passed ? "ok-text" : "bad-text"}>{test.passed ? "Pass" : "Fail"}</b><br /><span className="quiet">{test.text}</span></td>;
}
