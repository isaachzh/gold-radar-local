"""Local runtime and isolated pattern prototype tests using only fictional prices."""

import math
import unittest
from datetime import datetime, timedelta, timezone

from radar_runtime import BASE, REPLAY, RadarRuntime, algorithm_demo
from breakout_demo import _demo


class ReplayRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.radar = RadarRuntime()

    def touches(self):
        return [event for event in self.radar.state()["alert_history"]
                if event["kind"] == "touch"]

    def test_zone_and_line_are_hit_once_even_if_price_jumps_over_them(self):
        self.assertEqual(self.radar.state()["meta"]["snr_chart_price"], 2500)
        self.radar.action({"action": "snr_add", "low": 2503, "high": 2504})
        self.radar.action({"action": "snr_line_add", "price": 2504})
        self.assertEqual(self.radar.step_replay()["events"], [])
        hit = self.radar.step_replay()["events"]
        self.assertEqual(len(hit), 2)
        self.assertEqual({event["zone_id"] for event in hit}, {1, 2})
        self.assertEqual(self.radar.state()["snr_hit_seq"], 2)
        self.assertTrue(self.radar.state()["snr_auto_on"])
        self.radar.action({"action": "snr_auto", "on": False})
        while self.radar.state()["replay"]["remaining"]:
            self.radar.step_replay()
        self.assertEqual(len(self.touches()), 2)
        self.assertEqual(self.radar.step_replay()["events"], [])
        self.radar.action({"action": "snr_ack_all"})
        state = self.radar.state()
        self.assertEqual(state["snr_acked_seq"], 2)
        self.assertEqual(state["snr_zones"][0]["ack_event"], 1)
        self.assertEqual(state["snr_lines"][0]["ack_event"], 1)

    def test_redraw_and_move_rearm_only_the_selected_alert(self):
        zid = self.radar.action({"action": "snr_add", "low": 2503, "high": 2504})["id"]
        lid = self.radar.action({"action": "snr_line_add", "price": 2504})["id"]
        self.radar.action({"action": "replay_tick", "price": 2505})
        self.radar.action({"action": "snr_auto", "on": False})
        self.radar.action({"action": "snr_redraw", "id": zid, "low": 2501, "high": 2502})
        self.radar.action({"action": "replay_tick", "price": 2500})
        self.assertEqual([e["zone_id"] for e in self.touches()], [zid, lid, zid])
        self.radar.action({"action": "snr_line_move", "id": lid, "price": 2499})
        self.radar.action({"action": "replay_tick", "price": 2498})
        self.assertEqual([e["zone_id"] for e in self.touches()], [zid, lid, zid, lid])
        self.radar.action({"action": "snr_drop", "id": zid})
        self.radar.action({"action": "snr_line_drop", "id": lid})
        self.assertFalse(self.radar.state()["snr_zones"])
        self.assertFalse(self.radar.state()["snr_lines"])

    def test_pause_prevents_old_crossings_and_resume_continues_from_current_quote(self):
        zid = self.radar.action({"action": "snr_add", "low": 2503, "high": 2504})["id"]
        self.radar.action({"action": "snr_stop", "id": zid})
        self.radar.action({"action": "replay_tick", "price": 2506})
        self.radar.action({"action": "snr_resume", "id": zid})
        self.radar.action({"action": "replay_tick", "price": 2507})
        self.assertEqual(self.touches(), [])
        self.radar.action({"action": "replay_tick", "price": 2502})
        self.assertEqual(len(self.touches()), 1)

    def test_future_window_expiry_and_quote_extrema(self):
        radar = self.radar
        radar.action({"action": "snr_add", "low": 2498, "high": 2499,
                      "active_until": (BASE + timedelta(minutes=1)).isoformat()})
        radar.advance_price(2501, BASE + timedelta(minutes=2))
        self.assertEqual(radar.state()["snr_zones"][0]["status"], "expired")
        radar.action({"action": "snr_add", "low": 2503, "high": 2504})
        radar.advance_price(2501, BASE + timedelta(minutes=3), (2500, 2505))
        self.assertEqual(len(self.touches()), 1)
        self.assertEqual(self.touches()[0]["zone_id"], 2)

    def test_reminder_switch_and_no_duplicate_at_same_interval_boundary(self):
        radar = self.radar
        radar.action({"action": "snr_line_add", "price": 2503})
        radar.action({"action": "snr_auto_tf", "tf": "3m"})
        radar.step_replay()
        radar.step_replay()
        radar.step_replay()
        radar.step_replay()
        reminders = [e for e in radar.state()["alert_history"] if e["kind"] == "reminder"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["tf"], "3m")
        radar.action({"action": "snr_auto", "on": False})
        radar.step_replay()
        radar.step_replay()
        self.assertEqual(len([e for e in radar.state()["alert_history"] if e["kind"] == "reminder"]), 1)

    def test_chart_timeframes_have_numeric_ordered_candles_and_original_indicators(self):
        for timeframe in ("1m", "3m", "15m", "1h", "4h"):
            candle = self.radar.candles(timeframe)
            self.assertEqual(candle["tf"], timeframe)
            bars = candle["bars"]
            self.assertTrue(bars)
            self.assertEqual([b["time"] for b in bars], sorted({b["time"] for b in bars}))
            self.assertAlmostEqual(bars[-1]["close"], 2500)
            for row in bars:
                self.assertLessEqual(row["low"], min(row["open"], row["close"]))
                self.assertGreaterEqual(row["high"], max(row["open"], row["close"]))
        latest = self.radar.state()["indicators"]["1m"]
        self.assertTrue(all(math.isfinite(latest[key]) for key in
                            ("ema52", "ema104", "macd", "signal", "hist", "atr")))
        self.assertAlmostEqual(latest["hist"], latest["macd"] - latest["signal"], places=5)
        self.assertGreater(latest["bars"], 200)

    def test_reset_is_deterministic_and_snapshots_do_not_mutate_state(self):
        initial = self.radar.state()
        self.radar.action({"action": "snr_line_add", "price": 2504})
        snap = self.radar.state()
        snap["snr_lines"].clear()
        self.assertEqual(len(self.radar.state()["snr_lines"]), 1)
        self.radar.step_replay()
        self.radar.reset_replay()
        self.assertEqual(self.radar.state(), initial)
        self.assertEqual(initial["replay"]["total"], len(REPLAY))

    def test_live_starts_empty_and_rejects_non_monotonic_or_invalid_quotes(self):
        live = RadarRuntime(replay=False)
        replay_price = self.radar.price
        self.assertEqual(live.candles()["bars"], [])
        self.assertIsNone(live.state()["meta"]["snr_chart_price"])
        with self.assertRaises(ValueError):
            live.action({"action": "snr_line_add", "price": 2600})
        stamp = datetime.now(timezone.utc)
        live.advance_price(2600, stamp)
        with self.assertRaises(ValueError):
            live.advance_price(2601, stamp)
        with self.assertRaises(ValueError):
            live.advance_price(float("nan"), stamp + timedelta(seconds=1))
        self.assertEqual(live.candles()["bars"][-1]["close"], 2600)
        self.assertEqual(self.radar.price, replay_price)
        self.assertEqual(live.state()["mode"], "live")
        with self.assertRaises(ValueError):
            live.step_replay()

    def test_pattern_demo_is_offline_and_both_sides_are_grounded(self):
        # The original prototype's own breakout/retest checks include a wick
        # alone, a short excursion, sustained movement, and mirrored highs.
        _demo()
        result = algorithm_demo()
        self.assertEqual([c["side"] for c in result["cases"]], ["low", "high"])
        for case in result["cases"]:
            self.assertEqual([e["kind"] for e in case["events"]], ["BREAK", "RETEST"])
            self.assertLess(case["events"][0]["bar"], case["events"][1]["bar"])
        self.assertEqual(self.touches(), [])


if __name__ == "__main__":
    unittest.main()
