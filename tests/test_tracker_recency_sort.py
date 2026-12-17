import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discord_updater as du


def player(uid, timestamp=None, **updates):
    result = {"userId": uid, "username": f"Player{uid}", "displayName": f"Player{uid}",
              "presenceType": 2, "placeId": 123, "universeId": 456,
              "isFollowing": False, "detectedJoining": timestamp}
    result.update(updates)
    return result


class OrderTests(unittest.TestCase):
    def ordered(self, players, any_game=False):
        data = {"meta": {"targetPlaceId": 123, "targetUniverseId": 456, "anyGame": any_game},
                "target_game_players": players, "other_game_players": []}
        return du._format_player_lines(data)

    def assert_order(self, players, expected, any_game=False):
        lines = self.ordered(players, any_game)
        self.assertEqual(len(lines), len(expected))
        for line, uid in zip(lines, expected):
            self.assertIn(f"/users/{uid}/profile)", line)

    def test_open_joins_first_then_must_follow_each_alphabetical(self):
        self.assert_order([player(1, 100), player(2, 300, isFollowing=True), player(3, 200)], [1, 3, 2])

    def test_detection_time_does_not_change_order(self):
        self.assert_order([player(3, 100), player(1, 999), player(2, 5)], [1, 2, 3])

    def test_unknowns_are_excluded_even_if_detected_most_recently(self):
        self.assert_order([player(1, 999, placeId=None, universeId=None), player(2, 1),
                           player(3, 200)], [2, 3])

    def test_unknown_only_embed_has_no_player_lines_and_follow_discovery_is_unchanged(self):
        from follow_unknown import load_unknowns
        unknown = player(1, 999, placeId=None, universeId=None)
        data = {"meta": {"targetPlaceId": 123, "targetUniverseId": 456},
                "target_game_players": [], "other_game_players": [unknown]}
        self.assertEqual(du._format_player_lines(data), [])
        self.assertNotIn("/users/1/profile", str(du.build_message_batches(data)))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan.json"
            path.write_text(json.dumps(data))
            ids, _ = load_unknowns(path)
        self.assertEqual(ids, [1])
        self.assertEqual(data["other_game_players"], [unknown])

    def test_other_games_and_followed_unknowns_are_also_excluded(self):
        self.assert_order([player(1, 100, placeId=999, universeId=888),
                           player(2, 200, placeId=None, universeId=None, isFollowing=True),
                           player(3, 300)], [3])

    def test_unknowns_are_hidden_in_any_game_mode_too(self):
        self.assert_order([player(1, 100, placeId=None, universeId=None),
                           player(2, 200, placeId=999)], [2], any_game=True)

    def test_ties_and_missing_times_have_deterministic_name_order(self):
        self.assert_order([player(4), player(3, 100), player(2, 100), player(1)], [1, 2, 3, 4])

    def test_any_game_orders_globally_not_by_game(self):
        self.assert_order([player(2, 100, gameName="Alpha"),
                           player(1, 200, gameName="Zulu", placeId=999)], [1, 2], any_game=True)

    def test_appearing_offline_counts_as_must_follow_and_sorts_last(self):
        self.assert_order([player(2, 200, presenceType=0), player(1, 100)], [1, 2])

    def test_reordering_does_not_change_line_text(self):
        players = [player(1, 100), player(2, 200, isFollowing=True)]
        lines = self.ordered(players)
        expected = [self.ordered([players[0]])[0], self.ordered([players[1]])[0]]
        self.assertEqual(lines, expected)


if __name__ == "__main__":
    unittest.main()
