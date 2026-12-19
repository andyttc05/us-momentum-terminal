# Data Pipeline and Deployment

## Production path

GitHub Pages is static hosting. Production therefore uses a validated JSON publication rather than a
runtime Python server.

```text
Yahoo Finance
  → Python provider cache
  → universe validation + momentum + score-only selection + square-root weighting + backtest
  → atomic static export
  → frontend/public/data
  → GitHub Pages artifact
  → browser publication + browser cache
```

The exporter is `data-service/scripts/export_static.py`. It reuses the same functions as FastAPI and
does not maintain a second set of calculations. `--write-seed` also refreshes
`data-service/seed/publication.json` from the identical payload, because the seed is what the API
serves before its first live build and must not describe an older weighting rule.

`PUBLICATION_VERSION` is bumped whenever the construction methodology changes. The static publisher,
the validator and the browser all compare it, so a visitor with a cached linear-weight publication is
sent to the new one instead of seeing old weights presented as current.

## Provider behavior

Yahoo Finance through `yfinance` is the default provider. It supplies adjusted daily bars, OHLCV,
dividends, splits and current quote metadata. Optional Twelve Data and FMP adapters require
server-side API keys. Stooq remains disabled because its anonymous export is blocked and it does not
provide adjusted closes.

Yahoo is an unofficial provider with no published service-level guarantee. The collection path:

- requests small serialized batches with a client-side rate limiter;
- retries transient failures with bounded exponential backoff;
- trims only incomplete trailing rows whose adjusted close has not yet been
  published;
- rejects interior adjusted-close gaps, short histories, and unadjusted series;
- retries omitted tickers through a separately bounded, rate-limited recovery
  pool and records each batch omission and recovery attempt;
- uses valid stale cached history when a live response is empty or truncated,
  while preventing a short response from replacing a longer valid cache;
- serializes detailed quote recovery to avoid Yahoo metadata rate limits;
- reuses verified float-share cache within `FUNDAMENTAL_FALLBACK_MAX_AGE`;
- records ticker-level failures instead of fabricating bars or fundamental values.

No CAPTCHA or access-control bypass is implemented. Provider keys remain server-side and are never
included in a browser request or static publication.

## Published files

| File | Purpose |
| --- | --- |
| `publication.json` | Full validated snapshot and recovery book |
| `dashboard.json` | Build output for the browser, derived exclusively from the validated snapshot |
| `manifest.json` | Versions, timestamps, coverage and file sizes |
| `stocks/{TICKER}.json` | Full weekly price history, returns and rank history loaded on demand |
| `backtests/{book}/{frequency}.json` | Validated schedule results or explicit unavailability |
| `backtest-inputs.json` | Daily prices, corporate actions and dated share counts |

The frontend omits duplicate portfolio state and large account arrays from its initial
download. The Backtesting page fetches the complete schedule on demand and verifies
its SHA-256 digest against the dashboard. The browser only requests an automatic
workflow when its loaded publication is stale. Manual refresh remains available.

Custom dates use the authenticated Worker to dispatch a Python calculation. The deployed
site and broker share the same origin allowlist and use separate Turnstile actions.

## Update schedule

A push to `main` rebuilds the frontend with a complete copy of the live Pages bundle.
Recovery checks both manifests, per-stock timestamps, all eight schedule files, input
coverage and the original ten-day age limit at export. It preserves the market and
collection dates. An inconsistent recovery stops deployment. CI checks the committed
historical fixture separately. Neither path labels an archive as a new refresh.

Weekday refreshes run at minute 07 of hours 14 through 21 UTC and at 22:23 UTC.
A manual dispatch uses the same path. The provider cache is reusable, while the
previous book always comes from Pages. A missing book, regressing market date or
failed validation stops the run before Pages upload. A successful export is published
to Pages without a data commit. Runs share one deployment queue.

A delayed schedule skips publication if the current NYSE session already has a
validated, complete snapshot collected at least 30 minutes after its closing bell.
This check uses the exchange calendar, including early closes. It requires fresh
prices for all retained equities and a collection age below 72 hours. A manual
dispatch always requests a refresh. A skipped schedule preserves every timestamp.

Yahoo requests use bounded batches, per-symbol recovery, timeouts and exponential
backoff. Basic and detailed quotes share a single cached info response. All 198 live
price series must load. Eligibility checks still apply to each stock. If the
cache rejects a truncated or older series, both Yahoo download paths use the
previous complete bars with their actual timestamp and cached flag. An entirely
cached result cannot be published as a fresh update.

## Corporate actions

