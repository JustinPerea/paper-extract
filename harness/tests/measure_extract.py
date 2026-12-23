#!/usr/bin/env python3
"""How often `paper-extract extract` accepts a wrong number and a right one. No model calls.

Takes up to 60 numbers from each corpus paper's paper.md with the sentence around it, asks the value check whether that sentence
supports the number, then asks again with the first digit changed. The choices are the same on every run with the same bundles.

usage: measure_extract.py [-v]          -v also prints the right values it rejects and the wrong ones it accepts
"""
import pathlib
import random
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import extract_table as et  # noqa: E402
from corpus import papers_root  # noqa: E402

rng = random.Random(7)
total = right = wrong = 0
notes = []
for P in sorted(p for p in papers_root().iterdir() if (p / "out/paper.md").exists()):
    lines = (P / "out/paper.md").read_text().split("\n")
    found = [(i, m.start(), m.group()) for i, l in enumerate(lines) if l.strip() and not l.startswith(("```", "!["))
             for m in re.finditer(r"(?<![\w.,^{-])\d[\d,]*(?:\.\d+)?%?(?![\w.])", l) if len(m.group()) >= 2]
    for i, s, value in rng.sample(found, min(60, len(found))):
        l = lines[i]
        a = max(l.rfind(". ", 0, s) + 2 if l.rfind(". ", 0, s) >= 0 else 0, s - 160)
        b = l.find(". ", s)
        quote = l[a:min(len(l) if b < 0 else b + 1, s + 160)]
        near = et._slice_context(lines, i + 1, i + 1)
        changed = rng.choice([c for c in "123456789" if c != value[0]]) + value[1:]
        ok, bad = et._check_value_grounded(value, quote, near)[0], et._check_value_grounded(changed, quote, near)[0]
        total, right, wrong = total + 1, right + ok, wrong + bad
        notes += [f"rejected, right: {P.name}: {value} in {quote[:120]}"] * (not ok) + [f"accepted, wrong: {P.name}: {changed} for {value} in {quote[:120]}"] * bad
print(f"right values accepted: {right} of {total}; wrong values accepted: {wrong} of {total}")
if "-v" in sys.argv[1:]:
    print("\n".join(notes))
