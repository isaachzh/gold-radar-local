"""Minimal support/resistance zone-touch tracker, fully separate from MACD."""
from __future__ import annotations

import math
from datetime import datetime, timezone

AUTO_TFS = ("1m", "3m", "5m")


def _utc(value=None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value=None) -> str:
    return _utc(value).isoformat(timespec="seconds")


def _number(value, label: str) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be a number") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} must be above zero")
    return value


def side_for_zone(low, high, price) -> bool:
    """Return True for LONG, False for SHORT, inferred at arm time."""
    low, high, price = _number(low, "Zone low"), _number(high, "Zone high"), _number(price, "Live price")
    if low >= high:
        raise ValueError("Zone high must be above zone low")
    if price > high:
        return True
    if price < low:
        return False
    raise ValueError("Price is already inside this zone; draw it after price leaves or choose another zone")


def new_zone(low, high, price, zone_id: int, now=None, *, active_from=None,
             active_until=None, source=None, source_id=None) -> dict:
    low, high = round(_number(low, "Zone low"), 3), round(_number(high, "Zone high"), 3)
    bull = side_for_zone(low, high, price)
    start = _safe_iso(active_from)
    end = _safe_iso(active_until)
    if start and end and _utc(start) >= _utc(end):
        raise ValueError("Zone end time must be after its start time")
    zone = {
        "id": int(zone_id), "low": low, "high": high, "bull": bull,
        "status": "armed", "stage": "armed", "created": _iso(now), "touched_at": None,
        "events": [], "event_seq": 0,
        "ack_event": 0, "last_price": float(price),
    }
    if start:
        zone["active_from"] = start
    if end:
        zone["active_until"] = end
    if source:
        zone["source"] = str(source)
    if source_id:
        zone["source_id"] = str(source_id)
    return zone


def new_line(level, price, line_id: int, now=None) -> dict:
    """A breakout line: one price level that alerts once when price reaches it. It is stored as a
    zone with low == high (kind "line") so the same touch, ACK and alert path serves both. The
    side is the breakout direction: a line above price is a LONG breakout, below is SHORT."""
    level, price = round(_number(level, "Line price"), 3), _number(price, "Live price")
    if abs(price - level) < 0.005:
        raise ValueError("Price is on that level right now; place the line above or below price")
    return {
        "id": int(line_id), "kind": "line", "low": level, "high": level, "bull": level > price,
        "status": "armed", "stage": "armed", "created": _iso(now), "touched_at": None,
        "events": [], "event_seq": 0, "ack_event": 0, "last_price": float(price),
    }


def _safe_iso(value, fallback=None):
    if value in (None, ""):
        return fallback
    try:
        return _iso(value)
    except (TypeError, ValueError, OverflowError):
        return fallback


