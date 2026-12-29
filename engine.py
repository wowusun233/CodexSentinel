"""Dubias inference and isolated runs. No credentials or raw CLI events in records."""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import time
import api_probe
import benchmark
import pelican
import client

ROOT = Path(__file__).resolve().parent
BUNDLED = ROOT/'bank'/'data.bin'
def header(path,verify=False):
    with open(path,'rb') as f:
        size=struct.unpack('<I',f.read(4))[0]
        if not 0<size<2**20:
            raise ValueError
        data=json.loads(f.read(size))
        if verify and hashlib.file_digest(f,'sha256').hexdigest()!=data['files']['shared_detector.bin']['sha256']:
            raise ValueError
        return data

def normalize(name):
    return re.sub('[._ -]','',name.strip().lower().split('/')[-1])

def model_key(name,models):
    byname={normalize(k):k for k in models}
    for k in (name,re.sub(r'-\d{4}-\d{2}-\d{2}$','',name)):
        clean=normalize(k)
        if clean in byname:
            return byname[clean]
        if clean=='gpt61sol' and 'gpt-6-astra' in models:
            return 'gpt-6-astra'
    return ''

def close_versions(a,b):
    # Abstain on dates, near-minor revisions within a series or near-identical names.
    if a==b or not a or not b:
        return False
    def base(s):
        return re.sub(r'-(20\d\d-?\d{2}-?\d{2}|\d{4}|preview|latest)$','',s)
    if base(a)==base(b):
        return True
    p,q=(re.match(r'^(.+?-\d+)\.(\d+)(-.+)?$',s) for s in (a,b))
    return bool(p and q and (p[1],p[3])==(q[1],q[3]) and abs(int(p[2])-int(q[2]))<=1)

class Bank:
    def __init__(self,folder):
        self.cache=Path(folder)/'reference.bin'
        self.loaded=None
        self.select(BUNDLED)
        if self.cache.exists():
            try:
                if header(self.cache,True)['built_at']>=self.version:
                    self.select(self.cache)
            except Exception:
                pass

    def select(self,path):
        info=header(path)
        self.models=[r['id'] for r in info['models']]
        self.version=info['built_at']
        self.path=path
        self.loaded=None

    def detector(self):
        if self.loaded is None:
            import lmfpd
            try:
                self.loaded=lmfpd.load(source=[],cache=self.path,ttl=float('inf'))
            except Exception:
                if self.path==BUNDLED:
                    raise RuntimeError('内置指纹库加载失败，请重新获取完整的程序。') from None
                self.select(BUNDLED)
                return self.detector()
        return self.loaded

    def update(self,cancel):
        import lmfpd
        try:
            with tempfile.TemporaryDirectory(dir=self.cache.parent,ignore_cleanup_errors=True) as tmp:
                path=Path(tmp)/'new.bin'
                d=lmfpd.load(cache=path)
                client.check(cancel)
                info=header(path,True)
                if not info['models'] or not d.analyze(json.loads((ROOT/'bank/check.json').read_bytes()))['results']:
                    raise ValueError
                if info['built_at']<=self.version:
                    return '已经是最新可用版本 · '+self.version[:10]
                os.replace(path,self.cache)
                self.select(self.cache)
                self.loaded=d
            return f'已更新至 {self.version[:10]}，共 {len(self.models)} 个模型'
        except client.Stopped:
            raise
        except Exception:
            raise RuntimeError('指纹库下载或校验失败，仍在使用原版本。请检查网络，或稍后重试。') from None

    def analyze(self,model,samples):
        import lmfpd
        # Retain only parsed integers, never free-text replies.
        clean=[]
        odd=False
        for s in samples:
            n=s['expected_count']
            values=lmfpd.parse_numbers(s['text'])[:n]
            if values and min(values)>=200:
                odd=True
            clean.append(dict(expected_count=n,text=', '.join(map(str,values))))
        a=self.detector().analyze(clean)
        pred=a['prediction']
        target=model_key(model,self.models)
        prob=a['probability']
        reliable=a['decision']=='scored' and prob is not None and prob>=.75 and not odd
        if odd:
            msg='数字全部集中于高位，样本分布异常，请换题复测。'
        elif a['decision']=='not_model':
            msg='数字排列异常，可能使用了工具。请重新取样。'
        elif a['decision']!='scored':
            msg='需要 3 份有效样本才能计算置信度。'
        elif not target:
            msg='预期模型未收录，候选仅供参考，无法验证模型身份。'
        elif not reliable:
            msg='置信度不足 75%，请换题复测。'
        elif target==pred:
            msg='本轮数字习惯与预期相符。'
        elif close_versions(target,pred):
            msg='相近版本容易混淆，请用同条件对照测试。'
        else:
            msg='本轮候选与预期不同，请在同一配置下复测。'
        return dict(version=self.version,prediction=pred,probability=prob,top=a['results'][:3],
                    valid=a['used_outputs'],decision=a['decision'],agrees=bool(target and target==pred),
                    known=bool(target),near=close_versions(target,pred),reliable=reliable,note=msg,
                    counts=[d['parsed_numbers'] for d in a['diagnostics']],samples=clean)

    def check_builtin(self):
        samples=json.loads((ROOT/'bank/check.json').read_bytes())
        return self.analyze('gpt-5.4',samples)

