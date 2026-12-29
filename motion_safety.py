"""Validate a generated animation and wrap it for an opaque-origin iframe.

Only pass frame() to srcdoc on an iframe with sandbox="allow-scripts". The
document must never be opened as a top-level page or inserted into the host DOM.
"""
import json
import re
import secrets
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

_SHAPES=set('path circle rect ellipse polygon polyline line'.split())
_SMIL=set('animate animatetransform animatemotion set'.split())
_SVG=_SHAPES|_SMIL|set(('svg g defs title desc use symbol style script clippath mask marker pattern '
                         'lineargradient radialgradient stop mpath filter fegaussianblur feoffset '
                         'feblend fecolormatrix fecomposite fedropshadow femerge femergenode feflood '
                         'text tspan textpath').split())
_BODY=set(('html head body title meta div span main p br section article header footer h1 h2 h3 '
           'figure figcaption strong em b i small style script canvas button label input '
           'aside output code kbd ul li hr select option optgroup').split())
_VOID={'br','hr','meta','input'}
_UNUSED=set(('src srcset ping contenteditable formaction action background poster download referrerpolicy '
             'nonce sandbox integrity is codebase autofocus http-equiv crossorigin').split())
_XMLNS={'xmlns':'http://www.w3.org/2000/svg','xmlns:xlink':'http://www.w3.org/1999/xlink'}
_SIMPLE_ID=re.compile(r'#[\w:.-]{1,128}')
_LOCAL=re.compile(r"""url\s*\(\s*(['"]?)#[\w:.-]{1,128}\1\s*\)""",re.I)
_FENCE=re.compile(r'(?:^|\n)[ \t]*\x60{3,}[ \t]*(?:html5?|svg|xml)?[ \t]*\r?\n(.*?)\r?\n[ \t]*\x60{3,}',re.S|re.I)
_ROOT=re.compile(r'<(?:html|svg)(?=[\s/>])',re.I)
_HAZARD=re.compile(
    r'\b(?:fetch|sendBeacon|XMLHttpRequest|WebSocket|WebTransport|EventSource|RTCPeerConnection|'
    r'Worker|SharedWorker|importScripts|import|export|eval|(?-i:Function)|constructor|__proto__|'
    r'location|locationbar|navigation|history|documentURI|(?-i:URL)|URLSearchParams|navigator|parent|top|'
    r'opener|frames|globalThis|self|postMessage|messageChannel|BroadcastChannel|localStorage|'
    r'sessionStorage|indexedDB|cookie|open|close|print|alert|prompt|confirm|requestFullscreen|'
    r'innerHTML|outerHTML|insertAdjacentHTML|write|writeln|srcdoc|src|href|baseURI|'
    r'createObjectURL|Blob|FileReader|atob|btoa|fromCharCode|fromCodePoint|Object\.getPrototypeOf|'
    r'WebAssembly|Reflect|Proxy|replaceState|pushState|DataTransfer)\b',
    re.I)

def _reject():
    raise ValueError('作品含外部资源、导航或不支持的主动内容，未加载。')

def _css(s):
    s=re.sub(r'/\*.*?\*/','',s,flags=re.S)
    if re.search(r'\\|@(?:import|font-face|namespace|document)|(?:image-set|expression|paint|src|image|url)\s*\(|(?:https?|data|file|blob|javascript):',_LOCAL.sub('',s),re.I):
        _reject()

_SVG_KEY=re.compile(r"""(?<=[,{])\s*(?:href|["'](?:xlink:)?href["'])\s*:\s*(["'])#[\w:.-]{1,128}\1(?=\s*[,}])""")
_PARAMS=re.compile(r'\bfunction(?:\s+[$\w]+)?\s*\(([$\w,\s]{1,400})\)')
_PATH_LITERAL=(r'\x60\s*<path\s+d="(?:[MLHVCSQTAZmlhvcsqtazEe+\-.,\s0-9]|'
               r'\$\{\s*[\w$+*%/.,\-\s]{1,100}\}){1,4096}"\s*/>\s*\x60')
_PATH_ASSIGN=re.compile(r'\.innerHTML(?=\s*=\s*(?:'+_PATH_LITERAL+
    r'|Array\.from\(\s*\{\s*length\s*:\s*\d{1,3}\s*\}\s*,\s*\([\w, ]+\)\s*=>\s*\{\s*'
    r'(?:const\s+\w+\s*=\s*[\w. +*/%-]+;\s*)?return\s+'+_PATH_LITERAL+
    r"""\s*;?\s*\}\s*\)\.join\(["']{2}\))\s*;)""")

