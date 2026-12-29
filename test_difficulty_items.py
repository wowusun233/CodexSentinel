"""Offline answer oracles derived from the public task, not private expected values."""
import itertools
import json
import random
import re
import unittest
import difficulty_items as items


def solve_reasoning(prompt):
    config = json.loads(prompt.rsplit('DATA=', 1)[1])
    def fits(candidate, rule):
        kind, *args = rule
        ix = lambda a: candidate.index(a) + 1
        a, b = args[:2]
        if kind == 'prior':
            return ix(a) < ix(b)
        if kind == 'gap':
            return abs(ix(a)-ix(b)) == args[2]
        if kind == 'middle':
            return sorted([a, b, args[2]], key=ix)[1] == b
        if kind == 'sum':
            return ix(a) + ix(b) + ix(args[2]) == args[3]
        x = ix(a) < ix(b)
        y = ix(args[2]) < ix(args[3])
        if kind == 'xor': return x != y
        if kind == 'iff': return x == y
        if kind == 'if': return not x or y
        if kind == 'or': return x or y
        raise AssertionError(kind)
    matches = [''.join(path) for path in itertools.permutations(config['ids'])
               if all(fits(path,r) for r in config['rules'])]
    assert len(matches) == 1
    route = matches[0]
    costs = config['costs']
    peak = config['peak']
    cost = 0
    for slot, name in enumerate(route, 1):
        cost += costs[name] * slot
        if slot > 1 and costs[route[slot-2]] > costs[name]:
            cost += peak
    adjusted = list(route)
    for op, n in config['steps']:
        if op == 'rotate':
            adjusted = adjusted[n:] + adjusted[:n]
        elif op == 'reverse':
            adjusted[:n] = list(reversed(adjusted[:n]))
        elif op == 'swap':
            adjusted[n-1], adjusted[-n] = adjusted[-n], adjusted[n-1]
        else:
            raise AssertionError(op)
    records = sorted(config['rows'], key=lambda row: row[2])
    selected = {name: value for name, origin, rev, state, value in records
                if state=='ok' and origin==config['lane'] and rev<=config['cutoff']}
    values = dict(order=route, cost=cost, readout=''.join(adjusted),
                  catalog=[selected[name] for name in config['query']], tag=config['tag'],
                  size=len(route), head=route[0], tail=route[-1],
                  even=route[1::2], echo=config['lane'], rev=config['cutoff'])
    return json.dumps({k:values[k] for k in config['keys']},separators=(',',':'))


def solve_coding(prompt, files):
    # Alternative expressions (not the generator's implementation). Supply only repairs.
    config=json.loads(files['manifest.json'])
    p=config['params']
    fixes={
        'units':f"max(n-r-{p['free']}*(1 if v>={p['tier']} else 0),0)",
        'packs':f"-(-units//{p['width']})",
        'base':f"packs*{p['price']}+max(packs-{p['quota']},0)*({p['over']}-{p['price']})",
        'discount':f"(base*v*{p['pct']}+{p['bias']})//100 if d<={p['limit']} else 0",
        'extra':f"0 if not units else min({p['cap']},-((discount-base)//{p['div']})+({p['rush']} if d>={p['late']} else 0))",
        'credit':f"min(base-discount, r*{p['unit_credit']}) if v==2 and d<{p['late']} else 0",
        'total':f"max(0,min({p['ceiling']},base - discount - credit + extra))",
    }
    result={}
    for stage,filename in config['stages']:
        source=files[filename]
        # Identify faults independently using sample vectors and a safe interpreter.
        if not _equivalent(stage,source.split('return ')[1].strip(),p):
            result[filename]=fixes[stage]
    assert len(result)==config['repairs']
    return json.dumps(result)


