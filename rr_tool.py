"""Risk/reward tool: a trade idea drawn on the chart, with one alert when price reaches its stop loss or take profit.

Pure functions on plain dictionaries. `radar_runtime.py` owns the list, the lock and the alert history.
"""
from __future__ import annotations

from datetime import timedelta
import math

from snr_engine import _iso, _utc

RATIO = 1.5                      # a locked tool risks 1 to make 1.5
MIN_RISK = .05                   # smallest distance between entry and stop loss
NEAR = .1                        # this part of the risk away from the entry still counts as "at the entry"
BAR = timedelta(minutes=1)
ROOM = 10 * BAR                  # auto-fit keeps the right edge this far after the newest candle


def _levels(entry, stop, target) -> dict:
    """The three prices, checked: the entry always stands between stop loss and take profit."""
    try:
        entry, stop, target = (round(float(value), 3) for value in (entry, stop, target))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("The risk/reward tool needs three prices.") from None
    if not all(map(math.isfinite, (entry, stop, target))) or min(entry, stop, target) <= 0:
        raise ValueError("The risk/reward tool needs three prices.")
    if abs(entry - stop) < MIN_RISK:
        raise ValueError("The stop loss is too close to the entry.")
    if (target - entry) * (entry - stop) <= 0:
        raise ValueError("The entry must stay between the stop loss and the take profit.")
    return {"entry": entry, "stop": stop, "target": target}


def _times(start, end) -> dict:
    try:
        start, end = _utc(start), _utc(end)
    except (TypeError, ValueError, OverflowError, OSError):
        raise ValueError("Choose a valid time for the risk/reward tool.") from None
    if start >= end:
        raise ValueError("The right edge must be to the right of the entry.")
    return {"from": _iso(start), "until": _iso(end)}


def locked_target(entry, stop) -> float:
    try:
        return float(entry) + RATIO * (float(entry) - float(stop))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("The risk/reward tool needs an entry and a stop loss.") from None


def reached(tool, low, high) -> str | None:
    """The level inside this price range. Both at once counts as the stop loss: the cautious reading."""
    long = tool["target"] > tool["entry"]
    if low <= tool["stop"] if long else high >= tool["stop"]:
        return "stop"
    if high >= tool["target"] if long else low <= tool["target"]:
        return "target"
    return None


def _at_entry(tool, low, high) -> bool:
    near = NEAR * abs(tool["entry"] - tool["stop"])
    return low - near <= tool["entry"] <= high + near


def _start(tool, bars, price) -> dict:
    """A tool can begin at an older candle. What happened since then is shown on the chart, but never sent as an alert."""
    start = _utc(tool["from"])
    entered, hit = False, None
    for bar in bars:
        if _utc(bar["dt"]) + BAR <= start:
            continue
        if entered:                                     # the entry candle itself may have reached a level before the entry
            hit = reached(tool, bar["low"], bar["high"])
            if hit:
                break
        entered = entered or _at_entry(tool, bar["low"], bar["high"])
    hit = hit or reached(tool, price, price)
    tool.update(entered=entered, hit=hit, done=hit is not None, last=price)
    tool["mark"] = tool[hit] if hit else price if entered else None
    return tool


def new_tool(tool_id, entry, stop, start, end, bars, price) -> dict:
    """Entry and stop loss are drawn; the take profit follows at 1:1.5. Stop below the entry = long, above = short."""
    levels = _levels(entry, stop, locked_target(entry, stop))
    return _start({"id": int(tool_id), **levels, **_times(start, end), "fit": True, "locked": True}, bars, price)


def move(tool, changes, bars, price) -> dict:
    """New prices or times for a tool. Only new prices, or another first candle, change what it is waiting for."""
    levels = _levels(*(changes.get(key, tool[key]) for key in ("entry", "stop", "target")))
    times = _times(changes.get("from", tool["from"]), changes.get("until", tool["until"]))
    if (levels["target"] > levels["entry"]) != (tool["target"] > tool["entry"]):
        raise ValueError("The entry must stay between the stop loss and the take profit.")
    new_levels = any(levels[key] != tool[key] for key in levels)
    restart = times["from"] != tool["from"] or levels["entry"] != tool["entry"] or (tool["done"] and new_levels)
    tool.update(levels, **times)
    if restart:
        return _start(tool, bars, price)
    if new_levels:                                      # a running trade: the moved level counts from this price on
        hit = reached(tool, price, price)
        tool.update(hit=hit, done=hit is not None, last=price)
    return tool


def choose(tool, fit=None, locked=None, bars=(), price=None) -> dict:
    """The two buttons of a tool: auto-fit on or off, and the 1:1.5 lock."""
    if not all(value is None or isinstance(value, bool) for value in (fit, locked)):
        raise ValueError("Choose On or Off.")
    if fit and tool["done"]:
        raise ValueError("Price already reached a level of this tool.")
    if fit is not None:
        tool["fit"] = fit
    if locked:
        move(tool, {"target": locked_target(tool["entry"], tool["stop"])}, bars, price)
    if locked is not None:
        tool["locked"] = locked
    return tool


def follow(tools, newest) -> None:
    """Auto-fit: the right edge stays ROOM after the newest candle. It only gets wider, and stops for good at a level."""
    for tool in tools:
        if tool["fit"] and not tool["done"] and _utc(tool["until"]) < _utc(newest) + ROOM:
            tool["until"] = _iso(_utc(newest) + ROOM)


def advance(tools, price, now, tick_range=None) -> list[dict]:
    """Alerts for this quote. Like zones and lines, a level between two quotes counts as reached."""
    events = []
    for tool in tools:
        prices = (tool["last"], price, *(tick_range or ()))
        low, high = min(prices), max(prices)
        tool["last"] = price
        if tool["done"]:
            continue
        tool["entered"] = tool["entered"] or _at_entry(tool, low, high)
        hit = reached(tool, low, high)
        if hit:
            tool.update(done=True, hit=hit, mark=tool[hit])
            events.append({"kind": "rr", "level": hit, "rr_id": tool["id"], "bull": tool["target"] > tool["entry"],
                           "price": tool[hit], "at": _iso(now)})
        elif tool["entered"] and _utc(now) <= _utc(tool["until"]):
            tool["mark"] = price                        # the shaded part follows price until the right edge
    return events
