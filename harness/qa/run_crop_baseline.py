#!/usr/bin/env python3
"""Track 4.3: Single-query visual QA benchmark comparing `slim`, `multimodal` (150 dpi full pages),
and `multimodal_crop` (150 dpi full pages + on-demand high-DPI `crop_region.py` zoom tool).

Runs fresh, isolated single-question sessions via local `claude` CLI (zero paid API spend while
capturing full list-equivalent cost, token, turn, crop-count, and wall-time telemetry) inside
our OS Seatbelt sandbox, and grades answers deterministically with `harness/qa/grade.py`.

Usage:
  .venv/bin/python harness/qa/run_crop_baseline.py run \
      --model haiku --tag claude_haiku55_crop \
      --conds slim multimodal multimodal_crop --workers 4
"""
import argparse
import concurrent.futures
import json
import pathlib
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

import pymupdf

REPO = pathlib.Path(__file__).resolve().parents[2]
HARNESS = REPO / "harness"
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS / "qa"))

from corpus import papers_root  # noqa: E402
import grade as grade_mod  # noqa: E402
import run_track_d as td  # noqa: E402
import sandbox as sb_mod  # noqa: E402

HELDOUT4 = td.HELDOUT4
PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable

CROP_HELPER_SRC = """#!/usr/bin/env python3
import argparse, pathlib, sys
import pymupdf

ap = argparse.ArgumentParser(description="Render a high-DPI crop from paper.pdf into agent/crops/.")
ap.add_argument("--page", type=int, required=True, help="1-based PDF page number")
ap.add_argument("--box", type=float, nargs=4, required=True, metavar=("X0", "Y0", "X1", "Y1"),
                help="Normalized [0..1] crop box: left top right bottom")
ap.add_argument("--dpi", type=int, default=350, help="Render DPI (150..500, default 350)")
ap.add_argument("--name", default="", help="Output filename stem inside agent/crops/")
args = ap.parse_args()

root = pathlib.Path(__file__).resolve().parent
pdf_path = root / "paper.pdf"
doc = pymupdf.open(str(pdf_path))
if args.page < 1 or args.page > len(doc):
    sys.exit(f"page {args.page} out of range 1..{len(doc)}")
x0, y0, x1, y1 = [max(0.0, min(1.0, v)) for v in args.box]
if x1 <= x0 + 0.01 or y1 <= y0 + 0.01:
    sys.exit(f"invalid box {args.box}; require x1 > x0 and y1 > y0")
dpi = max(150, min(500, args.dpi))
page = doc[args.page - 1]
rect = page.rect
clip = pymupdf.Rect(
    rect.x0 + x0 * rect.width,
    rect.y0 + y0 * rect.height,
    rect.x0 + x1 * rect.width,
    rect.y0 + y1 * rect.height,
)
crops_dir = root / "agent/crops"
crops_dir.mkdir(parents=True, exist_ok=True)
stem = "".join(c for c in (args.name or f"p{args.page:02d}_{int(x0*100)}_{int(y0*100)}_{int(x1*100)}_{int(y1*100)}") if c.isalnum() or c in "_-")
out_path = crops_dir / f"{stem}.png"
pix = page.get_pixmap(dpi=dpi, clip=clip)
pix.save(str(out_path))
print(f"wrote agent/crops/{out_path.name} ({pix.width}x{pix.height}px, page {args.page}, dpi={dpi})")
"""


def _paper_pdf(pid: str) -> pathlib.Path:
    p = papers_root(REPO) / pid
    for cand in (p / "work/paper.pdf", p / "raw/paper.pdf"):
        if cand.exists():
            return cand
    raise FileNotFoundError(f"no PDF found for {pid}")


