"""The original EMA/MACD setup rules, adapted to local-only radar state."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import threading

from indicators_lite import indicators, SESSION_ANCHOR

TF_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "45m": 45,
              "1h": 60, "2h": 120, "3h": 180, "4h": 240, "6h": 360, "12h": 720}
SCAN_TFS = ["15m", "30m", "45m", "1h", "2h", "3h", "4h", "6h", "12h"]
NZ_RATIO = {"15m": 1.00, "30m": 1.56, "45m": 1.88, "1h": 2.25, "2h": 3.05,
            "3h": 3.85, "4h": 4.34, "6h": 5.23, "12h": 8.53}
X_AUTO = 0.24
TOUCH_TOL_ATR = 0.05
FEED_UNCERTAINTY = 3.0
EMA_CROSS_MIN = 15
MIDPOINT_MIN_GAP_ATR = 1.8
MAX_REMINDER_MARKS = 20
BE_PCT_DEFAULT = 50

DEFAULT_REMIND_AT = {
    "1m": [10], "3m": [20], "5m": [20], "15m": [60], "30m": [300, 60],
    "45m": [300, 60], "1h": [900, 60], "2h": [900, 300, 60],
    "3h": [900, 300, 60], "4h": [3600, 900, 300, 60],
    "6h": [3600, 900, 60], "12h": [3600, 900, 60],
}


def _round2(value):
    return round(float(value), 2)


def _any(bars, n, fn) -> bool:
    return any((fn(b) for b in bars[-n:]))


def validate_reminder_times(tf: str, raw) -> list[int]:
    if tf not in TF_MINUTES:
        raise ValueError('Unknown timeframe')
    if not isinstance(raw, list) or not raw:
        raise ValueError('Keep at least one alert time, or switch this timeframe off')
    if len(raw) > MAX_REMINDER_MARKS:
        raise ValueError(f'Use no more than {MAX_REMINDER_MARKS} alert times')
    limit = TF_MINUTES[tf] * 60
    result = set()
    for value in raw:
        if isinstance(value, bool):
            raise ValueError('Alert times must be whole seconds')
        try:
            number = float(value)
            sec = int(number)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('Alert times must be whole seconds') from None
        if number != sec:
            raise ValueError('Alert times must be whole seconds')
        if sec < 1 or sec >= limit:
            raise ValueError(f'{tf} times must be between 1 and {limit - 1} seconds')
        result.add(sec)
    return sorted(result, reverse=True)


def due_reminder_marks(schedule, done, seconds_left):
    eligible = [mark for mark in schedule if mark not in done and seconds_left <= mark]
    return (eligible, min(eligible) if eligible else None)


def is_touching(b: dict) -> bool:
    if not b.get('atr'):
        return False
    tol = TOUCH_TOL_ATR * b['atr'] + FEED_UNCERTAINTY
    return b['low'] - tol <= b['ema52'] <= b['high'] + tol


def trade_levels(t: dict) -> dict:
    sign = 1 if t['bull'] else -1
    pts = abs(float(t.get('sl_points') or 0))
    rr = float(t.get('rr') or 3)
    be_pct = float(t.get('be_pct') if t.get('be_pct') is not None else BE_PCT_DEFAULT)
    entry = float(t['entry'])
    t['sl_points'] = _round2(pts)
    t['rr'] = rr
    t['be_pct'] = be_pct
    t['sl'] = _round2(entry - sign * pts)
    t['tp_points'] = _round2(pts * rr)
    t['tp'] = _round2(entry + sign * pts * rr)
    if be_pct <= 0:
        t['be_rr'] = t['be_points'] = t['be'] = None
    else:
        t['be_rr'] = round(rr * be_pct / 100.0, 3)
        t['be_points'] = _round2(pts * t['be_rr'])
        t['be'] = _round2(entry + sign * pts * t['be_rr'])
    return t


class MacdRuntime:
    """Local dashboard state. Updates receive feed candles and never place trades."""

    def __init__(self):
        self.lock = threading.RLock()
        self.clock = datetime.now(timezone.utc)
        self.price = None
        self.board = []
        self.alerts = []
        self.watches = []
        self.trades = []
        self.history = []
        self.notifications = []
        self.reminders = set()
        self.remind_custom = {}
        self.fired = {}
        self.episode = set()
        self.last_alert = {}
        self.nz = 2.2
        self.muted = False
        self.watcher_muted = False
        self.next_id = 1
        self.event_seq = 0

    def nz_level(self, tf, amp=None):
        if self.nz is None:
            return X_AUTO * amp if amp else 0.0
        return self.nz * NZ_RATIO.get(tf, 1.0)

    def snapshot(self, tf: str, bars: list[dict]) -> dict | None:
        if not bars or len(bars) < 120:
            return None
        b = bars[-1]
        if not b['amp'] or not b['atr']:
            return None
        bull = b['ema52'] > b['ema104']
        ratio = abs(b['macd']) / b['amp']
        dist = (b['close'] - b['ema52']) / b['atr']
        tol = TOUCH_TOL_ATR * b['atr'] + FEED_UNCERTAINTY
        touching = b['low'] - tol <= b['ema52'] <= b['high'] + tol
        mid = lambda x: (x['ema52'] + x['ema104']) / 2
        _gap_atr = abs(b['ema52'] - b['ema104']) / b['atr'] if b['atr'] else 0
        _mid_on = _gap_atr >= MIDPOINT_MIN_GAP_ATR
        if bull:
            blocks = [('midpoint', _mid_on and _any(bars, 8, lambda x: x['close'] < mid(x))), ('EMA-104 break', _any(bars, 15, lambda x: x['close'] < x['ema104'])), ('touched 104', _any(bars, 2, lambda x: x['low'] <= x['ema104'])), ('line order', not b['hist'] < 0)]
        else:
            blocks = [('midpoint', _mid_on and _any(bars, 8, lambda x: x['close'] > mid(x))), ('EMA-104 break', _any(bars, 15, lambda x: x['close'] > x['ema104'])), ('touched 104', _any(bars, 2, lambda x: x['high'] >= x['ema104'])), ('line order', not b['hist'] > 0)]
        _up = [x['ema52'] > x['ema104'] for x in bars[-EMA_CROSS_MIN:]]
        blocks.append(('EMA cross too fresh', len(_up) < EMA_CROSS_MIN or len(set(_up)) > 1))
        curl = 0
        for i in range(len(bars) - 1, 0, -1):
            d = bars[i]['hist'] - bars[i - 1]['hist']
            if d > 0 if bull else d < 0:
                curl += 1
            else:
                break
        gap_atr = _gap_atr
        
        try:
            age_min = (self.clock - b['dt']).total_seconds() / 60
            fresh = age_min <= TF_MINUTES.get(tf, 15) * 2 + 10
        except Exception:
            fresh = True
        return dict(tf=tf, tracking=bool(fresh), bull=bool(bull), price=round(b['close'], 2), atr_pts=round(b['atr'], 2), ema_gap=round(abs(b['ema52'] - b['ema104']), 2), gap_atr=round(gap_atr, 2), mid_active=bool(gap_atr >= MIDPOINT_MIN_GAP_ATR), ema52=round(b['ema52'], 2), ema104=round(b['ema104'], 2), dist_atr=round(dist, 2), ratio=round(ratio, 3), in_band=bool(abs(b['macd']) <= self.nz_level(tf, b['amp'])), nz_level=round(self.nz_level(tf, b['amp']), 3), amp=round(b['amp'], 4), macd_abs=round(abs(b['macd']), 3), touching=bool(touching), curl_bars=curl, color_ok=bool(b['close'] > b['open'] if bull else b['close'] < b['open']), blocked=[n for (n, hit) in blocks if hit])

    def evaluate(self, tf: str, bars: list[dict]) -> dict | None:
        if len(bars) < 120:
            return None
        b = bars[-1]
        if not b['amp'] or b['amp'] <= 0 or (not b['atr']) or (b['atr'] <= 0):
            return None
        if abs(b['macd']) > self.nz_level(tf, b['amp']):
            return None
        tol = TOUCH_TOL_ATR * b['atr'] + FEED_UNCERTAINTY
        if not b['low'] - tol <= b['ema52'] <= b['high'] + tol:
            return None
        bull = b['ema52'] > b['ema104']
        mid = lambda x: (x['ema52'] + x['ema104']) / 2
        gap_atr = abs(b['ema52'] - b['ema104']) / b['atr'] if b['atr'] else 0
        use_mid = gap_atr >= MIDPOINT_MIN_GAP_ATR
        if bull:
            if use_mid and _any(bars, 8, lambda x: x['close'] < mid(x)):
                return None
            if _any(bars, 15, lambda x: x['close'] < x['ema104']):
                return None
            if _any(bars, 2, lambda x: x['low'] <= x['ema104']):
                return None
            if not b['hist'] < 0:
                return None
        else:
            if use_mid and _any(bars, 8, lambda x: x['close'] > mid(x)):
                return None
            if _any(bars, 15, lambda x: x['close'] > x['ema104']):
                return None
            if _any(bars, 2, lambda x: x['high'] >= x['ema104']):
                return None
            if not b['hist'] > 0:
                return None
        up = [x['ema52'] > x['ema104'] for x in bars[-EMA_CROSS_MIN:]]
        if len(up) < EMA_CROSS_MIN or len(set(up)) > 1:
            return None
        curl_bars = 0
        for i in range(len(bars) - 1, 0, -1):
            d = bars[i]['hist'] - bars[i - 1]['hist']
            if d > 0 if bull else d < 0:
                curl_bars += 1
            else:
                break
        color_ok = b['close'] > b['open'] if bull else b['close'] < b['open']
        return dict(tf=tf, bull=bool(bull), price=round(b['close'], 2), macd=round(b['macd'], 4), ratio=round(abs(b['macd']) / b['amp'], 3), curl_bars=curl_bars, color_ok=bool(color_ok), bar_time=str(b['dt']))

    def entry_check(self, watch: dict, bars: list[dict]) -> tuple[bool, str]:
        (b, p) = (bars[-1], bars[-2])
        bull = watch['bull']
        curl = b['hist'] > p['hist'] if bull else b['hist'] < p['hist']
        color = b['close'] > b['open'] if bull else b['close'] < b['open']
        order = b['hist'] < 0 if bull else b['hist'] > 0
        why = f"curl={('Y' if curl else 'n')} colour={('Y' if color else 'n')} lineorder={('Y' if order else 'n')}"
        return (bool(curl and color and order), why)

    def death_check(self, watch: dict, bars: list[dict]) -> str | None:
        if watch.get('death_overridden'):
            return None
        b = bars[-1]
        if not b['amp'] or b['amp'] <= 0:
            return None
        if abs(b['macd']) > self.nz_level(watch['tf'], b['amp']):
            return 'MACD left the near-zero zone'
        mid = lambda x: (x['ema52'] + x['ema104']) / 2
        gap_atr = abs(b['ema52'] - b['ema104']) / b['atr'] if b['atr'] else 0
        use_mid = gap_atr >= MIDPOINT_MIN_GAP_ATR
        if watch['bull']:
            if use_mid and _any(bars, 2, lambda x: x['close'] < mid(x)):
                return 'candle closed past the EMA midpoint'
            if _any(bars, 2, lambda x: x['close'] < x['ema104']):
                return 'candle closed beyond the EMA-104'
        else:
            if use_mid and _any(bars, 2, lambda x: x['close'] > mid(x)):
                return 'candle closed past the EMA midpoint'
            if _any(bars, 2, lambda x: x['close'] > x['ema104']):
                return 'candle closed beyond the EMA-104'
        return None

    def _iso_now(self):
        return self.clock.isoformat(timespec="seconds")

    def _new_id(self):
        result = self.next_id
        self.next_id += 1
        return result

    def _notify(self, title, detail):
        if self.muted:
            return
        self.event_seq += 1
        self.notifications.append({"seq": self.event_seq, "title": title,
                                   "detail": detail, "at": self._iso_now()})
        self.notifications = self.notifications[-60:]

    def _next_close(self, tf):
        period = timedelta(minutes=TF_MINUTES[tf])
        index = (self.clock - SESSION_ANCHOR) // period + 1
        return SESSION_ANCHOR + index * period

    def _schedule(self, tf):
        return self.remind_custom.get(tf, DEFAULT_REMIND_AT[tf])

    def _retire_pending(self, tf, why):
        for row in self.alerts:
            if row["tf"] == tf and row["status"] == "pending" and not row.get("is_test"):
                row.update(status="expired", expired_why=why)

    def _scan(self, frames):
        best = {}
        pending = {a["tf"]: a for a in self.alerts if a["status"] == "pending" and not a.get("is_test")}
        for tf in SCAN_TFS:
            bars = frames.get(tf, [])
            board = self.snapshot(tf, bars)
            if not board or not board["tracking"]:
                continue
            last = bars[-1]
            left_band = abs(last["macd"]) > self.nz_level(tf, last["amp"])
            if left_band or not is_touching(last):
                self.episode.discard(tf)
            if left_band:
                self._retire_pending(tf, "MACD left the near-zero zone")
            elif board["blocked"]:
                self._retire_pending(tf, board["blocked"][0])
            if not is_touching(last):
                continue
            candidate = self.evaluate(tf, bars)
            if not candidate:
                continue
            if tf in self.episode and tf not in pending:
                continue
            side = candidate["bull"]
            if side not in best or TF_MINUTES[tf] > TF_MINUTES[best[side]["tf"]]:
                best[side] = candidate
        for candidate in best.values():
            tf = candidate["tf"]
            if self.clock.timestamp() - self.last_alert.get(tf, 0) < TF_MINUTES[tf] * 60:
                continue
            self.episode.add(tf)
            self.last_alert[tf] = self.clock.timestamp()
            existing = next((a for a in self.alerts if a["tf"] == tf and a["status"] == "pending"
                             and not a.get("is_test")), None)
            if existing:
                existing.update(candidate)
                existing["repeats"] += 1
                existing["last_ping"] = self._iso_now()
            else:
                self.alerts.insert(0, {**candidate, "id": self._new_id(), "status": "pending",
                                       "repeats": 0, "at": self._iso_now()})
            side = "LONG" if candidate["bull"] else "SHORT"
            self._notify(f"MACD {side} · {tf} at EMA-52",
                         f"{candidate['price']:.2f} · Watch for the curl and candle colour.")
        alive = [a for a in self.alerts if a["status"] == "pending"]
        dead = [a for a in self.alerts if a["status"] != "pending"][:8]
        self.alerts = sorted(alive + dead, key=lambda a: a["at"], reverse=True)

    def _watch_entries(self, frames):
        for watch in self.watches:
            if watch["status"] != "watching" or watch.get("is_test"):
                continue
            bars = frames.get(watch["tf"], [])
            board = self.snapshot(watch["tf"], bars)
            if not board or not board["tracking"]:
                continue
            reason = self.death_check(watch, bars)
            if reason:
                watch.update(status="died", death_reason=reason)
                self._notify(f"Stopped watching {watch['tf']}", reason)
                continue
            if self.watcher_muted or self.muted:
                continue
            ok, why = self.entry_check(watch, bars)
            bar = str(bars[-1]["dt"])
            if ok and bar != watch.get("last_entry_ping"):
                watch["last_entry_ping"] = bar
                side = "LONG" if watch["bull"] else "SHORT"
                self._notify(f"MACD {side} · ENTRY forming · {watch['tf']}", why)

    def _watch_trades(self):
        if self.price is None:
            return
        for trade in self.trades:
            if trade["status"] != "open" or not trade["sl_points"] or trade.get("is_test"):
                continue
            reached = lambda level: self.price >= level if trade["bull"] else self.price <= level
            beyond = lambda level: self.price <= level if trade["bull"] else self.price >= level
            hits = trade["hit"]
            side = "LONG" if trade["bull"] else "SHORT"
            if trade.get("be") and not hits.get("be") and reached(trade["be"]):
                hits["be"] = self._iso_now()
                self._notify(f"MACD {side} · BREAK-EVEN point · {trade['tf']}",
                             f"{self.price:.2f} · {trade['be_rr']}R reached")
            if reached(trade["tp"]):
                hits["tp"] = self._iso_now()
                trade["status"] = "tp"
                self._notify(f"MACD {side} · TAKE PROFIT hit · {trade['tf']}",
                             f"{self.price:.2f} · +{trade['rr']}R")
            elif beyond(trade["sl"]):
                hits["sl"] = self._iso_now()
                trade["status"] = "sl"
                self._notify(f"MACD {side} · STOP LOSS hit · {trade['tf']}",
                             f"{self.price:.2f} · -1R")

    def _check_reminders(self):
        # Keep only the current closing candle for each timeframe.
        for tf in self.reminders:
            close = self._next_close(tf)
            left = (close - self.clock).total_seconds()
            previous, done = self.fired.get(tf, (None, set()))
            if previous != close:
                done = set()
            marks, nearest = due_reminder_marks(self._schedule(tf), done, left)
            done.update(marks)
            self.fired[tf] = (close, done)
            if nearest is not None:
                self._notify(f"{tf} candle closes soon", f"{int(left)}s before close.")

    def update(self, bars_by_tf, now, price, evaluate=True):
        """Scan chronological OHLC frames and claim each event once."""
        with self.lock:
            if isinstance(now, datetime):
                self.clock = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
            elif now is not None:
                self.clock = datetime.fromtimestamp(float(now), timezone.utc)
            else:
                self.clock = datetime.now(timezone.utc)
            self.price = price
            frames = {}
            for tf in SCAN_TFS:
                rows = [dict(row) for row in bars_by_tf.get(tf, [])]
                for row in rows:
                    stamp = row.get("dt", row.get("time"))
                    if isinstance(stamp, datetime):
                        row["dt"] = stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
                    elif isinstance(stamp, str):
                        row["dt"] = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    else:
                        row["dt"] = datetime.fromtimestamp(float(stamp), timezone.utc)
                if rows and "amp" not in rows[-1]:
                    rows = indicators(rows)
                frames[tf] = rows
            self.board = [row for tf in SCAN_TFS if (row := self.snapshot(tf, frames[tf]))]
            if evaluate:
                self._scan(frames)
                self._watch_entries(frames)
                self._watch_trades()
                if price is not None:
                    self._check_reminders()

    def state(self):
        with self.lock:
            return deepcopy({"board": self.board, "watches": self.watches, "trades": self.trades,
                             "alerts": self.alerts, "history": self.history,
                             "notifications": self.notifications, "reminders": sorted(self.reminders),
                             "meta": {"now": self.clock.timestamp(), "live_price": self.price,
                                      "watcher_muted": self.watcher_muted, "macd_muted": self.muted,
                                      "nz15": self.nz,
                                      "closes": {tf: self._next_close(tf).isoformat() for tf in TF_MINUTES},
                                      "remind_at": {tf: self._schedule(tf) for tf in TF_MINUTES},
                                      "remind_defaults": DEFAULT_REMIND_AT, "remind_custom": self.remind_custom}})

    def _set_trade(self, trade, payload):
        updated = dict(trade)
        try:
            for key in ("sl_points", "rr", "be_pct", "entry"):
                if payload.get(key) is not None:
                    updated[key] = float(payload[key])
            if payload.get("sl") is not None:
                updated["sl_points"] = abs(float(payload["sl"]) - updated["entry"])
            if payload.get("tp") is not None and updated["sl_points"] > 0:
                sign = 1 if updated["bull"] else -1
                updated["rr"] = round(sign * (float(payload["tp"]) - updated["entry"]) /
                                      updated["sl_points"], 3)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Invalid trade level") from None
        if not all(math.isfinite(updated[k]) for k in ("sl_points", "rr", "be_pct", "entry")):
            raise ValueError("Invalid trade level")
        if not (updated["sl_points"] > 0 and updated["rr"] > 0 and
                0 <= updated["be_pct"] <= 100 and updated["entry"] > 0):
            raise ValueError("Invalid trade level")
        trade.update(trade_levels(updated))
        trade.update(hit={}, status="open")

    def action(self, payload):
        with self.lock:
            act, aid = payload.get("action"), payload.get("id")
            tf = payload.get("tf")
            if act == "nz":
                raw = payload.get("value")
                value = None if str(raw).lower() == "auto" else round(float(raw), 3)
                if value is not None and not 0.02 <= value <= 20:
                    raise ValueError("Near-zero level must be between 0.02 and 20")
                self.nz = value
                for row in self.board:
                    level = self.nz_level(row["tf"], row["amp"])
                    row.update(nz_level=round(level, 3), in_band=row["macd_abs"] <= level)
            elif act == "watcher":
                self.watcher_muted = bool(payload.get("muted"))
            elif act == "macd_alerts":
                self.muted = bool(payload.get("muted"))
            elif act in ("remind", "remind_times"):
                if tf not in TF_MINUTES:
                    raise ValueError("Unknown timeframe")
                if act == "remind":
                    if payload.get("on"):
                        self.reminders.add(tf)
                    else:
                        self.reminders.discard(tf)
                else:
                    raw = payload.get("seconds")
                    if raw is None:
                        self.remind_custom.pop(tf, None)
                    else:
                        self.remind_custom[tf] = validate_reminder_times(tf, raw)
                    close = self._next_close(tf)
                    left = (close - self.clock).total_seconds()
                    previous, done = self.fired.get(tf, (None, set()))
                    if previous != close:
                        done = set()
                    done.update(mark for mark in self._schedule(tf) if left <= mark)
                    self.fired[tf] = (close, done)
                    return {"ok": True, "remind_at": self._schedule(tf), "custom": raw is not None}
            elif act == "test_setup":
                tf = tf if tf in TF_MINUTES else "15m"
                price = self.price if self.price is not None else 2500.0
                self.alerts.insert(0, {"tf": tf, "bull": True, "price": round(price, 2),
                                       "macd": 0, "ratio": 0, "curl_bars": 1, "color_ok": True,
                                       "bar_time": "TEST", "is_test": True, "id": self._new_id(),
                                       "status": "pending", "repeats": 0, "at": self._iso_now()})
                self._notify("MACD TEST setup created", "Rehearsal only.")
            elif act == "test_clear":
                for key in ("alerts", "watches", "trades"):
                    setattr(self, key, [row for row in getattr(self, key) if not row.get("is_test")])
            elif act == "clear_missed":
                self.alerts = [row for row in self.alerts if row["status"] == "pending"]
            elif act == "drop":
                self.alerts = [row for row in self.alerts if row["id"] != aid]
            elif act in ("accept", "skip"):
                alert = next((row for row in self.alerts if row["id"] == aid and row["status"] == "pending"), None)
                if alert:
                    alert["status"] = "accepted" if act == "accept" else "skipped"
                    if act == "accept":
                        self.watches.insert(0, {"id": aid, "tf": alert["tf"], "bull": alert["bull"],
                                                "since": alert["at"], "status": "watching",
                                                "is_test": bool(alert.get("is_test"))})
                        if not alert.get("is_test"):
                            self.reminders.add(alert["tf"])
            elif act in ("stop", "keep", "took"):
                watch = next((row for row in self.watches if row["id"] == aid), None)
                if watch:
                    if act == "stop":
                        watch["status"] = "stopped"
                    elif act == "keep":
                        watch.update(status="watching", death_overridden=True)
                    elif act == "took":
                        price = self.price or next((row["price"] for row in self.board if row["tf"] == watch["tf"]), None)
                        if watch.get("is_test") and price is None:
                            price = 2500
                        if price is None:
                            raise ValueError("Wait for a current price")
                        watch["status"] = "taken"
                        if not watch.get("is_test"):
                            self.reminders.discard(watch["tf"])
                        if not any(row["id"] == aid for row in self.trades):
                            self.trades.insert(0, trade_levels({"id": aid, "tf": watch["tf"],
                                "bull": watch["bull"], "entry": _round2(price), "sl_points": 0,
                                "rr": 3.0, "be_pct": BE_PCT_DEFAULT, "status": "setup", "hit": {},
                                "is_test": watch.get("is_test", False), "opened": self._iso_now()}))
            elif act in ("trade_set", "trade_close", "trade_drop", "trade_restore", "trade_collapse"):
                trade = next((row for row in self.trades if row["id"] == aid), None)
                if trade:
                    if act == "trade_set":
                        self._set_trade(trade, payload)
                    elif act == "trade_close":
                        trade["status"] = "closed"
                    elif act == "trade_drop":
                        self.trades.remove(trade)
                    elif act == "trade_collapse":
                        trade["collapsed"] = not trade.get("collapsed")
                    elif act == "trade_restore":
                        trade.update(sl_points=0, status="setup", hit={})
                        trade_levels(trade)
            else:
                raise ValueError("Unknown MACD action")
            self.history.insert(0, f"{self.clock:%m-%d %H:%M} {act}" + (f" #{aid}" if aid else ""))
            self.history = self.history[:60]
            return {"ok": True}
