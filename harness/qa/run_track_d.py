#!/usr/bin/env python3
"""Track D empirical evaluation runner:
  1. `parsers-eval`: evaluates open-source PDF-to-Markdown parsers (pymupdf4llm, docling, marker)
     on the 4-paper, 120-question frozen held-out set using the exact same isolated Claude Opus 5.5
     sandbox as Track B (`run_track_b.py`).
  2. `xfamily-eval`: evaluates cross-family frontier models (OpenAI GPT-5.x, Google Gemini 3.x)
     via OpenRouter with a strictly directory-confined tool-calling sandbox (`list_files`,
     `read_file`, `grep_files`, `read_image` [multimodal only], `submit_answers`) across all
     5 frozen held-out conditions (`full`, `slim`, `multimodal`, `det_only`, `baseline`), logging
     exact token usage, turns, wall time, and USD cost returned by OpenRouter.
"""
import argparse
import base64
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "harness"))
sys.path.insert(0, str(REPO / "harness/qa"))
from corpus import papers_root  # noqa: E402
import run_track_b as tb  # noqa: E402

HELDOUT4 = tb.HELDOUT4
PY = tb.PY
HARNESS = tb.HARNESS
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def _build_any_bundle(pid: str, cond: str, dst: pathlib.Path, questions: list[dict]) -> str:
    if cond in ("pymupdf4llm", "docling", "marker"):
        src = papers_root(REPO) / pid
        dst.mkdir(parents=True, exist_ok=True)
        stripped = [
            {k: q[k] for k in ("id", "question", "answer_type") if k in q}
            for q in questions
        ]
        (dst / "questions.json").write_text(json.dumps(stripped, indent=1, ensure_ascii=False) + "\n")
        md_src = src / "qa/frozen_heldout/parsers" / cond / "paper.md"
        if not md_src.exists():
            raise FileNotFoundError(f"Missing parser output: {md_src}")
        shutil.copy2(md_src, dst / "paper.md")
        return f"Start at `paper.md` (converted from the PDF by `{cond}`)."
    return tb._build_bundle(pid, cond, dst, questions)


def _answer_claude(pid: str, cond: str, questions: list[dict], out_ans_path: pathlib.Path, model: str = "opus") -> dict:
    with tempfile.TemporaryDirectory(prefix=f"qad_{pid}_{cond}_") as td:
        bdir = pathlib.Path(td)
        entry_hint = _build_any_bundle(pid, cond, bdir, questions)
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
        tel = tb._run_claude(bdir, prompt, model=model, timeout=900)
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


# ---------------- Sandboxed OpenRouter cross-family tool-calling runner ----------------

def _safe_path(bdir: pathlib.Path, rel: str) -> pathlib.Path:
    root = bdir.resolve()
    p = (root / str(rel).lstrip("/")).resolve()
    if not p.is_relative_to(root):
        raise ValueError(f"Path outside sandbox: {rel}")
    return p


def _or_call(payload: dict, api_key: str, retries: int = 6) -> dict:
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://goodmachines.ai/paper-extract",
        "X-Title": "paper-extract-eval",
    }
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(OPENROUTER_URL, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            err_obj = data.get("error") if isinstance(data, dict) else None
            if err_obj and not data.get("choices"):
                code = int(err_obj.get("code") or 0) if str(err_obj.get("code") or "").isdigit() else 0
                last_err = RuntimeError(f"OpenRouter JSON error {code}: {str(err_obj)[:300]}")
                if code in (429, 500, 502, 503, 504) or "timeout" in str(err_obj).lower():
                    time.sleep(min(2.0 * (attempt + 1), 30.0))
                    continue
                raise last_err
            return data
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:500]
            last_err = RuntimeError(f"HTTP {e.code}: {err_body}")
            if e.code == 402 and "in_flight" in err_body:
                # OpenRouter in-flight budget exhausted: honor Retry-After and retry
                retry_after = float(e.headers.get("Retry-After") or 30)
                wait = min(retry_after, 90.0)
                print(f"  [or_call] 402 in-flight budget; waiting {wait:.0f}s (attempt {attempt + 1}/{retries})", flush=True)
                time.sleep(wait)
                continue
            if e.code in (429, 500, 502, 503, 504):
                retry_after = float(e.headers.get("Retry-After") or (2.0 * (attempt + 1)))
                time.sleep(min(retry_after, 60.0))
                continue
            raise last_err
        except Exception as e:
            last_err = e
            time.sleep(2.0 * (attempt + 1))
    raise last_err


