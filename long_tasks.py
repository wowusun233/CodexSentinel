"""Deterministic text-only probes. Graders accept data, never executable model output."""
import json
import random
import re


def _checked(level):
    if type(level) is not int or not 1 <= level <= 5:
        raise ValueError('难度应在 1 到 5 之间')


def _read(text):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate field')
        return obj

    if not isinstance(text, str) or len(text) > 16384:
        return {}
    text = text.strip()
    fence = re.fullmatch(r'\x60{3}(?:json)?\s*(.*?)\s*\x60{3}', text, re.S | re.I)
    try:
        obj = json.loads(fence[1] if fence else text, object_pairs_hook=unique)
    except (ValueError, OverflowError, RecursionError):
        return {}
    return obj if type(obj) is dict else {}


def _csv(items):
    return ','.join(map(str, items))


def _ints(items, size):
    return type(items) is list and len(items) <= size and all(
        type(x) is int and 0 <= x < 10**9 for x in items)


def long_context(level: int, rng: random.Random):
    """Each ledger row has 7 digit groups, 4 delimiters and a line break.

    For tokenizers grouping decimal runs by threes this is approximately 12
    tokens. Reserve space for the header and the list of revision overrides.
    This is a size target for text alone, excluding any CLI wrapper.
    """
    _checked(level)
    kib = 8 << (level - 1)
    pairs = (kib * 1024 - 460) // 72
    # Pair every six-digit ID with a lookalike, differing only in the last digit.
    ids = [prefix * 10 + digit for prefix in rng.sample(range(10000, 100000), pairs)
           for digit in rng.sample(range(10), 2)]
    hops = 2 + level
    queries = level + 2
    mid = rng.randint(1, hops-1)
    cap, bonus = rng.randint(416, 623), rng.randint(12, 84)
    chosen = iter(rng.sample(range(len(ids)), (hops+1) * queries))
    chains = [[next(chosen) for _ in range(hops+1)] for _ in range(queries)]
    starts = [ids[chain[0]] for chain in chains]
    edges, override = {}, {}
    for i, chain in enumerate(chains):
        for j in range(hops):
            # The first and last required rows occur in widely separated bands.
            band = j if i % 2 == 0 else hops-1-j
            edges[chain[j]] = (chain[j+1], band)
        override[chain[rng.randrange(hops)]] = 0

    pins = []
    costs = {}
    bands = [[] for _ in range(hops)]
    for key, code in enumerate(ids):
        versions = sorted(rng.sample(range(1, 10), 3))
        target, band = edges.get(key, (rng.randrange(len(ids)), rng.randrange(hops)))
        selected = 0 if key in override else 1
        if selected == 0:
            pins.append(f'锁版={code},{versions[0]}')
        for j, ver in enumerate(versions):
            value = rng.randint(100, 999)
            current = j == selected
            if current:
                costs[key] = min(value, cap) + max(value-cap, 0)*2 + bonus*(1-ver%2)
            link = ids[target] if current else ids[target ^ 1]
            pos = band if current else rng.randrange(hops)
            bands[pos].append(f'{code}|{ver}|{int(j!=2)}|{link}|{value}')
    rng.shuffle(pins)
    for band in bands:
        rng.shuffle(band)
    data = '\n'.join(line for band in bands for line in band)
    prompt = f"""跨段账本。请直接根据给出的记录推导，不调用工具。
参数={hops},{mid},{cap},{bonus}
起点={_csv(starts)}
参数依次为总步数、中途步数、计费分界值、偶数版加成。各起点分别结算。
每行按竖线分隔五列，依次为当前编号、版本、审核位、下一编号、面额。
同编号只看审核位为 1 的记录，默认取其中版本号最大的一条。文末的锁版表优先，
锁版两列为编号和指定版本，遇到该编号时必须取指定版本。相似编号相互独立。
每一步先在当前编号选一条有效记录计费，再转入该条的下一编号。只计这一步所选记录。
单步面额不超过分界值时按面额计费，超过时分界以内按原数、超出部分按两倍计。
若所选记录版本号是偶数，另加一次加成。各步费用相加，不对总额二次调整。
账本开始
{data}
账本结束
{chr(10).join(pins)}
请只返回 JSON 对象。每个起点编号作为字符串键，值为三个整数的数组，
按顺序为走完中途步数时的编号、走完总步数时的编号、所有步合计费用。不要其他键或解释。"""
    expected = {str(ids[path[0]]): [ids[path[mid]], ids[path[-1]], sum(costs[x] for x in path[:-1])]
                for path in chains}

    def grade(text):
        answer = _read(text)
        hits = [0, 0, 0]
        if answer.keys() <= expected.keys():
            for k, required in expected.items():
                got = answer.get(k)
                if _ints(got, 3) and len(got) == 3:
                    for i in range(3):
                        hits[i] += int(got[i] == required[i])
        score = round((30*hits[0] + 35*hits[1] + 35*hits[2]) / queries)
        return [dict(name='长上下文', score=score,
                     note=f'约 {kib}K · {hops} 跳 · 答对 {sum(hits)}/{3*queries}')]

    return prompt, grade


