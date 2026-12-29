"""One raw stdin prompt in a fresh, empty workspace, with the native CLI's own login.

No project or caller instructions are appended. Codex still supplies its built-in
instructions, platform context and any mandatory managed policy. The returned text
must go through the caller's HTML validator. This module never opens a browser.
"""
import os
from pathlib import Path
import stat
import subprocess
import time

import client


def _args(exe,model,effort,work):
    args=[exe,'exec','--json','--ephemeral','--no-read-memories','--no-subagents',
          '--ignore-user-config','--skip-git-repo-check','--sandbox','workspace-write',
          '--web-search','disabled','--color','never','--cd',work,'--model',model]
    if effort: args.extend(['--effort',effort])
    for item in ('approval_policy="never"','project_doc_max_bytes=0',
                 'sandbox_workspace_write.network_access=false',
                 'sandbox_workspace_write.writable_roots=[]',
                 'sandbox_workspace_write.exclude_slash_tmp=true',
                 'sandbox_workspace_write.exclude_tmpdir_env_var=true'):
        args.extend(['-c',item])
    for name in ('plugins','apps','hooks','image_generation','browser_use','in_app_browser',
                 'remote_plugin','multi_agent_v2','shell_tool'):
        args.extend(['--disable',name])
    return args+['-']


def generate(exe,model,effort,prompt,cancel,on_model,diag):
    """Return only the original final response. No retries or extra user turns."""
    client.check(cancel)
    if not exe:
        raise RuntimeError('需要已登录的本机 Codex CLI。')
    start=time.monotonic()
    with client.fixture_directory() as work:
        root=Path(work)
        initial=root.lstat()
        if (not stat.S_ISDIR(initial.st_mode) or
                getattr(initial,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                any(root.iterdir())):
            raise RuntimeError('本次测试需要空的临时目录。')
        diag.update(run_id=root.name,initial_entries=0)
        try:
            proc=subprocess.Popen(_args(exe,model,effort,work),cwd=work,
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError:
            raise RuntimeError('无法启动本机 Codex CLI。') from None
        try:
            body=prompt.encode('utf8')
            while True:
                client.check(cancel)
                if time.monotonic()-start>1200:
                    raise RuntimeError('动画生成已超过 20 分钟，已停止。')
                try:
                    out,err=proc.communicate(input=body,timeout=.35)
                    break
                except subprocess.TimeoutExpired:
                    body=None
        finally:
            if proc.poll() is None:
                proc.kill()
                try: proc.communicate(timeout=3)
                except subprocess.TimeoutExpired: pass
            diag['duration']=round(time.monotonic()-start,3)
        client.check(cancel)
        answer=client.parse_cli(out,err,proc.returncode,True,on_model,diag=diag)
        if not os.path.samestat(initial,root.lstat()):
            raise RuntimeError('临时目录已变化，未收录作品。')
        diag['artifact_source']='reply'
        return answer
