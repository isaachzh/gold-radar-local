"""A bounded, read-only Twelve Data XAU/USD price and candle adapter.

Replay does not require this service. Live credentials belong to the caller and
are held only by the active in-memory adapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


QUOTE_ENDPOINT = "https://api.twelvedata.com/quote"
HISTORY_ENDPOINT = "https://api.twelvedata.com/time_series"
STREAM_ENDPOINT = "wss://ws.twelvedata.com/v1/quotes/price"
SYMBOL = "XAU/USD"
USD_NAMES = ("USD", "US Dollar")
TIMEOUT = 10
STREAM_HEARTBEAT = 10
STREAM_RECONNECT = 20
MAX_RESPONSE_BYTES = 65_536
MAX_HISTORY_RESPONSE_BYTES = 4_000_000
HISTORY_INTERVALS = {"1min", "5min", "15min", "30min", "45min", "1h", "2h", "4h", "8h"}
MAX_QUOTE_AGE = 180
MAX_FUTURE_SECONDS = 15


class FeedError(Exception):
    """A safe, user-facing failure. Never include request or provider details."""


class _NoRedirect(HTTPRedirectHandler):
    """Never forward the Authorization header to another endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _number(value, field):
    if isinstance(value, bool) or not isinstance(value, (str, float, int)):
        raise FeedError(f"The provider returned an invalid {field}.")
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise FeedError(f"The provider returned an invalid {field}.") from None
    if not math.isfinite(result) or result <= 0:
        raise FeedError(f"The provider returned an invalid {field}.")
    return result


def _timestamp(payload):
    # The ordinary "timestamp" field is the interval opening time. Prefer
    # last_update_at where provided, or the documented last-minute quote time.
    value = payload.get("last_update_at")
    if value is None:
        value = payload.get("last_quote_at")
    return _number(value, "quote timestamp")


def _candle(row, now):
    if not isinstance(row, dict):
        raise FeedError("The provider returned an invalid candle.")
    stamp = row.get("datetime")
    try:
        if not isinstance(stamp, str) or len(stamp) < 19 or stamp[10] not in "T ":
            raise ValueError
        dt = datetime.fromisoformat(stamp)
        # Twelve Data returns intraday datetimes in the requested UTC timezone.
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        timestamp = dt.timestamp()
    except (ValueError, OverflowError, OSError):
        raise FeedError("The provider returned an invalid candle timestamp.") from None
    if timestamp <= 0 or timestamp > now + MAX_FUTURE_SECONDS:
        raise FeedError("The provider returned an invalid candle timestamp.")
    prices = {field: _number(row.get(field), field) for field in ("open", "high", "low", "close")}
    if (max(prices.values()) > 1_000_000
            or prices["high"] < max(prices["open"], prices["close"], prices["low"])
            or prices["low"] > min(prices["open"], prices["close"])):
        raise FeedError("The provider returned an invalid candle price range.")
    return {"dt": dt, **prices}


