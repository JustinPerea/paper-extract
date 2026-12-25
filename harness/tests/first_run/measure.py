#!/usr/bin/env python3
"""Run the papers of a list once, each with a plain `run` and without agent files, and write what came out: ids and numbers, no text of a paper.

usage: measure.py list.json papers_folder --out result.json [--harness DIR] [--workers 3] [--only id ...]
The papers' own files must be in papers_folder/<id>/raw. A run that ended before is not repeated, unless --only names it."""
import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time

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
            **({"latex_not_used": (fell.get("error") or fell.get("stage", ""))[:160]} if fell else {}), "reasons": res["failures"], "unknown_symbols": text.count("⍰")}


def table(results):
    out = ["| Paper | Field | Year | Source | Route | Verdict | Words found | Seconds | Reasons | ⍰ |", "|---|---|---:|---|---|---|---:|---:|---|---:|"]
    for r in results:
        out.append(f"| {r['id']} | {r['field']} | {r['year']} | {'LaTeX' if r['latex_source'] else 'PDF'} | {r.get('route', '')} | {r['verdict']} | {r.get('words_found') or ''} | "
                   f"{r['seconds']} | {'; '.join(dict.fromkeys(KINDS.get(x, x) for x in r['reasons']))} | {r.get('unknown_symbols') or ''} |")
    good = [r for r in results if r["verdict"] in ("PASS", "SCAN")]
    out += ["", f"{len(good)} of {len(results)} end with PASS or SCAN; with LaTeX source {sum(r['latex_source'] for r in good)} of {sum(r['latex_source'] for r in results)}, "
            f"without {sum(not r['latex_source'] for r in good)} of {sum(not r['latex_source'] for r in results)}."]
    return "\n".join(out)


def main():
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
