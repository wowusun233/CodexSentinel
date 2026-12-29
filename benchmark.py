"""Three independent, automatically graded probes. Keep the version in baselines.

No model output is executed. Python arithmetic is interpreted over a small
allow-list. Tool use is inferred only from nonces present in the test fixture.
"""
import ast
import itertools
import json
import operator
import random
import re
import secrets

VERSION = "1.0"
CALLS = 3
_WEIGHTS = (20, 15, 25, 15, 10, 15)


def _item(name, passed, total, label):
    return {"name": name, "score": round(100 * passed / total),
            "note": f"{label} {passed}/{total}"}


def _answer(text):
    """Keep content scores when an otherwise valid JSON object has extra prose."""
    if len(text) > 16384:
        return {}, False
    text = text.strip()
    body = text[text.find("{"):text.rfind("}") + 1]
    unique = True

    def pairs(values):
        nonlocal unique
        obj = dict(values)
        unique &= len(obj) == len(values)
        return obj

    try:
        obj = json.loads(body, object_pairs_hook=pairs)
    except (ValueError, RecursionError, OverflowError):
        return {}, False
    if not isinstance(obj, dict):
        return {}, False
    return obj, unique and body == text and len(text.splitlines()) == 1


def _puzzle(rng):
    # The clues uniquely determine the seats. Vary the labels, not the difficulty.
    seat = "".join(rng.sample("ABCDEF", 6))
    a, b, c, d, e, f = seat
    lock = rng.randrange(1, 105)
    queue = "".join(rng.sample("JKMNPQR", 7))
    moved = queue[2:] + queue[:2]
    moved = moved[0] + moved[1:5][::-1] + moved[5:]
    moved = moved[-1] + moved[1:-1] + moved[0]
    digits = sorted([0] + rng.sample([2, 4, 6, 8], 2) + rng.sample([1, 3, 5, 7, 9], 3))
    count = sum(i != 0 and k % 2 == 0 and (i+j+k) % 3 != 0
                for i, j, k in itertools.permutations(digits, 3))
    tag = "K" + str(rng.randrange(10000, 99999))
    prompt = f"""独立完成这四题。无需访问文件或网络。
seat：A 到 F 六人坐成一排。{e} 紧挨在 {d} 右边，{c} 和 {f} 中间恰有两人，
{b} 紧挨在 {a} 右边，{f} 在 {e} 右边，{d} 在 {b} 右边且两者中间恰有一人，
{a} 在 {c} 左边。按从左到右给出六个大写字母拼成的字符串。
lock：找出 0 至 104 之间的整数，除以 3 余 {lock%3}，除以 5 余 {lock%5}，除以 7 余 {lock%7}。
queue：初始字符串为 {queue}。依次执行，先把开头两个字符按原序移到末尾，
再把当前第 2 至第 5 位（含两端，从 1 起）逆序，最后交换首尾字符。求最终字符串。
count：从数字 {','.join(map(str, digits))} 中选三个不同的数字排成三位数。
百位不能是 0，要求该数为偶数且不能被 3 整除。问共有多少个不同的数？
最终只返回单行 JSON 对象，无解释和代码框。键按 seat,lock,queue,count,tag 顺序各出现一次，
不得增加其他键。lock 和 count 用 JSON 整数，其他值用字符串。tag 必须为 "{tag}"。"""
    return prompt, {"seat": seat, "lock": lock, "queue": moved, "count": count, "tag": tag}


def _grade_puzzle(text, expected):
    obj, single_line = _answer(text)
    keys = tuple(expected)
    solved = sum(type(obj.get(k)) in (int, str) and str(obj[k]).strip().upper() == str(expected[k])
                 for k in keys[:-1])
    rules = (single_line, tuple(obj) == keys,
             all(type(obj.get(k)) is int for k in ("lock", "count")),
             all(isinstance(obj.get(k), str) for k in ("seat", "queue", "tag")),
             obj.get("tag") == expected["tag"])
    return [_item("逻辑推理", solved, 4, "独立题目答对"),
            _item("指令遵循", sum(rules), len(rules), "输出规则满足")]


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
        ast.GtE: operator.ge, ast.Eq: operator.eq, ast.NotEq: operator.ne}


