import base64
from pathlib import Path
import json
import hashlib
import re
from tempfile import TemporaryDirectory
import unittest

import ledger
import motion_library as catalog
import motion_report as report

def packet(html):
    payload=re.search(r'<meta id="payload" content="([^"]+)">',html)[1]
    return json.loads(base64.b64decode(payload,validate=True))

class ReferenceTests(unittest.TestCase):
    def test_bundled_data(self):
        data=catalog.library()
        rows=data['works']
        self.assertEqual(len(rows),51)
        self.assertEqual(len(set(w['model'] for w in rows)),9)
        self.assertEqual(len({(w['model'],w['effort']) for w in rows}),51)
        self.assertEqual(len({w['run_id'] for w in rows}),51)
        self.assertEqual(len({w['html_sha256'] for w in rows}),51)
        self.assertTrue(all(w['initial_entries']==0 for w in rows))
        self.assertEqual(sum(w['playback']==['moving'] for w in rows),50)
        self.assertEqual({f['model'] for f in data['failures']},{'gpt-5.6-luna / xhigh','gpt-5.6-luna / max'})
        for w in rows:
            self.assertEqual(hashlib.sha256(w['svg'].encode()).hexdigest(),w['html_sha256'])
            self.assertEqual(w['svg'],report.safety.extract(w['svg']))
        self.assertEqual(len({catalog.preview(w).read_bytes() for w in rows}),51)

    def test_offline_mixed_comparison(self):
        refs=catalog.library()['works']
        with TemporaryDirectory() as home:
            db=ledger.Ledger(home)
            try:
                g=packet(catalog.full_gallery())
                self.assertEqual(len(g['works']),51)
                self.assertTrue(g['library'])
                self.assertTrue(all(r['reference'] for r in g['works']))
                self.assertEqual(g['planned'],53)
                self.assertEqual(len(db.rows),0)
                local=db.add(dict(refs[0],model='mock',reference=False,reference_run_id=refs[1]['run_id']))
                pair=packet(catalog.comparison(db,[local,refs[1]]))['works']
                self.assertEqual({(r['model'],r['reference']) for r in pair},
                                 {('mock',False),(refs[1]['model'],True)})
                self.assertEqual(len(db.rows),1)
                self.assertEqual(db.used(),0)
            finally:
                db.db.close()
