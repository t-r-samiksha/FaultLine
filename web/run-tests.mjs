// On Windows a terminal can open this folder as d:\ or D:\. With the wrong one Vitest loads itself twice and fails.
// So start it from the path exactly as Windows spells it.
import { spawnSync } from "node:child_process";
import { realpathSync } from "node:fs";

const root = realpathSync.native(".");
const run = spawnSync(process.execPath, [`${root}/node_modules/vitest/vitest.mjs`, "run"], { cwd: root, stdio: "inherit" });
process.exit(run.status ?? 1);