def _tool_defs(allow_images: bool) -> list[dict]:
    defs = [
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List all files available in the isolated paper bundle directory.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a slice of lines from a text/markdown/json/csv file inside the bundle.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path inside the bundle (e.g. paper.md, paper.txt, index.json, parts/table1.md)."},
                        "offset": {"type": "integer", "description": "1-based starting line number (default 1)."},
                        "limit": {"type": "integer", "description": "Max lines to read (default 400, max 800)."},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "grep_files",
                "description": "Search for a case-insensitive regex or substring across text files in the bundle.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Search pattern (case-insensitive regex or literal)."},
                        "path": {"type": "string", "description": "Optional relative file or directory to restrict search (default '.')."},
                        "max_matches": {"type": "integer", "description": "Maximum matching lines to return (default 60)."},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_answers",
                "description": "Submit the final answers array once you have answered ALL questions in questions.json.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answers": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "answer": {"type": "string"},
                                    "where": {"type": "string"},
                                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                                },
                                "required": ["id", "answer", "where", "confidence"],
                            },
                        }
                    },
                    "required": ["answers"],
                },
            },
        },
    ]
    if allow_images:
        defs.append({
            "type": "function",
            "function": {
                "name": "read_images",
                "description": "Inspect one or more rendered PDF page PNG images from `pages/` (up to 4 per call).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "paths": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Relative image paths inside `pages/` (e.g. ['pages/page-03.png', 'pages/page-04.png']).",
                        }
                    },
                    "required": ["paths"],
                },
            },
        })
    return defs


