"""Pelican visual comparisons use fixed prompts and store only checked SVG."""
import base64,json,threading,tempfile,unittest,sqlite3,re
from pathlib import Path
from unittest.mock import patch
import ledger, engine

ART='<svg viewBox="0 0 960 720"><circle cx="1" cy="2" r="3" fill="#fed"/></svg>'

class VisualTest(unittest.TestCase):
    def test_cli_strength_only_when_reported(self):
        import client
        events=[dict(type='item.completed',item=dict(type='agent_message',text=ART)),
                dict(type='turn.completed')]
        for value,expected in [(None,None),('xhigh','xhigh'),('unknown-key',None)]:
            events[-1]['reasoning']={'effort':value}
            diag={}
            client.parse_cli(b'\n'.join(json.dumps(e).encode() for e in events),b'',0,False,None,diag)
            self.assertEqual(diag.get('reported_effort'),expected)

    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.folder=Path(work.name)
        self.addCleanup(work.cleanup)
        self.target=dict(model='desk-model',effort='ultra',source='Codex',provider='local')
    def draw(self,eff='ultra',reply=ART):
        def cli(exe,model,effort,prompt,files,cancel,report,bench,diag=None):
            self.assertFalse(bench)
            self.assertIsNone(files)
            report('reported-id')
            diag.update(input_tokens=11,output_tokens=12,reasoning_tokens=5,reported_effort='xhigh')
            return reply
        with patch('client.ask_cli',side_effect=cli) as mock:
            result=engine.run('visual',dict(self.target,effort=eff),None,'cli',None,
                threading.Event(),lambda _:None,options=dict(pair='test-pair'))
            self.assertEqual(mock.call_count,1)
            self.assertIn('鹈鹕',mock.call_args.args[3])
            self.prompt=mock.call_args.args[3]
        return result

    def test_metadata_and_resume(self):
        a=self.draw('low')
        first=self.prompt
        b=self.draw()
        self.assertEqual(first,self.prompt)
        self.assertNotIn('error',a)
        db=ledger.Ledger(self.folder)
        db.cfg['samples']=False
        a,b=db.add(a),db.add(b)
        self.assertNotIn('svg',a)
        self.assertNotIn('score',b)
        self.assertEqual(a['status'],'作品已保存')
        self.assertEqual(a['pair'],b['pair'])
        db.db.close()
        db=ledger.Ledger(self.folder)
        self.addCleanup(db.db.close)
        self.assertEqual([r['effort'] for r in db.rows],['ultra','low'])
        self.assertEqual(db.rows[0]['reported'],'reported-id')
        self.assertEqual(db.rows[0]['reported_effort'],'xhigh')
        self.assertEqual(db.rows[0]['reasoning_tokens'],5)
        self.assertIn('<circle',db.artwork(b['id']))
        self.assertEqual(db.used(),0)

    def test_bad_reply_is_not_active_html(self):
        r=self.draw(reply='<svg><script>alert(1)</script></svg>')
        self.assertIn('error',r)
        self.assertNotIn('svg',r)
        self.assertNotIn('alert(1)',str(r))
        db=ledger.Ledger(self.folder)
        self.addCleanup(db.db.close)
        self.assertEqual(db.add(r)['status'],'检测失败')

    def test_self_contained_report(self):
        import pelican
        a,b=self.draw(),self.draw('low')
        a['provider']='</script><script>window.bad=1</script>'
        for items in ([a],[a,b]):
            html=pelican.render(items)
            self.assertNotIn('window.bad=1',html)
            self.assertIn('Content-Security-Policy',html)
            raw=re.search('<meta id="payload" content="([^"]+)">',html).group(1)
            data=json.loads(base64.b64decode(raw))
            self.assertEqual(len(data['works']),len(items))
            self.assertEqual({x['effort'] for x in data['works']},{x['effort'] for x in items})
            self.assertTrue(all(x['image'].startswith('data:image/svg+xml;base64,') for x in data['works']))
            self.assertTrue(all(len(x['svg_sha256'])==64 for x in data['works']))
            self.assertIn('鹈鹕骑自行车',data['prompt'])
            self.assertFalse(data['demo'])
        with self.assertRaises(ValueError):
            pelican.render([dict(a,svg='<svg><script>alert(2)</script></svg>')])
        with self.assertRaises(ValueError):
            pelican.render([a,dict(b,version='future')])

    def test_previous_db_snapshot(self):
        orig=self.folder/'sentinel-v2.db'
        with sqlite3.connect(orig) as con:
            con.executescript('CREATE TABLE config(id INTEGER PRIMARY KEY,value TEXT);CREATE TABLE history(id INTEGER PRIMARY KEY,data TEXT,samples TEXT);CREATE TABLE budget(day TEXT PRIMARY KEY,used INTEGER);')
            con.execute('INSERT INTO config VALUES(1,?)',(json.dumps(dict(mode='定时深度',model='original')),))
            con.execute('INSERT INTO history(data) VALUES(?)',(json.dumps(dict(self.target,kind='bench',version='2.0')),))
        con.close()
        db=ledger.Ledger(self.folder)
        self.addCleanup(db.db.close)
        self.assertEqual(db.cfg['model'],'original')
        self.assertEqual(db.cfg['mode'],'智能提醒')
        self.assertEqual(len(db.rows),1)
        self.assertTrue((self.folder/'sentinel-v2.2.db').exists())

    def test_migration_prefers_21_and_never_writes_to_old_db(self):
        source=ledger.Ledger(self.folder)
        source.cfg.update(mode='定时深度',model='copied-from-21')
        source.save()
        a=source.add(self.draw())
        svg=source.artwork(a['id'])
        source.db.close()
        prior=self.folder/'sentinel-v2.1.db'
        (self.folder/'sentinel-v2.2.db').rename(prior)
        before=prior.read_bytes()
        (self.folder/'sentinel-v2.db').write_bytes(b'unused')
        db=ledger.Ledger(self.folder)
        self.addCleanup(db.db.close)
        self.assertEqual(db.cfg['model'],'copied-from-21')
        self.assertEqual(db.cfg['mode'],'智能提醒')
        self.assertEqual(db.artwork(a['id']),svg)
        db.spend()
        self.assertEqual(prior.read_bytes(),before)

    def test_motion_never_leaks_artwork_to_history(self):
        html='<html><body><svg><circle r="10"><animate attributeName="r" values="10;5" dur="1s"/></circle></svg></body></html>'
        db=ledger.Ledger(self.folder)
        self.addCleanup(db.db.close)
        r=db.add(dict(self.target,kind='motion',svg=html,version='motion-test'))
        self.assertIn('已保存',r['status'])
        self.assertTrue(r['animated'])
        self.assertNotIn('svg',r)
        self.assertEqual(db.artwork(r['id']),html)
        bad=db.add(dict(self.target,kind='motion',svg='<img src="x">',version='motion-test'))
        self.assertEqual(bad['status'],'检测失败')
        with self.assertRaises(ValueError): db.artwork(bad['id'])
        self.assertNotIn('<img',json.dumps(bad))
        still=db.add(dict(self.target,kind='motion',svg=ART,version='motion-test'))
        self.assertFalse(still['animated'])
        self.assertEqual(db.used(),0)
