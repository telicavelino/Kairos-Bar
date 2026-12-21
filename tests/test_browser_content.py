import json
import tempfile
import time
import unittest
from pathlib import Path
from kairos_bar.core.browser_content import BrowserContentMonitor

class BrowserContentMonitorTests(unittest.TestCase):
    def test_accepts_recent_known_categories(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps({"active": True, "category": "gambling", "host": "elephantbet.co.ao", "timestamp": time.time()}))
            state = BrowserContentMonitor(path).snapshot()
            self.assertTrue(state["active"])
            self.assertEqual(state["category"], "gambling")
            self.assertEqual(state["host"], "elephantbet.co.ao")

    def test_rejects_stale_or_unknown_category(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps({"active": True, "category": "unknown", "timestamp": time.time()}))
            self.assertFalse(BrowserContentMonitor(path).snapshot()["active"])
            path.write_text(json.dumps({"active": True, "category": "adult", "timestamp": time.time() - 100}))
            self.assertFalse(BrowserContentMonitor(path).snapshot()["active"])

    def test_missing_file_is_inactive(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(BrowserContentMonitor(Path(tmp) / "missing").snapshot()["active"])

if __name__ == "__main__": unittest.main()
