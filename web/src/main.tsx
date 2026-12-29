import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { IncidentsPage, SavedIncidentsPage } from "./pages/Incidents";
import { InvestigationPage, NewestPage, SavedInvestigationPage } from "./pages/Investigation";
import { ApprovalPage } from "./pages/Approval";
import { ApplyPage } from "./pages/Apply";
import { CheckPage } from "./pages/Check";
import { ConnectPage } from "./pages/Connect";
import { FilesPage } from "./pages/Files";
import { Top } from "./components/Top";
import { Setup } from "./pages/Setup";
import { get, HAS_SAVED } from "./data";
import "./style.css";

// Live: /  /live  /files  /check  /connect  /incidents/INC-0042  /incidents/INC-0042/approval  /incidents/INC-0042/apply       Saved runs, without an API: /saved  /saved/incidents/INC-0042
const path = window.location.pathname.replace(/\/$/, "") || "/";
const live = path.match(/^\/incidents\/([^/]+)$/);
const approval = path.match(/^\/incidents\/([^/]+)\/approval$/);
const apply = path.match(/^\/incidents\/([^/]+)\/apply$/);
const saved = path.match(/^\/saved\/incidents\/([^/]+)$/);

function Page() {
  if (live) return <InvestigationPage id={live[1]} />;
  if (approval) return <ApprovalPage id={approval[1]} />;
  if (apply) return <ApplyPage id={apply[1]} />;
  if (saved && HAS_SAVED) return <SavedInvestigationPage id={saved[1]} />;
  if (path === "/live") return <NewestPage />;
  if (path === "/connect") return <ConnectPage />;
  if (path === "/check") return <CheckPage />;
  if (path === "/files") return <FilesPage />;
  if (path === "/saved" && HAS_SAVED) return <SavedIncidentsPage />;
  if (path === "/") return <IncidentsPage />;
  return <><Top isSaved={false} /><main className="message"><h1>There is no page at this address</h1><p><a href="/">See all incidents</a></p></main></>;
}

/** Without a connector every address shows what to do next. Otherwise, and when nothing answers, the page itself. */
function Start() {
  const [setup, setSetup] = useState<{ problem: string; folder: string } | null | undefined>(undefined);
  useEffect(() => { get<{ status: string; problem: string; folder: string }>("/health").then((h) => setSetup(h.status === "not_connected" ? h : null), () => setSetup(null)); }, []);
  if (setup === undefined) return <main className="message" role="status">Loading</main>;
  return setup ? <Setup {...setup} /> : <Page />;
}

createRoot(document.getElementById("root")!).render(<StrictMode><Start /></StrictMode>);
