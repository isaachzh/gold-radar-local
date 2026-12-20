from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import snr_engine as S


BASE = datetime(2026, 9, 4, 0, 0, tzinfo=timezone.utc)


def bar(minute, high, low, close, open_=None):
    return {"dt": BASE + timedelta(minutes=minute), "open": close if open_ is None else open_,
            "high": high, "low": low, "close": close}


class ZoneTests(unittest.TestCase):
    def test_direction_is_inferred_once_from_price_location(self):
        self.assertTrue(S.side_for_zone(99, 101, 110))
        self.assertFalse(S.side_for_zone(99, 101, 90))
        with self.assertRaises(ValueError):
            S.side_for_zone(99, 101, 100)

    def test_manual_and_auto_reminder_owners_do_not_cancel_each_other(self):
        self.assertEqual(S.effective_reminders(["5m"], False, "5m"), ["5m"])
        self.assertEqual(S.effective_reminders([], True, "3m"), ["3m"])
        self.assertEqual(S.effective_reminders(["5m"], True, "5m"), ["5m"])
        self.assertEqual(S.effective_reminders([], False, "5m", ["3m"]), ["3m"])
        self.assertEqual(S.effective_reminders(["5m"], False, "5m", ["3m", "5m"]),
                         ["3m", "5m"])

    def test_rest_resync_preserves_websocket_extrema_in_forming_bar(self):
        minute = BASE + timedelta(minutes=1)
        live = [bar(1, 110, 90, 105, 100)]
        rest = [bar(1, 101, 99, 100.5, 100)]
        merged = S.merge_bars(live, rest, preserve_after=minute)
        self.assertEqual((merged[0]["high"], merged[0]["low"], merged[0]["close"]),
                         (110.0, 90.0, 105))


class BreakoutLineTests(unittest.TestCase):
    def test_line_side_is_the_breakout_direction_and_refuses_a_line_on_price(self):
        self.assertTrue(S.new_line(105, 100, 1, BASE)["bull"])      # above price: LONG breakout
        self.assertFalse(S.new_line(95, 100, 2, BASE)["bull"])      # below price: SHORT
        with self.assertRaises(ValueError):
            S.new_line(100, 100, 3, BASE)

    def test_line_alerts_once_when_price_crosses_it_live_or_in_a_candle(self):
        line = S.new_line(105, 100, 1, BASE)
        self.assertEqual(S.advance([line], [], 104, BASE + timedelta(seconds=30)), [])
        events = S.advance([line], [], 105.4, BASE + timedelta(seconds=40))   # jumped across
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["line"])
        self.assertEqual(events[0]["level"], 105)
        self.assertEqual(S.advance([line], [], 104, BASE + timedelta(seconds=50)), [])
        other = S.new_line(95, 100, 2, BASE)
        hit = S.advance([other], [bar(1, 100, 94.5, 99)], 99, BASE + timedelta(minutes=1))
        self.assertEqual(len(hit), 1)

    def test_normalise_keeps_lines_and_rejects_bad_widths(self):
        line = S.normalise_zone(S.new_line(105, 100, 1, BASE))
        self.assertEqual((line["kind"], line["low"], line["high"]), ("line", 105, 105))
        self.assertIsNone(S.normalise_zone({**S.new_line(105, 100, 1, BASE), "high": 106}))
        zone = S.normalise_zone({**S.new_zone(99, 101, 110, 4, BASE), "kind": "junk"})
        self.assertNotIn("kind", zone)
        self.assertIsNone(S.normalise_zone({**S.new_zone(99, 101, 110, 4, BASE), "high": 99}))


