"""Opt-in local QA for saved HTML only. No Codex calls, API key or external server."""
from http.server import HTTPServer, BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from threading import Thread, Event

from build_motion_gallery import collect, report, runs
from motion_safety import frame

# Test-only observer attached to disposable copies, never to distributed sources.
OBSERVER=r"""
;(()=>{
  const send=what=>parent.postMessage({ticket:'QA',what},'*')
  addEventListener('error',()=>send('error'))
  addEventListener('unhandledrejection',()=>send('rejection'))
  addEventListener('securitypolicyviolation',()=>send('csp'))
  function state(){
    let snapshot=[]
    for(const n of document.querySelectorAll('svg, svg *')){
      if(!n.getCTM)continue
      const m=n.getCTM()
      if(!m)continue
      const s=getComputedStyle(n)
      snapshot.push([m.a,m.b,m.c,m.d,m.e,m.f,s.opacity,s.strokeDashoffset,s.d,n.getAttribute('d'),n.getAttribute('transform')])
    }
    return JSON.stringify(snapshot)
  }
  addEventListener('load',()=>setTimeout(()=>{
    const start=state()
    setTimeout(()=>{
      const visible=Array.from(document.querySelectorAll('svg')).some(n=>{
        const r=n.getBoundingClientRect()
        return r.width>0&&r.height>0&&n.querySelector('path,rect,circle,ellipse,line,use,polygon,polyline')
      })
      send(!visible?'empty':start!==state()?'moving':'stationary')
    },430)
  },155))
})();"""

PAGE=r"""<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
content="default-src 'none'; frame-src 'self' about:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'">
<style>iframe{width:1088px;height:680px;transform:scale(.27);transform-origin:top left;position:absolute;top:0;border:0}</style></head><body><script>
const frames=FRAMES, ids=new Map(), results=frames.map(()=>[])
let finished=0
function next(at){
 if(at>=frames.length)return
 const f=document.createElement('iframe')
 f.setAttribute('sandbox','allow-scripts')
 f.style.left=(at%2*300)+'px'
 f.srcdoc=new TextDecoder().decode(Uint8Array.from(atob(frames[at]),c=>c.charCodeAt(0)))
 document.body.append(f)
 void f.offsetWidth
 const id=f.contentWindow
 ids.set(id,{at,f,alarm:setTimeout(()=>finish(id,'timeout'),6500)})
}
function finish(id,state){
 if(!ids.has(id))return
 const {at,f,alarm}=ids.get(id)
 clearTimeout(alarm)
 results[at].push(state)
 ids.delete(id);f.remove();finished++
 if(finished===frames.length){
   fetch(location.pathname,{method:'POST',body:JSON.stringify(results)})
 }else next(at+2)
}
addEventListener('message',e=>{
 if(e.data?.ticket!=='QA'||!ids.has(e.source))return
 const {at}=ids.get(e.source)
 const state=e.data.what
 if(['moving','stationary','empty'].includes(state))finish(e.source,state)
 else if(['error','rejection','csp'].includes(state)&&results[at].length<4)results[at].push(state)
})
next(0);next(1)
</script></body></html>"""

def main():
    if sys.argv[1:2]!=['--check-saved']: raise SystemExit('Pass --check-saved to inspect local samples.')
    rows=collect()[0]
    if len(sys.argv)>2:rows=rows[int(sys.argv[2]):int(sys.argv[3])]
    if not rows: raise SystemExit('No samples')
    frames=[]
    for w in rows:
        src=frame(w['svg']).replace('</script>',OBSERVER+'</script>',1)
        frames.append(report.b64(src))
    body=PAGE.replace('FRAMES',json.dumps(frames)).encode()
    token='/'+secrets.token_hex(24)
    result=[]
    done=Event()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            if self.path!=token:return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=UTF-8')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            if self.path!=token or self.headers.get('Origin')!=origin:return self.send_error(403)
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<32000:return self.send_error(400)
            result.extend(json.loads(self.rfile.read(length)))
            self.send_response(204)
            self.end_headers()
            done.set()
    chrome=Path(os.environ['ProgramFiles'])/'Google'/'Chrome'/'Application'/'chrome.exe'
    with HTTPServer(('127.0.0.1',0),Handler) as server, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        origin='http://127.0.0.1:'+str(server.server_port)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        info=subprocess.STARTUPINFO()
        info.dwFlags|=subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow=subprocess.SW_HIDE
        process=subprocess.Popen([str(chrome),'--headless','--disable-background-networking',
                '--disable-extensions','--disable-sync','--no-first-run','--no-default-browser-check',
                '--disable-gpu','--renderer-process-limit=3','--window-size=900,540',
                '--disable-background-timer-throttling','--disable-renderer-backgrounding',
                '--user-data-dir='+tmp,origin+token],startupinfo=info,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            if not done.wait(25+len(rows)*2):raise SystemExit('No response from Chrome')
        finally:
            if process.poll() is None:process.terminate()
            process.wait(timeout=8)
            server.shutdown()
            thread.join(timeout=2)
    if len(result)!=len(rows): raise SystemExit('Incomplete results')
    print('Tested',len(rows),'movement observed',sum('moving' in v for v in result))
    path=runs.FOLDER/'playback-checks.txt'
    records=json.loads(path.read_bytes()) if path.is_file() else {}
    for w,status in zip(rows,result):
        if not isinstance(status,list) or not status or not all(t in (
                'moving','stationary','empty','error','csp','rejection','timeout') for t in status):
            raise ValueError('Unexpected observation')
        records[w['html_sha256']]=status
        if status!=['moving']:print(w['model'],w['effort'],status)
    pending=path.with_suffix('.partial')
    pending.write_text(json.dumps(records,sort_keys=True,indent=2),encoding='utf8')
    pending.replace(path)
    if any(v!=['moving'] for v in result):raise SystemExit(1)

if __name__=='__main__':main()
