import sys, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tracker_scanner as ts


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


class RosterRotationTest(unittest.TestCase):
    def setUp(self):
        self._orig_pool = ts._get_all_cookies
        self._orig_req = ts._request_with_backoff
        self._orig_sleep = ts.time.sleep
        ts.time.sleep = lambda *_: None

    def tearDown(self):
        ts._get_all_cookies = self._orig_pool
        ts._request_with_backoff = self._orig_req
        ts.time.sleep = self._orig_sleep

    def test_rotates_to_next_cookie_when_first_fails(self):
        ts._get_all_cookies = lambda: [("A", "cookie-a"), ("B", "cookie-b")]
        seen = []

        def fake_req(sess, method, url, **kw):
            ck = sess.cookies.get(".ROBLOSECURITY", domain=".roblox.com")
            seen.append(ck)
            if url.endswith("/v1/groups/9"):
                return _Resp(200, {"memberCount": 2})
            if ck == "cookie-a":
                return None  # no response, as in the failed run
            return _Resp(200, {"data": [
                {"user": {"userId": 1, "username": "x"}, "role": {"name": "Dev", "rank": 200}},
                {"user": {"userId": 2, "username": "y"}, "role": {"name": "Dev", "rank": 200}},
            ], "nextPageCursor": None})

        ts._request_with_backoff = fake_req
        members = ts.fetch_group_members(9, delay=0, strict=True)
        self.assertEqual([m["userId"] for m in members], [1, 2])
        self.assertIn("cookie-b", seen)

    def test_strict_still_raises_when_every_account_fails(self):
        ts._get_all_cookies = lambda: [("A", "a"), ("B", "b")]
        ts._request_with_backoff = lambda sess, method, url, **kw: (
            _Resp(200, {"memberCount": 5}) if url.endswith("/v1/groups/9") else None)
        with self.assertRaises(RuntimeError):
            ts.fetch_group_members(9, delay=0, strict=True)


if __name__ == "__main__":
    unittest.main()
