"""Import user-owned chart drawings from a file without accessing a TradingView session."""

from __future__ import annotations

from datetime import datetime, timezone
import re
import threading
from urllib.parse import urlsplit

import snr_engine as S
from radar_runtime import clean_price


SOURCE = "TradingView (file)"
MAX_ALERTS = 20
ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,100}")
CHART_PATH = re.compile(r"/chart/(?:[A-Za-z0-9_-]+/?)?")


def chart_url(value):
    """Accept the ordinary chart link; never fetch it or authenticate to it."""
    if value in ("", None):
        return None
    if not isinstance(value, str) or len(value) > 400:
        raise ValueError("Enter a TradingView chart URL.")
    try:
        url = urlsplit(value.strip())
    except ValueError:
        raise ValueError("Enter a TradingView chart URL.") from None
    if (url.scheme != "https" or url.netloc != "www.tradingview.com"
            or not CHART_PATH.fullmatch(url.path) or url.query or url.fragment):
        raise ValueError("Use a https://www.tradingview.com/chart/ link, with no additional parameters.")
    return url.geturl()


def _time(value, label):
    if value in ("", None):
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} must be an ISO 8601 date and time with a timezone.")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{label} must be an ISO 8601 date and time with a timezone.") from None


def _prices(row, zone):
    if zone:
        low = round(clean_price(row.get("low"), "Zone low"), 3)
        high = round(clean_price(row.get("high"), "Zone high"), 3)
        if low >= high:
            raise ValueError("Zone high must be above zone low.")
        return low, high
    price = round(clean_price(row.get("price"), "Line price"), 3)
    return price, price


def parse_drawings(payload):
    if not isinstance(payload, dict):
        raise ValueError("Drawing file must contain a JSON object.")
    drawings = payload.get("drawings")
    if not isinstance(drawings, list) or len(drawings) > MAX_ALERTS * 2:
        raise ValueError("Drawing file must contain a drawings list of up to 40 shapes.")
    seen = set()
    zones, lines = [], []
    for row in drawings:
        if not isinstance(row, dict):
            raise ValueError("Each drawing must be a JSON object.")
        ident = row.get("id")
        if not isinstance(ident, str) or not ID_PATTERN.fullmatch(ident):
            raise ValueError("Drawing IDs must contain 1–100 letters, digits, dots, hyphens or underscores.")
        if ident in seen:
            raise ValueError(f"Duplicate drawing ID: {ident}.")
        seen.add(ident)
        kind = row.get("type")
        if kind not in ("rectangle", "horizontal_line"):
            raise ValueError(f"Drawing {ident} uses an unsupported type.")
        is_zone = kind == "rectangle"
        low, high = _prices(row, is_zone)
        result = {"source_id": ident, "low": low, "high": high}
        if is_zone:
            start = _time(row.get("active_from"), "Active from")
            end = _time(row.get("active_until"), "Active until")
            if start and end and S._utc(start) >= S._utc(end):
                raise ValueError(f"Drawing {ident} ends before it starts.")
            if start:
                result["active_from"] = start
            if end:
                result["active_until"] = end
            zones.append(result)
        else:
            if row.get("active_from") is not None or row.get("active_until") is not None:
                raise ValueError(f"Drawing {ident} is a line. Only rectangles can have a time window.")
            lines.append(result)
    if len(zones) > MAX_ALERTS or len(lines) > MAX_ALERTS:
        raise ValueError("Drawing file may contain at most 20 rectangles and 20 lines.")
    return zones, lines


def _geometry(record):
    return tuple(record.get(field) for field in ("low", "high", "active_from", "active_until"))


def _stage(runtime, current, requested, is_zone, next_id):
    manual = [record for record in current if record.get("source") != SOURCE]
    existing = {record["source_id"]: record for record in current
                if record.get("source") == SOURCE}
    if len(manual) + len(requested) > MAX_ALERTS:
        raise ValueError("The 20-alert limit for each type includes existing dashboard drawings.")
    imported = unchanged = 0
    output = list(manual)
    for shape in requested:
        ident = shape["source_id"]
        previous = existing.pop(ident, None)
        if previous is not None and _geometry(previous) == _geometry(shape):
            output.append(previous)
            unchanged += 1
            continue

        index = previous["id"] if previous else next_id
        if previous is None:
            next_id += 1
        stamp = runtime._clock()
        quote = runtime._quote_required()
        try:
            if is_zone:
                end = shape.get("active_until")
                if end and S._utc(end) <= stamp:
                    raise ValueError("The zone ends in the past.")
                record = S.new_zone(
                    shape["low"], shape["high"], quote, index, stamp,
                    active_from=shape.get("active_from"), active_until=end,
                    source=SOURCE, source_id=ident,
                )
            else:
                record = S.new_line(shape["low"], quote, index, stamp)
                record["source"] = SOURCE
                record["source_id"] = ident
        except ValueError as err:
            raise ValueError(f"Drawing {ident}: {err}") from None
        output.append(record)
        imported += 1
    return output, next_id, imported, unchanged, len(existing)


class TradingViewBridge:
    """Keep a user-selected link and atomically reload their local drawing file."""

    def __init__(self):
        self._chart_url = None
        self._lock = threading.RLock()

    def status(self):
        with self._lock:
            return {"ok": True, "chart_url": self._chart_url, "mode": "manual_file"}

    def configure(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Enter a TradingView chart URL.")
        link = chart_url(payload.get("chart_url"))
        with self._lock:
            self._chart_url = link
            return self.status()

    def reload(self, runtime, payload):
        requested_zones, requested_lines = parse_drawings(payload)
        link = chart_url(payload["chart_url"]) if "chart_url" in payload else None
        # Stage both lists and the next numeric ID before committing. A rejected
        # drawing leaves the previous imported alerts and all manual alerts intact.
        with self._lock, runtime._lock:
            zones, next_id, z_imported, z_unchanged, z_removed = _stage(
                runtime, runtime.zones, requested_zones, True, runtime.next_id)
            lines, next_id, l_imported, l_unchanged, l_removed = _stage(
                runtime, runtime.lines, requested_lines, False, next_id)
            runtime.zones = zones
            runtime.lines = lines
            runtime.next_id = next_id
            if "chart_url" in payload:
                self._chart_url = link
            return {**self.status(), "imported": z_imported + l_imported,
                    "unchanged": z_unchanged + l_unchanged,
                    "removed": z_removed + l_removed,
                    "zones": len(requested_zones), "lines": len(requested_lines)}