def context(model,effort,api=None):
    if api:
        ident=hashlib.sha256((api['url'].strip().rstrip('/')+'|'+api['protocol']).encode()).hexdigest()[:8]
        return dict(model=model,effort=effort,source='API',provider=ident)
    return dict(model=model,effort=effort,source='Codex',provider=client.provider())

def run(kind,target,bank,exe,api,cancel,progress,review=None,options=None):
    start=time.monotonic()
    options=options or {}
    is_bench=kind in ('bench','tools')
    if kind=='motion':
        import motion_report
        version=motion_report.VERSION
    else:
        version=pelican.VERSION if kind=='visual' else (benchmark.VERSION if is_bench else bank.version)
    result=dict(**target,kind=kind,ts=time.time(),version=version)
    if options.get('pair'): result['pair']=options['pair']
    models=[]
    def remember(name):
        if re.fullmatch(r'[\w./:-]{1,96}',name) and name not in models:
            models.append(name)
    def ask(prompt,files=None,diag=None):
        client.check(cancel)
        if api:
            return api_probe.ask(api['url'],api['key'],target['model'],target['effort'],api['protocol'],prompt,cancel,remember)
        if diag is not None:
            return client.ask_cli(exe,target['model'],target['effort'],prompt,files,cancel,remember,is_bench,diag=diag)
        return client.ask_cli(exe,target['model'],target['effort'],prompt,files,cancel,remember,is_bench)
    try:
        if kind=='motion':
            client.check(cancel)
            progress('正在独立空目录中生成鹈鹕骑行动画…')
            try: result.update(motion_report.run(exe,target,cancel))
            except ValueError as exc: raise RuntimeError(str(exc)) from None
        elif kind=='visual':
            result.update(pelican.run(ask,progress))
        elif is_bench:
            result.update(benchmark.run(ask,progress,level=options.get('level',0),
                context_level=options.get('context_level',2),seed=options.get('seed'),tools_only=kind=='tools'))
        elif kind=='token':
            result.update(api_probe.probe(api['url'],api['key'],target['model'],target['effort'],api['protocol'],cancel,progress))
            result['version']='Dubias tokenizer · 2026-12'
        elif kind=='review':
            result.update(bank.analyze(target['model'],review['samples']))
            result.pop('samples',None)
            result['original']=review['ts']
        else:
            import lmfpd
            bank.detector()
            samples=[]
            for i,question in enumerate(lmfpd.generate_challenges(3),1):
                progress(f'正在采集指纹样本   {i} / 3')
                samples.append({'text':ask(question['prompt']),'expected_count':question['expected_count']})
            progress('正在本机比对 Dubias 参考库')
            result.update(bank.analyze(target['model'],samples))
    except RuntimeError as exc:
        result['error']=str(exc)
    except client.Stopped:
        raise
    except Exception as exc:
        result['error']=f'检测未完成（{type(exc).__name__}）。请运行设置中的离线自检。'
    if kind!='motion' or 'reply' not in result: client.check(cancel)
    result.setdefault('seconds',round(time.monotonic()-start,1))
    result.setdefault('reported',', '.join(models))
    return result
