"""Offline probe tests. No calls to Codex or the network."""
import itertools
import json
import random
import re
import unittest

import benchmark_v1 as b


def solve_puzzle(prompt):
    e, d, c, f, second, a, f2, e2, d2, b2, a2, c2 = re.findall(
        r"[A-F]", prompt.split("六人坐成一排。")[1].split("。按")[0])
    assert (f, e, d, second, a, c) == (f2, e2, d2, b2, a2, c2)
    matches = []
    for seats in itertools.permutations("ABCDEF"):
        pos = seats.index
        if (pos(e) == pos(d)+1 and abs(pos(c)-pos(f)) == 3 and pos(second) == pos(a)+1
                and pos(f) > pos(e) and pos(d) == pos(second)+2 and pos(a) < pos(c)):
            matches.append("".join(seats))
    assert len(matches) == 1
    residues = [(int(n), int(r)) for n, r in re.findall(r"除以 (\d+) 余 (\d+)", prompt)]
    locks = [k for k in range(105) if all(k % n == r for n, r in residues)]
    assert len(locks) == 1
    queue = list(re.search(r"初始字符串为 ([A-Z]+)", prompt)[1])
    for _ in range(2):
        queue.append(queue.pop(0))
    queue[1:5] = reversed(queue[1:5])
    queue[0], queue[6] = queue[6], queue[0]
    digits = set(re.search(r"从数字 ([\d,]+)", prompt)[1].split(","))
    count = sum(len(set(str(x))) == 3 and set(str(x)) <= digits and x % 3 != 0
                for x in range(100, 1000, 2))
    return {"seat": matches[0], "lock": locks[0], "queue": "".join(queue),
            "count": count, "tag": re.search(r"K\d{5}", prompt)[0]}


def solve_program(prompt):
    f, l, u, s, p, cap = map(int, re.findall(r"[0-9]+", " ".join(prompt.splitlines()[1:4])))
    return f"min({cap},min(max(0,n-{f}),{l})*{u}+max(0,(n-{f+l}+{s-1})//{s})*{p})"


def solve_records(prompt, files):
    table = dict(re.findall(r"([A-E]-\d{3})=(\d+)", prompt))
    assert len(table) == 320
    ids = re.findall(r"[A-E]-\d{3}", prompt)[-5:]
    codes = [files[f"ticket-{i}.txt"].strip().split("=")[-1] for i in (1, 2)]
    queue = re.findall(r"([A-Z]),([a-z]+),([0-3]),(\d+)", prompt)
    assert len(queue) == 6
    todo = sorted((p, letter, int(t)) for letter, state, p, t in queue if state == "open")
    skipped = sorted(letter for letter, state, _, _ in queue if state != "open")
    return {"lookup": [int(table[k]) for k in ids], "proof": codes,
            "order": "".join(x for _, x, _ in todo), "total": sum(t for _, _, t in todo),
            "urgent": sum(t for p, _, t in todo if p == "1"), "skipped": "".join(skipped)}


class BenchTests(unittest.TestCase):
    def test_oracles(self):
        def ask(prompt, files=None):
            if files:
                return json.dumps(solve_records(prompt, files))
            if "seat" in prompt:
                return json.dumps(solve_puzzle(prompt))
            return solve_program(prompt)
        for _ in range(25):
            updates = []
            ret = b.run(ask, updates.append)
            self.assertEqual(b.CALLS, len(updates))
            self.assertEqual([100] * 6, [i["score"] for i in ret["details"]])
            self.assertEqual(ret["score"], 100)
            self.assertNotIn("proof=", json.dumps(ret))

    def test_runner_error_propagates(self):
        def fail(prompt):
            raise TimeoutError("test")
        with self.assertRaises(TimeoutError):
            b.run(fail, lambda _: None)

    def test_invalid_outputs(self):
        for text in ("", "no answer", "1", "{bad json}", "x" * 90000, "[" * 8000, '{"seat":null}'):
            ret = b.run(lambda *_: text, lambda _: None)
            self.assertLess(ret["score"], 10)

    def test_program(self):
        cases = {0: 0, 1: 0, 2: 2, 3: 3}
        self.assertEqual(b._grade_program("0 if n < 2 else n", cases)["score"], 100)
        self.assertEqual(b._grade_program("n", cases)["score"], 75)
        for bad in ("print(1)", "n.__class__", "min(0)", "n//0", "n**1000000", "foo", "n=0",
                    "__import__('sys').exit(1)", "n + " * 400, "1.0", "1 << 40000000"):
            self.assertEqual(b._grade_program(bad, cases)["score"], 0, bad)

    def test_partial_credit(self):
        rng = random.Random(3)
        _, exp = b._puzzle(rng)
        grades = b._grade_puzzle("Answer:\n" + json.dumps(exp), exp)
        self.assertEqual([100, 80], [x["score"] for x in grades])
        grades = b._grade_puzzle(json.dumps(dict(exp, lock=-1)), exp)
        self.assertEqual([75, 100], [x["score"] for x in grades])
        _, _, exp = b._records(rng)
        grades = b._grade_records(json.dumps(dict(exp, proof=["", exp["proof"][1]], total=0)), exp)
        self.assertEqual([100, 50, 75], [x["score"] for x in grades])


if __name__ == "__main__":
    unittest.main()
