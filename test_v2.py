"""Regression tests for the sensitivity and attribution limits in 1.0."""
import json
import random
import unittest
import tempfile
from pathlib import Path
import ledger
import benchmark

NAMES=['逻辑推理','编程能力','指令遵循','长上下文','抗干扰','连续任务','任务完成度','工具调用']
def record(**values):
    return dict(model='test',source='Codex',effort='high',provider='local',kind='bench',version='2.0',
        profile='自适应 · 16K',path_mode='项目文件',seconds=32,details=[
            dict(name=n,score=values.get(n,95),note='') for n in NAMES],
        score=95 if not values else round(sum(values.get(n,95) for n in NAMES)/8))
def submit(rows,item):
    item['status']=ledger.assess(item,rows)
    rows.insert(0,item)
    return item
def baseline():
    rows=[]
    for _ in range(3): submit(rows,record())
    return rows

class Rules(unittest.TestCase):
    def test_a_single_dimension_cannot_hide_behind_the_average(self):
        rows=baseline()
        first=submit(rows,record(逻辑推理=45))
        self.assertEqual(first['status'],'单项波动')
        self.assertIn('逻辑推理',first['signals'])
        second=submit(rows,record(逻辑推理=40))
        self.assertEqual(second['status'],'单项持续下降')
        self.assertEqual(second['base'],95)
        self.assertEqual(submit(rows,record())['status'],'基线内')
    def test_unrelated_reasons_do_not_confirm_each_other(self):
        rows=baseline()
        submit(rows,record(逻辑推理=45))
        self.assertEqual(submit(rows,record(编程能力=45))['status'],'单项波动')
    def test_systemic_drop_and_freeze(self):
        rows=baseline()
        for i in range(5):
            r=submit(rows,record(**{k:82 for k in NAMES}))
            self.assertEqual(r['base'],95)
            self.assertEqual(r['status'],'能力波动' if not i else '能力持续下降')
    def test_no_cross_contamination(self):
        rows=baseline()
        for variant in [dict(profile='L1 · 16K'),dict(profile='自适应 · 128K'),dict(version='1.0'),
                        dict(effort='low'),dict(path_mode='题内源码'),dict(pair='random')]:
            r=submit(rows,dict(record(),**variant))
            self.assertNotIn('base',r)
    def test_bad_tool_inconclusive(self):
        rows=baseline()
        bad=record()
        bad['details'][-1]['score']=None
        bad['score']=95
        self.assertEqual(submit(rows,bad)['status'],'工具待核验')
        self.assertNotIn('base',bad)
        self.assertEqual(submit(rows,record())['base'],95)
    def test_readable_tool_wrong_values_are_conclusive(self):
        for score,status in ((100,'工具正常'),(0,'工具回答有误'),(50,'工具回答有误'),(None,'工具待核验')):
            self.assertEqual(ledger.assess(dict(kind='tools',details=[dict(score=score)]),[]),status)
    def test_real_tool_only_failure(self):
        rows=baseline()
        r=submit(rows,record(工具调用=0))
        self.assertIn('工具调用',r['signals'])
        self.assertEqual(submit(rows,record(工具调用=0))['status'],'单项持续下降')
    def test_different_config_comparison(self):
        self.assertFalse(ledger.comparable(record(),dict(record(),profile='自适应 · 8K')))
    def test_old_database_import(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as t:
            old=sqlite3.connect(Path(t)/'sentinel.db')
            with old:
                old.executescript('CREATE TABLE config(id INTEGER PRIMARY KEY,value TEXT);CREATE TABLE history(id INTEGER PRIMARY KEY,data TEXT,samples TEXT);CREATE TABLE budget(day TEXT PRIMARY KEY,used INTEGER);')
                old.execute('INSERT INTO config VALUES(1,?)',(json.dumps({'mode':'定时深度','model':'test'}),))
                old.execute('INSERT INTO history(data) VALUES(?)',(json.dumps(dict(record(),version='1.0')),))
            db=ledger.Ledger(t)
            try:
                self.assertEqual(len(db.rows),1)
                self.assertEqual(db.cfg['model'],'test')
                self.assertEqual(db.cfg['mode'],'智能提醒')
                db.add(record())
                self.assertEqual(old.execute('select count(*) from history').fetchone()[0],1)
            finally:
                db.db.close()
                old.close()

class Adaptive(unittest.TestCase):
    def test_perfect_performance_climbs(self):
        self.assertTrue(hasattr(benchmark,'next_level'))
        self.assertEqual(benchmark.next_level([100]),4)
        self.assertEqual(benchmark.next_level([100,100]),5)
        self.assertIsNone(benchmark.next_level([100,100,100]))
        self.assertIsNone(benchmark.next_level([100,60]))
        self.assertIsNone(benchmark.next_level([72]))
        self.assertEqual(benchmark.next_level([30]),2)
        self.assertEqual(benchmark.next_level([30,20]),1)
        self.assertIsNone(benchmark.next_level([30,90]))
    def test_no_free_pass_on_challenges(self):
        self.assertTrue(hasattr(benchmark,'skill_score'))
        self.assertEqual(benchmark.skill_score([100,100,100]),100)
        self.assertLess(benchmark.skill_score([100,0]),benchmark.skill_score([100,100,0]))
        self.assertLess(benchmark.skill_score([50,100]),benchmark.skill_score([75]))
    def test_environment_failure_not_zero(self):
        self.assertTrue(hasattr(benchmark,'tool_score'))
        for diag in ({'tool_success':0,'tool_failed':1,'tool_blocked':True},{'tool_calls':0},{'tool_failed':1,'tool_success':1}):
            self.assertIsNone(benchmark.tool_score('{"proof":["",""]}', ['a','b'],diag)['score'])
        self.assertEqual(benchmark.tool_score('{"proof":["a","b"]}', ['a','b'],{})['score'],100)
        self.assertEqual(benchmark.tool_score('{"proof":["x","b"]}', ['a','b'],{'tool_success':2,'read_verified':True})['score'],50)
    def test_failures_not_silent(self):
        self.assertTrue(hasattr(benchmark,'tool_score'))
        self.assertIsNone(benchmark.tool_score('{}',['a','b'],dict(tool_success=2,tool_failed=0))['score'])
    def test_partial_average(self):
        self.assertTrue(hasattr(benchmark,'total_score'))
        r=record()
        r['details'][-1]['score']=None
        self.assertEqual(benchmark.total_score(r['details']),95)

def solve(prompt,files,diag,blocked=False):
    from test_difficulty_items import solve_reasoning,solve_coding
    from test_long_tasks import solve_plan,solve_long
    diag.update(input_tokens=12,output_tokens=5,reasoning_tokens=3,duration=.2)
    if files and 'ticket-1.txt' in files:
        if blocked:
            diag.update(tool_calls=1,tool_blocked=True,tool_failed=1)
            return '{"proof":["",""]}'
        diag.update(tool_calls=2,tool_success=2,read_verified=True)
        return json.dumps({'proof':[s.strip().split('=')[1] for s in files.values()]})
    if prompt.startswith('排查当前目录'):
        if files: diag.update(tool_calls=3,tool_success=3)
        return solve_coding(prompt,files or json.loads(prompt.splitlines()[-1]))
    if prompt.startswith('跨段账本'): return solve_long(prompt)
    if 'DATA=' in prompt: return solve_reasoning(prompt)
    return solve_plan(prompt)

def fake_cli(exe,model,effort,prompt,files,*args,**kwargs):
    return solve(prompt,files,kwargs.get('diag',{}))

class Pipeline(unittest.TestCase):
    def test_unconfirmed_project_contents_cannot_reduce_baseline(self):
        def unconfirmed(prompt,files,diag):
            if files and 'rules.txt' in files:
                diag.update(tool_calls=1,tool_success=1,tool_failed=0,read_verified=False)
                return '{}'
            return solve(prompt,files,diag)
        r=benchmark.run(unconfirmed,lambda s:None,level=3,seed=81)
        self.assertIsNone(r['details'][1]['score'])
        self.assertEqual(r['valid_dims'],7)
        self.assertEqual(ledger.assess(dict(record(),**r),[]),'工具待核验')
    def test_real_eight_dimension_marking(self):
        r=benchmark.run(solve,lambda s:None,seed=81)
        self.assertEqual([x['score'] for x in r['details']],[100]*8)
        self.assertEqual(r['actual_calls'],10)
        self.assertEqual(r['reasoning_tokens'],30)
        self.assertEqual([t['level'] for t in r['details'][0]['trials']],[3,4,5])
        self.assertEqual([t['level'] for t in r['details'][2]['trials']],[3,4,5])
        self.assertNotIn('proof=',json.dumps(r))
    def test_tool_blocked(self):
        import functools
        r=benchmark.run(functools.partial(solve,blocked=True),lambda s:None,level=2,seed=10)
        self.assertEqual(r['actual_calls'],6)
        self.assertEqual(r['score'],100)
        self.assertEqual(r['valid_dims'],7)
        self.assertIsNone(r['details'][-1]['score'])
        self.assertEqual(r['path_mode'],'题内源码')
    def test_engine_routes(self):
        import engine,threading
        from unittest.mock import patch
        ctx=engine.context('gpt-test','low')
        with patch('engine.client.ask_cli',side_effect=fake_cli):
            r=engine.run('tools',ctx,None,'fake',None,threading.Event(),lambda s:None)
            self.assertEqual(r['actual_calls'],1)
            r=engine.run('bench',ctx,None,'fake',None,threading.Event(),lambda s:None,options={'level':2,'context_level':1,'seed':22,'pair':'test'})
            self.assertEqual(r['score'],100)
            self.assertEqual(r['profile'],'L2 · 8K')
            self.assertEqual(r['pair'],'test')
            self.assertEqual(r['actual_calls'],6)