- Black Hills continued as [Bright Horizon Energy](https://ir.blackhillscorp.com/node/31961/ixbrl-viewer)
  on November 16, 2026. BKH holdings continue under HZN with unchanged formation weights.
- [AES common shares converted to $15 cash](https://www.sec.gov/Archives/edgar/data/1230564/000114036126046928/form4.xml)
  on December 2, 2026. The AES slice of the December 8 production inputs is archived
  in `data-service/seed/aes.json` through the final December 1 close. Live downloads
  exclude AES. The original slot holds merger proceeds until rebalance. From `cashFrom`
  onwards the simulation values non-tradable proceeds on observed SPY sessions at
  zero interest. These values never enter the Yahoo cache or a new selection.
- [Cullen/Frost transferred its listing to TXSE](https://www.sec.gov/Archives/edgar/data/39263/000003926326000057/cfr-20261029.htm).
  CFR stays outside the eligible exchange set. Its existing holding uses current
  validated prices while the original signal date and target weight remain fixed.
- Other missing histories still face the five-session tail check. Verify issuer
  filings before making any more exceptions for corporate events.

## Validation and rollback

The export is rejected when:

- the universe or publication version is stale;
- the provider is disconnected;
- any requested price series is missing, or fewer than 95% of requested stocks are eligible;
- either model portfolio or either backtest is unavailable;
- the market date is older than ten days;
- fewer than 98% of stock detail pages can be built;
- the manifest and publication disagree;
- a referenced stock detail file is missing.

The exporter writes into a temporary directory and swaps it into place only after validation. If a
provider fetch or validation fails, the existing snapshot remains untouched and the workflow skips
the Pages deployment. This keeps the currently deployed publication available instead of replacing
it with an older checkout copy.

Failure logs contain a `REFRESH_DIAGNOSTICS` JSON object generated from the
current run. It separates missing or invalid price history from universe
eligibility and portfolio investability, and includes the exact missing ticker
lists, exclusion categories, float-share coverage, provider attempts, and
portfolio construction reasons. Provider response headers and credentials are
never included.

## Browser freshness and fallback

`MarketProvider` uses this order:

1. Read the last valid publication from browser storage and render it immediately.
2. Revalidate the small same-origin `manifest.json` in the background.
3. Compare publication version, collection timestamp and market date.
4. Download `publication.json` only when that identity changed, then require its exact stock count,
   complete universe accounting, both model books and both backtests to match the manifest.
5. Write only a complete validated publication back to browser storage.
6. On failure, keep the last valid browser copy and label it cached.
7. In local live mode, use the same fallback around the FastAPI request.

The update pill opens **Data & Cache**, which displays:

- market data as-of date;
- last successful collection timestamp;
- data age and a stale marker after 72 hours;
- provider and connection status;
- current publication version;
- last visitor refresh attempt and its result;
- eligible stock count;
- browser cache timestamp;
- stock-detail count and backtest count for static builds.

## Request deduplication

Static requests share an in-flight request map. Repeated snapshot or stock requests reuse an already
pending promise instead of issuing duplicates. Static mode checks GitHub Pages every 15 minutes. A
manual **Check for updates** revalidates the manifest without replacing the visible publication when
its identity is unchanged. An optional **Refresh market data** action calls a separate authenticated
broker; the browser waits for the Pages publication identity to change before reporting **Updated**.
An accepted dispatch or unchanged JSON response alone never counts as an update.

The broker confirms success by re-reading the deployed `data/manifest.json` and then the publication
it points at. `publicationPath` is published relative to the site root, so it is resolved against the
site root rather than the manifest directory; resolving it against `data/` requested
`/data/data/publication.json`, which always 404'd and left every completed workflow reported as
failed after the publication grace window. `GET /api/status` exposes the resulting
`publicationCheck` reason code (`publication_unavailable`, `invalid_publication`,
`awaiting_new_publication`, ...) so an unresolved detection is diagnosable without Worker logs.

Live diagnostics write to the git-ignored `data-service/docs/` directory. Provider probes, data-quality
audits, verification reports and sensitivity results are development evidence, not production data.

## Failure states

| State | Meaning |
| --- | --- |
| Published | A valid static snapshot loaded from GitHub Pages |
| Cached data | Last valid browser/service copy is visible after a failed update |
| Updating | A background check is running while existing data remains usable |
| Updated | A newer manifest-matching publication was applied after a requested refresh |
| Update failed | The last valid publication remains visible and the request or timeout is reported |
| Partial data | Some symbols failed validation |
| Unavailable | No valid publication or section is available |

No mock prices are substituted when data is unavailable.

## Static deployment operation

Pages configuration:

```text
Build command: npm run build
Environment:
  VITE_BASE_PATH=/us-momentum-terminal/
  VITE_DATA_MODE=static
```

Snapshot reads and backtest schedule selection remain static. The default semiannual backtest is in
the publication; monthly, quarterly and annual schedules are loaded from `backtests/` only when the
user runs them. Published schedule files include backend Strategy/SPY/SPMO cash-flow accounts. A
custom date window uses the API when available; the identical deterministic unit-account simulator
in the browser preserves cash-flow behavior when only static schedule data is available.

Backtesting's persisted Universe choice selects the universe for the *next* run. The publication
carries one dataset per universe (`datasets.top100`, `datasets.top20`); each dataset holds its own
selected tickers, model portfolio, Overview block and provenance. A successful backtest promotes its
universe to the active dataset, which is what Overview, Screener and Portfolio display, so a page can
never mix a Top 20 holding count with Top 100 momentum rows, sector weights or export rows. Switching
the selector without rerunning leaves the completed results labelled with the universe that produced
them and reports the difference through the shared notification card.

## Universe datasets

`build_universe_datasets` derives both datasets from the same verified publication:

| Field | Content |
| --- | --- |
| `universe` | `top100` or `top20` |
| `meta` | Universe, target holdings, selected count, calculation date, data timestamp, run id, portfolio/backtest status, methodology id, weighting method, market-cap exponent, constraint-validation state |
| `stockTickers` | The selection in rank order (the ranked rows live once in `stocks`) |
| `portfolio` | That universe's model portfolio — holdings, sectors, summary, constraints, selection rule, weighting metadata |
| `overview` | Snapshot counts, Top Momentum, sector allocation and performance for that universe |

Stock rows are resolved from the portfolio's own selection rather than sliced from the top of the
ranking, so the Screener record count, its pagination, the holdings table and every export describe the
same names. The legacy top-level `overview` mirrors the Top 100 dataset for older cached clients.

Validation rejects an export when a dataset is missing, lists a different number of stocks than its
target, disagrees with its own portfolio holdings, or has no performance series.


The workflow uses the official `actions/configure-pages`, `actions/upload-pages-artifact` and
`actions/deploy-pages` actions with OIDC permissions.
