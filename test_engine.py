import csv
import json
import threading
import tempfile
from pathlib import Path
from unittest import TestCase,mock
import engine,ledger,client

class TestRuns(TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.bank=engine.Bank(self.folder)
        self.db=ledger.Ledger(self.folder)
        self.addCleanup(self.db.db.close)
        self.ctx=dict(model='gpt-5.4',effort='low',source='Codex',provider='test')
    def test_cli_output(self):
        answer='这是测试'
        lines='\n'.join(json.dumps(x) for x in [
            {'type':'item.completed','item':{'type':'agent_message','text':answer}},
            {'type':'turn.completed'}]).encode('utf8')
        self.assertEqual(client.parse_cli(lines,b'',0,False,lambda _:None),answer)
        with self.assertRaisesRegex(RuntimeError,'登录失效'):
            client.parse_cli(lines,b'401 my-api-key',1,False,None)
        with self.assertRaisesRegex(RuntimeError,'工具调用'):
            client.parse_cli(b'{"type":"item.started","item":{"type":"command_execution"}}\n'+lines,b'',0,False,None)
    def test_reference_and_rescore(self):
        a=self.bank.check_builtin()
        self.assertEqual((a['valid'],a['prediction']),(3,'gpt-5.4'))
        self.assertGreater(a['probability'],.90)
        r=self.db.add(dict(self.ctx,kind='finger',**a))
        self.assertEqual(r['status'],'指纹匹配')
        self.assertNotIn('samples',r)
        review=dict(samples=self.db.samples(r['id']),ts=r['ts'])
        item=engine.run('review',self.ctx,self.bank,'',None,threading.Event(),print,review)
        self.assertEqual(item['probability'],a['probability'])
        self.assertEqual(self.db.used(),0)
        self.db.cfg['samples']=False
        self.assertFalse(self.db.add(dict(self.ctx,kind='finger',**a))['stored'])
    def test_uncertainty(self):
        answer=self.bank.check_builtin()['samples']
        for samples,model,expected in [(answer[:2],'gpt-5.4','无法判断'),(answer,'sample-9999','未收录'),
             (answer,'gpt-5.5','版本相近'),([dict(text=' '.join(map(str,range(1,301))),expected_count=300)]*3,'gpt-5.4','无法判断')]:
            r=self.db.add(dict(self.ctx,kind='finger',**self.bank.analyze(model,samples)))
            self.assertEqual(r['status'],expected)
        self.assertEqual(engine.model_key('gpt-6.1-sol',self.bank.models),'gpt-6-astra')
        self.assertEqual(engine.model_key('gpt-5.4-2026-08-08',self.bank.models),'gpt-5.4')
    def test_alerts(self):
        a=self.bank.check_builtin()
        a.update(agrees=False)
        row=dict(self.ctx,kind='finger',**a)
        row['model']='gpt-4o'
        self.assertEqual(self.db.add(row)['status'],'建议复测')
        self.assertEqual(self.db.add(row)['status'],'建议复测')
        self.assertEqual(self.db.add(row)['status'],'指纹持续不符')
        self.assertEqual(self.db.add(dict(row,effort='high'))['status'],'建议复测')
        self.assertEqual(self.db.add(dict(row,version='new'))['status'],'建议复测')
        self.assertEqual(self.db.add(dict(row,agrees=True,prediction='gpt-4o'))['status'],'候选交替')
    def test_bench(self):
        statuses=[]
        for score in [95,94,95,70,66,99]:
            r=self.db.add(dict(self.ctx,kind='bench',score=score,version='1'))
            statuses.append(r['status'])
        self.assertEqual(statuses,['积累基线']*3+['能力波动','能力持续下降','基线内'])
        self.assertEqual(self.db.add(dict(self.ctx,kind='bench',score=1,version='2'))['status'],'积累基线')
        self.assertEqual(self.db.add(dict(self.ctx,kind='bench',error='失败'))['status'],'检测失败')
    def test_cancel(self):
        cancel=threading.Event()
        cancel.set()
        with self.assertRaises(client.Stopped):
            client.ask_cli('','','','',None,cancel,None)
    def test_limits_and_outputs(self):
        self.db.cfg.update(limit=1,quiet=True,start_hour=22,end_hour=8)
        self.db.spend()
        with self.assertRaises(RuntimeError): self.db.spend()
        self.assertEqual([ledger.quiet(self.db.cfg,h) for h in (20,22,4,8)],[False,True,True,False])
        self.db.add(dict(self.ctx,kind='bench',score=12,version='1',reported='=1+2'))
        for ext in ('.json','.csv'):
            file=self.folder/('report'+ext)
            ledger.export_rows(self.db.rows,file)
            s=file.read_text(encoding='utf-8-sig')
            if ext=='.csv': self.assertIn("'=1+2",s)
            else: self.assertEqual(json.loads(s)[0]['score'],12)
