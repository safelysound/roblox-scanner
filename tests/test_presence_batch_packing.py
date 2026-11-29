import sys
import threading
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import join_notifier as jn


class BatchPackingTests(unittest.TestCase):
    def run_poll(self, ids, viewers, answers=None, poll_no=1, count=3):
        accounts = [jn.Account(f"a{i}", "fake-cookie") for i in range(count)]
        calls = []
        lock = threading.Lock()
        def request(key):
            def presence(batch):
                with lock:
                    calls.append((key, list(batch)))
                return [(answers(key, uid) if answers else
                         {"userId": uid, "userPresenceType": 2, "placeId": 789, "gameId": "public"}) for uid in batch]
            return presence
        for account in accounts:
            account.presence = request(account.key)
        cache = {"viewer": dict(viewers)}
        streamed = []
        with patch.object(jn, "BATCH_STAGGER", 0):
            best, ok, complete = jn.poll(
                accounts, ids, poll_no=poll_no, cache=cache,
                follower_capable_keys=set(viewers.values()),
                on_batch=lambda batch: streamed.append(batch),
            )
        self.assertTrue(ok)
        self.assertTrue(complete)
        self.assertEqual(set(best), set(ids))
        self.assertTrue(all(len(batch) <= jn.PRESENCE_BATCH_SIZE for _, batch in calls))
        return calls, best, cache, streamed

    def test_spare_capacity_eliminates_public_request_without_moving_followers(self):
        size = jn.PRESENCE_BATCH_SIZE
        viewers = {1: "a0", 2: "a1"}
        ids = list(range(1, size + 2))
        calls, _, _, _ = self.run_poll(ids, viewers)
        self.assertEqual(len(calls), 2)  # previously 2 routed + 1 public
        for uid, viewer in viewers.items():
            self.assertEqual([key for key, batch in calls if uid in batch], [viewer])
        self.assertEqual(Counter(uid for _, batch in calls for uid in batch), Counter(ids))

    def test_overflow_keeps_public_sweeper_and_all_users(self):
        size = jn.PRESENCE_BATCH_SIZE
        calls, _, _, _ = self.run_poll(list(range(1, size * 3 + 2)), {1: "a0", 2: "a1"})
        self.assertEqual(len(calls), 4)
        self.assertTrue(any(key == "a2" for key, _ in calls))
        self.assertEqual(sum(len(batch) for _, batch in calls), size * 3 + 1)

    def test_full_pinned_batch_is_not_overfilled(self):
        size = jn.PRESENCE_BATCH_SIZE
        viewers = {uid: "a0" for uid in range(1, size + 1)}
        calls, _, _, _ = self.run_poll(list(range(1, size + 2)), viewers)
        self.assertEqual(len(calls), 2)
        self.assertEqual(next(batch for key, batch in calls if key == "a0"), list(range(1, size + 1)))

    def test_unpinned_only_retains_public_batching(self):
        size = jn.PRESENCE_BATCH_SIZE
        calls, _, _, _ = self.run_poll(list(range(1, size + 2)), {})
        self.assertEqual(len(calls), 2)
        self.assertEqual(len({key for key, _ in calls}), 2)

    def test_hidden_follower_probe_is_preserved_and_streamed(self):
        def answers(key, uid):
            if uid == 3:
                if key == "a1":
                    return {"userId": uid, "userPresenceType": 2, "placeId": 123,
                            "universeId": 456, "gameId": "server"}
                return {"userId": uid, "userPresenceType": 2}
            return {"userId": uid, "userPresenceType": 2, "placeId": 789, "gameId": "public"}
        calls, best, cache, streamed = self.run_poll(
            [1, 2, 3], {1: "a0", 2: "a1"}, answers, poll_no=2)
        self.assertEqual(calls[0][0] in {"a0", "a1"}, True)
        self.assertTrue(any(key == "a1" and 3 in batch for key, batch in calls))
        self.assertEqual(best[3]["gameId"], "server")
        self.assertTrue(any(batch.get(3, {}).get("gameId") == "server" for batch in streamed))

    def test_fill_order_rotates(self):
        assignments = []
        for poll_no in (1, 2):
            calls, _, _, _ = self.run_poll([1, 2, 3], {1: "a0", 2: "a1"}, poll_no=poll_no)
            assignments.append(next(key for key, batch in calls if 3 in batch))
        self.assertNotEqual(*assignments)


if __name__ == "__main__":
    unittest.main()
