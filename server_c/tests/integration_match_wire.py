"""Real C server + PostgreSQL, called inside integration_database's test schema."""
import json
import os
import signal
import socket
import subprocess
import tempfile
import time


def sql(statement):
    return subprocess.check_output(
        ["psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", statement],
        text=True,
    ).strip()


class Peer:
    def __init__(self, port, name, register=True):
        self.name = name
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=8)
        self.stream = self.sock.makefile("rwb")
        self.seq = 0
        self.pending = []
        self.trace = []
        if register:
            self.request("REGISTER", user=name, **{"pass": "secret1"})
        self.request("LOGIN", user=name, **{"pass": "secret1"})

    def read(self):
        raw = self.stream.readline()
        assert raw, "server closed connection unexpectedly"
        message = json.loads(raw)
        self.trace.append(message)
        return message

    def request(self, kind, code=None, **fields):
        self.seq += 1
        self.stream.write((json.dumps(dict(type=kind, id=self.seq, **fields)) + "\n").encode())
        self.stream.flush()
        while True:
            message = self.read()
            if message.get("id") == self.seq and message["type"] in ("OK", "ERR"):
                assert message["type"] == ("OK" if code is None else "ERR"), message
                if code is not None:
                    assert message["code"] == code, message
                return message
            if message["type"] != "STATUS_CHANGE":
                self.pending.append(message)

    def event(self, kind):
        for index, message in enumerate(self.pending):
            if message["type"] == kind:
                return self.pending.pop(index)
        while True:
            message = self.read()
            if message["type"] == kind:
                return message
            if message["type"] != "STATUS_CHANGE":
                self.pending.append(message)

    def close(self):
        self.stream.close()
        self.sock.close()


def room(red, yellow, turn_time=17):
    rid = red.request("CREATE_ROOM", turn_time=turn_time)["room_id"]
    yellow.request("JOIN_ROOM", room_id=rid)
    assert red.event("ROOM_JOINED")["user"] == yellow.name
    rs, ys = red.event("GAME_START"), yellow.event("GAME_START")
    assert rs["game_id"] == ys["game_id"] and rs["color"] == "RED" and ys["color"] == "YELLOW"
    assert rs["turn_time"] == ys["turn_time"] == turn_time
    return rs["game_id"]


def over(red, yellow, reason):
    re, ye = red.event("GAME_OVER"), yellow.event("GAME_OVER")
    assert re["reason"] == ye["reason"] == reason
    return re, ye


