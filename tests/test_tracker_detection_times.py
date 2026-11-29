import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discord_updater as du


def sample():
    return {"meta": {"targetPlaceId": 123, "targetUniverseId": 456,
                     "targetGameName": "The Great Build"},
            "target_game_players": [{"userId": 1, "username": "DevoidOfDebt",
                                     "displayName": "DevoidOfDebt", "presenceType": 2,
                                     "placeId": 123, "universeId": 456, "gameId": "server-a"}],
            "other_game_players": []}


class DetectionTimeTests(unittest.TestCase):
    def test_only_requested_suffix_changes_player_line(self):
        data = sample()
        before = du._format_player_lines(data, emoji=":Emoji:")[0]
        du.apply_detected_joining(data, {}, now=1000)
        after = du._format_player_lines(data, emoji=":Emoji:")[0]
        self.assertEqual(after, before.replace(
            ")\n  - Playing:", ") - Detected Joining: <t:1000:R>\n  - Playing:"))

    def test_refresh_preserves_and_server_switch_resets(self):
        data = sample()
        state = du.apply_detected_joining(data, {}, now=1000)
        state = du.apply_detected_joining(data, state, now=1300)
        self.assertEqual(data["target_game_players"][0]["detectedJoining"], 1000)
        data["target_game_players"][0]["gameId"] = "server-b"
        du.apply_detected_joining(data, state, now=1600)
        self.assertEqual(data["target_game_players"][0]["detectedJoining"], 1600)

    def test_unknown_server_does_not_reset_known_session(self):
        data = sample()
        state = du.apply_detected_joining(data, {}, now=1000)
        data["target_game_players"][0]["gameId"] = None
        state = du.apply_detected_joining(data, state, now=1300)
        self.assertEqual(state["sessions"]["1"]["firstSeen"], 1000)
        self.assertEqual(state["sessions"]["1"]["job"], "server-a")

    def test_target_change_and_long_gap_reset(self):
        data = sample()
        state = du.apply_detected_joining(data, {}, now=1000)
        du.apply_detected_joining(data, state, now=2000)
        self.assertEqual(data["target_game_players"][0]["detectedJoining"], 2000)
        data["meta"]["targetUniverseId"] = 999
        du.apply_detected_joining(data, state, now=1300)
        self.assertEqual(data["target_game_players"][0]["detectedJoining"], 1300)

    def test_explicit_departure_resets_but_missing_answer_does_not(self):
        for raw, expected in [(None, 1000), ({"userPresenceType": 0}, 1600)]:
            data = sample()
            state = du.apply_detected_joining(data, {}, now=1000)
            absent = {"meta": data["meta"], "offline_or_website": [
                {"userId": 1, "presenceType": 0, "presence_raw": raw}]}
            state = du.apply_detected_joining(absent, state, now=1300)
            du.apply_detected_joining(data, state, now=1600)
            self.assertEqual(data["target_game_players"][0]["detectedJoining"], expected)

    def test_game_change_resets_even_with_hidden_server(self):
        data = sample()
        state = du.apply_detected_joining(data, {}, now=1000)
        data["target_game_players"][0].update(universeId=888, gameId=None)
        du.apply_detected_joining(data, state, now=1300)
        self.assertEqual(data["target_game_players"][0]["detectedJoining"], 1300)

    def test_hidden_and_appearing_offline_text_is_preserved(self):
        for updates in ({"presenceType": 0, "isFollowing": True},
                        {"placeId": None, "universeId": None, "gameId": None}):
            data = sample()
            data["target_game_players"][0].update(updates)
            before = du._format_player_lines(data)[0]
            du.apply_detected_joining(data, {}, now=1000)
            after = du._format_player_lines(data)[0]
            self.assertEqual(after.replace(" - Detected Joining: <t:1000:R>", ""), before)

    def test_large_timestamped_embed_stays_within_discord_limits(self):
        data = sample()
        user = data["target_game_players"][0]
        data["target_game_players"] = [dict(user, userId=i) for i in range(1000)]
        du.apply_detected_joining(data, {}, now=1000)
        batches = du.build_message_batches(data)
        for batch in batches:
            self.assertLessEqual(sum(du._discord_len(e.get("title", "")) +
                                     du._discord_len(e["description"]) for e in batch), 6000)
            for embed in batch:
                self.assertLessEqual(du._discord_len(embed["description"]), 4096)


if __name__ == "__main__":
    unittest.main()