def _answer_openrouter(
    pid: str,
    cond: str,
    questions: list[dict],
    out_ans_path: pathlib.Path,
    model: str,
    reasoning_effort: str = "medium",
    max_turns: int = 35,
) -> dict:
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set (set it to an OpenRouter API key; this run calls paid models)")

    allow_images = (cond == "multimodal")
    expected_ids = [q["id"] for q in questions]
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix=f"qax_{pid}_{cond}_") as td:
        bdir = pathlib.Path(td)
        entry_hint = _build_any_bundle(pid, cond, bdir, questions)
        if allow_images:
            entry_hint = entry_hint.replace("using the Read tool", "using the `read_images` tool (you may load up to 4 pages per call)")

        all_files = sorted(str(p.relative_to(bdir)) for p in bdir.rglob("*") if p.is_file())
        q_json = (bdir / "questions.json").read_text()

        sys_msg = (
            "You are taking an objective reading-comprehension test about a single research paper. "
            "Use ONLY the files in this isolated bundle directory via the provided tools. "
            "Never rely on outside or memorized knowledge: if a requested fact is absent from the provided files, "
            "answer \"NOT FOUND\". Give concise, direct answers matching each question's `answer_type` "
            "(`number`, `text`, or `list`; separate list items with `; `). When finished, call `submit_answers` "
            "with every question id."
        )
        user_msg = (
            f"{entry_hint}\n\n"
            f"Files in bundle ({len(all_files)}): {', '.join(all_files[:40])}"
            + (f" ... (+{len(all_files)-40} more)" if len(all_files) > 40 else "")
            + f"\n\nHere is `questions.json` ({len(questions)} questions):\n```json\n{q_json}\n```\n"
            "Read the paper files carefully (and inspect rendered page PNGs via `read_images` whenever available for figures/charts/diagrams/styling), "
            "then call `submit_answers` with all 30 answers."
        )

        messages: list[dict] = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]
        tools = _tool_defs(allow_images)

        total_in = 0
        total_out = 0
        total_cached = 0
        total_cost = 0.0
        submitted = None
        files_read = []
        turns = 0

        for turn in range(1, max_turns + 1):
            turns = turn
            payload: dict = {
                "model": model,
                "messages": messages,
                "tools": tools,
                "tool_choice": "auto",
                "usage": {"include": True},
            }
            if reasoning_effort:
                payload["reasoning"] = {"effort": reasoning_effort}

            resp = _or_call(payload, api_key)
            usage = resp.get("usage") or {}
            total_in += int(usage.get("prompt_tokens") or 0)
            total_out += int(usage.get("completion_tokens") or 0)
            pdet = usage.get("prompt_tokens_details") or {}
            total_cached += int(pdet.get("cached_tokens") or 0)
            if usage.get("cost") is not None:
                total_cost += float(usage["cost"])

            choices = resp.get("choices") or []
            if not choices:
                raise RuntimeError(f"{pid}/{cond}: empty choices from OpenRouter: {str(resp)[:300]}")
            msg = choices[0].get("message") or {}
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls:
                # Try parsing JSON array from content if model answered directly
                content = msg.get("content") or ""
                m = re.search(r"\[\s*\{.*\}\s*\]", content, re.S)
                if m:
                    try:
                        cand = json.loads(m.group(0))
                        if isinstance(cand, list) and {x.get("id") for x in cand} == set(expected_ids):
                            submitted = cand
                            break
                    except Exception:
                        pass
                messages.append({
                    "role": "user",
                    "content": "Please call the `submit_answers` tool with all 30 answers (matching every id in questions.json).",
                })
                continue

            pending_images: list[tuple[str, str]] = []
            for tc in tool_calls:
                fn = tc["function"]["name"]
                try:
                    fargs = json.loads(tc["function"].get("arguments") or "{}")
                except Exception as e:
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"JSON arg error: {e}"})
                    continue

                if fn == "list_files":
                    out = "\n".join(all_files)
                elif fn == "read_file":
                    try:
                        p = _safe_path(bdir, fargs["path"])
                        if not p.is_file():
                            out = f"Error: file not found: {fargs['path']}"
                        else:
                            lines = p.read_text(errors="replace").splitlines()
                            off = max(1, int(fargs.get("offset") or 1))
                            lim = min(800, max(1, int(fargs.get("limit") or 400)))
                            chunk = lines[off - 1 : off - 1 + lim]
                            files_read.append(f"{fargs['path']}:{off}-{off+len(chunk)-1}")
                            header = f"# {fargs['path']} (lines {off}-{off+len(chunk)-1} of {len(lines)})\n"
                            out = header + "\n".join(f"{off+i}: {ln}" for i, ln in enumerate(chunk))
                            if len(out) > 48000:
                                out = out[:48000] + "\n... [truncated; pass smaller limit/offset]"
                    except Exception as e:
                        out = f"Error: {e}"
                elif fn == "grep_files":
                    try:
                        pat = fargs["pattern"]
                        rel = fargs.get("path") or "."
                        lim = min(100, max(1, int(fargs.get("max_matches") or 60)))
                        target = _safe_path(bdir, rel)
                        rx = re.compile(pat, re.I)
                        targets = [target] if target.is_file() else sorted(x for x in target.rglob("*") if x.is_file() and x.suffix.lower() not in (".png", ".jpg", ".jpeg", ".pdf"))
                        hits = []
                        for tf in targets:
                            rname = str(tf.relative_to(bdir))
                            for ln_no, ln in enumerate(tf.read_text(errors="replace").splitlines(), 1):
                                if rx.search(ln):
                                    hits.append(f"{rname}:{ln_no}: {ln[:220]}")
                                    if len(hits) >= lim:
                                        break
                            if len(hits) >= lim:
                                break
                        out = "\n".join(hits) if hits else "No matches."
                    except Exception as e:
                        out = f"Error: {e}"
                elif fn == "read_images" and allow_images:
                    paths = (fargs.get("paths") or [])[:4]
                    loaded = []
                    for rp in paths:
                        try:
                            p = _safe_path(bdir, rp)
                            if not p.is_file() or p.suffix.lower() != ".png":
                                loaded.append(f"{rp}: not a PNG file")
                                continue
                            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                            pending_images.append((rp, b64))
                            files_read.append(rp)
                            loaded.append(f"{rp}: attached below")
                        except Exception as e:
                            loaded.append(f"{rp}: error {e}")
                    out = "\n".join(loaded) if loaded else "No image paths provided."
                elif fn == "submit_answers":
                    cand = fargs.get("answers")
                    if not isinstance(cand, list):
                        out = "Error: `answers` must be a list."
                    else:
                        got_ids = [x.get("id") for x in cand if isinstance(x, dict)]
                        missing = [i for i in expected_ids if i not in got_ids]
                        if missing:
                            out = f"Error: missing question ids: {missing}. Please resubmit all {len(expected_ids)} answers."
                        else:
                            # Deduplicate keeping last in expected order
                            by_id = {x["id"]: x for x in cand if isinstance(x, dict) and x.get("id") in expected_ids}
                            submitted = [by_id[i] for i in expected_ids]
                            out = f"Accepted {len(submitted)} answers."
                else:
                    out = f"Unknown tool: {fn}"

                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out})

            if submitted is not None:
                break

            if pending_images:
                parts: list[dict] = [{"type": "text", "text": "Here are the requested page image(s):"}]
                for rp, b64 in pending_images:
                    parts.append({"type": "text", "text": f"Image: {rp}"})
                    parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                messages.append({"role": "user", "content": parts})

        if submitted is None:
            raise RuntimeError(f"{pid}/{cond}/{model}: failed to submit answers within {max_turns} turns")

        out_ans_path.parent.mkdir(parents=True, exist_ok=True)
        out_ans_path.write_text(json.dumps(submitted, indent=1, ensure_ascii=False) + "\n")
        wall_ms = int((time.monotonic() - t0) * 1000)
        return {
            "model": [model],
            "reasoning_effort": reasoning_effort,
            "num_turns": turns,
            "duration_ms": wall_ms,
            "wall_ms": wall_ms,
            "total_cost_usd": round(total_cost, 6),
            "input_tokens": total_in,
            "output_tokens": total_out,
            "cache_read_input_tokens": total_cached,
            "files_read_count": len(files_read),
            "files_summary": ", ".join(dict.fromkeys(files_read))[:400],
        }


