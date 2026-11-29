"""Eligibility, ranking history and semiannual book lifecycle from the original terminal."""

from __future__ import annotations

import math
from datetime import datetime
import pandas as pd
from .backtest import (
    LIQUIDITY_SESSIONS,
    MIN_UNIVERSE_OBSERVATIONS,
    MIN_PRICE,
    MIN_AVERAGE_DAILY_DOLLAR_VOLUME,
    historical_universe_eligible,
    rebalance_schedule,
)
from .momentum import (
    SymbolSeries,
    cross_section_at,
    compute_daily_change,
    sparkline_points,
    momentum_sparkline,
)
from .portfolio import METHODOLOGY_ID, WEIGHTING_METHOD_ID
from .universe import MEMBER_BY_TICKER, TICKERS, normalize_sector
from .yahoo import CALENDAR

SUPPORTED_EXCHANGES = {"NYSE", "NASDAQ", "NYSE American"}
DATASET_TARGET_HOLDINGS = {"top100": 100, "top20": 20}


def _label_date(iso: str) -> str:
    try:
        return (
            datetime.strptime(iso[:10], "%Y-%m-%d")
            .strftime("%b %d, %Y")
            .replace(" 0", " ")
        )
    except (ValueError, TypeError):
        return iso


def _validated_book(book: dict, target: int) -> bool:
    validation = book.get("validation") or {}
    constraints = book.get("constraints") or []
    return bool(
        book.get("available")
        and len(book.get("holdings") or []) == target
        and validation.get("evaluated")
        and all(rule.get("passed") is True for rule in constraints)
    )


def _next_exchange_rebalance(as_of: str) -> dict | None:
    """Project the next signal and execution with the XNYS session calendar."""
    current = pd.Timestamp(as_of).normalize()
    for year in range(current.year, current.year + 4):
        for month in (3, 9):
            start = pd.Timestamp(year=year, month=month, day=1)
            end = start + pd.offsets.MonthEnd(1)
            if end <= current:
                continue
            calendar_end = min(end + pd.Timedelta(days=10), CALENDAR.last_session)
            if calendar_end <= start:
                continue
            sessions = CALENDAR.sessions_in_range(start, calendar_end)
            month_sessions = [
                session
                for session in sessions
                if session.year == year and session.month == month
            ]
            if not month_sessions:
                continue
            signal = month_sessions[-1]
            execution = next(
                (session for session in sessions if session > signal), None
            )
            if signal > current and execution is not None:
                return {
                    "signalDate": signal.strftime("%Y-%m-%d"),
                    "executionDate": execution.strftime("%Y-%m-%d"),
                }
    return None


def _is_scheduled_signal_session(value: str) -> bool:
    stamp = pd.Timestamp(value).normalize()
    if stamp.month not in (3, 9):
        return False
    month_start = pd.Timestamp(year=stamp.year, month=stamp.month, day=1)
    month_end = month_start + pd.offsets.MonthEnd(1)
    if month_end > CALENDAR.last_session:
        return False
    sessions = CALENDAR.sessions_in_range(month_start, month_end)
    return bool(
        len(sessions)
        and sessions[-1].strftime("%Y-%m-%d") == stamp.strftime("%Y-%m-%d")
    )


