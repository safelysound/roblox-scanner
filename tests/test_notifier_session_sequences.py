"""Characterize current session rules, including ambiguities—not desired fixes.

These tests simulate inputs at detect()'s boundary. An empty successful sweep
and a skipped failed sweep cannot establish that a user actually departed.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class SessionSequence:
    def __init__(self):
        self.state = jn.fresh_state()
        self.diagnostics = {}
        self.alerts = []

    def observe(self, now, job="server-A", *, visible=True, poll_ok=True,
                seeded=True, delivered=True, prune=True):
        # Match the caller: completely failed polls do not call detect().
        if not poll_ok:
            return []
        records = {42: {"userId": 42, "userPresenceType": 2,
                        "universeId": 123, "gameId": job}} if visible else {}
        ready = jn.detect(self.state, records, now, seeded, 180, 30,
                          diagnostics=self.diagnostics, prune=prune)
        for uid in ready:
            self.alerts.append((now, copy.deepcopy(self.diagnostics.get(uid, {}))))
            # Match successful delivery; failed deliveries retain pending state.
            if delivered:
                self.state["pending"].pop(uid, None)
                self.diagnostics.pop(uid, None)
        return ready


class NotifierSessionSequenceTests(unittest.TestCase):
    def seeded(self):
        sequence = SessionSequence()
        self.assertEqual(sequence.observe(1000, seeded=False), [])
        return sequence

    def test_continuous_same_server_never_reannounces(self):
        s = self.seeded()
        for now in range(1020, 1601, 20):
            self.assertEqual(s.observe(now), [])
        self.assertEqual(s.alerts, [])

    def test_brief_unresolved_visibility_then_same_server_is_silent(self):
        s = self.seeded()
        for now in (1020, 1040, 1060):
            self.assertEqual(s.observe(now, visible=False), [])
        self.assertEqual(s.state["hunt"][42], 1000)
        self.assertEqual(s.observe(1080), [])

    def test_failed_polls_do_not_refresh_last_seen_and_short_gap_is_silent(self):
        s = self.seeded()
        before = copy.deepcopy(s.state)
        for now in (1020, 1040, 1060):
            self.assertEqual(s.observe(now, poll_ok=False), [])
        self.assertEqual(s.state, before)
        self.assertEqual(s.observe(1080), [])

    def test_long_unresolved_or_failed_gap_can_trigger_same_server_alert(self):
        # Known limitation: neither sequence proves a real departure.
        for failure in (False, True):
            with self.subTest(failed_poll=failure):
                s = self.seeded()
                for now in (1060, 1120, 1180):
                    s.observe(now, visible=False, poll_ok=not failure)
                self.assertEqual(s.observe(1200), [42])
                evidence = s.alerts[-1][1]
                self.assertEqual(evidence["reason"], "observation_gap")
                self.assertTrue(evidence["sameKnownServer"])
                self.assertEqual(s.observe(1220), [])

    def test_grace_boundary_is_inclusive(self):
        for gap, expected in ((180, []), (181, [42])):
            with self.subTest(gap=gap):
                s = self.seeded()
                self.assertEqual(s.observe(1000 + gap), expected)

    def test_real_same_server_rejoin_is_indistinguishable_from_unresolved_gap(self):
        # detect receives only target-game records. An observed other-game or
        # offline record is filtered upstream and arrives here as absence too.
        left = self.seeded()
        unknown = self.seeded()
        for now in (1060, 1120, 1180):
            left.observe(now, visible=False)
            unknown.observe(now, visible=False)
        self.assertEqual(left.observe(1200), [42])
        self.assertEqual(unknown.observe(1200), [42])
        self.assertEqual(left.state, unknown.state)
        self.assertEqual(left.alerts, unknown.alerts)

    def test_server_switch_is_immediate_and_stream_final_pass_does_not_repeat(self):
        s = self.seeded()
        self.assertEqual(s.observe(1020, "server-B", prune=False), [42])
        self.assertEqual(s.alerts[-1][1]["reason"], "server_changed")
        self.assertEqual(s.observe(1021, "server-B"), [])
        self.assertEqual(s.observe(1040, "server-B"), [])

    def test_alternating_server_answers_each_generate_a_switch_alert(self):
        # Known limitation: this input could mean actual hopping OR inconsistent
        # upstream answers. Current rules cannot independently distinguish them.
        s = self.seeded()
        for now, job in ((1020, "server-B"), (1040, "server-A"), (1060, "server-B")):
            self.assertEqual(s.observe(now, job), [42])
        self.assertEqual([detail["reason"] for _, detail in s.alerts], ["server_changed"] * 3)

    def test_hidden_server_interlude_keeps_known_server_and_does_not_reannounce(self):
        s = self.seeded()
        self.assertEqual(s.observe(1020, None), [])
        self.assertEqual(s.state["last_job"][42], "server-A")
        self.assertEqual(s.observe(1040), [])

    def test_first_detection_waits_for_hidden_server_then_announces_once(self):
        s = SessionSequence()
        self.assertEqual(s.observe(1000, None), [])
        self.assertEqual(s.observe(1020, None), [])
        self.assertEqual(s.observe(1030, None), [42])
        self.assertEqual(s.alerts[-1][1]["reason"], "first_observation")
        self.assertEqual(s.observe(1040, None), [])

    def test_failed_switch_delivery_retains_pending_but_same_server_shortcuts_retry(self):
        # Characterize a further limitation, not an endorsement: detect updates
        # last_job before delivery, so a subsequent matching-server observation
        # takes the continuity shortcut even while pending is still retained.
        s = self.seeded()
        self.assertEqual(s.observe(1020, "server-B", delivered=False), [42])
        self.assertIn(42, s.state["pending"])
        self.assertEqual(s.observe(1040, "server-B"), [])
        self.assertIn(42, s.state["pending"])


if __name__ == "__main__":
    unittest.main()