def normalise_zone(raw) -> dict | None:
    """Repair a zone and erase retired breakout/retest state from older versions."""
    if not isinstance(raw, dict):
        return None
    try:
        zone = dict(raw)
        zone["id"] = int(zone["id"])
        zone["low"] = _number(zone["low"], "Zone low")
        zone["high"] = _number(zone["high"], "Zone high")
        line = zone.get("kind") == "line"
        bad_width = zone["low"] != zone["high"] if line else zone["low"] >= zone["high"]
        if bad_width or not isinstance(zone.get("bull"), bool):
            return None
        if not line:
            zone.pop("kind", None)
    except (KeyError, TypeError, ValueError):
        return None
    zone["created"] = _safe_iso(zone.get("created"), _iso())
    zone["touched_at"] = _safe_iso(zone.get("touched_at"))
    old_status = zone.get("status")
    if old_status in ("touch", "breakout", "retest"):
        old_status = "armed"
    zone["status"] = old_status if old_status in ("armed", "stopped", "expired") else "armed"
    zone["stage"] = "touch" if zone["touched_at"] else zone["status"]
    start = _safe_iso(zone.get("active_from"))
    end = _safe_iso(zone.get("active_until"))
    if start and end and _utc(start) >= _utc(end):
        return None
    if start:
        zone["active_from"] = start
    else:
        zone.pop("active_from", None)
    if end:
        zone["active_until"] = end
    else:
        zone.pop("active_until", None)
    for field in ("source", "source_id"):
        if zone.get(field) is not None:
            zone[field] = str(zone[field])[:200]
        else:
            zone.pop(field, None)

    raw_events = zone.get("events") if isinstance(zone.get("events"), list) else []
    events = []
    for row in raw_events:
        if not isinstance(row, dict) or row.get("kind") != "touch":
            continue
        try:
            item = dict(row)
            item["id"] = max(1, int(item.get("id", len(events) + 1)))
            item["at"] = _safe_iso(item.get("at"), zone["created"])
            events.append(item)
        except (TypeError, ValueError, OverflowError):
            continue
    zone["events"] = events[-1:]
    zone["event_seq"] = max([e["id"] for e in zone["events"]] + [0])
    try:
        zone["ack_event"] = max(0, min(int(zone.get("ack_event", 0)), zone["event_seq"]))
    except (TypeError, ValueError, OverflowError):
        zone["ack_event"] = 0

    zone.pop("latest_event", None)
    if zone["events"]:
        zone["latest_event"] = zone["events"][-1]
    for retired in ("scan_from", "cursor", "candidate", "candidates", "candidate_seq",
                    "breakouts", "break_seq"):
        zone.pop(retired, None)
    try:
        last_price = float(zone.get("last_price"))
        zone["last_price"] = last_price if math.isfinite(last_price) and last_price > 0 else None
    except (TypeError, ValueError, OverflowError):
        zone["last_price"] = None
    return zone


def effective_reminders(macd_manual, auto_on, auto_tf, snr_manual=None) -> list[str]:
    """Union independent reminder owners without letting one strategy cancel another."""
    result = {tf for tf in (macd_manual or []) if isinstance(tf, str)}
    result.update(tf for tf in (snr_manual or []) if isinstance(tf, str))
    if auto_on and auto_tf in AUTO_TFS:
        result.add(auto_tf)
    return sorted(result)


def merge_bars(old, fresh, keep=1500, preserve_after=None) -> list[dict]:
    """Merge REST history, optionally preserving WebSocket-built live extrema."""
    old_map = {_iso(b["dt"]): dict(b) for b in old or []}
    by_time = dict(old_map)
    preserve_after = _utc(preserve_after) if preserve_after is not None else None
    for bar in fresh or []:
        key = _iso(bar["dt"])
        prior = old_map.get(key)
        if prior and preserve_after is not None and _utc(bar["dt"]) >= preserve_after:
            row = dict(bar)
            row["open"] = prior["open"]
            row["high"] = max(float(prior["high"]), float(row["high"]))
            row["low"] = min(float(prior["low"]), float(row["low"]))
            row["close"] = prior["close"]
            by_time[key] = row
        else:
            by_time[key] = dict(bar)
    return [by_time[key] for key in sorted(by_time)][-keep:]


def apply_tick(bars, price, now=None) -> list[dict]:
    """Fold a live tick into a raw 1m candle series without indicator work."""
    if not bars:
        return []
    price = float(price)
    minute = _utc(now).replace(second=0, microsecond=0)
    out = [dict(b) for b in bars]
    last = _utc(out[-1]["dt"])
    if minute < last:
        return out[-1500:]
    if minute > last:
        out.append({"dt": minute, "open": price, "high": price, "low": price, "close": price})
    else:
        cur = dict(out[-1])
        cur["high"] = max(float(cur["high"]), price)
        cur["low"] = min(float(cur["low"]), price)
        cur["close"] = price
        out[-1] = cur
    return out[-1500:]


