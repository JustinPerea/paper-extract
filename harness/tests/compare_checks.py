#!/usr/bin/env python3
"""Plant errors in converted papers and run two versions of validate.py on the same copies: which errors does only one of them catch?

usage: compare_checks.py OLD_HARNESS NEW_HARNESS --papers 1512.03385 2612.07908 [--n 20] [--first 10] [--workers 4]
A changed check must not miss what the old one caught. plant_errors.py counts the errors that a version catches; ten of a kind are too few to see a small hole, and a
count hides that one error is caught now and another is not. OLD_HARNESS is the harness folder of another checkout (git worktree add ../old <commit>)."""
import argparse
import ast
import concurrent.futures as cf
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile

import plant_errors

KINDS = ("delete word", "insert not", "change digit", "replace word", "delete not")


def failures(harness, paper):
    cp = subprocess.run([sys.executable, "-B", str(harness / "validate.py"), str(paper)], capture_output=True, text=True)
    last = next((l for l in reversed(cp.stdout.splitlines()) if l.startswith("failures:")), None)
    return set(ast.literal_eval(last.split(":", 1)[1].strip())) - plant_errors.IGNORE if last else {"crash: " + cp.stderr[-200:]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", type=pathlib.Path)
    ap.add_argument("new", type=pathlib.Path)
    ap.add_argument("--papers", nargs="+", required=True)
    ap.add_argument("--n", type=int, default=20, help="errors of each kind per paper")
    ap.add_argument("--first", type=int, default=10, help="number of the first one; plant_errors.py plants 0 to 9")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    work = pathlib.Path(tempfile.mkdtemp(prefix="compare_checks."))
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
