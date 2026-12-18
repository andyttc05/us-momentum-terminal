"""Re-use only the complete production bundle on frontend-only deployments."""

import argparse
import json
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from export_static import DEFAULT_OUTPUT, _publish_directory, validate_static_directory

BASE = "https://andyttc05.github.io/us-momentum-terminal/data/"
BOOKS = ("top100", "top20")
FREQUENCIES = ("monthly", "quarterly", "semiannual", "annual")


def fetch(name):
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))))
        response = session.get(BASE + name, timeout=(10, 90), headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        return response.content


def validate_archive(directory):
    manifest = json.loads((directory / "manifest.json").read_bytes())
    payload = json.loads((directory / "publication.json").read_bytes())
    meta = payload["meta"]
    tickers = manifest["stockTickers"]
    if (manifest["asOf"] != meta["as_of"] or manifest["generatedAt"] != meta["generated_at"]
            or manifest["universeVersion"] != meta["universe_version"]
            or manifest["exportedAt"] != meta["staticSnapshot"]["exportedAt"]
            or sorted(tickers) != sorted(row["ticker"] for row in payload["stocks"])
            or len(set(tickers)) != len(tickers)):
        raise ValueError("Mixed or incomplete publication")
    for ticker in tickers:
        if not re.fullmatch(r"[A-Z0-9.-]+", ticker):
            raise ValueError("Invalid ticker")
        detail = json.loads((directory / "stocks" / f"{ticker}.json").read_bytes())
        if detail["ticker"] != ticker or detail["_snapshot"] != manifest["generatedAt"]:
            raise ValueError("Stock detail belongs to a different snapshot")
    schedules = {}
    for book in BOOKS:
        schedules[book] = {}
        for frequency in FREQUENCIES:
            name = f"backtests/{book}/{frequency}.json"
            if manifest["backtestFiles"][book][frequency] != "data/" + name:
                raise ValueError("Unexpected backtest path")
            block = json.loads((directory / name).read_bytes())
            if block.get("available") and len(block["dates"]) != len(block["strategy"]):
                raise ValueError("Misaligned backtest")
            schedules[book][frequency] = block
    errors = validate_static_directory(directory, max_as_of_age_days=10, min_stock_ratio=0.95,
                                       archived_schedules=schedules)
    if errors:
        raise ValueError(", ".join(errors))
    print("Verified archived publication through", manifest["asOf"], "original dates preserved")


def restore(output):
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "data"
        stage.mkdir()
        manifest = fetch("manifest.json")
        (stage / "manifest.json").write_bytes(manifest)
        tickers = json.loads(manifest)["stockTickers"]
        if not tickers or not all(re.fullmatch(r"[A-Z0-9.-]+", t) for t in tickers):
            raise ValueError("Invalid production manifest")
        names = ["publication.json", "backtest-inputs.json",
                 *(f"backtests/{b}/{f}.json" for b in BOOKS for f in FREQUENCIES),
                 *(f"stocks/{t}.json" for t in tickers)]

        def download(name):
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(fetch(name))

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(download, names))
        if fetch("manifest.json") != manifest:
            raise ValueError("Production changed during recovery")
        validate_archive(stage)
        _publish_directory(stage, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    if args.restore:
        restore(args.output)
    else:
        validate_archive(args.output)
