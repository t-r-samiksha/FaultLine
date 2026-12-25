import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { IncidentsPage, SavedIncidentsPage } from "./pages/Incidents";
import { InvestigationPage, NewestPage, SavedInvestigationPage } from "./pages/Investigation";
import { ApprovalPage } from "./pages/Approval";
import { ConnectPage } from "./pages/Connect";
import { FilesPage } from "./pages/Files";
import "./style.css";

// Live: /  /live  /files  /connect  /incidents/INC-0042  /incidents/INC-0042/approval       Saved runs, without an API: /saved  /saved/incidents/INC-0042
const path = window.location.pathname.replace(/\/$/, "") || "/";
const live = path.match(/^\/incidents\/([^/]+)$/);
const approval = path.match(/^\/incidents\/([^/]+)\/approval$/);
const saved = path.match(/^\/saved\/incidents\/([^/]+)$/);

function Page() {
  if (live) return <InvestigationPage id={live[1]} />;
  if (approval) return <ApprovalPage id={approval[1]} />;
  if (saved) return <SavedInvestigationPage id={saved[1]} />;
  if (path === "/live") return <NewestPage />;
  if (path === "/connect") return <ConnectPage />;
  if (path === "/files") return <FilesPage />;
  if (path === "/saved") return <SavedIncidentsPage />;
  if (path === "/") return <IncidentsPage />;
  return <main className="message"><h1>Page not found</h1><p><a href="/">See all incidents</a></p></main>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><Page /></StrictMode>);
