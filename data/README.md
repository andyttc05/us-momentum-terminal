# Fixed dataset

The source is the assignment copy's November 18, 2026 Yahoo Finance collection, retrieved originally via yfinance. The historical input export was generated at 15:55:56 UTC during the US trading session. Its SHA-256 digest is `743bf653697bb3775e33be009e5bb1ca15cf45cd4f968c2d40e4c6cb32024b4f`. The original historical JSON is byte-for-byte preserved. Full history spans November 18, 2016 through November 18, 2026. See the coverage CSV for each ticker's own start and end dates.

| File | Contents and units |
| --- | --- |
| history.json | 108 stock series, SPY and SPMO. Per-symbol date arrays align exactly with adj (dividend/split-adjusted USD per share), close (split-normalized USD per share), volume (shares), dividends (cash USD per share), and splits (new/old share ratio). Zero denotes no recorded action. Shares contains dated positive outstanding-share counts. Sector is the project's reference classification. |
| screen_history.json | The 253 most recent observed dates, adjusted closes, closes and volumes for each of the 90 eligible snapshot names outside the historical input file. Selected from the source Yahoo daily bar cache without rounding. The remaining eligible names reuse history.json. |
| terminal.json | November 18 fixed quote metadata, float shares and capitalization in USD, eligibility, archived active/pending books, and monthly CPI observations from BLS via FRED (CPIAUCNS, 1982–84 = 100). The terminal recomputes eligible scores and historical performance at startup. |
| stocks/ | One original drill-down record per displayed security. Includes ticker, company, sector, exchange, reference date, weekly price chart and 12–1 trend. The two retained holding-only rows can predate November 18. |

## Cleaning and eligibility

The original exporter sorted dates, removed duplicate sessions keeping the last observation, discarded absent adjusted/close prices and nonpositive adjusted prices, and encoded missing action amounts as zero. The immutable export cannot distinguish a missing action from a confirmed zero. The loader checks the exported arrays for positive prices, valid volume, finite observations, chronological unique dates and usable share counts. Shorter series remain shorter. The two gaps against the SPY session calendar both belong to the excluded PARA series (October 26–27, 2026). Valuation carries forward the previous close through such holes. Signal windows count actual observations.

TSM is classified as an ADR in the project's security master. PARA is labelled Paramount Global, but the cache continues into 2026 while the issuer reports that the old stock stopped trading in August 2025. These two raw histories stay available for audit and are excluded from selection. The 106 remaining candidates are evaluated on each signal date. The stock must have a close of at least $5, average dollar volume of at least $2 million across 63 observations and at least 253 closes for the score. Historical dollar volume and the price gate use the provider's split-normalized close. Later splits can affect the historical interpretation of that nominal $5 threshold. [Paramount filing](https://ir.paramount.com/static-files/7c1eafe7-fdb8-4e31-b8a5-37087e6439c9)

For sizing, the source export joins predecessor observations for META/FB, RTX/UTX and LIN/PX. The loader uses the latest dated share count on or before the price date, subject to a 750-day maximum age. Multiplying split-normalized close by the later split factors restores the contemporaneous price basis before multiplying by shares. Predecessor corporate actions, share-class coverage and disclosure lags remain sources of error. The final snapshot is intraday. The experiment stops at the preceding complete session.

Yahoo Finance and the fund issuers retain rights in their material. See the third-party notices. The experiment reproduces the supplied observations. It does not independently authenticate every provider quote.

## Online observations and cache

Live mode requests daily unadjusted close, adjusted close, volume, cash distributions and split ratios from Yahoo Finance through yfinance. It requests company name, sector, exchange, currency, market cap, float shares and dated shares outstanding where available. Request and observation times differ. The status dialog gives the completed market date and the last successful local refresh. The historical notebook always loads the fixed files above.

Yahoo daily adjustments can change after corporate actions. The downloader compares overlapping observations, downloads longer history when the basis changes and validates both ETFs against the latest completed XNYS session. Unverified PARA remains excluded. Failed price requests for other required securities keep the previous generation. Metadata omissions may retain previously dated fields. Float sizing requires positive float shares. Historical sizing uses only dated share counts. CPI and the historical candidate list stay fixed.

The saved generation in `data/seed/` ships with the submission so the application opens on the last successful snapshot without waiting for a download. `market.json.gz` holds the raw observations from that run. `payload.json.gz` holds the prepared result that paints the first view on first launch. Later refreshes write to the ignored `data/cache/` directory. Neither file is a source input: the notebook and the fixed study read only `history.json`, `terminal.json`, `screen_history.json` and `stocks/`.

Sources: [Yahoo Finance](https://finance.yahoo.com/), [yfinance](https://github.com/ranaroussi/yfinance), [FRED CPIAUCNS](https://fred.stlouisfed.org/series/CPIAUCNS).