def _portfolio_lifecycle(
    candidates: dict[str, dict],
    previous: dict | None,
    series_map: dict[str, SymbolSeries],
    *,
    as_of: str,
    generated_at: str,
    signal_rows: list[dict] | None = None,
) -> dict[str, dict]:
    """Freeze active books between scheduled sessions; persist pending events."""
    previous = previous or {}
    sessions = sorted(
        {
            stamp.strftime("%Y-%m-%d")
            for series in series_map.values()
            for stamp in series.frame.index
        }
    )
    schedule = (
        rebalance_schedule(pd.to_datetime(sessions), frequency="semiannual")
        if sessions
        else []
    )
    events = []
    for event in schedule:
        signal = sessions[event["signal_position"]]
        execution = sessions[event["execution_position"]]
        events.append(
            {"signalDate": signal, "executionDate": execution, "kind": event["kind"]}
        )

    def has_execution_prices(book: dict, session: str) -> bool:
        for holding in book.get("holdings") or []:
            item = series_map.get(str(holding.get("ticker") or ""))
            if item is None or pd.Timestamp(session) not in item.frame.index:
                return False
        return bool(book.get("holdings"))

    output = {}
    for universe, target in DATASET_TARGET_HOLDINGS.items():
        old = previous.get(universe) or {}
        old_active = (
            old.get("activePortfolio") or old.get("portfolio") or candidates[universe]
        )
        active = dict(old_active)
        old_meta = dict(active.get("metadata") or {})
        if not old_meta.get("effectiveDate") and _validated_book(active, target):
            # Safe migration for a previously published schema: retain its
            # exact holdings and weights, and mark its dates as inherited.
            prior_as_of = str((old.get("meta") or {}).get("asOf") or as_of)
            old_meta = {
                "eventId": f"{universe}-legacy-{prior_as_of}",
                "universe": universe,
                "methodologyId": active.get("methodology", {}).get(
                    "id", METHODOLOGY_ID
                ),
                "weightingMethod": active.get("methodology", {}).get(
                    "weighting_method", WEIGHTING_METHOD_ID
                ),
                "rebalanceFrequency": "semiannual",
                "formationType": "legacy_migration",
                "signalDate": prior_as_of,
                "executionDate": prior_as_of,
                "effectiveDate": prior_as_of,
                "lastRebalanceDate": None,
                "publicationTimestamp": str(
                    (old.get("meta") or {}).get("generatedAt") or generated_at
                ),
            }
        pending = old.get("pendingRebalance")
        if pending and not pending.get("executionDate"):
            following = next(
                (
                    session
                    for session in sessions
                    if session > str(pending.get("signalDate") or "")
                ),
                None,
            )
            if following:
                pending_meta = dict(pending.get("metadata") or {})
                pending_meta.update(
                    {
                        "executionDate": following,
                        "effectiveDate": following,
                        "lastRebalanceDate": following,
                    }
                )
                pending = {
                    **pending,
                    "executionDate": following,
                    "metadata": pending_meta,
                }
        # Promote only after the next real market session is present and the
        # candidate book passed all published portfolio constraints.
        if (
            pending
            and pending.get("executionDate")
            and as_of >= str(pending.get("executionDate"))
            and has_execution_prices(
                pending.get("portfolio") or {}, str(pending.get("executionDate"))
            )
        ):
            candidate = pending.get("portfolio") or {}
            if _validated_book(candidate, target):
                active = candidate
                old_meta = dict(pending.get("metadata") or {})
                old_meta["rebalanceHistory"] = [
                    *(old_meta.get("rebalanceHistory") or []),
                    {
                        key: old_meta.get(key)
                        for key in (
                            "eventId",
                            "formationType",
                            "signalDate",
                            "executionDate",
                            "effectiveDate",
                        )
                    },
                ]
                pending = None

        if not old_meta.get("effectiveDate"):
            # First deployment: form from the latest valid signal and record
            # this as an initial formation, never as a normal rebalance.
            if _validated_book(candidates[universe], target):
                active = candidates[universe]
                old_meta = {
                    "eventId": f"{universe}-initial-{as_of}",
                    "universe": universe,
                    "methodologyId": METHODOLOGY_ID,
                    "weightingMethod": WEIGHTING_METHOD_ID,
                    "rebalanceFrequency": "semiannual",
                    "formationType": "initial_formation",
                    "signalDate": as_of,
                    "executionDate": as_of,
                    "effectiveDate": as_of,
                    "lastRebalanceDate": None,
                    "publicationTimestamp": generated_at,
                    "rebalanceHistory": [
                        {
                            "eventId": f"{universe}-initial-{as_of}",
                            "formationType": "initial_formation",
                            "signalDate": as_of,
                            "executionDate": as_of,
                            "effectiveDate": as_of,
                        }
                    ],
                }
        else:
            due = next(
                (
                    event
                    for event in events
                    if event["signalDate"] > str(old_meta.get("signalDate") or "")
                ),
                None,
            )
            if due and due["signalDate"] == as_of and not pending:
                candidate = candidates[universe]
                if _validated_book(candidate, target):
                    pending = {
                        "eventId": f"{universe}-rebalance-{due['signalDate']}",
                        **due,
                        "portfolio": candidate,
                        "metadata": {
                            "eventId": f"{universe}-rebalance-{due['signalDate']}",
                            "universe": universe,
                            "methodologyId": METHODOLOGY_ID,
                            "weightingMethod": WEIGHTING_METHOD_ID,
                            "rebalanceFrequency": "semiannual",
                            "formationType": "scheduled_rebalance",
                            "signalDate": due["signalDate"],
                            "executionDate": due["executionDate"],
                            "effectiveDate": due["executionDate"],
                            "lastRebalanceDate": due["executionDate"],
                            "publicationTimestamp": generated_at,
                        },
                    }
            if not pending:
                signal = pd.Timestamp(as_of)
                # A signal is queued only when the exchange calendar confirms
                # this is the final actual trading session of March/September.
                # The next publication supplies the following real session.
                if _is_scheduled_signal_session(as_of) and as_of == sessions[-1]:
                    candidate = candidates[universe]
                    if _validated_book(candidate, target):
                        pending = {
                            "eventId": f"{universe}-rebalance-{as_of}",
                            "kind": "scheduled",
                            "signalDate": as_of,
                            "executionDate": None,
                            "portfolio": candidate,
                            "metadata": {
                                "eventId": f"{universe}-rebalance-{as_of}",
                                "universe": universe,
                                "methodologyId": METHODOLOGY_ID,
                                "weightingMethod": WEIGHTING_METHOD_ID,
                                "rebalanceFrequency": "semiannual",
                                "formationType": "scheduled_rebalance",
                                "signalDate": as_of,
                                "executionDate": None,
                                "effectiveDate": None,
                                "lastRebalanceDate": None,
                                "publicationTimestamp": generated_at,
                            },
                        }

        next_event = _next_exchange_rebalance(as_of)
        active["metadata"] = {
            **old_meta,
            "nextScheduledSignalDate": next_event["signalDate"] if next_event else None,
            "nextScheduledRebalanceDate": next_event["executionDate"]
            if next_event
            else None,
        }
        active_tickers = {
            holding.get("ticker") for holding in active.get("holdings") or []
        }
        candidate_tickers = {
            holding.get("ticker")
            for holding in candidates[universe].get("holdings") or []
        }
        live_rows = [
            {
                **row,
                "activePortfolioStatus": (
                    "currently_held"
                    if row.get("ticker") in active_tickers
                    else "potential_new_entry"
                    if row.get("ticker") in candidate_tickers
                    else "outside_active_portfolio"
                ),
            }
            for row in (signal_rows or [])
        ]
        output[universe] = {
            "activePortfolio": active,
            "liveSignals": {
                "asOf": as_of,
                "publicationTimestamp": generated_at,
                "rows": live_rows,
            },
            "pendingRebalance": pending,
        }
    return output


