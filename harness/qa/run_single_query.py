#!/usr/bin/env python3
"""Track E: Single-query RAG / token-cost evaluation runner.

Unlike Track B/D (which amortize reading an entire paper across a 30-question batch session),
this runner evaluates ONE question per fresh, isolated OpenRouter session with zero shared
conversation history between questions. It measures accuracy, input/output/cached tokens,
bytes read, page images read, tool turns, wall latency, and USD cost per query across
conditions (`full`, `slim`, `multimodal`, `baseline`, `det_only`).

Usage:
  .venv/bin/python harness/qa/run_single_query.py run \
      --model anthropic/claude-haiku-5.5 --tag haiku55 \
      --conds full slim multimodal --workers 8 --budget-usd 5.0

  .venv/bin/python harness/qa/run_single_query.py report --tags haiku55 luna56
"""
import argparse
import base64
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import statistics
import sys
import tempfile
import threading
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "harness"))
sys.path.insert(0, str(REPO / "harness/qa"))
from corpus import papers_root  # noqa: E402
import run_track_b as tb  # noqa: E402
import run_track_d as td  # noqa: E402

HELDOUT4 = td.HELDOUT4
SINGLE_TOOL_MAX_TURNS = 16


def _single_tool_defs(allow_images: bool) -> list[dict]:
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
                        "path": {
                            "type": "string",
                            "description": "Relative path inside the bundle (e.g. paper.slim.md, paper.md, index.json, parts/table01.md).",
                        },
                        "offset": {"type": "integer", "description": "1-based starting line number (default 1)."},
                        "limit": {"type": "integer", "description": "Max lines to read (default 250, max 600)."},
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
                        "max_matches": {"type": "integer", "description": "Maximum matching lines to return (default 40)."},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_answer",
                "description": "Submit your final answer to the single question.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answer": {"type": "string", "description": "Concise, direct answer (or 'NOT FOUND' if genuinely absent)."},
                        "where": {"type": "string", "description": "Exact location/file/section/table/figure where you verified the answer."},
                        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    },
                    "required": ["answer", "where", "confidence"],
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
                            "description": "Relative image paths inside `pages/` (e.g. ['pages/page-03.png']).",
                        }
                    },
                    "required": ["paths"],
                },
            },
        })
    return defs


def _build_single_bundle(pid: str, cond: str, dst: pathlib.Path, q: dict) -> str:
    """Build an isolated bundle containing ONLY one question (stripped of gold answer)."""
    return td._build_any_bundle(pid, cond, dst, [q])


