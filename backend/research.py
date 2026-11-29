"""Load the original fixed input export and calculate a portfolio locally."""
import json
from pathlib import Path
from functools import lru_cache

import numpy as np
import pandas as pd
from .backtest import run_backtest
from .config import normalize_config
from .momentum import SymbolSeries, compute_snapshot
from .size_history import market_cap_lookup

ROOT = Path(__file__).resolve().parents[1]
MAIN = dict(portfolio="top100", rebalance_frequency="semiannual",
            start="2018-04-02", end="2026-11-17", initial_capital=10_000)

@lru_cache(maxsize=1)
def load_history():
    raw = json.loads((ROOT / "data/history.json").read_text())
    series, sectors, shares = {}, {}, {}
    if set(raw["symbols"]) != set(raw["universe"]) | {"SPY", "SPMO"}:
        raise ValueError("Historical ticker coverage differs from the snapshot manifest.")
    for ticker, record in raw["symbols"].items():
        dates = pd.to_datetime(record["dates"])
        frame = pd.DataFrame({k: record[k] for k in ("adj", "close", "volume", "dividends", "splits")}, index=dates)
        if (dates.has_duplicates or not dates.is_monotonic_increasing or
            not np.isfinite(frame.to_numpy()).all() or (frame[["adj","close"]] <= 0).any().any()
            or (frame["volume"] < 0).any()):
            raise ValueError(f"Invalid observations for {ticker}")
        series[ticker] = SymbolSeries(ticker, frame, record["source"], "Yahoo Finance", raw["generatedAt"], True, False)
        # The security master identifies TSM as an ADR. The PARA export spans incompatible issuers.
        if ticker in raw["universe"] and ticker not in {"TSM", "PARA"}:
            sectors[ticker] = record["sector"]
        points = record["shares"]
        if points != sorted(points) or len({d for d,n in points}) != len(points) or any(n <= 0 for d,n in points):
            raise ValueError(f"Invalid outstanding shares for {ticker}")
        shares[ticker] = points
    return series, sectors, shares

def calculate(config=None, inputs=None):
    options = normalize_config(MAIN if config is None else config)
    target = 100 if options.pop("portfolio") == "top100" else 20
    series, sectors, shares = inputs if inputs is not None else load_history()
    if options["end"] > series["SPY"].latest_date or options["start"] < str(series["SPY"].frame.index[0].date()):
        raise ValueError("Requested dates are outside the available history.")
    return run_backtest(series, top_n=target, universe_symbols=set(sectors), sector_by_symbol=sectors,
                        float_cap_lookup=market_cap_lookup(series, shares), **options)


def screen(rows):
    """Rebuild the dated eligible cross-section, preserving archived holding-only rows."""
    history, sectors, _ = load_history()
    extra = json.loads((ROOT / "data/screen_history.json").read_text())
    series = {}
    for row in rows:
        if row.get("portfolioOnly"):
            continue
        ticker = row["ticker"]
        if ticker in sectors:
            series[ticker] = history[ticker]
        else:
            record = extra[ticker]
            frame = pd.DataFrame({k: record[k] for k in ("adj", "close", "volume")},
                                 index=pd.to_datetime(record["dates"]))
            series[ticker] = SymbolSeries(ticker, frame, "yahoo", "Yahoo Finance", row["date"], True, False)
    scores, excluded = compute_snapshot(series)
    if excluded:
        raise ValueError(f"Snapshot eligibility mismatch: {excluded}")
    lookup = {r["ticker"]: r for r in rows}
    ranked = []
    for score in scores:
        row = lookup[score["symbol"]]
        row.update(rank=score["rank"], score=round(score["score"], 4),
                   zScore=round(score["z_score"], 2), momentum=round(score["momentum_12_1"], 1),
                   volatility=round(score["volatility"], 1), riskAdjusted=round(score["risk_adjusted"], 2))
        ranked.append(row)
    return ranked
