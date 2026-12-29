"""Opt-in Windows CLI integration test with an isolated profile and loopback artwork.

Run with --run-local-cli. The Responses fixture returns the two demo drawings,
not model output. The test never uses an online provider or an existing profile.
"""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading


def _child(exe):
    if (os.environ.get('SENTINEL_TEST') != 'visual-local' or
            Path.cwd() != Path(os.environ['USERPROFILE'])):
        raise RuntimeError('A synthetic Windows user profile is required')
    home = Path(os.environ['CODEX_HOME'])
    if home.parent != Path.cwd() or home.exists():
        raise RuntimeError('Use a new isolated Codex home')
    home.mkdir()
    for key in ('APPDATA','LOCALAPPDATA'):
        Path(os.environ[key]).mkdir()
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    import engine
    import pelican
    from test_cli_local import FakeResponses, _stream

    class VisualResponses(FakeResponses):
        def do_POST(self):
            n = int(self.headers.get('Content-Length', 0))
            if (self.path != '/v1/responses' or not 0 < n <= 2_000_000
                    or any(self.headers.get(k) for k in ('Authorization','X-API-Key','Cookie'))):
                self.server.rejected += 1
                return self.send_error(403)
            body = self.rfile.read(n)
            request = json.loads(body)
            messages = request['input']
            prompts = [part['text'] for m in messages if m.get('role') == 'user'
                       for part in m.get('content', []) if part.get('type') == 'input_text']
            if (not prompts or prompts[-1].strip() != pelican.PROMPT or not request.get('stream')
                    or request.get('model') != self.server.model or len(self.server.seen) >= 2):
                self.server.rejected += 1
                return self.send_error(422)
            index = len(self.server.seen)
            self.server.seen.append((request.get('reasoning') or {}).get('effort'))
            stream = _stream(self.server.replies[index],index).replace(
                b'"model": "gpt-5.4"', b'"model": "' + self.server.model.encode('ascii') + b'"')
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream')
            self.send_header('Content-Length',str(len(stream)))
            self.end_headers()
            self.wfile.write(stream)

    with ThreadingHTTPServer(('127.0.0.1',0), VisualResponses) as server:
        server.replies = [(root/'demo'/f'pelican-{letter}.svg').read_text(encoding='utf8')
                          for letter in 'ab']
        server.seen = []
        server.model = 'gpt-6.3-astra'
        server.rejected = 0
        base = f'http://127.0.0.1:{server.server_port}'
        for key in ('OPENAI_BASE_URL','OPENAI_API_BASE','CODEX_API_BASE_URL'):
            os.environ[key] = base + '/v1'
        for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','CHATGPT_BASE_URL'):
            os.environ[key] = base
        os.environ['NO_PROXY'] = '127.0.0.1'
        (home/'config.toml').write_text(f"""
model_provider="sentinelmock"
cli_auth_credentials_store="file"
check_for_update_on_startup=false
chatgpt_base_url="{base}"
[windows]
sandbox="unelevated"
[model_providers.sentinelmock]
name="Sentinel Visual Offline"
base_url="{base}/v1"
wire_api="responses"
requires_openai_auth=false
supports_websockets=false
request_max_retries=0
stream_max_retries=0
[feedback]
enabled=false
[analytics]
enabled=false
[otel]
exporter="none"
trace_exporter="none"
""", encoding='utf8')
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        cancel = threading.Event()
        timer = threading.Timer(60,cancel.set)
        timer.start()
        try:
            for i,effort in enumerate(('low','ultra')):
                target = engine.context(server.model,effort)
                if target['provider'] != 'sentinelmock':
                    raise RuntimeError('Unexpected provider')
                result = engine.run('visual',target,None,exe,None,cancel,lambda _:None,
                                    options={'pair':'offline-pair'})
                assert not result.get('error'), result.get('error')
                assert result['svg'] == pelican.sanitize(server.replies[i])
                assert result['pair'] == 'offline-pair' and result['version'] == pelican.VERSION
                assert result['actual_calls'] == 1 and 'score' not in result
                print('PASS visual CLI',server.model,effort,'wire effort',server.seen[i],
                      'fixture SVG characters',len(result['svg']))
            assert len(server.seen) == 2 and not server.rejected
            print('PASS two independent CLI sessions, identical prompt, no credentials')
        finally:
            timer.cancel()
            server.shutdown()
            thread.join()


def _launch():
    exe = shutil.which('codex.exe')
    if not exe:
        raise SystemExit('codex.exe missing from PATH')
    win = os.environ['SystemRoot']
    with tempfile.TemporaryDirectory(prefix='sentinel-visual-') as temp:
        work = Path(temp)
        env = dict(SystemRoot=win,WINDIR=win,PATH=str(Path(win)/'System32'),
                   SENTINEL_TEST='visual-local',HOME=temp,USERPROFILE=temp,
                   HOMEDRIVE=work.drive,HOMEPATH=temp[len(work.drive):],
                   CODEX_HOME=str(work/'codex'),LOCALAPPDATA=str(work/'local'),
                   APPDATA=str(work/'roaming'),TMP=temp,TEMP=temp)
        return subprocess.run([sys.executable,'-I','-B','-X','utf8','-u',
                               str(Path(__file__).resolve()),'--child',exe],
                              cwd=work,env=env,timeout=90).returncode


if __name__ == '__main__':
    if sys.argv[1:] == ['--run-local-cli']:
        raise SystemExit(_launch())
    if len(sys.argv) == 3 and sys.argv[1] == '--child':
        _child(sys.argv[2])
    else:
        raise SystemExit('Use --run-local-cli to opt into the local CLI test')
