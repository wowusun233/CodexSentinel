"""Fixed drawing task and self-contained offline report. No model HTML is executed."""
import base64
import hashlib
import json
import secrets
import re
from datetime import datetime
from pathlib import Path
from pelican_svg import sanitize

ROOT=Path(__file__).resolve().parent
VERSION='Pelican 1.0'
PROMPT="""请独立创作一幅主题为「鹈鹕骑自行车」的原创静态 SVG 插画。
画布 viewBox="0 0 960 720"，完整侧视，朝右骑行。让人一眼认出白鹈鹕的长喙、喉囊、翅膀和脚蹼。表现它坐在车座上、翅膀控制车把、脚蹼踩踏板。自行车有两个完整且等大的轮子、辐条、合理连接的车架、前叉、链条、曲柄和脚踏。请处理好遮挡层次、接触位置、重心和骑行的动感。构图、配色及简洁环境自行设计，不加文字或签名。
仅返回一份完整有效的 <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 720">…</svg> 源码，不附解释。只用静态矢量 path、rect、circle、ellipse、line、polyline、polygon、g，可用 defs、linearGradient、radialGradient、stop 和 clipPath。直接在元素上写 fill、stroke、transform 等普通 SVG 属性。禁止 style、CSS、class、脚本、动画、图片、use、filter、mask、text、外链和嵌入数据。不要使用任何工具、文件或网络。"""

def run(ask,progress):
    diag={}
    progress('正在绘制鹈鹕骑自行车…')
    answer=ask(PROMPT,diag=diag)
    progress('正在检查矢量图…')
    try: svg=sanitize(answer)
    except ValueError as exc:
        raise RuntimeError('未能保存画作。'+str(exc)) from None
    return dict(svg=svg,actual_calls=1,**{k:diag.get(k) for k in ('input_tokens','output_tokens','reasoning_tokens','reported_effort')})

def b64(text):
    return base64.b64encode(text.encode('utf8')).decode('ascii')

def render(rows,*,demo=False,library=False,failures=None):
    if not 1<=len(rows)<=(60 if library else 2) or any(r['version']!=VERSION for r in rows):
        raise ValueError('请选择一至两幅相同题面版本的作品。')
    works=[]
    for row in rows:
        clean=sanitize(row['svg'])
        work={k:row.get(k) for k in ('model','effort','source','reported','reported_effort','provider','seconds','input_tokens',
                                     'output_tokens','reasoning_tokens','version','id')}
        work.update(ts=row.get('ts'),svg_sha256=hashlib.sha256(clean.encode('utf8')).hexdigest(),
                    time=datetime.fromtimestamp(row['ts']).strftime('%Y-%m-%d %H:%M:%S') if row.get('ts') else None,
                    image='data:image/svg+xml;base64,'+b64(clean))
        works.append(work)
    if len(works)==2 and not demo and secrets.randbits(1): works.reverse()
    data=dict(prompt=PROMPT,works=works,demo=demo,library=library,failures=failures or [])
    html=(ROOT/'visual_template.html').read_text(encoding='utf8')
    return html.replace('PAYLOAD64',b64(json.dumps(data,ensure_ascii=False)),1)

def import_report(db,html):
    """Extract only the data record. Never open, embed, or execute imported HTML."""
    try:
        match=re.search(r'<meta id="payload" content="([A-Za-z0-9+/=]+)">',html)
        if not match: raise ValueError
        payload=json.loads(base64.b64decode(match[1],validate=True))
        if payload.get('demo') is not False or payload.get('prompt')!=PROMPT:
            raise ValueError
        works=payload['works']
        if not isinstance(works,list) or not 1<=len(works)<=60: raise ValueError
        records=[]
        for w in works:
            if w['version']!=VERSION or w['source']!='Codex': raise ValueError
            if not re.fullmatch(r'[\w.:@/+_-]{1,96}',w['model']): raise ValueError
            if not re.fullmatch(r'[\w.-]{1,60}',w['provider']): raise ValueError
            for key in ('effort','reported_effort','reported'):
                if w.get(key) is not None and not re.fullmatch(r'[\w.:@/ +,_-]{0,160}',w[key]): raise ValueError
            if not w['image'].startswith('data:image/svg+xml;base64,'): raise ValueError
            svg=sanitize(base64.b64decode(w['image'].split(',',1)[1],validate=True).decode('utf8'))
            ts=w.get('ts') or datetime.strptime(w['time'],'%Y-%m-%d %H:%M:%S').timestamp()
            if type(ts) not in (int,float) or not 1e9<ts<1e10: raise ValueError
            if type(w['seconds']) not in (int,float) or not 0<=w['seconds']<86400: raise ValueError
            raw={k:w.get(k) for k in ('input_tokens','output_tokens','reasoning_tokens')}
            if any(n is not None and (type(n) is not int or not 0<=n<10**12) for n in raw.values()): raise ValueError
            records.append(dict(raw,ts=ts,seconds=w['seconds'],source='Codex',provider=w['provider'],kind='visual',
                model=w['model'],effort=w.get('effort') or '',reported=w.get('reported') or '',version=VERSION,
                reported_effort=w.get('reported_effort'),actual_calls=1,imported=True,svg=svg))
    except (AttributeError,KeyError,TypeError,ValueError,RecursionError,OverflowError,OSError):
        raise ValueError('请选择同一题面的 Sentinel 作品报告或参考图库。示例和无效文件不能导入。') from None
    def key(r): return (r['model'],r['effort'],r['provider'],int(r['ts']))
    prior={key(r) for r in db.rows if r['kind']=='visual' and not r.get('error')}
    added=0
    for r in sorted(records,key=lambda item:item['ts']):
        if key(r) in prior: continue
        db.add(r)
        prior.add(key(r))
        added+=1
    return added

def sample():
    return render([dict(svg=(ROOT/'demo'/f'pelican-{letter}.svg').read_text(encoding='utf8'),
                        model='手绘示例 '+letter.upper(),source='离线演示',provider='本地',version=VERSION)
                   for letter in 'ab'],demo=True)

def build(db,rows):
    return render([dict(r,svg=db.artwork(r['id'])) for r in rows])

def save(folder,html,*,demo=False):
    folder=Path(folder)/'画作报告'
    folder.mkdir(exist_ok=True)
    key=('示例' if demo else '鹈鹕骑自行车')+datetime.now().strftime('-%Y%m%d-%H%M%S-')+secrets.token_hex(3)
    target=folder/(key+'.html')
    target.write_text(html,encoding='utf8')
    return target
