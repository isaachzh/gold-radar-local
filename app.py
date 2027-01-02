"""Gold Radar local dashboard with replay and optional user-supplied market data."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
from socketserver import TCPServer
import threading
import time
from urllib.parse import parse_qs, urlsplit
import webbrowser

from radar_runtime import RadarRuntime
from macd_runtime import MacdRuntime, SCAN_TFS
from live_feed import FeedError, TwelveDataFeed, MAX_QUOTE_AGE
from tv_bridge import TradingViewBridge

WEB = Path(__file__).resolve().parent / "web"
MAX_BODY = 32768
POLL_SECONDS = 120
KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".png": "image/png"}
ASSETS = {"/": "index.html", **{f"/{name}": name for name in (
    "index.html", "style.css", "icon.png", "app.js", "chart.js", "drawing.js", "colors.js", "macd.js", "util.js",
    "vendor/lightweight-charts.js")}}


class FeedController:
    """Keep live records and fictional replay records in separate, in-memory runtimes."""

    def __init__(self, factory=TwelveDataFeed, poll_seconds=POLL_SECONDS, saved=None):
        self._saved = saved                   # file for the live drawings, None = forget them
        self._saved_shape = None
        self._factory = factory
        self.tv = TradingViewBridge()
        self._poll_seconds = poll_seconds
        self._lock = threading.RLock()
        self._connecting = threading.Lock()
        self._stopped = threading.Event()
        self._replay = RadarRuntime(replay=True)
        self._replay_macd = MacdRuntime()
        self._runtime = RadarRuntime(replay=False)
        self._macd = MacdRuntime()
        self._mode = "disconnected"
        self._provider = None
        self._generation = 0
        self._last_provider_ts = None
        self._last_provider_price = None
        self._stream_stop = None
        self._stream_state = "off"
        self._last_stream_received = 0.0
        self.revision = 0                     # goes up with every change an open page should hear about
        self._status = "disconnected"
        self._message = "Connect your Twelve Data key to load the XAU/USD chart."
        self._worker = threading.Thread(target=self._poll, daemon=True)
        self._worker.start()

    def status(self):
        with self._lock:
            expired = self._mode == "live" and self._status == "connected" and not self._fresh_quote()
            return {
                "mode": self._mode,
                "configured": self._provider is not None,
                "status": "waiting" if expired else self._status,
                "message": "Waiting for a fresh live quote." if expired else self._message,
                "cadenceSeconds": self._poll_seconds,
                "quoteMaxAgeSeconds": MAX_QUOTE_AGE,
                "stream": self._stream_state,
            }

    def _fresh_quote(self):
        age = self._runtime._age()
        return (self._mode == "live" and self._status == "connected"
                and age is not None and age <= MAX_QUOTE_AGE)

    def configure(self, payload):
        mode = payload.get("mode")
        if mode in ("replay", "disconnected"):
            with self._lock:
                self._stop_stream()
                self._generation += 1
                self._provider = None
                self._runtime = self._replay if mode == "replay" else RadarRuntime(replay=False)
                self._macd = self._replay_macd if mode == "replay" else MacdRuntime()
                self._mode = mode
                self._last_provider_ts = None
                self._last_provider_price = None
                self.revision += 1
                self._status = mode
                self._message = ("Fictional replay. No API key or internet connection needed." if mode == "replay"
                                 else "Connect your Twelve Data key to load the XAU/USD chart.")
                self._update_macd()
            return self.status()
        if mode != "live":
            raise ValueError("Choose Replay or Live.")
        key = payload.get("api_key")
        if not isinstance(key, str) or not key.strip() or len(key) > 256:
            raise ValueError("Enter your own Twelve Data API key.")
        if not self._connecting.acquire(blocking=False):
            raise ValueError("A live connection check is already running.")
        try:
            with self._lock:
                generation = self._generation
            # Authenticate and load real historical OHLC before changing the visible mode.
            provider = self._factory(key.strip())
            runtime = RadarRuntime(replay=False)
            runtime.load_history(provider.history())
            for interval, tf, count in (("15min", "15m", 1500), ("1h", "1h", 5000)):
                try:
                    runtime.load_history(provider.history(interval=interval, outputsize=count), tf)
                except FeedError:
                    # Minute history is still usable if larger intervals are unavailable on this plan.
                    pass
            self._load_drawings(runtime)
            stamp = None
            try:
                quote = provider.quote()
                stamp = float(quote["provider_ts"])
                runtime.advance_price(quote["price"], datetime.fromtimestamp(stamp, timezone.utc))
            except FeedError:
                # A valid historical chart remains available when the market is closed.
                pass
            with self._lock:
                if generation != self._generation or self._stopped.is_set():
                    raise ValueError("The live connection check was cancelled.")
                self._stop_stream()
                self._generation += 1
                self._provider = provider
                self._runtime = runtime
                self._macd = MacdRuntime()
                self._mode = "live"
                self.revision += 1
                self._last_provider_ts = stamp
                self._last_provider_price = runtime.price if stamp is not None else None
                self._status = "connected" if stamp is not None else "waiting"
                self._message = ("Live XAU/USD quote received. Polling every two minutes." if stamp is not None
                                 else "Historical chart loaded. Waiting for a fresh live quote.")
                self._update_macd()
                self._save_drawings()
                if hasattr(provider, "stream"):
                    self._start_stream(provider, self._generation)
            return self.status()
        finally:
            self._connecting.release()

    def _load_drawings(self, runtime):
        try:
            runtime.restore(json.loads(self._saved.read_text("utf-8")))
        except (AttributeError, OSError, ValueError, KeyError, TypeError):
            pass                              # nothing saved yet, or not readable: start empty

    def _save_drawings(self):
        """Write the live drawings when one of them changes, not for every new price."""
        if self._saved is None or self._mode != "live":
            return
        text = json.dumps(self._runtime.drawings())
        shape = re.sub(r'"(last|last_price|mark)": [^,}]+', "", text)
        if shape == self._saved_shape:
            return
        try:
            self._saved.parent.mkdir(exist_ok=True)
            fresh = self._saved.with_suffix(".new")
            fresh.write_text(text, "utf-8")
            os.replace(fresh, self._saved)
            self._saved_shape = shape
        except OSError:
            pass                              # a folder without write access: drawings last until the app closes

    def _update_macd(self):
        runtime = self._runtime
        # 500 candles are plenty for the slowest average (104) to settle.
        self._macd.update({tf: runtime._bars_at(tf, last=500)[-500:] for tf in SCAN_TFS}, runtime.now,
                          runtime.price, evaluate=self._mode == "replay" or self._fresh_quote())

    def _stop_stream(self):
        if self._stream_stop is not None:
            self._stream_stop.set()
        self._stream_stop = None
        self._stream_state = "off"
        self._last_stream_received = 0.0

    def _accept_quote(self, quote, generation, *, streaming=False):
        stamp, price = float(quote["provider_ts"]), float(quote["price"])
        with self._lock:
            if self._generation != generation or self._stopped.is_set():
                return
            if (not streaming and self._stream_state == "streaming" and self._last_stream_received
                    and time.monotonic() - self._last_stream_received < 150 and self._fresh_quote()):
                return
            prior = self._last_provider_ts
            if prior is not None and (stamp < prior or (stamp == prior and
                    (not streaming or price == self._last_provider_price))):
                if not streaming:
                    self._status = "waiting"
                    self._message = "No newer provider timestamp. Waiting for a fresh quote."
                return
            self._runtime.advance_price(price, datetime.fromtimestamp(stamp, timezone.utc),
                                        allow_same_timestamp=streaming)
            self._last_provider_ts, self._last_provider_price = stamp, price
            self.revision += 1
            self._status = "connected"
            self._message = "Live XAU/USD stream received." if streaming else "Live XAU/USD quote received (REST polling)."
            if streaming:
                self._last_stream_received = time.monotonic()
            self._update_macd()
            self._save_drawings()

    def _start_stream(self, provider, generation):
        stop = threading.Event()
        self._stream_stop = stop
        self._stream_state = "connecting"

        def status(value):
            with self._lock:
                if generation == self._generation and not stop.is_set():
                    self._stream_state = value

        def run():
            try:
                provider.stream(lambda quote: self._accept_quote(quote, generation, streaming=True), status, stop)
            finally:
                status("unavailable")

        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        history_at = 0.0
        history_generation = -1
        while not self._stopped.wait(self._poll_seconds):
            with self._lock:
                provider = self._provider
                generation = self._generation
                stream_fresh = (self._stream_state == "streaming" and self._last_stream_received
                                and time.monotonic() - self._last_stream_received < 150 and self._fresh_quote())
            if provider is None:
                continue
            try:
                if not stream_fresh:
                    self._accept_quote(provider.quote(), generation)
            except (FeedError, ValueError, OverflowError, KeyError, TypeError):
                with self._lock:
                    if (self._generation == generation and
                            (self._stream_state != "streaming" or time.monotonic() - self._last_stream_received >= 150)):
                        self._status = "unavailable"
                        self._message = "Live quote unavailable. No new alert evaluation until a fresh quote arrives."
            if history_generation != generation:
                history_generation, history_at = generation, time.monotonic()
            if time.monotonic() - history_at >= 1200:
                history_at = time.monotonic()
                try:
                    rows = provider.history(outputsize=25)
                    with self._lock:
                        if self._generation == generation:
                            self._runtime.load_history(rows)
                            self._update_macd()
                except FeedError:
                    pass

    def state(self):
        with self._lock:
            result = self._runtime.state()
            result["mode"] = result["meta"]["mode"] = self._mode
            result["feed_setup"] = self.status()
            result["session"] = self._generation      # another number = other prices: the page starts its chart anew
            return result

    def candles(self, tf, since=0):
        with self._lock:
            return self._runtime.candles(tf, since)

    def tv_action(self, payload):
        with self._lock:
            if payload.get("action") == "configure":
                return self.tv.configure(payload)
            if payload.get("action") == "reload":
                if self._mode != "replay" and not self._fresh_quote():
                    raise ValueError("Wait for a fresh live quote before loading alert levels.")
                self.revision += 1
                result = self.tv.reload(self._runtime, payload)
                self._save_drawings()
                return result
            raise ValueError("Choose a TradingView action.")

    def macd_state(self):
        with self._lock:
            return self._macd.state()

    def macd_action(self, payload):
        with self._lock:
            self.revision += 1
            return self._macd.action(payload)

    def action(self, payload):
        with self._lock:
            name = payload.get("action")
            if not isinstance(name, str):
                raise ValueError("Choose an action.")
            if self._mode != "replay" and name.startswith("replay_"):
                raise ValueError("Return to Replay to use fictional prices.")
            if (self._mode != "replay" and not self._fresh_quote() and
                    name in ("snr_add", "snr_line_add", "snr_redraw", "snr_line_move", "snr_resume", "snr_line_resume",
                             "snr_rearm", "snr_rr_add", "snr_rr_move")):
                raise ValueError("Wait for a fresh live quote before arming or editing an alert.")
            result = self._runtime.action(payload)
            self.revision += 1
            if name.startswith("replay_"):
                if name == "replay_reset":
                    self._generation += 1
                    self._macd = self._replay_macd = MacdRuntime()
                self._update_macd()
            self._save_drawings()
            return result

    def close(self):
        self._stopped.set()
        with self._lock:
            self._stop_stream()
            self._generation += 1
            self._provider = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Do not write browser or provider activity, headers or keys to disk.
        pass

    def reply(self, status, kind, content):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                         "connect-src 'self'; object-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data):
        self.reply(status, "application/json; charset=utf-8",
                   json.dumps(data, ensure_ascii=True, allow_nan=False).encode("utf-8"))

    def local(self):
        return self.client_address[0] == "127.0.0.1"

    def knows_code(self):
        wanted = f"radar={self.server.phone_code}".encode()
        return bool(self.server.phone_code) and any(
            hmac.compare_digest(part.strip().encode(), wanted) for part in self.headers.get("Cookie", "").split(";"))

    def refuse(self):
        return self.send_json(403, {"error": "Open the app using its loopback URL." if self.local()
                                    else "Open the phone address that the computer shows."})

    def allowed(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        if not self.local() and not self.knows_code():
            return False
        cross_site = self.headers.get("Sec-Fetch-Site") == "cross-site"
        navigation = (
            self.command == "GET" and self.headers.get("Sec-Fetch-Mode") == "navigate"
            and urlsplit(self.path).path in {"/", "/index.html"}
        )
        names = {"localhost", "127.0.0.1", self.server.phone_address or "localhost"}
        return (
            host in {f"{name}:{port}" for name in names}
            and self.headers.get("Origin") in {None, f"http://{host}"}
            and (not cross_site or navigation)
        )

    def stream(self):
        """Server-sent events: one short line whenever something changed, so an open page never has to guess."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        controller, seen, quiet = self.server.controller, None, 0
        try:
            while not controller._stopped.wait(.1):
                quiet += 1
                if controller.revision != seen:
                    seen, quiet = controller.revision, 0
                    self.wfile.write(f"data: {seen}\n\n".encode())
                elif quiet >= 100:                # now and then, to notice a closed page
                    quiet = 0
                    self.wfile.write(b": still here\n\n")
        except OSError:
            pass
        self.close_connection = True

    def do_GET(self):
        code = self.server.phone_code
        if code and hmac.compare_digest(self.path.encode(), f"/{code}".encode()):
            self.send_response(303)           # the address typed on the phone: from now on it knows the code
            self.send_header("Set-Cookie", f"radar={code}; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self.allowed():
            return self.refuse()
        route = urlsplit(self.path)
        controller = self.server.controller
        if route.path in ASSETS:
            target = WEB / ASSETS[route.path]
            return self.reply(200, KINDS[target.suffix], target.read_bytes())
        try:
            if route.path == "/healthz":
                return self.send_json(200, {"status": "ready"})
            if route.path == "/api/state":
                return self.send_json(200, controller.state())
            if route.path == "/api/feed":
                return self.send_json(200, controller.status())
            if route.path == "/api/tv":
                return self.send_json(200, controller.tv.status())
            if route.path == "/api/macd/state":
                return self.send_json(200, controller.macd_state())
            if route.path == "/api/snr/candles":
                query = parse_qs(route.query)
                since = query.get("since", ["0"])[0]
                if not re.fullmatch(r"\d{1,12}", since, re.ASCII):
                    raise ValueError("Choose a valid time.")
                return self.send_json(200, controller.candles(query.get("tf", ["1m"])[0], int(since)))
            if route.path == "/api/live":
                return self.stream()
            return self.send_json(404, {"error": "Page unavailable."})
        except ValueError as exc:
            return self.send_json(400, {"error": str(exc)})

    def do_POST(self):
        if not self.allowed():
            return self.refuse()
        route = urlsplit(self.path).path
        if route not in {"/api/act", "/api/feed", "/api/tv", "/api/macd/action"}:
            return self.send_json(404, {"error": "Route unavailable."})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Expected JSON."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                return self.send_json(413, {"error": "Request is too large or empty."})
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object.")
            controller = self.server.controller
            if route == "/api/feed" and "api_key" in payload and not self.local():
                return self.send_json(403, {"ok": False, "error": "Enter the key on the computer that runs Gold Radar."})
            if route == "/api/feed":
                result = controller.configure(payload)
            elif route == "/api/tv":
                result = controller.tv_action(payload)
            elif route == "/api/macd/action":
                result = controller.macd_action(payload)
            else:
                result = controller.action(payload)
            return self.send_json(200, result)
        except FeedError as exc:
            # FeedError contains only our adapter's fixed user-facing messages.
            return self.send_json(502, {"ok": False, "error": str(exc)})
        except (ValueError, OverflowError, RecursionError, TypeError) as exc:
            message = str(exc) if type(exc) is ValueError and route != "/api/feed" else "Check the submitted settings or values."
            return self.send_json(400, {"ok": False, "error": message})


class RadarServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    phone_address = phone_code = None         # set when a phone in the same Wi-Fi may open the page

    def server_bind(self):
        if os.name == "nt":                   # Windows would let a second copy start on the same port
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)           # HTTPServer would also look up this computer's name: slow on a Mac
        self.server_name, self.server_port = self.server_address

    def server_close(self):
        controller = getattr(self, "controller", None)
        if controller is not None:
            controller.close()
        super().server_close()