class TouchTests(unittest.TestCase):
    def test_drawn_time_window_waits_then_expires_without_alerting(self):
        zone = S.new_zone(
            99, 101, 110, 20, BASE,
            active_from=BASE + timedelta(minutes=10),
            active_until=BASE + timedelta(minutes=20),
            source="TradingView", source_id="rect-20",
        )
        self.assertEqual(S.advance([zone], [bar(5, 101, 99, 100)], 100,
                                   BASE + timedelta(minutes=5)), [])
        self.assertEqual(zone["status"], "armed")
        self.assertEqual(S.advance([zone], [bar(21, 101, 99, 100)], 100,
                                   BASE + timedelta(minutes=21)), [])
        self.assertEqual(zone["status"], "expired")
        self.assertEqual(zone["events"], [])

    def test_touch_inside_drawn_time_window_fires_once(self):
        zone = S.new_zone(
            99, 101, 110, 21, BASE,
            active_from=BASE + timedelta(minutes=1),
            active_until=BASE + timedelta(minutes=20),
        )
        events = S.advance([zone], [bar(10, 102, 100, 101.5)], None,
                           BASE + timedelta(minutes=11))
        self.assertEqual([event["kind"] for event in events], ["touch"])
        self.assertEqual(zone["touched_at"], (BASE + timedelta(minutes=10)).isoformat())
        self.assertEqual(S.advance([zone], [bar(12, 102, 100, 101.5)], 100,
                                   BASE + timedelta(minutes=12)), [])

    def test_epoch_times_from_tradingview_are_normalized(self):
        zone = S.new_zone(99, 101, 110, 22, BASE,
                          active_from=BASE.timestamp(),
                          active_until=(BASE + timedelta(minutes=30)).timestamp())
        self.assertEqual(zone["active_from"], BASE.isoformat())
        self.assertEqual(zone["active_until"], (BASE + timedelta(minutes=30)).isoformat())

    def test_live_touch_fires_once_and_all_future_structure_is_silent(self):
        zone = S.new_zone(99, 101, 110, 7, BASE)
        self.assertEqual([e["kind"] for e in S.advance([zone], [], 100.5, BASE)], ["touch"])
        noisy_bars = [bar(i, 110 + i % 5, 90 - i % 3, 105 + i % 4) for i in range(500)]
        self.assertEqual(S.advance([zone], noisy_bars, 125, BASE + timedelta(minutes=501)), [])
        self.assertEqual([e["kind"] for e in zone["events"]], ["touch"])
        self.assertNotIn("candidates", zone)

    def test_short_zone_also_touches_only_once(self):
        zone = S.new_zone(109, 111, 100, 8, BASE)
        self.assertEqual([e["kind"] for e in S.advance([zone], [], 110, BASE)], ["touch"])
        self.assertEqual(S.advance([zone], [], 90, BASE + timedelta(minutes=1)), [])

    def test_bar_replay_recovers_touch_without_a_live_tick(self):
        zone = S.new_zone(99, 101, 110, 10, BASE)
        events = S.advance([zone], [bar(1, 102, 100, 101.5)], None,
                           BASE + timedelta(minutes=2))
        self.assertEqual([e["kind"] for e in events], ["touch"])

    def test_legacy_breakout_state_is_removed_and_cannot_fire(self):
        zone = S.new_zone(99, 101, 110, 16, BASE)
        zone.update(
            touched_at=BASE.isoformat(), stage="retest", event_seq=3, ack_event=3,
            events=[
                {"id": 1, "zone_id": 16, "kind": "touch", "bull": True,
                 "at": BASE.isoformat(), "price": 100},
                {"id": 2, "zone_id": 16, "kind": "breakout", "bull": True,
                 "at": (BASE + timedelta(minutes=1)).isoformat(), "level": 105},
                {"id": 3, "zone_id": 16, "kind": "retest", "bull": True,
                 "at": (BASE + timedelta(minutes=2)).isoformat(), "level": 105},
            ],
            candidates=[{"id": 99, "level": 105, "status": "awaiting_retest"}],
            latest_event={"id": 3, "kind": "retest"},
        )
        repaired = S.normalise_zone(zone)
        self.assertEqual([e["kind"] for e in repaired["events"]], ["touch"])
        self.assertEqual(repaired["stage"], "touch")
        self.assertNotIn("candidates", repaired)
        self.assertEqual(S.advance([repaired], [bar(3, 120, 80, 110)], 110,
                                   BASE + timedelta(minutes=4)), [])

    def test_damaged_optional_fields_do_not_block_another_zone(self):
        broken = S.new_zone(99, 101, 110, 13, BASE)
        broken.update(cursor="bad", candidates="bad", events="bad", last_price="bad")
        valid = S.new_zone(89, 91, 100, 14, BASE)
        events = S.advance([broken, valid], [], 90, BASE)
        self.assertEqual([(e["zone_id"], e["kind"]) for e in events], [(14, "touch")])
        self.assertNotIn("cursor", broken)


if __name__ == "__main__":
    unittest.main()
