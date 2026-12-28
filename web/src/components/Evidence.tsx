import { createContext, useContext, useEffect, useRef, useState } from "react";
import { timeText } from "../format";
import type { Evidence } from "../types";

/** Lets any panel open one or more evidence items without passing a function through every level. */
export const OpenEvidence = createContext<(ids: string[]) => void>(() => {});

export function Tags({ ids }: { ids: string[] }) {
  const open = useContext(OpenEvidence);
  const once = [...new Set(ids)];
  if (!once.length) return null;
  return (
    <span className="tags">
      <button type="button" className="tag" aria-label={once.length === 1 ? `Open evidence ${once[0]}` : `Open ${once.length} pieces of evidence`} onClick={() => open(once)}>
        {once.length === 1 ? "Evidence" : `${once.length} pieces of evidence`}<span className="sr">{once.join(" ")}</span>
      </button>
    </span>
  );
}

/** The browser's own dialog: it keeps the focus inside, and Escape closes it. Several items open as a list, from which one is chosen. */
export function EvidenceDialog({ ids, items, onClose }: { ids: string[]; items: Evidence[]; onClose: () => void }) {
  const [id, setId] = useState<string | null>(ids.length === 1 ? ids[0] : null);
  const item = items.find((e) => e.evidence_id === id);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="evidence-title">
      <div className="dialog-head">
        <h2 id="evidence-title">{id ? <>Evidence <span className="quiet">{id}</span></> : `${ids.length} pieces of evidence`}</h2>
        <button type="button" onClick={() => dialog.current?.close()}>Close</button>
      </div>
      {id && ids.length > 1 && <p><button type="button" className="tag" onClick={() => setId(null)}>Back to the {ids.length} pieces of evidence</button></p>}
      {!id ? (
        <ul className="pieces">{ids.map((each) => {
          const found = items.find((e) => e.evidence_id === each);
          return <li key={each}><button type="button" className="tag" onClick={() => setId(each)}>{each}</button> {found?.source}<code>{found?.request.split("\n")[0]}</code></li>;
        })}</ul>
      ) : item ? (
        <>
          <p className="quiet">{item.source}, retrieved {timeText(item.retrieved_at)}</p>
          <h3>What was asked</h3>
          <pre tabIndex={0} aria-label="Query">{item.request}</pre>
          <h3>What came back, masked</h3>
          <pre tabIndex={0} aria-label="Result">{JSON.stringify(item.result, null, 2)}</pre>
          <p className="quiet hash">SHA-256 {item.result_sha256}</p>
        </>
      ) : (
        <p>This evidence is not available in the report.</p>
      )}
    </dialog>
  );
}

export function EvidenceLog({ items }: { items: Evidence[] }) {
  return (
    <details className="panel log">
      <summary>Evidence log, {items.length} {items.length === 1 ? "item" : "items"}</summary>
      <ul>
        {items.map((e) => (
          <li key={e.evidence_id}>
            <Tags ids={[e.evidence_id]} />
            <span>{e.source}</span>
            <code>{e.request.split("\n")[0]}</code>
          </li>
        ))}
      </ul>
    </details>
  );
}