def _carry_frozen_reviews(pid: str, target_set: str, conds: list[str]):
    """Carry over hand verdicts from frozen_heldout/review.json ONLY on exact normalized answer match."""
    qa = papers_root(REPO) / pid / "qa"
    prior = {}
    for sub in ("frozen_heldout", "frozen_heldout_gpt", "frozen_heldout_gemini"):
        rf = qa / sub / "review.json"
        resf = qa / sub / "results.json"
        if rf.exists() and resf.exists():
            res = json.loads(resf.read_text())
            for c, items in json.loads(rf.read_text()).items():
                amap = {r["id"]: r["answer"] for r in res.get(c, [])}
                for qid, v in items.items():
                    if qid in amap:
                        prior[(qid, tb._norm_ans(amap[qid]))] = v
    dst = qa / target_set
    rev_f = dst / "review.json"
    review = json.loads(rev_f.read_text()) if rev_f.exists() else {}
    for c in conds:
        af = dst / "answers" / f"{c}.json"
        if not af.exists():
            continue
        for x in json.loads(af.read_text()):
            v = prior.get((x["id"], tb._norm_ans(x.get("answer", ""))))
            if v and x["id"] not in review.get(c, {}):
                review.setdefault(c, {})[x["id"]] = {**v, "why": v["why"] + " [carried over: identical answer text]"}
    if review:
        rev_f.write_text(json.dumps(review, indent=1, ensure_ascii=False) + "\n")


def _grade_existing(pid: str, set_name: str) -> str:
    """Always retain every saved condition when grading a subset retry."""
    dst = papers_root(REPO) / pid / "qa" / set_name
    conds = sorted(p.stem for p in (dst / "answers").glob("*.json"))
    if not conds:
        return "No completed answers to grade."
    _carry_frozen_reviews(pid, set_name, conds)
    return tb._grade(pid, set_name, conds)


def cmd_parsers_eval(args):
    papers = args.papers or HELDOUT4
    conds = args.conds or ["pymupdf4llm", "docling", "marker"]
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

    failures = []
    print(f"Running {len(tasks)} parser-baseline eval tasks with {args.workers} worker(s)...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(_answer_claude, pid, cond, qs, out_f, args.model): (pid, cond, tf)
            for pid, cond, qs, out_f, tf in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            pid, cond, tf = futs[fut]
            try:
                tel = fut.result()
            except Exception as exc:
                failures.append(f"{pid}/{cond}")
                print(f"FAIL {pid}/{cond}: {exc}", file=sys.stderr, flush=True)
                continue
            tel_by_paper[pid][cond] = tel
            tf.write_text(json.dumps(tel_by_paper[pid], indent=2, ensure_ascii=False) + "\n")
            print(f"DONE {pid}/{cond}: turns={tel['num_turns']} wall={tel['wall_ms']/1000:.1f}s cost=${tel['total_cost_usd']:.3f}", flush=True)

    # Re-grade ALL conditions present in frozen_heldout/answers/
    for pid in papers:
        out = _grade_existing(pid, "frozen_heldout")
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}: " + " | ".join(summary), flush=True)
    if failures:
        raise RuntimeError(f"Incomplete evaluation; failed tasks: {', '.join(failures)}")


