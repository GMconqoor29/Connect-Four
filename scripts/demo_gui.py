"""Launch two real GUI clients against an isolated, local Python mock server.

Uses the upstream mock's seeded test users; never connects to an external server.
Close both client windows to stop the temporary mock server.
"""
from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'client_python'))

def prepare_tk():
    # Tcl's native file reader cannot reliably use this packaged WindowsApps path.
    # Keep a project-local copy inside the ignored virtual environment.
    for name,env in [('tcl8.6','TCL_LIBRARY'),('tk8.6','TK_LIBRARY')]:
        source=Path(sys.base_prefix)/'tcl'/name
        target=Path(sys.prefix)/'tcl'/name
        if source.is_dir() and not target.is_dir():shutil.copytree(source,target)
        if target.is_dir():os.environ[env]=str(target)

def client(user, port, manual=False):
    from main import ConnectFourApp
    app = ConnectFourApp()
    app.title(f'Connect Four - DEMO MOCK - {user}')
    app.geometry('900x650+10+30' if user == 'hieu' else '900x650+930+30')
    def connect_fixture():
        try:
            app.client.connect('127.0.0.1',port)
            app.client.send_command('LOGIN', {'user':user,'pass':'123456'},
                on_ok=lambda msg:app.on_login_success(user,msg.get('elo',1200),'127.0.0.1',port),
                on_err=lambda msg:print('Mock login failed:',msg,flush=True))
        except Exception as exc:
            print('Demo connection failed:',exc,flush=True)
    if manual:
        auth = app.frames['auth']
        auth.host_entry.delete(0,'end'); auth.host_entry.insert(0,'127.0.0.1')
        auth.port_entry.delete(0,'end'); auth.port_entry.insert(0,str(port))
    else:
        app.after(300,connect_fixture)
    app.mainloop()

def make_tracing_handler(show_ping: bool):
    from mock_server import MockHandler
    import json

    log_lock = threading.Lock()

    def _is_ping_payload(obj) -> bool:
        if not isinstance(obj, dict):
            return False
        return obj.get('type') == 'PING' or (obj.get('type') == 'OK' and obj.get('cmd') == 'PING')

    class TracingMockHandler(MockHandler):
        def _label(self) -> str:
            if self.username:
                return f'{self.username:<6}'
            peer = self.client_address[1] if self.client_address else 0
            return f':{peer:<5}'

        def _process_line(self, raw_line: bytes) -> bool:
            text = raw_line.decode('utf-8', errors='replace')
            skip = False
            if not show_ping:
                try:
                    skip = _is_ping_payload(json.loads(text))
                except Exception:
                    skip = False
            if not skip:
                ts = time.strftime('%H:%M:%S')
                with log_lock:
                    print(f'[{ts}] [C->S {self._label()}] {text}', flush=True)
            return super()._process_line(raw_line)

        def _send_json(self, obj: dict) -> None:
            if show_ping or not _is_ping_payload(obj):
                ts = time.strftime('%H:%M:%S')
                line = json.dumps(obj, separators=(',', ':'), ensure_ascii=False)
                with log_lock:
                    print(f'[{ts}] [S->C {self._label()}] {line}', flush=True)
            super()._send_json(obj)

    return TracingMockHandler

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',choices=['hieu','hao'])
    parser.add_argument('--port',type=int)
    parser.add_argument('--manual',action='store_true',help='Do not auto-login; type credentials yourself (hieu/hao, pass 123456)')
    parser.add_argument('--trace',action='store_true',help='Print live NDJSON protocol traffic to terminal')
    parser.add_argument('--show-ping',action='store_true',help='Include PING/OK(PING) heartbeats in --trace output')
    args=parser.parse_args()
    prepare_tk()
    if args.client:
        client(args.client,args.port,args.manual)
        return
    from mock_server import MockServer, MockHandler
    handler_cls = make_tracing_handler(args.show_ping) if args.trace else MockHandler
    with MockServer(('127.0.0.1',0), RequestHandlerClass=handler_cls) as server:
        port=server.server_address[1]
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        print(f'DEMO MOCK SERVER: 127.0.0.1:{port}',flush=True)
        if args.trace:
            ping_note = 'including PING' if args.show_ping else 'PING hidden; pass --show-ping to include'
            print(f'NDJSON TRACE ENABLED ({ping_note})',flush=True)
        print('Seeded test users: hieu / hao. Close both windows to stop.',flush=True)
        extra=['--manual'] if args.manual else []
        if args.manual:print('MANUAL LOGIN: users hieu / hao, password 123456; host/port are prefilled.',flush=True)
        processes=[subprocess.Popen([sys.executable,__file__,'--client',u,'--port',str(port)]+extra,cwd=ROOT) for u in ['hieu','hao']]
        try:
            while any(p.poll() is None for p in processes):time.sleep(.25)
        finally:
            for p in processes:
                if p.poll() is None:p.terminate()
            for p in processes:p.wait(timeout=5)
            server.shutdown()

if __name__=='__main__':main()
