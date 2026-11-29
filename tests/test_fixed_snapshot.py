"""Reconcile the local terminal API representation to the independent notebook exports."""
import hashlib
import json
import unittest

import numpy as np
import pandas as pd

from backend.research import MAIN, ROOT, calculate
from backend.fixed import snapshot


class FixedSnapshotTests(unittest.TestCase):
    def test_historical_artifact_identity(self):
        digest = hashlib.sha256((ROOT / "data/history.json").read_bytes()).hexdigest()
        self.assertEqual(digest, "743bf653697bb3775e33be009e5bb1ca15cf45cd4f968c2d40e4c6cb32024b4f")

    def test_local_series_and_exported_results(self):
        api = json.loads(snapshot())["backtest"]["top100"]
        table = pd.read_csv(ROOT / "results/daily_wealth.csv", index_col="Date")
        self.assertEqual(api["dates"], table.index.tolist())
        for label, key in [("Top 100", "strategy"), ("SPY", "spy"), ("SPMO", "spmo")]:
            np.testing.assert_allclose(table[label], np.array(api[key]) * 100, rtol=1e-12)
        dd = pd.read_csv(ROOT / "results/drawdown.csv", index_col="Date")
        np.testing.assert_allclose(dd["Top 100"], api["drawdown"], atol=1e-10)
        self.assertEqual(len(api["annual"]), len(pd.read_csv(ROOT / "results/annual_returns.csv")))
        for event in api["rebalance_log"]:
            self.assertFalse({"TSM", "PARA"}.intersection(event["holdings"]))

    def test_cash_dividend_benchmark_starts_with_the_requested_close(self):
        from backend.research import load_history
        history, _, _ = load_history()
        result = calculate(dict(MAIN, end="2018-07-31"))
        for ticker in ("SPY", "SPMO"):
            frame = history[ticker].frame.loc[result["start"]:result["end"]]
            dividends = frame.dividends.copy()
            dividends.iloc[0] = 0
            expected = (frame.close + dividends.cumsum()) / frame.close.iloc[0] * 100
            np.testing.assert_allclose(result["price_benchmarks"][ticker], expected)

    def test_cash_dividend_and_real_dollar_account_views(self):
        from backend.presentation import _backtest_block, apply_account_view
        result = calculate(dict(MAIN, end="2019-06-28", cashflow_enabled=True, cashflow_amount=100))
        cpi = json.loads((ROOT / "data/terminal.json").read_text())["macro"]["cpi"]
        for real in (False, True):
            block = _backtest_block(result)
            view = apply_account_view(block, {"reinvest_dividends": False, "inflation_adjusted": real}, cpi)
            nav = np.asarray(view["priceSpy"])
            account = view["viewAccounts"]["accounts"]["spy"]
            self.assertAlmostEqual(account["time_weighted_return_pct"], (nav[-1] / nav[0] - 1) * 100)
            annual = [row["spy"] for row in view["periodTables"]["annualRows"]]
            self.assertAlmostEqual(np.prod(1 + np.array(annual) / 100), nav[-1] / nav[0])
            nominal = result["price_cashflow_accounts"]["accounts"]["spy"]["total_inflows"]
            if real:
                self.assertLess(account["total_inflows"], nominal)
            else:
                self.assertAlmostEqual(account["total_inflows"], nominal)
