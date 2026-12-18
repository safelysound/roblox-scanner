"""Caller-level characterization of webhook acknowledgement and pending state.

No real presence, metadata, threading, sleeps, or Discord requests are used.
Tests intentionally record current limitations rather than changing eligibility.
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class NotifierDeliveryRecoveryTests(unittest.TestCase):
    def run_notifier(self, state_path, jobs, outcomes, start=1000):
        clock = [float(start)]
        polls = []
        records = iter(jobs)
        def poll(*args, **kwargs):
            clock[0] += 20
            job = next(records)
            batch = {42: {"userId": 42, "userPresenceType": 2,
                          "placeId": 123, "universeId": 456, "gameId": job}}
            polls.append(job)
            kwargs["on_batch"](batch)
            return batch, True, True
        config = ({"tracker": "admin", "title": "Admin joined {game}",
                   "thumbnail": "none", "interval": 1},
                  {"admin": {"id": "admin"}},
                  {"targetPlaceId": 123, "targetUniverseId": 456,
                   "targetGameName": "Test Game"})
        argv = ["join_notifier.py", "--notifier", "admin", "--state", str(state_path),
                "--duration", str(20 * len(jobs) - 1), "--interval", "1"]
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", argv))
            stack.enter_context(patch.dict(jn.os.environ, {"WEBHOOK": "https://example.invalid/webhook",
                                                         "FOLLOW_ROUTES_FILE": ""}))
            stack.enter_context(patch.object(jn, "load_config", return_value=config))
            stack.enter_context(patch.object(jn, "_get_all_cookies", return_value=[("pool", "fake-cookie")]))
            stack.enter_context(patch.object(jn, "resolve_ids", return_value=[42]))
            stack.enter_context(patch.object(jn, "resolve_game_name", return_value="Test Game"))
            stack.enter_context(patch.object(jn, "fetch_user_infos", return_value={42: {"username": "TestUser"}}))
            stack.enter_context(patch.object(jn.threading, "Thread"))
            stack.enter_context(patch.object(jn.time, "time", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(jn.time, "sleep"))
            stack.enter_context(patch.object(jn, "poll", side_effect=poll))
            stack.enter_context(patch.object(jn, "build_payload", return_value={"embeds": []}))
            webhook = stack.enter_context(patch.object(jn, "post_webhook", side_effect=outcomes))
            # Catch accidental extra HTTP paths even if later code changes add one.
            request = stack.enter_context(patch("requests.sessions.Session.request",
                                                side_effect=AssertionError("Unexpected network access")))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            self.assertEqual(jn.main(), 0)
            request.assert_not_called()
        notices = [line for line in output.getvalue().splitlines()
                   if line.startswith("::notice title=announcement evidence ")]
        self.assertEqual(len(notices), 1)
        self.last_evidence_summary = json.loads(notices[0].split("::", 2)[2])
        self.assertEqual(self.last_evidence_summary["totalAttempts"], webhook.call_count)
        self.assertEqual(len(polls), len(jobs))
        return webhook.call_count, json.loads(state_path.read_text())

    def seed(self, path):
        state = jn.fresh_state()
        state.update(target="123:456", updated=1000, shards=1)
        state["hunt"][42] = 1000
        state["last_job"][42] = "server-A"
        state["last_place"][42] = 456
        path.write_text(json.dumps(state))

    def test_accepted_streamed_switch_not_repeated_in_final_or_next_sweep(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            count, state = self.run_notifier(path, ["server-B"] * 3, [(True, None)])
            self.assertEqual(count, 1)
            self.assertEqual(state["pending"], {})
            self.assertEqual(state["last_job"]["42"], "server-B")
            count, reloaded = self.run_notifier(path, ["server-B"] * 2, [], start=1070)
            self.assertEqual(count, 0)
            self.assertEqual(reloaded["pending"], {})

    def test_failed_switch_is_not_retried_despite_later_same_server_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            count, state = self.run_notifier(path, ["server-B"] * 3, [(False, None)])
            self.assertEqual(count, 1)  # Current limitation: no second send attempt.
            self.assertIn("42", state["pending"])
            self.assertEqual(state["last_job"]["42"], "server-B")
            # Exercise actual save/load handoff, not just in-memory detector state.
            count, reloaded = self.run_notifier(path, ["server-B"] * 2, [], start=1070)
            self.assertEqual(count, 0)
            self.assertIn("42", reloaded["pending"])

    def rate_limited(self, *args, delivery=None, **kwargs):
        delivery.update(retryable=True, retryAfter=30)
        return False, None

    def test_explicit_rate_limit_retries_after_cooldown_then_acknowledges(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            attempts = []
            def send(*args, delivery=None, **kwargs):
                attempts.append(1)
                if len(attempts) == 1:
                    return self.rate_limited(delivery=delivery)
                return True, None
            count, state = self.run_notifier(path, ["server-B"] * 4, send)
            self.assertEqual(count, 2)
            self.assertEqual(state["pending"], {})
            self.assertEqual(state["delivery_retries"], {})

    def test_rate_limit_cooldown_survives_actual_state_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            count, state = self.run_notifier(path, ["server-B"], self.rate_limited)
            self.assertEqual(count, 1)
            self.assertEqual(state["delivery_retries"]["42"]["nextAttempt"], 1050)
            count, state = self.run_notifier(path, ["server-B"] * 3, [(True, None)], start=1021)
            self.assertEqual(count, 1)
            self.assertEqual(state["pending"], {})

    def test_rate_limit_retries_are_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            count, state = self.run_notifier(path, ["server-B"] * 12, self.rate_limited)
            self.assertEqual(count, 4)  # initial delivery + at most three deferred sends
            self.assertEqual(state["pending"], {})
            self.assertEqual(state["delivery_retries"], {})

    def test_new_session_supersedes_deferred_rate_limited_event(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            calls = []
            def send(*args, delivery=None, **kwargs):
                calls.append(1)
                return self.rate_limited(delivery=delivery) if len(calls) == 1 else (True, None)
            count, state = self.run_notifier(path, ["server-B", "server-C", "server-C"], send)
            self.assertEqual(count, 2)
            self.assertEqual(state["last_job"]["42"], "server-C")
            self.assertEqual(state["delivery_retries"], {})

    def test_later_server_switch_can_replace_failed_pending_event(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            self.seed(path)
            count, state = self.run_notifier(
                path, ["server-B", "server-C", "server-C"], [(False, None), (True, None)])
            self.assertEqual(count, 2)
            self.assertEqual(state["pending"], {})
            self.assertEqual(state["last_job"]["42"], "server-C")


if __name__ == "__main__":
    unittest.main()
