"""HTTP and source isolation checks with fictional quotes only."""

from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app import ASSETS, FeedController, make_server, wifi_address
from live_feed import FeedError, MAX_QUOTE_AGE


class FakeFeed:
    def __init__(self, key):
        if key == "BAD_TEST_VALUE":
            raise FeedError("Invalid test credential")

    def quote(self):
        stamp = datetime.now(timezone.utc).timestamp()
        return {"price": 4321.0, "provider_ts": stamp, "received_ts": stamp}

    def history(self, interval="1min", outputsize=1500):
        step = {"1min": 1, "15min": 15, "1h": 60}[interval]
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        end -= timedelta(minutes=end.minute % step)
        return [{"dt": end-timedelta(minutes=i*step), "open": 4320.0,
                 "high": 4322.0, "low": 4319.0, "close": 4321.0}
                for i in range(min(outputsize, 150), 0, -1)]


class LocalServerTests(unittest.TestCase):
    def setUp(self):
        self.controller = FeedController(factory=FakeFeed, poll_seconds=3600)
        self.server = make_server(0, self.controller)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, method="GET", payload=None, origin=None):
        headers = {}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = origin
        req = Request(self.url + path, data=body, method=method, headers=headers)
        try:
            with urlopen(req, timeout=5) as response:
                raw = response.read()
                return response.status, json.loads(raw) if response.headers["Content-Type"].startswith("application/json") else raw
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def test_clean_boot_and_original_chart_endpoints(self):
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Gold Radar", page)
        self.assertEqual(self.request("/healthz"), (200, {"status": "ready"}))
        code, feed = self.request("/api/feed")
        self.assertEqual(code, 200)
        self.assertEqual(feed["mode"], "disconnected")
        self.assertFalse(feed["configured"])
        self.assertEqual(self.request("/api/state")[0], 200)
        code, chart = self.request("/api/snr/candles?tf=1m")
        self.assertEqual(code, 200)
        self.assertEqual(chart["bars"], [])
        self.assertEqual(self.request("/api/feed", "POST", {"mode": "replay"})[0], 200)
        self.assertTrue(self.request("/api/snr/candles?tf=1m")[1]["bars"])
        self.assertEqual(self.request("/api/act", "POST", {"action": "replay_step"})[0], 200)
        for asset in ASSETS:
            self.assertEqual(self.request(asset)[0], 200, asset)
        for unsafe in ("/.env", "/data/state.json", "/../app.py", "/vendor/../../app.py"):
            self.assertEqual(self.request(unsafe)[0], 404)

    def test_live_switch_never_leaks_credentials_or_fictional_prices(self):
        self.request("/api/feed", "POST", {"mode": "replay"})
        replay = self.request("/api/state")[1]
        result, _ = self.request("/api/feed", "POST", {"mode": "live", "api_key": "BAD_TEST_VALUE"})
        self.assertEqual(result, 502)
        self.assertEqual(self.request("/api/feed")[1]["mode"], "replay")
        code, state = self.request("/api/feed", "POST", {"mode": "live", "api_key": "TEST_ONLY_VALUE"})
        self.assertEqual(code, 200)
        self.assertEqual(state["mode"], "live")
        live = self.request("/api/state")[1]
        self.assertNotIn("TEST_ONLY_VALUE", json.dumps(live))
        self.assertEqual(live["meta"]["snr_chart_price"], 4321.0)
        self.assertEqual(live["snr_zones"], [])
        bars = self.request("/api/snr/candles?tf=1m")[1]["bars"]
        self.assertGreater(len(bars), 100)
        self.assertTrue(all(row["low"] >= 4319 for row in bars))
        self.assertGreater(len(self.request("/api/snr/candles?tf=1h")[1]["bars"]), 100)
        self.assertEqual(self.request("/api/act", "POST", {"action": "replay_step"})[0], 400)
        code, _ = self.request("/api/feed", "POST", {"mode": "replay"})
        self.assertEqual(code, 200)
        restored = self.request("/api/state")[1]
        self.assertEqual(restored["meta"]["snr_chart_price"], replay["meta"]["snr_chart_price"])
        self.assertFalse(self.request("/api/feed")[1]["configured"])

    def test_freshness_limit_applies_between_polling_cycles(self):
        self.assertEqual(self.request("/api/feed", "POST", {"mode": "live", "api_key": "TEST_ONLY_VALUE"})[0], 200)
        with patch.object(self.controller._runtime, "_age", return_value=MAX_QUOTE_AGE-1):
            self.assertEqual(self.request("/api/feed")[1]["status"], "connected")
            self.assertEqual(self.request("/api/act", "POST", {"action": "snr_line_add", "price": 4322})[0], 200)
        with patch.object(self.controller._runtime, "_age", return_value=MAX_QUOTE_AGE+1):
            code, feed = self.request("/api/feed")
            self.assertEqual(code, 200)
            self.assertEqual(feed["status"], "waiting")
            self.assertEqual(feed["quoteMaxAgeSeconds"], MAX_QUOTE_AGE)
            self.assertEqual(self.request("/api/act", "POST", {"action": "snr_line_add", "price": 4323})[0], 400)
            self.assertEqual(self.request("/api/tv", "POST", {"action": "reload", "drawings": [{"id": "test", "type": "horizontal_line", "price": 4324}]})[0], 400)

    def test_poll_ignores_duplicate_provider_timestamp_and_evaluates_fresh_quote(self):
        class MutableFeed(FakeFeed):
            def __init__(self):
                self.stamp = float(int(time.time()) - 60)
                self.current = (2500, self.stamp)

            def quote(self):
                price, stamp = self.current
                return {"price": price, "provider_ts": stamp, "received_ts": time.time()}

        provider = MutableFeed()
        feed = FeedController(factory=lambda key: provider, poll_seconds=.04)

        def wait_for(predicate):
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if predicate():
                    return
                time.sleep(.01)
            self.fail("Live controller did not reach the expected state.")

        try:
            feed.configure({"mode": "live", "api_key": "TEST_ONLY_VALUE"})
            feed.action({"action": "snr_add", "low": 2503, "high": 2504})
            provider.current = (2505, provider.stamp)
            wait_for(lambda: feed.status()["status"] == "waiting")
            self.assertEqual(feed.state()["meta"]["snr_chart_price"], 2500)
            self.assertEqual(feed.state()["snr_hit_seq"], 0)
            provider.current = (2505, provider.stamp + 60)
            wait_for(lambda: feed.state()["meta"]["snr_chart_price"] == 2505)
            self.assertEqual(feed.state()["snr_hit_seq"], 1)
            wait_for(lambda: feed.status()["status"] == "waiting")
            self.assertEqual(feed.state()["snr_hit_seq"], 1)
            feed.configure({"mode": "replay"})
            self.assertEqual(feed.state()["meta"]["snr_chart_price"], 2500)
            self.assertEqual(feed.state()["snr_hit_seq"], 0)
        finally:
            feed.close()

    def test_stream_fresh_ticks_drive_real_alert_engine_and_stop_on_switch(self):
        class StreamFeed(FakeFeed):
            def stream(self, on_quote, on_status, stop_event):
                self.callback = on_quote
                self.stop = stop_event
                on_status("streaming")
                stop_event.wait(2)

        provider = StreamFeed("TEST_ONLY_VALUE")
        feed = FeedController(factory=lambda key: provider, poll_seconds=3600)
        try:
            feed.configure({"mode": "live", "api_key": "TEST_ONLY_VALUE"})
            deadline = time.monotonic() + 2
            while not hasattr(provider, "callback") and time.monotonic() < deadline:
                time.sleep(.01)
            feed.action({"action": "snr_line_add", "price": 4322})
            stamp = feed.state()["meta"]["last_data"] + 1
            provider.callback({"price": 4323, "provider_ts": stamp})
            self.assertEqual(feed.state()["snr_hit_seq"], 1)
            provider.callback({"price": 4324, "provider_ts": stamp})
            self.assertEqual(feed.state()["meta"]["live_price"], 4324)
            feed.configure({"mode": "disconnected"})
            self.assertTrue(provider.stop.is_set())
            provider.callback({"price": 4325, "provider_ts": stamp+1})
            self.assertIsNone(feed.state()["meta"]["live_price"])
        finally:
            feed.close()

    def test_historical_chart_available_without_a_fresh_quote(self):
        class ClosedMarketFeed(FakeFeed):
            def quote(self):
                raise FeedError("No current quote")
        feed = FeedController(factory=ClosedMarketFeed, poll_seconds=3600)
        try:
            result = feed.configure({"mode": "live", "api_key": "TEST_ONLY_VALUE"})
            self.assertEqual(result["status"], "waiting")
            self.assertGreater(len(feed.candles("1m")["bars"]), 100)
            self.assertEqual(feed.macd_state()["alerts"], [])
            with self.assertRaises(ValueError):
                feed.action({"action": "snr_line_add", "price": 4322})
        finally:
            feed.close()

    def test_macd_and_tradingview_http_actions(self):
        self.request("/api/feed", "POST", {"mode": "replay"})
        code, _ = self.request("/api/macd/action", "POST", {"action": "test_setup"})
        self.assertEqual(code, 200)
        self.assertTrue(self.request("/api/macd/state")[1]["alerts"][0]["is_test"])
        self.assertEqual(self.request("/api/tv", "POST", {"action": "configure", "chart_url": "https://www.tradingview.com/chart/"})[0], 200)
        code, result = self.request("/api/tv", "POST", {"action": "reload", "drawings": [{"id": "fixture", "type": "horizontal_line", "price": 2504}]})
        self.assertEqual(code, 200)
        self.assertEqual(result["imported"], 1)

    def test_open_page_hears_about_changes_and_asks_for_new_candles_only(self):
        with urlopen(self.url + "/api/live", timeout=5) as live:
            self.assertEqual(live.headers["Content-Type"], "text/event-stream")
            first = live.readline()
            self.assertTrue(first.startswith(b"data: "))
            live.readline()
            self.request("/api/feed", "POST", {"mode": "replay"})
            self.assertNotEqual(live.readline(), first)
        bars = self.request("/api/snr/candles?tf=1m")[1]["bars"]
        self.request("/api/act", "POST", {"action": "replay_step"})
        fresh = self.request(f"/api/snr/candles?tf=1m&since={bars[-1]['time']}")[1]["bars"]
        self.assertEqual([row["time"] for row in fresh], [bars[-1]["time"], bars[-1]["time"] + 60])
        for bad in ("-1", "x", "1e9", "\u0661"):
            self.assertEqual(self.request(f"/api/snr/candles?since={quote(bad)}")[0], 400)

    def test_risk_reward_tool_needs_a_fresh_quote(self):
        self.request("/api/feed", "POST", {"mode": "live", "api_key": "TEST_ONLY_VALUE"})
        now = datetime.now(timezone.utc)
        tool = {"action": "snr_rr_add", "entry": 4321, "stop": 4319, "from": now.isoformat(),
                "until": (now + timedelta(minutes=5)).isoformat()}
        with patch.object(self.controller._runtime, "_age", return_value=MAX_QUOTE_AGE+1):
            self.assertEqual(self.request("/api/act", "POST", tool)[0], 400)
        self.assertEqual(self.request("/api/act", "POST", tool)[0], 200)
        self.assertEqual(self.request("/api/state")[1]["snr_rr"][0]["target"], 4324)

    def test_second_copy_cannot_take_over_the_port(self):
        with self.assertRaises(OSError):
            make_server(self.server.server_port)

    def test_live_drawings_survive_a_restart_without_the_key(self):
        with tempfile.TemporaryDirectory() as folder:
            file, prices = Path(folder) / "data" / "drawings.json", [4321.0]

            class Feed(FakeFeed):
                def quote(self):
                    return {**super().quote(), "price": prices[0]}

            def start():
                controller = FeedController(factory=Feed, poll_seconds=3600, saved=file)
                self.addCleanup(controller.close)
                return controller
            first = start()
            first.configure({"mode": "replay"})
            first.action({"action": "snr_line_add", "price": 2503})
            self.assertFalse(file.exists())                         # the demo leaves nothing behind
            first.configure({"mode": "live", "api_key": "SECRET_TEST_VALUE"})
            first.action({"action": "snr_add", "low": 4325, "high": 4326})
            first.action({"action": "snr_line_add", "price": 4300})
            first.action({"action": "snr_auto_kind", "kind": "line", "on": False})
            first.close()
            self.assertNotIn("SECRET", file.read_text("utf-8"))
            prices[0] = 4330.0                                      # crossed the zone while the app was closed
            second = start()
            second.configure({"mode": "live", "api_key": "SECRET_TEST_VALUE"})
            state = second.state()
            self.assertEqual([e["zone_id"] for e in state["alert_history"]], [1])
            self.assertEqual((len(state["snr_lines"]), state["snr_auto_kinds"]), (1, ["breakout", "zone"]))
            self.assertEqual(second.action({"action": "snr_line_add", "price": 4400})["id"], 3)
            second.close()
            third = start()
            third.configure({"mode": "live", "api_key": "SECRET_TEST_VALUE"})
            self.assertEqual(third.state()["alert_history"], [])    # a used zone stays used
            third.close()
            for broken in ("", "[]", "{}", '{"zones": 1}', file.read_text("utf-8").replace('"zones": [', '"zones": 5, "x": [')):
                file.write_text(broken, "utf-8")
                fourth = start()
                fourth.configure({"mode": "live", "api_key": "SECRET_TEST_VALUE"})
                self.assertEqual(fourth.state()["snr_zones"], [])
                fourth.close()

    def test_phone_needs_the_code_and_never_sends_a_key(self):
        address = wifi_address()
        server = make_server(0, FeedController(factory=FakeFeed, poll_seconds=3600), address)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port, code = server.server_port, server.phone_code

        def ask(path, method="GET", payload=None, **headers):
            connection = HTTPConnection(address, port, timeout=5)
            if payload is not None:
                headers |= {"Content-Type": "application/json", "Origin": f"http://{address}:{port}"}
            connection.request(method, path, json.dumps(payload) if payload is not None else None, headers)
            answer = connection.getresponse()
            body = answer.read()
            connection.close()
            return answer.status, answer.headers, body
        for headers in ({}, {"Cookie": "radar=None"}, {"Cookie": "radar="}, {"Host": f"127.0.0.1:{port}"}):
            self.assertEqual(ask("/api/state", **headers)[0], 403)
        self.assertEqual(ask("/00000000")[0], 403)
        status, headers, _ = ask(f"/{code}")
        cookie = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        self.assertEqual((status, headers["Location"]), (303, "/"))
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(ask("/", **cookie)[0], 200)
        self.assertEqual(ask("/", Host=f"evil.example:{port}", **cookie)[0], 403)
        self.assertEqual(ask("/api/feed", "POST", {"mode": "replay"}, **cookie)[0], 200)
        self.assertEqual(ask("/api/act", "POST", {"action": "replay_step"}, **cookie)[0], 200)
        self.assertEqual(ask("/api/feed", "POST", {"mode": "live", "api_key": "TEST_ONLY_VALUE"}, **cookie)[0], 403)
        with self.assertRaises(OSError):                            # without --phone nobody else can even connect
            HTTPConnection(address, self.server.server_port, timeout=2).connect()

    def test_reject_cross_origin_configuration(self):
        code, _ = self.request("/api/feed", "POST", {"mode": "live", "api_key": "TEST_ONLY_VALUE"},
                               origin="https://example.invalid")
        self.assertEqual(code, 403)
        self.assertFalse(self.request("/api/feed")[1]["configured"])


if __name__ == "__main__":
    unittest.main()