def _ensure_pages_dir(pid: str, cache_root: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Render 150 dpi page PNGs and pdftotext.txt once per paper into a shared read-only cache."""
    cdir = cache_root / pid
    pdir = cdir / "pages"
    txt_f = cdir / "pdftotext.txt"
    pdf_src = _paper_pdf(pid)
    if not txt_f.exists() or not pdir.is_dir() or not list(pdir.glob("page-*.png")):
        pdir.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open(str(pdf_src))
        lines = []
        for i, page in enumerate(doc, 1):
            out_png = pdir / f"page-{i:02d}.png"
            if not out_png.exists():
                page.get_pixmap(dpi=150).save(str(out_png))
            lines.append(f"=== Page {i} ===\n" + page.get_text("text"))
        txt_f.write_text("\n\n".join(lines))
    return pdir, txt_f


def _build_sandbox(pid: str, cond: str, dst: pathlib.Path, cache_root: pathlib.Path) -> None:
    """Populate isolated per-question sandbox directory for `slim`, `multimodal`, or `multimodal_crop`."""
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "agent/crops").mkdir(parents=True, exist_ok=True)
    p = papers_root(REPO) / pid
    if cond == "slim":
        out = p / "out"
        for name in ("paper.slim.md", "index.json"):
            if (out / name).exists():
                shutil.copy2(out / name, dst / name)
        for sub in ("parts", "tables"):
            if (out / sub).is_dir():
                shutil.copytree(out / sub, dst / sub, dirs_exist_ok=True)
        # Strictly strip all PNGs in slim
        for png in dst.rglob("*.png"):
            png.unlink()
        return

    pdir, txt_f = _ensure_pages_dir(pid, cache_root)
    shutil.copy2(txt_f, dst / "pdftotext.txt")
    shutil.copytree(pdir, dst / "pages", dirs_exist_ok=True)
    if cond == "multimodal_crop":
        shutil.copy2(_paper_pdf(pid), dst / "paper.pdf")
        (dst / "crop_region.py").write_text(CROP_HELPER_SRC)


def _make_prompt(cond: str, q: dict) -> str:
    if cond == "slim":
        intro = (
            "You are answering ONE question about a research paper using ONLY the text-only extracted bundle "
            "in the current working directory (`paper.slim.md`, `index.json`, `parts/`, `tables/`). "
            "Start with `Grep` or `Read` on `paper.slim.md` and `index.json`, then open any referenced `parts/*.md` "
            "or `tables/*.csv` needed to verify the exact figure/chart/diagram value."
        )
    elif cond == "multimodal":
        intro = (
            "You are answering ONE question about a research paper using ONLY `pdftotext.txt` and 150-DPI full-page "
            "images in `pages/page-NN.png` inside the current working directory. Use `Grep` on `pdftotext.txt` to locate "
            "the relevant figure/page, then use `Read` on the relevant `pages/page-NN.png` image(s) to read the chart or diagram."
        )
    else:
        intro = (
            "You are answering ONE question about a research paper using `pdftotext.txt`, 150-DPI full-page images in "
            "`pages/page-NN.png`, AND an on-demand high-DPI crop tool `crop_region.py` in the current working directory. "
            "First use `Grep` on `pdftotext.txt` to locate the figure page and `Read` `pages/page-NN.png` to inspect the layout. "
            "Whenever a chart axis tick, legend, small label, bar value, or curve point is small or dense at 150 DPI, run:\n"
            f"  {shlex.quote(PY)} crop_region.py --page <N> --box <x0> <y0> <x1> <y1> --dpi 350 --name <stem>\n"
            "where `x0 y0 x1 y1` are normalized [0..1] fractions (left top right bottom) of the page, then `Read` "
            "`agent/crops/<stem>.png` to verify the exact value at high resolution."
        )
    return (
        f"{intro}\n\n"
        f"Question ({q['id']}): {q['question']}\n\n"
        "Rules:\n"
        "- Do NOT guess from memory; verify in the files in this directory.\n"
        "- Reply with ONLY a single JSON object (no markdown prose outside JSON):\n"
        '  {"answer": "<concise direct answer or NOT FOUND>", "where": "<exact file/page/figure>", "confidence": "high|medium|low"}\n'
    )


def _extract_answer_json(text: str) -> dict:
    raw = (text or "").strip()
    # Strip optional code fence
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S)
    cand = m.group(1) if m else raw
    try:
        obj = json.loads(cand)
        if isinstance(obj, dict) and "answer" in obj:
            return obj
    except Exception:
        pass
    # Fallback: find last JSON object with "answer"
    for m2 in reversed(list(re.finditer(r"\{[^{}]*\"answer\"[^{}]*\}", raw, re.S))):
        try:
            obj = json.loads(m2.group(0))
            if isinstance(obj, dict) and "answer" in obj:
                return obj
        except Exception:
            continue
    return {"answer": raw[:300], "where": "", "confidence": "low", "parse_fallback": True}


def run_one(
    pid: str,
    cond: str,
    q: dict,
    model: str,
    cache_root: pathlib.Path,
    sandbox_mode: str = "seatbelt",
) -> dict:
    exe = shutil.which("claude") or str(pathlib.Path.home() / ".local/bin/claude")
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"pe_t43_{pid}_{cond}_{q['id']}_") as td_str:
        sb_dir = pathlib.Path(td_str).resolve()
        _build_sandbox(pid, cond, sb_dir, cache_root)
        prompt = _make_prompt(cond, q)

        active_backend = sb_mod.resolve_backend(sandbox_mode)
        if cond == "multimodal_crop":
            # Outer OS Seatbelt confines filesystem writes strictly to agent/ and TMPDIR;
            # --restricted would block executing the venv Python binary via Bash.
            cmd = [
                exe, "-p",
                *([] if active_backend != "none" else ["--restricted"]),
                "--setting-sources", "",
                "--strict-mcp-config", "--disable-slash-commands",
                "--tools", "Read,Glob,Grep,Bash",
                "--allowed-tools", "Read", "Glob", "Grep", "Bash(*crop_region.py*)",
                "--permission-mode", "dontAsk",
                "--output-format", "json",
                "--model", model,
            ]
        else:
            cmd = [
                exe, "-p", "--restricted", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
                "--tools", "Read,Glob,Grep",
                "--allowed-tools", "Read", "Glob", "Grep",
                "--permission-mode", "dontAsk",
                "--output-format", "json",
                "--model", model,
            ]

        with sb_mod.make_sandbox_tmpdir("pe_t43_sb_") as stmp:
            wrapped, active_sb = sb_mod.wrap_command(
                cmd,
                mode="worker",
                requested=sandbox_mode,
                paper_dir=sb_dir,
                tmp_dir=pathlib.Path(stmp),
                cli_name="claude",
            )
            env = sb_mod.agent_env(["claude"], **({"TMPDIR": stmp, "CLAUDE_CODE_TMPDIR": stmp} if active_sb != "none" else {}))
            cp = subprocess.run(
                wrapped,
                cwd=str(sb_dir),
                env=env,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=180,
            )

        wall_s = round(time.monotonic() - t0, 3)
        crops_made = sorted(p.name for p in (sb_dir / "agent/crops").glob("*.png"))

        raw_out = (cp.stdout or "").strip()
        meta = {}
        result_text = ""
        try:
            obj = json.loads(raw_out)
            if isinstance(obj, dict):
                result_text = str(obj.get("result") or "")
                u = obj.get("usage") or {}
                mu = obj.get("modelUsage") or {}
                meta = {
                    "model": next(iter(mu.keys())) if isinstance(mu, dict) and mu else model,
                    "num_turns": obj.get("num_turns"),
                    "duration_ms": obj.get("duration_ms"),
                    "input_tokens": u.get("input_tokens"),
                    "output_tokens": u.get("output_tokens"),
                    "cache_read_tokens": u.get("cache_read_input_tokens"),
                    "cache_creation_tokens": u.get("cache_creation_input_tokens"),
                    "cost_usd": round(float(obj["total_cost_usd"]), 6) if obj.get("total_cost_usd") is not None else None,
                }
        except Exception as e:
            meta = {"parse_error": str(e), "stderr_tail": (cp.stderr or "")[-300:]}

        ans_obj = _extract_answer_json(result_text)
        ans_str = str(ans_obj.get("answer") or "")
        auto_verdict = grade_mod.auto(q, ans_str)
        return {
            "paper": pid,
            "cond": cond,
            "id": q["id"],
            "category": q.get("category"),
            "question": q["question"],
            "gold": q.get("answer"),
            "answer": ans_str,
            "where": ans_obj.get("where", ""),
            "confidence": ans_obj.get("confidence", ""),
            "auto_verdict": auto_verdict,
            "rc": cp.returncode,
            "sandbox": active_sb,
            "wall_s": wall_s,
            "crops_made": len(crops_made),
            "crop_files": crops_made,
            "telemetry": meta,
        }


def load_visual_questions(papers: list[str], limit: int = 0) -> list[tuple[str, dict]]:
    out = []
    for pid in papers:
        qf = papers_root(REPO) / pid / "qa/frozen_heldout/questions.json"
        qs = json.loads(qf.read_text())
        for q in qs:
            if q.get("category") in ("chart", "diagram"):
                out.append((pid, q))
    return out[:limit] if limit > 0 else out


def summarize(rows: list[dict], conds: list[str], reviews: dict | None = None) -> dict:
    reviews = reviews or {}
    by_cond = {}
    for cond in conds:
        crows = [r for r in rows if r["cond"] == cond]
        chart_ok = chart_n = diag_ok = diag_n = rev_n = 0
        costs, walls, turns, crops = [], [], [], []
        in_eff = []
        for r in crows:
            key = f"{r['paper']}:{r['id']}"
            v = (reviews.get(cond) or {}).get(key, {}).get("verdict") or r["auto_verdict"]
            if v == "review":
                rev_n += 1
            ok = v == "correct"
            if r["category"] == "chart":
                chart_n += 1
                chart_ok += int(ok)
            else:
                diag_n += 1
                diag_ok += int(ok)
            t = r.get("telemetry") or {}
            if t.get("cost_usd") is not None:
                costs.append(t["cost_usd"])
            walls.append(r["wall_s"])
            if t.get("num_turns") is not None:
                turns.append(t["num_turns"])
            crops.append(r.get("crops_made", 0))
            tot_in = sum(int(t.get(k) or 0) for k in ("input_tokens", "cache_read_tokens", "cache_creation_tokens"))
            if tot_in:
                in_eff.append(tot_in)
        tot_n = chart_n + diag_n
        tot_ok = chart_ok + diag_ok
        by_cond[cond] = {
            "n": tot_n,
            "correct": tot_ok,
            "pct": round(100.0 * tot_ok / tot_n, 1) if tot_n else 0.0,
            "chart": f"{chart_ok}/{chart_n}",
            "diagram": f"{diag_ok}/{diag_n}",
            "unresolved_review": rev_n,
            "mean_cost_usd": round(statistics.mean(costs), 5) if costs else None,
            "total_cost_usd": round(sum(costs), 4) if costs else None,
            "mean_wall_s": round(statistics.mean(walls), 2) if walls else None,
            "mean_turns": round(statistics.mean(turns), 2) if turns else None,
            "mean_in_tokens": round(statistics.mean(in_eff)) if in_eff else None,
            "mean_crops": round(statistics.mean(crops), 2) if crops else 0.0,
            "pct_used_crop": round(100.0 * sum(1 for c in crops if c > 0) / len(crops), 1) if crops else 0.0,
        }
    return by_cond


def main():
    ap = argparse.ArgumentParser(description="Track 4.3 multimodal + crop_region visual QA benchmark")
    ap.add_argument("--model", default="haiku", help="Claude CLI model alias/id (default: haiku)")
    ap.add_argument("--conds", nargs="+", default=["slim", "multimodal", "multimodal_crop"])
    ap.add_argument("--papers", nargs="+", default=list(HELDOUT4))
    ap.add_argument("--limit", type=int, default=0, help="Optional cap on total visual questions (for pilot)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True, help="Output JSON path (resumable)")
    ap.add_argument("--reviews", default="", help="Optional JSON file with hand verdicts for 'review' rows")
    ap.add_argument("--sandbox", default="seatbelt", choices=["auto", "seatbelt", "docker", "none"])
    args = ap.parse_args()

    out_path = pathlib.Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if out_path.exists():
        prev = json.loads(out_path.read_text())
        for r in prev.get("rows", []):
            existing[(r["paper"], r["cond"], r["id"])] = r

    items = load_visual_questions(args.papers, limit=args.limit)
    tasks = []
    for cond in args.conds:
        for pid, q in items:
            if (pid, cond, q["id"]) not in existing:
                tasks.append((pid, cond, q))

    print(f"Track 4.3 visual QA: {len(items)} questions x {len(args.conds)} conds = {len(items)*len(args.conds)} total; {len(tasks)} pending (model={args.model}, workers={args.workers})")

    with tempfile.TemporaryDirectory(prefix="pe_t43_pages_cache_") as cache_str:
        cache_root = pathlib.Path(cache_str)
        # Pre-render 150 dpi page PNGs once before worker fan-out
        if any(c in ("multimodal", "multimodal_crop") for c in args.conds):
            for pid in sorted({p for p, _ in items}):
                _ensure_pages_dir(pid, cache_root)

        def _save():
            rows = sorted(existing.values(), key=lambda r: (args.conds.index(r["cond"]) if r["cond"] in args.conds else 99, r["paper"], int(r["id"][1:]) if r["id"][1:].isdigit() else 999))
            revs = json.loads(pathlib.Path(args.reviews).read_text()) if args.reviews and pathlib.Path(args.reviews).exists() else {}
            payload = {
                "model": args.model,
                "conds": args.conds,
                "papers": args.papers,
                "summary": summarize(rows, args.conds, revs),
                "rows": rows,
            }
            out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

        if tasks:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = {ex.submit(run_one, pid, cond, q, args.model, cache_root, args.sandbox): (pid, cond, q) for pid, cond, q in tasks}
                done = 0
                for fut in concurrent.futures.as_completed(futs):
                    pid, cond, q = futs[fut]
                    row = fut.result()
                    existing[(pid, cond, q["id"])] = row
                    done += 1
                    print(f"  [{done}/{len(tasks)}] {cond:15s} {pid} {q['id']:3s} ({q['category']:7s}) -> {row['auto_verdict']:7s} crops={row['crops_made']} wall={row['wall_s']:.1f}s ans={row['answer'][:60]!r}")
                    if done % 6 == 0 or done == len(tasks):
                        _save()
        else:
            _save()

    final = json.loads(out_path.read_text())
    print("\n=== Summary ===")
    print(json.dumps(final["summary"], indent=2))
    reviews_needed = [r for r in final["rows"] if r["auto_verdict"] == "review"]
    if reviews_needed:
        print(f"\nRows needing hand check ({len(reviews_needed)}):")
        for r in reviews_needed:
            print(f"  {r['cond']:15s} {r['paper']}:{r['id']} gold={r['gold']!r} got={r['answer']!r}")


if __name__ == "__main__":
    main()
