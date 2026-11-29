import math
import pandas as pd


def period_tables(paths):
    """Link consecutive period-end values, starting each account at 100."""
    result = {}
    for name, freq in (("annual", "Y"), ("quarterly", "Q"), ("monthly", "M")):
        rows = []
        prior = 100.0
        for period, group in paths.groupby(paths.index.to_period(freq)):
            start, end = group.index[0], group.index[-1]
            key = str(period).replace("Q", "-Q")
            label = end.strftime("%b %Y") if freq == "M" else key.replace("-", " ")
            values = 100 * (group.iloc[-1] / prior - 1)
            rows.append(
                dict(
                    key=key,
                    label=label,
                    startDate=start.date().isoformat(),
                    endDate=end.date().isoformat(),
                    **values.to_dict(),
                    partialStart=freq == "Y"
                    and start == paths.index[0]
                    and start.strftime("%m-%d") > "01-07",
                    ytd=freq == "Y"
                    and end == paths.index[-1]
                    and end.strftime("%m-%d") < "12-25",
                )
            )
            prior = group.iloc[-1]
        result[name + "Rows"] = rows
    return result


def _backtest_block(backtest: dict) -> dict:
    if not backtest.get("available"):
        return {"available": False, "reason": backtest.get("reason", "unavailable")}

    strategy: pd.Series = backtest["strategy"]
    dates = [stamp.strftime("%Y-%m-%d") for stamp in strategy.index]
    benchmarks = backtest["benchmarks"]
    price_benchmarks = backtest.get("price_benchmarks", {})

    def normalized(values: pd.Series) -> list[float]:
        aligned = values.reindex(strategy.index).ffill()
        base = float(aligned.iloc[0])
        return [float(value) / base * 100 for value in aligned]

    paths = pd.DataFrame(
        {
            "strategy": strategy,
            **{key.lower(): value for key, value in benchmarks.items()},
        }
    )
    drawdown = backtest["drawdown"]
    return {
        "available": True,
        "start": backtest["start"],
        "end": backtest["end"],
        "dates": dates,
        "periodTables": period_tables(paths),
        "strategy": [float(value) for value in strategy.values],
        "priceStrategy": (
            [
                float(value)
                for value in backtest["price_strategy"].reindex(strategy.index).values
            ]
            if "price_strategy" in backtest
            else []
        ),
        "spy": normalized(benchmarks["SPY"]) if "SPY" in benchmarks else [],
        "spmo": normalized(benchmarks["SPMO"]) if "SPMO" in benchmarks else [],
        "priceSpy": (
            [
                float(value)
                for value in price_benchmarks["SPY"]
                .reindex(strategy.index)
                .ffill()
                .values
            ]
            if "SPY" in price_benchmarks
            else []
        ),
        "priceSpmo": (
            [
                float(value)
                for value in price_benchmarks["SPMO"]
                .reindex(strategy.index)
                .ffill()
                .values
            ]
            if "SPMO" in price_benchmarks
            else []
        ),
        "returnConventions": {
            "totalReturn": "Adjusted closes, dividends reinvested at the adjustment basis",
            "priceReturn": "Split-adjusted closes with cash dividends retained and no reinvestment",
        },
        "drawdown": [float(value) for value in drawdown.values],
        "annual": backtest["annual"],
        "metrics": backtest["metrics"],
        "rebalances": len(backtest["holdings_log"]),
        "eventCounts": backtest.get("event_counts"),
        "rebalance_log": backtest["holdings_log"],
        "methodology": backtest.get("methodology"),
        "dividendCoverage": backtest.get("dividend_coverage"),
        "dataQuality": backtest.get("data_quality"),
        "cashflowAccounts": backtest.get("cashflow_accounts"),
        "priceCashflowAccounts": backtest.get("price_cashflow_accounts"),
    }


PERFORMANCE_PERIODS = ("1Y", "3Y", "5Y", "All")
SERIES_COLORS = {"strategy": "#FFC83D", "spy": "#69A5F5", "spmo": "#AA8BF2"}