def make_server(port=8765, controller=None, phone_address=None):
    server = RadarServer(("0.0.0.0" if phone_address else "127.0.0.1", port), Handler)
    if phone_address:
        server.phone_address, server.phone_code = phone_address, secrets.token_hex(4)
    server.controller = controller or FeedController()
    return server


def wifi_address():
    """This computer's address in its own network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return probe.getsockname()[0]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Run Gold Radar locally.")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--open", action="store_true")
    cli.add_argument("--phone", action="store_true", help="also show the page to your phone in the same Wi-Fi")
    args = cli.parse_args()
    try:
        address = wifi_address() if args.phone else None
    except OSError:
        sys.exit("No network found. Connect this computer to your Wi-Fi first.")
    try:
        running = make_server(args.port, FeedController(saved=Path(__file__).with_name("data") / "drawings.json"), address)
    except OSError:
        sys.exit(f"Port {args.port} is in use. If Gold Radar is already running, open http://127.0.0.1:{args.port}\n"
                 f"Otherwise start it on another port: python app.py --port {args.port + 1} --open")
    with running as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Gold Radar Local: {url}", flush=True)
        if args.phone:
            print(f"On your phone, in the same Wi-Fi: http://{address}:{server.server_port}/{server.phone_code}", flush=True)
        if args.open:
            threading.Timer(.5, webbrowser.open, args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