_SHAPE_ASSIGN=re.compile(r"""\.innerHTML\s*\+?=\s*(?P<literal>\x60[^\x60\\]{0,16384}\x60|'[^'\\$\r\n]{0,16384}'|"[^"\\$\r\n]{0,16384}")\s*;""")
_ARRAY_ASSIGN=re.compile(
    r'\.innerHTML\s*\+?=\s*Array\.from\(\s*\{\s*length\s*:\s*[1-9]\d{0,2}\s*\}\s*,'
    r'\s*\(\s*[\w]+\s*,\s*[\w]+\s*\)\s*=>\s*(?P<literal>\x60[^\x60\\]{1,16384}\x60)'
    r"""\s*\)\s*\.join\(\s*(?:''|"")\s*\)\s*;""")
_SHAPE_ARG=re.compile(r'(?<=,)\s*\x60(?P<fragment>\s*<[^\x60\\$]{1,16384})\x60(?=\s*\))')
_CHILD_SLOT=re.compile(r'(?<=>)\s*\$\{\s*([a-zA-Z_]\w*)\s*\}\s*(?=</g>)')
_SLOT=re.compile(r'\$\{([a-zA-Z_0-9.+*/%,()\s-]{1,100})\}')
_GEOMETRY=set(('x y x1 y1 x2 y2 r rx ry cx cy width height opacity stroke-width stroke-opacity '
               'fill-opacity stroke-dasharray stroke-dashoffset').split())

def _shape_rules(fragment,rules):
    """Derive a closed schema for each template, without evaluating any script."""
    if any(part in fragment for part in ('&','<!','<?','xmlns','__slot__')): _reject()
    def slot(m):
        if _HAZARD.search(m[1]) or '/*' in m[1] or '//' in m[1]: _reject()
        if re.search(r'[\w.)]\s*\(',m[1]): _reject()
        depth=0
        for char in m[1]:
            depth+=(char=='(')-(char==')')
            if not 0<=depth<=12: _reject()
        if depth: _reject()
        return '__slot__'
    fragment=_SLOT.sub(slot,fragment)
    if '$' in fragment: _reject()
    try:
        root=ET.fromstring('<g>'+fragment+'</g>')
    except (ET.ParseError,ValueError,RecursionError):
        _reject()
    for i,node in enumerate(root.iter()):
        if i>256 or node.tag not in _SHAPES|{'g','use'}: _reject()
        if (node.text or '').strip() or (node.tail or '').strip(): _reject()
        if not i: continue
        attrs={}
        for key,raw in node.attrib.items():
            dynamic='__slot__' in raw
            value=raw.replace('__slot__','0')
            if key=='href' and node.tag=='use' and _SIMPLE_ID.fullmatch(value): kind='local'
            elif key in _GEOMETRY and re.fullmatch(r'[+\-.,\d\sEe%]+',value): kind='numbers'
            elif key in ('d','points') and re.fullmatch(r'[MLHVCSQTAZmlhvcsqtazEe+\-.,\s0-9]+',value): kind='path'
            elif key=='transform' and re.fullmatch(r'(?:(?:translate|rotate|scale|matrix|skewX|skewY)\([+\-.,\d\sEe]+\)\s*)+',value): kind='transform'
            elif dynamic: _reject()
            elif key in ('fill','stroke') and (re.fullmatch(r'#?[a-zA-Z0-9]{1,24}',value) or _LOCAL.fullmatch(value)): pass
            elif key in ('class','id','stroke-linecap','stroke-linejoin','fill-rule') and re.fullmatch(r'[\w -]+',value): pass
            else: _reject()
            attrs[key]=kind if dynamic else '='+value
        rule=(node.tag,attrs)
        if rule not in rules: rules.append(rule)
        if len(rules)>128: _reject()