def cases(port):
    red, yellow = Peer(port, "match_red"), Peer(port, "match_yellow")
    try:
        game = room(red, yellow)
        yellow.request("MOVE", col="bad", code=201)
        red.request("MOVE", col=True, code=101)
        red.request("MOVE", col=7, code=202)
        sync = red.request("SYNC")
        assert sync["board"] == ["......."] * 6 and sync["turn"] == "RED"
        for n, col in enumerate([0, 1, 0, 1, 0, 1, 0]):
            player, opponent = (red, yellow) if n % 2 == 0 else (yellow, red)
            player.request("MOVE", col=col)
            assert opponent.event("OPP_MOVE")["col"] == col
        re, ye = over(red, yellow, "CONNECT4")
        assert re["result"] == "WIN" and re["elo_delta"] == 16 and ye["elo_delta"] == -16
        assert re["game_id"] == game
        replay = red.request("GET_GAME", game_id=game)
        assert replay["moves"] == [0, 1, 0, 1, 0, 1, 0] and replay["winner"] == "RED"
        assert red.request("PROFILE")["wins"] == 1
        assert yellow.request("HISTORY", mode="PVP")["games"][0]["game_id"] == game

        red.request("REMATCH")
        yellow.event("REMATCH_OFFERED")
        red.request("REMATCH", code=400)
        yellow.request("REMATCH")
        rs, ys = red.event("GAME_START"), yellow.event("GAME_START")
        assert rs["color"] == "YELLOW" and ys["color"] == "RED" and rs["turn_time"] == 17
        assert not any(m["type"] == "REMATCH_DECLINED" for m in red.pending + yellow.pending)
        yellow.request("MOVE", col=3)
        red.event("OPP_MOVE")
        red.request("PAUSE_OFFER")
        yellow.event("PAUSE_OFFERED")
        yellow.request("PAUSE_ACCEPT")
        red.event("PAUSED"); yellow.event("PAUSED")
        red.request("MOVE", col="bad", code=400)
        red.request("RESUME")
        red.event("RESUMED"); yellow.event("RESUMED")
        red.request("DRAW_OFFER")
        yellow.event("DRAW_OFFERED")
        yellow.request("DRAW_ACCEPT")
        re, ye = over(red, yellow, "DRAW_AGREED")
        assert re["result"] == ye["result"] == "DRAW"

        # Actual SQL failure at creation must preserve the WAITING room.
        rid = red.request("CREATE_ROOM", turn_time=17)["room_id"]
        sql("CREATE FUNCTION fail_match_insert() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
            "RAISE EXCEPTION 'injected creation failure'; END $$; "
            "CREATE TRIGGER fail_match_insert BEFORE INSERT ON matches FOR EACH ROW EXECUTE FUNCTION fail_match_insert()")
        yellow.request("JOIN_ROOM", room_id=rid, code=500)
        rooms = red.request("LIST_ROOMS")["rooms"]
        assert any(r["room_id"] == rid and r["status"] == "WAITING" for r in rooms)
        sql("DROP TRIGGER fail_match_insert ON matches")
        yellow.request("JOIN_ROOM", room_id=rid)
        red.event("ROOM_JOINED")
        failed_game = red.event("GAME_START")["game_id"]
        yellow.event("GAME_START")
        red.request("MOVE", col=2); yellow.event("OPP_MOVE")
        before = sql("SELECT string_agg(username||':'||elo||':'||wins||':'||losses||':'||draws,',' ORDER BY username) "
                     "FROM users WHERE username IN ('match_red','match_yellow')")
        sql("CREATE FUNCTION fail_match_finish() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
            "RAISE EXCEPTION 'injected finish failure'; END $$; "
            "CREATE TRIGGER fail_match_finish BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION fail_match_finish()")
        red.request("RESIGN")
        re, ye = over(red, yellow, "RESIGN")
        assert re["elo_delta"] == ye["elo_delta"] == 0
        sql("DROP TRIGGER fail_match_finish ON users")
        after = sql("SELECT string_agg(username||':'||elo||':'||wins||':'||losses||':'||draws,',' ORDER BY username) "
                    "FROM users WHERE username IN ('match_red','match_yellow')")
        assert before == after
        assert sql(f"SELECT count(*) FROM match_moves WHERE match_id={failed_game}") == "0"
        red.request("GET_GAME", game_id=failed_game, code=404)
        assert all(g["game_id"] != failed_game for g in red.request("HISTORY")["games"])

        # Both return to IDLE even after failed persistence and can start another match.
        game = room(red, yellow, turn_time=5)
        re, ye = over(red, yellow, "TIMEOUT")
        assert re["result"] == "LOSS" and ye["result"] == "WIN"
        assert red.request("GET_GAME", game_id=game)["moves"] == []

        room(red, yellow)
        yellow.close()
        yellow = None
        assert red.event("GAME_OVER")["reason"] == "DISCONNECT"
        red.request("REMATCH", code=301)

        # Basic Bot integration; advanced AI remains issue #11.
        red.request("PLAY_BOT", difficulty="EASY", turn_time=17)
        assert red.event("GAME_START")["color"] == "RED"
        red.request("DRAW_OFFER", code=400)
        red.request("MOVE", col=0); red.event("OPP_MOVE")
        red.request("PAUSE_OFFER"); red.event("PAUSED")
        red.request("RESUME"); red.event("RESUMED")
        red.request("RESIGN")
        assert red.event("GAME_OVER")["elo_delta"] == 0
        red.request("REMATCH")
        assert red.event("GAME_START")["color"] == "YELLOW"
        red.event("OPP_MOVE")
        red.request("RESIGN"); red.event("GAME_OVER")
        assert len(red.request("HISTORY", mode="BOT")["games"]) == 2
        assert sql("SELECT elo FROM users WHERE username='BOT_EASY'") == "800"
    finally:
        red.close()
        if yellow is not None:
            yellow.close()


def main():
    assert os.environ.get("PGOPTIONS", "").startswith("-c search_path=connect4_test_"), "isolated schema required"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryFile(mode="w+") as log:
        process = subprocess.Popen(["./connect4_server", str(port)], stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("C server did not start")
                    time.sleep(0.05)
            cases(port)
        except BaseException:
            log.seek(0)
            print(log.read())
            raise
        finally:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
    print("match TCP/PostgreSQL: PASS (PvP, replay, rematch, controls, timeout, disconnect, DB faults, Bot)")


if __name__ == "__main__":
    main()