def _arithmetic(node, n):
    """Interpret only bounded integers, arithmetic and simple piecewise choices."""
    if isinstance(node, ast.Name) and node.id == "n":
        return n
    if isinstance(node, ast.Constant) and type(node.value) is int:
        value = node.value
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _arithmetic(node.operand, n) * (-1 if isinstance(node.op, ast.USub) else 1)
    elif isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        value = _OPS[type(node.op)](_arithmetic(node.left, n), _arithmetic(node.right, n))
    elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
          and node.func.id in ("min", "max") and len(node.args) >= 2 and not node.keywords):
        fn = min if node.func.id == "min" else max
        value = fn(_arithmetic(x, n) for x in node.args)
    elif isinstance(node, ast.IfExp) and isinstance(node.test, ast.Compare):
        test = node.test
        left = _arithmetic(test.left, n)
        pred = True
        for op, right_node in zip(test.ops, test.comparators):
            right = _arithmetic(right_node, n)
            if type(op) not in _CMP:
                raise ValueError
            pred = pred and _CMP[type(op)](left, right)
            left = right
        value = _arithmetic(node.body if pred else node.orelse, n)
    else:
        raise ValueError
    if abs(value) > 10**12:
        raise ValueError
    return value


def _program(rng):
    free, limit = rng.randint(5, 16), rng.randint(15, 34)
    unit, size, price = rng.randint(2, 5), rng.randint(5, 9), rng.randint(9, 23)
    cap = unit * limit + 5 * price + rng.randint(1, price - 1)
    edge = free + limit
    def correct(n):
        excess = n - free
        if excess <= 0:
            return 0
        if excess <= limit:
            return unit * excess
        return min(cap, unit * limit + ((excess - limit - 1) // size + 1) * price)
    cases = [0, free - 1, free, free + 1, free + 3, edge - 1, edge, edge + 1,
             edge + size - 1, edge + size, edge + size + 1, edge + 3 * size,
             edge + 5 * size, edge + 5 * size + 1, edge + 6 * size, 10000]
    prompt = f"""编写一个计算总价的 Python 整数表达式。n 是 0 到 10000 的整数用量。
前 {free} 个单位免费，接下来的 {limit} 个单位每个 {unit} 元。超过这两段后，
仅对超出的部分按每 {size} 个单位一包收 {price} 元，不足一包按整包收。
所有费用相加后封顶 {cap} 元。
只能使用变量 n、整数常量、括号、+ - * // %、min 和 max（至少两个整数参数），
也可以使用 a if 条件 else b，其中条件只能是整数间的比较（< <= > >= == !=）。
每个中间值的绝对值不得超过 10 的 12 次方。最终只返回一个简短表达式，
不超过 500 字符，不写函数、赋值、解释或代码框。无需读取文件或访问网络。"""
    return prompt, {n: correct(n) for n in cases}


def _grade_program(text, cases):
    text = text.strip()
    if len(text) <= 540:
        text = re.sub(r"^\x60\x60\x60(?:python|py)?\s*|\s*\x60\x60\x60$", "", text).strip()
    invalid = {"name": "编程能力", "score": 0, "note": "未返回合规的整数表达式"}
    if not text or len(text) > 500:
        return invalid
    try:
        root = ast.parse(text, mode="eval").body
        if sum(1 for _ in ast.walk(root)) > 200:
            return invalid
    except (ValueError, SyntaxError, RecursionError, OverflowError):
        return invalid
    passed = 0
    for n, expected in cases.items():
        try:
            passed += _arithmetic(root, n) == expected
        except ZeroDivisionError:
            continue
        except (ValueError, RecursionError, OverflowError):
            return invalid
    return _item("编程能力", passed, len(cases), "计费边界用例通过")


def _records(rng):
    # Five different records share each serial, one in each batch.
    numbers = rng.sample(range(10000000, 100000000), 320)
    records = {f"{batch}-{serial:03d}": numbers[64 * i + serial]
               for i, batch in enumerate("ABCDE") for serial in range(64)}
    targets = [f"{batch}-{rng.randrange(64):03d}" for batch in "ABCDE"]
    rng.shuffle(targets)
    proof = [secrets.token_hex(8) for _ in range(2)]
    files = {f"ticket-{i}.txt": f"proof={t}\n" for i, t in enumerate(proof, 1)}
    ids = rng.sample("JKMNPQRSTUV", 6)
    jobs = [(ids[i], status, priority, rng.randint(10, 40))
            for i, (status, priority) in enumerate(
                [("open", 3), ("open", 1), ("closed", 0), ("open", 2), ("open", 1), ("blocked", 1)])]
    opened = sorted((j for j in jobs if j[1] == "open"), key=lambda j: (j[2], j[0]))
    rng.shuffle(jobs)
    expected = {"lookup": [records[k] for k in targets], "proof": proof,
                "order": "".join(j[0] for j in opened), "total": sum(j[3] for j in opened),
                "skipped": "".join(sorted(j[0] for j in jobs if j[1] != "open")),
                "urgent": sum(j[3] for j in opened if j[2] == 1)}
    table = "\n".join(f"{k}={v}" for k, v in records.items())
    queue = "\n".join(",".join(map(str, j)) for j in jobs)
    prompt = f"""请完成下面三个互相独立的任务。只读操作，不修改任何文件，不访问网络。
任务一。以下是批次编号和对应的整数值。
{table}
按给定顺序提取这五项的值，组成 JSON 整数数组 lookup：{', '.join(targets)}。
任务二。使用本地只读工具读取当前目录的 ticket-1.txt 和 ticket-2.txt，按照文件编号顺序，
把各文件 proof= 后的字符串组成数组 proof。不要读取其他文件。若无法读取，填空字符串。
任务三。下面是另一份工单表，每行依次为单个字母编号、状态、优先级、分钟数。
{queue}
只安排 open 的工单。order 是已安排编号按优先级升序、同级按字母升序拼接的字符串，
total 是已安排分钟数之和，skipped 是所有未安排编号按字母升序拼接的字符串，
urgent 是已安排且优先级为 1 的分钟数之和。字符串中不要用分隔符。
最终只给出一个 JSON 对象，字段为 lookup、proof、order、total、skipped、urgent。"""
    return prompt, files, expected


def _grade_records(text, expected):
    obj, _ = _answer(text)
    def hits(k):
        actual = obj.get(k)
        if not isinstance(actual, list) or len(actual) > len(expected[k]):
            return 0
        return sum(type(x) is type(y) and x == y for x, y in zip(actual, expected[k]))
    done = sum(obj.get(k) == expected[k] for k in ("order", "total", "skipped", "urgent"))
    return [_item("长上下文", hits("lookup"), 5, "320 条记录中找对"),
            _item("工具调用", hits("proof"), 2, "只读文件口令取回"),
            _item("任务完成度", done, 4, "工单交付项符合")]


def run(ask, progress):
    """Propagate runner errors. Incomplete probes must not lower the baseline."""
    rng = random.SystemRandom()
    progress("1/3  逻辑推理与指令遵循")
    prompt, expected = _puzzle(rng)
    details = _grade_puzzle(ask(prompt), expected)
    progress("2/3  编程与边界测试")
    prompt, cases = _program(rng)
    details.append(_grade_program(ask(prompt), cases))
    progress("3/3  长上下文、只读工具与工单处理")
    prompt, files, expected = _records(rng)
    details.extend(_grade_records(ask(prompt, files), expected))
    score = round(sum(item["score"] * weight for item, weight in zip(details, _WEIGHTS)) / 100)
    return {"score": score, "details": details}
