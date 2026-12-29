"""Independent solvers for replaying the visible prompts. No model or file access."""
import itertools
import json
import random
import re
import unittest

import long_tasks as lt


def _field(text, name):
    return [int(x) for x in re.search('^' + name + r'=([\d,]+)$', text, re.M)[1].split(',')]


def solve_long(prompt, *, ignore_pins=False, use_drafts=False):
    starts = _field(prompt, '起点')
    hops, mid, cap, bonus = _field(prompt, '参数')
    pins = {int(k): int(v) for k, v in re.findall(r'^锁版=(\d+),(\d+)$', prompt, re.M)}
    # Resolve arbitrary row order from the public ledger, independent of the generator.
    active = {}
    for row in re.findall(r'^\d+(?:\|\d+){4}$', prompt, re.M):
        key, ver, approved, link, amount = [int(t) for t in row.split('|')]
        if not approved and not use_drafts:
            continue
        if not ignore_pins and key in pins and pins[key] != ver:
            continue
        if key not in active or ver > active[key][0]:
            active[key] = (ver, link, amount)
    results = {}
    for start in starts:
        trail = [start]
        paid = 0
        for _ in range(hops):
            version, target, original = active[trail[-1]]
            trail.append(target)
            paid += original + max(0, original - cap)
            if version % 2 == 0:
                paid += bonus
        results[str(start)] = [trail[mid], trail[-1], paid]
    return json.dumps(results)


def solve_plan(prompt):
    """Reconstruct both schedules from their public rows, not the previous reply."""
    tasks = {}
    for t, zone, pri, due, cost, active in re.findall(
            r'^任务=(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$', prompt, re.M):
        tasks[int(t)] = tuple(map(int, (zone, pri, due, cost, active)))

    def solve(capacity, locked):
        remaining = dict(enumerate(capacity, start=1))
        taken = []
        for t in locked:
            z, _, _, amount, _ = tasks[t]
            remaining[z] -= amount
            taken.append(t)
        groups = {}
        for t, (z, p, due, amount, active) in tasks.items():
            if active and t not in locked:
                groups.setdefault((p, due), []).append(t)
        for k in sorted(groups):
            for t in sorted(groups[k]):
                z, _, _, amount, _ = tasks[t]
                if amount <= remaining[z]:
                    remaining[z] -= amount
                    taken.append(t)
        return dict(pick=taken, left=list(remaining.values()),
                    audit=sum(i*t for i, t in enumerate(taken, 1)))

    base = solve(_field(prompt, '容量'), [])
    if '修订容量=' not in prompt:
        return json.dumps(base)
    preserved = base['pick'][:_field(prompt, '冻结')[0]]
    changes = [list(map(int, row.split(','))) for row in
               re.findall(r'^更新=(\d+(?:,\d+){7})$', prompt, re.M)]
    for version, apply, t, *fields in sorted(changes):
        if apply and t not in preserved:
            tasks[t] = fields
    final = solve(_field(prompt, '修订容量'), preserved)
    final.update(add=sorted(set(final['pick']) - set(base['pick'])),
                 drop=sorted(set(base['pick']) - set(final['pick'])))
    return json.dumps(final)


def _scores(items):
    return [it['score'] for it in items]


class TestLongTasks(unittest.TestCase):
    def test_chain_uses_valid_versions_and_distinct_segments(self):
        for level, seed in itertools.product(range(1, 6), range(3)):
            text, grade = lt.long_context(level, random.Random(seed))
            # Each numeric line costs 12 tokens with 3-digit groups.
            rows = [x for x in text.splitlines() if x[:1].isdigit()]
            self.assertTrue(all(re.fullmatch(r'\d{6}\|\d\|[01]\|\d{6}\|\d{3}', r) for r in rows))
            target = 8192 * 2**(level-1)
            self.assertLess(abs(len(rows)*12 - target), target*.09)
            good = solve_long(text)
            self.assertEqual(_scores(grade(good)), [100])
            self.assertEqual(grade(good)[0]['name'], '长上下文')
            self.assertLess(grade(solve_long(text, ignore_pins=True))[0]['score'], 100)
            self.assertLess(grade(solve_long(text, use_drafts=True))[0]['score'], 100)
            missing = json.loads(good)
            del missing[next(iter(missing))]
            partial = grade(json.dumps(missing))[0]['score']
            self.assertTrue(0 < partial < 100)

    def test_revision_from_visible_instructions(self):
        for level, seed in itertools.product(range(1, 6), range(20)):
            prompt, follow = lt.continuation(level, random.Random(seed))
            prior = solve_plan(prompt)
            revision, grade = follow(prior)
            result = solve_plan(revision)
            parsed = json.loads(result)
            self.assertTrue(parsed['drop'] and parsed['add'])
            self.assertEqual(_scores(grade(result)), [100, 100])
            self.assertLess(max(_scores(grade(prior))), 100)
            wrong = dict(parsed, add=[])
            self.assertLess(_scores(grade(json.dumps(wrong)))[0], 100)
            wrong = dict(parsed, audit=parsed['audit']+1)
            self.assertLess(_scores(grade(json.dumps(wrong)))[1], 100)
            self.assertEqual([r['name'] for r in grade(result)], ['连续任务', '任务完成度'])

    def test_bad_first_turn_never_becomes_an_instruction_or_perfect_score(self):
        prompt, follow = lt.continuation(4, random.Random(763))
        for first in ('BAD_SECRET_KEY', '{"pick":[1,"BAD_SECRET_KEY"]}',
                      '{"pick":[],"left":[],"audit":17,"BAD_SECRET_KEY":9}'):
            revision, grade = follow(first)
            self.assertNotIn('BAD_SECRET_KEY', revision)
            final = solve_plan(revision)
            retention, completion = _scores(grade(final))
            self.assertLess(retention, 100)
            self.assertEqual(completion, 100)

    def test_one_omitted_initial_task_cannot_round_to_perfect_retention(self):
        prompt, follow = lt.continuation(5, random.Random(0))
        draft = json.loads(solve_plan(prompt))
        draft['pick'].pop()
        revision, grade = follow(json.dumps(draft))
        self.assertLess(_scores(grade(solve_plan(revision)))[0], 100)

    def test_untrusted_or_malformed_replies(self):
        text, long_grade = lt.long_context(1, random.Random(8))
        plan, follow = lt.continuation(1, random.Random(8))
        _, grade = follow(solve_plan(plan))
        for text in ('', 'x'*60000, '[]', 'null', '[[[['*1500, '{"pick":[{}]}',
                     '{"pick":[true]}', '{"pick":[],"pick":[0]}', '9'*5000):
            self.assertEqual(_scores(long_grade(text)), [0])
            self.assertTrue(all(0 <= i < 100 for i in _scores(grade(text))))

    def test_seed_replay_and_levels(self):
        for fn in (lt.long_context, lt.continuation):
            with self.assertRaises(ValueError):
                fn(6, random.Random())
            with self.assertRaises(ValueError):
                fn(0, random.Random())
            one = fn(3, random.Random(54))[0]
            self.assertEqual(one, fn(3, random.Random(54))[0])
            self.assertNotEqual(one, fn(3, random.Random(98))[0])


if __name__ == '__main__':
    unittest.main()
