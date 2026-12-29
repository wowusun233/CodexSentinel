"""Local extraction and comparison-player tests. No submitted script runs."""
import unittest

from motion_safety import detect_animation, extract, frame

SVG='<svg viewBox="0 0 50 40"><path d="M0 2H3"/></svg>'
DOC='<!DOCTYPE html>\r\n<html lang="zh"><head><title>骑车</title></head><body>'+SVG+'</body></html>'


class OriginalMarkup(unittest.TestCase):
    def test_unwrapped_source_is_exact(self):
        for source in [DOC, '\ufeff   '+DOC+'\n', '\n  '+SVG+'  \r\n',
                       '<!-- sample -->\n'+DOC+'\n<!-- note -->\r\n',
                       '<?xml version="1.0"?>\n'+SVG,
                       '<script>document.body.innerHTML = "<svg></svg>"</script>',
                       '<div>\r\n<canvas></canvas>\r\n<script>tick()</script></div>',
                       '<style>.x{color:red}</style><main class=x>绘画</main>',
                       '<!doctype html><meta charset="utf-8"><p>unclosed',
                       '<svg><g><ellipse rx="1">', '<canvas id="work">',
                       '<div>未闭合', '<!-- 文字 -->\n<div>'+('很'*450001)+'</div>']:
            with self.subTest(prefix=source[:24]):
                self.assertEqual(extract(source),source)
                self.assertEqual(extract(extract(source)),source)

    def test_keep_templates_events_and_resources_verbatim(self):
        source=('<html><body onload="init()"><link rel="stylesheet" href="theme.css">'
                '<script src="https://example.invalid/animation.js"></script>'
                '<iframe src="local.html"></iframe><svg><foreignObject>文字</foreignObject></svg>'
                '<button onclick="play()">播放</button>'
                '<script>const parent = "top"; a.innerHTML=raw;fetch("demo.json")</script>'
                '</body></html>')
        self.assertEqual(extract(source),source)
        copy=frame(source)
        self.assertIn(source[source.index('<body'):],copy)
        for extra in ['Content-Security-Policy','trustedTypes','SVGElement.prototype','nonce=','script-src']:
            self.assertNotIn(extra,copy)

    def test_document_strings_are_part_of_the_artwork(self):
        script = '<script>const demo = "<html><body>...</body></html>";tick()</script>'
        doc = DOC.replace('</body>', '<!-- </html> -->' + script + '</body>')
        self.assertEqual(extract(doc), doc)
        self.assertEqual(extract('示例代码\n' + doc + '\n复制后打开。'), doc)
        self.assertEqual(extract('脚本如下\n' + script + '\n运行即可。'), script)

    def test_prose_and_fences(self):
        for intro,end in [('以下为页面\n','\n完成。'),('保存为 .html 文件。\r\n```html\r\n','\r\n```\r\n请打开'),
                          ('代码\n~~~HTML\n','\n~~~'),('```\n','\n```'),('这是页面。','请复制以上代码。')]:
            self.assertEqual(extract(intro+DOC+end),DOC)
        self.assertEqual(extract('下面是片段\n'+SVG+'\n保存到本地。'),SVG)
        self.assertEqual(extract('```svg\n'+SVG+'\n```\n其他\n```html\n'+DOC+'\n```'),DOC)
        self.assertEqual(extract('此处使用 <svg> 图形。\n'+DOC),DOC)
        self.assertEqual(extract('```html\n'+DOC+'\n```\n```svg\n'+SVG+'\n```'),DOC)
        self.assertEqual(extract('```html\n<div>截断示例'),'<div>截断示例')

    def test_no_markup_is_the_only_failure(self):
        for sample in [None,'','  ','只读目录，未生成文件。','a < b > c','```js\nalert(1)\n```']:
            with self.assertRaisesRegex(ValueError,'HTML|SVG'): extract(sample)

    def test_comparison_controls(self):
        active='<script>requestAnimationFrame(tick)</script>'
        doc=DOC.replace('</body>',active+'</body>')
        copy=frame(doc,paused=True)
        self.assertIn('let paused=true',copy)
        self.assertIn('pelican:issue',copy)
        self.assertIn('pelican:pause',copy)
        self.assertIn('pelican:play',copy)
        self.assertIn(active,copy)
        self.assertIn('source!==parent',copy)
        self.assertLess(copy.index('pelican:pause'),copy.index(active))
        self.assertIn(SVG,frame(SVG))
        self.assertIn('max-height:100vh',frame(SVG))
        self.assertIn('let paused=false',frame('<div>'))
        self.assertIn('任意字符串',frame('任意字符串'))
        self.assertTrue(detect_animation(doc))
        self.assertTrue(detect_animation('<svg><animateMotion/>'))
        self.assertTrue(detect_animation('<style>@keyframes spin{}</style>'))
        self.assertFalse(detect_animation(SVG))

    def test_existing_demos(self):
        from pathlib import Path
        for p in (Path(__file__).parent/'demo').glob('*.svg'):
            s=p.read_text(encoding='utf8')
            self.assertEqual(extract(s),s)
