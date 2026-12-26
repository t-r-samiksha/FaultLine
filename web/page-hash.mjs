// Writes down from which source the installed page was built, so tests/test_package.py can say when it is out of date.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";

const files = readdirSync("src", { recursive: true }).map((f) => `src/${String(f).replaceAll("\\", "/")}`)
  .filter((f) => /\.(ts|tsx|css)$/.test(f) && !f.includes(".test."));
const hash = createHash("sha256");
for (const file of [...files, "index.html", "package-lock.json", "vite.config.ts"].sort()) {
  hash.update(file + "\n" + readFileSync(file, "utf8").replaceAll("\r\n", "\n"));
}
writeFileSync("page-source.sha256", hash.digest("hex") + "\n");
