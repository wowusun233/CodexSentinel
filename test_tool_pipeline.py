"""Opt-in V2 tool diagnostics through a real read-only CLI, never a paid model.

Run with --run-local-cli on Windows. The loopback server learns the generated
proofs only when the CLI returns output from its read-only PowerShell command.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading


class ToolFixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        from test_cli_local import _read_ticket, _stream
        n=int(self.headers.get('Content-Length',0))
        if self.path!='/v1/responses' or self.headers.get('Authorization') or not 0<n<2_000_000:
            return self.send_error(403)
        req=json.loads(self.rfile.read(n))
        supplied=[e.get('output') for e in req['input'] if e.get('type')=='function_call_output']
        self.server.n+=1
        if self.server.n>7 or req['model']!='gpt-5.4':
            return self.send_error(409)
        if self.server.case=='project':
            if supplied:
                self.server.rules_ok='Deduct free only when v >= tier' in json.dumps(supplied,ensure_ascii=False)
                body=_stream('{}',self.server.n)
            else:
                body=_read_ticket(req,self.server.n,'Get-Content -Raw -Path .\\*.txt, .\\*.json, .\\*.py')
        elif self.server.case=='not_called':
            proof=['','']
        elif supplied:
            proof=re.findall(r'proof=([0-9a-f]{20})\b',json.dumps(supplied))
            if len(proof)!=2:
                return self.send_error(422)
            self.server.private.extend(proof)
            if self.server.case=='wrong':
                proof.reverse()
        else:
            proof=None
        if self.server.case!='project':
            body=(_read_ticket(req,self.server.n) if proof is None else
                  _stream(json.dumps({'proof':proof}),self.server.n))
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _child(exe):
    if os.environ.get('SENTINEL_TEST')!='tool-pipeline' or Path.cwd()!=Path(os.environ['USERPROFILE']):
        raise RuntimeError('Isolated profile required')
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import engine, ledger
    home=Path(os.environ['CODEX_HOME'])
    assert home.parent==Path.cwd() and not home.exists()
    home.mkdir()
    for key in ('APPDATA','LOCALAPPDATA'):
        Path(os.environ[key]).mkdir()
    with ThreadingHTTPServer(('127.0.0.1',0),ToolFixture) as server:
        base=f'http://127.0.0.1:{server.server_port}'
        for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','CHATGPT_BASE_URL'):
            os.environ[key]=base
        os.environ.update(OPENAI_BASE_URL=base+'/v1',OPENAI_API_BASE=base+'/v1',
                          CODEX_API_BASE_URL=base+'/v1',NO_PROXY='127.0.0.1')
        (home/'config.toml').write_text(f"""
model_provider="sentinelmock"
cli_auth_credentials_store="file"
check_for_update_on_startup=false
chatgpt_base_url="{base}"
[windows]
sandbox="unelevated"
[model_providers.sentinelmock]
name="Sentinel local tool fixture"
base_url="{base}/v1"
wire_api="responses"
supports_websockets=false
requires_openai_auth=false
request_max_retries=0
stream_max_retries=0
[analytics]
enabled=false
[feedback]
enabled=false
""",encoding='utf8')
        ctx=engine.context('gpt-5.4','low')
        assert ctx['provider']=='sentinelmock'
        server.n=0
        server.private=[]
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        cancel=threading.Event()
        timer=threading.Timer(55,cancel.set)
        timer.start()
        try:
            for case,score in [('correct',100),('wrong',0),('not_called',None)]:
                server.case=case
                r=engine.run('tools',ctx,None,exe,None,cancel,lambda _:None)
                assert not r.get('error'),r.get('error')
                assert r['actual_calls']==1 and r['details'][0]['score']==score
                assert r['calls'][0]['read_verified']==(case!='not_called')
                assert not any(secret in json.dumps(r) for secret in server.private)
                assert ledger.assess(r,[])=={100:'工具正常',0:'工具回答有误',None:'工具待核验'}[score]
                print('PASS',case,'score',score,'read_verified',r['calls'][0]['read_verified'])
            assert server.n==5 and len(set(server.private))==4
            import client, difficulty_items,random
            server.case='project'
            server.rules_ok=False
            prompt,files,_=difficulty_items.coding(5,random.Random(80))
            diag={}
            client.ask_cli(exe,ctx['model'],ctx['effort'],prompt,files,cancel,None,True,diag=diag)
            assert all(t.isascii() for t in files.values())
            assert server.rules_ok and diag['read_verified'],diag
            print('PASS project rules and all',len(files),'files read through Windows sandbox')
        finally:
            timer.cancel()
            server.shutdown()
            thread.join()


def _launch():
    exe=shutil.which('codex.exe')
    if not exe:
        raise SystemExit('codex.exe not found')
    win=os.environ['SystemRoot']
    with tempfile.TemporaryDirectory(prefix='sentinel-verify-') as work:
        p=Path(work)
        env=dict(SystemRoot=win,WINDIR=win,PATH=str(Path(win)/'System32'),SENTINEL_TEST='tool-pipeline',
                 USERPROFILE=work,HOME=work,HOMEDRIVE=p.drive,HOMEPATH=work[len(p.drive):],
                 CODEX_HOME=str(p/'profile'),LOCALAPPDATA=str(p/'local'),APPDATA=str(p/'roaming'),
                 TMP=tempfile.gettempdir(),TEMP=tempfile.gettempdir())
        return subprocess.run([sys.executable,'-I','-B','-X','utf8','-u',str(Path(__file__).resolve()),
                               '--fixture',exe],cwd=work,env=env,timeout=80).returncode


if __name__=='__main__':
    if sys.argv[1:]==['--run-local-cli']:
        raise SystemExit(_launch())
    if len(sys.argv)==3 and sys.argv[1]=='--fixture':
        _child(sys.argv[2])
    else:
        raise SystemExit('Use --run-local-cli to opt in')
