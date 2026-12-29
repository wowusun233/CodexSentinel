"""Keep the model's HTML separate from the optional comparison player."""
import base64
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import secrets

from motion_run import capture, PROMPT, VERSION
import motion_safety as safety

ROOT=Path(__file__).resolve().parent
FIELDS=('model','effort','source','reported','reported_effort','provider','seconds','input_tokens',
        'output_tokens','reasoning_tokens','version','id','ts','initial_entries','run_id','artifact_source',
        'attempt','first_run_id','playback')

def digest(source):
    return hashlib.sha256(source.encode('utf8')).hexdigest()

def b64(s):
    return base64.b64encode(s.encode('utf8')).decode('ascii')

def validate(row):
    r=dict(row)
    if r.get('error'): raise ValueError(r['error'])
    if r.get('version')!=VERSION or r.get('kind')!='motion':
        raise ValueError('题面与本次动画不一致。')
    if type(r.get('initial_entries'))!=int or r['initial_entries']!=0 or not re.fullmatch(
            r'sentinel-fixture-[\da-f]{32}',r.get('run_id') or ''):
        raise ValueError('没有有效的独立空目录记录。')
    clean=safety.extract(r.pop('reply',''))
    r.update(svg=clean,animated=safety.detect_animation(clean),html_sha256=digest(clean))
    return r

def run(exe,target,cancel):
    # The ledger commits the exact reply before trying to find its HTML.
    return capture(exe,target['model'],target.get('effort',''),cancel)

def render(rows,*,demo=False,library=False,failures=None,planned=None):
    if not 1<=len(rows)<=(60 if library else 2) or any(r['version']!=VERSION for r in rows):
        raise ValueError('请选择同一题面的动画作品。')
    works=[]
    for row in rows:
        html=row['svg']
        item={k:row.get(k) for k in FIELDS}
        item.update(reference=bool(row.get('reference')),html_sha256=digest(html),animated=safety.detect_animation(html),
                    time=datetime.fromtimestamp(row['ts']).strftime('%Y-%m-%d %H:%M:%S') if row.get('ts') else None,
                    source64=b64(html),frame64=b64(safety.frame(html)))
        works.append(item)
    if len(works)==2 and not library and not demo and secrets.randbits(1): works.reverse()
    data=dict(prompt=PROMPT,works=works,demo=demo,library=library,failures=failures or [],planned=planned)
    page=(ROOT/'motion_template.html').read_text(encoding='utf8')
    return page.replace('PAYLOAD64',b64(json.dumps(data,ensure_ascii=False,separators=(',',':'))),1)

def import_report(db,html):
    """Revalidate original sources and ignore imported preview frames and scripts."""
    try:
        if len(html)>64_000_000: raise ValueError
        match=re.search(r'<meta id="payload" content="([A-Za-z0-9+/=]+)">',html)
        if not match: raise ValueError
        payload=json.loads(base64.b64decode(match[1],validate=True))
        if payload.get('demo') is not False or payload.get('prompt')!=PROMPT: raise ValueError
        works=payload['works']
        if not isinstance(works,list) or not 1<=len(works)<=60: raise ValueError
        records=[]
        for w in works:
            if w['source']!='Codex' or w['provider']!='openai' or w['artifact_source'] not in ('file','reply'): raise ValueError
            if w.get('attempt') not in (None,1,2): raise ValueError
            if w.get('playback') is not None:
                if not isinstance(w['playback'],list) or not 1<=len(w['playback'])<=5: raise ValueError
                if any(t not in ('moving','stationary','empty','error','csp','rejection','timeout') for t in w['playback']):
                    raise ValueError
            if w.get('attempt')==2:
                if not re.fullmatch(r'sentinel-fixture-[\da-f]{32}',w['first_run_id']) or w['first_run_id']==w['run_id']:
                    raise ValueError
            elif w.get('first_run_id') is not None: raise ValueError
            if not re.fullmatch(r'[\w.:@/+_-]{1,96}',w['model']): raise ValueError
            for key in ('effort','reported_effort','reported'):
                if w.get(key) is not None and not re.fullmatch(r'[\w.:@/ +,_-]{0,160}',w[key]): raise ValueError
            if type(w['ts']) not in (int,float) or not 1e9<w['ts']<1e10: raise ValueError
            if type(w['seconds']) not in (int,float) or not 0<=w['seconds']<86400: raise ValueError
            for key in ('input_tokens','output_tokens','reasoning_tokens'):
                n=w.get(key)
                if n is not None and (type(n) is not int or not 0<=n<10**12): raise ValueError
            row={k:w.get(k) for k in FIELDS if k!='id'}
            row.update(kind='motion',imported=True,actual_calls=1,
                       reply=base64.b64decode(w['source64'],validate=True).decode('utf8'))
            record=validate(row)
            if w['html_sha256']!=record['html_sha256']: raise ValueError
            records.append(record)
    except (AttributeError,KeyError,TypeError,ValueError,RecursionError,OverflowError,OSError):
        raise ValueError('请选择同一题面的 Sentinel 动画报告或合集。示例、静态旧版和校验失败的文件不能导入。') from None
    prior={r.get('run_id') for r in db.rows if r['kind']=='motion' and not r.get('error')}
    count=0
    for r in sorted(records,key=lambda item:item['ts']):
        if r['run_id'] in prior: continue
        db.add(r)
        prior.add(r['run_id'])
        count+=1
    return count

def sample():
    return render([dict(svg=(ROOT/'animation-preview'/'index.html').read_text(encoding='utf8'),
                        model='月光骑行',source='离线演示',provider='本地',version=VERSION)],demo=True)

def build(db,rows):
    return render([dict(r,svg=db.artwork(r['id'])) for r in rows])

def save_original(folder,html,row):
    """No player markup, newline conversion or other changes to the HTML."""
    directory=Path(folder)/'画作原件'
    directory.mkdir(exist_ok=True)
    name='-'.join(re.sub(r'[^a-zA-Z0-9._-]','_',str(row.get(key) or 'default'))[:48]
                  for key in ('model','effort'))
    key=str(row.get('id') or 'ref')+'-'+digest(html)[:12]
    path=directory/f'Pelican-{name}-{key}.html'
    content=html.encode('utf8')
    if not path.exists() or path.read_bytes()!=content:
        # Leave locally edited copies alone.
        if path.exists(): path=directory/(path.stem+'-'+secrets.token_hex(4)+'.html')
        with path.open('xb') as f: f.write(content)
    return path

def save(folder,html,*,demo=False):
    folder=Path(folder)/'画作报告'
    folder.mkdir(exist_ok=True)
    key=('动画示例' if demo else '鹈鹕骑自行车-动画')+datetime.now().strftime('-%Y%m%d-%H%M%S-')+secrets.token_hex(3)
    target=folder/(key+'.html')
    target.write_text(html,encoding='utf8')
    return target
