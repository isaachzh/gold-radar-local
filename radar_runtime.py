"""Local, thread-safe Gold Radar price and alert state; no external configuration."""

from __future__ import annotations

from bisect import bisect_left
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import math
import threading

import indicators_lite as indicators
import rr_tool as RR
import snr_engine as S
from breakout_demo import Bar, simulate

TF_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "45m": 45,
    "1h": 60, "2h": 120, "3h": 180, "4h": 240, "6h": 360, "12h": 720,
}
BASE = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
SOURCE = "Dashboard drawing"


def clean_price(value, label="Price"):
    if isinstance(value, bool):
        raise ValueError(label + " must be a positive number")
    p = S._number(value, label)
    if p > 1_000_000:
        raise ValueError(label + " must be at most 1,000,000")
    return p


def demo_price(minute):
    """Fictional gold: slow and fast waves that all meet at 2500 in minute 0. No random numbers, so every run is the same."""
    waves = ((14, 610), (8, 97), (5, 13), (2.4, 5), (.9, .52), (.6, .37))
    return round(2500 + sum(size * math.sin(minute / length) for size, length in waves), 3)


def _wick(minute):
    return round(.15 + .55 * abs(math.sin(minute * 1.7)), 3)


def synthetic_history():
    """A fictional intraday sequence. One close per minute, finishing at 2500."""
    rows = []
    for minute in range(-299, 1):
        close, op = demo_price(minute), demo_price(minute - 1)
        rows.append({"dt": BASE + timedelta(minutes=minute), "open": op, "close": close,
                     "high": round(max(op, close) + _wick(minute), 3),
                     "low": round(min(op, close) - _wick(minute + 50), 3)})
    return rows


@lru_cache
def synthetic_native_history(step, count):
    """Fictional longer history, so the higher timeframes have candles too."""
    rows = []
    for i in range(1-count, 1):
        minute = i*step
        values = [demo_price(t) for t in range(minute-step, minute+1)]
        rows.append({"dt": BASE+timedelta(minutes=minute), "open": values[0],
                     "high": max(values)+.4, "low": min(values)-.4, "close": values[-1]})
    return tuple(rows)


# The demo's next prices, one per minute: two fixed steps for the walkthrough in the guide, then the same waves go on.
REPLAY = (2502, 2505) + tuple(round(demo_price(minute) + 2505 - demo_price(2), 3) for minute in range(3, 241))


# What outlives a restart of the live chart. The key and the prices are not in here.
KEPT = ("zones", "lines", "tools", "next_id", "auto_tf", "auto_kinds", "levels_on", "level_alerts_on")


