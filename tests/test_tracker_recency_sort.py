import sys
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


class RecencySortTests(unittest.TestCase):
    def ordered(self, players, any_game=False):
        data = {"meta": {"targetPlaceId": 123, "targetUniverseId": 456, "anyGame": any_game},
                "target_game_players": players, "other_game_players": []}
        return du._format_player_lines(data)

    def assert_order(self, players, expected, any_game=False):
        lines = self.ordered(players, any_game)
        self.assertEqual(len(lines), len(expected))
        for line, uid in zip(lines, expected):
            self.assertIn(f"/users/{uid}/profile)", line)

    def test_newest_first_regardless_of_follow_status(self):
        self.assert_order([player(1, 100), player(2, 300, isFollowing=True), player(3, 200)], [2, 3, 1])

    def test_unknowns_follow_even_oldest_visible_player(self):
        self.assert_order([player(1, 999, placeId=None, universeId=None), player(2, 1),
                           player(3, 200)], [3, 2, 1])

    def test_ties_and_missing_times_have_deterministic_name_order(self):
        self.assert_order([player(4), player(3, 100), player(2, 100), player(1)], [2, 3, 1, 4])

    def test_any_game_orders_globally_not_by_game(self):
        self.assert_order([player(1, 100, gameName="Alpha"),
                           player(2, 200, gameName="Zulu", placeId=999)], [2, 1], any_game=True)

    def test_appearing_offline_visible_player_participates_in_recency_order(self):
        self.assert_order([player(1, 100), player(2, 200, presenceType=0, isFollowing=True)], [2, 1])

    def test_reordering_does_not_change_line_text(self):
        players = [player(1, 100), player(2, 200, isFollowing=True)]
        lines = self.ordered(players)
        expected = [self.ordered([players[1]])[0], self.ordered([players[0]])[0]]
        self.assertEqual(lines, expected)


if __name__ == "__main__":
    unittest.main()
