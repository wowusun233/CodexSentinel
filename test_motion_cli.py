"""Offline checks for the exact-prompt, blank-project CLI exercise."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import motion_cli

QUESTION='创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。'
HTML='<!DOCTYPE html><html><body><svg><circle r="2"/></svg></body></html>'

class MotionCLI(unittest.TestCase):
    def simulate(self,files=None,answer='done'):
        diag={}
        def launch(args,**kw):
            work=Path(kw['cwd'])
            self.assertEqual(list(work.iterdir()),[])
            self.assertEqual(args[args.index('--cd')+1],str(work))
            self.assertEqual(args[args.index('--sandbox')+1],'workspace-write')
            self.assertEqual(args[args.index('--effort')+1],'ultra')
            self.assertEqual([args[i+1] for i,v in enumerate(args) if v=='--disable'],
                             ['plugins','apps','hooks','image_generation','browser_use',
                              'in_app_browser','remote_plugin','multi_agent_v2','shell_tool'])
            self.assertFalse(any(v.startswith('windows.sandbox=') for v in args))
            for flag in ('--ignore-user-config','--no-read-memories','--no-subagents','--ephemeral',
                         '--web-search','disabled','--json','--skip-git-repo-check',
                         'project_doc_max_bytes=0','sandbox_workspace_write.network_access=false'):
                self.assertIn(flag,args)
            self.assertEqual(args[-1],'-')
            self.assertNotIn(QUESTION,args)
            for name,data in (files or {}).items(): (work/name).write_bytes(data)
            events=[{'type':'item.completed','item':{'type':'agent_message','text':answer}},
                    {'type':'turn.completed','usage':{'input_tokens':21,'output_tokens':8}}]
            class Proc:
                returncode=0
                def poll(self): return 0
                def communicate(proc,input=None,timeout=None):
                    self.assertEqual(input,QUESTION.encode('utf8'))
                    return b'\n'.join(json.dumps(row).encode() for row in events),b''
            return Proc()
        with patch('motion_cli.subprocess.Popen',side_effect=launch):
            result=motion_cli.generate('codex.exe','test','ultra',QUESTION,threading.Event(),None,diag)
        self.assertEqual(diag['input_tokens'],21)
        self.assertEqual(diag['initial_entries'],0)
        self.assertEqual(diag['artifact_source'],'reply')
        self.assertEqual(Path(diag['run_id']).name,diag['run_id'])
        return result

    def test_final_text_unchanged_for_separate_validator(self):
        self.assertEqual(self.simulate(answer=HTML),HTML)
        self.assertEqual(self.simulate(answer='没有生成文件'),'没有生成文件')

    def test_ignores_workspace_files(self):
        self.assertEqual(self.simulate({'ride.HTML':HTML.encode('utf-8-sig')}),'done')
        self.assertEqual(self.simulate({'index.html':b'not the answer'},answer=HTML),HTML)

    def test_empty_workspace_precondition(self):
        from contextlib import nullcontext
        with tempfile.TemporaryDirectory() as work:
            (Path(work)/'AGENTS.md').write_text('demo')
            with patch('client.fixture_directory',return_value=nullcontext(work)),patch('motion_cli.subprocess.Popen') as launch:
                with self.assertRaises(RuntimeError):
                    motion_cli.generate('codex.exe','t','low',QUESTION,threading.Event(),None,{})
                launch.assert_not_called()

    def test_exact_argument_order(self):
        expected=['codex.exe','exec','--json','--ephemeral','--no-read-memories','--no-subagents',
                  '--ignore-user-config','--skip-git-repo-check','--sandbox','workspace-write',
                  '--web-search','disabled','--color','never','--cd','test-empty','--model','test',
                  '--effort','high','-c','approval_policy="never"','-c','project_doc_max_bytes=0',
                  '-c','sandbox_workspace_write.network_access=false','-c','sandbox_workspace_write.writable_roots=[]',
                  '-c','sandbox_workspace_write.exclude_slash_tmp=true',
                  '-c','sandbox_workspace_write.exclude_tmpdir_env_var=true',
                  '--disable','plugins','--disable','apps','--disable','hooks','--disable','image_generation',
                  '--disable','browser_use','--disable','in_app_browser','--disable','remote_plugin',
                  '--disable','multi_agent_v2','--disable','shell_tool','-']
        self.assertEqual(motion_cli._args('codex.exe','test','high','test-empty'),expected)


def _local(exe):
    """Opt-in live CLI fixture. Route all traffic to loopback via test-only overrides."""
    from http.server import ThreadingHTTPServer
    from test_cli_local import FakeResponses,_stream
    wd=Path.cwd()
    home=Path(os.environ['CODEX_HOME'])
    assert os.environ.get('SENTINEL_TEST')=='blank-motion' and wd==Path(os.environ['USERPROFILE'])
    assert home.parent==wd and not home.exists()
    home.mkdir()
    for key in ('APPDATA','LOCALAPPDATA'): Path(os.environ[key]).mkdir()
    (wd/'AGENTS.md').write_text('synthetic-user-agents-marker',encoding='utf8')
    (home/'config.toml').write_text('developer_instructions="synthetic-user-profile-marker"',encoding='utf8')
    class Server(FakeResponses):
        def do_POST(self):
            n=int(self.headers.get('Content-Length',0))
            if self.path!='/v1/responses' or self.headers.get('Authorization') or not 0<n<=2_000_000:
                return self.send_error(403)
            req=json.loads(self.rfile.read(n))
            messages=req['input']
            prompts=[part['text'] for m in messages if m.get('role')=='user'
                     for part in m.get('content',[]) if part.get('type')=='input_text']
            assert prompts[-1]==QUESTION
            assert 'synthetic-user-' not in json.dumps(req)
            tools={t.get('name') or t.get('type') for t in req.get('tools',[])}
            assert not tools.intersection({'shell','shell_command','local_shell','exec_command','write_stdin','apply_patch'}),tools
            self.server.seen+=1
            print('PASS raw prompt; CLI system or developer context present',any(
                  m.get('role') in ('system','developer') for m in messages) or bool(req.get('instructions')),
                  'user parts',len(prompts),'tool names',[t.get('name') or t.get('type') for t in req.get('tools',[])])
            if self.server.seen>2:
                return self.send_error(400)
            body=_stream(HTML,self.server.seen)
            self.send_response(200)
            self.send_header('Content-Type','text/event-stream')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with ThreadingHTTPServer(('127.0.0.1',0),Server) as server:
        server.seen=0
        base=f'http://127.0.0.1:{server.server_port}'
        for key in ('OPENAI_BASE_URL','OPENAI_API_BASE','CODEX_API_BASE_URL'):
            os.environ[key]=base+'/v1'
        for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','CHATGPT_BASE_URL'):
            os.environ[key]=base
        os.environ['NO_PROXY']='127.0.0.1'
        args=motion_cli._args
        def local_args(*a):
            fixed=args(*a)[:-1]
            for cfg in ('model_provider="sentinelmock"','cli_auth_credentials_store="file"',
                        'check_for_update_on_startup=false',
                        'model_providers.sentinelmock.name="Local fixture"',
                        f'model_providers.sentinelmock.base_url="{base}/v1"',
                        'model_providers.sentinelmock.wire_api="responses"',
                        'model_providers.sentinelmock.requires_openai_auth=false',
                        'model_providers.sentinelmock.supports_websockets=false',
                        'model_providers.sentinelmock.request_max_retries=0',
                        'model_providers.sentinelmock.stream_max_retries=0',
                        'feedback.enabled=false','analytics.enabled=false','otel.exporter="none"'):
                fixed.extend(['-c',cfg])
            return fixed+['-']
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        cancel=threading.Event()
        timer=threading.Timer(40,cancel.set)
        timer.start()
        try:
            with patch('motion_cli._args',side_effect=local_args):
                diag={}
                answer=motion_cli.generate(exe,'gpt-5.4','low',QUESTION,cancel,None,diag)
                assert server.seen==1 and answer==HTML
                assert diag['initial_entries']==0 and diag['artifact_source']=='reply'
                print('PASS blank project, exact HTML, synthetic home, no credentials')
                second={}
                answer=motion_cli.generate(exe,'gpt-5.4','high',QUESTION,cancel,None,second)
                assert server.seen==2 and answer==HTML and second['artifact_source']=='reply'
                assert second['initial_entries']==0
                assert second['run_id']!=diag['run_id']
                print('PASS distinct empty projects, two HTML replies, shell unavailable')
        finally:
            timer.cancel()
            server.shutdown()
            thread.join()


if __name__=='__main__':
    import sys,subprocess,shutil
    if sys.argv[1:]==['--run-local-cli']:
        exe=shutil.which('codex.exe')
        if not exe: raise SystemExit('Missing codex.exe')
        win=os.environ['SystemRoot']
        with tempfile.TemporaryDirectory(prefix='sentinel-motion-') as work:
            p=Path(work)
            env=dict(SystemRoot=win,WINDIR=win,PATH=str(Path(win)/'System32'),
                     SENTINEL_TEST='blank-motion',HOME=work,USERPROFILE=work,HOMEDRIVE=p.drive,
                     HOMEPATH=work[len(p.drive):],CODEX_HOME=str(p/'codex'),LOCALAPPDATA=str(p/'local'),
                     APPDATA=str(p/'roaming'),TMP=tempfile.gettempdir(),TEMP=tempfile.gettempdir())
            raise SystemExit(subprocess.run([sys.executable,'-B','-X','utf8','-u',
                str(Path(__file__).resolve()),'--child',exe],cwd=work,env=env,timeout=65).returncode)
    elif len(sys.argv)==3 and sys.argv[1]=='--child':
        _local(sys.argv[2])
    else:
        unittest.main()
