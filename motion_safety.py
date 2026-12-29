"""Locate original artwork in a model reply and build a comparison-only copy.

Extraction is a text operation. It neither sanitizes markup nor runs scripts.
"""
import re


_FENCE = re.compile(
    r'^[ \t]*(\x60{3,}|~{3,})[^\r\n]*\r?\n(.*?)\r?\n[ \t]*\1[ \t]*(?=\r?$)',
    re.M | re.S,
)
_TAG = re.compile(r'<!doctype\s+html\b|<[a-zA-Z][\w:.-]*(?=[\s/>]|$)', re.I)
_DOCUMENT = re.compile(r'<!doctype\s+html\b|<html(?=[\s/>]|$)', re.I)
_PROLOG = re.compile(r'(?:[\s\ufeff]|<!--.*?-->|<\?xml\s.*?\?>)*', re.I | re.S)
_END = re.compile(r'</[\w:.-]+\s*>')
# An HTML string inside a script or comment does not end the outer page.
_BOUNDARIES = re.compile(
    r'<!--.*?-->|<(script|style|textarea|title)\b[^>]*>.*?</\1\s*>|(?P<close></html\s*>)',
    re.I | re.S,
)


def _candidate(text: str):
    """Rank full pages ahead of fragments, preserving whitespace within source."""
    start = _PROLOG.match(text).end()
    first = _TAG.search(text, start)
    if not first:
        return None
    if first.start() != start:
        # A preamble may itself mention an element, e.g. "使用 <svg> 绘制".
        line = text[text.rfind('\n', 0, first.start())+1:first.start()]
        if line.strip() and first[0].lower() not in ('<script', '<style'):
            first = _DOCUMENT.search(text, first.start()) or first
        text = text[first.start():]
        start = 0
    document = bool(_DOCUMENT.match(text, start))
    close = next((m for m in _BOUNDARIES.finditer(text, start) if m['close']), None) if document else None
    if close and _PROLOG.match(text, close.end()).end() != len(text):
        text = text[:close.end()]
    elif not close:
        # Preserve unfinished elements, including their text, in truncated replies.
        last = text.rfind('>')
        if last >= 0 and _PROLOG.match(text, last+1).end() != len(text):
            boundary = text.rfind('<', 0, last)
            if boundary >= 0 and (_END.match(text, boundary) or text[last-1:last] == '/'):
                text = text[:last+1]
    return (2 if close else 1 if document else 0), text


def extract(reply: str) -> str:
    """Extract one HTML page, inline fragment or standalone SVG without rewriting it."""
    if isinstance(reply, str):
        # Markdown fences inside a full page (e.g. in a <pre>) are part of the page.
        pos = _PROLOG.match(reply).end()
        if _DOCUMENT.match(reply, pos):
            return _candidate(reply)[1]
        blocks = [_candidate(m[2]) for m in _FENCE.finditer(reply)]
        choices = [item for item in blocks if item]
        if choices:
            return max(choices, key=lambda item: item[0])[1]
        item = _candidate(reply)
        if item:
            return item[1]
    raise ValueError('模型回复中没有找到 HTML 或 SVG 标签，无法提取网页。')


def detect_animation(html:str)->bool:
    return bool(re.search(r'<(?:animate|animateMotion|animateTransform|set)\b|@(?:-webkit-)?keyframes\b|'
                          r'\banimation(?:-name)?\s*:|\b(?:requestAnimationFrame|setInterval|setTimeout|animate)\s*\(',
                          html,re.I))

