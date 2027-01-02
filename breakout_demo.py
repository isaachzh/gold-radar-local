"""Finds swing highs and lows, breakouts and pullbacks. The chart draws the levels and a pullback sends an alert."""
from __future__ import annotations

from dataclasses import dataclass

THETA = 3.0    # the swing must move at least this many points away ("obvious ones only")
LEFT = 15      # ...and be the lowest low (highest high) of the 15 minutes before it
RIGHT = 10     # ...and of the 10 minutes after it (so it shows ~10 min after it forms)
# A touch back to a broken line is a RETEST only after a real breakout leg (prototype rule):
RT_MOVE = 3.0     # price got at least 3 points past the line...
RT_CANDLES = 3    # ...and stayed past it for 3 candles after the break candle (candles fully past the line)
RT_BIG = 5.0      # or it got 5+ points past the line: then the candle count doesn't matter ("pips override candles")
SHOW = 4       # draw at most the 4 nearest unbroken levels (bounded display)


@dataclass
class Bar:
    t: int
    o: float
    h: float
    l: float
    c: float


@dataclass
class Level:
    price: float
    formed: int                 # bar index of the swing point
    shown: int                  # first bar where the bot can know it
    broken: int | None = None   # bar of the close beyond it
    retest: int | None = None   # bar of the retest
    leg: float = 0.0            # furthest price got past the line, counting only candles fully past it
    held: int = 0               # how many such candles in a row (a touch of the line starts over)


def zigzag(bars, theta):
    """(kind 'H'/'L', price, index of the extreme, index where a `theta` move away confirmed it)."""
    piv, mode = [], "up"
    ext, ext_i, opp, opp_i = bars[0].h, 0, float("inf"), None
    for i in range(1, len(bars)):
        b = bars[i]
        if mode == "up":
            if b.h >= ext:
                ext, ext_i, opp, opp_i = b.h, i, float("inf"), None
                continue
            if b.l < opp:
                opp, opp_i = b.l, i
            if ext - opp >= theta:
                piv.append(("H", ext, ext_i, i))
                mode, ext, ext_i = "down", opp, opp_i
                after = [(x.h, opp_i + 1 + k) for k, x in enumerate(bars[opp_i + 1:i + 1])]
                opp, opp_i = max(after) if after else (float("-inf"), None)
        else:
            if b.l <= ext:
                ext, ext_i, opp, opp_i = b.l, i, float("-inf"), None
                continue
            if b.h > opp:
                opp, opp_i = b.h, i
            if opp - ext >= theta:
                piv.append(("L", ext, ext_i, i))
                mode, ext, ext_i = "up", opp, opp_i
                after = [(x.l, opp_i + 1 + k) for k, x in enumerate(bars[opp_i + 1:i + 1])]
                opp, opp_i = min(after) if after else (float("inf"), None)
    return [p for p in piv if p[2] > 0]


def swings(bars, side, theta=THETA, left=LEFT, right=RIGHT):
    """Obvious swing lows (side 'low') or highs (side 'high'): a zigzag point that is also the extreme of its window."""
    kind = "L" if side == "low" else "H"
    beyond = (lambda b, p: b.l > p) if side == "low" else (lambda b, p: b.h < p)
    out = []
    for k, p, at, conf in zigzag(bars, theta):
        if k == kind and all(beyond(b, p) for b in bars[max(0, at - left):at] + bars[at + 1:at + 1 + right]):
            out.append(Level(p, at, max(conf, min(at + right, len(bars) - 1))))
    return out


def real_leg(lv, move=RT_MOVE, candles=RT_CANDLES, big=RT_BIG):
    return lv.leg >= big or (lv.leg >= move and lv.held >= candles)


