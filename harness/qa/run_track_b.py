#!/usr/bin/env python3
"""Track B empirical evaluation runner:
  1. `ablate`: runs `det_only` (no agent/ notes) and `multimodal` (pdftotext + 150 DPI page PNGs)
     on the existing 8-paper, 320-question hard set.
  2. `heldout-gen`: writes 30 PDF-only hard questions per paper on 4 untouched held-out papers
     (1512.03385, 2305.18290, 2611.32084, 2611.34798 = 120 questions total).
  3. `heldout-eval`: runs ONE-SHOT frozen evaluation across 5 conditions (full, slim, det_only,
     multimodal, baseline) on the 4 held-out papers, logging accuracy + exact token/cost/latency.

All LLM calls run via `claude -p --restricted --strict-mcp-config --model opus` inside a
per-condition temporary directory so no condition can read files outside its own bundle.
"""
import argparse
import concurrent.futures
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
PY = str(REPO / ".venv/bin/python")
HARNESS = REPO / "harness"
sys.path.insert(0, str(HARNESS))
from corpus import papers_root  # noqa: E402
from sandbox import agent_env  # noqa: E402

HARD8 = [
    "2611.34624",
    "1602.03837",
    "2001.08361",
    "2611.31334",
    "2611.33634",
    "2611.34234",
    "2611.34722",
    "2611.34867",
]

HELDOUT4 = [
    "1512.03385",  # TeX: ResNet (CV)
    "2305.18290",  # TeX: DPO (RLHF/NLP)
    "2611.32084",  # PDF-only: 2026 Algorithmic behavioral sink
    "2611.34798",  # PDF-only: 2026 SCATTER spatial transcriptomics
]


def _render_pages(pdf_path: pathlib.Path, out_dir: pathlib.Path, dpi: int = 150) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        import pymupdf
    except ImportError:
        code = (
            "import json, pathlib, sys, pymupdf; "
            "doc = pymupdf.open(sys.argv[1]); out = pathlib.Path(sys.argv[2]); dpi = int(sys.argv[3]); "
            "names = []; "
            "[((n := f'page-{i:02d}.png'), p.get_pixmap(dpi=dpi).save(str(out / n)), names.append(n)) for i, p in enumerate(doc, 1)]; "
            "doc.close(); print(json.dumps(names))"
        )
        cp = subprocess.run([PY, "-c", code, str(pdf_path), str(out_dir), str(dpi)], check=True, capture_output=True, text=True)
        return json.loads(cp.stdout)
    doc = pymupdf.open(str(pdf_path))
    names = []
    try:
        for i, page in enumerate(doc, 1):
            name = f"page-{i:02d}.png"
            pix = page.get_pixmap(dpi=dpi)
            pix.save(str(out_dir / name))
            names.append(name)
    finally:
        doc.close()
    return names


