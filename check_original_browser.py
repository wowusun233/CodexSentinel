"""Optional Chrome smoke test. Only locally authored test fixtures are executed."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import motion_report
from test_motion_report import job

EXAMPLE="""<!doctype html>
<html lang="zh">
<meta charset="utf-8">
<body onload="play()">
<svg viewBox="0 0 110 110"><defs><circle id="wheel" cx="55" cy="55" r="40"/></defs></svg>
<script>
function play(){
  const canvas=document.querySelector('svg')
  canvas.innerHTML+='<use href="#wheel" fill="teal"/>'
  if(canvas.querySelector('use').getBBox().width===80){
    document.body.dataset.rendered='yes'
    parent.postMessage('test-rendered','*')
  }
}
</script></body></html>"""

# Observe two distinct frames and simulate the save button without writing a download.
OBSERVER="""<script>
const ready=new Set()
addEventListener('message',async event=>{
  if(event.data!=='test-rendered')return
  ready.add(event.source)
  if(ready.size!==2)return
  const choice=[...document.querySelectorAll('button')].find(b=>b.textContent==='下载原作')
  let blob
  URL.createObjectURL=b=>{blob=b;return 'blob:test'}
  HTMLAnchorElement.prototype.click=()=>{}
  choice.click()
  const expected=document.querySelector('meta#expected').content
  const got=btoa(String.fromCharCode(...new Uint8Array(await blob.arrayBuffer())))
  if(got===expected)document.body.dataset.verified='yes'
})
</script>"""

def main():
    chrome=Path(sys.argv[1] if len(sys.argv)>1 else r'C:\Program Files\Google\Chrome\Application\chrome.exe')
    if not chrome.is_file(): raise SystemExit('Pass a local Chrome executable path.')
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root=Path(folder)
        rows=[motion_report.validate(job(e=level,body=EXAMPLE)) for level in ('low','ultra')]
        direct=motion_report.save_original(root,EXAMPLE,rows[0])
        pair=motion_report.render(rows)
        assert direct.read_bytes()==EXAMPLE.encode('utf-8')
        meta='<meta id="expected" content="'+motion_report.b64(EXAMPLE)+'">'
        report=root/'comparison.html'
        report.write_text(pair.replace('</head>',meta+OBSERVER+'</head>',1),encoding='utf8')
        for i,(page,key) in enumerate([(direct,b'data-rendered="yes"'),(report,b'data-verified="yes"')]):
            args=[str(chrome),'--headless=new','--disable-background-networking','--disable-sync',
                  '--no-first-run','--no-default-browser-check','--disable-extensions','--disable-gpu',
                  '--user-data-dir='+str(root/str(i)),'--virtual-time-budget=2500','--dump-dom',page.as_uri()]
            proc=subprocess.run(args,capture_output=True,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
            if proc.returncode or key not in proc.stdout:
                raise AssertionError((page.name,proc.returncode,len(proc.stdout),proc.stderr[-350:]))
    print('PASS Chrome: direct dynamic SVG, two comparison frames, identical HTML download bytes')

if __name__=='__main__':main()
