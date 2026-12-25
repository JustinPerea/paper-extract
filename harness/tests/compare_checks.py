#!/usr/bin/env python3
"""Plant errors in converted papers and run two versions of validate.py on the same copies: which errors does only one of them catch?

usage: compare_checks.py OLD_HARNESS NEW_HARNESS --papers 1512.03385 2612.07908 [--n 20] [--first 10] [--workers 4] [--wide] [--out results.json]
A changed check must not miss what the old one caught. plant_errors.py counts the errors that a version catches; ten of a kind are too few to see a small hole, and a
count hides that one error is caught now and another is not.

--wide plants the kinds of wide_errors.py, n of each in every paper: thousands of errors. One run of validate.py for each would take a day, so many errors go into one copy, on lines apart from
each other, and an error counts as caught when a line that the report has now and did not have before names its place. Every error that only the old version seems to catch is planted again alone,
and so is a share of the others, to see that this way of counting is right. The result file names places by their words, so it quotes the papers: keep it out of this repository.
OLD_HARNESS is the harness folder of another checkout (git worktree add ../old <commit>)."""
import argparse
import ast
import concurrent.futures as cf
import json
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict

import plant_errors
import wide_errors

KINDS = ("delete word", "insert not", "change digit", "replace word", "delete not")


def failures(harness, paper):
    cp = subprocess.run([sys.executable, "-B", str(harness / "validate.py"), str(paper)], capture_output=True, text=True)
    last = next((l for l in reversed(cp.stdout.splitlines()) if l.startswith("failures:")), None)
    return set(ast.literal_eval(last.split(":", 1)[1].strip())) - plant_errors.IGNORE if last else {"crash: " + cp.stderr[-200:]}


def tokens(t):
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", t).lower())


def report_lines(harness, paper):
    failed = failures(harness, paper)
    f = paper / "out/validation_report.md"
    return failed, Counter(f.read_text().split("\n")) if f.exists() else Counter()


def named(spot, new_lines):
    """Whether one of these lines of a report names the place of the error."""
    _, _, n, around, what, table = spot
    if table:
        stem = table[0].stem
        words = re.sub(r"_", " ", stem)
        cells = [c.strip().strip("*") for c in table[1].split("|") if c.strip()]
        return any(stem in l or re.search(rf"(?i)\b{re.escape(words)}\b", l) or cells and l.count(cells[0]) and sum(c in l for c in cells) >= 2 for l in new_lines)
    t = tokens(around)
    grams = {tuple(t[k:k + 4]) for k in range(len(t) - 3)}
    for l in new_lines:
        if f"L{n + 1}:" in l:
            return True
        if l.startswith("- p") and "missing:" in l:
            w = tokens(l)
            if any(tuple(w[k:k + 4]) in grams for k in range(len(w) - 3)):
                return True
    return False


