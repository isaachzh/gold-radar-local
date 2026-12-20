"""Local, thread-safe Gold Radar price and alert state; no external configuration."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import threading

import snr_engine as S
import indicators_lite as indicators
from breakout_demo import Bar, simulate

TF_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "45m": 45,
    "1h": 60, "2h": 120, "3h": 180, "4h": 240, "6h": 360, "12h": 720,
}
BASE = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
REPLAY = (2502, 2505, 2508, 2494, 2496, 2500, 2506, 2503, 2490, 2501)
SOURCE = "Dashboard drawing"


def clean_price(value, label="Price"):
    if isinstance(value, bool):
        raise ValueError(label + " must be a positive number")
    p = S._number(value, label)
    if p > 1_000_000:
        raise ValueError(label + " must be at most 1,000,000")
    return p


def synthetic_history():
    """A fictional intraday sequence. One close per minute, finishing at 2500."""
    rows = []
    for minute in range(-299, 1):
        dt = BASE + timedelta(minutes=minute)
        close = round(2500 + 6 * math.sin(minute / 13) + 3 * math.sin(minute / 5), 3)
        op = rows[-1]["close"] if rows else close
        rows.append({"dt": dt, "open": op, "high": round(max(op, close) + .4, 3),
                     "low": round(min(op, close) - .4, 3), "close": close})
    return rows


def synthetic_native_history(step, count):
    """Fictional longer history for the original higher-timeframe MACD board."""
    rows = []
    for i in range(1-count, 1):
        minute = i*step
        values = [round(2500 + 6*math.sin(t/13) + 3*math.sin(t/5), 3)
                  for t in range(minute-step, minute+1)]
        rows.append({"dt": BASE+timedelta(minutes=minute), "open": values[0],
                     "high": max(values)+.4, "low": min(values)-.4, "close": values[-1]})
    return rows


def algorithm_demo():
    """The original offline prototype run on two small, mirrored synthetic cases.

    Short three-bar confirmation windows are used for the fixture. The production
    prototype's defaults are retained in breakout_demo.py. These are offline
    markers, never routed into the live zone/line notification logic.
    """
    down = [12, 11, 10, 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 9, 8, 7, 6, 4.5]
    sequence = down + [5, 3, 1.5, 1.2, 2, 3.5, 5.2, 4, 3]
    rows = []
    for side in ("low", "high"):
        values = [2500 + (x if side == "low" else -x) for x in sequence]
        bars = [Bar(i, p, p + .2, p - .2, p) for i, p in enumerate(values)]
        levels, events, _ = simulate(bars, side, 0, theta=3, left=3, right=3)
        rows.append({
            "side": side,
            "prices": values,
            "levels": [{"price": round(lv.price, 3), "formed": lv.formed,
                        "shown": lv.shown, "broken": lv.broken, "retest": lv.retest}
                       for lv in levels],
            "events": [{"bar": index, "kind": kind, "price": round(price, 3)}
                       for index, kind, price in events],
        })
    return {"ok": True, "mode": "offline synthetic prototype",
            "note": "Uses a three-bar swing confirmation window for this fixture; separate from the live zone-touch engine.",
            "cases": rows}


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
        self.pop_on = True
        self._analytics = {}

    def _clock(self):
        return self.now if self.now is not None else datetime.now(timezone.utc)

    def _quote_required(self):
        if self.price is None:
            raise ValueError("Wait for the first quote before drawing an alert.")
        return self.price

    def _record(self, event):
        self.event_seq += 1
        if event["kind"] == "touch":
            self.hit_seq += 1
            self.hit_at = event["at"]
        self.history.append({**event, "seq": self.event_seq})
        self.history = self.history[-200:]

    def _bars_at(self, tf):
        if tf not in TF_MINUTES:
            raise ValueError("Unsupported chart timeframe.")
        if tf == "1m":
            return [dict(row) for row in self.bars]
        minutes = TF_MINUTES[tf]
        base = "1h" if minutes >= 60 else "15m" if minutes >= 15 else None
        if base and self.native[base]:
            native = self.native[base]
            latest = indicators.resample(self.bars, TF_MINUTES[base])
            # Preserve historical opening prices/extrema and the latest minute close.
            combined = S.merge_bars(latest, native, keep=5000)
            current = {row["dt"]: row for row in combined}
            for row in latest:
                if row["dt"] >= native[-1]["dt"]:
                    old = current[row["dt"]]
                    current[row["dt"]] = {**old, "high": max(old["high"], row["high"]),
                                           "low": min(old["low"], row["low"]), "close": row["close"]}
            return indicators.resample(list(current.values()), minutes)
        return indicators.resample(self.bars, minutes)

    def _latest_indicators(self):
        if not self._analytics:
            for tf in TF_MINUTES:
                rows = indicators.indicators(self._bars_at(tf))
                if rows:
                    last = rows[-1]
                    self._analytics[tf] = {
                        key: round(last[key], 6) if last[key] is not None else None
                        for key in ("ema52", "ema104", "macd", "signal", "hist", "amp", "atr")
                    }
                    self._analytics[tf]["bars"] = len(rows)
        return self._analytics

    def load_history(self, rows, tf="1m"):
        """Load provider OHLC without evaluating alerts against past market prices."""
        with self._lock:
            if tf in self.native:
                self.native[tf] = S.merge_bars(self.native[tf], rows, keep=5000)
                self._analytics = {}
                return
            self.bars = S.merge_bars(self.bars, rows, preserve_after=self.now.replace(second=0, microsecond=0) if self.now else None)
            if self.now is None and self.bars:
                self.price = self.bars[-1]["close"]
            self._analytics = {}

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
            if events:
                self.auto_on = True
                self.auto_side = "LONG" if events[-1]["bull"] else "SHORT"
            if was_auto and not events and previous is not None:
                interval = TF_MINUTES[self.auto_tf] * 60
                prior_bin = int(previous.timestamp()) // interval
                bin_now = int(stamp.timestamp()) // interval
                if bin_now > prior_bin:
                    self._record({"kind": "reminder", "tf": self.auto_tf,
                                  "at": stamp.isoformat(timespec="seconds"), "price": price})
            if self.bars:
                self.bars = S.apply_tick(self.bars, price, stamp)
            else:
                self.bars = [{"dt": stamp.replace(second=0, microsecond=0),
                              "open": price, "high": price, "low": price, "close": price}]
            self.now = stamp
            self.price = price
            self._analytics = {}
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
            events = self.advance_price(REPLAY[self.index])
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
        return S.new_zone(low, high, self._quote_required(), zid, self._clock(),
                          active_from=start, active_until=end,
                          source=(existing or {}).get("source", SOURCE),
                          source_id=(existing or {}).get("source_id"))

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
            if action == "algorithm_demo":
                return algorithm_demo()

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
            if action in ("snr_auto", "snr_pop"):
                on = payload.get("on")
                if not isinstance(on, bool):
                    raise ValueError("Choose On or Off.")
                if action == "snr_auto":
                    self.auto_on = on
                else:
                    self.pop_on = on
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

    def candles(self, tf="1m"):
        with self._lock:
            rows = [{"time": int(row["dt"].timestamp()),
                     **{key: row[key] for key in ("open", "high", "low", "close")}}
                    for row in self._bars_at(tf)]
            return {"bars": rows, "tf": tf, "feed": self._label(), "price": self.price,
                    "live_age": self._age(), "provider_age": self._age(),
                    "live_source": self._label()}

    def state(self):
        with self._lock:
            results = self._latest_indicators()
            board = []
            for tf, row in results.items():
                atr = row["atr"]
                gap = abs(row["ema52"] - row["ema104"])
                board.append({"tf": tf, **row, "price": self.price, "tracking": False,
                              "bull": row["ema52"] > row["ema104"],
                              "blocked": ["Indicators only"], "touching": False,
                              "in_band": False, "macd_abs": round(abs(row["macd"]), 3),
                              "nz_level": "—", "ema_gap": round(gap, 3),
                              "gap_atr": round(gap / atr, 3) if atr else 0, "atr_pts": atr})
            stamp = self._clock().timestamp()
            return deepcopy({
                "mode": "replay" if self.replay else "live",
                "snr_zones": self.zones,
                "snr_lines": self.lines,
                "snr_hit_seq": self.hit_seq,
                "snr_hit_at": self.hit_at,
                "snr_acked_seq": self.acked_seq,
                "snr_auto_on": self.auto_on,
                "snr_auto_tf": self.auto_tf,
                "snr_auto_side": self.auto_side,
                "snr_pop_on": self.pop_on,
                "snr_alerts": self.history,
                "alert_history": self.history,
                "alerts": self.history,
                "watches": [],
                "trades": [],
                "board": board,
                "indicators": results,
                "meta": {
                    "mode": "replay" if self.replay else "live",
                    "now": stamp, "feed": self._label(), "last_data": self.now.timestamp() if self.now else 0,
                    "snr_chart_price": self.price, "live_price": self.price,
                    "snr_chart_age": self._age(), "snr_chart_provider_age": self._age(),
                    "snr_chart_feed": self._label(), "live_age": self._age(),
                    "market_closed": False, "macd_muted": True,
                },
                "replay": {"index": self.index, "total": len(REPLAY), "remaining": len(REPLAY) - self.index,
                           "next_price": REPLAY[self.index] if self.replay and self.index < len(REPLAY) else None},
            })
