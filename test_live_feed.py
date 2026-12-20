"""Twelve Data adapter tests use local fixtures and a fake HTTP client."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
import threading
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
import unittest
from unittest.mock import patch

from live_feed import (
    FeedError, MAX_HISTORY_RESPONSE_BYTES, MAX_QUOTE_AGE, MAX_RESPONSE_BYTES,
    TIMEOUT, TwelveDataFeed, _NoRedirect,
)


NOW = 1_800_000_000.0
KEY = "FICTIONAL_TEST_CREDENTIAL"


class FakeOpener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        if isinstance(value, bytes):
            return io.BytesIO(value)
        return io.BytesIO(json.dumps(value).encode())


def sample(**changes):
    # The opening timestamp is deliberately different from the quote timestamp.
    result = {
        "symbol": "XAU/USD",
        "currency": "USD",
        "close": "2640.50",
        "timestamp": int(NOW) - 60,
        "last_quote_at": int(NOW) - 10,
        "is_market_open": True,
    }
    result.update(changes)
    return result


def candle(timestamp, **changes):
    result = {
        "datetime": datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "open": "2639.01", "high": "2641.12", "low": "2638.09", "close": "2640.50",
    }
    result.update(changes)
    return result


def history(*bars, **changes):
    result = {
        "meta": {"symbol": "XAU/USD", "interval": "1min", "currency_base": "Gold Spot",
                 "currency_quote": "US Dollar", "type": "Physical Currency"},
        "values": list(bars),
        "status": "ok",
    }
    result.update(changes)
    return result


def tick(**changes):
    result = {"event": "price", "symbol": "XAU/USD", "currency": "USD",
              "currency_base": "Gold Spot", "currency_quote": "US Dollar",
              "type": "Physical Currency", "timestamp": NOW - 1, "price": 2640.5}
    result.update(changes)
    return result


class FakeSocket:
    def __init__(self, *messages):
        self.messages = list(messages)
        self.sent = []
        self.closed = False

    def send(self, message):
        self.sent.append(json.loads(message))

    def settimeout(self, seconds):
        self.timeout = seconds

    def recv(self):
        value = self.messages.pop(0)
        if isinstance(value, Exception):
            raise value
        return json.dumps(value)

    def close(self, timeout):
        self.closed = True


class FakeStreamConnector:
    def __init__(self, *sockets):
        self.sockets = list(sockets)
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.sockets.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class ImmediateRetryEvent(threading.Event):
    def wait(self, timeout):
        return self.is_set()


class LiveFeedTests(unittest.TestCase):
    def feed(self, *responses):
        opener = FakeOpener(*responses)
        return TwelveDataFeed(KEY, opener=opener, clock=lambda: NOW), opener

    def test_fixed_request_and_fresh_quote(self):
        adapter, opener = self.feed(sample())
        self.assertEqual(adapter.quote(), {
            "price": 2640.5, "provider_ts": NOW - 10, "received_ts": NOW,
        })
        req, timeout = opener.calls[0]
        url = urlsplit(req.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ("https", "api.twelvedata.com", "/quote"))
        self.assertEqual(parse_qs(url.query), {
            "symbol": ["XAU/USD"], "interval": ["1min"], "timezone": ["UTC"],
        })
        self.assertEqual(req.get_header("Authorization"), "apikey " + KEY)
        self.assertNotIn(KEY, req.full_url)
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(timeout, TIMEOUT)

    def test_prefers_update_timestamp_and_rejects_only_open_timestamp(self):
        adapter, _ = self.feed(sample(last_update_at=int(NOW) - 2))
        self.assertEqual(adapter.quote()["provider_ts"], NOW - 2)
        adapter, _ = self.feed(sample(last_quote_at=None))
        with self.assertRaises(FeedError):
            adapter.quote()

    def test_rejects_stale_future_and_out_of_order_but_allows_repeat(self):
        for stamp in (NOW - MAX_QUOTE_AGE - 1, NOW + 16):
            adapter, _ = self.feed(sample(last_quote_at=stamp))
            with self.assertRaises(FeedError):
                adapter.quote()
        adapter, _ = self.feed(sample(), sample(), sample(last_quote_at=NOW - 15))
        first = adapter.quote()
        self.assertEqual(adapter.quote(), first)
        with self.assertRaises(FeedError):
            adapter.quote()

    def test_malformed_instrument_price_timestamp_and_closed_market(self):
        for value in (
            sample(symbol="USD/XAU"),
            sample(currency="EUR"),
            sample(close="nan"),
            sample(close=True),
            sample(close="0"),
            sample(close="1000001"),
            sample(last_quote_at="inf"),
            sample(last_quote_at=False),
            sample(is_market_open=False),
            b"not json",
            b"x" * (MAX_RESPONSE_BYTES + 1),
        ):
            with self.subTest(value=str(type(value))):
                adapter, _ = self.feed(value)
                with self.assertRaises(FeedError):
                    adapter.quote()

    def test_transport_and_provider_errors_do_not_echo_credentials(self):
        for failure in (
            HTTPError("https://example.invalid/" + KEY, 401, KEY, {}, None),
            HTTPError("https://example.invalid/" + KEY, 429, KEY, {}, None),
            URLError(KEY),
            TimeoutError(KEY),
            {"status": "error", "code": 403, "message": KEY},
        ):
            adapter, _ = self.feed(failure)
            with self.assertRaises(FeedError) as raised:
                adapter.quote()
            self.assertNotIn(KEY, str(raised.exception))

    def test_invalid_key_is_rejected_before_any_request(self):
        for value in ("", "two words", "HEADER\r\nINJECTION", "x" * 257, None, 0):
            with self.assertRaises(FeedError):
                TwelveDataFeed(value)
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "", {}, ""))

    def test_history_requests_utc_candles_and_orders_newest_first_response(self):
        adapter, opener = self.feed(history(candle(NOW - 60), candle(NOW - 120, close="2639.50")))
        bars = adapter.history(outputsize=2)
        self.assertEqual(bars, [
            {"dt": datetime.fromtimestamp(NOW - 120, timezone.utc),
             "open": 2639.01, "high": 2641.12, "low": 2638.09, "close": 2639.50},
            {"dt": datetime.fromtimestamp(NOW - 60, timezone.utc),
             "open": 2639.01, "high": 2641.12, "low": 2638.09, "close": 2640.50},
        ])
        request, timeout = opener.calls[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path),
                         ("https", "api.twelvedata.com", "/time_series"))
        self.assertEqual(parse_qs(url.query), {
            "symbol": ["XAU/USD"], "interval": ["1min"], "timezone": ["UTC"], "outputsize": ["2"],
        })
        self.assertNotIn(KEY, request.full_url)
        self.assertEqual(request.get_header("Authorization"), "apikey " + KEY)
        self.assertEqual(timeout, TIMEOUT)

    def test_history_defaults_to_allowing_closed_market_but_can_require_fresh_candles(self):
        fixture = history(candle(NOW - 3 * 86400))
        adapter, _ = self.feed(fixture, fixture)
        self.assertEqual(len(adapter.history()), 1)
        with self.assertRaisesRegex(FeedError, "old historical"):
            adapter.history(max_age=180)
        adapter, _ = self.feed(history(candle(NOW - 60)))
        self.assertEqual(len(adapter.history(max_age=60)), 1)

    def test_history_rejects_invalid_or_excessive_candles(self):
        for fixture in (
            history(candle(NOW + 60)),
            history(candle(NOW - 60, low="2640.10")),
            history(candle(NOW - 60, high="2639.50")),
            history(candle(NOW - 60, close="NaN")),
            history(candle(NOW - 60, open=True)),
            history(candle(NOW - 60, datetime="2027-01-15")),
            history(candle(NOW - 60), candle(NOW - 60)),
            history(candle(NOW - 60), meta={"symbol": "XAG/USD"}),
            history(candle(NOW - 60), meta={"symbol": "XAU/USD", "interval": "5min"}),
            history(candle(NOW - 60), meta={"symbol": "XAU/USD", "currency_quote": "EUR"}),
            history(),
            history(values={}),
            b"x" * (MAX_HISTORY_RESPONSE_BYTES + 1),
        ):
            adapter, _ = self.feed(fixture)
            with self.assertRaises(FeedError):
                adapter.history()
        adapter, _ = self.feed(history(candle(NOW - 60), candle(NOW - 120)))
        with self.assertRaises(FeedError):
            adapter.history(outputsize=1)

    def test_history_bounds_requests_and_does_not_echo_provider_errors(self):
        adapter, opener = self.feed({"status": "error", "code": 403, "message": KEY})
        for args in (("3m", 1), ("1min", 0), ("1min", 5001), ("1min", True)):
            with self.assertRaises(FeedError):
                adapter.history(*args)
        self.assertEqual(opener.calls, [])
        with self.assertRaises(FeedError) as raised:
            adapter.history()
        self.assertNotIn(KEY, str(raised.exception))

    def test_stream_validates_ticks_and_keeps_distinct_prices_within_same_second(self):
        socket = FakeSocket(
            {"event": "subscribe-status", "status": "ok", "fails": [], "success": [{"symbol": "XAU/USD"}]},
            tick(symbol="XAG/USD"), tick(timestamp=NOW - MAX_QUOTE_AGE - 1),
            tick(timestamp=NOW + 16), tick(price="nan"), tick(), tick(),
            tick(timestamp=NOW - 2), tick(price=2640.75),
        )
        connector = FakeStreamConnector(socket)
        adapter = TwelveDataFeed(KEY, clock=lambda: NOW, stream_connector=connector)
        stop = threading.Event()
        prices, statuses = [], []

        def receive(quote):
            prices.append(quote)
            if len(prices) == 2:
                stop.set()

        with patch("live_feed.time.monotonic", side_effect=range(0, 1000, 11)):
            adapter.stream(receive, statuses.append, stop)
        self.assertEqual(prices, [
            {"price": 2640.5, "provider_ts": NOW - 1, "received_ts": NOW},
            {"price": 2640.75, "provider_ts": NOW - 1, "received_ts": NOW},
        ])
        self.assertEqual(statuses, ["connecting", "streaming"])
        url, params = connector.calls[0]
        self.assertEqual(url, "wss://ws.twelvedata.com/v1/quotes/price")
        self.assertNotIn(KEY, url)
        self.assertEqual(params["header"], {"X-TD-APIKEY": KEY})
        self.assertEqual(params["redirect_limit"], 0)
        self.assertEqual(socket.sent[0], {"action": "subscribe", "params": {"symbols": "XAU/USD"}})
        self.assertIn({"action": "heartbeat"}, socket.sent)
        self.assertTrue(socket.closed)

    def test_stream_reconnects_after_rejection_and_leaks_no_provider_message(self):
        denied = FakeSocket({"event": "subscribe-status", "status": "error", "message": KEY})
        reconnect = FakeSocket(tick())
        connector = FakeStreamConnector(denied, OSError(KEY), reconnect)
        adapter = TwelveDataFeed(KEY, clock=lambda: NOW, stream_connector=connector)
        stop = ImmediateRetryEvent()
        statuses = []

        def receive(quote):
            stop.set()

        adapter.stream(receive, statuses.append, stop)
        self.assertEqual(statuses, ["connecting", "unavailable", "connecting", "unavailable",
                                    "connecting", "streaming"])
        self.assertTrue(denied.closed)
        self.assertTrue(reconnect.closed)
        self.assertNotIn(KEY, " ".join(statuses))

    def test_stream_stop_prevents_connecting(self):
        connector = FakeStreamConnector()
        adapter = TwelveDataFeed(KEY, stream_connector=connector)
        stop = threading.Event()
        stop.set()
        adapter.stream(self.fail, self.fail, stop)
        self.assertEqual(connector.calls, [])


if __name__ == "__main__":
    unittest.main()
