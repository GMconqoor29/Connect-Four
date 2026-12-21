"""Client-only integration checks with controlled protocol replies and events."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client_python"))
from main import ConnectFourApp
from protocol_const import CMD_CANCEL_MATCH, CMD_FIND_MATCH, CMD_PAUSE_OFFER, CMD_RESUME


class Issue12GuiTests(unittest.TestCase):
    def setUp(self):
        self.app = ConnectFourApp()
        self.app.on_login_success("alice", 1200, "127.0.0.1", 5000)
        self.sent = []
        self.connected_patch = patch.object(self.app.client, "_connected")
        self.send_patch = patch.object(self.app.client, "send_command", side_effect=self._send)
        self.connected = self.connected_patch.start()
        self.connected.is_set.return_value = True
        self.send_patch.start()

    def tearDown(self):
        self.send_patch.stop()
        self.connected_patch.stop()
        self.app._on_close()

    def _send(self, command, payload=None, on_ok=None, on_err=None):
        self.sent.append((command, on_ok, on_err))
        return len(self.sent)

    def test_matchmaking_cancel_and_late_callback(self):
        lobby = self.app.frames["lobby"]
        lobby._send_find_match()
        lobby._send_find_match()
        self.assertEqual([s[0] for s in self.sent], [CMD_FIND_MATCH])
        self.assertFalse(lobby._can_start_lobby_action())
        self.sent[0][1]({"type": "OK"})
        self.assertEqual(lobby._match_search_state, "searching")
        lobby._send_cancel_match()
        self.assertEqual(self.sent[1][0], CMD_CANCEL_MATCH)
        self.sent[1][1]({"type": "OK"})
        self.assertTrue(lobby._can_start_lobby_action())
        lobby._send_find_match()
        stale_callback = self.sent[2][1]
        self.app.on_game_start({"type": "GAME_START", "game_id": 7, "opponent": "bob", "color": "RED", "first": True, "turn_time": 30})
        stale_callback({"type": "OK"})
        self.assertEqual(lobby._match_search_state, "idle")
        self.assertEqual(self.app._active_frame_name, "board")

    def test_search_blocks_lobby_commands_even_after_refresh(self):
        lobby = self.app.frames["lobby"]
        lobby._send_find_match()
        self.sent[0][1]({"type": "OK"})
        lobby._on_list_players_ok({"players": [{"user": "alice", "elo": 1200, "status": "IDLE"}, {"user": "bob", "elo": 1200, "status": "IDLE"}]})
        lobby._send_play_bot("EASY", 30)
        lobby._send_create_room(30)
        lobby._send_join_room(1)
        lobby._send_challenge("bob", 30)
        lobby._send_accept_challenge("bob")
        self.assertEqual([s[0] for s in self.sent], [CMD_FIND_MATCH])
        lobby._send_cancel_match()
        self.sent[-1][2]({"type": "ERR", "code": 400, "reason": "invalid_state"})
        self.assertEqual(lobby._match_search_state, "searching")

    def test_pause_freezes_clock_and_resume_preserves_time(self):
        self.app.on_game_start({"type": "GAME_START", "game_id": 8, "opponent": "bob", "color": "RED", "first": True, "turn_time": 30})
        board = self.app.frames["board"]
        board.request_pause_offer()
        self.assertEqual(self.sent[-1][0], CMD_PAUSE_OFFER)
        self.sent[-1][1]({"type": "OK"})
        board.on_server_event({"type": "PAUSED"})
        self.assertTrue(board._is_paused)
        self.assertFalse(board.submit_move(3))
        remaining = board._turn_clock.remaining_seconds()
        board.request_resume()
        self.assertEqual(self.sent[-1][0], CMD_RESUME)
        board.on_server_event({"type": "RESUMED"})
        self.assertFalse(board._is_paused)
        self.assertLessEqual(board._turn_clock.remaining_seconds(), remaining)
        self.assertGreater(board._turn_clock.remaining_seconds(), 0)

    def test_pause_offer_decline_and_game_over_cleanup(self):
        self.app.on_game_start({"type": "GAME_START", "game_id": 9, "opponent": "bob", "color": "RED", "first": True, "turn_time": 0})
        board = self.app.frames["board"]
        board.on_server_event({"type": "PAUSE_OFFERED"})
        self.assertIsNotNone(board._pause_dialog)
        board._reply_pause("PAUSE_DECLINE")
        self.sent[-1][1]({"type": "OK"})
        self.assertIsNone(board._pause_dialog)
        board.on_server_event({"type": "PAUSED"})
        self.assertIsNone(board._turn_clock.remaining_seconds())
        board.cleanup()
        self.assertFalse(board._is_paused)
        self.assertIsNone(board._pause_overlay_after)


if __name__ == "__main__":
    unittest.main()
