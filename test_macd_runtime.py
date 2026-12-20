from datetime import datetime, timedelta, timezone
import unittest
from macd_runtime import MacdRuntime, TF_MINUTES

NOW = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)


def forming(tf="15m", now=NOW):
    """A fictional passing setup with precomputed indicators to isolate gate logic."""
    return [{
        "dt": now - timedelta(minutes=(119-index) * TF_MINUTES[tf]),
        "open": 100.5, "close": 101, "high": 105, "low": 99,
        "ema52": 100, "ema104": 92, "atr": 10, "amp": 10,
        "macd": 1, "hist": -1 if index < 119 else -.5,
    } for index in range(120)]


class TestMacdRuntime(unittest.TestCase):
    def test_priority_and_duplicate_protection(self):
        radar = MacdRuntime()
        frames = {tf: forming(tf) for tf in ("15m", "1h")}
        radar.update(frames, NOW, 101)
        state = radar.state()
        self.assertEqual(["1h"], [a["tf"] for a in state["alerts"]])
        self.assertTrue(state["board"][0]["touching"])
        self.assertEqual([], state["board"][0]["blocked"])
        radar.update(frames, NOW + timedelta(seconds=2), 101)
        self.assertEqual(1, len(radar.state()["notifications"]))
        self.assertEqual(1, len(radar.state()["alerts"]))

    def test_accept_entry_watch_and_trade_levels(self):
        radar = MacdRuntime()
        frames = {"15m": forming()}
        radar.update(frames, NOW, 101)
        aid = radar.state()["alerts"][0]["id"]
        radar.action({"action": "accept", "id": aid})
        self.assertEqual(["15m"], radar.state()["reminders"])
        radar.update(frames, NOW + timedelta(seconds=5), 101)
        self.assertTrue(radar.state()["watches"][0]["last_entry_ping"])
        radar.action({"action": "took", "id": aid})
        self.assertEqual([], radar.state()["reminders"])
        radar.action({"action": "trade_set", "id": aid, "sl_points": 2})
        trade = radar.state()["trades"][0]
        self.assertEqual((99, 104, 107), (trade["sl"], trade["be"], trade["tp"]))
        radar.update({}, NOW + timedelta(seconds=15), 104)
        self.assertIn("be", radar.state()["trades"][0]["hit"])
        radar.update({}, NOW + timedelta(seconds=30), 107)
        self.assertEqual("tp", radar.state()["trades"][0]["status"])
        radar.action({"action": "trade_restore", "id": aid})
        self.assertEqual("setup", radar.state()["trades"][0]["status"])

    def test_gate_expiry_and_watch_death(self):
        radar = MacdRuntime()
        radar.update({"15m": forming()}, NOW, 101)
        aid = radar.state()["alerts"][0]["id"]
        radar.action({"action": "accept", "id": aid})
        bad = forming()
        bad[-1]["macd"] = 4
        radar.update({"15m": bad}, NOW + timedelta(seconds=1), 101)
        self.assertEqual("died", radar.state()["watches"][0]["status"])
        radar.action({"action": "keep", "id": aid})
        radar.update({"15m": bad}, NOW + timedelta(seconds=2), 101)
        self.assertEqual("watching", radar.state()["watches"][0]["status"])

    def test_reminder_times_validation_and_once(self):
        radar = MacdRuntime()
        radar.update({}, NOW, 101)
        radar.action({"action": "remind", "tf": "1m", "on": True})
        radar.action({"action": "remind", "tf": "1m", "on": True})
        radar.action({"action": "remind_times", "tf": "1m", "seconds": [10, 20]})
        with self.assertRaises(ValueError):
            radar.action({"action": "remind_times", "tf": "1m", "seconds": [60]})
        radar.update({}, NOW + timedelta(seconds=45), 101)
        radar.update({}, NOW + timedelta(seconds=46), 101)
        self.assertEqual(1, len(radar.state()["notifications"]))
        radar.update({}, NOW + timedelta(seconds=52), 101)
        self.assertEqual(2, len(radar.state()["notifications"]))
        radar.action({"action": "macd_alerts", "muted": True})
        radar.update({}, NOW + timedelta(seconds=112), 101)
        self.assertEqual(2, len(radar.state()["notifications"]))

    def test_history_only_never_emits_alerts(self):
        radar = MacdRuntime()
        radar.update({"15m": forming()}, NOW, 101, evaluate=False)
        state = radar.state()
        self.assertEqual(1, len(state["board"]))
        self.assertEqual([], state["alerts"])
        self.assertEqual([], state["notifications"])

    def test_rehearsal_and_near_zero(self):
        radar = MacdRuntime()
        radar.action({"action": "test_setup", "tf": "30m"})
        aid = radar.state()["alerts"][0]["id"]
        radar.action({"action": "accept", "id": aid})
        self.assertEqual([], radar.state()["reminders"])
        radar.action({"action": "took", "id": aid})
        self.assertTrue(radar.state()["trades"][0]["is_test"])
        radar.action({"action": "trade_set", "id": aid, "sl_points": 2})
        count = len(radar.state()["notifications"])
        radar.update({}, NOW, 2600)
        self.assertEqual("open", radar.state()["trades"][0]["status"])
        self.assertEqual(count, len(radar.state()["notifications"]))
        radar.action({"action": "test_clear"})
        self.assertEqual([], radar.state()["trades"])
        radar.action({"action": "nz", "value": "auto"})
        self.assertAlmostEqual(2.4, radar.nz_level("15m", 10))


if __name__ == "__main__":
    unittest.main()
