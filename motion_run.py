"""One independent Codex test for each explicitly enabled model/effort combination."""
from pathlib import Path
import json
import re
import threading
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import client,telemetry

ROOT=Path(__file__).resolve().parent
FOLDER=ROOT/'motion-results'
PROMPT='创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。'
VERSION='Pelican Motion 1.0'
MODELS=('gpt-6.3-astra','gpt-6.2-sol','gpt-6.2-astra','gpt-6.1-terra','gpt-6.1-sol',
        'gpt-6-astra','gpt-6-sol','gpt-6-luna','gpt-5.6-luna')
ALL=('low','medium','high','xhigh','max','ultra','persistent')

def supported_levels():
    data=json.loads((telemetry._home()/'models_cache.json').read_bytes())
    return {r['slug']: [x['effort'] for x in r.get('supported_reasoning_levels',[]) if x.get('effort')]
            for r in data['models'] if r.get('visibility')=='list' and r.get('slug')}

def inventory():
    return {m:[e for e in levels if e in ALL] for m,levels in supported_levels().items() if m in MODELS}

def destination(m,e):
    assert m in MODELS and e in ALL
    return FOLDER/f'{m}--{e}.json'

def capture(exe,model,effort,cancel):
    import motion_cli
    diag={}
    shown=[]
    def remember(value):
        if re.fullmatch(r'[\w./:-]{1,96}',value) and value not in shown: shown.append(value)
    result=dict(kind='motion',model=model,effort=effort,source='Codex',provider='openai',
                version=VERSION,ts=time.time(),actual_calls=1)
    try:
        reply=motion_cli.generate(exe,model,effort,PROMPT,cancel,remember,diag)
        if diag.get('initial_entries')!=0 or not diag.get('run_id'):
            raise RuntimeError('没有取得独立空目录启动记录。')
        if len(reply)>2000000: raise RuntimeError('作品过大')
        result['reply']=reply
    except client.Stopped: raise
    except RuntimeError as exc: result['error']=str(exc)
    except Exception as exc: result['error']='未完成（'+type(exc).__name__+'）'
    result.update(reported=', '.join(shown),seconds=round(time.time()-result['ts'],1),
       **{k:diag.get(k) for k in ('input_tokens','output_tokens','reasoning_tokens',
           'reported_effort','run_id','initial_entries','artifact_source')})
    return result

def retry_path(model,effort):
    return FOLDER/'retry'/destination(model,effort).name

def retry_missing(model,effort):
    """Explicit one-time opt-in. Never regenerate an accepted first submission."""
    import motion_report
    if model not in MODELS or effort not in inventory().get(model,[]):
        raise ValueError('Unsupported model / effort')
    original=json.loads(destination(model,effort).read_bytes())
    try:
        motion_report.validate(original)
    except ValueError:
        pass
    else:
        raise ValueError('First submission already passed')
    if any(tag in original.get('error','') for tag in ['额度','登录失效','配置不兼容']):
        raise ValueError('Resolve billing or configuration first')
    path=retry_path(model,effort)
    path.parent.mkdir(exist_ok=True)
    if path.exists():raise ValueError('Already retried')
    exe=client.find_cli()
    if not exe:raise RuntimeError('Codex CLI required')
    # Claim the only retry before starting a session, even across process restarts.
    path.with_suffix('.started').touch(exist_ok=False)
    r=capture(exe,model,effort,threading.Event())
    if r.get('run_id')==original.get('run_id'): raise ValueError('Workspace collision')
    tmp=path.with_suffix('.partial')
    tmp.write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')
    tmp.replace(path)
    print(model,effort,'retry',r.get('seconds'),len(r.get('reply','')),r.get('error',''),flush=True)

def run_batch():
    if len(sys.argv)==4 and sys.argv[1]=='--retry-missing-once':
        return retry_missing(*sys.argv[2:])
    available=inventory()
    jobs=[(m,e) for e in ('medium','low','high','xhigh','max','ultra','persistent')
          for m in MODELS if e in available.get(m,()) and not destination(m,e).exists()]
    if len(jobs)>53 or len(jobs)!=len(set(jobs)):raise RuntimeError('Review model list')
    print('Planned',len(jobs),'separate blank workspaces.',flush=True)
    if sys.argv[1:]==['--plan']:return
    if sys.argv[1:]!=['--run-new-animation-samples']: raise SystemExit('Opt-in required')
    exe=client.find_cli()
    if not exe:raise RuntimeError('Codex CLI required')
    FOLDER.mkdir(exist_ok=True)
    cancel=threading.Event()
    pause=threading.Event()
    def one(job):
        model,level=job
        path=destination(model,level)
        if path.exists() or pause.is_set() or (FOLDER/'pause.txt').exists():return
        print('START '+model+' '+level,flush=True)
        r=capture(exe,model,level,cancel)
        if any(x in r.get('error','') for x in ['额度','登录失效','配置不兼容','没有取得独立空目录']):pause.set()
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')
        tmp.replace(path)
        print('END '+model+' '+level+' '+str(r['seconds'])+' '+str(r.get('artifact_source'))+
              ' '+str(len(r.get('reply','')))+' '+r.get('error',''),flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        try: list(pool.map(one,jobs))
        except BaseException:
            cancel.set()
            raise
    print('Paused' if pause.is_set() else 'Finished',flush=True)
if __name__=='__main__':run_batch()
