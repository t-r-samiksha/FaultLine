import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { IncidentsPage } from "./pages/Incidents";
import { InvestigationPage } from "./pages/Investigation";
import "./style.css";

// Two pages: / and /incidents/INC-0042
const path = window.location.pathname;
const match = path.match(/^\/incidents\/([^/]+)\/?$/);

function Page() {
  if (match) return <InvestigationPage id={match[1]} />;
  if (path === "/") return <IncidentsPage />;
  return <main className="message"><h1>Page not found</h1><p><a href="/">See all incidents</a></p></main>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><Page /></StrictMode>);