def _weekly_price_history(series: SymbolSeries, weeks: int | None = 52) -> dict:
    """Weekly chart observations plus the exact prior-session daily move.

    The plotted values remain the weekly adjusted closes. The two metadata
    arrays let the tooltip identify the real session behind each Friday sample
    and calculate that session's daily move without changing the chart series
    or any momentum calculation.

    ``weeks=None`` publishes every week the provider actually returned, so the
    chart can offer long ranges without inventing observations. The available
    depth is whatever the source has: nothing is back-filled or extrapolated.
    """
    frame = series.frame
    weekly = frame["adj"].resample("W-FRI").last().dropna()
    if weeks is not None:
        weekly = weekly.tail(weeks)
    values = []
    dates = []
    observation_dates = []
    daily_changes = []

    for stamp, value in weekly.items():
        position = int(frame.index.searchsorted(stamp, side="right") - 1)
        if position < 0:
            continue
        values.append(round(float(value), 2))
        dates.append(frame.index[position].strftime("%Y-%m-%d"))
        observation_dates.append(frame.index[position].strftime("%Y-%m-%d"))
        if position == 0:
            daily_changes.append(None)
            continue
        current = float(frame["adj"].iloc[position])
        previous = float(frame["adj"].iloc[position - 1])
        change = None if previous <= 0 else round((current / previous - 1) * 100, 2)
        daily_changes.append(change)

    return {
        "values": values,
        "dates": dates,
        "observationDates": observation_dates,
        "dailyChanges": daily_changes,
    }


def _sector_allocation(portfolio: dict) -> list[dict]:
    """Portfolio-weighted sector split (real weights, not symbol counts)."""
    sectors = portfolio.get("sectors") or []
    if not sectors:
        return []
    total = sum(row["value"] for row in sectors) or 1
    exact = [(row, row["value"] / total * 100) for row in sectors]
    rounded = [int(value) for _, value in exact]
    remainder = 100 - sum(rounded)
    order = sorted(
        range(len(exact)),
        key=lambda index: exact[index][1] - rounded[index],
        reverse=True,
    )
    for index in order[: max(0, remainder)]:
        rounded[index] += 1
    return [
        {"name": row["name"], "value": rounded[index], "color": row["color"]}
        for index, (row, _) in enumerate(exact)
    ]