def answer_single_question(
    pid: str,
    cond: str,
    q: dict,
    model: str,
    reasoning_effort: str = "low",
    max_turns: int = SINGLE_TOOL_MAX_TURNS,
) -> tuple[dict, dict]:
    """Run one fresh, isolated single-query OpenRouter session for question `q`.

    Returns (answer_obj, telemetry_obj).
    """
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set (set it to an OpenRouter API key; this run calls paid models)")

    allow_images = (cond == "multimodal")
    qid = q["id"]
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix=f"qasq_{pid}_{cond}_{qid}_") as td_dir:
        bdir = pathlib.Path(td_dir)
        entry_hint = _build_single_bundle(pid, cond, bdir, q)
        if allow_images:
            entry_hint = entry_hint.replace(
                "using the Read tool",
                "using the `read_images` tool (you may load up to 4 pages per call)",
            )

        all_files = sorted(
            str(p.relative_to(bdir))
            for p in bdir.rglob("*")
            if p.is_file() and p.name != "questions.json"
        )
        # Keep index.json / slim pointers discoverable without privileging any one condition unfairly
        sys_msg = (
            "You are answering a single factual reading-comprehension question about one research paper. "
            "Use ONLY the files in this isolated bundle directory via the provided tools. "
            "Never rely on outside or memorized knowledge: if the requested fact is genuinely absent "
            "from the provided files, answer \"NOT FOUND\". Be thorough enough to verify the exact "
            "evidence, yet efficient: target the relevant section, table, figure, or sidecar rather "
            "than reading unrelated sections. Give a concise, direct answer matching `answer_type` "
            "(`number`, `text`, or `list`; separate list items with `; `), then call `submit_answer`."
        )
        user_msg = (
            f"{entry_hint}\n\n"
            f"Files in bundle ({len(all_files)}): {', '.join(all_files[:35])}"
            + (f" ... (+{len(all_files) - 35} more)" if len(all_files) > 35 else "")
            + f"\n\nQuestion ({qid}, answer_type={q.get('answer_type', 'text')}):\n"
            + f"{q['question']}\n\n"
            + "Locate and verify the answer in the bundle, then call `submit_answer`."
        )

        messages: list[dict] = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]
        tools = _single_tool_defs(allow_images)

        total_in = 0
        total_out = 0
        total_cached = 0
        total_cost = 0.0
        bytes_read = 0
        images_read = 0
        files_read: list[str] = []
        submitted: dict | None = None
        turns = 0

        submit_only_tools = [t for t in tools if t["function"]["name"] == "submit_answer"]
        for turn in range(1, max_turns + 1):
            turns = turn
            is_final = (turn == max_turns)
            payload: dict = {
                "model": model,
                "messages": messages,
                "tools": submit_only_tools if is_final else tools,
                "tool_choice": {"type": "function", "function": {"name": "submit_answer"}} if is_final else "auto",
                "usage": {"include": True},
            }
            if reasoning_effort and reasoning_effort != "none":
                payload["reasoning"] = {"effort": reasoning_effort}

            resp = td._or_call(payload, api_key)
            usage = resp.get("usage") or {}
            total_in += int(usage.get("prompt_tokens") or 0)
            total_out += int(usage.get("completion_tokens") or 0)
            pdet = usage.get("prompt_tokens_details") or {}
            total_cached += int(pdet.get("cached_tokens") or 0)
            if usage.get("cost") is not None:
                total_cost += float(usage["cost"])

            choices = resp.get("choices") or []
            if not choices:
                raise RuntimeError(f"{pid}/{cond}/{qid}: empty choices from OpenRouter: {str(resp)[:240]}")
            msg = choices[0].get("message") or {}
            messages.append(msg)
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls:
                content = (msg.get("content") or "").strip()
                # If the model already gave a JSON object with answer, accept it; otherwise nudge once to call submit_answer
                m = re.search(r"\{.*\"answer\".*\}", content, re.S)
                if m:
                    try:
                        obj = json.loads(m.group(0))
                        if isinstance(obj, dict) and "answer" in obj:
                            submitted = {
                                "id": qid,
                                "answer": str(obj.get("answer", "")),
                                "where": str(obj.get("where", "")),
                                "confidence": str(obj.get("confidence", "medium")),
                            }
                            break
                    except Exception:
                        pass
                if turn >= max_turns - 1 and content:
                    submitted = {"id": qid, "answer": content[:300], "where": "", "confidence": "low"}
                    break
                messages.append({
                    "role": "user",
                    "content": "Please call the `submit_answer` tool now with your final answer.",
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
                        p = td._safe_path(bdir, fargs["path"])
                        if not p.is_file():
                            out = f"Error: file not found: {fargs['path']}"
                        else:
                            lines = p.read_text(errors="replace").splitlines()
                            off = max(1, int(fargs.get("offset") or 1))
                            lim = min(600, max(1, int(fargs.get("limit") or 250)))
                            chunk = lines[off - 1 : off - 1 + lim]
                            files_read.append(f"{fargs['path']}:{off}-{off + len(chunk) - 1}")
                            header = f"# {fargs['path']} (lines {off}-{off + len(chunk) - 1} of {len(lines)})\n"
                            out = header + "\n".join(f"{off + i}: {ln}" for i, ln in enumerate(chunk))
                            if len(out) > 36000:
                                out = out[:36000] + "\n... [truncated; pass smaller limit/offset]"
                            bytes_read += len(out.encode("utf-8"))
                    except Exception as e:
                        out = f"Error: {e}"
                elif fn == "grep_files":
                    try:
                        pat = fargs["pattern"]
                        rel = fargs.get("path") or "."
                        lim = min(80, max(1, int(fargs.get("max_matches") or 40)))
                        target = td._safe_path(bdir, rel)
                        rx = re.compile(pat, re.I)
                        targets = (
                            [target]
                            if target.is_file()
                            else sorted(
                                x for x in target.rglob("*")
                                if x.is_file() and x.name != "questions.json"
                                and x.suffix.lower() not in (".png", ".jpg", ".jpeg", ".pdf")
                            )
                        )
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
                        bytes_read += len(out.encode("utf-8"))
                    except Exception as e:
                        out = f"Error: {e}"
                elif fn == "read_images" and allow_images:
                    paths = (fargs.get("paths") or [])[:4]
                    loaded = []
                    for rp in paths:
                        try:
                            p = td._safe_path(bdir, rp)
                            if not p.is_file() or p.suffix.lower() != ".png":
                                loaded.append(f"{rp}: not a PNG file")
                                continue
                            raw_bytes = p.read_bytes()
                            b64 = base64.b64encode(raw_bytes).decode("ascii")
                            pending_images.append((rp, b64))
                            files_read.append(rp)
                            bytes_read += len(raw_bytes)
                            images_read += 1
                            loaded.append(f"{rp}: attached below")
                        except Exception as e:
                            loaded.append(f"{rp}: error {e}")
                    out = "\n".join(loaded) if loaded else "No image paths provided."
                elif fn == "submit_answer":
                    submitted = {
                        "id": qid,
                        "answer": str(fargs.get("answer", "")).strip(),
                        "where": str(fargs.get("where", "")).strip(),
                        "confidence": str(fargs.get("confidence", "medium")).strip(),
                    }
                    out = "Answer recorded."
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

            if turn == max_turns - 1:
                messages.append({
                    "role": "user",
                    "content": (
                        "This is your final turn. Stop searching and call `submit_answer` now with your verified "
                        "answer (or \"NOT FOUND\" if the requested fact is absent from the provided files)."
                    ),
                })

        if submitted is None:
            raise RuntimeError(f"{pid}/{cond}/{qid}/{model}: did not submit answer within {max_turns} turns")

        wall_ms = int((time.monotonic() - t0) * 1000)
        tel = {
            "id": qid,
            "category": q.get("category", ""),
            "model": model,
            "reasoning_effort": reasoning_effort,
            "num_turns": turns,
            "wall_ms": wall_ms,
            "total_cost_usd": round(total_cost, 6),
            "input_tokens": total_in,
            "output_tokens": total_out,
            "cache_read_input_tokens": total_cached,
            "uncached_input_tokens": max(0, total_in - total_cached),
            "bytes_read": bytes_read,
            "images_read": images_read,
            "files_read_count": len(files_read),
            "files_read": list(dict.fromkeys(files_read))[:25],
        }
        return submitted, tel


def _carry_all_reviews(pid: str, target_set: str, conds: list[str]):
    """Carry over hand verdicts from ALL existing frozen_heldout* review sets on exact normalized match."""
    qa = papers_root(REPO) / pid / "qa"
    prior = {}
    for sub_dir in sorted(qa.glob("frozen_heldout*")):
        rf = sub_dir / "review.json"
        resf = sub_dir / "results.json"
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


def summarize_telemetry(records: list[dict]) -> dict:
    """Aggregate per-question telemetry records into sums, means, medians, and p90s."""
    if not records:
        return {"n": 0}
    def stats(key: str) -> dict:
        vals = sorted(float(r.get(key) or 0) for r in records)
        n = len(vals)
        p90_idx = min(n - 1, max(0, int(round(0.9 * (n - 1)))))
        return {
            "sum": round(sum(vals), 6),
            "mean": round(statistics.mean(vals), 6),
            "median": round(statistics.median(vals), 6),
            "p90": round(vals[p90_idx], 6),
        }
    return {
        "n": len(records),
        "cost_usd": stats("total_cost_usd"),
        "input_tokens": stats("input_tokens"),
        "uncached_input_tokens": stats("uncached_input_tokens"),
        "output_tokens": stats("output_tokens"),
        "num_turns": stats("num_turns"),
        "wall_ms": stats("wall_ms"),
        "bytes_read": stats("bytes_read"),
        "images_read": stats("images_read"),
    }


def _assemble_and_grade(pid: str, set_name: str, conds: list[str]) -> str:
    dst = papers_root(REPO) / pid / "qa" / set_name
    qs = json.loads((dst / "questions.json").read_text())
    qids = [q["id"] for q in qs]
    tel_file = dst / "telemetry.json"
    tel_all = json.loads(tel_file.read_text()) if tel_file.exists() else {}
    ready_conds = []

    for cond in conds:
        pq_dir = dst / "per_question" / cond
        if not pq_dir.is_dir():
            continue
        ans_list, tel_list = [], []
        complete = True
        for qid in qids:
            qf = pq_dir / f"{qid}.json"
            if not qf.exists():
                complete = False
                break
            data = json.loads(qf.read_text())
            ans_list.append(data["answer"])
            tel_list.append(data["telemetry"])
        if complete:
            (dst / "answers").mkdir(parents=True, exist_ok=True)
            (dst / "answers" / f"{cond}.json").write_text(json.dumps(ans_list, indent=1, ensure_ascii=False) + "\n")
            tel_all[cond] = {
                "summary": summarize_telemetry(tel_list),
                "per_question": tel_list,
            }
            ready_conds.append(cond)

    if tel_all:
        tel_file.write_text(json.dumps(tel_all, indent=2, ensure_ascii=False) + "\n")

    all_saved = sorted(p.stem for p in (dst / "answers").glob("*.json")) if (dst / "answers").is_dir() else []
    if not all_saved:
        return "No completed conditions to grade."
    _carry_all_reviews(pid, set_name, all_saved)
    return tb._grade(pid, set_name, all_saved)


def cmd_run(args):
    papers = args.papers or HELDOUT4
    conds = args.conds or ["full", "slim", "multimodal"]
    set_name = f"single_query_{args.tag}"

    tasks = []
    for pid in papers:
        src_q = papers_root(REPO) / pid / "qa/frozen_heldout/questions.json"
        dst = papers_root(REPO) / pid / "qa" / set_name
        dst.mkdir(parents=True, exist_ok=True)
        if not (dst / "questions.json").exists():
            shutil.copy2(src_q, dst / "questions.json")
        qs = json.loads((dst / "questions.json").read_text())
        if args.limit_per_paper:
            qs = qs[: args.limit_per_paper]
        for cond in conds:
            pq_dir = dst / "per_question" / cond
            pq_dir.mkdir(parents=True, exist_ok=True)
            for q in qs:
                qf = pq_dir / f"{q['id']}.json"
                if qf.exists() and not args.force:
                    continue
                tasks.append((pid, cond, q, qf))

    lock = threading.Lock()
    spent = [0.0]
    budget_hit = [False]
    done = [0]
    failures = []
    total_tasks = len(tasks)
    print(
        f"Running {total_tasks} single-query sessions ({args.model}, effort={args.effort}, "
        f"set={set_name}, workers={args.workers}, budget=${args.budget_usd:.2f})...",
        flush=True,
    )

    def _run_one(pid: str, cond: str, q: dict, qf: pathlib.Path):
        with lock:
            if budget_hit[0]:
                return "budget_skipped", None
        ans, tel = answer_single_question(
            pid, cond, q, args.model, reasoning_effort=args.effort, max_turns=args.max_turns
        )
        qf.write_text(json.dumps({"answer": ans, "telemetry": tel}, indent=1, ensure_ascii=False) + "\n")
        with lock:
            spent[0] += float(tel.get("total_cost_usd") or 0.0)
            done[0] += 1
            if args.budget_usd > 0 and spent[0] >= args.budget_usd:
                budget_hit[0] = True
            if done[0] % 15 == 0 or done[0] == total_tasks:
                print(
                    f"  progress {done[0]}/{total_tasks} | spent=${spent[0]:.3f} | "
                    f"last={pid}/{cond}/{q['id']} turns={tel['num_turns']} in={tel['input_tokens']} cost=${tel['total_cost_usd']:.4f}",
                    flush=True,
                )
        return "ok", tel

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(_run_one, *t): t for t in tasks}
        for fut in concurrent.futures.as_completed(futs):
            pid, cond, q, _ = futs[fut]
            try:
                status, _ = fut.result()
                if status == "budget_skipped":
                    failures.append(f"{pid}/{cond}/{q['id']}(budget)")
            except Exception as exc:
                failures.append(f"{pid}/{cond}/{q['id']}")
                print(f"FAIL {pid}/{cond}/{q['id']}: {exc}", file=sys.stderr, flush=True)

    print(f"Finished loop: completed={done[0]}/{total_tasks}, spent=${spent[0]:.3f}, failures={len(failures)}", flush=True)

    for pid in papers:
        out = _assemble_and_grade(pid, set_name, conds)
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}/{set_name}: " + " | ".join(summary), flush=True)

    if budget_hit[0]:
        raise RuntimeError(f"Budget cap ${args.budget_usd:.2f} reached at ${spent[0]:.3f}; {len(failures)} tasks remaining")
    if failures:
        raise RuntimeError(f"Incomplete single-query eval; {len(failures)} failed: {', '.join(failures[:12])}")


