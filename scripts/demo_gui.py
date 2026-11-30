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

def client(user, port):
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
    app.after(300,connect_fixture)
    app.mainloop()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client',choices=['hieu','hao'])
    parser.add_argument('--port',type=int)
    args=parser.parse_args()
    prepare_tk()
    if args.client:
        client(args.client,args.port)
        return
    from mock_server import MockServer
    with MockServer(('127.0.0.1',0)) as server:
        port=server.server_address[1]
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        print(f'DEMO MOCK SERVER: 127.0.0.1:{port}',flush=True)
        print('Seeded test users: hieu / hao. Close both windows to stop.',flush=True)
        processes=[subprocess.Popen([sys.executable,__file__,'--client',u,'--port',str(port)],cwd=ROOT) for u in ['hieu','hao']]
        try:
            while any(p.poll() is None for p in processes):time.sleep(.25)
        finally:
            for p in processes:
                if p.poll() is None:p.terminate()
            for p in processes:p.wait(timeout=5)
            server.shutdown()

if __name__=='__main__':main()
