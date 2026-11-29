"""Rebuild the offline academic starting point."""
import json
from functools import lru_cache
from .research import MAIN, ROOT, calculate, screen
from .presentation import _backtest_block, _performance_payload

@lru_cache(maxsize=1)
def snapshot():
    payload = json.loads((ROOT / "data/terminal.json").read_text())
    ranked = screen(payload["stocks"])
    payload["portfolio"] = payload["portfolios"]["top100"]
    payload["backtest"] = {}
    for book in ("top100", "top20"):
        dataset = payload["datasets"][book]
        dataset.setdefault("portfolio", payload["portfolios"][book])
        dataset["liveSignals"]["rows"] = ranked
        result = calculate(dict(MAIN, portfolio=book))
        if not result["available"]:
            raise ValueError(result["reason"])
        payload["backtest"][book] = _backtest_block(result)
        performance = _performance_payload(result)
        payload["datasets"][book]["overview"]["performance"] = performance
    payload["overview"]["performance"] = payload["datasets"]["top100"]["overview"]["performance"]
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
