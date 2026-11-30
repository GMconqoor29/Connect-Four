r"""Regression tests for GitHub issue #5 using real Tk widgets and TCP.

Run: .venv\Scripts\python.exe tests_integration\test_github_issue_5.py
Uses an isolated in-memory mock server, never the C/PostgreSQL server.
CONNECT4_TEST_CLIENT_DIR may point to a historical client snapshot.
"""
from pathlib import Path
import json
import os
import queue
import sys
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.demo_gui import prepare_tk
prepare_tk()
SOURCE = Path(os.environ.get('CONNECT4_TEST_CLIENT_DIR', ROOT / 'client_python')).resolve()
sys.path.insert(0, str(SOURCE))
from main import ConnectFourApp
from mock_server import MockServer, MockState
from network_client import NetworkClient


class Issue5Regression(unittest.TestCase):
    """Real event delivery through NetworkClient and the application's Tk poll loop."""

    def setUp(self):
        self.errors = []
        self.received = []
        self.peer_events = []
        self.patchers = [patch('tkinter.messagebox.showerror', side_effect=lambda *a,**k:self.errors.append(a)),
                         patch('tkinter.messagebox.showwarning', side_effect=lambda *a,**k:self.errors.append(a))]
        for p in self.patchers:p.start()
        self.addCleanup(lambda:[p.stop() for p in self.patchers])
        self.state = MockState(idle_timeout=None)
        self.server = MockServer(('127.0.0.1', 0), state=self.state)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.app = ConnectFourApp()
        self.app.withdraw()
        self.app.report_callback_exception = lambda *args:self.errors.append(repr(args))
        self.addCleanup(self.close_app)
        self.board = self.app.frames['board']
        self.lobby = self.app.frames['lobby']
        self.replay = self.app.frames['replay']
        self.peer = NetworkClient(ping_interval=1)
        self.addCleanup(self.peer.close)
        port = self.server.server_address[1]
        self.peer.connect('127.0.0.1',port)
        self.app.client.connect('127.0.0.1',port)
        original_dispatch = self.app.client.dispatch
        def record(message, **kwargs):
            self.received.append(dict(message))
            return original_dispatch(message, **kwargs)
        self.app.client.dispatch = record
        self.peer_command('LOGIN', {'user':'hao','pass':'123456'})
        self.app.client.send_command('LOGIN', {'user':'hieu','pass':'123456'},
            on_ok=lambda m:self.app.on_login_success('hieu',m['elo'],'127.0.0.1',port))
        self.wait(lambda:self.app._active_frame_name=='lobby','P1 login')
        self.app_command('CHALLENGE', {'user':'hao','turn_time':0})
        self.peer_command('ACCEPT', {'user':'hieu'})
        self.wait(lambda:self.app._active_frame_name=='board' and self.board.game_id>0,'initial GAME_START')
        self.old_game_id = self.board.game_id
        self.assertTrue(self.board.submit_move(3))
        self.wait(lambda:not self.board._move_in_flight,'first move reply')
        self.peer_command('RESIGN')
        self.wait(lambda:self.board.game_over and self.board._game_over_dialog is not None,'GAME_OVER')
        self.assertFalse(self.errors, self.errors)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def close_app(self):
        # Cancel library-level delayed callbacks too, before destroying this test root.
        # They otherwise fire against an already destroyed root in the next test.
        self.app._cleanup_all_frames()
        for timer in self.app.tk.call('after','info'):
            self.app.after_cancel(timer)
        self.app._on_close()

    def pump(self):
        self.app.update()
        while True:
            try:m = self.peer.recv_queue.get_nowait()
            except queue.Empty:break
            if not self.peer.dispatch(m, default_on_err=lambda e:self.errors.append(e)):
                self.peer_events.append(m)

    def wait(self, predicate, label, timeout=3):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.pump()
            if predicate():return
            time.sleep(.005)
        self.fail(f'Timed out: {label}; errors={self.errors}; received={self.received[-5:]}')

    def command(self, client, cmd, payload=None):
        replies=[]
        client.send_command(cmd,payload,on_ok=replies.append,on_err=replies.append)
        self.wait(lambda:bool(replies),cmd)
        self.assertEqual(replies[0]['type'],'OK',replies[0])
        return replies[0]

    def app_command(self, cmd, payload=None):return self.command(self.app.client,cmd,payload)
    def peer_command(self, cmd, payload=None):return self.command(self.peer,cmd,payload)

    def open_replay(self, return_to='board'):
        if return_to=='board':self.board.request_replay()
        else:
            self.app.return_to_lobby()
            self.app.open_replay(self.old_game_id,return_to='lobby')
        self.wait(lambda:self.app._active_frame_name=='replay','ReplayFrame opened')
        self.assertEqual(self.replay.moves,[3])

    def receive_rematch(self):
        self.peer_command('REMATCH')
        self.wait(lambda:self.board._rematch_offered_by_opp,'REMATCH_OFFERED routed')

    def assert_new_game(self):
        self.wait(lambda:self.app._active_frame_name=='board' and self.board.game_id!=self.old_game_id,'new GAME_START routed')
        self.assertFalse(self.board.game_over)
        self.assertEqual(self.board.my_color,'YELLOW')
        self.assertEqual(self.lobby._local_status,'IN_GAME')
        self.assertFalse(self.lobby._incoming_dialogs)
        self.assertFalse(self.replay._playing)
        self.assertIsNone(self.replay._play_after_id)
        self.assertFalse(self.errors,self.errors)

    def test_01_rematch_during_replay_survives_return_to_board(self):
        """Replay receives offer; returning to board retains an enabled Accept button."""
        self.open_replay()
        self.receive_rematch()
        self.assertIsNotNone(getattr(self.board,'_rematch_dialog',None))
        self.assertTrue(self.board._rematch_dialog.winfo_exists())
        self.app.close_replay('board')
        self.assertTrue(self.board._rematch_offered_by_opp)
        self.assertEqual(self.board.rematch_btn.cget('text'),'Chấp nhận đấu lại')
        self.assertEqual(self.board.rematch_btn.cget('state'),'normal')

    def test_02_accept_rematch_popup_while_replay(self):
        """Accepting the popup starts a new color-swapped game and stops replay autoplay."""
        self.open_replay()
        self.replay.toggle_play()
        self.receive_rematch()
        self.assertIsNotNone(getattr(self.board,'_rematch_dialog',None))
        self.board._rematch_dialog.accept_btn.invoke()
        self.assert_new_game()
        self.assertIsNone(self.board._rematch_dialog)

    def test_03_decline_rematch_popup_while_replay(self):
        """Decline sends REMATCH_DECLINE, removes popup and prevents a ghost rematch."""
        self.open_replay()
        self.receive_rematch()
        self.assertIsNotNone(getattr(self.board,'_rematch_dialog',None))
        self.board._rematch_dialog.decline_btn.invoke()
        self.wait(lambda:self.board._rematch_unavailable,'decline completion')
        self.wait(lambda:any(m['type']=='REMATCH_DECLINED' for m in self.peer_events),'peer notified')
        self.assertEqual(self.app._active_frame_name,'replay')
        self.assertIsNone(self.board._rematch_dialog)
        self.assertEqual(self.board.rematch_btn.cget('state'),'disabled')
        with self.state.lock:self.assertNotIn('hieu',self.state.rematch_states)

    def test_04_outgoing_rematch_then_replay_receives_game_start(self):
        """P1 offers first, opens replay, P2 accepts: P1 must not remain stuck in replay."""
        self.board.request_rematch()
        self.wait(lambda:self.board._rematch_offered_by_me,'outgoing rematch acknowledged')
        self.open_replay()
        self.replay.toggle_play()
        self.peer_command('REMATCH')
        self.assert_new_game()

    def test_05_outgoing_rematch_declined_while_replay(self):
        """REMATCH_DECLINED reaches the background board and disables its waiting button."""
        self.board.request_rematch()
        self.wait(lambda:self.board._rematch_offered_by_me,'offer acknowledged')
        self.open_replay()
        self.peer_command('REMATCH_DECLINE')
        self.wait(lambda:self.board._rematch_unavailable,'decline routed during replay')
        self.app.close_replay('board')
        self.assertFalse(self.board._rematch_offered_by_me)
        self.assertEqual(self.board.rematch_btn.cget('state'),'disabled')

    def test_06_rematch_after_gameover_dialog_closed(self):
        """Watching the finished board still receives a separate accept/decline popup."""
        self.board._game_over_dialog.close_safely()
        self.receive_rematch()
        self.assertIsNotNone(getattr(self.board,'_rematch_dialog',None))
        self.assertEqual(self.board._rematch_dialog.title(),'Lời mời đấu lại')

    def test_07_existing_gameover_dialog_updated_without_extra_popup(self):
        """The original game-over dialog continues to show an incoming rematch correctly."""
        original = self.board._game_over_dialog
        self.receive_rematch()
        self.assertIs(self.board._game_over_dialog,original)
        self.assertEqual(original.rematch_btn.cget('text'),'Chấp nhận đấu lại')
        self.assertIsNone(getattr(self.board,'_rematch_dialog',None))

    def test_08_new_challenge_while_replay_can_be_accepted(self):
        """Fresh CHALLENGED while replay opens an actual challenge widget; Accept starts game."""
        self.open_replay()
        self.peer_command('CHALLENGE',{'user':'hieu','turn_time':0})
        self.wait(lambda:'hao' in self.lobby._incoming_dialogs,'CHALLENGED routed during replay')
        self.lobby._incoming_dialogs['hao']._handle_accept()
        self.assert_new_game()

    def test_09_new_challenge_while_finished_board_can_be_declined(self):
        """Fresh challenge reaches the finished board screen and Decline notifies P2."""
        self.board._game_over_dialog.close_safely()
        self.peer_command('CHALLENGE',{'user':'hieu','turn_time':0})
        self.wait(lambda:'hao' in self.lobby._incoming_dialogs,'CHALLENGED routed on finished board')
        self.lobby._incoming_dialogs['hao']._handle_decline()
        self.wait(lambda:'hao' not in self.lobby._incoming_dialogs,'challenge popup removed')
        self.wait(lambda:any(m['type']=='CHALLENGE_DECLINED' for m in self.peer_events),'peer receives decline')

    def test_10_challenge_expiry_while_replay_closes_popup(self):
        """Server-side challenge expiry is routed during replay and clears the popup."""
        self.open_replay()
        self.peer_command('CHALLENGE',{'user':'hieu','turn_time':0})
        self.wait(lambda:'hao' in self.lobby._incoming_dialogs,'challenge visible')
        with self.state.lock:
            self.state.challenge_timeout=.1
        self.wait(lambda:'hao' not in self.lobby._incoming_dialogs,'CHALLENGE_EXPIRED routed')
        self.assertTrue(any(m.get('type')=='CHALLENGE_EXPIRED' for m in self.received))

    def test_11_status_change_and_rematch_cancel_while_replay(self):
        """P1 waiting for rematch is notified when P2 enters a room, even during replay."""
        self.board.request_rematch()
        self.wait(lambda:self.board._rematch_offered_by_me,'outgoing rematch acknowledged')
        self.open_replay()
        self.peer_command('CREATE_ROOM',{'turn_time':0})
        self.wait(lambda:self.lobby.players_data.get('hao',{}).get('status')=='IN_ROOM','STATUS_CHANGE during replay')
        self.wait(lambda:self.board._rematch_unavailable,'rematch cancellation routed')
        self.assertIsNone(getattr(self.board,'_rematch_dialog',None))

    def test_12_history_replay_routes_new_challenge_and_game_start(self):
        """Replay opened from history also handles a fresh challenge and its GAME_START."""
        self.open_replay(return_to='lobby')
        self.peer_command('CHALLENGE',{'user':'hieu','turn_time':0})
        self.wait(lambda:'hao' in self.lobby._incoming_dialogs,'challenge during history replay')
        self.lobby._incoming_dialogs['hao']._handle_accept()
        self.assert_new_game()

    def test_13_offer_sender_leaves_idle_invalidates_both_rematch_states(self):
        """Additional protocol edge #17: P2 withdrawing its offer must invalidate both sides."""
        self.open_replay()
        self.receive_rematch()
        self.peer_command('CREATE_ROOM',{'turn_time':0})
        self.wait(lambda:self.lobby.players_data.get('hao',{}).get('status')=='IN_ROOM','P2 entered room')
        with self.state.lock:
            self.assertNotIn('hao',self.state.rematch_states)
            self.assertNotIn('hieu',self.state.rematch_states,
                'Mock server retains P1 rematch_available after the offer sender P2 leaves IDLE')


if __name__ == '__main__':
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Issue5Regression)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    report={
        'issue':'https://github.com/GMconqoor29/Connect-Four/issues/5',
        'client_source':str(SOURCE),
        'tests_run':result.testsRun,
        'failures':[{'test':str(t),'detail':detail} for t,detail in result.failures],
        'errors':[{'test':str(t),'detail':detail} for t,detail in result.errors],
        'passed':result.wasSuccessful(),
        'scope':'Real Tk widgets and mock-server TCP; no visual screenshot assertions; no C/DB integration.',
    }
    out=ROOT/'build/issue-audit'
    out.mkdir(parents=True,exist_ok=True)
    name='issue-5-current.json' if SOURCE==ROOT/'client_python' else 'issue-5-baseline.json'
    (out/name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    sys.exit(0 if result.wasSuccessful() else 1)
