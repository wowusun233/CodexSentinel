import json
import shutil
import subprocess
import unittest
from motion_safety import extract, frame, detect_animation

STILL='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="M1 2H3"/></svg>'
SMIL='<svg><defs><path id="p" d="M1 2H3"/></defs><circle r="2"><animateMotion dur="4s" repeatCount="indefinite"><mpath href="#p"/></animateMotion></circle></svg>'
CSS='<style>@keyframes spin{to{transform:rotate(360deg)}}path{animation:spin 1s infinite}</style>'
JS='<script>const a=document.querySelector("path"); function draw(t){a.setAttribute("transform","rotate("+t+")"); requestAnimationFrame(draw)}draw(0);</script>'
def page(content):
    return '<!DOCTYPE html><html lang="zh"><head><meta charset="UTF-8"><title>作品</title></head><body>'+content+'</body></html>'

class Safety(unittest.TestCase):
    def test_local_use_and_time_condition(self):
        code="""const node=document.createElementNS(scene.namespaceURI,'use')
        node.setAttribute('href', '#' + shape)
        const close = t % 3.2 > 3
        const display=close ? 'none' : 'inline'"""
        def wrap(js): return page(STILL+'<script>'+js+'</script>')
        self.assertEqual(extract(wrap(code)),wrap(code))
        for unsafe in [code+';window.close()',code+';close()',code.replace("'#' + shape",'shape'),
                       code.replace("'#' + shape","'https://example.invalid/' + shape")]:
            with self.assertRaises(ValueError):extract(wrap(unsafe))

    def test_preserves_source(self):
        for doc in [STILL,page(STILL),page(SMIL),page(CSS+STILL),page(STILL+JS)]:
            self.assertEqual(extract('下面是结果\n```html\n'+doc+'\n```'),doc)
            self.assertEqual(extract(doc),doc)
        self.assertFalse(detect_animation(STILL))
        self.assertFalse(detect_animation(page(STILL)))
        for doc in [SMIL,page(CSS+STILL),page(STILL+JS)]:
            self.assertTrue(detect_animation(doc))
    def test_frame(self):
        doc=frame(page(STILL+JS),True)
        self.assertIn("default-src 'none'",doc)
        self.assertIn("connect-src 'none'",doc)
        self.assertIn('pelican:pause',doc)
        self.assertIn('pelican:play',doc)
        self.assertIn('source!==parent',doc)
        self.assertIn(STILL,doc)
        self.assertIn('requestAnimationFrame(draw)',doc)
        self.assertLess(doc.index('Content-Security-Policy'),doc.index('const a='))
        self.assertNotIn('allow-same-origin',doc)
    def test_document_without_head_and_local_references(self):
        s='<html><body><button id="pause">暂停</button><input type="range"><svg><defs><path id="a" d="M0 0L4 4"/></defs><use href="#a" fill="url(#shade)"/></svg>'+JS+'</body></html>'
        self.assertEqual(extract('这是绘画结果。\n'+s+'\n完成。'),s)
        doc=frame(s)
        self.assertLess(doc.index('Content-Security-Policy'),doc.index('const a='))
        self.assertEqual(doc.count('<script nonce='),2)
        with self.assertRaises(ValueError): frame('<html>'+JS+'<head></head>'+STILL+'</html>')
    def test_interactive_document_and_svg_namespace(self):
        script='<script>const ns="http://www.w3.org/2000/svg";const g=document.createElementNS(ns,"g");setInterval(()=>g.setAttribute("fill","url(#paint)"),50);</script>'
        doc=page(STILL+script)
        self.assertEqual(extract(doc),doc)
        self.assertTrue(detect_animation(doc))
        self.assertIn('pelican:pause',frame(doc,True))
        self.assertIn('pelican:play',frame(doc,False))
        for v in ('file','image','submit'):
            with self.assertRaises(ValueError):
                extract(page(STILL+'<input type="'+v+'">'))
    def test_local_svg_parent_and_use(self):
        script="""function make(tag, attrs, parent) {
          const el = document.createElementNS('http://www.w3.org/2000/svg',tag);
          parent.appendChild(el);
        }
        make('use',{href: '#flower', x:3},document.querySelector('svg'));"""
        doc=page(STILL+'<script>'+script+'</script>')
        self.assertEqual(extract(doc),doc)
        self.assertIn(script,frame(doc))
        for bad in ["parent.document.body", "window.parent.appendChild(el)", "parent.postMessage(1)"]:
            with self.assertRaises(ValueError): extract(doc.replace("parent.appendChild(el)",bad))
        for bad in ["'//cdn.test/flower.svg#x'","'#a' + other", "'a.svg#x'", "'javascript:alert(0)'"]:
            with self.assertRaises(ValueError): extract(doc.replace("'#flower'",bad))
    def test_dynamic_svg_paths_only(self):
        script="""a.innerHTML = `<path d="M${x-13} ${y+7}h26"/>`;
        b.innerHTML = Array.from({length: 8}, (_, i) => {
            const px = i * 160 - offset;
            return `<path d="M${px} 523h43M${px+65} 477h14"/>`;
        }).join("");"""
        doc=page(STILL+'<script>'+script+'</script>')
        self.assertEqual(extract(doc),doc)
        self.assertIn(script,frame(doc))
        self.assertIn('SVGElement.prototype',frame(doc))
        self.assertNotIn('SVGElement.prototype',frame(STILL))
        for text in ['<img src=x>','<a href=x>','<path d="M0 0" onclick="run()"/>']:
            with self.assertRaises(ValueError): extract(doc.replace('<path d="M${x-13} ${y+7}h26"/>',text))
    def test_fixed_shape_fragments_with_local_use(self):
        fragment='\n <path stroke-width="26" fill="none"/>\n <path stroke-width="15"/>\n <use href="#foot"/>\n'
        script='<script>$(id).innerHTML = '+chr(96)+fragment+chr(96)+';</script>'
        doc=page('<input type="range"/>'+STILL+script)
        self.assertEqual(extract(doc),doc)
        self.assertIn(script.removeprefix('<script>'),frame(doc))
        self.assertIn('SVGElement.prototype',frame(doc))
        for bad in ['<use href="other.svg#x"/>','<use href="//remote"/>','<image href="#foot"/>',
                    '<foreignObject/>','<path stroke="url(//remote)"/>','<path onload="bad()"/>',
                    '<use href="${id}"/>','<path stroke-width="${getWidth()}"/>',
                    '<path style="color:red"/>','<use href="&#35;x"/>','<script>bad()</script>']:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): extract(doc.replace(fragment,bad))
    def test_repeated_geometry_and_numeric_interpolation(self):
        js="""let shape="road"; const x=-4;
        a.innerHTML += `<path d="M0-81V81" transform="rotate(${x*18})"/>`;
        b.innerHTML += `<use href="#${shape}" x="${x}"/>`;
        c.innerHTML = `<g><circle cx="${x*3}" cy="2" r="5"></circle></g>`;"""
        doc=page('<svg><g id="road"><path d="M0 1H2"/></g></svg><script>'+js+'</script>')
        self.assertEqual(extract(doc),doc)
        self.assertIn(js,frame(doc))
        self.assertIn('SVGElement.prototype',frame(doc))
        for bad in ['<use href="${shape}"/>','<use href="//${shape}#x"/>',
                    '<use href="#${getID()}"/>','<path d="M0 0" onclick="bad"/>',
                    '<use href="#${parent}"/>','<rect x="${alert(0)}"/>','<rect x="${x}" style="foo"/>']:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    extract(doc.replace('<use href="#${shape}" x="${x}"/>',bad))
    def test_reject_active_and_external_content(self):
        for fragment in ['<iframe srcdoc="x"></iframe>', '<base href="/">',
                '<form></form>', '<script src="/script"></script>',
                '<a href="">x</a>', '<img src="x">','<svg onload="bad()"></svg>',
                '<style>@import "other.css";</style>', '<style>svg{background:url(x)}</style>',
                '<meta http-equiv="refresh" content="0;url=x">',
                '<svg><image href="x"/></svg>', '<svg><use xlink:href="a.svg#x"/></svg>',
                '<svg><foreignObject>hi</foreignObject></svg>', '<script>fetch("/a")</script>',
                '<script>location="x"</script>', '<script>parent.postMessage("bad","*")</script>',
                '<script>document.write("bad")</script>', '<script>while(true){}</script>',
                '<script>const a=new XMLHttpRequest()</script>',
                '<svg><animate attributeName="href" values="x;y"/></svg>']:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ValueError): extract(page(STILL+fragment))
                with self.assertRaises(ValueError): frame(page(STILL+fragment))
    def test_reject_incomplete_or_ambiguous(self):
        for doc in [None, '', 'no SVG', STILL+STILL, page(STILL)+page(STILL),
                    page('no artwork'), '<svg><rect/>', page('<svg></svg>'),
                    '<svg>'+' '*550000+'</svg>']:
            with self.subTest(doc=str(doc)[:30]):
                with self.assertRaises(ValueError): extract(doc)
    def test_array_tiles_with_local_geometry(self):
        js="""a.innerHTML = Array.from({length:9}, (_,i) =>
          `<path d="M0-91V91" transform="rotate(${i*20})"/>`).join('');
        function tiles(n,art){
          el.innerHTML = Array.from(
            { length: 13 },
            (_, i) => `<g transform="translate(${n * (i - 6)} 0)">
              ${art}
            </g>`
          ).join('');
        }
        tiles(1040, `<use href="#cloud" x="38" y="113"/>`);
        tiles(20, `<path d="M1 0
           h52"/>`);"""
        doc=page('<svg><g id="cloud"><circle r="8"/></g></svg><script>'+js+'</script>')
        self.assertEqual(extract(doc),doc)
        self.assertIn(js,frame(doc))
        for old,bad in [('n * (i - 6)','someCode()'),('${art}','${getArt()}'),
                        ('#cloud','https://host/#a'),('<use href','<use onclick="x()" href'),
                        ('length:9','length:90000'),('<path d="M1','<foreignObject d="M1')]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): extract(doc.replace(old,bad))
    def test_existing_demos(self):
        from pathlib import Path
        for p in (Path(__file__).parent/'demo').glob('*.svg'):
            self.assertEqual(extract(p.read_text(encoding='utf8')).strip(),p.read_text(encoding='utf8').strip())

    @unittest.skipUnless(shutil.which('node'), 'Optional Node runtime check')
    def test_runtime_guard_with_reserialized_prefix(self):
        # Only run our guard with synthetic values. No generated script is evaluated.
        from motion_safety import _parse,_PATH_GUARD
        doc=page("""<svg><g id="road"><circle r="4"/></g></svg><script>
        a.innerHTML += `<path d="M0-81V81" transform="rotate(${x*18})"/>`;
        b.innerHTML += `<use href="#${shape}" x="${x}"/>`;
        </script>""")
        parsed=_parse(doc)
        schema=json.dumps([parsed.shape_rules,sorted(parsed.shape_ids)])
        program="""
        global.window=global;
        class Element {set innerHTML(v){this.stored=v} get innerHTML(){return this.stored}}
        class SVGElement extends Element {}
        global.trustedTypes={createPolicy:(name,config)=>config};
        """+_PATH_GUARD.replace('SHAPE_RULES',schema)+"""
        const assert=require('node:assert/strict'),el=new SVGElement();
        const prefix='<path d="M0-81V81" transform="rotate(18)"></path><use href="#road" x="-10"></use>';
        el.innerHTML=prefix;
        el.innerHTML+='<use x="-3e-8" href="#road"/>';
        assert.ok(el.innerHTML.startsWith(prefix));
        for (const v of ['<use x="0" href="#unknown"/>','<use href="//test" x="0"/>',
            '<use href="#road" x="abc"/>','<path d="M0-81V81" transform="rotate(x)"/>',
            '<use href="#road" x="1" onload="bad()"/>','<script></script>']){
          assert.throws(()=>{el.innerHTML=prefix+v});
        }
        """
        subprocess.run([shutil.which('node'),'-'],input=program,text=True,check=True,timeout=10)