def _build_bundle(pid: str, cond: str, dst: pathlib.Path, questions: list[dict]) -> str:
    """Populate `dst` with ONLY the files permitted for `cond`, plus answer-stripped questions.json.
    Returns the entry-file instruction string for the answering prompt."""
    src = papers_root(REPO) / pid
    dst.mkdir(parents=True, exist_ok=True)
    stripped = [
        {k: q[k] for k in ("id", "question", "answer_type") if k in q}
        for q in questions
    ]
    (dst / "questions.json").write_text(json.dumps(stripped, indent=1, ensure_ascii=False) + "\n")

    _no_images = shutil.ignore_patterns("*.png", "*.PNG", "*.jpg", "*.JPG", "*.jpeg", "*.JPEG", "*.webp", "*.WEBP")

    if cond == "full":
        shutil.copy2(src / "out/paper.md", dst / "paper.md")
        for sub in ("tables", "figures"):
            if (src / "out" / sub).exists():
                shutil.copytree(src / "out" / sub, dst / sub, ignore=_no_images)
        return "Start at `paper.md` (with sidecar CSV/JSON data in `tables/` and `figures/`)."

    if cond == "slim":
        shutil.copy2(src / "out/paper.slim.md", dst / "paper.slim.md")
        for sub in ("parts", "tables", "figures"):
            if (src / "out" / sub).exists():
                shutil.copytree(src / "out" / sub, dst / sub, ignore=_no_images)
        if (src / "out/index.json").exists():
            shutil.copy2(src / "out/index.json", dst / "index.json")
        return "Start at `paper.slim.md` and `index.json`, and open files in `parts/`, `tables/`, and `figures/` as needed."

    if cond == "det_only":
        man = json.loads((src / "work/manifest.json").read_text())
        route = man.get("route", "tex")
        with tempfile.TemporaryDirectory() as tmp:
            tp = pathlib.Path(tmp) / pid
            tp.mkdir()
            (tp / "raw").symlink_to(src / "raw")
            shutil.copytree(src / "work", tp / "work")
            (tp / "agent").mkdir()  # strictly empty: zero LLM-authored descriptions/notes
            script = "assemble_pdf.py" if route == "pdf" else "assemble.py"
            cp = subprocess.run([PY, str(HARNESS / script), str(tp)], capture_output=True, text=True, check=True)
            shutil.copy2(tp / "out/paper.md", dst / "paper.md")
            if (tp / "out/tables").exists():
                shutil.copytree(tp / "out/tables", dst / "tables")
            # Copy ONLY deterministic chart geometry JSONs (exclude LLM *_reading.json)
            if (src / "work/charts").exists():
                cdir = dst / "charts"
                cdir.mkdir()
                for jf in sorted((src / "work/charts").glob("*.json")):
                    if jf.name.endswith("_reading.json"):
                        continue
                    shutil.copy2(jf, cdir / jf.name)
        return (
            "Start at `paper.md` (with table CSV/JSON in `tables/` and raw calibrated chart geometry JSONs in `charts/`). "
            "Note: this is a deterministic-only extraction without prose figure descriptions."
        )

    if cond == "baseline":
        subprocess.run(
            ["pdftotext", str(src / "raw/paper.pdf"), str(dst / "paper.txt")],
            check=True, capture_output=True, text=True,
        )
        return "Start at `paper.txt` (plain `pdftotext` extraction of the PDF)."

    if cond == "multimodal":
        subprocess.run(
            ["pdftotext", str(src / "raw/paper.pdf"), str(dst / "paper.txt")],
            check=True, capture_output=True, text=True,
        )
        names = _render_pages(src / "raw/paper.pdf", dst / "pages", dpi=150)
        return (
            f"Start at `paper.txt` (plain `pdftotext` extraction). Whenever a question asks about a figure, chart, "
            f"diagram, visual styling (such as bold table cells), or equation layout that is unclear or missing from "
            f"`paper.txt`, inspect the corresponding rendered PDF page image in `pages/` ({names[0]} .. {names[-1]}) "
            f"using the Read tool."
        )

    raise ValueError(f"Unknown condition: {cond}")


