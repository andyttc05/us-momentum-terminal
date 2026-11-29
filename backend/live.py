"""Publish a complete generation of local data only after its calculations succeed."""

import gzip
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile
from pathlib import Path
from threading import Lock, Thread

import pandas as pd
import yfinance as yf

from . import publication as pub
from .fixed import snapshot
from .momentum import SymbolSeries, compute_snapshot, monthly_history
from .portfolio import build_portfolio
from .presentation import _backtest_block, _performance_payload
from .research import ROOT, MAIN, calculate, load_history
from .universe import MEMBER_BY_TICKER, TICKERS
from .yahoo import download, expected_session, frame_for

CACHE = ROOT / "data/cache/market.json.gz"
PAYLOAD_CACHE = ROOT / "data/cache/payload.json.gz"


def save_payload(payload):
    """Keep the prepared payload so the next launch can paint immediately."""
    try:
        PAYLOAD_CACHE.parent.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=PAYLOAD_CACHE.parent, delete=False) as handle:
            temp = Path(handle.name)
        try:
            with gzip.open(temp, "wt", compresslevel=3) as f:
                json.dump(payload, f, separators=(",", ":"), allow_nan=False)
            os.replace(temp, PAYLOAD_CACHE)
        finally:
            temp.unlink(missing_ok=True)
    except Exception:
        pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fundamentals(previous, share_history, progress):
    quotes, histories = {}, dict(share_history)

    def one(ticker):
        stock = yf.Ticker(ticker)
        saved = previous.get(ticker, {})
        try:
            info = stock.get_info()
            quote = dict(
                name=info.get("shortName"),
                sector=info.get("sector"),
                market_cap=info.get("marketCap"),
                float_shares=info.get("floatShares"),
                quote_type=info.get("quoteType"),
                exchange=info.get("exchange"),
                currency=info.get("currency"),
                source="yahoo",
                fetched_at=utc_now(),
            )
            if not quote["exchange"]:
                raise ValueError("Incomplete quote metadata")
        except Exception as exc:
            if "rate limit" in str(exc).lower():
                raise
            quote = dict(saved, cached=True, source="Cached Yahoo metadata")
        points = dict(histories.get(ticker, []))
        if ticker in histories:
            start = max(points) if points else "2014-01-01"
            observed = stock.get_shares_full(start=start)
            if observed is not None:
                for stamp, count in observed.dropna().items():
                    if count > 0:
                        points[stamp.date().isoformat()] = int(count)
        return quote, sorted(points.items())

    with ThreadPoolExecutor(max_workers=2) as pool:
        for i in range(0, len(TICKERS), 8):
            group = TICKERS[i : i + 8]
            for ticker, (quote, points) in zip(group, pool.map(one, group)):
                quotes[ticker] = quote
                if ticker in histories:
                    histories[ticker] = points
                progress(f"Checked fundamentals for {ticker}", None)
    return quotes, histories


def initial_quotes(payload):
    return {
        row["ticker"]: dict(
            name=row["company"],
            sector=row["sector"],
            currency=row.get("marketCapCurrency"),
            exchange=row["exchange"],
            market_cap=row.get("marketCap"),
            float_shares=row.get("floatShares"),
            fetched_at=row.get("marketCapFetchedAt"),
            source="yahoo",
        )
        for row in payload["stocks"]
    }


