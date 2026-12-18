#!/usr/bin/env node
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dist = path.join(root, "dist");
const index = path.join(dist, "client", "index.html");
const worker = path.join(root, "worker", "index.js");
const hosting = path.join(root, ".openai", "hosting.json");

for (const file of [index, worker, hosting]) {
  if (!existsSync(file)) throw new Error("Missing Sites build input: " + file);
}

mkdirSync(path.join(dist, "server"), { recursive: true });
mkdirSync(path.join(dist, ".openai"), { recursive: true });
copyFileSync(worker, path.join(dist, "server", "index.js"));
copyFileSync(hosting, path.join(dist, ".openai", "hosting.json"));

console.log("Prepared Sites build: dist/server/index.js and dist/.openai/hosting.json");

// Derive a cacheable first paint from this exact release. Keep publication.json
// intact for portfolio recovery and clients running a previous bundle.
const data = path.join(dist, "client", "data");
const dashboard = JSON.parse(readFileSync(path.join(data, "publication.json"), "utf8"));
delete dashboard.portfolioStates; // Already represented by the two datasets.
for (const [book, block] of Object.entries(dashboard.backtest)) {
  block.scheduleHashes = {};
  for (const frequency of ["monthly", "quarterly", "semiannual", "annual"]) {
    const bytes = readFileSync(path.join(data, "backtests", book, frequency + ".json"));
    const schedule = JSON.parse(bytes);
    if (frequency === "semiannual") {
      const { scheduleHashes, ...original } = block;
      if (!isDeepStrictEqual(schedule, original)) throw new Error("Mixed backtest release for " + book);
    }
    block.scheduleHashes[frequency] = createHash("sha256").update(bytes).digest("hex");
  }
  delete block.cashflowAccounts;
  delete block.priceCashflowAccounts;
}
writeFileSync(path.join(data, "dashboard.json"), JSON.stringify(dashboard));
