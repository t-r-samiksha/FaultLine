import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { DEFAULT_ID } from "./data";
import { InvestigationPage } from "./pages/Investigation";
import "./style.css";

// Addresses look like /incidents/INC-0014. Anything else opens the default report.
const match = window.location.pathname.match(/^\/incidents\/([^/]+)\/?$/);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <InvestigationPage id={match ? match[1] : DEFAULT_ID} />
  </StrictMode>,
);