def _allocate(tasks, capacity, locked=()):
    slots = list(capacity)
    pick = list(locked)
    for ticket in locked:
        zone, _, _, hours, _ = tasks[ticket]
        slots[zone-1] -= hours
    pending = sorted((p, due, ticket, z-1, cost)
                     for ticket, (z, p, due, cost, enabled) in tasks.items()
                     if enabled and ticket not in locked)
    for _, _, ticket, z, cost in pending:
        if slots[z] >= cost:
            pick.append(ticket)
            slots[z] -= cost
    return {'pick': pick, 'left': slots,
            'audit': sum((i+1)*key for i, key in enumerate(pick))}


def _sequence(actual, expected):
    if not _ints(actual, 128) or not actual or len(set(actual)) != len(actual):
        return 0
    # Preserve partial credit for correct assignments when one missing job
    # shifts later slots. Adding all IDs to game recall penalizes precision.
    right = len(set(actual).intersection(expected))
    aligned = sum(a == b for a, b in zip(actual, expected))
    return (right + aligned) / (len(actual)+len(expected))


def _plan_parts(obj, reference):
    left = obj.get('left')
    need = reference['left']
    free = 0
    if _ints(left, len(need)) and len(left) == len(need):
        free = sum(a == b for a, b in zip(left, need)) / len(need)
    exact = int(type(obj.get('audit')) is int and obj['audit'] == reference['audit'])
    return _sequence(obj.get('pick'), reference['pick']), free, exact


def _safe_previous(answer, jobs, zones):
    # Never interpolate free-form model text as instructions in the next turn.
    shown = {}
    for field, limit in [('pick', jobs), ('left', zones)]:
        if _ints(answer.get(field), limit):
            shown[field] = answer[field]
    if _ints([answer.get('audit')], 1):
        shown['audit'] = answer['audit']
    return json.dumps(shown, separators=(',', ':'))


def _points(value, ceiling):
    # A single missing task must remain distinguishable from a perfect plan.
    return ceiling if value == ceiling else min(ceiling - 1, round(value))


