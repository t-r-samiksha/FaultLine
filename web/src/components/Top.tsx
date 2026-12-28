import { useEffect, useState } from "react";
import { get, HAS_SAVED } from "../data";
import type { MissingRun } from "../types";

const ASK_MS = 15000;

const PAGES = [["/", "Incidents"], ["/live", "Follow live"], ["/saved", "Saved runs"], ["/check", "Check a change"], ["/files", "Open files"], ["/connect", "Connect"]];

function isHere(to: string): boolean {
  const path = typeof window === "undefined" ? "" : window.location.pathname.replace(/\/$/, "") || "/";
  return path === to || (to === "/" && path.startsWith("/incidents")) || (to === "/saved" && path.startsWith("/saved/"));
}

/** The name, broken where the ground breaks. */
export const Brand = () => <a className="brand" href="/" aria-label="FAULTLINE, all incidents"><span>fault</span><b>line</b></a>;

/** Says where the data comes from: a saved run, the live API, or a live API that cannot be reached right now. */
export function Top({ isSaved, connected = true }: { isSaved: boolean; connected?: boolean }) {
  const [late, setLate] = useState<MissingRun | null>(null);
  useEffect(() => {
    if (isSaved) return;
    const ask = () => void get<{ missing_run?: MissingRun | null }>("/health").then((h) => setLate(h.missing_run ?? null), () => {});
    ask();
    const timer = setInterval(ask, ASK_MS);
    return () => clearInterval(timer);
  }, [isSaved]);
  return (
    <>
      <header className="top">
        <Brand />
        <nav aria-label="Pages">{PAGES.map(([to, name]) => (to !== "/saved" || HAS_SAVED) && <a key={to} href={to} aria-current={isHere(to) ? "page" : undefined}>{name}</a>)}</nav>
        {isSaved ? <span className="saved">Saved run</span>
          : <span className={connected ? "live" : "live lost"} role="status">{connected ? "Live" : "Connection lost. Reconnecting"}</span>}
      </header>
      <LateRun late={late} />
    </>
  );
}

/** A pipeline that never starts writes no error, so the page must say it. */
export function LateRun({ late }: { late: MissingRun | null }) {
  return late && <p className="late-run" role="alert"><b>A pipeline run is missing.</b> {late.text}</p>;
}
