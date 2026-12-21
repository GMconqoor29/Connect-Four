"""Regression checks for PR #17 review comments and PR #16 integration."""

import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client_python"))

from gui_board import BoardFrame
from mock_server import MockMatch, MockRematchState, MockState, _compute_bot_elo_delta
from protocol_const import BOT_ELOS, COLOR_RED, COLOR_YELLOW, RESULT_DRAW, RESULT_LOSS, RESULT_WIN, STATUS_IDLE, STATUS_IN_GAME


class BotEloTests(unittest.TestCase):
    def test_bot_score_matches_c_reference(self):
        expected = {
            "BOT_EASY": (3, 0, 0),
            "BOT_MEDIUM": (16, 0, 0),
            "BOT_HARD": (29, 13, 0),
        }
        for bot, (win, draw, loss) in expected.items():
            self.assertEqual(_compute_bot_elo_delta(1200, BOT_ELOS[bot], RESULT_WIN), win)
            self.assertEqual(_compute_bot_elo_delta(1200, BOT_ELOS[bot], RESULT_DRAW), draw)
            self.assertEqual(_compute_bot_elo_delta(1200, BOT_ELOS[bot], RESULT_LOSS), loss)

    def test_finish_updates_user_game_over_and_history_both_colors(self):
        for human_is_red, result_color, expected_delta in ((True, COLOR_RED, 29), (False, None, 13)):
            state = MockState()
            state.active_sessions["hieu"] = STATUS_IN_GAME
            state.handlers["hieu"] = Mock()
            red, yellow = ("hieu", "BOT_HARD") if human_is_red else ("BOT_HARD", "hieu")
            match = MockMatch(1, red, yellow, None, 30, is_bot_match=True)
            state.matches[1] = match
            state.user_match["hieu"] = 1
            events = state.finish_match_locked(match, result_color, "CONNECT4")
            game_over = next(message for _, message in events if message["type"] == "GAME_OVER")
            self.assertEqual(game_over["elo_delta"], expected_delta)
            self.assertEqual(game_over["new_elo"], 1200 + expected_delta)
            self.assertEqual(state.users["hieu"].elo, 1200 + expected_delta)
            self.assertEqual(state.users["BOT_HARD"].elo, 1600)
            history = state.finished_games[1]
            self.assertEqual(history.red_elo_delta if human_is_red else history.yellow_elo_delta, expected_delta)
            self.assertEqual(state.finish_match_locked(match, result_color, "CONNECT4"), [])
            self.assertEqual(state.users["hieu"].elo, 1200 + expected_delta)


class RematchMergeTests(unittest.TestCase):
    def test_new_match_clears_offline_marker_for_human_only(self):
        state = MockState()
        state.active_sessions["hieu"] = STATUS_IDLE
        state.rematch_offline_peers["hieu"] = "hao"
        state.create_match_locked("hieu", "BOT_EASY", 30, is_bot_match=True)
        self.assertNotIn("hieu", state.rematch_offline_peers)
        self.assertNotIn("BOT_EASY", state.active_sessions)

    def test_invalidate_rematch_clears_both_and_tracks_offline(self):
        state = MockState()
        state.active_sessions["hieu"] = STATUS_IDLE
        state.active_sessions["hao"] = STATUS_IDLE
        state.rematch_states["hieu"] = MockRematchState("hao", COLOR_RED, 30)
        state.rematch_states["hao"] = MockRematchState("hieu", COLOR_YELLOW, 30)
        state.active_sessions.pop("hieu")
        state.invalidate_rematch_locked("hieu")
        self.assertFalse(state.rematch_states)
        self.assertEqual(state.rematch_offline_peers["hao"], "hieu")


class PauseDialogTests(unittest.TestCase):
    def test_close_is_idempotent_even_if_tk_has_destroyed_dialog(self):
        board = object.__new__(BoardFrame)
        dialog = Mock()
        dialog.winfo_exists.return_value = 0
        board._pause_dialog = dialog
        BoardFrame._close_pause_dialog(board)
        BoardFrame._close_pause_dialog(board)
        dialog.destroy.assert_not_called()
        self.assertIsNone(board._pause_dialog)

    def test_close_swallows_tcl_error(self):
        board = object.__new__(BoardFrame)
        dialog = Mock()
        dialog.winfo_exists.side_effect = tk.TclError("gone")
        board._pause_dialog = dialog
        BoardFrame._close_pause_dialog(board)
        self.assertIsNone(board._pause_dialog)


if __name__ == "__main__":
    unittest.main()