def _exchange_label(raw: str | None) -> str:
    """Yahoo returns exchange codes like "NasdaqGS"; show the venue name instead."""
    if not raw:
        return "US Listed"
    value = str(raw)
    lowered = value.lower()
    if lowered.startswith("nasdaq"):
        return "NASDAQ"
    if lowered in {"nms", "ngm", "ncm"}:
        return "NASDAQ"
    if lowered in {"nyq", "nyse"}:
        return "NYSE"
    if "nyse american" in lowered or lowered.startswith("amex"):
        return "NYSE American"
    if lowered in {"ase", "amx", "nyse american"}:
        return "NYSE American"
    if "nyse" in lowered:
        return "NYSE"
    return value


def _average_daily_dollar_volume(series: SymbolSeries) -> float | None:
    window = series.frame.tail(LIQUIDITY_SESSIONS)
    values = (window["close"] * window["volume"]).dropna()
    if len(values) < LIQUIDITY_SESSIONS:
        return None
    return float(values.mean())


def _assess_universe(
    series_map: dict[str, SymbolSeries],
    quotes: dict[str, dict],
) -> tuple[dict[str, SymbolSeries], list[dict], dict[str, float]]:
    """Apply the current universe rules before any cross-sectional scoring."""
    ticker_series = {
        symbol: series_map[symbol] for symbol in TICKERS if symbol in series_map
    }
    if not ticker_series:
        return {}, [], {}
    as_of = max(series.latest_date for series in ticker_series.values())
    eligible: dict[str, SymbolSeries] = {}
    excluded: list[dict] = []
    dollar_volumes: dict[str, float] = {}

    for symbol in TICKERS:
        series = series_map.get(symbol)
        if series is None:
            continue
        member = MEMBER_BY_TICKER[symbol]
        quote = quotes.get(symbol) or {}

        def exclude(reason: str, category: str) -> None:
            excluded.append(
                {
                    "symbol": symbol,
                    "stage": "universe",
                    "category": category,
                    "reason": reason,
                    "rows": series.rows,
                }
            )

        if series.latest_date != as_of:
            exclude(
                f"stale series: latest observation {series.latest_date or 'missing'}, common as-of {as_of}",
                "stale_price_history",
            )
            continue
        if member.instrument_type != "Common stock":
            exclude(
                f"security type {member.instrument_type} is outside the common-stock universe",
                "security_type",
            )
            continue
        quote_type = str(
            quote.get("quote_type")
            # The curated universe carries audited instrument type, exchange
            # and USD classification. Provider metadata enriches that record,
            # but a quote-endpoint omission cannot relabel a known US common
            # stock as ineligible or manufacture a different security type.
            or member.instrument_type.upper().replace(" ", "_")
        ).upper()
        if quote_type not in {"EQUITY", "COMMON_STOCK"}:
            exclude(
                "provider did not verify a common-stock security type", "security_type"
            )
            continue
        exchange = _exchange_label(quote.get("exchange") or member.exchange)
        if exchange not in SUPPORTED_EXCHANGES:
            exclude(
                f"exchange {exchange} is outside NYSE, NASDAQ, and NYSE American",
                "exchange",
            )
            continue
        currency = str(quote.get("currency") or "USD").upper()
        if currency != "USD":
            exclude("provider did not verify USD currency", "currency")
            continue
        if series.rows < MIN_UNIVERSE_OBSERVATIONS:
            exclude(
                f"only {series.rows} observations; universe requires {MIN_UNIVERSE_OBSERVATIONS}",
                "insufficient_history",
            )
            continue
        price = float(series.frame["close"].iloc[-1])
        if not math.isfinite(price) or price < MIN_PRICE:
            exclude(
                f"last close ${price:.2f} is below the ${MIN_PRICE:.0f} minimum",
                "minimum_price",
            )
            continue
        average_dollar_volume = _average_daily_dollar_volume(series)
        if average_dollar_volume is None:
            exclude(
                "insufficient volume history for the 3-month dollar-volume filter",
                "liquidity",
            )
            continue
        if average_dollar_volume < MIN_AVERAGE_DAILY_DOLLAR_VOLUME:
            exclude(
                f"3-month average dollar volume ${average_dollar_volume / 1e6:.2f}M is below $2M",
                "liquidity",
            )
            continue
        eligible[symbol] = series
        dollar_volumes[symbol] = average_dollar_volume
    return eligible, excluded, dollar_volumes


