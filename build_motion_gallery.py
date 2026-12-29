"""Publish saved samples offline. This script never starts a model session."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
import importlib
import sys
import time

import motion_run as runs
import motion_report as report

OUT=runs.ROOT/'release'/'animations'

def collect():
    levels=runs.inventory()
    evidence=runs.FOLDER/'playback-checks.txt'
    playback=json.loads(evidence.read_bytes()) if evidence.is_file() else {}
    expected=[(model,e) for e in ('medium','low','high','xhigh','max','ultra','persistent')
              for model in runs.MODELS if e in levels.get(model,())]
    rows,errors,missing,seen=[],[],[],set()
    for i,(m,e) in enumerate(expected,1):
        dest=runs.destination(m,e)
        if not dest.is_file():
            missing.append((m,e))
            continue
        r=json.loads(dest.read_bytes())
        if (m,e)!=(r['model'],r['effort']): raise ValueError('Unexpected test identity')
        try:
            row=report.validate(r)
        except ValueError as ex:
            original={k:r.get(k) for k in report.FIELDS if k!='id'}
            original['error']=str(ex)
            retry=runs.retry_path(m,e)
            if not retry.is_file():
                errors.append(dict(model=m+' / '+e,error=str(ex),first=original))
                continue
            again=json.loads(retry.read_bytes())
            if (m,e)!=(again['model'],again['effort']): raise ValueError('Unexpected retry identity')
            try:
                row=report.validate(again)
            except ValueError as exc:
                errors.append(dict(model=m+' / '+e,error='首轮及补测均未交付可用作品。'+str(exc),first=original,
                                   retry={k:again.get(k) for k in report.FIELDS if k!='id'}))
                continue
            row.update(attempt=2,first_run_id=original['run_id'],first_failure=original)
            if original.get('run_id'): seen.add(original['run_id'])
        if row['run_id'] in seen: raise ValueError('测试目录编号重复。')
        seen.add(row['run_id'])
        row['playback']=playback.get(row['html_sha256'])
        row['id']='R'+str(i).zfill(2)
        rows.append(row)
    return rows,errors,missing

def write(dest,content):
    dest.parent.mkdir(exist_ok=True,parents=True)
    tmp=dest.with_suffix('.partial')
    tmp.write_text(content,encoding='utf8',newline='\n')
    tmp.replace(dest)

def publish():
    rows,errors,missing=collect()
    print(len(rows),'accepted',sum(r['animated'] for r in rows),'animations,',len(missing),'pending,',
          [(r['model'],r['error']) for r in errors],flush=True)
    if not rows:return False
    page=report.render(rows,library=True,failures=errors,planned=len(rows)+len(errors)+len(missing))
    write(OUT/'Pelican-animations.html',page)
    write(runs.ROOT/'qa-pelican'/'Pelican-gallery.html',page)
    medium=[r for r in rows if r['effort']=='medium']
    if len(medium)==len(runs.MODELS):
        write(OUT/'Pelican-medium.html',report.render(medium,library=True))
    if not missing:
        manifest=json.dumps(dict(prompt=runs.PROMPT,version=runs.VERSION,
            note='模型和强度为请求值。Codex CLI 会附带内置指令和环境信息。仅首次失败可补测一次，补测记录附 first_failure。',
            works=[{k:v for k,v in r.items() if k!='svg'} for r in rows],failures=errors),
            ensure_ascii=False,indent=2)
        write(OUT/'manifest.json',manifest)
        tmp=OUT/'Pelican-animations.zip.partial'
        with ZipFile(tmp,'w',ZIP_DEFLATED) as z:
            for r in rows:
                z.writestr(r['model']+'/'+r['effort']+'.html',report.render([r]))
            z.writestr('manifest.json',manifest)
            z.writestr('Pelican-animations.html',page)
        tmp.replace(OUT/'Pelican-animations.zip')
    return not missing

if __name__=='__main__':
    stamp=None
    while True:
        current=sorted((str(p),p.stat().st_mtime_ns) for p in [*runs.FOLDER.rglob('*.json'),
            *runs.FOLDER.glob('playback-checks.txt'),
            runs.ROOT/'motion_template.html',runs.ROOT/'motion_safety.py'])
        if stamp!=current:
            importlib.reload(report.safety)
            if publish(): break
            stamp=current
        if '--watch' not in sys.argv: break
        time.sleep(10)
