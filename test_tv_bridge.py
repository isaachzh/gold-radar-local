import copy
from datetime import datetime, timedelta, timezone
import unittest

from radar_runtime import RadarRuntime
from tv_bridge import SOURCE, TradingViewBridge


class TradingViewBridgeTests(unittest.TestCase):
    def setUp(self):
        self.bridge = TradingViewBridge()
        self.runtime = RadarRuntime()
        self.drawings = {
            "chart_url": "https://www.tradingview.com/chart/SampleLayout/",
            "drawings": [
                {"id": "fixture-zone", "type": "rectangle", "low": 2503, "high": 2504},
                {"id": "fixture-line", "type": "horizontal_line", "price": 2505},
            ],
        }

    def test_configure_link_without_credentials(self):
        self.assertEqual(self.bridge.status()["chart_url"], None)
        result = self.bridge.configure({"chart_url": self.drawings["chart_url"]})
        self.assertEqual(result["chart_url"], self.drawings["chart_url"])
        bad_links = [
            "http://www.tradingview.com/chart/",
            "https://www.tradingview.com.evil.example/chart/",
            "https://www.tradingview.com/chart/abc/?session=secret",
            "https://user:pass@www.tradingview.com/chart/",
            "https://www.tradingview.com/settings/",
            "/chart/fixture/",
        ]
        for url in bad_links:
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.bridge.configure({"chart_url": url})
        self.assertEqual(self.bridge.status()["chart_url"], self.drawings["chart_url"])
        self.assertIsNone(self.bridge.configure({"chart_url": ""})["chart_url"])

    def test_import_and_reload_preserves_latched_alert_state_and_manual_drawing(self):
        manual = self.runtime.action({"action": "snr_add", "low": 2490, "high": 2492})["id"]
        result = self.bridge.reload(self.runtime, self.drawings)
        self.assertEqual((result["imported"], result["unchanged"], result["removed"]), (2, 0, 0))
        zone = next(r for r in self.runtime.zones if r.get("source") == SOURCE)
        line = self.runtime.lines[0]
        self.assertEqual(zone["source_id"], "fixture-zone")
        self.assertEqual(line["source_id"], "fixture-line")
        self.runtime.advance_price(2506)
        self.assertIsNotNone(zone["touched_at"])
        self.assertIsNotNone(line["touched_at"])
        self.runtime.action({"action": "snr_ack", "id": zone["id"]})
        first = copy.deepcopy(zone)
        result = self.bridge.reload(self.runtime, self.drawings)
        self.assertEqual((result["imported"], result["unchanged"], result["removed"]), (0, 2, 0))
        self.assertEqual(next(r for r in self.runtime.zones if r.get("source") == SOURCE), first)
        self.assertEqual(self.runtime.lines[0]["id"], line["id"])
        self.assertEqual(self.runtime.zones[0]["id"], manual)

        result = self.bridge.reload(self.runtime, {"drawings": []})
        self.assertEqual(result["removed"], 2)
        self.assertEqual([r["id"] for r in self.runtime.zones], [manual])
        self.assertEqual(self.runtime.lines, [])

    def test_changed_geometry_rearms_with_same_id(self):
        self.bridge.reload(self.runtime, self.drawings)
        before = self.runtime.zones[0]["id"]
        self.runtime.advance_price(2506)
        updated = copy.deepcopy(self.drawings)
        updated["drawings"][0]["low"] = 2501
        updated["drawings"][0]["high"] = 2502
        updated["drawings"].pop()
        changed = self.bridge.reload(self.runtime, updated)
        self.assertEqual((changed["imported"], changed["unchanged"], changed["removed"]), (1, 0, 1))
        self.assertEqual(self.runtime.zones[0]["id"], before)
        self.assertIsNone(self.runtime.zones[0]["touched_at"])
        self.runtime.advance_price(2500)
        self.assertIsNotNone(self.runtime.zones[0]["touched_at"])

    def test_chart_edits_keep_imported_ids_on_reload(self):
        manual = self.runtime.action({"action": "snr_line_add", "price": 2490})["id"]
        self.bridge.reload(self.runtime, self.drawings)
        zone_id = self.runtime.zones[0]["id"]
        line_id = next(line["id"] for line in self.runtime.lines if line.get("source") == SOURCE)
        self.runtime.action({"action": "snr_redraw", "id": zone_id, "low": 2506, "high": 2507})
        self.runtime.action({"action": "snr_line_move", "id": line_id, "price": 2508})
        result = self.bridge.reload(self.runtime, self.drawings)
        self.assertEqual((result["imported"], result["unchanged"], result["removed"]), (2, 0, 0))
        self.assertEqual(len(self.runtime.zones), 1)
        self.assertEqual(self.runtime.zones[0]["id"], zone_id)
        self.assertEqual(self.runtime.zones[0]["low"], 2503)
        self.assertEqual(len(self.runtime.lines), 2)
        self.assertEqual(next(line["low"] for line in self.runtime.lines if line["id"] == manual), 2490)
        self.assertEqual(next(line["low"] for line in self.runtime.lines if line["id"] == line_id), 2505)

    def test_invalid_drawing_does_not_partially_change_state_or_chart_url(self):
        self.bridge.reload(self.runtime, self.drawings)
        before_zones = copy.deepcopy(self.runtime.zones)
        before_lines = copy.deepcopy(self.runtime.lines)
        before_next = self.runtime.next_id
        before_link = self.bridge.status()
        broken = {
            "chart_url": "https://www.tradingview.com/chart/OtherLayout/",
            "drawings": [
                {"id": "new-zone", "type": "rectangle", "low": 2507, "high": 2508},
                {"id": "line-price-now", "type": "horizontal_line", "price": self.runtime.price},
            ],
        }
        with self.assertRaisesRegex(ValueError, "line-price-now"):
            self.bridge.reload(self.runtime, broken)
        self.assertEqual(self.runtime.zones, before_zones)
        self.assertEqual(self.runtime.lines, before_lines)
        self.assertEqual(self.runtime.next_id, before_next)
        self.assertEqual(self.bridge.status(), before_link)

    def test_limits_and_invalid_fields(self):
        invalid = [
            {"id": "x", "type": "circle", "price": 2510},
            {"id": "x", "type": "rectangle", "low": 2504, "high": 2504},
            {"id": "x", "type": "rectangle", "low": True, "high": 2504},
            {"id": "x", "type": "horizontal_line", "price": "nan"},
            {"id": "x", "type": "rectangle", "low": 2503, "high": 2504, "active_until": "tomorrow"},
            {"id": "x", "type": "rectangle", "low": 2503, "high": 2504, "active_until": "2025-12-31T00:00:00Z"},
        ]
        for drawing in invalid:
            with self.subTest(drawing=drawing), self.assertRaises(ValueError):
                self.bridge.reload(self.runtime, {"drawings": [drawing]})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.bridge.reload(self.runtime, {"drawings": [self.drawings["drawings"][0]] * 2})
        self.runtime.action({"action": "snr_line_add", "price": 2490})
        lines = [{"id": f"line-{i}", "type": "horizontal_line", "price": 2510+i} for i in range(20)]
        with self.assertRaisesRegex(ValueError, "20-alert limit"):
            self.bridge.reload(self.runtime, {"drawings": lines})

    def test_replay_and_live_drawing_state_is_separate(self):
        self.bridge.reload(self.runtime, self.drawings)
        live = RadarRuntime(replay=False)
        self.assertEqual(live.zones, [])
        with self.assertRaisesRegex(ValueError, "first quote"):
            self.bridge.reload(live, self.drawings)
        stamp = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        live.advance_price(2500, stamp)
        self.assertEqual(self.bridge.reload(live, self.drawings)["imported"], 2)
        self.assertEqual(len(self.runtime.zones), 1)
        self.assertEqual(len(live.zones), 1)
        live.advance_price(2506, stamp + timedelta(seconds=1))
        self.assertIsNone(self.runtime.zones[0]["touched_at"])
        self.assertIsNotNone(live.zones[0]["touched_at"])


if __name__ == "__main__":
    unittest.main()

