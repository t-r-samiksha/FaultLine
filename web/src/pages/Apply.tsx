import { type FormEvent, useEffect, useState } from "react";
import { Top } from "../components/Top";
import { readReport } from "../data";
import { handoverPatch, readHandover } from "../decide";
import { inWords } from "../format";
import type { Handover, Report } from "../types";

/** How a person puts the approved fix into the company's own system. The same two ways for every company. */
export function ApplyPage({ id }: { id: string }) {
  const [found, setFound] = useState<Handover | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [problem, setProblem] = useState("");
  const [path, setPath] = useState<string | undefined>();
  useEffect(() => { readReport(id).then(setReport, () => {}); }, [id]);
  useEffect(() => { readHandover(id, path).then((h) => { setFound(h); setProblem(""); }, (error) => setProblem((error as Error).message)); }, [id, path]);
  return <Apply {...{ id, found, report, problem, usePath: setPath }} />;
}

export function Copy({ text, name }: { text: string; name: string }) {
  const [said, setSaid] = useState("");
  const copy = () => navigator.clipboard.writeText(text).then(() => setSaid("Copied"), () => setSaid("Select the text and copy it"));
  return <button className="copy" aria-label={`Copy ${name}`} onClick={copy}><span aria-live="polite">{said || "Copy"}</span></button>;
}

const Steps = ({ items, say }: { items: string[]; say: (text: string) => string }) => <ol className="steps">{items.map((s) => <li key={s}>{say(s)}</li>)}</ol>;

export function Apply({ id, found, report, problem, usePath }: { id: string; found: Handover | null; report: Report | null; problem: string; usePath: (path: string) => void }) {
  const say = (text: string) => (report ? inWords(text, report) : text);
  const git = found?.with_git, hand = found?.by_hand;
  const send = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); usePath(String(new FormData(e.currentTarget).get("path")).trim()); };
  return (
    <>
      <Top isSaved={false} connected />
      <main className="apply">
        <header className="page-head">
          <p className="quiet"><a href={`/incidents/${id}/approval`}>Back to the fix of {id}</a></p>
          <h1>Apply it in your own system</h1>
          {found && <p>{say(found.title)}. FAULTLINE cannot change your system. Choose the way that fits you.</p>}
        </header>
        {problem && <p role="alert" className="bad-text">{problem}</p>}
        {hand && git && (
          <div className="columns">
            <section className="panel" aria-labelledby="by-hand">
              <h2 id="by-hand">By hand</h2>
              <Steps items={hand.steps} say={say} />
              <h3>{say(hand.where)}</h3>
              <div className="copyable"><pre>{hand.text}</pre><Copy text={hand.text} name="the new text" /></div>
            </section>
            <section className="panel" aria-labelledby="with-git">
              <h2 id="with-git">With Git</h2>
              <form onSubmit={send}>
                <label>File in your repository<input key={git.path} name="path" defaultValue={git.path} maxLength={300} spellCheck={false} /></label>
                <p className="quiet">{git.path_from === "repository" ? "Found in the repository that is connected." : git.path_from === "typed" ? "As you typed it. The patch and the commands use it." : "This is only a guess. Type the path of your own file."}</p>
                <p className="buttons"><button>Use this path</button> <a className="button plain-button" href={handoverPatch(id, git.path_from === "typed" ? git.path : undefined)}>Download the patch</a></p>
              </form>
              <h3>Branch</h3>
              <div className="copyable"><pre>{git.branch}</pre><Copy text={git.branch} name="the branch name" /></div>
              <h3>Commit message</h3>
              <div className="copyable"><pre>{git.message}</pre><Copy text={git.message} name="the commit message" /></div>
              <h3>Commands</h3>
              <div className="copyable"><pre>{git.commands.join("\n")}</pre><Copy text={git.commands.join("\n")} name="the commands" /></div>
              <p className="quiet">Save the patch in the folder of your repository first. If Git refuses it, your file is not the same as what ran. Then do it by hand. FAULTLINE pushes nothing and opens no pull request.</p>
            </section>
          </div>
        )}
        {found && !hand && <section className="panel"><h2>There is no approved fix to apply</h2><p><a href={`/incidents/${id}/approval`}>Open the fix</a> and decide first.</p></section>}
        {!!found?.not_tested.length && <section className="panel"><h2>What no fix can do</h2><Steps items={found.not_tested} say={say} /></section>}
        {hand && <div className="columns">
          <section className="panel"><h2>Check it</h2><Steps items={found!.check} say={say} /></section>
          <section className="panel"><h2>Take it back</h2><Steps items={found!.take_back} say={say} /></section>
        </div>}
      </main>
    </>
  );
}
