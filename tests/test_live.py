"""Data mode boundaries, completed sessions and preservation of a valid publication."""

import gzip
import json
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from backend import live
from backend.yahoo import expected_session


class LiveDataTests(unittest.TestCase):
    def test_holiday_and_early_close(self):
        for hour, expected in [(16, "2025-11-26"), (19, "2025-11-28")]:
            self.assertEqual(
                expected_session(datetime(2025, 11, 28, hour, tzinfo=timezone.utc)),
                expected,
            )

    def test_failed_refresh_preserves_cache_and_payload(self):
        market = object.__new__(live.Market)
        market.lock = live.Lock()
        market.job = {"state": "Updating"}
        market.bundle = {
            "bars": {"SPY": {"dates": ["2025-11-26"]}},
            "time": "last success",
        }
        market.payload = {"meta": {"as_of": "2025-11-26"}}
        with patch.object(
            live, "download", side_effect=RuntimeError("Failed to connect")
        ):
            market.refresh()
        self.assertEqual(market.job["state"], "Offline")
        self.assertEqual(market.bundle["time"], "last success")
        self.assertEqual(market.payload["meta"]["as_of"], "2025-11-26")

    def wait_until_settled(self, market, timeout=15.0):
        """The portfolio books are rebuilt off the main thread by design."""
        deadline = time.time() + timeout
        while market.job["state"] == "Updating" and time.time() < deadline:
            time.sleep(0.02)
        return market.job["state"]

    def test_corrupt_cache_still_allows_fixed_research(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "market.json.gz"
            cache.write_bytes(b"invalid")
            fixed = {"meta": {"as_of": "2026-11-18"}}
            with (
                patch.object(live, "CACHE", cache),
                patch.object(live, "PAYLOAD_CACHE", Path(folder) / "payload.json.gz"),
                patch.object(live, "snapshot", return_value=json.dumps(fixed)),
            ):
                market = live.Market()
                self.assertEqual(market.payload, fixed)
                self.assertEqual(self.wait_until_settled(market), "Refresh failed")
            self.assertIsNone(market.bundle)

    def test_prepared_payload_paints_before_the_books_are_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "payload.json.gz"
            with gzip.open(saved, "wt") as handle:
                json.dump({"meta": {"as_of": "2026-11-24"}}, handle)
            with (
                patch.object(live, "CACHE", Path(folder) / "absent.json.gz"),
                patch.object(live, "PAYLOAD_CACHE", saved),
                patch.object(
                    live, "snapshot", side_effect=AssertionError("rebuilt the payload")
                ),
            ):
                market = live.Market()
            self.assertEqual(market.payload["meta"]["as_of"], "2026-11-24")
            self.assertIsNone(market.bundle)