def _js(s,rules):
    # A conservative preflight. The security boundary is the iframe sandbox
    # plus CSP, not source-text inspection. Never relax either for stored rows.
    if len(s)>120000: _reject()
    def shapes(m):
        _shape_rules(m['literal'][1:-1],rules)
        return '.svgShapes;'
    s,has_shapes=_SHAPE_ASSIGN.subn(shapes,s)
    if _ARRAY_ASSIGN.search(s):
        # Build schemas for literal fragments passed to a drawing helper.
        # The markup itself never leaves the model source. At runtime each
        # individual tile must match the same closed shape grammar.
        def fragment(m):
            _shape_rules(m['fragment'],rules)
            return "''"
        s,parts=_SHAPE_ARG.subn(fragment,s)
        def child(m):
            if not parts or _HAZARD.search(m[1]): _reject()
            return ''
        def tile(m):
            _shape_rules(_CHILD_SLOT.sub(child,m['literal'][1:-1]),rules)
            return '.svgTiles;'
        s,tiles=_ARRAY_ASSIGN.subn(tile,s)
        has_shapes+=tiles
    for namespace in _XMLNS.values():
        s=s.replace(namespace,'')
    # Inspect a copy only. A local SVG 'use' reference and a helper parameter
    # named parent are distinct from navigation and access to the embedding page.
    s=_SVG_KEY.sub('',s)
    # In the inspection copy only, distinguish an SVG <use> wired to a local
    # fragment from a URL assignment. Keep the ID expression under inspection.
    s=re.sub(r"""(\bconst\s+([\w$]+)\s*=\s*document\.createElementNS\(\s*[\w$]+\.namespaceURI\s*,\s*['"]use['"]\s*\)\s*;?\s*\2\.setAttribute\(\s*)['"]href['"](?=\s*,\s*['"]#['"]\s*\+\s*[\w$]+\s*\))""",
             r'\1"localFragment"',s)
    # A time-dependent local boolean used as a ternary condition does not
    # invoke Window.close(). Continue to reject calls and property access.
    if re.search(r'\bconst\s+close\s*=\s*[\w$]+\s*%\s*[\d.]+\s*[<>]=?\s*[\d.]+(?=\s|;|$)',s):
        s=re.sub(r'\bconst\s+close(?=\s*=)', 'const localBool',s)
        s=re.sub(r'(?<![\w$.])close(?=\s*\?\s*["\x27])','localBool',s)
    if any('parent' in [arg.strip() for arg in m[1].split(',')] for m in _PARAMS.finditer(s)):
        s=_PARAMS.sub(lambda m:re.sub(r'\bparent\b','svgParent',m[0]),s)
        s=re.sub(r'(?<![\w$.])parent(?=\.append(?:Child)?\s*\()', 'svgParent',s)
    s,paths=_PATH_ASSIGN.subn('.svgPaths',s)
    if paths: rules.append(('path',{'d':'path'}))
    if (_HAZARD.search(s)
        or re.search(r'\\(?:x|u)|(?:https?|data|file|javascript|blob):|(?:window|document|this)\s*\[|'
                       r'\bwhile\s*\(\s*(?:true|1)\s*\)|\bfor\s*\(\s*;\s*;\s*\)|'
                       r'(?:setTimeout|setInterval)\s*\(\s*["\x27\x60]',s,re.I)):
        _reject()
    return bool(paths or has_shapes)

