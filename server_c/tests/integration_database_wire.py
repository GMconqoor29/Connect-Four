"""Called by integration_database inside its temporary PostgreSQL schema."""
import json
import os
import signal
import socket
import subprocess
import tempfile
import time


def run_session(port, register):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
        stream = sock.makefile("rwb")

        def send(kind, **fields):
            send.seq += 1
            stream.write((json.dumps(dict(type=kind, id=send.seq, **fields)) + "\n").encode())
            stream.flush()
            while True:
                reply = json.loads(stream.readline())
                if reply.get("id") == send.seq and reply["type"] in ("OK", "ERR"):
                    return reply

        send.seq = 0
        assert send("PING")["type"] == "OK"
        if register:
            assert send("REGISTER", user="wire_user", **{"pass": "secret1"})["type"] == "OK"
            assert send("REGISTER", user="wire_user", **{"pass": "secret1"})["code"] == 103
        assert send("LOGIN", user="BOT_HARD", **{"pass": "secret1"})["code"] == 102
        assert send("LOGIN", user="wire_user", **{"pass": "secret1"})["type"] == "OK"
        assert send("PROFILE")["type"] == "OK"
        assert send("HISTORY", mode="PVP")["type"] == "OK"
        assert send("GET_GAME", game_id=2147483647)["code"] == 404
        if register:
            assert send("CHANGEPASS", old="wrongpw", new="newpass")["code"] == 106
            assert send("CHANGEPASS", old="secret1", new="newpass")["type"] == "OK"
            assert send("CHANGEPASS", old="newpass", new="secret1")["type"] == "OK"
        assert send("LOGOUT")["type"] == "OK"
        stream.close()


def main():
    # Two server lifetimes verify storage survives a process restart.
    for register in (True, False):
        with tempfile.TemporaryFile(mode="w+") as log:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            process = subprocess.Popen(
                ["./connect4_server", str(port)], stdout=log, stderr=log,
                env=dict(os.environ),
            )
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
                run_session(port, register)
            except BaseException:
                log.seek(0)
                print(log.read())
                raise
            finally:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    print("database TCP: PASS (REGISTER/LOGIN/PROFILE/CHANGEPASS/HISTORY/GET_GAME, server restart)")


if __name__ == "__main__":
    main()