_CONTROLLER=r"""(()=>{
'use strict';
const now=performance.now.bind(performance);
let paused=INITIAL, since=now(), idle=0;
let announced=false;
function playbackIssue(){
  if(!announced){announced=true;parent.postMessage({type:'pelican:issue'},'*')}
}
for(const event of ['error','unhandledrejection','securitypolicyviolation']){
  addEventListener(event,playbackIssue)
}
try{performance.now=()=>(paused?since:now())-idle}catch{}
const raf=requestAnimationFrame.bind(window), caf=cancelAnimationFrame.bind(window);
const actions=new Map(), frozen=new Set(), timers=new Map();
const delay=setTimeout.bind(window),clear=clearTimeout.bind(window);
let serial=0;
function schedule(id,t){
  t.since=now();
  t.native=delay(()=>{
    if(!timers.has(id))return;
    if(t.repeat){t.left=t.ms;schedule(id,t)}else timers.delete(id);
    t.fn.apply(window,t.args);
  },t.left);
}
for(const name of ['setTimeout','setInterval']){
  window[name]=(fn,ms=0,...args)=>{
    if(typeof fn!=='function')return 0;
    const id=++serial,t={fn,args,ms,left:ms,repeat:name==='setInterval'};
    timers.set(id,t);
    if(!paused)schedule(id,t);
    return id;
  };
}
window.clearInterval=window.clearTimeout=id=>{
  const t=timers.get(id);if(t)clear(t.native);timers.delete(id);
};
function start(id,a){
  a.native=raf(t=>{
    if(!actions.has(id))return;
    if(paused){a.native=0;return}
    actions.delete(id);
    a.fn.call(window,Math.max(0,t-idle));
  });
}
window.requestAnimationFrame=fn=>{
  const id=++serial,a={fn,native:0};
  actions.set(id,a);if(!paused)start(id,a);
  return id;
};
window.cancelAnimationFrame=id=>{
  const a=actions.get(id);if(a)caf(a.native);actions.delete(id);
};
function sync(){
  if(paused){
    for(const a of document.getAnimations?.()||[]){
      if(a.playState==='running'){frozen.add(a);a.pause()}
    }
  }else{
    for(const a of frozen){if(a.playState==='paused')a.play()}
    frozen.clear();
  }
  for(const svg of document.querySelectorAll('svg')){
    if(svg.ownerSVGElement)continue;
    if(paused)svg.pauseAnimations?.();else svg.unpauseAnimations?.();
  }
}
addEventListener('message',e=>{
  if(e.source!==parent)return;
  const type=e.data?.type;
  if(type==='pelican:pause'&&!paused){
    paused=true;since=now();
    for(const t of timers.values()){
      clear(t.native);t.left=Math.max(0,t.left-(since-t.since));
    }
    sync();
  }else if(type==='pelican:play'&&paused){
    paused=false;idle+=now()-since;sync();
    for(const [id,a] of actions){if(!a.native)start(id,a)}
    for(const [id,t] of timers)schedule(id,t);
  }
});
for(const name of ['DOMContentLoaded','load'])addEventListener(name,()=>{if(paused)sync()});
})();"""


_OPENING = re.compile(r'<(?:html|head)(?=[\s/>])(?:"[^"]*"|\'[^\']*\'|[^>"\'])*>', re.I)
_DOCTYPE = re.compile(r'<!doctype\s+html\b[^>]*>', re.I)
_SVG = re.compile(r'<svg(?=[\s/>]|$)', re.I)


def frame(html: str, paused=False) -> str:
    """Insert playback controls only into the comparison iframe's srcdoc copy."""
    control = _CONTROLLER.replace('INITIAL', 'true' if paused else 'false')
    header = '<script>' + control + '</script>'
    start = _PROLOG.match(html).end()
    if _SVG.match(html, start):
        fit = '<style>body{margin:0}body>svg{display:block;max-width:100%;max-height:100vh;margin:auto}</style>'
        return '<!doctype html><html><head>' + header + fit + '</head><body>' + html + '</body></html>'
    doctype = _DOCTYPE.match(html, start)
    if doctype:
        start = _PROLOG.match(html, doctype.end()).end()
    for _ in range(2):
        tag = _OPENING.match(html, start)
        if not tag:
            break
        start = _PROLOG.match(html, tag.end()).end()
        if tag[0][:5].lower() == '<head':
            break
    return html[:start] + header + html[start:]
