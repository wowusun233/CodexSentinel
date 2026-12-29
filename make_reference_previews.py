"""Reproduce the audited reference gallery thumbnails locally, without account access."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

ROOT=Path(__file__).resolve().parent
# Historical, byte-for-byte audited preview input, independent of new reports.
REPORT=ROOT/'archive/Pelican-animations.html'
TARGET=ROOT/'reference/animation-previews'
AUDITED='eebd8cf15e41e5c7af675eaa90c56c0795acdc54a356f07c88a462559b42b54d'
W,H=272,170
REFERENCE_COUNT=51
# Observed partial paint (only a flat background) sampled just 47 colors.
MIN_COLORS=140

PAGE="""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src 'self' about:; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'">
<style>* {margin:0;padding:0;border:0}html,body{overflow:hidden}body{width:816px;background:white}
main{display:grid;grid-template-columns:repeat(3,272px);grid-template-rows:repeat(3,170px)}
article{width:272px;height:170px;overflow:hidden}
iframe{display:block;transform-origin:0 0;transform:scale(.25);width:1088px;height:680px}
aside{display:flex;height:22px}i{width:40px;background:#ffa900}</style>
<main></main><aside></aside>
<script>
const items=FRAMES,windows=new Map();
addEventListener('message',e=>{
 const rec=windows.get(e.source);
 if(rec&&e.data?.type==='pelican:issue'){rec.bad=true;rec.mark.style.background='#ff0088'}
});
for(const encoded of items){
 const slot=document.createElement('article'),f=document.createElement('iframe'),mark=document.createElement('i');
 document.querySelector('main').append(slot);
 document.querySelector('aside').append(mark);
 f.setAttribute('sandbox','allow-scripts');
 f.setAttribute('referrerpolicy','no-referrer');
 f.setAttribute('allow',"camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'");
 const rec={mark,bad:false};
 f.onload=()=>{if(!rec.bad)mark.style.background='#00cc44'};
 f.srcdoc=new TextDecoder().decode(Uint8Array.from(atob(encoded),c=>c.charCodeAt(0)));
 slot.append(f);windows.set(f.contentWindow,rec);
}
</script>"""

def items():
    payload=re.search('<meta id="payload" content="([a-zA-Z0-9+/=]+)"',REPORT.read_text(encoding='utf8'))
    works=json.loads(base64.b64decode(payload[1],validate=True))['works']
    if len(works)!=REFERENCE_COUNT or len({w['html_sha256'] for w in works})!=len(works):
        raise ValueError('Wrong reference set')
    signature=hashlib.sha256(''.join(w['html_sha256']+w['frame64'] for w in works).encode('ascii')).hexdigest()
    if signature!=AUDITED: raise ValueError('Unreviewed artwork or frame changes')
    for w in works:
        if hashlib.sha256(base64.b64decode(w['source64'],validate=True)).hexdigest()!=w['html_sha256']:
            raise ValueError('Mismatched source hash')
        f=base64.b64decode(w['frame64'],validate=True)
        if any(v not in f for v in [b'Content-Security-Policy',b"default-src 'none'",b"connect-src 'none'"]):
            raise ValueError('Missing isolation policy')
    return works

def capture(chrome,works):
    with tempfile.TemporaryDirectory(prefix='sentinel-local-snapshot-',ignore_cleanup_errors=True) as folder:
        root=Path(folder)
        page=root/'index.html'
        page.write_text(PAGE.replace('FRAMES',json.dumps([w['frame64'] for w in works])),encoding='utf8')
        shot=root/'screen.png'
        cmd=[str(chrome),'--headless=new','--no-first-run','--no-default-browser-check',
             '--disable-background-networking','--disable-component-update','--disable-default-apps',
             '--disable-extensions','--disable-sync','--no-pings','--disable-gpu','--disable-breakpad',
             '--host-resolver-rules=MAP * ~NOTFOUND','--proxy-server=http://127.0.0.1:1',
             '--proxy-bypass-list=<-loopback>','--disable-client-side-phishing-detection',
             '--renderer-process-limit=3',
             '--force-device-scale-factor=2','--hide-scrollbars','--window-size=816,532',
             '--user-data-dir='+str(root/'profile'),
             '--screenshot='+str(shot),page.as_uri()]
        result=subprocess.run(cmd,cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW,timeout=70)
        if result.returncode or not shot.is_file():
            raise RuntimeError(result.stderr[-1000:].decode('utf8','replace'))
        screen=QImage(str(shot))
        scale=screen.width()//(3*W)
        if scale not in (1,2) or (screen.width(),screen.height())!=(816*scale,532*scale):
            raise RuntimeError(f'Screenshot size {screen.width()}x{screen.height()}')
        retry=[]
        for i,w in enumerate(works):
            health=screen.pixelColor((40*i+20)*scale,520*scale).name()
            if health!='#00cc44' and not (health=='#ff0088' and 'error' in w['playback']):
                raise RuntimeError(f"Frame {w['model']} {w['effort']} status {health}")
            image=screen.copy(i%3*W*scale,i//3*H*scale,W*scale,H*scale)
            if scale==2: image=image.scaled(W,H,Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
            if colors(image)<MIN_COLORS:
                retry.append(w)
                continue
            if not image.save(str(TARGET/(w['html_sha256']+'.png')),'PNG'):
                raise RuntimeError('PNG write failed')
        return retry

def colors(im):
    if (im.width(),im.height())!=(W,H): return 0
    return len({im.pixel(x,y) for x in range(10,W-10,3) for y in range(8,H-8,3)})

def verify(works):
    unique=set()
    counts=[]
    for w in works:
        path=TARGET/(w['html_sha256']+'.png')
        im=QImage(str(path))
        if (im.width(),im.height())!=(W,H): raise RuntimeError('Missing or mis-sized image '+path.name)
        counts.append(colors(im))
        if counts[-1]<MIN_COLORS: raise RuntimeError('Blank or incomplete artwork: '+path.name)
        unique.add(hashlib.sha256(path.read_bytes()).digest())
    if len(unique)!=len(works): raise RuntimeError('Identical captures')
    print(len(works),'distinct',W,'x',H,'thumbnails. Minimum sampled colors:',min(counts))

def main():
    works=items()
    chrome=next(Path(os.environ[key])/'Google/Chrome/Application/chrome.exe'
        for key in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if key in os.environ
        and (Path(os.environ[key])/'Google/Chrome/Application/chrome.exe').is_file())
    TARGET.mkdir(exist_ok=True,parents=True)
    todo=[w for w in works if colors(QImage(str(TARGET/(w['html_sha256']+'.png'))))<MIN_COLORS]
    for batch in (6,3,1,1):
        retry=[]
        for start in range(0,len(todo),batch):
            retry.extend(capture(chrome,todo[start:start+batch]))
            print('Captured',min(len(todo),start+batch),'of',len(todo),'retry',len(retry),flush=True)
        todo=retry
        if not todo: break
    verify(works)

if __name__=='__main__': main()
