"""Turn already generated reference works into a portable, offline gallery."""
import json
from zipfile import ZipFile,ZIP_DEFLATED
from pathlib import Path
from make_reference_set import MODELS,FOLDER
from generate_matrix import artifact,levels
import pelican

def collect():
    drawings=[]
    failures=[]
    missing=[]
    expected=[(m,e) for m in MODELS for e in levels(m)]
    for n,(model,effort) in enumerate(expected,1):
        path=artifact(model,effort)
        if not path.is_file():
            missing.append((model,effort))
            continue
        try: r=json.loads(path.read_bytes())
        except ValueError:
            missing.append((model,effort))
            continue
        assert r['model']==model and r['effort']==effort
        if r.get('error'):
            failures.append(dict(model=model+' / '+effort,error=r['error']))
        else:
            r['id']='R'+str(n).zfill(2)
            drawings.append(r)
    return drawings,failures,missing

def main():
    drawings,failures,missing=collect()
    print('Drawings',len(drawings),'failures',failures,'pending',len(missing))
    if not drawings: return
    folder=Path('release')/'static'
    folder.mkdir(exist_ok=True,parents=True)
    page=pelican.render(drawings,library=True,failures=failures)
    for dest in [folder,Path('qa-pelican')]:
        dest.mkdir(exist_ok=True)
        tmp=dest/'Pelican-gallery.partial'
        tmp.write_text(page,encoding='utf8')
        tmp.replace(dest/'Pelican-gallery.html')
    medium=[r for r in drawings if r['effort']=='medium']
    if len(medium)==len(MODELS):
        (folder/'Pelican-medium.html').write_text(pelican.render(medium,library=True),encoding='utf8')
    if not missing:
        with ZipFile(folder/'Pelican-SVG.zip','w',ZIP_DEFLATED) as z:
            for r in drawings:
                z.writestr(r['model']+'/'+r['effort']+'.svg',pelican.sanitize(r['svg']))
            z.writestr('metadata.json',json.dumps(dict(prompt=pelican.PROMPT,
                       works=[{k:v for k,v in r.items() if k!='svg'} for r in drawings],
                       failures=failures),ensure_ascii=False,indent=2))
        print('Finished',len(page),'characters')
if __name__=='__main__': main()
