"""Compatibility and transport-independence of extracted session logic."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn
import notifier_sessions as sessions


class SessionModuleTests(unittest.TestCase):
    def test_existing_session_api_is_reexported_without_wrappers(self):
        for name in ("is_hunt", "fresh_state", "load_state", "save_state", "detect", "LOAD_INFO"):
            self.assertIs(getattr(jn, name), getattr(sessions, name))
        self.assertEqual(jn.PENDING_MAX_AGE, sessions.PENDING_MAX_AGE)
        self.assertEqual(jn.STATE_MAX_STALE, sessions.STATE_MAX_STALE)

    def test_session_module_import_does_not_load_transports(self):
        script = """
import sys
import notifier_sessions
assert 'requests' not in sys.modules
assert 'tracker_scanner' not in sys.modules
assert 'developer_scanner' not in sys.modules
assert 'join_notifier' not in sys.modules
"""
        subprocess.run([sys.executable, "-c", script],
                       cwd=Path(__file__).resolve().parent.parent, check=True)

    def test_standalone_state_roundtrip_preserves_retry_format(self):
        state = sessions.fresh_state()
        state.update(target="123:456", shards=1)
        state["hunt"][42] = 990
        state["pending"][42] = 980
        state["last_job"][42] = "server"
        state["last_place"][42] = 456
        state["delivery_retries"] = {42: {"job": "server", "place": 456,
            "created": 980, "attempts": 1, "nextAttempt": 1030}}
        with tempfile.TemporaryDirectory() as directory, patch.object(sessions.time, "time", return_value=1000):
            path = Path(directory) / "nested" / "state.json"
            sessions.save_state(path, state)
            raw = json.loads(path.read_text())
            self.assertIn("42", raw["delivery_retries"])
            self.assertFalse(Path(str(path) + ".tmp").exists())
            restored, seeded = sessions.load_state(path, target_sig="123:456", target_ids={123, 456})
        self.assertTrue(seeded)
        self.assertEqual(restored, state)
        self.assertEqual(jn.LOAD_INFO["result"], "loaded")


if __name__ == "__main__":
    unittest.main()
