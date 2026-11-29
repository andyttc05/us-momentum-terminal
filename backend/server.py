"""Serve the compiled terminal and its analytical API on the same loopback port."""

import argparse
import errno
from hashlib import sha256
import json
import re
import sys
import subprocess
import threading
import time
import webbrowser
from .fixed import snapshot
from .live import Market
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, build_opener
from .research import ROOT, calculate
from .presentation import _backtest_block, apply_account_view

DIST = ROOT / "frontend/standalone"
PROJECT_ID = sha256(str(ROOT).encode()).hexdigest()[:16]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def json_response(self, body, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        """Always revalidate the shell so a rebuilt bundle is never left behind."""
        path = urlsplit(self.path).path
        if path == "/" or path.endswith(".html"):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        super().end_headers()

    def research_mode(self):
        return parse_qs(urlsplit(self.path).query).get("mode") == ["research"]

    def send_json(self, value, status=200):
        self.json_response(
            json.dumps(value, separators=(",", ":"), allow_nan=False).encode(), status
        )

    def do_GET(self):
        path = urlsplit(self.path).path
        market = self.server.market
        if path == "/api/status":
            self.send_json(dict(market.status(), project_id=PROJECT_ID))
        elif path == "/api/snapshot":
            if self.research_mode():
                self.json_response(snapshot())
            else:
                self.send_json(market.payload)
        elif re.fullmatch(r"/api/stock/[A-Z0-9.-]+", path):
            file = ROOT / "data/stocks" / (path.split("/")[-1] + ".json")
            if not self.research_mode() and market.bundle:
                detail = market.details.get(file.stem)
                self.send_json(
                    detail or {"detail": "Stock unavailable in the current universe."},
                    200 if detail else 404,
                )
            elif file.is_file():
                self.json_response(file.read_bytes())
            else:
                self.json_response(
                    b'{"detail":"Stock unavailable in this snapshot."}', 404
                )
        else:
            if path in (
                "/",
                "/overview",
                "/screener",
                "/portfolio",
                "/backtesting",
            ) or path.startswith("/stock/"):
                self.path = "/index.html"
            super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/refresh":
            self.server.market.start()
            self.send_json(self.server.market.status(), 202)
            return
        if path != "/api/backtest":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length < 16384:
                raise ValueError("Invalid request length.")
            config = json.loads(self.rfile.read(length))
            result = _backtest_block(
                calculate(
                    config, None if self.research_mode() else self.server.market.inputs
                )
            )
            apply_account_view(
                result, config, self.server.market.payload["macro"]["cpi"]
            )
            self.send_json(result)
        except (ValueError, TypeError) as exc:
            self.json_response(json.dumps({"detail": str(exc)}).encode(), 400)


def existing_terminal(url):
    """Recognize both the original local server and subsequent launches."""
    client = build_opener(ProxyHandler({}))
    try:
        with client.open(url + "/api/status", timeout=15) as response:
            if response.headers.get_content_type() != "application/json":
                return False
            stock = json.loads(response.read(1024 * 1024))
            return isinstance(stock, dict) and stock.get("project_id") == PROJECT_ID
    except (OSError, ValueError):
        return False


def open_terminal(url):
    """Open the default browser and report a failure instead of staying silent."""
    if sys.platform == "darwin":
        result = subprocess.run(
            ["/usr/bin/open", url], capture_output=True, check=False
        )
        if result.returncode == 0:
            return True
    try:
        if webbrowser.open(url):
            return True
    except Exception:
        pass
    print("The browser could not be opened automatically.", flush=True)
    print(f"Open this address in a browser instead: {url}", flush=True)
    print("Keep this window open while you use the terminal.", flush=True)
    return False


def open_when_ready(url, timeout=60.0):
    """Wait for the server to answer before handing the URL to the browser."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if existing_terminal(url):
            open_terminal(url)
            return
        time.sleep(0.2)
    open_terminal(url)


def main(open_browser=False, port=8787):
    url = f"http://127.0.0.1:{port}"
    if not (DIST / "index.html").exists():
        sys.exit("The frontend is missing. Run install.py first.")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE and existing_terminal(url):
            print(f"US Momentum Terminal is already running at {url}", flush=True)
            if open_browser:
                open_terminal(url)
            return
        if exc.errno == errno.EADDRINUSE and port == 8787:
            return main(open_browser, 8788)
        sys.exit(f"Cannot start US Momentum Terminal on port {port}. {exc}")
    with server:
        print("Loading the saved snapshot…", flush=True)
        server.market = Market(ROOT / "data/seed")
        print(f"Open {url} (Ctrl+C to stop).", flush=True)
        if open_browser:
            threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start US Momentum Terminal.")
    parser.add_argument(
        "--open", action="store_true", help="Open the terminal in the default browser."
    )
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    main(args.open, args.port)
