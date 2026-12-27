#!/usr/bin/env python3
"""Run the papers of a list once, each with a plain `run` and without agent files, and write what came out: ids and numbers, no text of a paper.

usage: measure.py list.json papers_folder --out result.json [--harness DIR] [--workers 3] [--only id ...]
       measure.py --show list.json result.json [list.json result.json ...]
The papers' own files must be in papers_folder/<id>/raw. A run that ended before is not repeated, unless --only names it."""
import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time
from decimal import Decimal

REPO = pathlib.Path(__file__).resolve().parent.parent.parent.parent
KINDS = {"unaccounted text": "words missing", "inserted/ungrounded text": "words added", "LaTeX left in the text": "LaTeX left", "latex commands": "LaTeX left",
         "missing numbers": "numbers missing", "missing signed numbers": "numbers missing", "table rows differ from the page": "table rows differ",
         "table number multiplicity": "table rows differ", "table cells differ between CSV and Markdown": "table rows differ", "unresolved refs": "unresolved references"}


def one(paper, folder, harness):
    P = folder / paper["id"].replace("/", "_")
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    t0 = time.time()
    try:
        cp = subprocess.run([str(REPO / ".venv/bin/python"), str(harness / "cli.py"), "run", str(P), "--dir", str(P), "--json"], capture_output=True, text=True, env=env, timeout=1800)
        res = json.loads(cp.stdout[cp.stdout.index("{"):])
    except subprocess.TimeoutExpired:
        return {**paper, "verdict": "NONE", "reasons": ["more than 30 minutes"], "seconds": 1800}
    except ValueError:
        return {**paper, "verdict": "NONE", "reasons": ["crash: " + (cp.stderr.strip().splitlines() or [f"exit {cp.returncode}"])[-1][:200]], "seconds": round(time.time() - t0)}
    text = (P / "out/paper.md").read_text() if (P / "out/paper.md").exists() else ""
    fell = json.loads((P / "work/tex_fallback.json").read_text()) if res["fallback_from_tex"] else {}
    return {**paper, "verdict": res["verdict"], "words_found": res["accounted"], "pdf_words": res["pdf_words"], "seconds": round(time.time() - t0), "route": res["route"],
            "fallback_from_tex": res["fallback_from_tex"], **({"latex_not_used": (fell.get("error") or fell.get("stage", ""))[:160]} if fell else {}), "reasons": res["failures"], "unknown_symbols": text.count("⍰")}


def shown(x):
    """A number that was measured, also when it is 0; a dash when nothing was measured."""
    return "—" if x is None else str(x)


