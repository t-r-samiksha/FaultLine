import { inWords } from "../format";
import { Tags } from "./Evidence";
import type { Report } from "../types";

const STATUS = { ok: "", partly: "Some answers could not be used", unavailable: "Not available", off: "Turned off" };

/** The LLM's part, always apart from the proof. */
export function Assistant({ report }: { report: Report }) {
  const part = report.assistant;
  if (!part) return null;
  const confirmed = part.leads.filter((l) => l.status === "confirmed"), others = part.leads.filter((l) => l.status !== "confirmed");
  const list = (leads: typeof part.leads) => (
    <ul>
      {leads.map((l) => (
        <li key={l.quote}><q>{l.quote}</q> <Tags ids={l.evidence_ids} /><br /><span className="quiet">{l.why}{l.suspect_id && `: ${l.suspect_id}`}</span></li>
      ))}
    </ul>
  );
  return (
    <section className="panel assistant">
      <h2>AI assistant: suggestions, not proof</h2>
      <p className="quiet">
        {part.model ? `${part.model}, prompts ${part.prompt_version}. ` : ""}The AI can choose what to check next. It never decides the verdict.
        {STATUS[part.status] && <> <b>{STATUS[part.status]}{part.reason && part.status !== "off" ? `. ${part.reason}` : ""}.</b></>}
      </p>
      {confirmed.length > 0 && <><h3>Changes mentioned in team notes, and found in the platform's records</h3>{list(confirmed)}</>}
      {others.length > 0 && <><h3>Leads that we could not confirm</h3>{list(others)}</>}
      {part.instructions_found.length > 0 && (
        <>
          <h3>Instructions found in the data, and ignored</h3>
          <ul>{part.instructions_found.map((f) => <li key={f.quote}><q>{f.quote}</q> <Tags ids={f.evidence_ids} /></li>)}</ul>
        </>
      )}
      {part.ideas.length > 0 && <><h3>Ideas to look into</h3><ul>{part.ideas.map((i) => <li key={i.text}>{inWords(i.text, report)} <Tags ids={i.evidence_ids} /></li>)}</ul></>}
      {part.checks.length > 0 && !report.rounds?.length && (
        <>
          <h3>Further checks it picked from our list</h3>
          <ul>{part.checks.map((c) => <li key={c.check_id}>{c.question}: {c.rows} rows <Tags ids={c.evidence_ids} /></li>)}</ul>
        </>
      )}
    </section>
  );
}

/** The verdict in plain words, by the LLM or by a fixed template. */
export function Written({ report }: { report: Report }) {
  if (!report.report) return null;
  return (
    <section className="panel">
      <h2>In plain words</h2>
      <p className="quiet">{report.report.written_by === "llm" ? "Written by the AI assistant from the verdict and its evidence. Our code checked every number and evidence ID."
        : "Written from a fixed template, without AI."}</p>
      <ul className="written">{report.report.sentences.map((s) => <li key={s.text}>{inWords(s.text, report)} <Tags ids={s.evidence_ids} /></li>)}</ul>
    </section>
  );
}
