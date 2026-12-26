import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// "npm run build" makes the demo's page in web/dist, with its saved runs.
// "npm run build:package" makes the page that is installed with FAULTLINE, in faultline/page, without them. That one is in Git.
export default defineConfig(({ mode }) => mode !== "package" ? { plugins: [react()] } : {
  plugins: [react(), {
    name: "no-saved-runs", enforce: "pre" as const,
    resolveId: (source: string) => source === "./saved" ? fileURLToPath(new URL("./src/saved-none.ts", import.meta.url)) : null,
  }],
  build: { outDir: "../faultline/page", emptyOutDir: true },
});