def median(numbers):
    """The middle value, or the exact mean of the two middle ones: the recorded values have two decimals, so this has at most three, and nothing is rounded. None without a number."""
    w = sorted(Decimal(str(x)) for x in numbers if x is not None)
    return format(((w[(len(w) - 1) // 2] + w[len(w) // 2]) / 2).normalize(), "f") if w else None


def route_group(r):
    """Which way a paper's text came. A PDF route that the person forced, or a paper without LaTeX, is no fallback: cli.py calls it one only when LaTeX was tried first. Records from
    before December 27 lack that field; measure.py has always written latex_not_used for a fallback, and only then. Without a route, or with two that contradict each other: unknown."""
    fell = r.get("fallback_from_tex", "latex_not_used" in r)
    if not isinstance(fell, bool) or ("latex_not_used" in r and not fell):
        return "route_unknown"
    if r.get("route") == "pdf":
        return "pdf_after_latex" if fell else "pdf_direct"
    return "latex_direct" if r.get("route") == "tex" and not fell else "route_unknown"


ROUTES = {"latex_direct": "Direct LaTeX", "pdf_direct": "Direct PDF", "pdf_after_latex": "PDF after LaTeX", "route_unknown": "Unknown"}


def route_counts(results):
    ways = collections.Counter(map(route_group, results))
    passed = collections.Counter(route_group(r) for r in results if r["verdict"] == "PASS")
    return {**{g: ways[g] for g in ROUTES}, **{f"PASS_{g}": passed[g] for g in ROUTES}}


def counts(papers, results):
    """What a round consists of. A paper is drawn; it has a row when its files could be loaded and a run was started; a run can end without a verdict (more than 30 minutes, NONE) and with a
    verdict but no share of words (a stage stopped). SCAN is no PASS. verdict_when_measured and words_found_when_measured keep what the first run gave, where later checks judge otherwise.
    The four groups of route_group add up to the attempts, and their passes to PASS."""
    words = [r.get("words_found") for r in results]
    first = collections.Counter(r.get("verdict_when_measured") or r["verdict"] for r in results)
    now = collections.Counter(r["verdict"] for r in results)
    return {"drawn": len(papers), "not_loaded": len({p["id"] for p in papers} - {r["id"] for r in results}), "attempts": len(results), "without_verdict": now["NONE"],
            "words_measured": sum(x is not None for x in words), "words_median": median(words), "PASS": now["PASS"], "SCAN": now["SCAN"], "FAIL": now["FAIL"], "PASS_when_measured": first["PASS"],
            **route_counts(results)}


def table(results):
    out = ["| Paper | Field | Year | Source | Route | Verdict | Words found | Seconds | Reasons | ⍰ |", "|---|---|---:|---|---|---|---:|---:|---|---:|"]
    for r in results:
        out.append(f"| {r['id']} | {r['field']} | {r['year']} | {'LaTeX' if r['latex_source'] else 'PDF'} | {r.get('route', '')} | {r['verdict']} | {shown(r.get('words_found'))} | "
                   f"{r['seconds']} | {'; '.join(dict.fromkeys(KINDS.get(x, x) for x in r['reasons']))} | {shown(r.get('unknown_symbols'))} |")
    routes = route_counts(results)
    out += ["", "| Route | PASS | Attempts |", "|---|---:|---:|"]
    out.extend(f"| {label} | {routes['PASS_' + key]} | {routes[key]} |" for key, label in ROUTES.items())
    of = lambda verdict, rows: sum(r["verdict"] == verdict for r in rows)
    latex, other = [r for r in results if r["latex_source"]], [r for r in results if not r["latex_source"]]
    out += ["", f"{of('PASS', results)} of {len(results)} end with PASS; with LaTeX source {of('PASS', latex)} of {len(latex)}, without {of('PASS', other)} of {len(other)}. {of('SCAN', results)} more end with SCAN, "
            f"which says nothing about letters read wrongly, and {of('NONE', results)} without a verdict."]
    return "\n".join(out)


def show(files):
    """The rounds of these lists and results, one line each, and their sum. Shares of words are not summed: a median of all rounds is in the last line."""
    rows, papers, results = [], [], []
    for p, r in zip(files[::2], files[1::2]):
        papers.append(json.loads(pathlib.Path(p).read_text())["papers"])
        results.append(json.loads(pathlib.Path(r).read_text())["results"])
        rows.append((pathlib.Path(r).stem, counts(papers[-1], results[-1])))
    if len(rows) > 1:
        rows.append(("all", counts(sum(papers, []), sum(results, []))))
    keys = list(rows[0][1])
    return "\n".join(["| | " + " | ".join(keys) + " |", "|---|" + "---:|" * len(keys), *(f"| {n} | " + " | ".join(shown(c[k]) for k in keys) + " |" for n, c in rows)])


def main():
    if sys.argv[1:2] == ["--show"]:
        return print(show(sys.argv[2:]))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("list", type=pathlib.Path)
    ap.add_argument("folder", type=pathlib.Path)
    ap.add_argument("--out", type=pathlib.Path, required=True)
    ap.add_argument("--harness", type=pathlib.Path, default=REPO / "harness")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--only", nargs="*", default=[])
    a = ap.parse_args()
    papers = json.loads(a.list.read_text())["papers"]
    done = {r["id"]: r for r in json.loads(a.out.read_text())["results"]} if a.out.exists() else {}
    todo = [p for p in papers if (p["id"] in a.only if a.only else p["id"] not in done)]
    with concurrent.futures.ThreadPoolExecutor(a.workers) as pool:
        for r in pool.map(lambda p: one(p, a.folder, a.harness), todo):
            done[r["id"]] = r
            print(f"{r['id']:22} {r['verdict']:5} {r.get('words_found')} {r['seconds']}s {r['reasons']}", file=sys.stderr, flush=True)
            a.out.write_text(json.dumps({"list": a.list.name, "results": [done[p["id"]] for p in papers if p["id"] in done]}, indent=1, ensure_ascii=False) + "\n")
    print(table([done[p["id"]] for p in papers if p["id"] in done]))


if __name__ == "__main__":
    main()