def cmd_xfamily_eval(args):
    papers = args.papers or HELDOUT4
    conds = args.conds or ["full", "slim", "multimodal", "det_only", "baseline"]
    set_name = f"frozen_heldout_{args.tag}"
    tasks = []
    tel_by_paper = {}
    for pid in papers:
        src_q = papers_root(REPO) / pid / "qa/frozen_heldout/questions.json"
        dst = papers_root(REPO) / pid / "qa" / set_name
        dst.mkdir(parents=True, exist_ok=True)
        if not (dst / "questions.json").exists():
            shutil.copy2(src_q, dst / "questions.json")
        qs = json.loads((dst / "questions.json").read_text())
        tf = dst / "telemetry.json"
        tel_by_paper[pid] = json.loads(tf.read_text()) if tf.exists() else {}
        for cond in conds:
            out_f = dst / "answers" / f"{cond}.json"
            if out_f.exists() and not args.force:
                print(f"SKIP {pid}/{set_name}/{cond} (already exists)")
                continue
            tasks.append((pid, cond, qs, out_f, tf))

    failures = []
    print(f"Running {len(tasks)} cross-family tasks ({args.model} -> {set_name}) with {args.workers} worker(s)...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(_answer_openrouter, pid, cond, qs, out_f, args.model, args.effort): (pid, cond, tf)
            for pid, cond, qs, out_f, tf in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            pid, cond, tf = futs[fut]
            try:
                tel = fut.result()
            except Exception as exc:
                failures.append(f"{pid}/{cond}")
                print(f"FAIL {pid}/{args.tag}/{cond}: {exc}", file=sys.stderr, flush=True)
                continue
            tel_by_paper[pid][cond] = tel
            tf.write_text(json.dumps(tel_by_paper[pid], indent=2, ensure_ascii=False) + "\n")
            print(
                f"DONE {pid}/{args.tag}/{cond}: turns={tel['num_turns']} wall={tel['wall_ms']/1000:.1f}s "
                f"in={tel['input_tokens']} cached={tel['cache_read_input_tokens']} out={tel['output_tokens']} "
                f"cost=${tel['total_cost_usd']:.3f}",
                flush=True,
            )

    for pid in papers:
        out = _grade_existing(pid, set_name)
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}/{args.tag}: " + " | ".join(summary), flush=True)
    if failures:
        raise RuntimeError(f"Incomplete evaluation; failed tasks: {', '.join(failures)}")


def cmd_parse_marker(args):
    """Run Marker single-process CPU-pinned on frozen held-out PDFs to avoid Apple Silicon OpenMP/MPS segfaults."""
    papers = args.papers or HELDOUT4
    marker_bin = shutil.which("marker_single") or str(pathlib.Path.home() / "miniconda3/bin/marker_single")
    if not pathlib.Path(marker_bin).exists():
        raise FileNotFoundError(f"marker_single not found at {marker_bin}")
    env = {
        **os.environ,
        "TORCH_DEVICE": "cpu",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    for pid in papers:
        out_dir = papers_root(REPO) / pid / "qa/frozen_heldout/parsers/marker"
        if (out_dir / "paper.md").exists() and (out_dir / "paper.md").stat().st_size > 0 and not args.force:
            print(f"SKIP {pid} (already exists)", flush=True)
            continue
        print(f"=== MARKER {pid} ===", flush=True)
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"marker_{pid}_") as td:
            subprocess.run(
                [
                    marker_bin,
                    str(papers_root(REPO) / pid / "raw/paper.pdf"),
                    "--disable_multiprocessing",
                    "--disable_image_extraction",
                    "--disable_tqdm",
                    "--output_dir",
                    td,
                ],
                env=env,
                check=True,
            )
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(pathlib.Path(td) / "paper/paper.md"), str(out_dir / "paper.md"))
            meta = pathlib.Path(td) / "paper/paper_meta.json"
            if meta.exists():
                shutil.move(str(meta), str(out_dir / "paper_meta.json"))
        sz = (out_dir / "paper.md").stat().st_size
        print(f"DONE {pid} bytes={sz} elapsed={time.monotonic() - t0:.1f}s", flush=True)

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp1 = sub.add_parser("parsers-eval")
    sp1.add_argument("--papers", nargs="*")
    sp1.add_argument("--conds", nargs="*")
    sp1.add_argument("--workers", type=int, default=4)
    sp1.add_argument("--model", default="opus")
    sp1.add_argument("--force", action="store_true")

    sp2 = sub.add_parser("xfamily-eval")
    sp2.add_argument("--tag", required=True, help="e.g. gpt or gemini")
    sp2.add_argument("--model", required=True, help="OpenRouter model id")
    sp2.add_argument("--effort", default="medium")
    sp2.add_argument("--papers", nargs="*")
    sp2.add_argument("--conds", nargs="*")
    sp2.add_argument("--workers", type=int, default=4)
    sp2.add_argument("--force", action="store_true")

    sp3 = sub.add_parser("parse-marker")
    sp3.add_argument("--papers", nargs="*")
    sp3.add_argument("--force", action="store_true")

    args = ap.parse_args()
    if args.cmd == "parsers-eval":
        cmd_parsers_eval(args)
    elif args.cmd == "xfamily-eval":
        cmd_xfamily_eval(args)
    elif args.cmd == "parse-marker":
        cmd_parse_marker(args)


if __name__ == "__main__":
    main()