def _run_claude(cwd: pathlib.Path, prompt: str, model: str = "opus", timeout: int = 600) -> dict:
    t0 = time.monotonic()
    cp = subprocess.run(
        [
            "claude", "-p", prompt,
            "--restricted", "--strict-mcp-config", "--disable-slash-commands",
            "--tools", "Read,Grep,Glob,Write",
            "--permission-mode", "acceptEdits",
            "--output-format", "json",
            "--model", model,
        ],
        cwd=str(cwd),
        env=agent_env(["claude"]),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if cp.returncode != 0:
        raise RuntimeError(f"claude exited {cp.returncode}: {cp.stderr[-500:]}\n{cp.stdout[-500:]}")
    data = json.loads(cp.stdout)
    usage = data.get("usage") or {}
    return {
        "model": list((data.get("modelUsage") or {}).keys()),
        "num_turns": data.get("num_turns"),
        "duration_ms": data.get("duration_ms", elapsed_ms),
        "wall_ms": elapsed_ms,
        "total_cost_usd": data.get("total_cost_usd"),
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
        "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0),
        "result": data.get("result", ""),
    }


def _answer_one(pid: str, cond: str, questions: list[dict], out_ans_path: pathlib.Path, model: str = "opus") -> dict:
    with tempfile.TemporaryDirectory(prefix=f"qa_{pid}_{cond}_") as td:
        bdir = pathlib.Path(td)
        entry_hint = _build_bundle(pid, cond, bdir, questions)
        prompt = (
            f"You are taking a reading test about a research paper. Answer all {len(questions)} questions in "
            f"`questions.json` using ONLY the files in this working directory. {entry_hint}\n\n"
            "Rules:\n"
            "- Do not invent numbers or guess from outside knowledge. Answer \"NOT FOUND\" rather than guessing "
            "when the requested fact is genuinely absent from the provided files.\n"
            "- Give concise, direct answers matching each question's `answer_type` (`number`, `text`, or `list`). "
            "Separate list items with `; `.\n"
            "- Write your complete answers to `answers.json` in this directory as a JSON array of objects: "
            "`[{\"id\": \"...\", \"answer\": \"...\", \"where\": \"...\", \"confidence\": \"high|medium|low\"}]`.\n"
            "- Verify `answers.json` contains valid JSON with one entry for every question id in `questions.json`, "
            "then reply with a one-line summary of files you read."
        )
        tel = _run_claude(bdir, prompt, model=model, timeout=900)
        ans_file = bdir / "answers.json"
        if not ans_file.exists():
            raise RuntimeError(f"{pid}/{cond}: answers.json was not written. Result: {tel['result'][:300]}")
        ans = json.loads(ans_file.read_text())
        if not isinstance(ans, list) or len(ans) != len(questions):
            raise RuntimeError(f"{pid}/{cond}: expected {len(questions)} answers, got {len(ans) if isinstance(ans, list) else type(ans)}")
        out_ans_path.parent.mkdir(parents=True, exist_ok=True)
        out_ans_path.write_text(json.dumps(ans, indent=1, ensure_ascii=False) + "\n")
        tel["files_summary"] = tel.pop("result", "")[:400]
        return tel


def _norm_ans(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def _carry_prior_reviews(pid: str, set_name: str, conds: list[str]):
    """Carry over prior hand verdicts ONLY when the exact normalized answer text matches a prior reviewed answer."""
    qa = papers_root(REPO) / pid / "qa"
    prior = {}
    for sub in ("hard", "hard_rerun", "hard_firecrawl"):
        rf = qa / sub / "review.json"
        resf = qa / sub / "results.json"
        if rf.exists() and resf.exists():
            res = json.loads(resf.read_text())
            for c, items in json.loads(rf.read_text()).items():
                amap = {r["id"]: r["answer"] for r in res.get(c, [])}
                for qid, v in items.items():
                    if qid in amap:
                        prior[(qid, _norm_ans(amap[qid]))] = v
    dst = qa / set_name
    rev_f = dst / "review.json"
    review = json.loads(rev_f.read_text()) if rev_f.exists() else {}
    for c in conds:
        af = dst / "answers" / f"{c}.json"
        if not af.exists():
            continue
        for x in json.loads(af.read_text()):
            v = prior.get((x["id"], _norm_ans(x.get("answer", ""))))
            if v and x["id"] not in review.get(c, {}):
                review.setdefault(c, {})[x["id"]] = {**v, "why": v["why"] + " [carried over: identical answer text]"}
    if review:
        rev_f.write_text(json.dumps(review, indent=1, ensure_ascii=False) + "\n")


def _grade(pid: str, set_name: str, conds: list[str]) -> str:
    qa = papers_root(REPO) / pid / "qa" / set_name
    args = [f"{c}={qa}/answers/{c}.json" for c in conds if (qa / "answers" / f"{c}.json").exists()]
    cp = subprocess.run(
        [PY, str(HARNESS / "qa/grade.py"), str(papers_root(REPO) / pid), "--set", set_name, *args],
        capture_output=True, text=True, check=True,
    )
    return cp.stdout


def cmd_ablate(args):
    papers = args.papers or HARD8
    conds = args.conds or ["det_only", "multimodal"]
    tasks = []
    for pid in papers:
        qa = papers_root(REPO) / pid / "qa"
        dst = qa / "hard_ablation"
        dst.mkdir(parents=True, exist_ok=True)
        qsrc = qa / "hard/questions.json"
        if not (dst / "questions.json").exists():
            shutil.copy2(qsrc, dst / "questions.json")
        qs = json.loads((dst / "questions.json").read_text())
        for cond in conds:
            out_f = dst / "answers" / f"{cond}.json"
            if out_f.exists() and not args.force:
                print(f"SKIP {pid}/{cond} (already exists)")
                continue
            tasks.append((pid, cond, qs, out_f, dst / "telemetry.json"))

    print(f"Running {len(tasks)} ablation tasks with {args.workers} worker(s)...")
    tel_by_paper = {}
    for pid in papers:
        tf = papers_root(REPO) / pid / "qa/hard_ablation/telemetry.json"
        tel_by_paper[pid] = json.loads(tf.read_text()) if tf.exists() else {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(_answer_one, pid, cond, qs, out_f, args.model): (pid, cond, tf)
            for pid, cond, qs, out_f, tf in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            pid, cond, tf = futs[fut]
            try:
                tel = fut.result()
                tel_by_paper[pid][cond] = tel
                tf.write_text(json.dumps(tel_by_paper[pid], indent=2, ensure_ascii=False) + "\n")
                print(f"DONE {pid}/{cond}: turns={tel['num_turns']} wall={tel['wall_ms']/1000:.1f}s cost=${tel['total_cost_usd']:.3f}")
            except Exception as exc:
                print(f"FAIL {pid}/{cond}: {exc}", file=sys.stderr)
                raise

    for pid in papers:
        _carry_prior_reviews(pid, "hard_ablation", conds)
        out = _grade(pid, "hard_ablation", conds)
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}: " + " | ".join(summary))


def _gen_one_heldout(pid: str, model: str = "opus") -> dict:
    src = papers_root(REPO) / pid
    dst_qa = src / "qa/frozen_heldout"
    dst_qa.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"qgen_{pid}_") as td:
        wdir = pathlib.Path(td)
        subprocess.run(
            ["pdftotext", "-layout", str(src / "raw/paper.pdf"), str(wdir / "paper.txt")],
            check=True, capture_output=True, text=True,
        )
        names = _render_pages(src / "raw/paper.pdf", wdir / "pages", dpi=150)
        prompt = (
            f"You are writing a challenging, objective reading-comprehension benchmark for a research paper ({pid}), "
            f"grounded STRICTLY in the published PDF files in this directory: `paper.txt` (from `pdftotext -layout`) "
            f"and rendered page images `pages/{names[0]}` .. `pages/{names[-1]}`.\n\n"
            "Write exactly 30 hard questions (`h1` .. `h30`) into `questions.json` as a JSON array. "
            "Aim for questions that test genuine extraction fidelity rather than shallow prose lookup:\n"
            "- 8 `chart`: plotted values, peaks, minima, crossings, axis scales, or curve comparisons that are clearly "
            "verifiable from the rendered figure pages (include reasonable `tolerance` for read-off values where needed)\n"
            "- 4 `diagram`: architecture components, arrow flow directions, panel topology, or visual labels\n"
            "- 4 `equation`: exact terms, signs, subscripts/superscripts, or symbol roles from numbered/display equations\n"
            "- 5 `table`: specific cells, multi-level headers, bold winners/highlighted rows, or appendix table entries\n"
            "- 4 `multihop`: combining two facts or doing explicit arithmetic across a chart/table/equation/text\n"
            "- 2 `caption`: specific details stated only in a figure or table caption\n"
            "- 3 `not_found`: plausible, paper-relevant questions whose answer is genuinely NOT stated anywhere in the paper "
            "(gold `answer`: `\"NOT FOUND\"`, `answer_type`: `\"text\"`)\n\n"
            "Every object MUST have exact keys:\n"
            "`id`, `category` (one of: chart, diagram, equation, table, multihop, caption, not_found), "
            "`question`, `answer`, `answer_type` (one of: number, text, list), `tolerance` (float or null), "
            "`accept` (array of equivalent short answer strings), `page` (int), `evidence` (exact quote or visual description), `notes`.\n\n"
            "Inspect the rendered page PNGs in `pages/` with Read for EVERY chart, diagram, equation, and table question so "
            "every gold answer is verified directly against the rendered PDF. Re-verify all 30 answers before writing `questions.json`."
        )
        tel = _run_claude(wdir, prompt, model=model, timeout=900)
        qf = wdir / "questions.json"
        if not qf.exists():
            raise RuntimeError(f"{pid}: questions.json not written")
        qs = json.loads(qf.read_text())
        if not isinstance(qs, list) or len(qs) != 30:
            raise RuntimeError(f"{pid}: expected 30 questions, got {len(qs) if isinstance(qs, list) else type(qs)}")
        (dst_qa / "questions.json").write_text(json.dumps(qs, indent=1, ensure_ascii=False) + "\n")
        # Grader self-test: gold answers must score 30/30
        gold_ans = [{"id": q["id"], "answer": q["answer"], "where": f"p.{q.get('page', '?')}", "confidence": "high"} for q in qs]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(gold_ans, tf)
            gold_path = tf.name
        try:
            cp = subprocess.run(
                [PY, str(HARNESS / "qa/grade.py"), str(src), "--set", "frozen_heldout", f"gold={gold_path}"],
                capture_output=True, text=True, check=True,
            )
            if "| **all** | 30 | **30/30** |" not in cp.stdout:
                raise RuntimeError(f"{pid}: gold self-test did not score 30/30:\n{cp.stdout}")
        finally:
            pathlib.Path(gold_path).unlink(missing_ok=True)
            (dst_qa / "results.json").unlink(missing_ok=True)
            (dst_qa / "results.md").unlink(missing_ok=True)
        (dst_qa / "qgen_telemetry.json").write_text(json.dumps(tel, indent=2, ensure_ascii=False) + "\n")
        return tel


def cmd_heldout_gen(args):
    papers = args.papers or HELDOUT4
    todo = []
    for pid in papers:
        qf = papers_root(REPO) / pid / "qa/frozen_heldout/questions.json"
        if qf.exists() and not args.force:
            print(f"SKIP {pid} (questions.json already exists)")
            continue
        todo.append(pid)
    print(f"Generating frozen held-out questions for {len(todo)} paper(s)...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(_gen_one_heldout, pid, args.model): pid for pid in todo}
        for fut in concurrent.futures.as_completed(futs):
            pid = futs[fut]
            tel = fut.result()
            print(f"DONE qgen {pid}: turns={tel['num_turns']} wall={tel['wall_ms']/1000:.1f}s cost=${tel['total_cost_usd']:.3f}")


def cmd_heldout_eval(args):
    papers = args.papers or HELDOUT4
    conds = args.conds or ["full", "slim", "det_only", "multimodal", "baseline"]
    tasks = []
    tel_by_paper = {}
    for pid in papers:
        dst = papers_root(REPO) / pid / "qa/frozen_heldout"
        qs = json.loads((dst / "questions.json").read_text())
        tf = dst / "telemetry.json"
        tel_by_paper[pid] = json.loads(tf.read_text()) if tf.exists() else {}
        for cond in conds:
            out_f = dst / "answers" / f"{cond}.json"
            if out_f.exists() and not args.force:
                print(f"SKIP {pid}/{cond} (already exists)")
                continue
            tasks.append((pid, cond, qs, out_f, tf))

    print(f"Running {len(tasks)} frozen held-out eval tasks with {args.workers} worker(s)...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(_answer_one, pid, cond, qs, out_f, args.model): (pid, cond, tf)
            for pid, cond, qs, out_f, tf in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            pid, cond, tf = futs[fut]
            tel = fut.result()
            tel_by_paper[pid][cond] = tel
            tf.write_text(json.dumps(tel_by_paper[pid], indent=2, ensure_ascii=False) + "\n")
            print(f"DONE {pid}/{cond}: turns={tel['num_turns']} wall={tel['wall_ms']/1000:.1f}s cost=${tel['total_cost_usd']:.3f}")

    for pid in papers:
        out = _grade(pid, "frozen_heldout", conds)
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}: " + " | ".join(summary))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ablate", "heldout-gen", "heldout-eval"):
        sp = sub.add_parser(name)
        sp.add_argument("--papers", nargs="*", help="Subset of paper IDs")
        sp.add_argument("--conds", nargs="*", help="Subset of conditions")
        sp.add_argument("--workers", type=int, default=4)
        sp.add_argument("--model", default="opus")
        sp.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if args.cmd == "ablate":
        cmd_ablate(args)
    elif args.cmd == "heldout-gen":
        cmd_heldout_gen(args)
    elif args.cmd == "heldout-eval":
        cmd_heldout_eval(args)


if __name__ == "__main__":
    main()
