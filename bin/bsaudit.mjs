#!/usr/bin/env node
// Thin npx wrapper for the bank-statement-audit CLI.
//
// The audit itself is the repository's Python 3 CLI (bsaudit.py, standard library only, zero
// network); this wrapper only finds it, forwards every argument and stdio, and passes the exit
// code through: 0 every file passed, 1 at least one file failed the audit, 2 a usage error.
// Set BSAUDIT_PYTHON to pick a different interpreter (default: python3 on PATH).

import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const cli = join(here, "..", "bsaudit.py");
const child = spawn(process.env.BSAUDIT_PYTHON || "python3", [cli, ...process.argv.slice(2)], {
  stdio: "inherit",
});
child.on("error", (err) => {
  console.error(`bank-statement-audit: cannot run ${process.env.BSAUDIT_PYTHON || "python3"}: ${err.message}`);
  process.exit(2);
});
child.on("exit", (code, signal) => {
  process.exit(signal === null ? code : 1);
});