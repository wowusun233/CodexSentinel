import unittest
import xml.etree.ElementTree as ET

from pelican_svg import sanitize


class PelicanSVGTests(unittest.TestCase):
    def test_static_drawing(self):
        body = """<svg viewBox="0 0 960 720" xmlns="http://www.w3.org/2000/svg">
          <title>鹈鹕</title><!-- region -->
          <defs>
            <linearGradient id="sky" x1="0%" x2="0%" y2="100%">
              <stop offset="0" stop-color="rgb(240, 240, 230)" />
              <stop offset="1" stop-color="#eee" stop-opacity=".9"/>
            </linearGradient>
            <clipPath id="window"><rect width="100%" height="100%"/></clipPath>
          </defs>
          <g fill="url(#sky)" clip-path="url(#window)" transform="translate(50 15)scale(.5)">
            <path d="M15.2-10.1 C 4 5 6 7 8 9l.3-.1Z"/>
            <path d="M488 482H548"/>
            <path d="M20 90v-2"/>
            <ellipse cx="24" cy="30" rx="4" ry="10"/>
            <polygon points="0,0 2,3 4,6"/>
            <circle r="140" fill="none" stroke="#122" stroke-width="2.5"/>
          </g>
        </svg>"""
        reply = '<!doctype html><html><body>' + body + '</body></html>'
        out = sanitize(reply)
        self.assertNotIn('html', out)
        self.assertNotIn('region', out)
        self.assertIn('鹈鹕', out)
        self.assertIn('url(#sky)', out)
        root = ET.fromstring(out)
        self.assertEqual(root.tag, '{http://www.w3.org/2000/svg}svg')
        self.assertEqual(root.get('viewBox'), '0 0 960 720')
        self.assertEqual(sanitize(out), out)

    def test_wrapper_and_dimensions(self):
        out = sanitize('作品\n' + chr(96)*3 + 'xml\n<?xml version="1.0"?>\n'
                       '<svg width="800px" height="600"><circle r="2"/></svg>\n' + chr(96)*3)
        self.assertIn('viewBox="0 0 800 600"', out)
        self.assertNotIn('xml version=', out)
        self.assertTrue(out.startswith('<svg '))
        self.assertIn('viewBox="0 0 960 720"', sanitize('<svg><circle r="5"/></svg>'))
        self.assertIn('viewBox="-12 0 10 12"', sanitize('<svg viewBox="-12,0 10 12"><rect width="4" height="5"/></svg>'))

    def test_rejected_markup_and_references(self):
        for invalid in ('<script/>', '<foreignObject/>', '<style/>', '<image/>', '<animate/>',
                        '<use href="#wheel"/>', '<set/>', '<g onload="no"/>', '<g style="fill:red"/>',
                        '<g fill="url(https://example.invalid/asset)"/>', '<g stroke="url(#missing)"/>',
                        '<g id="a" fill="url(#a)"/>', '<g id="dup"/><g id="dup"/>',
                        '<g xmlns="urn:unrelated"/>', '<g filter="url(#blur)"/>',
                        '<g xml:base="other"/>', '<title><g/></title>', '<?bad instruction?>',
                        '<clipPath id="m"><g clip-path="url(#m)"/></clipPath>',
                        '<g stroke="javascript:noop"/>', '<g fill="var(--paint)"/>'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                sanitize('<svg><circle r="1"/>' + invalid + '</svg>')
        with self.assertRaises(ValueError):
            sanitize('<!DOCTYPE svg [<!ENTITY x "value">]><svg><circle r="1"/></svg>')

    def test_invalid_and_limits(self):
        good = '<svg><circle r="1"/></svg>'
        for bad in (None, 123, '', 'not an svg', good + good, '<svg><g></svg>',
                    '<svg><defs><circle r="3"/></defs></svg>', '<svg/>', '<svg></svg>',
                    '<svg><path/></svg>', '<svg><circle cx="12" cy="3"/></svg>',
                    '<svg xmlns:a="' + 'a'*3000 + '"><circle r="1"/></svg>',
                    '<svg><path d="M0 0L1e999 1"/></svg>',
                    '<svg viewBox="0 0 -1 0"><circle r="1"/></svg>',
                    '<svg><circle r="NaN"/></svg>', '<svg><g>' + '<g>'*64 + '</g>'*65 + '</svg>',
                    '<svg>'+'<circle r="1"/>'*4096+'</svg>', good+' '*500000):
            with self.assertRaises(ValueError):
                sanitize(bad)
