"""Local runtime and isolated pattern prototype tests using only fictional prices."""

import math
import unittest
from datetime import datetime, timedelta, timezone

from breakout_demo import _demo
from indicators_lite import indicators
from radar_runtime import BASE, REPLAY, RadarRuntime


class ReplayRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.radar = RadarRuntime()

    def touches(self):
        return [event for event in self.radar.state()["alert_history"]
                if event["kind"] == "touch"]

    def test_zone_and_line_are_hit_once_even_if_price_jumps_over_them(self):
        self.radar.action({"action": "snr_level_alerts", "on": False})          # only the drawings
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
        rows = indicators(self.radar._bars_at("1m"))
        latest = rows[-1]
        self.assertTrue(all(math.isfinite(latest[key]) for key in
                            ("ema52", "ema104", "macd", "signal", "hist", "atr")))
        self.assertAlmostEqual(latest["hist"], latest["macd"] - latest["signal"], places=5)
        self.assertGreater(len(rows), 200)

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

    def test_breakout_levels_use_finished_candles(self):
        _demo()                 # the detector's own cases: a wick alone, a short excursion, a real move, mirrored highs
        levels = self.radar.state()["snr_levels"]
        self.assertEqual({level["side"] for level in levels}, {"low", "high"})
        lows = {round(row["low"], 3) for row in self.radar.bars[:-1]}
        self.assertTrue(all(round(level["price"], 3) in lows for level in levels if level["side"] == "low"))
        while self.radar.state()["replay"]["remaining"]:
            self.radar.step_replay()
        self.assertTrue(any(level["broken"] for level in self.radar.state()["snr_levels"]))
        self.radar.action({"action": "snr_levels", "on": False})
        self.assertEqual(self.radar.state()["snr_levels"], [])

    def test_pullback_to_a_broken_level_alerts_once_and_can_be_switched_off(self):
        def play(*switched_off):
            radar = RadarRuntime()
            for change in switched_off:
                radar.action({**change, "on": False})
            while radar.state()["replay"]["remaining"]:
                radar.step_replay()
            return radar.state()
        state = play()
        alerts = [e for e in state["alert_history"] if e["kind"] == "breakout"]
        self.assertEqual([round(e["price"], 2) for e in alerts], [2503.08, 2507.12, 2512.46, 2511.23, 2515.67])
        self.assertEqual([e["bull"] for e in alerts], [True, False, True, False, True])     # broken high: back from above
        self.assertEqual(alerts[0]["at"], "2026-01-01T12:52:00+00:00")                       # when the 12:51 candle closed
        self.assertTrue(state["snr_auto_on"])
        for off in ("snr_levels", "snr_level_alerts"):
            self.assertEqual(play({"action": off})["alert_history"], [])
        state = play({"action": "snr_auto_kind", "kind": "breakout"})
        self.assertEqual((state["snr_hit_seq"], state["snr_auto_on"]), (5, False))

    def test_old_pullback_from_before_a_gap_is_no_news(self):
        radar = self.radar
        for _ in range(51):                                          # the 12:51 pullback candle is running
            radar.step_replay()
        radar.advance_price(radar.price, radar.now + timedelta(minutes=30))
        self.assertEqual(radar.state()["alert_history"], [])

    def test_used_zone_stays_off_until_rearmed_and_waits_for_price_to_leave(self):
        radar = self.radar
        zid = radar.action({"action": "snr_add", "low": 2503, "high": 2504})["id"]
        for price in (2505, 2502, 2505):
            radar.action({"action": "replay_tick", "price": price})
        self.assertEqual(len(self.touches()), 1)
        radar.action({"action": "snr_rearm", "id": zid})
        self.assertIsNone(radar.state()["snr_zones"][0]["touched_at"])
        radar.action({"action": "replay_tick", "price": 2503.5})
        self.assertEqual(len(self.touches()), 2)
        radar.action({"action": "snr_rearm", "id": zid})             # price is inside: armed only once it has left
        self.assertTrue(radar.state()["snr_zones"][0]["rearm"])
        radar.action({"action": "replay_tick", "price": 2503.6})
        self.assertEqual(len(self.touches()), 2)
        radar.action({"action": "replay_tick", "price": 2502})
        self.assertFalse(radar.state()["snr_zones"][0]["bull"])      # below the zone now, so the next touch is a short
        radar.action({"action": "replay_tick", "price": 2503.2})
        self.assertEqual(len(self.touches()), 3)

    def test_zone_moved_onto_the_price_waits_until_price_has_left(self):
        zid = self.radar.action({"action": "snr_add", "low": 2503, "high": 2504})["id"]
        self.radar.action({"action": "snr_redraw", "id": zid, "low": 2499, "high": 2501})
        for price, touches in ((2500.5, 0), (2502, 0), (2501, 1)):
            self.radar.action({"action": "replay_tick", "price": price})
            self.assertEqual(len(self.touches()), touches)
        self.assertTrue(self.radar.state()["snr_zones"][0]["bull"])
        with self.assertRaises(ValueError):
            self.radar.action({"action": "snr_add", "low": 2500, "high": 2502})

    def test_newest_candles_alone_match_the_full_history(self):
        for _ in range(20):
            self.radar.action({"action": "replay_step"})
        for tf in ("1m", "15m", "45m", "1h", "4h", "12h"):
            full, newest = self.radar._bars_at(tf), self.radar._bars_at(tf, last=60)
            self.assertEqual(newest[-50:], full[-50:], tf)
            self.assertEqual([row["dt"] for row in full], sorted({row["dt"] for row in full}), tf)

    def test_only_chosen_alerts_start_the_reminder(self):
        radar = self.radar
        radar.action({"action": "snr_auto_kind", "kind": "line", "on": False})
        radar.action({"action": "snr_line_add", "price": 2503})
        radar.action({"action": "replay_tick", "price": 2504})
        self.assertEqual(len(self.touches()), 1)
        self.assertFalse(radar.state()["snr_auto_on"])
        radar.action({"action": "snr_add", "low": 2505, "high": 2506})
        radar.action({"action": "replay_tick", "price": 2505.5})
        self.assertTrue(radar.state()["snr_auto_on"])
        radar.action({"action": "snr_auto_kind", "kind": "zone", "on": False})
        self.assertTrue(radar.state()["snr_auto_on"])                # the running one goes on
        with self.assertRaises(ValueError):
            radar.action({"action": "snr_auto_kind", "kind": "other", "on": True})

    def test_demo_candles_join_up_and_show_the_way_price_went(self):
        before = self.radar.candles()["bars"][-1]
        self.radar.step_replay()
        last = self.radar.candles()["bars"][-1]
        self.assertEqual(last["time"], before["time"] + 60)
        self.assertEqual((last["open"], last["close"]), (before["close"], REPLAY[0]))
        self.assertTrue(last["low"] < last["open"] and last["high"] > last["close"])
        self.assertEqual(self.radar.candles("1m", before["time"])["bars"], [before, last])