def prepare(bars, quotes, shares, previous, timestamp):
    as_of = bars["SPY"]["dates"][-1]
    series = {
        t: SymbolSeries(
            t, frame_for(r), "yahoo", "Yahoo Finance", timestamp, True, False
        )
        for t, r in bars.items()
    }
    _, sectors, _ = load_history()
    historical = {t: series[t] for t in [*sectors, "SPY", "SPMO"]}
    inputs = historical, sectors, shares
    eligible, excluded, volumes = pub._assess_universe(
        {t: s for t, s in series.items() if t != "PARA"}, quotes
    )
    excluded.append({"symbol": "PARA", "reason": "Unresolved security identity"})
    scored, omitted = compute_snapshot(eligible)
    for row in scored:
        t = row["symbol"]
        quote = quotes[t]
        row.update(
            company=quote.get("name") or MEMBER_BY_TICKER[t].name,
            sector=pub.normalize_sector(
                quote.get("sector") or MEMBER_BY_TICKER[t].sector, t
            ),
            market_cap=quote.get("market_cap"),
            average_daily_dollar_volume_3m=volumes[t],
            float_market_cap=(
                quote["float_shares"] * row["price"]
                if quote.get("float_shares")
                else None
            ),
        )
    rows = pub._stock_rows(scored, series, quotes)
    candidates = {
        key: build_portfolio(scored, target_holdings=n)
        for key, n in pub.DATASET_TARGET_HOLDINGS.items()
    }
    for key, n in pub.DATASET_TARGET_HOLDINGS.items():
        if not pub._validated_book(candidates[key], n):
            raise ValueError(f"{key}: candidate portfolio failed its constraints.")
    states = pub._portfolio_lifecycle(
        candidates,
        previous["portfolioStates"],
        series,
        as_of=as_of,
        generated_at=timestamp,
        signal_rows=rows,
    )
    active = {k: s["activePortfolio"] for k, s in states.items()}
    # Holding-only rows retain their verified timestamp when a security drops from the screen.
    held = {h["ticker"] for book in active.values() for h in book["holdings"]}
    known = {r["ticker"] for r in rows}
    for old in previous["stocks"]:
        ticker = old["ticker"]
        if ticker in held - known:
            retained = dict(old, portfolioOnly=True, universeEligible=False)
            rows.append(retained)
    performances, blocks = {}, {}
    for key in active:
        result = calculate(dict(MAIN, portfolio=key, end=as_of), inputs)
        if not result["available"]:
            raise ValueError(f"{key}: {result['reason']}")
        blocks[key] = _backtest_block(result)
        performances[key] = _performance_payload(result)
    payload = dict(
        meta=dict(as_of=as_of, generated_at=timestamp, data_provider="Yahoo Finance"),
        universe=dict(
            scanned=len(TICKERS),
            loaded=sum(t in bars for t in TICKERS),
            eligible=len(scored),
            excluded=excluded + omitted,
        ),
        stocks=rows,
        portfolioStates=states,
        portfolios=active,
        portfolio=active["top100"],
        backtest=blocks,
        macro=previous["macro"],
    )
    payload["datasets"] = pub.build_universe_datasets(payload, performances)
    for k in states:
        payload["datasets"][k].update(states[k])
    payload["overview"] = payload["datasets"]["top100"]["overview"]
    details = {}
    rank_history = pub._rank_history(eligible)
    for row in rows:
        ticker = row["ticker"]
        if ticker not in series:
            continue
        item = series[ticker]
        by_date = {v["date"]: v for v in rank_history.get(ticker, [])}
        history = [
            dict(
                date=item.frame.index.asof(pd.Timestamp(v["date"])).date().isoformat(),
                month=v["month"],
                momentum=v["momentum_12_1"],
                rank=by_date.get(v["date"], {}).get("rank"),
                score=by_date.get(v["date"], {}).get("score"),
            )
            for v in monthly_history(item)
        ]
        price_history = pub._weekly_price_history(item, weeks=None)
        price_history["returns"] = {
            key: row.get(field)
            for key, field in [
                ("oneMonth", "momentum1m"),
                ("threeMonth", "momentum3m"),
                ("sixMonth", "momentum6m"),
                ("twelveMonth", "momentum12m"),
            ]
        }
        if row.get("portfolioOnly"):
            # Current cross-sectional ranks are unavailable for these holdings.
            # Retain the last verified stock detail, including its observation date.
            archive = ROOT / "data/stocks" / (ticker + ".json")
            if archive.exists():
                details[ticker] = json.loads(archive.read_text())
                continue
        details[ticker] = dict(row, history=history, priceHistory=price_history)
    return payload, details, inputs