def simulate(bars, side, start, theta=THETA, left=LEFT, right=RIGHT, show=SHOW):
    """Replay bar by bar from the zone touch at `start`. Returns (levels, events, visible) where
    events = [(bar, 'BREAK'|'RETEST', price)] and visible(i) = levels drawn after bar i closed."""
    low = side == "low"
    known: list[Level] = []
    pending = sorted(swings(bars, side, theta, left, right), key=lambda lv: lv.shown)
    events, drawn = [], {}

    def live(i):
        """Broken-and-waiting-for-retest levels stay; plus the `show` nearest unbroken ones."""
        waiting = [lv for lv in known if lv.broken is not None and lv.retest is None]
        intact = [lv for lv in known if lv.broken is None]
        intact.sort(key=lambda lv: abs(bars[i].c - lv.price))
        return waiting + intact[:show]

    for i, b in enumerate(bars):
        while pending and pending[0].shown <= i:
            known.append(pending.pop(0))    # every obvious swing is its own level (no merging)
        on_screen = live(i - 1) if i else []
        for lv in known:
            if lv.shown >= i or lv.retest is not None:
                continue
            past = (lv.price - b.l) if low else (b.h - lv.price)     # how far this candle reached past the line
            if lv.broken is None:
                if (b.c < lv.price) if low else (b.c > lv.price):
                    lv.broken, lv.leg, lv.held = i, 0.0, 0
                    if i >= start and lv in on_screen:
                        events.append((i, "BREAK", lv.price))
            elif (b.h >= lv.price) if low else (b.l <= lv.price):  # price is back at the line
                if real_leg(lv):
                    lv.retest = i
                    if i >= start and lv.broken >= start:
                        events.append((i, "RETEST", lv.price))
                else:   # no real breakout yet (a wick through the line is not a leg): measure the next one
                    lv.leg, lv.held = 0.0, 0
            else:
                lv.leg, lv.held = max(lv.leg, past), lv.held + 1
        if i < start:   # before the touch: anything already broken is used up
            known = [lv for lv in known if lv.broken is None]
        drawn[i] = list(live(i)) if i >= start else []
    return known, events, lambda i: drawn.get(i, [])


def _demo():
    """Smallest checks: break on close; a retest needs a real leg first; mirrored for highs."""
    def run(p, side="low"):
        bars = [Bar(i, x, x + .2, x - .2, x) for i, x in enumerate(p)]
        if side == "high":
            bars = [Bar(i, -x, -x + .2, -x - .2, -x) for i, x in enumerate(p)]
        _, ev, _ = simulate(bars, side, 0, theta=3, left=3, right=3)
        return [(e[1], round(abs(e[2]), 1)) for e in ev]
    down = [12, 11, 10, 9, 8, 7, 6, 5, 6, 7, 8, 9, 10, 9, 8, 7, 6, 4.5]           # swing low 4.8, then a close below it
    held = down + [5.0, 3, 1.5, 1.2, 2, 3.5, 5.2, 4, 3]    # tick back (no leg yet), then 3.8 pts away for 5 candles, back
    assert run(held) == [("BREAK", 4.8), ("RETEST", 4.8)], run(held)
    assert run(held, "high") == [("BREAK", 4.8), ("RETEST", 4.8)], run(held, "high")
    quick = down + [1.1, 5.2, 4]                           # 3.9 pts away for ONE candle, straight back = false retest
    assert run(quick) == [("BREAK", 4.8)], run(quick)
    big = down + [-0.5, 5.2, 4]                            # 5.5 pts away in one candle: the pips override the candles
    assert run(big) == [("BREAK", 4.8), ("RETEST", 4.8)], run(big)
    bars = [Bar(i, x, x + .2, x - .2, x) for i, x in enumerate(down)] + [Bar(18, 4.6, 5.0, -1.0, -0.8), Bar(19, -0.8, 5.0, -0.9, 4.0)]
    _, ev, _ = simulate(bars, "low", 0, theta=3, left=3, right=3)   # one candle wicks through the line 5.8 pts: not a leg
    assert [e[1] for e in ev] == ["BREAK"], ev
    print("self-check ok: break on close; retest only after 3+ pts for 3 candles or 5+ pts; mirrored highs")


if __name__ == "__main__":
    _demo()
