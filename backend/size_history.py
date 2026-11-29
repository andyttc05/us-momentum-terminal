"""Historical capitalization from dated outstanding shares and split-restored prices."""
import bisect
from datetime import date
from typing import Callable
import pandas as pd
MAX_SHARE_AGE_DAYS = 750
SIZE_INPUT_NOTE = "dated outstanding shares x contemporaneous close"

class _PriceBasis:
    """Split-normalised closes with the cumulative split factor of each date."""

    __slots__ = ("dates", "prices")

    def __init__(self, frame: pd.DataFrame):
        stamps = [stamp.strftime("%Y-%m-%d") for stamp in frame.index]
        closes = [float(value) for value in frame["close"].tolist()]
        splits = (
            [float(value or 0.0) for value in frame["splits"].tolist()]
            if "splits" in frame
            else [0.0] * len(stamps)
        )
        prices = [0.0] * len(stamps)
        running = 1.0
        for position in range(len(stamps) - 1, -1, -1):
            prices[position] = closes[position] * running
            ratio = splits[position]
            if ratio > 0:
                running *= ratio
        self.dates = stamps
        self.prices = prices


def market_cap_lookup(
    series_map: dict, share_history: dict,
    *,
    max_share_age_days: int = MAX_SHARE_AGE_DAYS,
) -> Callable[[str, object], float | None]:
    """Build the ``(symbol, signal_date) -> market cap`` callable the backtest uses."""
    basis_cache: dict[str, _PriceBasis | None] = {}

    def basis_for(symbol: str) -> _PriceBasis | None:
        if symbol not in basis_cache:
            series = series_map.get(symbol)
            frame = getattr(series, "frame", None)
            basis_cache[symbol] = (
                _PriceBasis(frame)
                if frame is not None and not frame.empty and "close" in frame
                else None
            )
        return basis_cache[symbol]

    def lookup(symbol: str, signal_date) -> float | None:
        basis = basis_for(symbol)
        if basis is None or not basis.dates:
            return None
        stamp = (
            signal_date.strftime("%Y-%m-%d")
            if hasattr(signal_date, "strftime")
            else str(signal_date)[:10]
        )
        position = bisect.bisect_right(basis.dates, stamp) - 1
        if position < 0:
            return None
        price_date = basis.dates[position]
        price = basis.prices[position]
        if price <= 0:
            return None

        history = share_history.get(symbol, [])
        if not history:
            return None
        share_dates = [point[0] for point in history]
        share_position = bisect.bisect_right(share_dates, price_date) - 1
        if share_position < 0:
            return None
        share_date, count = history[share_position]
        if (date.fromisoformat(price_date) - date.fromisoformat(share_date)).days > max_share_age_days:
            return None
        return price * count

    lookup.size_input = SIZE_INPUT_NOTE
    lookup.size_basis = "shares_outstanding"
    return lookup