def _equivalent(stage, expr, p):
    # Source is the application's own static fixture, never a model answer.
    # Interpret *only* the fixed expression templates using the checked DSL.
    evaluator=items._compile(expr)
    for v,d,n,r in itertools.product((0,1,2),(0,p['limit'],p['late'],30),
                                    (1,7,15,40,71,119,301,499,5000),(0,1,4)):
        units=max(0,n-r-(p['free'] if v>=p['tier'] else 0))
        packs=(units+p['width']-1)//p['width']
        base=min(packs,p['quota'])*p['price']+max(0,packs-p['quota'])*p['over']
        discount=(base*v*p['pct']+p['bias'])//100 if d<=p['limit'] else 0
        extra=0 if units==0 else min(p['cap'],(base-discount+p['div']-1)//p['div']+
                                    (p['rush'] if d>=p['late'] else 0))
        credit=min(base-discount,r*p['unit_credit']) if v==2 and d<p['late'] else 0
        total=min(p['ceiling'],max(0,base-discount-credit+extra))
        env=locals().copy()
        if evaluator(env) != env[stage]: return False
    return True


class DifficultyTests(unittest.TestCase):
    def test_every_schedule_has_one_solution_and_can_be_graded_independently(self):
        for level in range(1,6):
            for seed in range(4):
                with self.subTest(level=level,seed=seed):
                    prompt,files,grade = items.reasoning(level,random.Random(seed))
                    self.assertIsNone(files)
                    ans=solve_reasoning(prompt)
                    ret=grade(ans)
                    self.assertEqual([r['name'] for r in ret],['逻辑推理','指令遵循','抗干扰'])
                    self.assertEqual([r['score'] for r in ret],[100]*3)
                    data=json.loads(ans)
                    data['catalog']=[-1]*len(data['catalog'])
                    self.assertEqual([r['score'] for r in grade(json.dumps(data,separators=(',',':')))],[100,100,0])
                    self.assertLess(grade('explanation '+ans)[1]['score'],100)
                    self.assertLess(grade(ans.replace('"cost":','"cost":0,"cost":'))[1]['score'],100)
                    data['catalog']=json.loads(ans)['catalog']
                    data['order']=data['order'][::-1]
                    self.assertLess(grade(json.dumps(data))[0]['score'],100)
    def test_complexity_increases_with_level(self):
        prev=(0,0,0,0)
        for level in range(1,6):
            prompt,_,_=items.reasoning(level,random.Random(44))
            config=json.loads(prompt.rsplit('DATA=',1)[1])
            _,files,_=items.coding(level,random.Random(44))
            current=(len(config['ids']),len(config['query']),len(config['steps']),len(files))
            self.assertTrue(all(p<c for p,c in zip(prev,current)))
            prev=current
    def test_valid_repairs_full_score_and_unrepaired_or_invalid_code_cannot_pass(self):
        for level in range(1,6):
            for seed in range(8):
                with self.subTest(level=level,seed=seed):
                    prompt,files,grade=items.coding(level,random.Random(seed))
                    answer=solve_coding(prompt,files)
                    self.assertEqual(grade(answer)[0]['score'],100)
                    self.assertEqual(grade(answer)[0]['name'],'编程能力')
                    patch=json.loads(answer)
                    file=next(iter(patch))
                    patch[file]='0'
                    self.assertLess(grade(json.dumps(patch))[0]['score'],100)
                    if level>1:
                        patch.pop(file)
                        self.assertGreater(grade(json.dumps(patch))[0]['score'],0)
                    for expr in ("__import__('os').getcwd()", "().__class__", "a[0]", "5**99",
                                 "10//0", "str(1)", "n"*5000, "n if 1 else open('x')"):
                        patch[file]=expr
                        self.assertEqual(grade(json.dumps(patch))[0]['score'],0)
                    self.assertEqual(grade('{}')[0]['score'],0)
    def test_malformed_replies(self):
        for fn in [items.coding,items.reasoning]:
            _,_,grade=fn(4,random.Random(31))
            for body in ('', 'null', 'no valid output', '{}', '{"catalog":false,"order":[]}', '[]', '['*9999):
                for metric in grade(body):
                    self.assertEqual(metric['score'],0)
    def test_private_evaluator_handles_only_documented_numeric_subset(self):
        env={'n':7,'r':2,'v':1,'d':4}
        answer=items._compile('max(n*2-r,0) if v==1 and d<7 else 0')
        self.assertEqual(answer(env),12)
        for expr in ('r**1000','n.real','__import__("os")','[1,2]','min(n)', 'n if 1 else exit()', '1.1'):
            with self.assertRaises(ValueError):
                items._compile(expr)
