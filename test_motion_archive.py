"""Exercise the complete reply -> local history path without any CLI traffic."""
import json
from pathlib import Path
import sqlite3
import threading
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ledger, motion_report
from test_motion_report import job,unpack

HTML=('  <!doctype html>\r\n<html lang="zh"><head><script src="https://example.invalid/lib.js"></script></head>\r\n'
      '<body onload="cycle()"><canvas></canvas><svg><use href="#a"/></svg>'
      '<script>cycle=()=>document.querySelector("svg").innerHTML="<g/>";</script></body></html>  \r\n')

class Archive(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.db=ledger.Ledger(self.folder)
        self.addCleanup(self.db.db.close)
        self.db.cfg['samples']=False

    def test_complete_original_before_extraction_and_after_restart(self):
        raw="说明\r\n"+chr(96)*3+"html\r\n"+HTML+"\r\n"+chr(96)*3+"\r\n结束"
        observed=[]
        extract=motion_report.safety.extract
        def probe(doc):
            with sqlite3.connect(self.folder/'sentinel-v2.2.db') as conn:
                body=conn.execute('select body from motion_original').fetchone()[0]
                observed.append(body.decode('utf8'))
            conn.close()
            return extract(doc)
        with patch('motion_report.safety.extract',side_effect=probe):
            result=self.db.add(job(body=raw))
        self.assertEqual(observed,[raw])
        self.assertFalse(result.get('error'),result)
        self.assertNotIn('reply',result)
        self.assertNotIn('svg',result)
        self.assertNotIn('example.invalid',json.dumps(result))
        copy=ledger.Ledger(self.folder)
        self.addCleanup(copy.db.close)
        self.assertEqual(copy.original(result['id']),raw)
        self.assertIn('cycle()',copy.artwork(result['id']))
        for ext in ('.csv','.json'):
            p=self.folder/('out'+ext)
            ledger.export_rows(copy.rows,p)
            self.assertNotIn(b'example.invalid',p.read_bytes())
        self.assertEqual(copy.used(),0)

    def test_no_rewriting_on_direct_or_report_paths(self):
        r=self.db.add(job(body=HTML))
        self.assertFalse(r.get('error'),r)
        self.assertEqual(self.db.original(r['id']),HTML)
        self.assertEqual(self.db.artwork(r['id']),HTML)
        self.assertEqual(r['html_sha256'],motion_report.digest(HTML))
        path=motion_report.save_original(self.folder,HTML,r)
        self.assertEqual(path.read_bytes(),HTML.encode('utf8'))
        self.assertEqual(path.suffix,'.html')
        page=motion_report.build(self.db,[r])
        w=unpack(page)['works'][0]
        self.assertEqual(w['source64'],motion_report.b64(HTML))
        self.assertNotIn('Content-Security-Policy',page)
        self.assertEqual(motion_report.import_report(self.db,page),0)

    def test_even_unexpected_extraction_failure_keeps_reply(self):
        with patch('motion_report.safety.extract',side_effect=RuntimeError('sample text')):
            row=self.db.add(job(body=HTML))
        self.assertEqual(self.db.original(row['id']),HTML)
        self.assertEqual(row['status'],'仅存原文')
        self.assertIn('RuntimeError',row['error'])
        self.assertNotIn('sample text',row['error'])
        with self.assertRaises(ValueError):self.db.artwork(row['id'])

    def test_previous_size_limits_do_not_drop_reply(self):
        raw='<html><script>/*'+'a'*2000001+'*/</script></html>'
        def mock(exe,m,e,prompt,cancel,on_model,diag):
            diag.update(initial_entries=0,run_id=job()['run_id'],artifact_source='reply')
            return raw
        with patch('motion_cli.generate',side_effect=mock) as called:
            r=self.db.add(motion_report.run('mock',job(),threading.Event()))
        self.assertEqual(called.call_count,1)
        self.assertEqual(self.db.original(r['id']),raw)
        self.assertEqual(self.db.artwork(r['id']),raw)

    def test_no_invented_original_for_old_failure_or_import(self):
        r=job()
        r.pop('reply')
        old=self.db.add(dict(r,error='旧版本未加载'))
        self.assertIsNone(self.db.original(old['id']))
        self.assertEqual(old['status'],'检测失败')
        imported=self.db.add(motion_report.validate(job()))
        self.assertIsNone(self.db.original(imported['id']))
        self.assertIn('svg',self.db.artwork(imported['id']))

    def test_existing_22_database_migrates_in_place(self):
        # A 2.2.1 history row has only the extracted work or a failure reason.
        legacy=self.folder/'old'
        legacy.mkdir()
        conn=sqlite3.connect(legacy/'sentinel-v2.2.db')
        prior=motion_report.validate(job())
        html=prior.pop('svg')
        failed=dict(prior,effort='ultra',error='旧版未加载',status='检测失败')
        with conn:
            conn.executescript("""
            CREATE TABLE history(id INTEGER PRIMARY KEY, data TEXT, samples TEXT);
            CREATE TABLE artwork(id INTEGER PRIMARY KEY, svg TEXT NOT NULL);
            """)
            conn.execute('INSERT INTO history VALUES(15,?,NULL)',(json.dumps(prior),))
            conn.execute('INSERT INTO history VALUES(16,?,NULL)',(json.dumps(failed),))
            conn.execute('INSERT INTO artwork VALUES(15,?)',(html,))
        conn.close()
        db=ledger.Ledger(legacy)
        self.addCleanup(db.db.close)
        self.assertEqual(db.artwork(15),html)
        self.assertEqual(db.rows[0]['error'],'旧版未加载')
        self.assertIsNone(db.original(15))
        self.assertIsNone(db.original(16))
        r=db.add(job(body=HTML))
        self.assertEqual(r['id'],17)
        self.assertEqual(db.original(17),HTML)
        self.assertEqual(db.artwork(17),HTML)
        self.assertEqual(db.artwork(15),html)
        self.assertEqual([r['id'] for r in db.rows],[17,16,15])
