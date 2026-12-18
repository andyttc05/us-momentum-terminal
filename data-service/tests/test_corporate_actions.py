"""Regression coverage for the 2026 ticker transition and cash settlement."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from app import cache, settlement, snapshot
from app.backtest import historical_universe_eligible
from app.providers.yahoo import YahooProvider
from app.universe import LIVE_PRICE_TICKERS, RESEARCH_TICKERS


class CorporateActions(unittest.TestCase):
    def test_only_live_names_are_requested(self):
        self.assertIn("HZN", LIVE_PRICE_TICKERS)
        self.assertNotIn("BKH", LIVE_PRICE_TICKERS)
        self.assertNotIn("AES", LIVE_PRICE_TICKERS)
        self.assertIn("AES", RESEARCH_TICKERS)
        self.assertEqual(len(set(LIVE_PRICE_TICKERS)), 198)

    def test_merger_proceeds_are_not_tradable(self):
        history = settlement.aes_history(pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"]))
        self.assertEqual(settlement.aes_history().latest_date, "2026-12-01")
        self.assertAlmostEqual(history.frame["close"].iloc[-3], 15.04, places=5)
        self.assertEqual(history.frame["adj"].tail(2).tolist(), [15, 15])
        self.assertTrue(historical_universe_eligible(history, history.rows - 3))
        self.assertFalse(historical_universe_eligible(history, history.rows - 2))
        self.assertEqual(history.frame["volume"].iloc[-1], 0)

    def test_recovery_keeps_original_weights_and_does_not_duplicate_proceeds(self):
        books = {k: {"holdings": [{"ticker": "BKH", "finalWeight": 1.5},
                                  {"ticker": "AES", "finalWeight": 0.2}]} for k in ("top100", "top20")}
        old = {}
        for date in ["2026-12-02", "2026-12-17"]:
            old = snapshot._portfolio_lifecycle(books, old, {}, as_of=date, generated_at=date)
            h = old["top100"]["activePortfolio"]["holdings"]
            self.assertEqual([(i["ticker"], i["finalWeight"]) for i in h], [("HZN", 1.5), ("AES", 0.2)])
            self.assertEqual(h[1]["assetType"], "cash")
            self.assertEqual(h[1]["cashPerShare"], 15)

    def test_one_info_call_serves_basic_and_detailed_quote(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cache, "CACHE_DIR", Path(tmp)), \
                patch("app.providers.yahoo._import_yfinance") as yf:
            yf.return_value.Ticker.return_value.info = {
                "exchange": "NYQ", "quoteType": "EQUITY", "floatShares": 100,
                "regularMarketPrice": 76.02, "currency": "USD",
            }
            provider = YahooProvider()
            self.assertEqual(provider.fetch_quote("HZN").regular_market_price, 76.02)
            self.assertEqual(provider.fetch_detailed_quote("HZN").float_shares, 100)
            yf.return_value.Ticker.assert_called_once_with("HZN")

    def test_no_cache_date_regression_even_for_equal_length_responses(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cache, "CACHE_DIR", Path(tmp)):
            self.assertTrue(cache.write_bars("bars", "X", {"bars": [{"date": "2026-12-17"}]}))
            self.assertFalse(cache.write_bars("bars", "X", {"bars": [{"date": "2026-12-16"}]}))
