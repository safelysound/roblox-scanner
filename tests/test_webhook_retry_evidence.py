import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class WebhookRetryEvidenceTests(unittest.TestCase):
    def response(self, status):
        return Mock(status_code=status, text="test", json=lambda: {"retry_after": 45})

    def test_only_unambiguous_rate_limits_enable_deferred_retry(self):
        cases = [([self.response(429)] * 3, True),
                 ([requests.Timeout("test"), self.response(429), self.response(429)], False),
                 ([self.response(500), self.response(429), self.response(429)], False),
                 ([self.response(401)], False),
                 ([self.response(200)], False)]
        for responses, expected in cases:
            with self.subTest(expected=expected, count=len(responses)):
                evidence = {}
                with patch.object(jn._WEBHOOK_SESS, "post", side_effect=responses), \
                        patch.object(jn.time, "sleep"):
                    jn.post_webhook("https://example.invalid/hook", {"embeds": []}, False,
                                    delivery=evidence)
                self.assertEqual(evidence["retryable"], expected)
                if expected:
                    self.assertGreaterEqual(evidence["retryAfter"], 45)

    def test_ambiguity_survives_button_fallback(self):
        evidence = {}
        responses = [requests.Timeout("test"), self.response(400)] + [self.response(429)] * 3
        payload = {"embeds": [{"description": "test"}], "components": [
            {"components": [{"label": "Join", "url": "https://example.invalid/join"}]}]}
        with patch.object(jn._WEBHOOK_SESS, "post", side_effect=responses), \
                patch.object(jn.time, "sleep"):
            ok, _ = jn.post_webhook("https://example.invalid/hook", payload, False, delivery=evidence)
        self.assertFalse(ok)
        self.assertFalse(evidence["retryable"])
        self.assertTrue(evidence["ambiguous"])

    def test_expired_or_unobservable_session_does_not_get_resend(self):
        for now, job in ((1100, None), (1700, "server")):
            state = jn.fresh_state()
            state["hunt"][1] = now - 1
            state["last_job"][1] = "server"
            state["last_place"][1] = 456
            state["pending"][1] = 1000
            state["delivery_retries"] = {1: {"job": "server", "place": 456,
                "created": 1000, "nextAttempt": 1050, "attempts": 1}}
            ready = jn.detect(state, {1: {"universeId": 456, "gameId": job}},
                              now, True, 180, 30)
            self.assertEqual(ready, [])
            if now == 1700:
                self.assertEqual(state["pending"], {})


if __name__ == "__main__":
    unittest.main()