def wide(a, work):
    papers = [plant_errors.SRC / p for p in a.papers]
    base = {}

    def control(job):
        h, p = job
        copy = work / f"control.{p.name}.{h == a.old}"
        try:
            shutil.copytree(p, copy, symlinks=True)
            return (h, p.name), report_lines(h, copy)
        finally:
            shutil.rmtree(copy, ignore_errors=True)

    def batch(job):
        """One copy with many errors: [(kind, spot, named by the old, named by the new)]."""
        p, k, chosen = job
        out = {}
        copy = work / f"{p.name}.{k}"
        try:
            shutil.copytree(p, copy, symlinks=True)
            wide_errors.plant(copy, [spot for _, spot in chosen])
            for h in (a.old, a.new):
                failed, lines = report_lines(h, copy)
                fresh = list((lines - base[h, p.name][1]))
                out[h] = [any("crash" in x for x in failed) or named(spot, fresh) for _, spot in chosen]
        finally:
            shutil.rmtree(copy, ignore_errors=True)
        return [(p, kind, spot, o, n) for (kind, spot), o, n in zip(chosen, out[a.old], out[a.new])]

    def alone(job):
        p, kind, spot, k = job
        copy = work / f"alone.{p.name}.{k}"
        try:
            shutil.copytree(p, copy, symlinks=True)
            wide_errors.plant(copy, [spot])
            return [bool(failures(h, copy) - base[h, p.name][0]) for h in (a.old, a.new)]
        finally:
            shutil.rmtree(copy, ignore_errors=True)

    jobs = []
    for p in papers:
        rng = random.Random(f"{p.name}/{a.first}")
        wanted = []
        for kind in wide_errors.KINDS:
            found = wide_errors.spots(p, kind, rng)
            rng.shuffle(found)
            wanted += [(kind, s) for s in found[:a.n]]
        rng.shuffle(wanted)
        copies = []          # each copy: the lines that have an error already
        for kind, s in wanted:
            for lines, chosen in copies:
                if len(chosen) < a.each and not any(n in lines for n in range(s[2] - 2, s[2] + 3)):
                    break
            else:
                lines, chosen = set(), []
                copies.append((lines, chosen))
            lines.add(s[2])
            chosen.append((kind, s))
        jobs += [(p, k, chosen) for k, (_, chosen) in enumerate(copies)]
    with cf.ThreadPoolExecutor(a.workers) as pool:
        base.update(pool.map(control, [(h, p) for h in (a.old, a.new) for p in papers]))
        print(f"{sum(len(c) for _, _, c in jobs)} errors in {len(jobs)} copies", flush=True)
        found = [r for rs in pool.map(batch, jobs) for r in rs]
        rng = random.Random(0)
        again = [n for n, r in enumerate(found) if r[3] and not r[4] or rng.random() < a.check]
        single = dict(zip(again, pool.map(alone, [(*found[n][:3], n) for n in again])))
    table, wrong, rows = defaultdict(Counter), 0, []
    for n, (p, kind, spot, old, new) in enumerate(found):
        if n in single:
            if not (old and not new):
                wrong += [old, new] != single[n]
            old, new = single[n]
        table[kind].update(planted=1, old=old, new=new, lost=old and not new)
        rows.append({"paper": p.name, "kind": kind, "line": spot[2] + 1, "what": spot[4], "old": old, "new": new, "alone": n in single})
        if old and not new:
            print(f"only the old check catches {p.name}, {kind}, line {spot[2] + 1}: {spot[4][:150]}", flush=True)
    print(f"{'kind':34}{'planted':>8}{'old':>7}{'new':>7}{'old only':>10}")
    for kind in wide_errors.KINDS:
        c = table[kind]
        if c["planted"]:
            print(f"{kind:34}{c['planted']:8}{c['old']:7}{c['new']:7}{c['lost']:10}")
    c = sum(table.values(), Counter())
    print(f"{'all':34}{c['planted']:8}{c['old']:7}{c['new']:7}{c['lost']:10}")
    print(f"{len(again)} planted again alone; {wrong} of the {sum(not (found[n][3] and not found[n][4]) for n in again)} that were planted again only to check this way of counting came out differently")
    if a.out:
        a.out.write_text(json.dumps(rows, indent=0, ensure_ascii=False))
    return c["lost"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", type=pathlib.Path)
    ap.add_argument("new", type=pathlib.Path)
    ap.add_argument("--papers", nargs="+", required=True)
    ap.add_argument("--n", type=int, default=20, help="errors of each kind per paper")
    ap.add_argument("--first", type=int, default=10, help="number of the first one; plant_errors.py plants 0 to 9")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--wide", action="store_true", help="the kinds of wide_errors.py, many errors in one copy")
    ap.add_argument("--each", type=int, default=25, help="with --wide: errors in one copy")
    ap.add_argument("--check", type=float, default=0.1, help="with --wide: this share of the errors is planted again alone")
    ap.add_argument("--out", type=pathlib.Path, help="with --wide: write every error and who caught it to this file")
    a = ap.parse_args()
    work = pathlib.Path(tempfile.mkdtemp(prefix="compare_checks."))
    if a.wide:
        lost = wide(a, work)
        work.rmdir()
        sys.exit(1 if lost else 0)
    unchanged = {(h, p): failures(h, plant_errors.SRC / p) for h in (a.old, a.new) for p in a.papers}          # what fails without any planted error proves nothing

    def one(job):
        paper, kind, k = job
        copy = work / f"{paper}.{kind.replace(' ', '_')}.{k}"
        try:
            shutil.copytree(plant_errors.SRC / paper, copy, symlinks=True)
            made = plant_errors.make(copy, kind, random.Random(f"{paper}/{kind}/{k}"))
            if not made or not made[0]:
                return None
            for f, old, new in made[0]:
                f.write_text(f.read_text().replace(old, new, 1))
            return job, made[1], *(bool(failures(h, copy) - unchanged[h, paper]) for h in (a.old, a.new))
        finally:
            shutil.rmtree(copy, ignore_errors=True)

    planted = caught_old = caught_new = only_old = 0
    with cf.ThreadPoolExecutor(a.workers) as pool:
        for r in pool.map(one, [(p, kind, k) for p in a.papers for kind in KINDS for k in range(a.first, a.first + a.n)]):
            if r:
                planted, caught_old, caught_new, only_old = planted + 1, caught_old + r[2], caught_new + r[3], only_old + (r[2] and not r[3])
                if r[2] != r[3]:
                    print(f"only the {'old' if r[2] else 'new'} check catches {r[0]}: {r[1][:80]}", flush=True)
    work.rmdir()
    print(f"{planted} planted errors: the old checks catch {caught_old}, the new ones {caught_new}; {only_old} are caught by the old ones only")
    sys.exit(1 if only_old else 0)


if __name__ == "__main__":
    main()
