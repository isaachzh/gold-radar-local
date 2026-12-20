"""Pure-Python EMA, MACD, ATR and chart resampling calculations."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

SESSION_ANCHOR = datetime(2000, 1, 3, 22, 0, tzinfo=timezone.utc)   # original chart session anchor


def ema(vals: list[float], span: int) -> list[float]:
    """pandas .ewm(span=..., adjust=False).mean()"""
    a = 2.0 / (span + 1.0)
    out, prev = [], None
    for v in vals:
        prev = v if prev is None else a * v + (1 - a) * prev
        out.append(prev)
    return out


def ewm_alpha(vals: list[float], alpha: float) -> list[float]:
    """pandas .ewm(alpha=..., adjust=False).mean() — used for Wilder ATR."""
    out, prev = [], None
    for v in vals:
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def quantile(sorted_vals: list[float], q: float) -> float:
    """pandas/numpy 'linear' interpolation quantile."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def rolling_quantile(vals: list[float], window: int, q: float, min_periods: int) -> list[float | None]:
    out = []
    for i in range(len(vals)):
        seg = vals[max(0, i - window + 1):i + 1]
        out.append(quantile(sorted(seg), q) if len(seg) >= min_periods else None)
    return out


def indicators(bars: list[dict]) -> list[dict]:
    """Attach EMA-52/104, MACD(12,26,9), amp (90th pctile |macd| over 100) and Wilder ATR-14."""
    if not bars:
        return bars
    close = [b["close"] for b in bars]
    e52, e104 = ema(close, 52), ema(close, 104)
    macd = [f - s for f, s in zip(ema(close, 12), ema(close, 26))]
    signal = ema(macd, 9)
    hist = [m - s for m, s in zip(macd, signal)]
    amp = rolling_quantile([abs(m) for m in macd], 100, 0.90, 20)

    tr = []
    for i, b in enumerate(bars):
        if i == 0:
            tr.append(b["high"] - b["low"])
        else:
            pc = bars[i - 1]["close"]
            tr.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
    atr = ewm_alpha(tr, 1.0 / 14.0)

    for i, b in enumerate(bars):
        b.update(ema52=e52[i], ema104=e104[i], macd=macd[i], signal=signal[i],
                 hist=hist[i], amp=amp[i], atr=atr[i])
    return bars


_DAY_EPOCH = datetime(1970, 1, 5, tzinfo=timezone.utc)      # a Monday, so multi-day bins stay stable


def _group(bars: list[dict], key_fn) -> list[dict]:
    out: list[dict] = []
    cur = None
    for b in bars:
        k = key_fn(b["dt"])
        if k != cur:
            out.append({"dt": b["dt"], "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"]})
            cur = k
        else:
            o = out[-1]
            o["high"] = max(o["high"], b["high"])
            o["low"] = min(o["low"], b["low"])
            o["close"] = b["close"]
    return out


def resample_days(bars: list[dict], n: int) -> list[dict]:
    """2D / 3D bars: N calendar days per bin from a fixed Monday epoch (weekend bars already
    filtered upstream, so this matches how a multi-day gold chart groups)."""
    return _group(bars, lambda dt: (dt.date() - _DAY_EPOCH.date()).days // n)


def resample_week(bars: list[dict]) -> list[dict]:
    """1W bars: one per ISO week = Monday..Friday of the trading week."""
    return _group(bars, lambda dt: dt.isocalendar()[:2])


def resample(bars: list[dict], minutes: int) -> list[dict]:
    """Session-anchored OHLC resample (bar timestamped at its OPEN, like TradingView)."""
    period = timedelta(minutes=minutes)
    out: list[dict] = []
    cur_key = None
    for b in bars:
        k = int((b["dt"] - SESSION_ANCHOR) // period)
        if k != cur_key:
            out.append({"dt": SESSION_ANCHOR + k * period, "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"]})
            cur_key = k
        else:
            o = out[-1]
            o["high"] = max(o["high"], b["high"])
            o["low"] = min(o["low"], b["low"])
            o["close"] = b["close"]
    return out