class _Document(HTMLParser):
    def __init__(self,s):
        super().__init__(convert_charrefs=True)
        self.rows=[0]+[m.end() for m in re.finditer('\n',s)]
        self.stack=[]
        self.head=0
        self.html_start=0
        self.scripts=[]
        self.svg_paths=False
        self.shape_rules=[]
        self.shape_ids=set()
        self.root=None
        self.graphic=self.canvas=self.svg=False
        self.count=0
        self.declared=False

    def handle_decl(self,decl):
        if self.declared or self.root or not re.fullmatch('doctype\\s+html',decl,re.I): _reject()
        self.declared=True

    def unknown_decl(self,data): _reject()
    def handle_pi(self,data): _reject()
    def handle_comment(self,data):
        if '-->' in data or '--!>' in data: _reject()

    def handle_startendtag(self,tag,attrs):
        if tag not in _SVG or tag in ('script','style'):
            if tag not in _VOID: _reject()
        self.handle_starttag(tag,attrs)
        if tag not in _VOID: self.handle_endtag(tag)

    def handle_starttag(self,tag,attrs):
        self.count+=1
        if self.count>4500 or len(self.stack)>72 or len(attrs)>80: _reject()
        if not self.stack:
            if self.root or tag not in ('html','svg'): _reject()
            self.root=tag
        elif tag=='html': _reject()
        svg=tag=='svg' or 'svg' in self.stack
        if tag not in (_SVG if svg else _BODY): _reject()
        if tag in ('option','optgroup') and 'select' not in self.stack: _reject()
        if 'select' in self.stack and tag not in ('option','optgroup'): _reject()
        if self.stack and self.stack[-1] in ('title','desc','style','script'): _reject()
        line,col=self.getpos()
        start=self.rows[line-1]+col
        if tag=='html':
            self.html_start=start+len(self.get_starttag_text())
        if tag=='head':
            if self.stack!=['html'] or self.head or self.count!=2: _reject()
            self.head=start+len(self.get_starttag_text())
        if tag=='input' and (dict(attrs).get('type') or '').lower() not in ('range','checkbox','button','radio'):
            _reject()
        if tag=='script': self.scripts.append(start+7)
        if tag=='svg': self.svg=True
        if tag in _SHAPES: self.graphic=True
        if tag=='canvas': self.canvas=True
        if len(dict(attrs))!=len(attrs): _reject()
        for k,v in attrs:
            v=(v or '').strip()
            if k=='id' and tag in _SHAPES|{'g','symbol'} and _SIMPLE_ID.fullmatch('#'+v):
                self.shape_ids.add('#'+v)
            if not re.fullmatch('[a-z_:][a-z0-9_.:-]*',k) or k.startswith('on') or k in _UNUSED: _reject()
            if k in _XMLNS:
                if v!=_XMLNS[k]: _reject()
                continue
            if k in ('href','xlink:href'):
                if not svg or not _SIMPLE_ID.fullmatch(v): _reject()
            if k=='attributename' and (not re.fullmatch('[a-zA-Z][a-zA-Z0-9-]*',v)
                    or v.lower().startswith('on') or v.lower() in _UNUSED|{'href','style','id'}): _reject()
            if tag=='script' and k=='type' and v.lower() not in ('application/javascript','text/javascript','module'): _reject()
            if tag=='meta' and k not in ('charset','name','content'): _reject()
            if k=='style' or 'url' in v.lower() or '\\' in v: _css(v)
            if re.search(r'(?:https?|javascript|data|file|blob):|^//',v,re.I): _reject()
        if tag not in _VOID: self.stack.append(tag)

    def handle_endtag(self,tag):
        if not self.stack or self.stack.pop()!=tag: _reject()

    def handle_data(self,data):
        if not data.strip(): return
        if not self.stack: _reject()
        if self.stack[-1]=='style': _css(data)
        if self.stack[-1]=='script': self.svg_paths|=_js(data,self.shape_rules)

def _parse(s):
    d=_Document(s)
    try:
        d.feed(s)
        d.close()
    except (AssertionError,RecursionError,OverflowError):
        raise ValueError('HTML 或 SVG 格式无效。') from None
    if d.stack or not d.root:
        raise ValueError('HTML 或 SVG 未完整生成。')
    if not (d.graphic or (d.scripts and (d.svg or d.canvas))):
        raise ValueError('回复没有可展示的 SVG 或动画画布。')
    return d

def extract(reply:str)->str:
    if not isinstance(reply,str) or not reply or len(reply)>450000 or '\0' in reply:
        raise ValueError('作品为空或超过 45 万字符。')
    parts=[p for p in _FENCE.findall(reply) if _ROOT.search(p)]
    if len(parts)>1: raise ValueError('请只提供一份完整作品。')
    s=(parts[0] if parts else reply).strip().lstrip('\ufeff').strip()
    if not parts:
        # Keep simple prose outside the source. Never drop extra markup.
        first=s.find('<')
        if first>0 and '>' not in s[:first]: s=s[first:]
        last=s.rfind('>')
        if last>=0 and '<' not in s[last+1:]: s=s[:last+1]
    s=re.sub(r'^<\?xml\s[^?]*\?>\s*','',s,flags=re.I)
    if not s.lower().startswith(('<!doctype','<html','<svg','<!--')):
        raise ValueError('未找到完整 HTML 或 SVG 文档。')
    _parse(s)
    return s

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