CAT_ORDER = ["chart", "diagram", "equation", "table", "multihop", "caption", "not_found"]
CAT_SHORT = {
    "chart": "Chart", "diagram": "Diag.", "equation": "Eq.",
    "table": "Table", "multihop": "M-hop", "caption": "Capt.", "not_found": "Unans.",
}


def build_report(tags: list[str], papers: list[str] | None = None) -> str:
    papers = papers or HELDOUT4
    lines = [
        "# Track E: Single-query RAG / token-cost evaluation",
        "",
        "Each question in the 4-paper, 120-question frozen held-out benchmark is answered in its own "
        "fresh, isolated OpenRouter tool-calling session (zero cross-question history or context amortization).",
        "",
        "## Efficiency & accuracy summary",
        "",
        "| Tag / Model | Condition | Correct | Mean in tok | Median in tok | Mean cost/q | Total cost | Mean turns | Mean wall | Images/q |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    cat_rows = []
    paper_rows = []
    for tag in tags:
        set_name = f"single_query_{tag}"
        cond_set = set()
        for pid in papers:
            tf = papers_root(REPO) / pid / "qa" / set_name / "telemetry.json"
            if tf.exists():
                cond_set.update(json.loads(tf.read_text()).keys())
        ordered_conds = [c for c in ("full", "slim", "multimodal", "det_only", "baseline") if c in cond_set]
        for cond in ordered_conds:
            correct = 0
            total = 0
            unresolved = 0
            cat_ok = {c: 0 for c in CAT_ORDER}
            cat_tot = {c: 0 for c in CAT_ORDER}
            recs = []
            model_name = tag
            for pid in papers:
                base = papers_root(REPO) / pid / "qa" / set_name
                rf = base / "results.json"
                tf = base / "telemetry.json"
                qmap = {}
                if (base / "questions.json").exists():
                    qmap = {q["id"]: q.get("category", "") for q in json.loads((base / "questions.json").read_text())}
                if rf.exists():
                    rlist = json.loads(rf.read_text()).get(cond) or []
                    for r in rlist:
                        total += 1
                        cat = qmap.get(r.get("id", ""), r.get("category", ""))
                        if cat in cat_tot:
                            cat_tot[cat] += 1
                        if r.get("verdict") == "correct":
                            correct += 1
                            if cat in cat_ok:
                                cat_ok[cat] += 1
                        elif r.get("verdict") == "review":
                            unresolved += 1
                if tf.exists():
                    tcond = json.loads(tf.read_text()).get(cond) or {}
                    pqs = tcond.get("per_question") or []
                    recs.extend(pqs)
                    if pqs and pqs[0].get("model"):
                        model_name = f"{tag} (`{pqs[0]['model']}`)"
                    if pqs:
                        p_agg = summarize_telemetry(pqs)
                        paper_rows.append(
                            f"| {model_name} | {pid} | {cond} | {p_agg['input_tokens']['mean']:,.0f} | "
                            f"${p_agg['cost_usd']['mean']:.5f} | {p_agg['num_turns']['mean']:.2f} | "
                            f"{p_agg['images_read']['mean']:.2f} |"
                        )
            agg = summarize_telemetry(recs)
            if agg["n"] == 0:
                continue
            pct = (100.0 * correct / total) if total else 0.0
            unres_s = f" ({unresolved} rev)" if unresolved else ""
            lines.append(
                f"| {model_name} | {cond} | **{correct}/{total} ({pct:.1f}%)**{unres_s} | "
                f"{agg['input_tokens']['mean']:,.0f} | {agg['input_tokens']['median']:,.0f} | "
                f"${agg['cost_usd']['mean']:.5f} | ${agg['cost_usd']['sum']:.3f} | "
                f"{agg['num_turns']['mean']:.2f} | {agg['wall_ms']['mean'] / 1000:.1f}s | "
                f"{agg['images_read']['mean']:.2f} |"
            )
            cat_cells = " | ".join(f"{cat_ok[c]}/{cat_tot[c]}" if cat_tot[c] else "-" for c in CAT_ORDER)
            cat_rows.append(f"| {model_name} | {cond} | {cat_cells} | **{correct}/{total} ({pct:.1f}%)** |")

    if cat_rows:
        hdr = " | ".join(CAT_SHORT[c] for c in CAT_ORDER)
        lines += [
            "",
            "## Category accuracy breakdown",
            "",
            f"| Tag / Model | Condition | {hdr} | Total |",
            "|---|---|" + "---:|" * (len(CAT_ORDER) + 1),
            *cat_rows,
        ]
    if paper_rows:
        lines += [
            "",
            "## Per-paper single-query efficiency",
            "",
            "| Tag / Model | Paper | Condition | Mean in tok | Mean cost/q | Mean turns | Images/q |",
            "|---|---|---|---:|---:|---:|---:|",
            *paper_rows,
        ]
    return "\n".join(lines) + "\n"


def cmd_regrade(args):
    papers = args.papers or HELDOUT4
    set_name = f"single_query_{args.tag}"
    for pid in papers:
        dst = papers_root(REPO) / pid / "qa" / set_name
        conds = sorted(p.name for p in (dst / "per_question").iterdir() if p.is_dir()) if (dst / "per_question").is_dir() else []
        out = _assemble_and_grade(pid, set_name, conds)
        summary = [l for l in out.splitlines() if l.startswith("| **all**") or l.startswith("Unresolved")]
        print(f"GRADE {pid}/{set_name}: " + " | ".join(summary), flush=True)


def cmd_report(args):
    md = build_report(args.tags, args.papers)
    print(md)
    if args.out:
        pathlib.Path(args.out).write_text(md)


def main():
    ap = argparse.ArgumentParser(description="Single-query RAG / token-cost evaluation runner")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run fresh single-query OpenRouter sessions")
    p_run.add_argument("--model", required=True, help="OpenRouter model id (e.g. anthropic/claude-haiku-5.5)")
    p_run.add_argument("--tag", required=True, help="Short tag for qa/single_query_<tag>/")
    p_run.add_argument("--effort", default="low", help="Reasoning effort (none|low|medium|high; default: low)")
    p_run.add_argument("--papers", nargs="+", default=None)
    p_run.add_argument("--conds", nargs="+", default=["full", "slim", "multimodal"])
    p_run.add_argument("--workers", type=int, default=8)
    p_run.add_argument("--max-turns", type=int, default=SINGLE_TOOL_MAX_TURNS)
    p_run.add_argument("--budget-usd", type=float, default=8.0, help="Hard USD spending cap for this invocation")
    p_run.add_argument("--limit-per-paper", type=int, default=0, help="Optional cap on questions per paper for smoke tests")
    p_run.add_argument("--force", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_re = sub.add_parser("regrade", help="Re-assemble and re-grade completed single-query runs")
    p_re.add_argument("--tag", required=True)
    p_re.add_argument("--papers", nargs="+", default=None)
    p_re.set_defaults(func=cmd_regrade)

    p_rep = sub.add_parser("report", help="Print aggregated Track E Markdown report")
    p_rep.add_argument("--tags", nargs="+", required=True)
    p_rep.add_argument("--papers", nargs="+", default=None)
    p_rep.add_argument("--out", default=None)
    p_rep.set_defaults(func=cmd_report)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
