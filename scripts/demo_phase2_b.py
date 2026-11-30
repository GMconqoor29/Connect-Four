"""Repeatable Phase 2 demonstration. Ubuntu / WSL; no Python dependencies."""
import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/report2/part_b/evidence'
OUT.mkdir(parents=True, exist_ok=True)
transcript = []

def say(value):
    print(value, flush=True)
    transcript.append(str(value))

def run(args, cwd=ROOT):
    result = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    say(result.stdout.rstrip())
    if result.returncode:
        raise RuntimeError(f'Command failed: {args}')
    return result.stdout

def main():
    say('CONNECT FOUR / PHASE 2 / B - NGUYEN DUC HOANG')
    say(datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).isoformat(timespec='seconds'))
    say('\n1. HEADER CONTRACTS, UNIT TESTS, SERVER BUILD')
    run(['make', 'check-protocol', 'test', 'all'], ROOT / 'server_c')
    say('\n2. REAL POSTGRESQL: TABLES + BOT SEEDS')
    env = os.environ.copy()
    env.update(PGHOST='/var/run/postgresql', PGDATABASE='connect_four', PGUSER=os.environ.get('USER','ndhoang2005'))
    env.pop('PGPASSWORD', None)
    queries = [r'\dt', 'SELECT id, username, elo, is_bot FROM users ORDER BY id;',
               'SELECT version();',
               "BEGIN; INSERT INTO users(username) VALUES ('phase2_demo_red'), ('phase2_demo_yel'); "
               "INSERT INTO matches(red_id,yellow_id) SELECT r.id,y.id FROM users r, users y "
               "WHERE r.username='phase2_demo_red' AND y.username='phase2_demo_yel'; "
               "INSERT INTO match_moves(match_id,move_no,col) SELECT id,1,3 FROM matches "
               "WHERE red_id=(SELECT id FROM users WHERE username='phase2_demo_red'); "
               "SELECT m.id AS demo_game_id, r.username AS red, y.username AS yellow, mm.move_no, mm.col "
               "FROM matches m JOIN users r ON r.id=m.red_id JOIN users y ON y.id=m.yellow_id "
               "JOIN match_moves mm ON mm.match_id=m.id WHERE r.username='phase2_demo_red'; ROLLBACK;"]
    db_output = []
    for query in queries:
        result = subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-P','pager=off','-c',query],
                                env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        say(result.stdout.rstrip())
        db_output.append(result.stdout)
        if result.returncode: raise RuntimeError('PostgreSQL query failed')
    (OUT / 'postgresql.txt').write_text('\n'.join(db_output), encoding='utf-8')
    say('Demo inserts rolled back; seeded Bot accounts remain.')
    say('\n3. C ENGINE + ELO (real implementation)')
    run(['gcc','-Wall','-Wextra','-std=c11','-I.','demos/demo_phase2_b.c',
         'game_engine.c','elo.c','-lm','-o','build/demo_phase2_b'], ROOT / 'server_c')
    run(['./build/demo_phase2_b'], ROOT / 'server_c')
    say('\n4. TCP / NDJSON PING (existing A server)')
    say('Scope: network prototype only; database/auth and match handlers in lobby.c are stubs.')
    # Ask the OS for a free loopback port; retry connection until startup completes.
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen([str(ROOT / 'server_c/connect4_server'),str(port)], cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for attempt in range(100):
            try:
                conn = socket.create_connection(('127.0.0.1',port), timeout=1)
                break
            except OSError:
                if proc.poll() is not None: raise RuntimeError('Server exited before listening')
                time.sleep(.05)
        else: raise RuntimeError('Server startup timed out')
        with conn:
            request = {'type':'PING','id':1}
            conn.sendall((json.dumps(request)+'\n').encode())
            reply = conn.makefile('rb').readline().decode().strip()
            say('SEND ' + json.dumps(request))
            say('RECV ' + reply)
            obj = json.loads(reply)
            assert obj['type'] == 'OK' and obj['id'] == 1 and obj['cmd'] == 'PING'
    finally:
        proc.terminate()
        proc.wait(timeout=5)
    say('\nALL PHASE 2 DEMO CHECKS PASSED')
    say('Not yet implemented: real database.c integration, match.c, ai_bot.c, full GUI gameplay.')

if __name__ == '__main__':
    try:
        main()
    finally:
        (OUT / 'demo_transcript.txt').write_text('\n'.join(transcript)+'\n', encoding='utf-8')
