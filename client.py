"""Small adapter for the native Codex CLI. No access to auth.json."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import tomllib
from contextlib import contextmanager

@contextmanager
def fixture_directory():
    """Disposable, non-sensitive fixtures accessible to a read-only Windows sandbox."""
    if os.name!='nt':
        with tempfile.TemporaryDirectory(prefix='sentinel-',ignore_cleanup_errors=True) as d:
            yield d
        return
    # Since CPython 3.13, TemporaryDirectory uses a Windows private DACL
    # (mode 0700). That excludes the distinct sandbox identity. A fresh
    # child with normal ACL inheritance preserves the parent's existing
    # sandbox access; never change ACLs or grant new permissions.
    root=Path(tempfile.gettempdir()).resolve()
    path=root/('sentinel-fixture-'+secrets.token_hex(16))
    path.mkdir(exist_ok=False)
    try:
        yield str(path)
    finally:
        if path.parent==root and not path.is_symlink() and not path.is_junction():
            shutil.rmtree(path,ignore_errors=True)

class Stopped(Exception):
    pass

def check(cancel):
    if cancel.is_set():
        raise Stopped()

def find_cli(custom=''):
    if custom:
        path=Path(custom)
        return str(path) if path.is_absolute() and path.suffix.lower()=='.exe' and path.is_file() else ''
    local=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))
    candidates=[Path.home()/'.local/bin/codex.exe',Path.home()/'.codex/bin/codex.exe']
    for directory in os.get_exec_path():
        if os.path.isabs(directory):
            candidates.append(Path(directory)/'codex.exe')
    try:
        candidates.extend(sorted((local/'OpenAI/Codex/bin').glob('*/codex.exe'),key=lambda p:p.stat().st_mtime,reverse=True))
        npm=Path(os.environ.get('APPDATA',Path.home()/'AppData/Roaming'))/'npm/node_modules/@openai'
        candidates.extend(npm.glob('codex*/**/vendor/*/codex/codex.exe'))
    except OSError:
        pass
    return next((str(p) for p in candidates if p.is_file()),'')

def provider():
    try:
        root=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex')
        with (root/'config.toml').open('rb') as f:
            name=tomllib.load(f).get('model_provider','openai')
        return name if re.fullmatch(r'[\w.-]{1,60}',name) else 'custom'
    except (OSError,ValueError,TypeError):
        return 'default'

def classify_error(s):
    s=s.lower()
    for keys,msg in (
        (('401','unauthorized','authentication','not logged in','login required','sign in','api key','token_expired'),'Codex 登录失效，请先在本机登录 Codex CLI。'),
        (('429','quota','usage limit','rate limit','too many requests'),'请求受限或额度用尽，请稍后重试。'),
        (('model_not_found','does not support','not supported','invalid model','unsupported','not available','invalid_request_error'),'当前账户可能不支持这个模型或推理强度，请在设置中修改。'),
        (('unexpected argument','unknown feature','unknown option','unrecognized','error loading config','invalid value'),'CLI 参数或配置不兼容，请检查路径和版本。'),
        (('network','connect','timeout','timed out','stream disconnected','dns','tls'),'连接模型服务失败，请检查网络和代理。'),
        (('access denied','permission denied','拒绝访问'),'Codex 无权使用临时目录或配置，请检查权限。')):
        if any(k in s for k in keys):
            return msg
    return 'Codex 没有完成请求，请检查 CLI 登录状态、模型名及服务配置。'

_TOOLS=frozenset(('command_execution','mcp_tool_call','web_search','file_change','collab_tool_call',
                  'tool_call','dynamic_tool_call','image_view','image_generation'))

def _empty_stats():
    return dict(tool_calls=0,tool_success=0,tool_failed=0,tool_blocked=False,read_verified=False,
                reason='',input_tokens=None,output_tokens=None,reasoning_tokens=None)

def _failure_reason(text):
    # Expose only fixed labels; the event may contain paths, command text or data.
    text=text.casefold()
    if any(t in text for t in ('access is denied','access denied','permission denied',
        'unauthorizedaccessexception','permissiondenied','拒绝访问','拒绝了访问','没有权限')):
        return '只读工具访问被拒绝，请检查临时目录与沙箱权限'
    if any(t in text for t in ('pathnotfound','itemnotfoundexception','no such file',
        'cannot find path','找不到路径','找不到指定的文件')):
        return '工具未找到测试文件，请检查路径或沙箱可见性'
    if any(t in text for t in ('blocked by policy','sandbox denied','sandbox failed',
        'sandbox setup','denied by policy','not permitted by','策略阻止')):
        return '工具受到本机策略或沙箱限制'
    if any(t in text for t in ('commandnotfoundexception','command not found','not recognized',
        'createprocess failed','createprocessasuserw','无法将','不是内部或外部命令')):
        return '本机未能启动读取工具或命令不可用'
    return ''

def parse_cli(out,err,code,allow_tools,on_model,diag=None,files=None):
    answer=''
    done=False
    errors=[]
    stats=_empty_stats()
    calls={}
    expected=[s.replace('\r\n','\n').strip() for s in (files or {}).values()]
    verified=set()
    blocked=''
    for line in out.splitlines():
        try:
            e=json.loads(line)
        except (ValueError,UnicodeError):
            continue
        if not isinstance(e,dict):
            continue
        if on_model and isinstance(e.get('model'),str):
            on_model(e['model'])
        ty=e.get('type')
        if ty in ('thread.started','turn.started','turn.completed'):
            reason=e.get('reasoning')
            effort=e.get('reasoning_effort') or (reason.get('effort') if isinstance(reason,dict) else None)
            if effort in ('none','minimal','low','medium','high','xhigh','max','ultra','persistent'):
                stats['reported_effort']=effort
        if ty=='turn.completed':
            done=True
            usage=e.get('usage')
            if isinstance(usage,dict):
                for field in ('input_tokens','output_tokens','reasoning_tokens'):
                    value=usage.get('reasoning_output_tokens',usage.get(field)) if field=='reasoning_tokens' else usage.get(field)
                    if type(value) is int and value>=0:
                        stats[field]=value
        elif ty in ('turn.failed','error'):
            errors.append(str(e.get('error') or e.get('message') or ''))
        elif ty in ('item.completed','item.started'):
            item=e.get('item')
            if not isinstance(item,dict):
                continue
            category=item.get('type')
            if category=='agent_message' and ty=='item.completed':
                answer=item.get('text','')
            elif category=='error':
                blocked=blocked or _failure_reason(str(item.get('message','')))
            elif category in _TOOLS:
                ident=str(item.get('id') or f'call-{len(calls)}')
                calls.setdefault(ident,'pending')
                if ty!='item.completed':
                    continue
                status=item.get('status')
                rc=item.get('exit_code')
                failed=(status in ('failed','error','denied','blocked','rejected','cancelled')
                        or (type(rc) is int and rc!=0) or bool(item.get('error')))
                if failed:
                    calls[ident]='failed'
                    blocked=blocked or _failure_reason(str(item.get('aggregated_output',''))+' '+str(item.get('error','')))
                    if status in ('denied','blocked','rejected'):
                        blocked=blocked or '工具请求被拒绝'
                elif status in ('completed','success','succeeded') or rc==0:
                    calls[ident]='success'
                    if category=='command_execution' and expected:
                        output=str(item.get('aggregated_output') or '').replace('\r\n','\n')
                        verified.update(i for i,value in enumerate(expected) if value and value in output)
    if diag is not None:
        stats['tool_calls']=len(calls)
        stats['tool_success']=sum(state=='success' for state in calls.values())
        stats['tool_failed']=sum(state=='failed' for state in calls.values())
        stats['read_verified']=bool(expected and len(verified)==len(expected))
        stats['tool_blocked']=bool(blocked and not stats['tool_success'])
        if stats['tool_blocked']:
            stats['reason']=blocked
        elif not calls:
            stats['reason']='未观察到工具调用'
        elif stats['tool_failed'] and not stats['tool_success']:
            stats['reason']='工具报告执行失败，无法确认文件内容'
        elif not stats['tool_success']:
            stats['reason']='CLI 未报告工具执行结果，可能受本机策略限制'
        elif expected and not stats['read_verified']:
            stats['reason']='未能从工具输出核实全部测试文件'
        diag.update(stats)
    if code or not done or not answer:
        raise RuntimeError(classify_error(err.decode('utf8','replace')+' '.join(errors)))
    if not allow_tools and calls:
        raise RuntimeError('检测到额外工具调用，此次样本无效。')
    return answer

def ask_cli(exe,model,effort,prompt,files,cancel,on_model,bench=False,diag=None,timeout=None):
    """Use the native CLI and optionally populate a redacted per-call diagnostics dict."""
    start=time.monotonic()
    if diag is not None:
        diag.update(_empty_stats())
    try:
        return _ask_cli(exe,model,effort,prompt,files,cancel,on_model,bench,diag,timeout)
    finally:
        if diag is not None:
            diag['duration']=round(time.monotonic()-start,3)

def _ask_cli(exe,model,effort,prompt,files,cancel,on_model,bench,diag,timeout=None):
    check(cancel)
    if not exe:
        raise RuntimeError('没有找到 codex.exe，请在设置中指定本机 Codex CLI。')
    workspace=(fixture_directory() if files else
               tempfile.TemporaryDirectory(prefix='sentinel-',ignore_cleanup_errors=True))
    with workspace as work:
        for name,content in (files or {}).items():
            if Path(name).name!=name or name in ('','.','..') or os.path.isreserved(name):
                raise ValueError('Invalid fixture')
            (Path(work)/name).write_text(content,encoding='utf8')
        args=[exe,'exec','--json','--ephemeral','--skip-git-repo-check','--sandbox','read-only',
              '--color','never','--cd',work,'--model',model,'-c','web_search="disabled"','-c','approval_policy="never"']
        if effort:
            args.extend(['-c','model_reasoning_effort='+json.dumps(effort)])
        if not files:
            args.extend(['-c','features.shell_tool=false'])
        args.append('-')
        try:
            p=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                cwd=work,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError as exc:
            raise RuntimeError('无法启动 codex.exe，请检查设置中的文件路径和权限。') from exc
        limit=timeout or (600 if effort in ('ultra','max','persistent','xhigh','high','') else 300)
        deadline=time.monotonic()+limit
        try:
            data=prompt.encode('utf8')
            while True:
                check(cancel)
                if time.monotonic()>deadline:
                    raise RuntimeError(f'Codex 请求超过 {limit} 秒，已停止。')
                try:
                    out,err=p.communicate(input=data,timeout=.35)
                    break
                except subprocess.TimeoutExpired:
                    data=None
        finally:
            if p.poll() is None:
                p.kill()
                try:
                    p.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        check(cancel)
        return parse_cli(out,err,p.returncode,bench,on_model,diag=diag,files=files)
