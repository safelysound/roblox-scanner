import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from announcement_summary import AnnouncementSummary


class AnnouncementSummaryTests(unittest.TestCase):
    def payload(self, summary):
        return json.loads(summary.notice("admin[0/6]").split("::", 2)[2])

    def evidence(self, uid=42):
        return {"userId": uid, "reason": "server_changed", "fingerprintScope": "a" * 16,
                "previousServerFingerprint": "b" * 24, "currentServerFingerprint": "c" * 24,
                "previousObservedAt": 1000, "observedAt": 1020, "pendingAgeSeconds": 0,
                "deliveryAccepted": True, "dryRun": False}

    def test_allowlisted_transition_fields_survive_but_secrets_and_raw_ids_do_not(self):
        summary = AnnouncementSummary()
        evidence = self.evidence()
        evidence.update(gameId="raw-server-id", cookie="secret-cookie", webhook="secret-url",
                        notifier="untrusted\n::error::oops")
        summary.add(evidence)
        payload = self.payload(summary)
        self.assertEqual(payload["records"][0]["currentServerFingerprint"], "c" * 24)
        self.assertEqual(payload["records"][0]["observedAt"], 1020)
        for excluded in ("raw-server-id", "secret-cookie", "secret-url", "untrusted"):
            self.assertNotIn(excluded, summary.notice("admin"))

    def test_record_limit_keeps_ordered_prefix_and_reports_exact_omissions(self):
        summary = AnnouncementSummary()
        for uid in range(1, 101):
            summary.add(self.evidence(uid))
        payload = self.payload(summary)
        self.assertEqual(payload["totalAttempts"], 100)
        self.assertEqual(payload["included"], 20)
        self.assertEqual(payload["omitted"], 80)
        self.assertEqual([r["userId"] for r in payload["records"]], list(range(1, 21)))
        self.assertLess(len(summary.notice("admin").encode()), 14000)

    def test_byte_budget_does_not_admit_later_records_after_truncation(self):
        summary = AnnouncementSummary(max_record_bytes=1)
        summary.add(self.evidence())
        summary.add({})
        self.assertEqual(self.payload(summary)["omitted"], 2)
        self.assertEqual(summary.records, [])

    def test_invalid_values_are_dropped_and_empty_summary_is_valid(self):
        summary = AnnouncementSummary()
        self.assertEqual(self.payload(summary)["totalAttempts"], 0)
        summary.add({"userId": True, "reason": [], "currentServerFingerprint": "raw-server",
                     "observedAt": float("nan"), "pendingAgeSeconds": float("inf"),
                     "deliveryAccepted": "yes", "fingerprintScope": "a" * 10000})
        record = self.payload(summary)["records"][0]
        self.assertEqual(record["reason"], "unknown")
        for key in ("userId", "currentServerFingerprint", "observedAt", "pendingAgeSeconds",
                    "deliveryAccepted", "fingerprintScope"):
            self.assertNotIn(key, record)

    def test_workflow_command_title_is_escaped_and_bounded(self):
        notice = AnnouncementSummary().notice("x%,:\r\n::error::bad" + "a" * 1000)
        self.assertNotIn("\n", notice)
        self.assertNotIn("\r", notice)
        self.assertIn("%25%2C%3A%0D%0A", notice)
        self.assertEqual(notice.count("::"), 2)

    def test_failed_attempts_and_dry_runs_are_not_disguised_as_successes(self):
        summary = AnnouncementSummary()
        summary.add(dict(self.evidence(), deliveryAccepted=False))
        summary.add(dict(self.evidence(), dryRun=True))
        records = self.payload(summary)["records"]
        self.assertFalse(records[0]["deliveryAccepted"])
        self.assertTrue(records[1]["dryRun"])


if __name__ == "__main__":
    unittest.main()
