import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class AnnouncementDiagnosticsTests(unittest.TestCase):
    def run_case(self, last=None, previous_job=None, job="new-server", now=1000,
                 seeded=True, previous_place=123, place=123, pending=None):
        state = jn.fresh_state()
        if last is not None:
            state["hunt"][1] = last
        if previous_job:
            state["last_job"][1] = previous_job
        state["last_place"][1] = previous_place
        if pending is not None:
            state["pending"][1] = pending
        baseline = copy.deepcopy(state)
        presence = {1: {"userId": 1, "userPresenceType": 2,
                        "universeId": place, "gameId": job}}
        diagnostics = {}
        expected = jn.detect(baseline, presence, now, seeded, 180, 30)
        actual = jn.detect(state, presence, now, seeded, 180, 30, diagnostics=diagnostics)
        self.assertEqual(actual, expected)
        self.assertEqual(state, baseline)  # logging must not alter any decision or persisted value
        self.assertNotIn("new-server", json.dumps(diagnostics))
        return actual, diagnostics

    def test_first_observation(self):
        ready, reasons = self.run_case()
        self.assertEqual(ready, [1])
        self.assertEqual(reasons[1]["reason"], "first_observation")

    def test_server_change(self):
        ready, reasons = self.run_case(last=990, previous_job="old-server")
        self.assertEqual(ready, [1])
        self.assertEqual(reasons[1]["reason"], "server_changed")

    def test_same_server_after_gap_is_not_claimed_as_confirmed_rejoin(self):
        ready, reasons = self.run_case(last=700, previous_job="new-server")
        self.assertEqual(ready, [1])
        self.assertEqual(reasons[1]["reason"], "observation_gap")
        self.assertTrue(reasons[1]["sameKnownServer"])
        self.assertEqual(reasons[1]["observationGapSeconds"], 300)

    def test_continuing_session_and_seed_are_silent(self):
        for kwargs in ({"last": 990, "previous_job": "new-server"}, {"seeded": False}):
            ready, reasons = self.run_case(**kwargs)
            self.assertEqual(ready, [])
            self.assertEqual(reasons, {})

    def test_game_switch(self):
        ready, reasons = self.run_case(last=990, previous_job=None, previous_place=456)
        self.assertEqual(ready, [1])
        self.assertEqual(reasons[1]["reason"], "game_changed")

    def test_pending_carried_from_prior_run_is_labelled_honestly(self):
        ready, reasons = self.run_case(last=990, pending=950, job=None)
        self.assertEqual(ready, [1])
        self.assertEqual(reasons[1]["reason"], "pending_from_previous_observation")

    def test_delayed_server_resolution_preserves_original_reason(self):
        state = jn.fresh_state()
        reasons = {}
        p = {1: {"userPresenceType": 2, "universeId": 123}}
        self.assertEqual(jn.detect(state, p, 1000, True, 180, 30, diagnostics=reasons), [])
        p[1]["gameId"] = "server"
        self.assertEqual(jn.detect(state, p, 1010, True, 180, 30, diagnostics=reasons), [1])
        self.assertEqual(reasons[1]["reason"], "first_observation")

    def test_expired_diagnostic_records_are_pruned(self):
        reasons = {1: {"reason": "first_observation"}}
        state = jn.fresh_state()
        state["pending"][1] = 0
        jn.detect(state, {}, 1000, True, 180, 30, diagnostics=reasons)
        self.assertEqual(reasons, {})


if __name__ == "__main__":
    unittest.main()