_PATH_GUARD=r"""(()=>{
const descriptor=Object.getOwnPropertyDescriptor(Element.prototype,'innerHTML');
const [rules,ids]=SHAPE_RULES;
const local=new Set(ids);
const numbers=v=>v.trim().split(/[\s,]+/).every(x=>/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?%?$/.test(x)&&Number.isFinite(parseFloat(x)));
function matches(rule,v){
  if(rule[0]==='=')return v.replace(/\r\n?|\n|\t/g,' ')===rule.slice(1);
  if(rule==='local')return local.has(v);
  if(rule==='numbers')return numbers(v);
  if(rule==='path')return /^[MLHVCSQTAZmlhvcsqtazEe+\-.,\s0-9]+$/.test(v);
  if(rule!=='transform')return false;
  const part=/(?:translate|rotate|scale|matrix|skewX|skewY)\(([^()]*)\)\s*/y;
  let i=0;
  while(i<v.length){
    const m=part.exec(v);
    if(!m||!numbers(m[1]))return false;
    i=part.lastIndex;
  }
  return i>0;
}
function reject(){throw new TypeError('Expected local SVG geometry')}
function checked(value){
  if(value.length>65536||/[&\\\0]/.test(value))reject();
  // Both original SVG empty tags and browser-serialized open/close pairs
  // occur when the author uses +=. Parse the entire new value before writing.
  const tag=/<(\/?)([a-z]+)([^<>]*)>/y;
  const attribute=/\s+([a-z][a-z0-9-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/y;
  let pos=0,count=0;
  const stack=[];
  while(pos<value.length){
    if(/\s/.test(value[pos])){pos++;continue}
    tag.lastIndex=pos;
    const m=tag.exec(value);
    if(!m||++count>2048||stack.length>48)reject();
    pos=tag.lastIndex;
    const [,end,name,raw]=m;
    if(end){
      if(raw.trim()||stack.pop()!==name)reject();
      continue;
    }
    const empty=raw.endsWith('/');
    const a=(empty?raw.slice(0,-1):raw).trimEnd();
    const attrs=new Map();
    let i=0;
    while(i<a.length){
      attribute.lastIndex=i;
      const item=attribute.exec(a);
      if(!item||attrs.has(item[1])||attrs.size>48)reject();
      attrs.set(item[1],item[2]??item[3]);i=attribute.lastIndex;
    }
    if(!rules.some(([kind,spec])=>{
      if(kind!==name||Object.keys(spec).length!==attrs.size)return false;
      return Object.keys(spec).every(k=>attrs.has(k)&&matches(spec[k],attrs.get(k)));
    }))reject();
    if(!empty)stack.push(name);
  }
  if(stack.length)reject();
  return value;
}
const policy=window.trustedTypes?.createPolicy('pelican-path',{createHTML:checked});
Object.defineProperty(SVGElement.prototype,'innerHTML',{
  get:descriptor.get,
  set(value){descriptor.set.call(this,policy?policy.createHTML(value):checked(String(value)))}
});
})();"""

def frame(html:str,paused=False)->str:
    """Raw srcdoc, not attribute escaped. Never grant allow-same-origin."""
    s=extract(html)
    d=_parse(s)
    nonce=secrets.token_urlsafe(20)
    policy=("default-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'; "
            "connect-src 'none'; img-src 'none'; media-src 'none'; font-src 'none'; "
            "frame-src 'none'; child-src 'none'; worker-src 'none'; manifest-src 'none'; "
            f"style-src 'unsafe-inline'; script-src 'nonce-{nonce}'; script-src-attr 'none'; "
            "require-trusted-types-for 'script'; trusted-types 'none'")
    control=_CONTROLLER.replace('INITIAL','true' if paused else 'false')
    if d.svg_paths:
        policy=policy.replace("trusted-types 'none'","trusted-types pelican-path")
        rules=json.dumps([d.shape_rules,sorted(d.shape_ids)],ensure_ascii=True).replace('<',r'\u003c').replace('>',r'\u003e')
        control+=_PATH_GUARD.replace('SHAPE_RULES',rules)
    header=('<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="'+policy+'">'
            '<meta name="referrer" content="no-referrer">'
            f'<script nonce="{nonce}">{control}</script>')
    for pos in reversed(d.scripts):
        s=s[:pos]+' nonce="'+nonce+'"'+s[pos:]
    if d.root=='svg':
        fit='<style>body{margin:0}body>svg{display:block;max-width:100%;max-height:100vh;margin:auto}</style>'
        return '<!doctype html><html><head>'+header+fit+'</head><body>'+s+'</body></html>'
    start=d.head or d.html_start
    return s[:start]+header+s[start:]
