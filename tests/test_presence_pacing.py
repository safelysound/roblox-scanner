import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class Clock:
    def __init__(self):
        self.now = 100.0
        self.waits = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class PresencePacingTests(unittest.TestCase):
    def pacer(self):
        clock = Clock()
        return clock, jn.PresencePacer(clock=clock.time, sleep=clock.sleep)

    def test_starts_are_spaced_and_idle_time_does_not_bank_bursts(self):
        clock, pacer = self.pacer()
        starts = []
        for _ in range(60):
            self.assertTrue(pacer.acquire())
            starts.append(clock.now)
        self.assertGreater(starts[-1] - starts[0], 60)
        clock.now += 100
        pacer.acquire()
        first = clock.now
        pacer.acquire()
        self.assertAlmostEqual(clock.now - first, 60 / 54)

    def test_shared_cooldown_then_spacing(self):
        clock, pacer = self.pacer()
        pacer.acquire()
        pacer.defer(5.15)
        self.assertTrue(pacer.acquire())
        self.assertAlmostEqual(clock.now, 105.15)
        self.assertTrue(pacer.acquire())
        self.assertAlmostEqual(clock.now, 105.15 + 60 / 54)

    def test_long_cooldown_is_not_bypassed(self):
        clock, pacer = self.pacer()
        pacer.defer(60)
        self.assertFalse(pacer.acquire())
        self.assertEqual(clock.waits, [])
        clock.now += 60
        self.assertTrue(pacer.acquire())

    def test_cooldown_extension_while_sleeping_is_rechecked(self):
        clock, pacer = self.pacer()
        pacer.acquire()
        def sleep(seconds):
            clock.sleep(seconds)
            if len(clock.waits) == 1:
                pacer.defer(5)
        pacer.sleep = sleep
        self.assertTrue(pacer.acquire())
        self.assertAlmostEqual(clock.now, 100 + 60 / 54 + 5)

    def test_parallel_workers_share_admission(self):
        pacer = jn.PresencePacer(interval=0.02)
        barrier = threading.Barrier(6)
        def start(_):
            barrier.wait()
            self.assertTrue(pacer.acquire())
        with ThreadPoolExecutor(max_workers=6) as executor:
            beginning = time.monotonic()
            list(executor.map(start, range(6)))
        self.assertGreaterEqual(time.monotonic() - beginning, 0.095)

    def account(self):
        account = jn.Account("test", "not-a-real-cookie")
        account.sess = Mock()
        return account

    def response(self, status, headers=None):
        response = Mock(status_code=status, headers=headers or {})
        response.json.return_value = {"userPresences": [{"userId": 1}]}
        return response

    def test_429_retry_and_other_accounts_share_gate(self):
        clock, pacer = self.pacer()
        one, two = self.account(), self.account()
        one.sess.post.side_effect = [self.response(429, {"retry-after": "5"}), self.response(200)]
        two.sess.post.return_value = self.response(200)
        with patch.object(jn, "_PRESENCE_PACER", pacer):
            self.assertIsNotNone(one.presence([1]))
            after_retry = clock.now
            self.assertIsNotNone(two.presence([1]))
        self.assertEqual(one.requests, 2)
        self.assertEqual(one.limited, [5])
        self.assertGreaterEqual(after_retry, 105.15)
        self.assertAlmostEqual(clock.now - after_retry, 60 / 54)

    def test_csrf_retries_are_paced(self):
        clock, pacer = self.pacer()
        account = self.account()
        account.sess.post.side_effect = [
            self.response(403, {"x-csrf-token": "token"}), self.response(200)]
        with patch.object(jn, "_PRESENCE_PACER", pacer):
            self.assertIsNotNone(account.presence([1]))
        self.assertAlmostEqual(clock.now, 100 + 60 / 54)
        self.assertEqual(account.requests, 2)

    def test_invalid_retry_after_defaults_and_long_cooldown_blocks_other_account(self):
        for header in ("nan", "inf", "-1", "invalid"):
            _, pacer = self.pacer()
            account = self.account()
            account.sess.post.side_effect = [self.response(429, {"retry-after": header}), self.response(200)]
            with patch.object(jn, "_PRESENCE_PACER", pacer):
                self.assertIsNotNone(account.presence([1]))
            self.assertEqual(account.limited, [5])
        _, pacer = self.pacer()
        one, two = self.account(), self.account()
        one.sess.post.return_value = self.response(429, {"retry-after": "60"})
        with patch.object(jn, "_PRESENCE_PACER", pacer):
            self.assertIsNone(one.presence([1]))
            self.assertIsNone(two.presence([1]))
        two.sess.post.assert_not_called()
        self.assertEqual(two.requests, 0)


if __name__ == "__main__":
    unittest.main()
