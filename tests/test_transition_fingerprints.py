"""Diagnostic-only server correlation must not alter detector decisions/state."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import notifier_sessions as ns


class TransitionFingerprintTests(unittest.TestCase):
    def test_tokens_are_stable_within_scope_and_keyed(self):
        with patch.object(ns, "_FINGERPRINT_KEY", b"a" * 32):
            first = ns.server_fingerprint("server-A")
            self.assertEqual(first, ns.server_fingerprint("server-A"))
            self.assertNotEqual(first, ns.server_fingerprint("server-B"))
        with patch.object(ns, "_FINGERPRINT_KEY", b"b" * 32):
            self.assertNotEqual(first, ns.server_fingerprint("server-A"))
        self.assertRegex(first, r"^[0-9a-f]{24}$")
        self.assertIsNone(ns.server_fingerprint(None))
        self.assertIsNone(ns.server_fingerprint(""))

    def test_independent_processes_do_not_share_scope_or_tokens(self):
        code = ('import json, notifier_sessions as s; '
                'print(json.dumps([s._FINGERPRINT_SCOPE, s.server_fingerprint("same-server")]))')
        root = Path(__file__).resolve().parent.parent
        one = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=root))
        two = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=root))
        self.assertNotEqual(one[0], two[0])
        self.assertNotEqual(one[1], two[1])

    def test_alternating_transitions_correlate_without_raw_ids(self):
        state = ns.fresh_state()
        baseline = copy.deepcopy(state)
        evidence = {}
        details = []
        for now, job in ((1000, "raw-server-A"), (1020, "raw-server-B"),
                         (1040, "raw-server-A"), (1060, "raw-server-B")):
            records = {42: {"userPresenceType": 2, "universeId": 123, "gameId": job}}
            seeded = now != 1000
            expected = ns.detect(baseline, records, now, seeded, 180, 30)
            actual = ns.detect(state, records, now, seeded, 180, 30, diagnostics=evidence)
            self.assertEqual(actual, expected)
            self.assertEqual(state, baseline)
            if actual:
                details.append(copy.deepcopy(evidence[42]))
                state["pending"].pop(42, None)
                baseline["pending"].pop(42, None)
                evidence.pop(42, None)
        ab, ba, ab_again = details
        self.assertEqual(ab["previousServerFingerprint"], ba["currentServerFingerprint"])
        self.assertEqual(ab["currentServerFingerprint"], ba["previousServerFingerprint"])
        self.assertEqual(ab["currentServerFingerprint"], ab_again["currentServerFingerprint"])
        self.assertEqual(ab["previousObservedAt"], 1000)
        self.assertEqual(ab["observedAt"], 1020)
        self.assertEqual({d["fingerprintScope"] for d in details}, {ns._FINGERPRINT_SCOPE})
        encoded = json.dumps(details)
        self.assertNotIn("raw-server", encoded)
        self.assertNotIn("Fingerprint", json.dumps(state))

    def test_unknown_previous_server_and_delayed_delivery_keep_origin_evidence(self):
        state = ns.fresh_state()
        evidence = {}
        record = {1: {"userPresenceType": 2, "universeId": 123}}
        self.assertEqual(ns.detect(state, record, 1000, True, 180, 30, diagnostics=evidence), [])
        first = copy.deepcopy(evidence[1])
        self.assertIsNone(first["previousServerFingerprint"])
        self.assertIsNone(first["currentServerFingerprint"])
        record[1]["gameId"] = "newly-resolved-server"
        self.assertEqual(ns.detect(state, record, 1010, True, 180, 30, diagnostics=evidence), [1])
        self.assertEqual(evidence[1], first)  # origin of pending event, not delivery-time snapshot

    def test_no_hashing_without_diagnostics_or_during_continuity(self):
        state = ns.fresh_state()
        record = {1: {"userPresenceType": 2, "gameId": "server", "universeId": 123}}
        with patch.object(ns, "server_fingerprint", side_effect=AssertionError("Unexpected fingerprint")):
            ns.detect(state, record, 1000, False, 180, 30)
            ns.detect(state, record, 1020, True, 180, 30, diagnostics={})
            record[1]["gameId"] = "different"
            ns.detect(state, record, 1040, True, 180, 30)


if __name__ == "__main__":
    unittest.main()
