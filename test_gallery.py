"""A reference gallery imports only validated images and preserves provenance."""
import tempfile,unittest,ledger
from pathlib import Path
import pelican

class Library(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db=ledger.Ledger(temp.name)
        self.addCleanup(self.db.db.close)
        self.rows=[dict(kind='visual',model=f'test-{n}',version=pelican.VERSION,effort='medium',
                  provider='test',source='Codex',reported='',ts=1798384401+n,seconds=44+n,
                  svg=(pelican.ROOT/'demo/pelican-a.svg').read_text(encoding='utf8')) for n in range(3)]
    def test_import_more_than_two(self):
        html=pelican.render(self.rows,library=True)
        self.assertIn('id="library"',html)
        self.assertEqual(pelican.import_report(self.db,html),3)
        self.assertEqual(pelican.import_report(self.db,html),0)
        self.assertEqual(len(self.db.rows),3)
        self.assertEqual({r['model'] for r in self.db.rows},{'test-0','test-1','test-2'})
        self.assertTrue(all(r['effort']=='medium' for r in self.db.rows))
        self.assertEqual(self.db.used(),0)
        self.assertIn('<svg',self.db.artwork(self.db.rows[0]['id']))
    def test_single_and_reject_nonreports(self):
        for doc in ('<svg/>','<script>alert(1)</script>',pelican.sample()):
            with self.assertRaises(ValueError): pelican.import_report(self.db,doc)
        self.assertFalse(self.db.rows)
        self.assertEqual(pelican.import_report(self.db,pelican.render(self.rows[:1])),1)
        self.assertEqual(pelican.import_report(self.db,pelican.render(self.rows[:2])),1)
    def test_every_published_effort_can_be_compared(self):
        import generate_matrix as tasks
        rows=[dict(self.rows[0],model=m,effort=e) for m in tasks.MODELS for e in tasks.levels(m)]
        self.assertEqual(len(rows),53)
        html=pelican.render(rows,library=True)
        self.assertTrue('id="effortFilter"' in html)
        self.assertTrue('id="modelFilter"' in html)
        self.assertTrue('id="evidence"' in html)
        self.assertEqual(pelican.import_report(self.db,html),53)
        self.assertEqual(len({(r['model'],r['effort']) for r in self.db.rows}),53)
        self.assertEqual(self.db.used(),0)