class Market:
    def __init__(self, seed_dir=None):
        self.lock = Lock()
        self.job = dict(state="Cached data", stage="", retrieved=None)
        self.bundle = None
        self.inputs = None
        self.details = {}
        market_file, payload_file = CACHE, PAYLOAD_CACHE
        if seed_dir and not market_file.exists():
            market_file = seed_dir / CACHE.name
            payload_file = seed_dir / PAYLOAD_CACHE.name
        self.payload = self.saved_payload(payload_file)
        if market_file.exists():
            # The prepared payload answers the first paint. Reading the raw
            # cache and recalculating the books continues in the background.
            with self.lock:
                self.job.update(
                    state="Updating",
                    stage="Preparing the saved snapshot",
                    retrieved=None,
                )
            Thread(target=self.warm, args=(market_file,), daemon=True).start()

    @staticmethod
    def saved_payload(payload_file):
        if payload_file.exists():
            try:
                with gzip.open(payload_file, "rt") as f:
                    return json.load(f)
            except Exception:
                pass
        return json.loads(snapshot())

    def warm(self, market_file):
        try:
            with gzip.open(market_file, "rt") as f:
                saved = json.load(f)
            self.activate(saved)
        except Exception as exc:
            with self.lock:
                self.job.update(
                    state="Refresh failed",
                    stage=f"Could not read the live cache. Showing the saved data. {exc}",
                )

    def activate(self, saved):
        payload, details, inputs = prepare(
            saved["bars"],
            saved["quotes"],
            saved["shares"],
            saved["previous"],
            saved["time"],
        )
        save_payload(payload)
        with self.lock:
            self.bundle, self.payload, self.details, self.inputs = (
                saved,
                payload,
                details,
                inputs,
            )
            if self.job.get("stage") == "Preparing the saved snapshot":
                self.job = dict(state="Cached data", stage="", retrieved=None)

    def status(self):
        with self.lock:
            date = self.payload["meta"]["as_of"]
            expected = expected_session()
            fields = dict(self.job)
            if fields["state"] not in ("Updating", "Refresh failed", "Offline"):
                fields["state"] = (
                    "Up to date" if self.bundle and date == expected else "Cached data"
                )
            return dict(
                fields,
                market_date=date,
                expected_session=expected,
                last_success=self.bundle["time"] if self.bundle else None,
                scanned=len(TICKERS),
                loaded=self.payload["universe"]["loaded"],
                eligible=self.payload["universe"]["eligible"],
                backtests=list(self.payload["backtest"]),
            )

    def start(self, first_date=None):
        with self.lock:
            if self.job["state"] == "Updating":
                return False
            self.job = dict(
                state="Updating", stage="Contacting Yahoo Finance", retrieved=0
            )
        Thread(target=self.refresh, args=(first_date,), daemon=True).start()
        return True

    def progress(self, stage, count):
        with self.lock:
            self.job["stage"] = stage
            if count is not None:
                self.job["retrieved"] = count

    def refresh(self, first_date=None):
        try:
            prior = self.bundle
            old = (
                prior["bars"]
                if prior
                else json.loads((ROOT / "data/history.json").read_text())["symbols"]
            )
            bars = download(
                old, self.progress, first_date=first_date or min(old["SPY"]["dates"])
            )
            quotes, shares = fundamentals(
                prior["quotes"] if prior else initial_quotes(self.payload),
                prior["shares"] if prior else load_history()[2],
                self.progress,
            )
            self.progress("Recalculating scores, portfolio books and backtests", None)
            previous = {
                k: self.payload[k] for k in ("portfolioStates", "stocks", "macro")
            }
            self.commit(bars, quotes, shares, previous)
        except Exception as exc:
            message = str(exc)
            offline = any(
                word in message.lower()
                for word in (
                    "resolve host",
                    "network is unreachable",
                    "operation not permitted",
                    "failed to connect",
                    "couldn't connect",
                    "timed out",
                )
            )
            with self.lock:
                self.job.update(
                    state="Offline" if offline else "Refresh failed", stage=message
                )

    def commit(self, bars, quotes, shares, previous):
        saved = dict(
            bars=bars, quotes=quotes, shares=shares, previous=previous, time=utc_now()
        )
        payload, details, inputs = prepare(
            bars, quotes, shares, previous, saved["time"]
        )
        CACHE.parent.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=CACHE.parent, delete=False) as handle:
            temp = Path(handle.name)
        try:
            with gzip.open(temp, "wt", compresslevel=3) as f:
                json.dump(saved, f, separators=(",", ":"), allow_nan=False)
            os.replace(temp, CACHE)
        finally:
            temp.unlink(missing_ok=True)
        with self.lock:
            self.bundle, self.payload, self.details, self.inputs = (
                saved,
                payload,
                details,
                inputs,
            )
            self.job.update(
                state="Up to date",
                stage="Validated daily observations and recalculated portfolios.",
            )
        save_payload(payload)
