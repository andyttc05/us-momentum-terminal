import assert from "node:assert/strict";
import { access } from "node:fs/promises";
import test from "node:test";
import worker from "../worker/index.js";

test("the refresh broker is API-only and never consumes a static ASSETS binding", async () => {
  let assetCalls = 0;
  for (const request of [
    new Request("https://example.test/assets/app.js"),
    new Request("https://example.test/flow/step-two?source=share", {
      headers: { accept: "text/html" },
    }),
    new Request("https://example.test/api/missing", {
      headers: { accept: "application/json" },
    }),
  ]) {
    const response = await worker.fetch(request, {
      ASSETS: {
        fetch: async () => {
          assetCalls += 1;
          return new Response("static site", { status: 200 });
        },
      },
    });
    assert.equal(response.status, 404);
    const body = await response.json();
    assert.equal(body.code, "not_found");
  }
  assert.equal(assetCalls, 0);
});

test("health remains public and reports broker configuration", async () => {
  const response = await worker.fetch(
    new Request("https://example.test/api/health"),
    {
      REFRESH_COORDINATOR: {},
      GITHUB_REPOSITORY: "andyttc05/us-momentum-terminal",
      GITHUB_REFRESH_TOKEN: "test-only",
      TURNSTILE_SECRET_KEY: "test-only",
      TURNSTILE_ACTION: "refresh",
      REFRESH_ALLOWED_ORIGINS: "https://andyttc05.github.io",
      REFRESH_ALLOWED_HOSTS: "andyttc05.github.io",
    },
  );
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.status, "ok");
  assert.equal(body.configured, true);
  assert.doesNotMatch(JSON.stringify(body), /test-only/);
});

test("emits the files required by Sites packaging", async () => {
  await access(new URL("../dist/client/index.html", import.meta.url));
  await access(new URL("../dist/server/index.js", import.meta.url));
  await access(new URL("../dist/.openai/hosting.json", import.meta.url));
});

test("the dashboard fits cache and references the exact verified account schedules", async () => {
  const { readFile } = await import("node:fs/promises");
  const { createHash } = await import("node:crypto");
  const { publicationMatchesManifest } = await import("../src/api/publicationStatus.js");
  const dir = new URL("../dist/client/data/", import.meta.url);
  const load = (name) => readFile(new URL(name, dir), "utf8");
  const text = await load("dashboard.json");
  assert.ok(text.length < 3_490_000);
  const dashboard = JSON.parse(text);
  assert.ok(publicationMatchesManifest(dashboard, JSON.parse(await load("manifest.json"))));
  const publication = JSON.parse(await load("publication.json"));
  // JSON serialization normalizes negative zero. Compare the browser wire format.
  assert.equal(JSON.stringify(dashboard.datasets), JSON.stringify(publication.datasets));
  for (const [book, block] of Object.entries(dashboard.backtest)) {
    assert.equal(block.cashflowAccounts, undefined);
    for (const [frequency, digest] of Object.entries(block.scheduleHashes)) {
      const file = await load(`backtests/${book}/${frequency}.json`);
      assert.equal(createHash("sha256").update(file).digest("hex"), digest);
      if (frequency === "semiannual") assert.deepEqual(JSON.parse(file), publication.backtest[book]);
    }
  }
});