class TwelveDataFeed:
    """Fetch quotes and historical candles with a user-provided API key."""

    def __init__(self, api_key, *, opener=None, clock=time.time, stream_connector=None):
        if (not isinstance(api_key, str) or not 1 <= len(api_key) <= 256
                or any(not 33 <= ord(char) <= 126 for char in api_key)):
            raise FeedError("Enter a valid Twelve Data API key without spaces.")
        self._api_key = api_key
        self._opener = opener if opener is not None else build_opener(_NoRedirect)
        self._clock = clock
        self._stream_connector = stream_connector
        self._last_provider_ts = None

    def _request(self, endpoint, params, max_bytes, label):
        request = Request(
            endpoint + "?" + urlencode(params),
            headers={
                "Authorization": "apikey " + self._api_key,
                "Accept": "application/json",
                "User-Agent": "Gold-Radar-Local/1.0",
            },
        )
        try:
            with self._opener.open(request, timeout=TIMEOUT) as response:
                raw = response.read(max_bytes + 1)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if code == 429:
                raise FeedError("The provider's request limit was reached.") from None
            if code in (401, 403):
                raise FeedError("The provider rejected this key or instrument access.") from None
            raise FeedError(f"The provider could not return the {label}.") from None
        except (URLError, OSError, TimeoutError, ValueError):
            raise FeedError(f"The {label} connection failed or timed out.") from None

        if len(raw) > max_bytes:
            raise FeedError(f"The {label} response was larger than expected.")
        try:
            payload = json.loads(raw)
        except (UnicodeError, ValueError, RecursionError):
            raise FeedError(f"The provider returned an invalid {label} response.") from None

        if not isinstance(payload, dict):
            raise FeedError(f"The provider returned an invalid {label} response.")
        if payload.get("status") == "error":
            # Error payloads sometimes contain credentials or user/account data.
            # Map known cases to our own messages and never copy provider text.
            code = str(payload.get("code", ""))
            if code == "429":
                raise FeedError("The provider's request limit was reached.")
            if code in ("401", "403"):
                raise FeedError("The provider rejected this key or instrument access.")
            raise FeedError("The provider could not return XAU/USD for this account.")
        return payload

    def quote(self):
        payload = self._request(QUOTE_ENDPOINT,
                                {"symbol": SYMBOL, "interval": "1min", "timezone": "UTC"},
                                MAX_RESPONSE_BYTES, "quote")
        if (payload.get("symbol") != SYMBOL or payload.get("currency", "USD") not in USD_NAMES
                or payload.get("currency_quote", "USD") not in USD_NAMES):
            raise FeedError("The provider returned the wrong instrument.")
        if payload.get("is_market_open") is False:
            raise FeedError("The provider reports that this market is closed.")

        latest_price = _number(payload.get("close"), "price")
        if latest_price > 1_000_000:
            raise FeedError("The provider returned an invalid price.")
        provider_ts = _timestamp(payload)
        received_ts = float(self._clock())
        if provider_ts > received_ts + MAX_FUTURE_SECONDS:
            raise FeedError("The quote timestamp is ahead of this computer's clock.")
        if received_ts - provider_ts > MAX_QUOTE_AGE:
            raise FeedError("The provider returned an old quote.")
        if self._last_provider_ts is not None and provider_ts < self._last_provider_ts:
            raise FeedError("The provider returned an out-of-order quote.")
        # An equal timestamp is not a new event. The controller ignores it.
        self._last_provider_ts = provider_ts

        return {
            "price": latest_price,
            "provider_ts": provider_ts,
            "received_ts": received_ts,
        }

    def history(self, interval="1min", outputsize=1500, *, max_age=None):
        """Return validated UTC OHLC candles in ascending chronological order.

        Historical rows may be useful when the market is closed. Callers that
        require a recently updated series can also provide max_age in seconds.
        """
        if not isinstance(interval, str) or interval not in HISTORY_INTERVALS:
            raise FeedError("Unsupported historical candle interval.")
        if type(outputsize) is not int or not 1 <= outputsize <= 5000:
            raise FeedError("Request between 1 and 5000 historical candles.")
        if max_age is not None:
            max_age = _number(max_age, "historical candle age")
        payload = self._request(HISTORY_ENDPOINT, {
            "symbol": SYMBOL, "interval": interval, "timezone": "UTC", "outputsize": outputsize,
        }, MAX_HISTORY_RESPONSE_BYTES, "history")
        meta = payload.get("meta")
        if (not isinstance(meta, dict) or meta.get("symbol") != SYMBOL
                or meta.get("currency", "USD") not in USD_NAMES
                or meta.get("currency_quote", "USD") not in USD_NAMES
                or meta.get("interval", interval) != interval):
            raise FeedError("The provider returned the wrong instrument or candle interval.")
        values = payload.get("values")
        if not isinstance(values, list) or not 1 <= len(values) <= outputsize:
            raise FeedError("The provider returned an invalid historical candle list.")
        now = float(self._clock())
        rows = sorted((_candle(row, now) for row in values), key=lambda row: row["dt"])
        if len({row["dt"] for row in rows}) != len(rows):
            raise FeedError("The provider returned duplicate candle timestamps.")
        if max_age is not None and now - rows[-1]["dt"].timestamp() > max_age:
            raise FeedError("The provider returned old historical candles.")
        return rows

    def _stream_quote(self, payload):
        if (payload.get("symbol") != SYMBOL or payload.get("currency", "USD") not in USD_NAMES
                or payload.get("currency_quote", "USD") not in USD_NAMES):
            raise FeedError("The streamed price is for the wrong instrument.")
        price = _number(payload.get("price"), "price")
        stamp = _number(payload.get("timestamp"), "quote timestamp")
        received = float(self._clock())
        if (price > 1_000_000 or stamp > received + MAX_FUTURE_SECONDS
                or received - stamp > MAX_QUOTE_AGE):
            raise FeedError("The provider returned an invalid or old streamed price.")
        return {"price": price, "provider_ts": stamp, "received_ts": received}

    def stream(self, on_quote, on_status, stop_event):
        """Block while streaming read-only ticks. Retry safely; stop on request.

        Each callback receives either a validated quote dictionary or a short
        status string. A missing dependency, market closure or unsupported plan
        can leave REST polling available independently.
        """
        try:
            import websocket
        except ImportError:
            on_status("unavailable")
            return

        connect = self._stream_connector or websocket.create_connection
        last_quote = None
        while not stop_event.is_set():
            socket = None
            on_status("connecting")
            try:
                # The credential must not appear in the URL or follow redirects.
                socket = connect(STREAM_ENDPOINT, timeout=TIMEOUT, redirect_limit=0,
                                 header={"X-TD-APIKEY": self._api_key}, suppress_origin=True)
                if stop_event.is_set():
                    return
                socket.send(json.dumps({"action": "subscribe", "params": {"symbols": SYMBOL}}))
                socket.settimeout(1)
                last_heartbeat = last_tick = time.monotonic()
                streaming = False
                while not stop_event.is_set():
                    now = time.monotonic()
                    if now - last_tick > MAX_QUOTE_AGE:
                        raise FeedError("The live stream has no fresh prices.")
                    if now - last_heartbeat >= STREAM_HEARTBEAT:
                        socket.send(json.dumps({"action": "heartbeat"}))
                        last_heartbeat = now
                    try:
                        message = socket.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if stop_event.is_set():
                        return
                    if not message or len(message) > MAX_RESPONSE_BYTES:
                        raise FeedError("The provider returned an invalid stream response.")
                    try:
                        payload = json.loads(message)
                    except (UnicodeError, ValueError, RecursionError):
                        continue
                    if not isinstance(payload, dict):
                        continue
                    if payload.get("status") == "error" or (payload.get("event") == "subscribe-status"
                            and (payload.get("status") != "ok" or payload.get("fails"))):
                        raise FeedError("The streaming subscription was rejected.")
                    if payload.get("event") != "price":
                        continue
                    try:
                        quote = self._stream_quote(payload)
                    except FeedError:
                        continue
                    pair = (quote["provider_ts"], quote["price"])
                    # Several legitimate ticks can share the same provider-second.
                    if last_quote is not None and (pair[0] < last_quote[0] or pair == last_quote):
                        continue
                    last_quote = pair
                    last_tick = time.monotonic()
                    if not streaming:
                        streaming = True
                        on_status("streaming")
                    on_quote(quote)
            except (websocket.WebSocketException, OSError, FeedError, ValueError):
                # Exception details may contain a provider response or API key.
                pass
            finally:
                if socket is not None:
                    try:
                        socket.close(timeout=1)
                    except (websocket.WebSocketException, OSError, ValueError):
                        pass
            if not stop_event.is_set():
                on_status("unavailable")
                stop_event.wait(STREAM_RECONNECT)