def _event(zone, kind: str, now, **details) -> dict:
    zone["event_seq"] = int(zone.get("event_seq", 0)) + 1
    event = {
        "id": zone["event_seq"], "zone_id": zone["id"], "kind": kind,
        "bull": zone["bull"], "at": _iso(now), **details,
    }
    zone.setdefault("events", []).append(event)
    zone["events"] = zone["events"][-60:]
    zone["latest_event"] = event
    zone["stage"] = kind
    return event


def _crossed_zone(previous, current, low, high) -> bool:
    if current is not None and low <= current <= high:
        return True
    if previous is None or current is None:
        return False
    return min(float(previous), current) <= high and max(float(previous), current) >= low


def advance(zones: list[dict], bars: list[dict], live_price=None, now=None,
            tick_range=None) -> list[dict]:
    """Emit at most one touch event per zone, from either a live crossing or candle overlap.

    `tick_range` = (lowest, highest) quote since the previous call. Candles older than the zone are
    never replayed, so in the minute a zone is armed only quotes can catch a wick; sampling just the
    latest price missed one that came and went between two passes (found 2026-11-30)."""
    now = _utc(now)
    price = float(live_price) if live_price is not None else None
    ordered = []
    for raw in bars or []:
        try:
            row = dict(raw)
            _utc(row["dt"])
            for field in ("open", "high", "low", "close"):
                row[field] = float(row[field])
            ordered.append(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    ordered.sort(key=lambda b: _utc(b["dt"]))
    events = []

    for raw_zone in zones:
        zone = normalise_zone(raw_zone)
        if zone is None:
            continue
        raw_zone.clear()
        raw_zone.update(zone)
        zone = raw_zone
        if zone["status"] in ("stopped", "expired"):
            continue
        previous_price = zone.get("last_price")
        if price is not None:
            zone["last_price"] = price
        # Rearmed while price was inside the zone: it arms at the first price outside it, and that side sets the direction.
        if zone.get("rearm"):
            if price is not None and not zone["low"] <= price <= zone["high"]:
                zone.setdefault("active_from", zone["created"])
                zone.update(bull=side_for_zone(zone["low"], zone["high"], price), stage="armed",
                            created=_iso(now), touched_at=None)
                del zone["rearm"]
            continue
        if zone.get("touched_at"):
            continue
        # Never replay the part of a candle that happened before this fresh zone was armed.
        # Imported TradingView rectangles intentionally receive a new `created` time on every
        # reload, so an old overlap in the current M1 candle cannot create an immediate stale ping.
        created_at = _utc(zone["created"])
        active_from = _utc(zone["active_from"]) if zone.get("active_from") else created_at
        scan_from = max(created_at, active_from)
        active_until = _utc(zone["active_until"]) if zone.get("active_until") else None
        if now < scan_from:
            continue
        touched_bar = next((b for b in ordered if _utc(b["dt"]) >= scan_from and
                            (active_until is None or _utc(b["dt"]) <= active_until) and
                            float(b["low"]) <= zone["high"] and float(b["high"]) >= zone["low"]), None)
        live_active = active_until is None or now <= active_until
        crossed = _crossed_zone(previous_price, price, zone["low"], zone["high"]) or (
            price is not None and tick_range is not None
            and tick_range[0] <= zone["high"] and tick_range[1] >= zone["low"])
        if not (live_active and crossed) and not touched_bar:
            if active_until is not None and now > active_until:
                zone["status"] = "expired"
                zone["stage"] = "expired"
            continue
        touched_at = _utc(touched_bar["dt"]) if touched_bar else now
        zone["touched_at"] = _iso(touched_at)
        touch_price = (price if price is not None else
                       max(zone["low"], min(zone["high"], float(touched_bar["close"]))))
        line = {"line": True, "level": zone["low"]} if zone.get("kind") == "line" else {}
        events.append(_event(zone, "touch", touched_at, price=round(touch_price, 3), **line))
    return events
