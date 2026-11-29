"""Download complete daily observations with bounded concurrency and overlap checks."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from time import sleep
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd
import yfinance as yf

from .universe import LIVE_PRICE_TICKERS

CALENDAR = xcals.get_calendar("XNYS")
FIELDS = {
    "Adj Close": "adj",
    "Close": "close",
    "Volume": "volume",
    "Dividends": "dividends",
    "Stock Splits": "splits",
}


def expected_session(now=None):
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo("America/New_York"))
    day = CALENDAR.date_to_session(local.date(), direction="previous")
    if CALENDAR.session_close(day) > pd.Timestamp(now):
        day = CALENDAR.previous_session(day)
    return day.date().isoformat()


def fetch_bars(ticker, start, end):
    for attempt in range(3):
        try:
            raw = yf.Ticker(ticker).history(
                start=start,
                end=end,
                interval="1d",
                auto_adjust=False,
                actions=True,
                timeout=15,
                raise_errors=True,
            )
            if raw.empty or not set(FIELDS).issubset(raw):
                raise ValueError("Missing adjusted prices, volume or corporate actions")
            frame = raw[list(FIELDS)].rename(columns=FIELDS)
            frame.index = (
                frame.index.tz_convert("America/New_York").tz_localize(None).normalize()
            )
            if (
                not frame.index.is_monotonic_increasing
                or frame.index.has_duplicates
                or not np.isfinite(frame.values).all()
                or (frame[["adj", "close"]] <= 0).any().any()
                or (frame[["volume", "dividends", "splits"]] < 0).any().any()
            ):
                raise ValueError("Invalid daily price, action or session")
            return frame
        except Exception as error:
            if attempt == 2 or "rate limit" in str(error).lower():
                raise RuntimeError(f"{ticker}: {error}") from error
            sleep(2**attempt)


def frame_for(record):
    return pd.DataFrame(
        {k: record[k] for k in FIELDS.values()}, index=pd.to_datetime(record["dates"])
    )


def download(previous, progress, *, first_date="2016-11-18"):
    cutoff = expected_session()
    end = (pd.Timestamp(cutoff) + pd.Timedelta(days=1)).date().isoformat()
    tickers = [*LIVE_PRICE_TICKERS, "SPY", "SPMO"]

    def one(ticker):
        old = previous.get(ticker)
        start = first_date
        if old:
            start = (
                (pd.Timestamp(old["dates"][-1]) - timedelta(days=15)).date().isoformat()
            )
        fresh = fetch_bars(ticker, start, end)
        if old and start != first_date:
            before = frame_for(old)
            overlap = before.index.intersection(fresh.index)
            # Dividend and split adjustments can restate the whole price path.
            # Ignore the last stored close when comparing the price basis, since
            # the academic collection includes an unfinished trading session.
            check = overlap[overlap < before.index[-1]]
            if not len(check) or not np.allclose(
                before.loc[check, ["close", "adj"]],
                fresh.loc[check, ["close", "adj"]],
                rtol=2e-5,
                atol=1e-7,
            ):
                fresh = fetch_bars(ticker, first_date, end)
            else:
                fresh = pd.concat([before.loc[before.index < fresh.index[0]], fresh])
        if len(fresh) < 253 and old and len(old["dates"]) >= 253:
            raise ValueError(f"{ticker}: truncated history")
        return ticker, {
            "dates": fresh.index.strftime("%Y-%m-%d").tolist(),
            **{k: fresh[k].tolist() for k in FIELDS.values()},
        }

    output = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(0, len(tickers), 8):
            jobs = {ticker: pool.submit(one, ticker) for ticker in tickers[i : i + 8]}
            for ticker, job in jobs.items():
                _, record = job.result()
                output[ticker] = record
                progress(f"Downloaded {ticker}", len(output))
    for ticker in ("SPY", "SPMO"):
        if output[ticker]["dates"][-1] != cutoff:
            raise ValueError(
                f"{ticker}: Yahoo has not supplied the completed {cutoff} session."
            )
    return output