class RadarRuntime:
    def __init__(self, replay=True):
        self.replay = replay
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self):
        self.bars = synthetic_history() if self.replay else []
        self.native = ({"15m": synthetic_native_history(15, 1500),
                        "1h": synthetic_native_history(60, 3000)} if self.replay else {"15m": [], "1h": []})
        self.price = self.bars[-1]["close"] if self.bars else None
        self.now = BASE if self.replay else None
        self.zones = []
        self.lines = []
        self.tools = []                       # risk/reward tools
        self.history = []
        self.index = 0
        self.hit_seq = 0
        self.event_seq = 0
        self.acked_seq = 0
        self.hit_at = None
        self.auto_side = None
        self.next_id = 1
        self.auto_on = False
        self.auto_tf = "1m"
        self.auto_kinds = {"zone", "line", "breakout"}    # which alerts start the reminder by themselves
        self.levels_on = True
        self.level_alerts_on = True
        self._levels = (None, [], [])         # candles they were made from, levels, pullbacks of the last candle

    def drawings(self):
        with self._lock:
            return deepcopy({name: getattr(self, name) for name in KEPT} | {"auto_kinds": sorted(self.auto_kinds)})

    def restore(self, kept):
        """Put saved drawings back. A level crossed while the app was closed counts at the first new price."""
        kept = {**kept, "auto_kinds": set(kept["auto_kinds"])}
        with self._lock:
            if any(type(kept[name]) is not type(getattr(self, name)) for name in KEPT):
                raise ValueError("Saved drawings are damaged.")
            for name in KEPT:
                setattr(self, name, kept[name])

    def _clock(self):
        return self.now if self.now is not None else datetime.now(timezone.utc)

    def _quote_required(self):
        if self.price is None:
            raise ValueError("Wait for the first quote before drawing an alert.")
        return self.price

    def _record(self, event):
        self.event_seq += 1
        if event["kind"] != "reminder":
            self.hit_seq += 1
            self.hit_at = event["at"]
        self.history.append({**event, "seq": self.event_seq})
        self.history = self.history[-200:]

    def _bars_at(self, tf, last=None):
        """One timeframe's candles, oldest first. `last`: only about that many of the newest, which is much faster."""
        if tf not in TF_MINUTES:
            raise ValueError("Unsupported chart timeframe.")
        if tf == "1m":
            return [dict(row) for row in self.bars]
        minutes = TF_MINUTES[tf]
        base = "1h" if minutes >= 60 else "15m" if minutes >= 15 else None
        if base and self.native[base]:
            native = self.native[base][-last * minutes // TF_MINUTES[base]:] if last else self.native[base]
            latest = indicators.resample(self.bars, TF_MINUTES[base])
            # Preserve historical opening prices/extrema and the latest minute close.
            both = bisect_left(native, latest[0]["dt"], key=lambda row: row["dt"]) if latest else len(native)
            combined = [*native[:both], *S.merge_bars(latest, native[both:])][-5000:]
            current = {row["dt"]: row for row in combined}
            for row in latest:
                if row["dt"] >= native[-1]["dt"]:
                    old = current[row["dt"]]
                    current[row["dt"]] = {**old, "high": max(old["high"], row["high"]),
                                           "low": min(old["low"], row["low"]), "close": row["close"]}
            return indicators.resample(list(current.values()), minutes)
        return indicators.resample(self.bars, minutes)

    def load_history(self, rows, tf="1m"):
        """Load provider OHLC without evaluating alerts against past market prices."""
        with self._lock:
            if tf in self.native:
                self.native[tf] = S.merge_bars(self.native[tf], rows, keep=5000)
                return
            self.bars = S.merge_bars(self.bars, rows, preserve_after=self.now.replace(second=0, microsecond=0) if self.now else None)
            if self.now is None and self.bars:
                self.price = self.bars[-1]["close"]

    def advance_price(self, price, now=None, tick_range=None, *, allow_same_timestamp=False):
        with self._lock:
            price = clean_price(price)
            stamp = S._utc(now if now is not None else (
                self._clock() + timedelta(minutes=1) if self.replay else datetime.now(timezone.utc)
            )).astimezone(timezone.utc)
            if self.now is not None and (stamp < self.now or (stamp == self.now and not allow_same_timestamp)):
                raise ValueError("Quote timestamp must be newer than the last quote.")
            if tick_range is not None:
                if not isinstance(tick_range, (list, tuple)) or len(tick_range) != 2:
                    raise ValueError("Tick range must contain two prices.")
                low, high = (clean_price(p) for p in tick_range)
                if not low <= price <= high:
                    raise ValueError("Tick range must contain the latest price.")
                tick_range = (low, high)
            previous = self.now
            # The original engine's live path catches crossings between sampled
            # quotes and optional quote extrema. We don't backfill historical
            # candles into this path because such bars may precede the arm time.
            events = S.advance(self.zones + self.lines, [], price, stamp, tick_range)
            was_auto = self.auto_on
            for event in events:
                self._record(event)
            starting = [e for e in events if ("line" if e.get("line") else "zone") in self.auto_kinds]
            if starting:
                self.auto_on = True
                self.auto_side = "LONG" if starting[-1]["bull"] else "SHORT"
            for event in RR.advance(self.tools, price, stamp, tick_range):
                self._record(event)
            before = self.bars[-1]["dt"] if self.bars else None
            if self.bars:
                self.bars = S.apply_tick(self.bars, price, stamp)
            else:
                self.bars = [{"dt": stamp.replace(second=0, microsecond=0),
                              "open": price, "high": price, "low": price, "close": price}]
            RR.follow(self.tools, self.bars[-1]["dt"])
            # A candle has just closed (an older one, from before a gap, is no news).
            if before and timedelta(0) < self.bars[-1]["dt"] - before <= timedelta(minutes=5):
                pullback = self._pullback()
                if pullback:
                    self._record({"kind": "breakout", **pullback, "at": stamp.isoformat(timespec="seconds")})
                    if "breakout" in self.auto_kinds:
                        starting = [pullback]
                        self.auto_on, self.auto_side = True, "LONG" if pullback["bull"] else "SHORT"
            if was_auto and not starting and previous is not None:
                interval = TF_MINUTES[self.auto_tf] * 60
                prior_bin = int(previous.timestamp()) // interval
                bin_now = int(stamp.timestamp()) // interval
                if bin_now > prior_bin:
                    self._record({"kind": "reminder", "tf": self.auto_tf,
                                  "at": stamp.isoformat(timespec="seconds"), "price": price})
            self.now = stamp
            self.price = price
            return deepcopy(events)

    def reset_replay(self):
        with self._lock:
            if not self.replay:
                raise ValueError("This action is only available in replay.")
            self._initialize()
            return {"ok": True, "price": self.price, "reset": True}

    def step_replay(self):
        with self._lock:
            if not self.replay:
                raise ValueError("This action is only available in replay.")
            if self.index >= len(REPLAY):
                return {"ok": True, "end": True, "price": self.price, "events": []}
            previous, price, minute = self.price, REPLAY[self.index], self.index + 1
            span = (round(min(previous, price) - _wick(minute + 50), 3), round(max(previous, price) + _wick(minute), 3))
            events = self.advance_price(price, tick_range=span)
            # One replay price stands for a whole minute, so its candle shows the way there.
            self.bars[-1].update(open=previous, low=span[0], high=span[1])
            self.index += 1
            return {"ok": True, "price": self.price, "events": events,
                    "index": self.index, "end": self.index >= len(REPLAY)}

    def _find(self, records, value):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("Choose an existing alert.")
        try:
            record_id = int(value)
        except (TypeError, ValueError):
            raise ValueError("Choose an existing alert.") from None
        row = next((z for z in records if z["id"] == record_id), None)
        if row is None:
            raise ValueError("That alert no longer exists.")
        return row

    def _window(self, payload, current=None):
        if current is not None and not {"active_from", "active_until"} & payload.keys():
            return current.get("active_from"), current.get("active_until")
        start, end = payload.get("active_from"), payload.get("active_until")
        dates = []
        for value in (start, end):
            if value in (None, ""):
                dates.append(None)
                continue
            try:
                dates.append(S._utc(value))
            except (ValueError, TypeError, OverflowError):
                raise ValueError("Choose a valid zone time.") from None
        if dates[1] is not None and dates[1] <= self._clock():
            raise ValueError("The zone ends in the past. Extend its right edge.")
        return dates

    def _new_zone(self, payload, existing=None):
        low = clean_price(payload.get("low"), "Zone low")
        high = clean_price(payload.get("high"), "Zone high")
        start, end = self._window(payload, existing)
        zid = existing["id"] if existing is not None else self.next_id
        price = self._quote_required()
        # A zone moved onto the price waits until price has left it. A new one is refused there.
        waits = existing is not None and low <= price <= high
        zone = S.new_zone(low, high, high + 1 if waits else price, zid, self._clock(),
                          active_from=start, active_until=end,
                          source=(existing or {}).get("source", SOURCE),
                          source_id=(existing or {}).get("source_id"))
        if waits:
            zone.update(rearm=True, last_price=price)
        return zone

    def _new_line(self, payload, existing=None):
        price = clean_price(payload.get("price"), "Line price")
        lid = existing["id"] if existing is not None else self.next_id
        line = S.new_line(price, self._quote_required(), lid, self._clock())
        if existing is not None:
            for field in ("source", "source_id"):
                if field in existing:
                    line[field] = existing[field]
        return line

    def action(self, payload):
        with self._lock:
            action = payload.get("action")
            if action == "replay_step":
                return self.step_replay()
            if action == "replay_reset":
                return self.reset_replay()
            if action == "replay_tick":
                if not self.replay:
                    raise ValueError("This action is only available in replay.")
                events = self.advance_price(payload.get("price"))
                return {"ok": True, "price": self.price, "events": events}

            if action in ("snr_add", "snr_line_add"):
                records = self.zones if action == "snr_add" else self.lines
                if len(records) >= 20:
                    raise ValueError("20 alerts of each type is the limit.")
                record = (self._new_zone(payload) if action == "snr_add"
                          else self._new_line(payload))
                self.next_id += 1
                records.append(record)
                return {"ok": True, "id": record["id"]}
            if action in ("snr_redraw", "snr_line_move", "snr_drop", "snr_line_drop"):
                line_type = action.startswith("snr_line")
                records = self.lines if line_type else self.zones
                record = self._find(records, payload.get("id"))
                if action.endswith("drop"):
                    records.remove(record)
                else:
                    replacement = (self._new_line(payload, record) if line_type
                                   else self._new_zone(payload, record))
                    records[records.index(record)] = replacement
                return {"ok": True}
            if action == "snr_rearm":
                # The engine arms it at the first price outside the zone, which is this one unless price is inside.
                zone = self._find(self.zones, payload.get("id"))
                if zone.get("active_until") and S._utc(zone["active_until"]) <= self._clock():
                    raise ValueError("The zone ends in the past. Extend its right edge.")
                zone.update(status="armed", rearm=True)
                S.advance([zone], [], self._quote_required(), self._clock())
                return {"ok": True}
            if action == "snr_rr_add":
                if len(self.tools) >= 20:
                    raise ValueError("20 alerts of each type is the limit.")
                tool = RR.new_tool(self.next_id, payload.get("entry"), payload.get("stop"), payload.get("from"),
                                   payload.get("until"), self.bars, self._quote_required())
                self.next_id += 1
                self.tools.append(tool)
                RR.follow([tool], self.bars[-1]["dt"])
                return {"ok": True, "id": tool["id"], "done": tool["done"]}
            if action in ("snr_rr_move", "snr_rr_set", "snr_rr_drop"):
                tool = self._find(self.tools, payload.get("id"))
                if action == "snr_rr_drop":
                    self.tools.remove(tool)
                    return {"ok": True}
                if action == "snr_rr_move":
                    RR.move(tool, payload, self.bars, self._quote_required())
                else:
                    RR.choose(tool, payload.get("fit"), payload.get("locked"), self.bars, self._quote_required())
                RR.follow([tool], self.bars[-1]["dt"])
                return {"ok": True}
            if action in ("snr_stop", "snr_resume", "snr_ack",
                          "snr_line_stop", "snr_line_resume", "snr_line_ack"):
                records = self.lines if action.startswith("snr_line") else self.zones
                record = self._find(records, payload.get("id"))
                if action.endswith("stop"):
                    record["status"] = "stopped"
                    record["stage"] = "stopped"
                elif action.endswith("resume"):
                    if record.get("active_until") and S._utc(record["active_until"]) <= self._clock():
                        raise ValueError("Extend the expired alert before resuming.")
                    # Resume a paused alert from the current quote. No crossings
                    # during the pause are replayed, and a prior hit stays latched.
                    record["status"] = "armed"
                    record["stage"] = "touch" if record.get("touched_at") else "armed"
                    record["last_price"] = self._quote_required()
                else:
                    record["ack_event"] = record["event_seq"]
                return {"ok": True}
            if action == "snr_ack_all":
                self.acked_seq = self.hit_seq
                for record in self.zones + self.lines:
                    record["ack_event"] = record["event_seq"]
                return {"ok": True}
            if action in ("snr_auto", "snr_levels", "snr_level_alerts", "snr_auto_kind"):
                on = payload.get("on")
                if not isinstance(on, bool):
                    raise ValueError("Choose On or Off.")
                if action == "snr_auto_kind":
                    # A running reminder keeps running: this only decides what starts the next one.
                    if payload.get("kind") not in ("zone", "line", "breakout"):
                        raise ValueError("Choose zones, lines or breakouts.")
                    (self.auto_kinds.add if on else self.auto_kinds.discard)(payload["kind"])
                else:
                    setattr(self, {"snr_auto": "auto_on", "snr_levels": "levels_on"}.get(action, "level_alerts_on"), on)
                return {"ok": True}
            if action == "snr_auto_tf":
                tf = payload.get("tf")
                if tf not in S.AUTO_TFS:
                    raise ValueError("Choose 1m, 3m, or 5m.")
                self.auto_tf = tf
                return {"ok": True}
            raise ValueError("That action is unavailable in the local edition.")

    def _age(self):
        if self.now is None:
            return None
        if self.replay:
            return 0
        return max(0, int((datetime.now(timezone.utc) - self.now).total_seconds()))

    def _label(self):
        return "Fictional replay" if self.replay else "Twelve Data XAU/USD"

    def _breakout_levels(self):
        """Swing levels from breakout_demo.py on the last five hours of finished one-minute candles."""
        closed = self.bars[-301:-1]
        key = (closed[0]["dt"], closed[-1]["dt"], closed[-1]["close"]) if closed else None
        if key != self._levels[0]:
            bars = [Bar(i, *(row[k] for k in ("open", "high", "low", "close"))) for i, row in enumerate(closed)]
            found, back = [], []
            for side in ("low", "high") if bars else ():
                _, events, visible = simulate(bars, side, 0)
                back += [{"bull": side == "high", "price": price} for at, kind, price in events
                         if kind == "RETEST" and at == len(bars) - 1]
                found += [{"side": side, "price": level.price, "formed": S._iso(closed[level.formed]["dt"]),
                           "broken": level.broken is not None} for level in visible(len(bars) - 1)]
            self._levels = (key, found, back)
        return self._levels[1]

    def _pullback(self):
        """The level price came back to in the candle that just closed, after a real move beyond it. One alert a candle."""
        if self.levels_on and self.level_alerts_on:
            self._breakout_levels()
            return next(iter(self._levels[2]), None)

    def candles(self, tf="1m", since=0):
        """`since` = only candles from this time on: what an open page asks for after every quote."""
        with self._lock:
            rows = [{"time": int(row["dt"].timestamp()),
                     **{key: row[key] for key in ("open", "high", "low", "close")}}
                    for row in self._bars_at(tf) if row["dt"].timestamp() >= since]
            return {"bars": rows, "tf": tf, "feed": self._label(), "price": self.price,
                    "live_age": self._age(), "provider_age": self._age(),
                    "live_source": self._label()}

    def state(self):
        with self._lock:
            stamp = self._clock().timestamp()
            return deepcopy({
                "mode": "replay" if self.replay else "live",
                "snr_zones": self.zones,
                "snr_lines": self.lines,
                "snr_rr": self.tools,
                "snr_levels": self._breakout_levels() if self.levels_on else [],
                "snr_levels_on": self.levels_on,
                "snr_level_alerts_on": self.level_alerts_on,
                "snr_hit_seq": self.hit_seq,
                "snr_hit_at": self.hit_at,
                "snr_acked_seq": self.acked_seq,
                "snr_auto_on": self.auto_on,
                "snr_auto_tf": self.auto_tf,
                "snr_auto_side": self.auto_side,
                "snr_auto_kinds": sorted(self.auto_kinds),
                "alert_history": self.history,
                "meta": {
                    "mode": "replay" if self.replay else "live",
                    "now": stamp, "feed": self._label(), "last_data": self.now.timestamp() if self.now else 0,
                    "snr_chart_price": self.price, "live_price": self.price,
                    "snr_chart_age": self._age(), "snr_chart_provider_age": self._age(),
                    "snr_chart_feed": self._label(), "live_age": self._age(),
                },
                "replay": {"index": self.index, "total": len(REPLAY), "remaining": len(REPLAY) - self.index,
                           "next_price": REPLAY[self.index] if self.replay and self.index < len(REPLAY) else None},
            })
