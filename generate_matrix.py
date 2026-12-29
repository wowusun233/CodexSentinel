"""Run exactly the extra, explicitly requested effort/model combinations once."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sys
import time
import threading
import client,engine,telemetry,pelican
from make_reference_set import FOLDER,MODELS

ALL=('low','medium','high','xhigh','max','ultra','persistent')
def levels(m):
    return ALL[:7 if m==MODELS[0] else 5 if m.endswith('luna') else 6]
def artifact(m,e):
    return FOLDER/(m+('' if e=='medium' else '-'+e)+'.json')
def pending(available):
    # Start with the user's current target. Never substitute a different level.
    todo=[(m,e) for m in MODELS for e in ('low','ultra','high','xhigh','max','persistent')
          if e in levels(m) and e in available.get(m,()) and not artifact(m,e).exists()]
    return todo

def main():
    data=json.loads((telemetry._home()/'models_cache.json').read_bytes())
    available={r['slug']:[x.get('effort') for x in r.get('supported_reasoning_levels',[])]
               for r in data['models'] if r.get('visibility')=='list'}
    tasks=pending(available)
    assert len(set(tasks))==len(tasks)<=44
    print('Eligible additional jobs',len(tasks),flush=True)
    if sys.argv[1:]==['--plan']:return
    if sys.argv[1:]!=['--generate-additional-efforts']:raise SystemExit('Opt-in required')
    stop=threading.Event()
    paused=threading.Event()
    exe=client.find_cli()
    if not exe: raise SystemExit('Cannot find Codex CLI')
    FOLDER.mkdir(exist_ok=True)
    def run(task):
        m,e=task
        p=artifact(m,e)
        if paused.is_set() or stop.is_set() or p.exists() or (FOLDER/'pause.txt').exists(): return
        print('START '+m+' '+e,flush=True)
        row=dict(engine.context(m,e),kind='visual',ts=time.time(),actual_calls=1,version=pelican.VERSION)
        info={}
        reported=[]
        def model(x):
            if re.fullmatch(r'[\w./:-]{1,96}',x) and x not in reported: reported.append(x)
        try:
            text=client.ask_cli(exe,m,e,pelican.PROMPT,None,stop,model,False,diag=info,timeout=1100)
            try:
                row['svg']=pelican.sanitize(text)
            except ValueError as exc:
                row['error']=str(exc)
                # Unaccepted replies are inert text. Never render them as documents.
                if '<svg' in text and len(text)<300000:
                    p.with_suffix('.unverified.txt').write_text(text,encoding='utf8')
        except RuntimeError as exc:
            row['error']=str(exc)
            if '额度用尽' in str(exc) or '登录失效' in str(exc): paused.set()
        row.update(reported=', '.join(reported),seconds=round(time.time()-row['ts'],1),
            **{k:info.get(k) for k in ('input_tokens','output_tokens','reasoning_tokens','reported_effort')})
        with p.open('x',encoding='utf8') as f:
            json.dump(row,f,ensure_ascii=False)
        print('END '+m+' '+e+' '+str(row['seconds'])+' '+row.get('error','OK'),flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        try: list(pool.map(run,tasks))
        except BaseException:
            stop.set()
            raise
    print('Paused' if paused.is_set() else 'Finished',flush=True)
if __name__=='__main__': main()
