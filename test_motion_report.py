import base64
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

import ledger
import motion_run as batch
import motion_report as report
from build_motion_gallery import collect

EXAMPLE='<html><body><svg><circle r="12"><animate attributeName="r" values="12;20;12" dur="1s"/></circle></svg></body></html>'

def job(m='gpt-6.3-astra',e='low',body=EXAMPLE):
    return dict(kind='motion',model=m,effort=e,source='Codex',provider='openai',version=report.VERSION,
                ts=1798380983,seconds=40,input_tokens=19,output_tokens=14,reasoning_tokens=3,
                initial_entries=0,run_id='sentinel-fixture-'+uuid4().hex,reply=body,artifact_source='reply')

def unpack(page):
    raw=re.search(r'<meta id="payload" content="(.*?)">',page)[1]
    return json.loads(base64.b64decode(raw))

def rewrap(data):
    return '<meta id="payload" content="'+report.b64(json.dumps(data))+'">'

class Report(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.db=ledger.Ledger(self.folder)
        self.addCleanup(self.db.db.close)

    def test_original_input_and_no_duplicate_art(self):
        def mock(exe,m,e,prompt,cancel,on_model,diag):
            self.assertEqual(prompt,'创建一个 HTML，内容是: SVG 绘制一个鹈鹕骑自行车的 2D 动画。')
            diag.update(initial_entries=0,run_id=job()['run_id'],artifact_source='reply')
            return EXAMPLE
        with patch('motion_cli.generate',side_effect=mock) as called:
            rows=[self.db.add(report.run('mock',job(),Event())) for _ in range(2)]
            self.assertEqual(called.call_count,2)
        self.assertNotEqual(rows[0]['run_id'],rows[1]['run_id'])
        self.assertEqual(rows[0]['html_sha256'],rows[1]['html_sha256'])
        self.assertTrue(all('reply' not in r and 'svg' not in r for r in rows))
        self.assertEqual(self.db.artwork(rows[0]['id']),EXAMPLE)
        self.assertEqual(report.import_report(self.db,report.build(self.db,rows)),0)
        self.assertEqual(self.db.used(),0)

    def test_standalone_roundtrip_and_frames(self):
        raw=job()
        result=report.validate(raw)
        page=report.render([result],library=True)
        payload=unpack(page)
        self.assertNotIn(EXAMPLE,page)
        self.assertNotIn("setAttribute('sandbox'",page)
        self.assertIn('frame.srcdoc=decode(w.frame64)',page)
        self.assertEqual(payload['prompt'],report.PROMPT)
        w=payload['works'][0]
        self.assertTrue(w['animated'])
        self.assertEqual(base64.b64decode(w['source64']).decode(),EXAMPLE)
        self.assertNotIn("Content-Security-Policy",base64.b64decode(w['frame64']).decode())
        self.assertIn('下载原作',page)
        w['frame64']=report.b64('<script>forbidden()</script>')
        self.assertEqual(report.import_report(self.db,rewrap(payload)),1)
        self.assertEqual(self.db.used(),0)
        imported=self.db.rows[0]
        self.assertEqual(imported['run_id'],raw['run_id'])
        fresh=unpack(report.build(self.db,[imported]))
        self.assertNotIn('forbidden()',base64.b64decode(fresh['works'][0]['frame64']).decode())
        self.assertEqual(report.import_report(self.db,page),0)

    def test_text_only_submission_retained_outside_metadata(self):
        sample=job(body='only an explanation')
        with patch('motion_report.capture',return_value=sample):
            result=self.db.add(report.run('mock',sample,Event()))
        self.assertTrue(result['error'])
        self.assertEqual(result['status'],'仅存原文')
        self.assertEqual(self.db.original(result['id']),sample['reply'])
        self.assertEqual(result['run_id'],sample['run_id'])
        self.assertEqual(result['initial_entries'],0)
        self.assertEqual(result['output_tokens'],14)
        self.assertNotIn('reply',result)
        with self.assertRaises(ValueError):self.db.artwork(result['id'])

    def test_import_checks_whole_set_before_writing(self):
        docs=[report.validate(job()) for _ in range(2)]
        page=report.render(docs)
        for k,v in [('initial_entries',1),('run_id','forged'),('source64',report.b64('<script>evil()</script>')),
                    ('html_sha256','fake'),('version','Pelican 1.0'),('attempt',3),('seconds',-1)]:
            data=unpack(page)
            data['works'][1][k]=v
            with self.assertRaises(ValueError):report.import_report(self.db,rewrap(data))
            self.assertFalse(self.db.rows)
        with self.assertRaises(ValueError):report.import_report(self.db,report.sample())

    def test_failure_and_one_retry_only(self):
        m,e='gpt-6-luna','low'
        first=job(m,e,'未生成文件')
        with patch.object(batch,'FOLDER',self.folder),patch.object(batch,'inventory',return_value={m:[e]}),\
             patch('client.find_cli',return_value='mock'),patch.object(batch,'capture',return_value=job(m,e)) as run:
            batch.destination(m,e).write_text(json.dumps(first),encoding='utf8')
            self.assertEqual(len(collect()[1]),1)
            batch.retry_missing(m,e)
            with self.assertRaises(ValueError):batch.retry_missing(m,e)
            self.assertEqual(run.call_count,1)
            rows,errors,missing=collect()
            self.assertEqual((errors,missing),([],[]))
            self.assertEqual(rows[0]['attempt'],2)
            self.assertEqual(rows[0]['first_run_id'],first['run_id'])
            self.assertEqual(json.loads(batch.destination(m,e).read_bytes()),first)
            self.assertEqual(report.import_report(self.db,report.render(rows)),1)
            self.assertEqual(self.db.rows[0]['attempt'],2)

    def test_no_retry_when_delivered(self):
        sample=job()
        m,e=sample['model'],sample['effort']
        with patch.object(batch,'FOLDER',self.folder),patch.object(batch,'inventory',return_value={m:[e]}),\
             patch.object(batch,'capture') as run:
            batch.destination(m,e).write_text(json.dumps(sample),encoding='utf8')
            with self.assertRaises(ValueError):batch.retry_missing(m,e)
            run.assert_not_called()

    def test_local_speed_selector_and_self_closed_input(self):
        html=EXAMPLE.replace('<body>','<body><select id="speed"><option value="2">2x</option></select><input type="range"/>')
        self.assertEqual(report.validate(job(body=html))['svg'],html)
        active=html.replace('id="speed"','onchange="open()"')
        self.assertEqual(report.validate(job(body=active))['svg'],active)