class RiskRewardTests(unittest.TestCase):
    def setUp(self):
        self.radar = RadarRuntime()

    def tick(self, price, **more):
        return self.radar.action({"action": "replay_tick", "price": price, **more})

    def draw(self, entry=2500, stop=2498, start=0, until=5):
        rid = self.radar.action({"action": "snr_rr_add", "entry": entry, "stop": stop,
                                 "from": (self.radar.now + timedelta(minutes=start)).isoformat(),
                                 "until": (self.radar.now + timedelta(minutes=until)).isoformat()})["id"]
        return rid

    def tool(self):
        return self.radar.state()["snr_rr"][0]

    def alerts(self):
        return [(event["level"], event["price"]) for event in self.radar.state()["alert_history"] if event["kind"] == "rr"]

    def test_target_follows_at_one_to_one_and_a_half_and_alerts_once(self):
        self.draw()
        self.assertEqual((self.tool()["target"], self.tool()["entered"]), (2503, True))
        self.tick(2502)
        self.assertEqual((self.alerts(), self.tool()["mark"]), ([], 2502))
        self.tick(2506)                                              # jumps over the take profit
        self.tick(2490)
        self.assertEqual(self.alerts(), [("target", 2503)])
        self.assertEqual((self.tool()["done"], self.tool()["mark"]), (True, 2503))
        self.assertEqual(self.radar.state()["snr_hit_seq"], 1)

    def test_short_tool_and_both_levels_in_one_move_count_as_the_stop(self):
        self.draw(stop=2502)
        self.assertEqual(self.tool()["target"], 2497)
        self.radar.advance_price(2500, BASE + timedelta(minutes=1), (2496, 2503))
        self.assertEqual(self.alerts(), [("stop", 2502)])

    def test_right_edge_only_gets_wider_and_stops_at_a_level(self):
        self.draw(until=5)
        edge = lambda: (datetime.fromisoformat(self.tool()["until"]) - self.radar.bars[-1]["dt"]) / timedelta(minutes=1)
        self.assertEqual(edge(), 10)
        self.tick(2501)
        self.assertEqual(edge(), 10)
        left = {key: self.tool()[key] for key in ("from", "entry", "stop", "target")}
        self.radar.action({"action": "snr_rr_move", "id": 1, "until": (BASE + timedelta(minutes=60)).isoformat()})
        self.tick(2500.5)
        self.assertEqual(edge(), 58)                                 # wider by hand stays wider
        self.assertEqual(left, {key: self.tool()[key] for key in left})
        self.tick(2504)
        done = self.tool()["until"]
        for _ in range(70):
            self.tick(2501)
        self.assertEqual(self.tool()["until"], done)
        with self.assertRaises(ValueError):
            self.radar.action({"action": "snr_rr_set", "id": 1, "fit": True})

    def test_auto_fit_can_be_switched_off_for_one_tool(self):
        self.draw(until=20)
        self.draw(until=20)
        self.radar.action({"action": "snr_rr_set", "id": 1, "fit": False})
        for _ in range(15):
            self.tick(2500.5)
        first, second = self.radar.state()["snr_rr"]
        self.assertEqual(datetime.fromisoformat(first["until"]), BASE + timedelta(minutes=20))
        self.assertEqual(datetime.fromisoformat(second["until"]), BASE + timedelta(minutes=25))

    def test_lock_keeps_the_ratio_and_unlock_moves_one_side(self):
        self.draw()
        self.radar.action({"action": "snr_rr_set", "id": 1, "locked": False})
        self.radar.action({"action": "snr_rr_move", "id": 1, "stop": 2499})
        self.assertEqual((self.tool()["stop"], self.tool()["target"]), (2499, 2503))
        self.radar.action({"action": "snr_rr_set", "id": 1, "locked": True})
        self.assertEqual((self.tool()["stop"], self.tool()["target"]), (2499, 2501.5))

    def test_what_happened_before_it_was_drawn_is_shown_but_not_alerted(self):
        for price in (2504, 2500):
            self.tick(price)
        self.draw(start=-2)                                          # from before price went to 2504
        self.assertEqual((self.tool()["done"], self.tool()["hit"]), (True, "target"))
        self.tick(2490)
        self.assertEqual(self.alerts(), [])

    def test_moved_stop_counts_from_now_and_a_finished_tool_can_start_again(self):
        self.draw()
        self.tick(2498.5)
        self.tick(2500.5)
        self.radar.action({"action": "snr_rr_move", "id": 1, "stop": 2499, "target": 2501.5})
        self.assertFalse(self.tool()["done"])                        # 2498.5 was before the move
        self.tick(2498.9)
        self.assertEqual(self.alerts(), [("stop", 2499)])
        self.radar.action({"action": "snr_rr_move", "id": 1, "entry": 2498.9, "stop": 2497, "target": 2502,
                           "from": self.radar.now.isoformat()})
        self.assertFalse(self.tool()["done"])
        self.tick(2502)
        self.assertEqual(self.alerts(), [("stop", 2499), ("target", 2502)])

    def test_impossible_tools_are_refused_and_change_nothing(self):
        for entry, stop, until in ((2500, 2500, 5), (2500, "x", 5), (2500, None, 5), (-1, 2, 5), (float("nan"), 2, 5), (2500, 2498, 0)):
            with self.assertRaises(ValueError):
                self.draw(entry, stop, until=until)
        self.assertEqual(self.radar.state()["snr_rr"], [])
        self.draw()
        before = self.tool()
        for change in ({"stop": 2501}, {"entry": 2510}, {"from": "soon"}, {"until": BASE.isoformat()}):
            with self.assertRaises(ValueError):
                self.radar.action({"action": "snr_rr_move", "id": 1, **change})
        self.assertEqual(self.tool(), before)
        self.radar.action({"action": "snr_rr_drop", "id": 1})
        self.assertEqual(self.radar.state()["snr_rr"], [])


if __name__ == "__main__":
    unittest.main()
