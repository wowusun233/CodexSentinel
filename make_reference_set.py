"""Generate one user-requested reference per visible model. Explicit opt-in only."""
import concurrent.futures
import json
from pathlib import Path
import sys
import threading
import client,engine,telemetry,pelican

MODELS=('gpt-6.3-astra','gpt-6.2-astra','gpt-6.2-sol','gpt-6.1-terra','gpt-6.1-sol',
        'gpt-6-astra','gpt-6-sol','gpt-6-luna','gpt-5.6-luna')
FOLDER=Path(__file__).resolve().parent/'reference-pelican'
def generate():
    meta=json.loads((telemetry._home()/'models_cache.json').read_bytes())
    visible={r['slug'] for r in meta['models'] if r.get('visibility')=='list'
             and 'medium' in [tier.get('effort') for tier in r.get('supported_reasoning_levels',[])]}
    exe=client.find_cli()
    if not exe: raise SystemExit('No native CLI installed')
    FOLDER.mkdir(exist_ok=True)
    stop=threading.Event()
    def one(m):
        p=FOLDER/(m+'.json')
        if p.exists() or m not in visible:
            print('SKIP',m,flush=True)
            return
        target=engine.context(m,'medium')
        print('START',m,flush=True)
        row=engine.run('visual',target,None,exe,None,stop,lambda msg:None)
        if 'svg' in row: row['svg']=pelican.sanitize(row['svg'])
        with p.open('x',encoding='utf8') as f:
            json.dump(row,f,ensure_ascii=False)
        print(m,row.get('error') or 'OK',row.get('seconds'),len(row.get('svg','')),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        try: list(pool.map(one,MODELS))
        except BaseException:
            stop.set()
            raise

if __name__=='__main__':
    if sys.argv[1:]!=['--generate-nine-medium']:raise SystemExit('Explicit opt-in required.')
    generate()
