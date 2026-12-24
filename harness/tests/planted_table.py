#!/usr/bin/env python3
"""One table from the results of plant_errors.py, beside the rates of the validator before Round 40.

usage: planted_table.py [--latex]                          the table, from results/planted_counts.json
       planted_table.py result.json ... [--latex]          from result files; also lists the errors that got through
       planted_table.py result.json ... --save-counts      puts the counts of these papers into results/planted_counts.json

The result files quote the papers, so they are kept separately from the code. The counts file holds only {paper: {error: [caught, planted]}}.

A group's column is filled only when all of its papers are in the files; otherwise it says "not yet measured" and the papers that
are there get a column of their own. A paper whose unchanged copy fails has no valid result and is left out.
"""
import argparse, json, pathlib, sys
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
COUNTS = HERE / "results/planted_counts.json"
sys.path.insert(0, str(HERE))
from plant_errors import KINDS, OTHERS, TUNED  # noqa: E402

# (caught, planted) on the six tuned papers, 2026-12-22, by the code of commit a6d8a7d. Only these totals were kept.
BEFORE = {"delete word": (58, 60), "replace word": (60, 60), "insert not": (59, 60), "delete not": (60, 60), "opposite word": (60, 60), "change digit": (59, 60),
          "delete sentence": (60, 60), "appendix sentence": (0, 18), "swap cells": (12, 60), "equation, published only": (0, 50),
          "equation, agent file too": (50, 50), "figure note number": (10, 60), "overview decimal": (0, 60), "overview integer": (0, 60)}
NOTE = {"figure note number", "overview decimal", "overview integer"}      # caught = the run fails or the report lists the number


def count(rows, paper):
    """{error: [caught, planted]} of one paper; a wrong number in a note also counts as caught when the report lists it."""
    t = defaultdict(lambda: [0, 0])
    for r in rows:
        if r["paper"] == paper and r["kind"] != "control":
            t[r["kind"]][0] += bool(r["fails"] or r.get("listed"))
            t[r["kind"]][1] += 1
    return {k: t[k] for k in KINDS if k in t}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", type=pathlib.Path)
    ap.add_argument("--latex", action="store_true")
    ap.add_argument("--save-counts", action="store_true")
    a = ap.parse_args()
    rows = [r for f in a.files for r in json.loads(f.read_text())]
    bad = {r["paper"] for r in rows if r["kind"] == "control" and r["fails"]}
    seen = {r["paper"] for r in rows if r["kind"] == "control"} - bad
    for p in sorted(bad):
        print(f"left out, its unchanged copy fails: {p}", file=sys.stderr)

    counts = json.loads(COUNTS.read_text()) if not a.files or a.save_counts else {}
    if a.files:
        new = {p: count(rows, p) for p in sorted(seen)}
        counts = {**counts, **new}
    if a.save_counts:
        COUNTS.write_text("{\n" + ",\n".join(f" {json.dumps(p)}: {json.dumps(c)}" for p, c in sorted(counts.items())) + "\n}\n")
    seen = set(counts)

    def column(papers):
        t = {k: [sum(counts[p].get(k, (0, 0))[i] for p in papers if p in counts) for i in (0, 1)] for k in KINDS}
        return {k: f"{t[k][0]}/{t[k][1]}" if t[k][1] else "no place for it" for k in KINDS}

    cols = {"Before, six tuned papers": {k: "{}/{}".format(*v) for k, v in BEFORE.items()}}
    for name, group in (("six tuned papers", TUNED), ("six other papers", OTHERS)):
        have = [p for p in group if p in seen]
        if have and len(have) < len(group):
            cols["After, " + ", ".join(have)] = column(have)
        cols[f"After, {name}"] = column(group) if len(have) == len(group) else dict.fromkeys(KINDS, "not yet measured")
    sep, end, head = (" & ", " \\\\", "") if a.latex else (" | ", " |", "| ")
    print(head + sep.join(["Planted error", *cols]) + end)
    if not a.latex:
        print("|---|" + "---:|" * len(cols))
    for k in KINDS:
        print(head + sep.join([k + (" *" if k in NOTE else ""), *(c[k] for c in cols.values())]) + end)
    if rows:
        print("\nMissed:")
    for r in rows:
        if r["paper"] in seen and r["kind"] != "control" and not r["fails"] and not r.get("listed"):
            print(f"  {r['paper']}: {r['kind']}: {r['what']}")


if __name__ == "__main__":
    main()