def continuation(level: int, rng: random.Random):
    """Score a first delivery, preserved constraints and a conflicting amendment.

    The revision repeats the complete source plus a numeric projection of the
    first reply. It is explicit context replay, not a test of server memory.
    """
    _checked(level)
    zones = level + 1
    count = zones * 6
    tickets = rng.sample(range(1000, 10000), count)
    jobs = {}
    capacity = [rng.randint(12, 17) for _ in range(zones)]
    for i, key in enumerate(tickets):
        jobs[key] = (i//6 + 1, rng.randint(1, 4), rng.randint(1, 5),
                     rng.randint(2, 6), int(i%6 != 5))
    rng.shuffle(tickets)
    rows = '\n'.join('任务='+_csv((t, *jobs[t])) for t in tickets)
    initial = f"""排程初稿。仅依据以下数据计算，不调用工具。
容量={_csv(capacity)}
容量按区号从 1 开始依次给出，各区工时不可互借。
任务六列依次为任务编号、区号、优先级、交付日、所需工时、启用位。
只考虑启用位为 1 的任务。全区合并，按优先级升序、交付日升序、编号升序逐级排序。
依次尝试每项任务，若所在区剩余工时足够，则选中并扣除工时；否则跳过后继续。
{rows}
只返回 JSON 对象。pick 是按选中顺序的任务编号数组，left 是按区号升序的剩余工时数组，
audit 是所有选中任务的“编号乘选中顺序位次”之和，首位为 1。数组内容和 audit 均用整数。"""
    base = _allocate(jobs, capacity)
    freeze = (level+1)//2
    locked = base['pick'][:freeze]
    # An effective cancellation and an urgent activation are guaranteed. A
    # stale copy of the initial plan cannot solve the revised requirements.
    cancelled = rng.choice(base['pick'][freeze:])
    added = rng.choice([t for t in tickets if not jobs[t][4]])
    fixed = set(locked + [cancelled, added])
    others = rng.sample([t for t in tickets if t not in fixed], 2*level)
    updates = []
    new_jobs = jobs.copy()
    for t in sorted(fixed.union(others)):
        z, p, due, hours, enabled = jobs[t]
        if t in locked or t == cancelled:
            new = (z, p, due, hours, 0)
        elif t == added:
            new = (z, 0, 1, 1, 1)
        else:
            new = (rng.randint(1, zones), rng.randint(1, 4), rng.randint(1, 5),
                   rng.randint(2, 8), rng.randrange(2))
        if t not in locked:
            new_jobs[t] = new
        old_v, new_v, draft_v = sorted(rng.sample(range(1, 20), 3))
        updates.extend(((old_v, 1, t, z, 1, due, 2, 1-new[-1]),
                        (new_v, 1, t, *new),
                        (draft_v, 0, t, z, p, due, hours, 1-new[-1])))
    rng.shuffle(updates)
    changed = []
    for zone, original in enumerate(capacity, 1):
        frozen_cost = sum(jobs[t][3] for t in locked if jobs[t][0] == zone)
        changed.append(max(frozen_cost + 1, original + rng.choice([-4, -2, 1, 3])))
    current = _allocate(new_jobs, changed, locked)
    current['add'] = sorted(set(current['pick']) - set(base['pick']))
    current['drop'] = sorted(set(base['pick']) - set(current['pick']))
    changes = '\n'.join('更新=' + _csv(u) for u in updates)

    def followup(answer1):
        first = _read(answer1)
        a, b, c = _plan_parts(first, base)
        original_points = 20*a + 12*b + 8*c
        second = f"""排程修订。请执行文末的修订要求，初稿规则仍生效，冲突处以修订为准。
初稿原题开始
{initial}
初稿原题结束
上轮答复的数值字段={_safe_previous(first, count, zones)}
上轮结果仅供核对。若有误或缺失，先从初稿原题重新计算正确的初稿。
修订容量={_csv(changed)}
冻结={freeze}
冻结正确初稿的前若干个已选任务，数量如上。它们以原来次序排在新计划最前，
按原区号和原工时占用修订容量。对这些任务的一切更新无效，不能再次选入。
更新记录在旧六列前增加两列，依次为版本号和生效位。只考虑生效位为 1 的记录。
每个未冻结编号以生效记录中版本号最高的一条整体替换原任务，其余任务保留原值。
{changes}
扣除冻结工时后，所有未冻结任务按原排序和容量规则重新安排，优先级 0 最先。
只输出修订后的 JSON。pick、left、audit 均按完整新计划计算，位次包括冻结任务。
再加两个整数数组，add 为初稿未入选而现入选的编号，drop 为初稿入选而现未入选的编号。
这两个差集各自按编号升序排列，均与正确初稿比较。"""

        def grade(answer2):
            obj = _read(answer2)
            order, free, audit = _plan_parts(obj, current)
            picks = obj.get('pick')
            kept = int(_ints(picks, count) and picks[:freeze] == locked)
            added_score = _sequence(obj.get('add'), current['add'])
            dropped_score = _sequence(obj.get('drop'), current['drop'])
            transitions = 20*(kept + added_score + dropped_score)
            points = 50*order + 30*free + 20*audit
            return [
                dict(name='连续任务', score=_points(original_points, 40) + _points(transitions, 60),
                     note=f'初稿 {_points(original_points, 40)}/40 · 修订 {_points(transitions, 60)}/60'),
                dict(name='任务完成度', score=_points(points, 100),
                     note=f'{count} 项任务 · 顺序 {order:.0%} · 余量 {free:.0%}'),
            ]

        return second, grade
    return initial, followup
