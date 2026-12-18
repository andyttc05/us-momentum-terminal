"""Preserve AES history and account for the cash merger without a live ticker."""

import json
from functools import lru_cache

import pandas as pd

from .config import SEED_PATH
from .momentum import SymbolSeries

# SEC Form 4, footnote 1, accession 0001140361-26-046928.
EFFECTIVE = "2026-12-02"
CASH = 15.0
LABEL = "AES merger proceeds (cash)"


@lru_cache(maxsize=1)
def archive():
    data = json.loads(SEED_PATH.with_name("aes.json").read_text())
    dates = data["dates"]
    if dates[-1] != "2026-12-01" or dates != sorted(set(dates)) or not data["shares"]:
        raise ValueError("Incomplete AES archive")
    return data


def aes_history(sessions=()):
    """Value proceeds only on observed benchmark sessions, outside the quote cache."""
    data = archive()
    fields = ("adj", "close", "volume", "dividends", "splits")
    frame = pd.DataFrame({key: data[key] for key in fields}, index=pd.to_datetime(data["dates"]))
    if not (frame[["adj", "close"]] > 0).all().all() or abs(frame["close"].iloc[-1] - 15.04) > 0.001:
        raise ValueError("Invalid AES closing history")
    dates = pd.DatetimeIndex(sessions)
    dates = dates[dates >= pd.Timestamp(EFFECTIVE)]
    if len(dates):
        if dates[0] != pd.Timestamp(EFFECTIVE):
            raise ValueError("Missing benchmark session for AES settlement")
        # Proceeds have zero trading volume, no yield and no further eligibility.
        proceeds = pd.DataFrame({"adj": CASH, "close": CASH, "volume": 0.0,
                                 "dividends": 0.0, "splits": 0.0}, index=dates)
        frame = pd.concat([frame, proceeds])
        frame.attrs["cash_from"] = EFFECTIVE
    return SymbolSeries("AES", frame, "yahoo", "Yahoo through Dec 1, 2026 · SEC cash merger",
                        data["generatedAt"], True, False)
