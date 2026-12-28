import { createContext, useContext, useEffect, useRef } from "react";
import { timeText } from "../format";
import type { Evidence } from "../types";

/** Lets any panel open an evidence item without passing a function through every level. */
export const OpenEvidence = createContext<(id: string) => void>(() => {});

export function Tags({ ids }: { ids: string[] }) {
  const open = useContext(OpenEvidence);
  return (
    <span className="tags">
      {ids.map((id, i) => (
        <button key={id} type="button" className="tag" aria-label={`Open evidence ${id}`} onClick={() => open(id)}>
          {i ? i + 1 : "Evidence"}<span className="sr">{id}</span>
        </button>
      ))}
    </span>
  );
}

/** The browser's own dialog: it keeps the focus inside, and Escape closes it. */
export function EvidenceDialog({ id, item, onClose }: { id: string; item?: Evidence; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);
  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="evidence-title">
      <div className="dialog-head">
        <h2 id="evidence-title">Evidence <span className="quiet">{id}</span></h2>
        <button type="button" onClick={() => dialog.current?.close()}>Close</button>
      </div>
      {item ? (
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