def _observed_session_dates(window: pd.Series, stamps: pd.DatetimeIndex) -> list[str]:
    """The real session behind each resampled bucket label."""
    sessions = window.index
    dates: list[str] = []
    for stamp in stamps:
        position = int(sessions.searchsorted(stamp, side="right")) - 1
        dates.append(sessions[max(position, 0)].strftime("%Y-%m-%d"))
    return dates


def _month_ticks(first: pd.Timestamp, last: pd.Timestamp, period: str) -> list[dict]:
    """Calendar month-end markers between ``first`` and ``last``.

    Each tick carries the date it stands for so the client can place it with the
    same date-to-pixel mapping it uses for the series. Nothing is pinned to the
    window edge: a window that opens on the 13th simply has no tick until the
    first month end, instead of squeezing a half month into a full slot.
    """
    ticks: list[dict] = []
    if first >= last:
        return ticks
    for stamp in pd.date_range(start=first, end=last, freq="ME"):
        if period == "1Y":
            label = stamp.strftime("%b")
        elif period == "3Y":
            label = stamp.strftime("%b '%y")
        else:
            label = (
                stamp.strftime("%Y") if stamp.month == 12 else stamp.strftime("%b '%y")
            )
        ticks.append({"date": stamp.strftime("%Y-%m-%d"), "label": label})
    if period == "1Y" and len(ticks) > 12:
        # A window that opens mid-month and closes on a month end spans thirteen
        # month ends, so the first and last tick would both read e.g. "Mar". The
        # leading tick carries its year to keep the axis unambiguous; the rest
        # stay short.
        ticks[0]["label"] = pd.Timestamp(ticks[0]["date"]).strftime("%b '%y")
    return ticks


def _performance_payload(backtest: dict) -> dict:
    """Monthly-sampled cumulative return series per period."""
    if not backtest.get("available"):
        return {}

    strategy: pd.Series = backtest["strategy"]
    benchmarks = backtest["benchmarks"]
    out: dict[str, dict] = {}
    end = strategy.index[-1]

    for period in PERFORMANCE_PERIODS:
        if period == "All":
            start = strategy.index[0]
        else:
            start = max(strategy.index[0], end - pd.DateOffset(years=int(period[:-1])))
        window = strategy.loc[strategy.index >= start]
        if len(window) < 2:
            continue
        monthly = window.resample("ME").last().dropna()
        if monthly.empty or monthly.index[0] != window.index[0]:
            monthly = pd.concat(
                [pd.Series([window.iloc[0]], index=[window.index[0]]), monthly]
            )
        monthly = monthly[~monthly.index.duplicated(keep="last")].sort_index()
        # ``resample`` stamps each bucket with the calendar month end, but the
        # value is the last session inside that month. Plot the session that was
        # actually observed so the time scale matches the data it draws.
        dates = _observed_session_dates(window, monthly.index)

        series = []
        values_by_id = {"strategy": monthly}
        for symbol, values in benchmarks.items():
            aligned = values.reindex(monthly.index, method="ffill").ffill()
            values_by_id[symbol.lower()] = aligned

        for series_id, name in (
            ("strategy", "Strategy"),
            ("spy", "SPY"),
            ("spmo", "SPMO"),
        ):
            values = values_by_id.get(series_id)
            if values is None or values.dropna().empty:
                continue
            base = float(values.dropna().iloc[0])
            if series_id == "strategy" and start == strategy.index[0]:
                # The first NAV has already netted the entry transaction cost
                # (100 -> 99.9), but the published cumulative return is measured
                # from the starting capital of 100. Rebasing the chart on 99.9
                # would quietly hand back that cost and leave the Overview label
                # disagreeing with the Backtesting page, so both use 100.
                base = 100.0
            cumulative = [
                round((float(value) / base - 1) * 100, 1)
                for value in values.ffill().fillna(base)
            ]
            series.append(
                {
                    "id": series_id,
                    "name": name,
                    "color": SERIES_COLORS[series_id],
                    "end": f"{'+' if cumulative[-1] >= 0 else ''}{cumulative[-1]:.1f}%",
                    "values": cumulative,
                }
            )

        if not series:
            continue

        low = min(min(item["values"]) for item in series)
        high = max(max(item["values"]) for item in series)
        axis = _nice_axis(low, high)
        out[period] = {
            "axis": axis,
            # Every plotted point keeps the session it was sampled on. The window
            # can open mid-month, so the first sample is not a month end.
            "dates": dates,
            # Ticks are calendar month ends with their own dates, not slot
            # numbers: the axis is a time axis, so a month that only contributes
            # half a window must not be stretched onto a whole month's width.
            "ticks": _month_ticks(
                pd.Timestamp(dates[0]), pd.Timestamp(dates[-1]), period
            ),
            "series": series,
            "points": len(monthly),
        }

    return out


