import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import follow_coverage as fc


def response(data, status=200):
    result = Mock(status_code=status)
    result.json.return_value = data
    return result


class CoverageTests(unittest.TestCase):
    def session(self, *pages):
        session = Mock()
        session.get.side_effect = [response({"id": 10, "name": "PoolUser"}), *pages]
        return session

    @patch("follow_coverage.time.sleep")
    def test_pagination_and_identity_are_read_only(self, sleep):
        session = self.session(
            response({"data": [{"id": 1}], "nextPageCursor": "a+b="}),
            response({"data": [{"id": 2}], "nextPageCursor": None}),
        )
        result = fc.inspect_account("ROBLOX_COOKIE", "secret-cookie", session)
        self.assertTrue(result["authenticated"])
        self.assertTrue(result["complete"])
        self.assertEqual(result["following"], [1, 2])
        self.assertEqual(session.get.call_args.kwargs["params"]["cursor"], "a+b=")
        session.post.assert_not_called()
        self.assertNotIn("secret-cookie", json.dumps(result))
        session.close.assert_called_once()

    def test_partial_read_never_means_confirmed_unfollowed(self):
        session = self.session(
            response({"data": [{"id": 1}], "nextPageCursor": "next"}),
            response({}, 429),
        )
        with patch("follow_coverage.time.sleep"):
            account = fc.inspect_account("ROBLOX_COOKIE", "secret", session)
        report = fc.build_report({1: "one", 2: "two"}, [account])
        self.assertEqual(report["observed_followed_count"], 1)
        self.assertIsNone(report["confirmed_unfollowed_count"])
        self.assertEqual(report["unresolved_count"], 1)
        self.assertEqual(report["plan_status"], "provisional_do_not_execute")

    def test_auth_failure_and_no_pool_are_incomplete(self):
        session = Mock()
        session.get.return_value = response({}, 401)
        account = fc.inspect_account("ROBLOSECURITY", "secret", session)
        self.assertFalse(account["authenticated"])
        self.assertFalse(fc.build_report({1: None}, [account])["coverage_complete"])
        self.assertFalse(fc.build_report({1: None}, [])["coverage_complete"])
        session.post.assert_not_called()

    @patch("follow_coverage.time.sleep")
    def test_repeated_cursor_and_malformed_page_are_incomplete(self, sleep):
        for pages in (
            [response({"data": [{"id": 1}], "nextPageCursor": "x"})] * 2,
            [response({"data": []})],
            [response({"data": [], "nextPageCursor": "x"})],
        ):
            result = fc.inspect_account("SLOT", "secret", self.session(*pages))
            self.assertFalse(result["complete"])

    def test_priority_dedup_and_offline_members_included(self):
        account = {"authenticated": True, "complete": True, "following": [1]}
        report = fc.build_report({1: "one", 2: "two", 3: "three"}, [account], [3, 3, 99])
        self.assertEqual([x["userId"] for x in report["plan"]], [3, 2])
        self.assertEqual(report["confirmed_unfollowed_count"], 2)
        self.assertEqual(report["priorities_outside_roster"], [99])
        self.assertEqual(report["plan_status"], "ready")

    def test_cli_incomplete_report_and_failure_preserves_previous_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "coverage.json"
            argv = ["follow_coverage.py", "--output", str(output)]
            with patch.object(sys, "argv", argv), \
                    patch("follow_coverage.load_tracker_config", return_value={"id": "admin"}), \
                    patch("follow_coverage.load_roster", return_value={1: "one"}), \
                    patch("follow_coverage._get_all_cookies", return_value=[]):
                self.assertEqual(fc.main(), 2)
            self.assertFalse(json.loads(output.read_text())["coverage_complete"])
            original = output.read_text()
            with patch.object(sys, "argv", argv), \
                    patch("follow_coverage.load_tracker_config", side_effect=ValueError("secret")), \
                    patch("sys.stderr") as stderr:
                self.assertEqual(fc.main(), 1)
            self.assertNotIn("secret", str(stderr.write.call_args_list))
            self.assertEqual(output.read_text(), original)

    @patch("follow_coverage.fetch_group_members")
    def test_roster_preserves_primary_and_additional_group_filters(self, fetch):
        fetch.side_effect = [
            [{"userId": 1, "username": "primary", "rank": 1}],
            [{"userId": 2, "username": "qa", "rank": 1},
             {"userId": 3, "username": "guest", "rank": 0}],
        ]
        roster = fc.load_roster({"groupId": 1200769,
                                 "groupSources": [{"groupId": 3055661, "minRank": 1}],
                                 "extraIds": [2, 4]})
        self.assertEqual(roster, {1: "primary", 2: "qa", 4: None})
        self.assertEqual([c.args[0] for c in fetch.call_args_list], [1200769, 3055661])
        self.assertTrue(all(c.kwargs["strict"] for c in fetch.call_args_list))


if __name__ == "__main__":
    unittest.main()