def _stock_rows(
    scored: list[dict], series_map: dict[str, SymbolSeries], quotes: dict[str, dict]
) -> list[dict]:
    rows = []
    for row in scored:
        symbol = row["symbol"]
        series = series_map[symbol]
        quote = quotes.get(symbol, {})
        member = MEMBER_BY_TICKER.get(symbol)
        change, change_percent = compute_daily_change(series)
        volume = float(series.frame["volume"].iloc[-1] or 0)
        rows.append(
            {
                "ticker": symbol,
                "company": (quote.get("name") or (member.name if member else symbol))
                .replace(", Inc.", "")
                .replace(" Inc.", "")
                .replace(" Corporation", "")
                .replace(" Company", ""),
                "sector": normalize_sector(
                    quote.get("sector") or (member.sector if member else None), symbol
                ),
                "exchange": _exchange_label(quote.get("exchange")),
                "price": row["price"],
                "change": change_percent,
                "changeAbsolute": change,
                "momentum": round(row["momentum_12_1"], 1),
                "momentum3m": round(row["momentum_3m"], 1),
                "momentum6m": round(row["momentum_6m"], 1),
                "momentum12m": round(row["momentum_12m"], 1),
                "momentum1m": round(row["momentum_1m"], 1),
                "volatility": round(row["volatility"], 1),
                "riskAdjusted": round(row["risk_adjusted"], 2),
                "zScore": round(row["z_score"], 2),
                "score": round(row["score"], 4),
                "rank": row["rank"],
                "marketCap": quote.get("market_cap"),
                "marketCapType": "current total company market capitalization",
                "marketCapCurrency": quote.get("currency"),
                "marketCapFetchedAt": quote.get("fetched_at"),
                "floatShares": quote.get("float_shares"),
                "floatMarketCap": row.get("float_market_cap"),
                "averageDailyDollarVolume3m": row.get("average_daily_dollar_volume_3m"),
                "volume": volume,
                "date": row["date"],
                "source": row["source"],
                "sourceLabel": row["source_label"],
                "quoteSource": quote.get("provider") or quote.get("source"),
                "isBackup": row["is_backup"],
                "isCached": row["cached"],
                "cacheAgeSeconds": row["cache_age_seconds"],
                "observations": row["observations"],
                "trend": sparkline_points(series),
                "sparkline12_1": momentum_sparkline(series),
            }
        )
    return rows


def _rank_history(
    series_map: dict[str, SymbolSeries], months: int = 12
) -> dict[str, list[dict]]:
    """Real month-end cross-sectional rank + score for every symbol.

    Each month is scored independently with only the data available at that
    date, then ranked - so the ranking-history chart shows actual historical
    rank movement instead of a straight line to today's rank.
    """
    reference = max(series_map.values(), key=lambda series: series.rows, default=None)
    if reference is None:
        return {}
    month_ends = reference.frame["adj"].resample("ME").last().dropna().index[-months:]

    out: dict[str, list[dict]] = {}
    for stamp in month_ends:

        def lookup(series, target=stamp):
            position = int(series.frame.index.searchsorted(target, side="right") - 1)
            return position if position >= 0 else None

        snapshot = cross_section_at(
            series_map, lookup, include=historical_universe_eligible
        )
        if not snapshot:
            continue
        ranked = sorted(snapshot.values(), key=lambda row: row["score"], reverse=True)
        for rank, row in enumerate(ranked, start=1):
            out.setdefault(row["symbol"], []).append(
                {
                    "date": stamp.strftime("%Y-%m-%d"),
                    "rank": rank,
                    "score": row["score"],
                    "universe": len(ranked),
                }
            )
    return out


def _dataset_meta(
    *,
    universe: str,
    as_of: str,
    generated_at: str,
    portfolio: dict,
    backtest: dict,
) -> dict:
    """Provenance for one dataset, so a page can never pass stale data off as current."""
    target = DATASET_TARGET_HOLDINGS[universe]
    holdings = portfolio.get("holdings") or []
    portfolio_ready = bool(portfolio.get("available")) and len(holdings) == target
    backtest_ready = bool(backtest.get("available"))
    if portfolio_ready and backtest_ready:
        status = "success"
    elif portfolio_ready:
        status = "partial"
    else:
        status = "unavailable"
    return {
        "universe": universe,
        "targetHoldings": target,
        "selectedCount": len(holdings),
        "calculationDate": as_of,
        "dataTimestamp": generated_at,
        "runId": f"{universe}@{as_of}#{generated_at}",
        "status": status,
        "portfolioStatus": "ready"
        if portfolio_ready
        else str(portfolio.get("status") or "unavailable"),
        "backtestStatus": "success" if backtest_ready else "unavailable",
        "methodology": METHODOLOGY_ID,
        "weightingMethod": (portfolio.get("weighting") or {}).get("method"),
        "marketCapExponent": (portfolio.get("weighting") or {}).get(
            "marketCapExponent"
        ),
        "constraintValidation": _constraint_state(portfolio),
    }