def _nice_axis(low: float, high: float) -> dict:
    span = max(high - low, 5.0)
    padding = span * 0.12
    low -= padding
    high += padding
    raw_step = (high - low) / 5
    magnitude = 10 ** math.floor(math.log10(max(raw_step, 0.1)))
    normalized = raw_step / magnitude
    step = (
        1 if normalized <= 1 else 2 if normalized <= 2 else 5 if normalized <= 5 else 10
    ) * magnitude
    axis_min = math.floor(low / step) * step
    axis_max = math.ceil(high / step) * step
    if axis_max == axis_min:
        axis_max = axis_min + step
    ticks = []
    value = axis_min
    while value <= axis_max + 1e-9:
        ticks.append(round(value, 4))
        value += step
    return {"min": round(axis_min, 2), "max": round(axis_max, 2), "ticks": ticks}


def apply_account_view(block, request, cpi):
    """Price the requested dividend and purchasing-power convention on the server."""
    from .backtest import _benchmark_relative, _performance_statistics
    from .cashflow import cashflow_schedule, simulate_account

    reinvest = request.get("reinvest_dividends", True)
    real = request.get("inflation_adjusted", False)
    if not block["available"] or (reinvest and not real):
        return block
    dates = pd.to_datetime(block["dates"])
    keys = (
        ("strategy", "spy", "spmo")
        if reinvest
        else ("priceStrategy", "priceSpy", "priceSpmo")
    )
    paths = pd.DataFrame(
        {name: block[key] for name, key in zip(("strategy", "spy", "spmo"), keys)},
        index=dates,
    )
    accounts = block["cashflowAccounts"] if reinvest else block["priceCashflowAccounts"]
    if real:
        observations = pd.DataFrame(cpi.get("observations", []))
        if not cpi.get("available") or observations.empty:
            raise ValueError("CPI history is unavailable.")
        index = pd.to_datetime(observations.get("available_from", observations["date"]))
        values = pd.Series(observations.value.to_numpy(), index=index).sort_index()
        aligned = values[~values.index.duplicated(keep="last")].reindex(
            dates, method="ffill"
        )
        if aligned.isna().any() or (aligned <= 0).any():
            raise ValueError("CPI history does not cover the requested dates.")
        factor = aligned.iloc[0] / aligned
        paths = paths.mul(factor, axis=0)
        settings = accounts["config"]
        schedule = cashflow_schedule(
            dates,
            enabled=settings["enabled"],
            amount=settings["amount"],
            frequency=settings["frequency"],
        )
        events = [
            dict(
                index=e["index"],
                direction=settings["direction"],
                amount=e["requested_amount"] * factor.iloc[e["index"]],
            )
            for e in schedule
        ]
        accounts = dict(
            config=settings,
            accounts={
                name: simulate_account(
                    dates,
                    paths[name],
                    initial_capital=settings["initial_capital"],
                    twr_origin=100.0,
                    manual_events=events,
                    cashflow_direction=settings["direction"],
                    cashflow_frequency=settings["frequency"],
                    cashflow_enabled=settings["enabled"],
                )
                for name in paths
            },
        )
        for key, name in zip(keys, paths):
            block[key] = paths[name].tolist()
    stats = _performance_statistics(paths.strategy, origin=100)
    block["viewMetrics"] = dict(
        stats,
        cumulative_return=stats["total_return"],
        benchmark_relative={
            name: _benchmark_relative(paths.strategy, paths[name], stats)
            for name in ("spy", "spmo")
        },
    )
    block["periodTables"] = period_tables(paths)
    block["viewAccounts"] = accounts
    return block