def _constraint_state(portfolio: dict) -> str:
    """One word for the published constraint outcome, never an optimistic guess."""
    constraints = portfolio.get("constraints") or []
    if not constraints:
        return "unavailable"
    if all(row.get("passed") for row in constraints):
        return "passed"
    if any(row.get("status") == "passed" for row in constraints):
        return "failed"
    return "unavailable"


def _momentum_row(row: dict) -> dict:
    """One Top Momentum row from a ranked stock row (tolerant of partial rows)."""
    price = row.get("price")
    score = row.get("score")
    return {
        "rank": row.get("rank"),
        "ticker": row.get("ticker"),
        "price": f"${price:.2f}" if isinstance(price, (int, float)) else "—",
        "score": f"{score:.2f}" if isinstance(score, (int, float)) else "—",
        "trend": row.get("trend") or [],
    }


def build_universe_datasets(
    payload: dict, performances: dict[str, dict] | None = None
) -> dict:
    """Split the publication into one self-contained dataset per universe.

    Overview, Screener and Portfolio all read a single dataset, so a Top 20
    view can never borrow a Top 100 ranking row, sector weight or chart. The
    stock rows come from the portfolio's own selection: the screener list, the
    holdings table and the exports therefore describe exactly the same names.
    """
    performances = performances or {}
    stocks = payload.get("stocks") or []
    portfolios = payload.get("portfolios") or {}
    backtests = payload.get("backtest") or {}
    meta = payload.get("meta") or {}
    as_of = str(meta.get("as_of") or "")
    generated_at = str(meta.get("generated_at") or "")
    scanned_count = (payload.get("universe") or {}).get("scanned") or 0
    eligible_count = (payload.get("universe") or {}).get("eligible") or len(stocks)

    datasets: dict[str, dict] = {}
    for universe in DATASET_TARGET_HOLDINGS:
        target = DATASET_TARGET_HOLDINGS[universe]
        portfolio = portfolios.get(universe) or {"available": False, "holdings": []}
        backtest = backtests.get(universe) or {"available": False}
        selected = {
            holding.get("ticker")
            for holding in portfolio.get("holdings") or []
            if holding.get("ticker")
        }
        if selected:
            holding_order = {
                holding.get("ticker"): index
                for index, holding in enumerate(portfolio.get("holdings") or [])
            }
            rows = sorted(
                [row for row in stocks if row.get("ticker") in selected],
                key=lambda row: holding_order.get(
                    row.get("ticker"), len(holding_order)
                ),
            )
        else:
            rows = stocks[:target]
        portfolio_summary = portfolio.get("summary") or {}
        portfolio_count = portfolio_summary.get("totalHoldings") or len(
            portfolio.get("holdings") or []
        )
        datasets[universe] = {
            "universe": universe,
            "meta": _dataset_meta(
                universe=universe,
                as_of=as_of,
                generated_at=generated_at,
                portfolio=portfolio,
                backtest=backtest,
            ),
            # The selection is published by ticker, in rank order. The ranked
            # rows themselves live once in ``stocks``: a second copy could drift
            # from the Screener table it is supposed to describe.
            "stockTickers": [row["ticker"] for row in rows],
            "portfolio": portfolio,
            "overview": {
                "snapshot": {
                    "asOfDate": _label_date(as_of) if as_of else "",
                    "asOf": as_of,
                    "scannedStocks": f"{scanned_count:,}",
                    "eligibleStocks": f"{eligible_count:,}",
                    "portfolioStocks": f"{portfolio_count:,}"
                    if portfolio_count
                    else "—",
                },
                "topMomentum": [_momentum_row(row) for row in rows[:5]],
                "sectorAllocation": _sector_allocation(portfolio),
                "performance": performances.get(universe, {}),
            },
        }
    return datasets
