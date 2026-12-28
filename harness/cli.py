#!/usr/bin/env python3
"""Turnkey CLI for paper-extract: ingest, decompose, validate, inspect worklists, and read verified bundles.

Subcommands:
  paper-extract run <arxiv_id | url | local.pdf> [--out DIR] [--dir DIR] [--route auto|pdf] [--json]
  paper-extract worklist <paper_dir> [--json]
  paper-extract decompose <arxiv_id | url | local.pdf> [--out DIR] [--dir DIR] [--route auto|pdf]
                          [--max-rounds 3] [--agent-cmd CMD] [--model MODEL] [--skip-agent]
                          [--audit] [--audit-focus figures,tables,claims] [--audit-agent NAME] [--audit-model MODEL] [--json]
  paper-extract read <paper_dir> [--status | --index | --slim | --part ID | --section QUERY |
                                  --figure ID | --table ID | --equation ID | --search PATTERN] [--json]
  paper-extract extract <paper_dir> [...] (--schema FILE | --cols "Name:Desc") [--out-dir DIR]
                        [--model MODEL] [--bundle slim|full] [--strict] [--json]
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

HARNESS = pathlib.Path(__file__).resolve().parent
REPO = HARNESS.parent
try:
    import pymupdf as _pymupdf  # noqa: F401
    PY = sys.executable
except ImportError:
    PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable

sys.path.insert(0, str(HARNESS))
import build_tex as build_mod  # noqa: E402
import corpus as corpus_mod  # noqa: E402
import fetch as fetch_mod  # noqa: E402
import guard  # noqa: E402
import judge  # noqa: E402
import plain_words  # noqa: E402
import safetext  # noqa: E402
from figsource import PGFPLOTS_INTRO, PGFPLOTS_SOURCE, chart_stem, pgfplots_note, pgfplots_warning  # noqa: E402

DEFAULT_PAPERS = corpus_mod.default_output_root(REPO)
NO_FAILURE = ("PASS", "SCAN")      # SCAN: every check passed, but against OCR text rather than the printed page


def _parse_report(P):
    """Parse key metrics, failures, warnings, and missing agent files from out/validation_report.md."""
    rep_path = P / "out/validation_report.md"
    if not rep_path.exists():
        return {
            "verdict": "MISSING",
            "accounted": None,
            "exact": None,
            "pdf_words": None,
            "failures": ["validation_report.md missing"],
            "warnings": [],
            "missing_agent_files": [],
        }
    txt = rep_path.read_text()
    m_v = re.search(r"\*\*Verdict:\s*(\w+)\*\*", txt)
    m_acc = re.search(r"Accounted for:\s*\*\*([\d.]+)%\*\*", txt)
    m_ex = re.search(r"Exact 8-gram coverage[^*]*\*\*([\d.]+)%\*\*", txt)
    m_w = re.search(r"PDF words:\s*(\d+)", txt)

    failures, counts = [], {}
    m_vfail = re.search(r"\*\*Verdict:\s*FAIL\*\*\s*\(failures?:\s*([^)]+)\)", txt)
    if m_vfail:
        failures = [f.strip() for f in m_vfail.group(1).split(",") if f.strip()]
        # Both the regular report and a short stop report can be the retained result.
        if m := re.search(rf"(?m)^- (?:{re.escape(plain_words.PANDOC_COUNT)}|Findings in the finished files): (\d+)(?: FAIL| OK)?$", txt):
            counts["markdown_findings"] = int(m[1])
        if m := re.search(r"(?m)^- Findings in the PDF comparison: (\d+)$", txt):
            counts["pdf_comparison_markdown_findings"] = int(m[1])
    else:
        m_fail = re.search(r"failures:\s*(\[.*?\])", txt)
        if m_fail:
            try:
                failures = json.loads(m_fail.group(1).replace("'", '"'))
            except Exception:
                failures = [m_fail.group(1)]

    warnings = []
    in_warn = False
    seen_warn_item = False
    for line in txt.splitlines():
        if line.startswith("## ") or line.startswith("### "):
            in_warn = "warning" in line.lower()
            seen_warn_item = False
            continue
        if line.startswith("**Warnings**"):
            in_warn = True
            seen_warn_item = False
            continue
        if in_warn:
            if line.startswith("- "):
                warnings.append(line[2:].strip())
                seen_warn_item = True
                continue
            if line.strip() == "":
                if seen_warn_item:
                    in_warn = False
                continue
            in_warn = False
        if line.startswith("- Warning:") or line.startswith("> **Warning"):
            warnings.append(line.strip())

    missing_agent = _find_missing_agent_files(P)
    return {
        "verdict": m_v.group(1) if m_v else "UNKNOWN",
        "accounted": float(m_acc.group(1)) if m_acc else None,
        "exact": float(m_ex.group(1)) if m_ex else None,
        "pdf_words": int(m_w.group(1)) if m_w else None,
        "failures": failures,
        **counts,
        "warnings": warnings,
        "missing_agent_files": missing_agent,
    }


def _find_missing_agent_files(P):
    """Determine which agent/ files are still missing for a paper based on work/manifest.json."""
    man_path = P / "work/manifest.json"
    if not man_path.exists():
        return []
    try:
        man = json.loads(man_path.read_text())
    except ValueError:              # a stage that stopped can leave half a file; the report says so
        return []
    A = P / "agent"
    missing = []
    if not (A / "header.md").exists():
        missing.append("agent/header.md")
    if not (A / "overview.md").exists():
        missing.append("agent/overview.md")
    for f in man.get("figures", []):
        fid = f.get("id") or f"fig{f.get('number')}"
        # Skip uncaptioned/unrendered layout artifacts (e.g. publisher logo on page 1)
        if f.get("number") is None and not f.get("caption") and not (P / "out/figures" / f"{fid}.png").exists():
            continue
        if not (A / "figures" / f"{fid}.md").exists():
            missing.append(f"agent/figures/{fid}.md")
    # PDF-route equations whose proposal did not match (or had unmapped glyphs) benefit from agent/equations/<id>.md
    is_pdf = man.get("route") == "pdf" or (P / "raw/no_tex_source").exists()
    for e in man.get("equations", []):
        eid = e["id"]
        if is_pdf:
            st = (e.get("proposal_check") or {}).get("status")
            if st in ("mismatch", "unverifiable", None) and not (A / "equations" / f"{eid}.md").exists():
                missing.append(f"agent/equations/{eid}.md")
        else:
            if not (A / "equations" / f"{eid}.md").exists():
                missing.append(f"agent/equations/{eid}.md")
    for t in man.get("tables", []):
        if t.get("needs_agent") and not (A / "tables" / f"{t['id']}.md").exists():
            missing.append(f"agent/tables/{t['id']}.md")
    if man.get("scan") and not (A / "ocr_fixes.json").exists():
        missing.append("agent/ocr_fixes.json")
    if (P / "work/glyphs/unmapped.json").exists():
        ug = json.loads((P / "work/glyphs/unmapped.json").read_text()).get("glyphs", [])
        unlabelled = [g for g in ug if not g.get("label")]
        if unlabelled and not (A / "glyphs.json").exists():
            missing.append("agent/glyphs.json")
    return missing


def _run_stage(cmd, cwd, env, quiet=False):
    """(exit code, what the stage printed). Its messages are shown as they come and kept, so that a crash can be reported."""
    if quiet:
        cp = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace")
        if cp.returncode != 0:
            sys.stderr.write(safetext.clean((cp.stdout or "") + (cp.stderr or "")))
            return cp.returncode, (cp.stdout or "") + (cp.stderr or "")
        return 0, (cp.stdout or "")
    sys.stdout.flush()
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stderr=subprocess.PIPE, text=True, errors="replace")
    kept = []
    for line in p.stderr:
        sys.stderr.write(safetext.clean(line))          # an error can quote the paper, also the characters that steer a terminal
        kept = (kept + [line])[-400:]
    return p.wait(), "".join(kept)


# a stage that adds the values of the charts: without it the text is still complete, so the run goes on and fails at the end
CHART_STAGES = ("4 chart points", "4b raster charts", "4c chart readings", "5b chart values")


_stage_error, _stopped_report = guard.stage_error, guard.stopped_report


ENOUGH_TEXT = 98.0          # below this share of the printed words, a conversion from the LaTeX is compared with one from the PDF
LATEX_LOST_TEXT = "LaTeX route"


def _chart_files(P):
    """What was measured in charts and read in them, some of it by models that cost money. These files outlive a conversion."""
    return [f.relative_to(P) for pat in ("work/charts/*_raster.*", "work/charts/*_reading.*", "work/reading/**/*") for f in P.glob(pat) if f.is_file()]


def _put_back(P):
    """The LaTeX result that a run laid aside while it read the PDF, when that run was killed: back to its place, or later runs would skip the comparison and work without its chart
    readings. Not while the other run is still going."""
    aside = P / ".latex_route"
    if not aside.is_dir() or aside.is_symlink():
        return
    try:
        os.kill(int((aside / "run").read_text()), 0)
        return
    except PermissionError:          # it runs, for somebody else
        return
    except (OSError, ValueError):          # no such process, or no number: an older version wrote none
        pass
    for d in ("out", "work"):
        if (aside / d).is_dir():
            shutil.rmtree(P / d, ignore_errors=True)
            (aside / d).rename(P / d)
    (aside / "run").unlink(missing_ok=True)
    aside.rmdir()


def _markdown_stop(report):
    if report["verdict"] == "FAIL":
        return next((f for f in report["failures"] if isinstance(f, str) and f.startswith(judge.INCOMPLETE)), None)


def _retained_failures(path, before):
    """Read only the fixed file and kind prefixes below the completed check's total, never the quoted text."""
    total = before.get("markdown_findings")
    if not total:
        return before["failures"]
    kinds = []
    with path.open() as lines:
        if f"- {plain_words.PANDOC_COUNT}: {total} FAIL\n" in lines:
            for _ in range(total):
                row = re.match(r"  - (paper(?:\.slim)?\.md|source_comments\.md): (HTML|a link|a picture|a character that nobody sees): `", next(lines, ""))
                if not row:
                    break
                kinds.append(row.groups())
    return plain_words.markdown_names(before["failures"], kinds, total)


def _pdf_is_better(P, stages, env, before, quiet, kept=()):
    """Convert the PDF's own text too, and keep that result when it passes or loses less than half as many words; else put the first one back. `kept`: the
    chart files that were there before this run; they stay in either case."""
    aside, parts = P / ".latex_route", ("out", "work")
    if aside.exists():
        return False
    aside.mkdir()
    (aside / "run").write_text(str(os.getpid()))
    for d in parts:
        (P / d).rename(aside / d)
    (P / "work").mkdir()
    for rel in kept:
        if (aside / rel).is_file():
            (P / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(aside / rel, P / rel)
    (P / "work/tex_fallback.json").write_text(json.dumps({"stage": LATEX_LOST_TEXT, "error": f"the LaTeX gave only {before['accounted']}% of the words that the PDF prints"}, indent=1))
    better = False
    try:
        for label, cmd in stages:
            if not quiet:
                print(f"== {label}")
            rc, _ = _run_stage(cmd, HARNESS, env, quiet=quiet)
            if rc and label not in CHART_STAGES and label != "6 validate":
                break
        after = _parse_report(P)
        better = after["verdict"] in NO_FAILURE or after["accounted"] is not None and 100 - after["accounted"] < (100 - before["accounted"]) / 2
        if not better and (reason := _markdown_stop(after)):
            # Restoring the LaTeX output must not hide a stop during the comparison.
            other = [f"PDF comparison - {f}" for f in after["failures"] if f != reason]
            reason += " during the PDF comparison"
            report = aside / "out/validation_report.md"
            retained = _retained_failures(report, before)
            report.write_text(plain_words.markdown_failure(
                [*retained, *other, reason], reason, before["pdf_words"], before["exact"], before["accounted"],
                findings=before.get("markdown_findings"), comparison_findings=after.get("markdown_findings")))
    finally:
        for d in parts:
            if better:
                shutil.rmtree(aside / d)
            else:
                shutil.rmtree(P / d, ignore_errors=True)
                (aside / d).rename(P / d)
        (aside / "run").unlink(missing_ok=True)
        aside.rmdir()
    return better


def run_pipeline(spec, out_root=None, paper_dir=None, route="auto", ocr="auto", quiet=False, *, prints_summary=False):
    """Run all deterministic stages for <spec> (arXiv ID, URL, local PDF, or existing paper dir)."""
    spec_path = pathlib.Path(spec).expanduser()
    if paper_dir:
        P = pathlib.Path(paper_dir).expanduser().resolve()
    elif spec_path.is_dir() and (spec_path / "raw/paper.pdf").exists():
        P = spec_path.resolve()
    else:
        info = fetch_mod.resolve_input(spec)
        root = pathlib.Path(out_root).expanduser().resolve() if out_root else DEFAULT_PAPERS
        root.mkdir(parents=True, exist_ok=True)
        P = fetch_mod.resolve_paper_dir(info, root)

    env = dict(os.environ)
    # Tesseract's threads get in each other's way on small images: one thread reads the same words up to ten times faster
    env.setdefault("OMP_THREAD_LIMIT", "1")
    if route == "pdf":
        env["PAPER_ROUTE"] = "pdf"
    elif route == "tex":
        env["PAPER_ROUTE"] = "tex"

    # Stage 1: fetch (skip if caller passed an already-populated paper_dir)
    if not (spec_path.is_dir() and (spec_path / "raw/paper.pdf").exists()):
        src_arg = str(spec_path.resolve()) if spec_path.is_file() else str(spec)
        if not quiet:
            print("== 1 fetch")
        rc, out = _run_stage([PY, str(HARNESS / "fetch.py"), src_arg, str(P)], HARNESS, env, quiet=quiet)
        if rc != 0:
            raise SystemExit(f"Could not get the paper: {_stage_error(rc, out)[0]}\nCheck the id or address and your internet connection, or download the PDF "
                             "in a browser and give its path instead.")

    _put_back(P)
    ocr_cmd = [PY, str(HARNESS / "ocr_pdf.py"), str(P)] + (["--force"] if ocr == "force" else [])
    pdf_stages = ([] if ocr == "off" else [("1c OCR check", ocr_cmd)]) + [
        ("2 PDF route", [PY, str(HARNESS / "assemble_pdf.py"), str(P)]),
        ("4 chart points", [PY, str(HARNESS / "chart_points.py"), "--paper", str(P)]),
        ("4b raster charts", [PY, str(HARNESS / "raster_chart.py"), "--paper", str(P)]),
        ("4c chart readings", [PY, str(HARNESS / "crop_read.py"), "--paper", str(P)]),
        ("5b chart values", [PY, str(HARNESS / "chart_values.py"), str(P)]),
        ("6 validate", [PY, str(HARNESS / "validate.py"), str(P)]),
    ]
    tex_stages = [
        ("1b build TeX", [PY, str(HARNESS / "build_tex.py"), str(P)]),
        ("2 prepare TeX", [PY, str(HARNESS / "prepare_tex.py"), str(P)]),
        ("3 tables", [PY, str(HARNESS / "latex_tables.py"), str(P)]),
        ("4 chart points", [PY, str(HARNESS / "chart_points.py"), "--paper", str(P)]),
        ("4b raster charts", [PY, str(HARNESS / "raster_chart.py"), "--paper", str(P)]),
        ("4c chart readings", [PY, str(HARNESS / "crop_read.py"), "--paper", str(P)]),
        ("5 assemble", [PY, str(HARNESS / "assemble.py"), str(P)]),
        ("5b chart values", [PY, str(HARNESS / "chart_values.py"), str(P)]),
        ("6 validate", [PY, str(HARNESS / "validate.py"), str(P)]),
    ]

    fb_file, err_file = P / "work/tex_fallback.json", P / "work/stage_errors.json"
    agent_files = any(f.is_file() for f in (P / "agent").rglob("*")) if (P / "agent").is_dir() else False
    # agent files written for the PDF's text do not fit the LaTeX: the choice of the run before them stays
    chosen = route == "auto" and agent_files and fb_file.exists() and json.loads(fb_file.read_text()).get("stage") == LATEX_LOST_TEXT
    use_pdf_route = (not (P / "raw/src").exists()) or (env.get("PAPER_ROUTE") == "pdf") or chosen
    if not use_pdf_route:
        fb_file.unlink(missing_ok=True)
    err_file.unlink(missing_ok=True)
    fallback_from_tex, val_rc, chart_errors, stopped = False, 0, [], None
    had_paper = (P / "out/paper.md").exists()
    old_charts = set((P / "work/charts").glob("*_raster.*"))
    kept_charts = _chart_files(P)
    todo = list(pdf_stages if use_pdf_route else tex_stages)
    while todo:
        label, cmd = todo.pop(0)
        if not quiet:
            print(f"== {label}")
        stage_env = {**env, plain_words.RUN_SUMMARY: "1"} if prints_summary and label == "6 validate" else env
        rc, out_v = _run_stage(cmd, HARNESS, stage_env, quiet=quiet)
        if rc == 0 or label == "6 validate" and (P / "out/validation_report.md").exists():
            val_rc, stopped = rc, label if rc == guard.STOPPED else None
            continue
        if label in CHART_STAGES:
            chart_errors.append({"stage": label, "error": _stage_error(rc, out_v)[0]})
            err_file.parent.mkdir(parents=True, exist_ok=True)
            err_file.write_text(json.dumps(chart_errors, indent=1, ensure_ascii=False))
            print(f"WARNING: stage {label!r} stopped with an error; the run goes on without what it measures", file=sys.stderr)
            continue
        if not use_pdf_route and route == "auto" and label != "6 validate":
            fallback_from_tex = use_pdf_route = True
            fb_file.parent.mkdir(parents=True, exist_ok=True)
            log = {"log": "build/l1.log"} if label == "1b build TeX" else {}
            error = _stage_error(rc, out_v)[0] if out_v.strip() else ""
            if label == "1b build TeX" and (P / "build/error.txt").exists():
                error = (P / "build/error.txt").read_text().strip()[:500]
            fb_file.write_text(json.dumps({"stage": label, "exit_code": rc, **log, **({"error": error} if error else {})}, indent=1))
            if not quiet:
                print(f"WARNING: TeX stage {label!r} failed (exit {rc}); falling back automatically to the PDF route")
            # what this run measured in the LaTeX's own figures; the PDF route names its figures differently
            for f in set((P / "work/charts").glob("*_raster.*")) - old_charts:
                f.unlink()
            chart_errors = []
            err_file.unlink(missing_ok=True)
            todo = list(pdf_stages)
            continue
        _stopped_report(P, label, rc, out_v, "pdf" if use_pdf_route else "tex", had_paper)
        val_rc, stopped = rc, label
        break

    rep = _parse_report(P)
    if _markdown_stop(rep):          # the child may have been interrupted after writing the report
        val_rc, stopped = guard.STOPPED, "6 validate"
    elif route == "auto" and not use_pdf_route and not stopped and not agent_files and rep["verdict"] == "FAIL" and rep["accounted"] is not None and rep["accounted"] < ENOUGH_TEXT:
        if not quiet:
            print(f"== The LaTeX gave only {rep['accounted']}% of the printed words; trying the PDF")
        if _pdf_is_better(P, pdf_stages, env, rep, quiet, kept_charts):
            use_pdf_route = fallback_from_tex = True
        rep = _parse_report(P)
        if _markdown_stop(rep):
            val_rc, stopped = guard.STOPPED, "6 validate"
        elif fallback_from_tex:
            val_rc = 0 if rep["verdict"] in NO_FAILURE else 1
    idx_path = P / "out/index.json"
    tokens = {}
    try:
        if idx_path.exists():
            idx = json.loads(idx_path.read_text())
            tokens = {k: v.get("tokens") for k, v in idx.get("files", {}).items()}
    except (OSError, ValueError, AttributeError):
        if not _markdown_stop(rep):          # a broken index must not hide an already saved stop
            raise
    summary = {
        "paper_dir": str(P),
        "route": "pdf" if use_pdf_route else "tex",
        "fallback_from_tex": fallback_from_tex,
        "exit_code": val_rc,
        "stopped_in": stopped,
        "in_plain_words": plain_words.from_report(rep_file.read_text()) if (rep_file := P / "out/validation_report.md").exists() else "",
        **rep,
        "tokens": tokens,
        "bundle": {
            "paper_slim": str(P / "out/paper.slim.md"),
            "paper_full": str(P / "out/paper.md"),
            "index": str(P / "out/index.json"),
            "validation_report": str(P / "out/validation_report.md"),
        },
    }
    return summary


def build_worklist(P):
    """Build a structured worklist describing every missing agent/ file and validation issue."""
    P = pathlib.Path(P).resolve()
    rep = _parse_report(P)
    man = json.loads((P / "work/manifest.json").read_text()) if (P / "work/manifest.json").exists() else {}
    A = P / "agent"
    items = []

    if not (A / "header.md").exists():
        ev_h = [str(p) for p in (P / "raw/metadata.json", P / "out/paper.md") if p.exists()]
        items.append({
            "target": "agent/header.md",
            "kind": "header",
            "evidence": ev_h,
            "instructions": (
                "Write the canonical title-block header (title, authors, affiliations, contact emails as printed, "
                "arXiv/venue metadata, code URL, and license) matching the title page."
            ),
        })

    if not (A / "overview.md").exists():
        items.append({
            "target": "agent/overview.md",
            "kind": "overview",
            "evidence": [str(P / "out/paper.md"), str(P / "out/index.json")],
            "instructions": (
                "Write a concise reading guide: paper map, 1-paragraph summary, key numbers table with exact "
                "locations, notation/abbreviations, and any internal inconsistencies."
            ),
        })

    if man.get("tables") and not (A / "claims.json").exists():
        tbl_ev = [str(p) for p in sorted((P / "out/tables").glob("*.csv"))[:8]]
        items.append({
            "target": "agent/claims.json",
            "kind": "claims",
            "evidence": [str(P / "out/paper.md")] + tbl_ev,
            "instructions": (
                "Write a JSON array of arithmetic claim checks against live CSV cells. Required object schema: "
                "`{\"claim\": \"short description\", \"where\": \"Sec. X / Table 1\", \"stated\": 24, "
                "\"expr\": \"len(col('table01', 2))\", \"op\": \"==\", \"tol\": 0.01}` "
                "(optional `\"expect\": \"mismatch\"` for known paper arithmetic errors; `stated`/`expr` may also be paired lists). "
                "Helpers: `cell('table01', row, col)` and `col('table01', col)` use 1-based data row/col indices or row-label/header substrings "
                "(`col()` returns all parsed numeric floats in that column); safe functions: `abs, min, max, round, sum, sqrt, log, log10, log2, exp, len`."
            ),
        })

    for f in man.get("figures", []):
        fid = f.get("id") or f"fig{f.get('number')}"
        target = f"agent/figures/{fid}.md"
        if (A / "figures" / f"{fid}.md").exists():
            continue
        ev = []
        for s in (f.get("sources") or [f.get("source_file")]):
            if s:
                cj = P / "work/charts" / f"{chart_stem(s)}.json"
                if cj.exists():
                    ev.append(str(cj))
        for cand in [
            P / f"out/charts/{fid}.csv",
            P / f"work/charts/{fid}.json",
            P / f"work/charts/{fid}_raster.json",
            P / f"work/charts/{fid}_reading.json",
            P / f"work/figures_hires/{fid}.png",
            P / f"out/figures/{fid}.png",
        ]:
            if cand.exists() and str(cand) not in ev:
                ev.append(str(cand))
        items.append({
            "target": target,
            "kind": "figure",
            "figure_id": fid,
            "number": f.get("number"),
            "caption": (f.get("caption") or "")[:300],
            "evidence": ev,
            "instructions": (
                "Transcribe every printed label verbatim, describe axes/panels/series, and report calibrated values "
                "from out/charts/<id>.csv (every value measured in the figure and how it was obtained; never eyeball what is there). For raster "
                "or outlined-text figures with no text layer, explicitly note that labels were 'read off the image'."
            ),
        })

    is_pdf = man.get("route") == "pdf" or (P / "raw/no_tex_source").exists()
    for e in man.get("equations", []):
        eid = e["id"]
        target = f"agent/equations/{eid}.md"
        if (A / "equations" / f"{eid}.md").exists():
            continue
        st = (e.get("proposal_check") or {}).get("status")
        if is_pdf and st not in ("mismatch", "unverifiable", None):
            continue
        ev = [str(P / "out/equations.json")]
        crop = P / f"out/equations/{eid}.png"
        if crop.exists():
            ev.append(str(crop))
        items.append({
            "target": target,
            "kind": "equation",
            "equation_id": eid,
            "number": e.get("number"),
            "status": st,
            "evidence": ev,
            "instructions": (
                (
                    f"Start with exact heading `**Eq. ({e['number']}): <short title>**`"
                    if e.get("number")
                    else f"Start with exact heading `**Unnumbered equation ({eid}): <short title>**`"
                )
                + " (NEVER `#`/`##` headings), followed by a ```` ```text ```` fenced Unicode equation block "
                + ("(read from the crop, because this paper is a scan and `out/equations.json` holds OCR text" + (f"; end the equation line with `  ({e['number']})`)" if e.get("number") else ")") if man.get("scan") else
                   f"(keeping every printed symbol from `out/equations.json` AND ending the equation line with `  ({e['number']})`)" if e.get("number") else "(keeping every printed symbol from `out/equations.json` with NO `(N)` tag)")
                + ", then `*Explanation added during extraction (not paper text):*` with bullets defining each symbol."
            ),
        })

    scan = bool(man.get("scan"))
    for t in man.get("tables", []):
        tid = t["id"]
        if not t.get("needs_agent") or (A / "tables" / f"{tid}.md").exists():
            continue
        items.append({
            "target": f"agent/tables/{tid}.md",
            "kind": "table",
            "table_id": tid,
            "number": t.get("number"),
            "caption": (t.get("caption") or "")[:300],
            "evidence": [str(p) for p in sorted((P / "work/tables_hires").glob(f"{tid}.png")) + sorted((P / "work/tables_hires").glob(f"{tid}_*.png"))],
            "instructions": (
                "Read the table from the image and write it as exactly one Markdown pipe table (header row, separator, one row per "
                "printed row, a blank cell where the page is blank). A title printed with the table goes above it and printed notes below it, "
                "as plain text; mark anything you add as `*Explanation added during extraction (not paper text):* ...`. "
                + ("The OCR text is unreliable here: copy every digit, sign and unit from the image, not from `out/paper.md`."
                   if scan else
                   "Use only words and numbers the PDF prints there: `validate.py` fails on any other word, or on a missing one.")
            ),
        })

    if scan and not (A / "ocr_fixes.json").exists():
        items.append({
            "target": "agent/ocr_fixes.json",
            "kind": "ocr_fixes",
            "evidence": [str(p) for p in sorted((P / "work/scan_pages").glob("*.png"), key=lambda f: (len(f.name), f.name))]
                        + [str(P / "out/paper.md"), str(P / "work/layout_items.json")],
            "instructions": (
                "This paper is a scan, so its text is OCR. Compare every paragraph and heading of `out/paper.md` with the page images and list "
                "each place where the OCR text is wrong, as a JSON array of "
                "`{\"page\": 2, \"ocr\": \"text exactly as in paper.md\", \"printed\": \"text as printed\", \"why\": \"short reason\"}` "
                "(add `\"count\": n` when the OCR text occurs n times). Check numbers, exponents, signs, units and names first. Write `[]` only "
                "after comparing everything. Tables and equations have their own files. If the layout is wrong (a running head read as a "
                "heading, a display equation read as a paragraph), write `agent/layout_overrides.json`: a JSON array of "
                "`{\"page\": 1, \"starts\": \"first words of the block\", \"class\": \"page-header\"}`; classes: text, section-header, caption, "
                "footnote, formula, table, picture, page-header, page-footer."
            ),
        })

    if (P / "work/glyphs/unmapped.json").exists():
        ug = json.loads((P / "work/glyphs/unmapped.json").read_text()).get("glyphs", [])
        unlabelled = [g for g in ug if not g.get("label")]
        if unlabelled and not (A / "glyphs.json").exists():
            ev = [str(P / "work/glyphs/unmapped.json")]
            for sh in sorted((P / "work/glyphs").glob("*.png")):
                ev.append(str(sh))
            items.append({
                "target": "agent/glyphs.json",
                "kind": "glyphs",
                "count": len(unlabelled),
                "evidence": ev,
                "instructions": "Label each unmapped glyph ID from the contact sheet PNGs.",
            })

    omitted_figs = _omitted_plot_figures(P, man, rep["warnings"])
    return {
        "paper_dir": str(P),
        "verdict": rep["verdict"],
        "accounted": rep["accounted"],
        "failures": rep["failures"],
        "warnings": rep["warnings"],
        "missing_count": len(items),
        "items": items,
        "omitted_plot_figures": omitted_figs,
    }


def _omitted_plot_figures(P, man, warnings):
    """Return figures flagged by omitted-plot warnings along with any generated crop_read evidence."""
    figs = man.get("figures") or []
    by_num = {str(f.get("number")): f for f in figs if f.get("number") is not None}
    by_id = {(f.get("id") or f"fig{f.get('number')}"): f for f in figs}
    out, seen = [], set()
    for w in warnings or []:
        m = re.match(r"^Figure\s+([^:]+):\s+transcription states plotted values were omitted", w)
        if not m:
            continue
        key = m.group(1).strip()
        f = by_num.get(key) or by_id.get(key) or by_id.get(f"fig{key}")
        fid = (f.get("id") or f"fig{f.get('number')}") if f else (key if key.startswith("fig") else f"fig{key}")
        if fid in seen:
            continue
        seen.add(fid)
        ev = []
        for cand in (
            P / f"out/charts/{fid}.csv",
            P / f"work/charts/{fid}_reading.json",
            P / f"work/reading/{fid}",
            P / f"work/figures_hires/{fid}.png",
            P / f"out/figures/{fid}.png",
        ):
            if cand.exists():
                ev.append(str(cand))
        out.append({
            "figure_id": fid,
            "number": f.get("number") if f else key,
            "target": f"agent/figures/{fid}.md",
            "evidence": ev,
        })
    return out


def _report_diagnostics(P):
    """Extract structured failing and warning detail lines from out/validation_report.md for round 2+ prompts."""
    rpt = P / "out/validation_report.md"
    if not rpt.exists():
        return []
    out = []
    def add(line):
        if line and not line.startswith("**Verdict") and line not in out:
            out.append(line)

    section = ""
    capture_bullets = False
    unaccounted_budget = 0
    for ln in rpt.read_text().splitlines():
        s = ln.strip()
        if s.startswith("## ") or s.startswith("### "):
            section = s.lower()
            capture_bullets = False
            unaccounted_budget = 0
            continue
        if s.startswith("**Warnings**"):
            capture_bullets = True
            continue
        m_unacc = re.match(r"^Unaccounted runs \((\d+)\):$", s)
        if m_unacc:
            unaccounted_budget = min(int(m_unacc.group(1)), 10)
            continue
        if unaccounted_budget > 0:
            if s.startswith("- "):
                add(s)
                unaccounted_budget -= 1
                continue
            elif s:
                unaccounted_budget = 0
        if capture_bullets:
            if s.startswith("- "):
                add(s)
                continue
            elif s:
                capture_bullets = False
        if "1b." in section or "precision" in section:
            if s.startswith("- ") and any(k in s.lower() for k in ("fail", "inserted", "unmatched", "negation", "precision")):
                add(s)
                continue
        if "2." in section and "number" in section:
            if s.startswith("- ") and any(k in s.lower() for k in ("missing", "sign", "fail")):
                add(s)
                continue
        if any(k in s for k in (
            "FAIL", "MISMATCH", "ERROR", "unsafe", "sidecar", "glyph label error:",
            "missing words", "missing symbols", "missing:", "peak/endpoint",
            "mismatch", "exceeds", "omitted/not digitized",
        )):
            add(s)
    return out[:40]


def _in_folder(P, text, keep=""):
    """A prompt with every path relative to the paper's folder, where the agent starts. A full path often has the user's name in it, and a prompt goes to the
    agent's maker. The error of a stage can also name our own folder, the folder for temporary files and the home folder: they get a short name. keep: a line of ours that
    stays as it is."""
    if keep and keep in text:
        return keep.join(_in_folder(P, part) for part in text.split(keep))
    forms = lambda *paths: {unicodedata.normalize(form, str(p)) for q in paths for p in (q, q.absolute(), q.resolve()) for form in ("NFC", "NFD")}
    named = {p: "" for p in forms(P)}
    for name, *paths in (("harness", HARNESS), ("paper-extract", REPO), ("TMPDIR", pathlib.Path(tempfile.gettempdir())), ("~", pathlib.Path.home())):
        named |= {p: name for p in forms(*paths) if p not in named}
    # the longest first: on a Mac /var/x is also /private/var/x, and the paper's folder is often in the home folder
    for folder, name in sorted(named.items(), key=lambda x: -len(x[0])):
        full, rx = folder.startswith("/"), re.escape(folder)
        if folder in ("/", "."):
            continue
        before = r"(?<![\w.~-])" if full else r"(?<![\w./~-])"
        text = re.sub(before + rx + r"/(?=[\w.])", lambda m: name + "/" if name else "", text)
        if full or "/" in folder:          # a folder that is only called "paper" is also a word
            text = re.sub(before + rx + r"/?(?![\w-]|\.\w)", lambda m: name or ".", text)
    return text


def _write_decompose_prompt(P, wl, round_num):
    # the one full path in the prompt: this file is not in the paper's folder, so the agent could not find it otherwise
    readme = f"- Read `{HARNESS / 'README.md'}` only if you need format reminders; every required evidence file is listed below."
    lines = [
        f"You are completing the agent-authored extraction files for the paper bundle in the folder where you start (round {round_num}). Paths are relative to it.",
        "",
        "## Hard rules",
        "- Write ONLY inside `agent/` (create subdirectories like `figures/`, `equations/`, `data/` as needed).",
        "- NEVER edit `raw/`, `work/`, `out/`, or any file outside this paper directory.",
        readme,
        "- Do NOT use `#` or `##` headings inside `agent/figures/*.md` or `agent/equations/*.md` (Markdown headings are reserved for paper sections and `agent/header.md`).",
        "- For `agent/equations/eqN.md`: line 1 MUST be `**Eq. (N): <short title>**` (numbered), `**Eq. (A) to (B): <short title>**` (multi-numbered), or `**Unnumbered equation (eqN): <short title>**` (unnumbered), followed by a ```` ```text ```` fenced code block holding the Unicode display equation (every printed symbol from `out/equations.json`; for numbered equations end the display line with `  (N)`, and for unnumbered equations omit `(N)`), then `*Explanation added during extraction (not paper text):*` defining each symbol.",
        "- For `agent/claims.json` (when required): write a JSON array of objects with exact keys `{\"claim\": str, \"where\": str, \"stated\": number|list, \"expr\": str|list, \"op\": \"==\", \"tol\": 0.01}` using 1-based `cell('table01', row, col)` / `col('table01', col)` helpers (`col()` returns numeric values in that column).",
        "- For every vector chart with a `work/charts/*.json` file, transcribe ALL printed text labels verbatim from its `texts` array AND report exact calibrated axis ranges, series trends, and peak/endpoint values from `out/charts/<figure id>.csv` (do not eyeball from the PNG).",
        "- For every figure whose text has no text layer (raster or outlined vector text), explicitly state that labels were `read off the image` and include all printed words so OCR checks pass.",
        "- Do NOT omit plotted values for quantitative charts: use `out/charts/<figure id>.csv` (its rows say how each value was obtained; look at every `check` row) or panel crops in `work/reading/` when available, or carefully transcribe key series/bar/peak values from the high-res image.",
        "- Mark all interpretation clearly (e.g. `Explanation added during extraction (not paper text)`).",
        "",
        f"## Current status: Verdict = {wl['verdict']} (accounted = {wl['accounted']}%)",
    ]
    if wl["failures"]:
        lines += ["", "### Validation failures to fix", *[f"- {f}" for f in wl["failures"]]]
    diags = _report_diagnostics(P)
    if diags:
        lines += ["", "### Detailed diagnostics from validation_report.md", *[f"- {d}" for d in diags]]
    if wl["warnings"]:
        lines += ["", "### Validation warnings to inspect", *[f"- {w}" for w in wl["warnings"][:15]]]
    if wl.get("omitted_plot_figures"):
        lines += ["", f"### Omitted-plot figures to digitize ({len(wl['omitted_plot_figures'])})"]
        for of in wl["omitted_plot_figures"]:
            ev_s = ", ".join(f"`{e}`" for e in of["evidence"]) if of.get("evidence") else "(see figure image)"
            lines.append(
                f"- **`{of['target']}`** (Figure {of['number']}): replace omitted-value placeholders with digitized "
                f"series/panel values (using `out/charts/<figure id>.csv` if present, otherwise panel crops). Evidence: {ev_s}"
            )
    if wl["items"]:
        lines += ["", f"### Missing agent files ({len(wl['items'])})"]
        for it in wl["items"]:
            lines.append(f"- **`{it['target']}`** ({it['kind']}): {it['instructions']}")
            if it.get("caption"):
                lines.append(f"  - Caption: {it['caption']}")
            if it.get("evidence"):
                lines.append("  - Evidence: " + ", ".join(f"`{e}`" for e in it["evidence"]))
    lines += [
        "",
        "When finished writing all files in `agent/`, summarize which files you created or updated.",
    ]
    pf = P / "work/decompose_prompt.md"
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(_in_folder(P, "\n".join(lines) + "\n", keep=readme))
    return pf


AUDIT_FOCUSES = ("figures", "tables", "claims")

_TRACE_ITEM = ("In `work/agent_numbers.json`, check the numbers listed for `{}` against the source: `one_digit_off` and `untraced` "
               "first, then `value_only`. Correct a wrong number; leave a right one, and say how you confirmed it.")

AUDIT_SPECS = {
    "figures": {
        "title": "Figure & Chart Coverage Audit",
        "checklist": [
            "Compare every `agent/figures/*.md` against `work/manifest.json`, `out/charts/*.csv` (measured values), `work/charts/*.json` (printed labels), and `out/figures/*.png`.",
            "Confirm every printed label (axis titles, tick labels, legend series, panel headers, in-plot annotations) is transcribed verbatim.",
            "Confirm no quantitative chart leaves placeholder text ('omitted', 'not digitized', 'shown visually'): measured values from `out/charts/*.csv` must match reported extrema, endpoints, and trends (never eyeballed when a value was measured).",
            "Confirm raster or outlined-text figures with no text layer explicitly state labels were `read off the image`.",
            "Confirm no figure transcription contradicts its caption or nearby prose in `out/paper.md`.",
            _TRACE_ITEM.format("figures/"),
        ],
    },
    "tables": {
        "title": "Tables, Equations & Sign-Convention Audit",
        "checklist": [
            "On a scan, or for a table the PDF gives no cells for, compare every cell of `agent/tables/*.md` with its image in `work/tables_hires/` (digits, signs, units, blank cells, rows per printed row).",
            "Cross-check every table reference and numeric comparison in `agent/overview.md` and `agent/figures/*.md` against `out/tables/*.csv` and `out/parts/table*.md`.",
            "Verify sign conventions (`-` / `−`, negative deltas/gains/losses, error bars, confidence intervals, bold/best markers) match the source tables verbatim with no dropped minus signs or column shifts.",
            "Verify units and scale multipliers (`×10^-3`, `%`, `log10`, `ms` vs `s`) are preserved accurately everywhere.",
            _TRACE_ITEM.format("equations/` and `tables/"),
            "Verify every `agent/equations/*.md` retains all symbols from `out/equations.json` in its fenced Unicode equation block and defines each symbol under `Explanation added during extraction (not paper text)`.",
        ],
    },
    "claims": {
        "title": "Claims, Header & Provenance Audit",
        "checklist": [
            "Verify `agent/header.md` matches the title page verbatim: title, full author list, affiliations, contact emails as printed, arXiv/venue/DOI metadata, code/data URLs, and license.",
            "Verify every headline number in `agent/overview.md` (summary and key numbers table) cites an exact verifiable location (section, table, figure, or equation) and matches `out/paper.md` verbatim.",
            _TRACE_ITEM.format("overview.md` and `header.md"),
            "Verify every agent-added explanation in equation files, table notes and `header.md` is tagged (`Explanation added during extraction (not paper text)` or similar provenance label). Figure notes and `overview.md` are labelled as a whole; a label inside them would make the rest look like paper text.",
            "If `agent/claims.json` exists, audit every formula, source reference, and expected value against the bundle; if absent and the paper reports derived ratios/totals from tables, consider adding pure-arithmetic checks in `agent/claims.json`.",
        ],
    },
}


def _parse_audit_focuses(audit=False, audit_focus=None):
    """Resolve --audit / --audit-focus into an ordered list of validated focus names (empty if disabled)."""
    if not audit and not audit_focus:
        return []
    if not audit_focus or str(audit_focus).strip().lower() == "all":
        return list(AUDIT_FOCUSES)
    raw = [tok.strip().lower() for tok in str(audit_focus).split(",") if tok.strip()]
    if "all" in raw:
        return list(AUDIT_FOCUSES)
    invalid = [tok for tok in raw if tok not in AUDIT_SPECS]
    if invalid:
        raise SystemExit(
            f"decompose: invalid --audit-focus {invalid!r}; valid values are: all, {', '.join(AUDIT_FOCUSES)}"
        )
    out = []
    for tok in raw:
        if tok not in out:
            out.append(tok)
    return out


def _audit_evidence_files(P, focus):
    """Collect concrete existing evidence paths relevant to a focused audit pass."""
    ev = []
    def add(p):
        if p.exists():
            s = str(p)
            if s not in ev:
                ev.append(s)

    add(P / "work/agent_numbers.json")
    if focus == "figures":
        add(P / "work/manifest.json")
        add(P / "out/validation_report.md")
        for pat in ("agent/figures/*.md", "out/charts/*.csv", "work/charts/*.json", "out/figures/*.png"):
            for p in sorted(P.glob(pat))[:30]:
                add(p)
    elif focus == "tables":
        add(P / "agent/overview.md")
        add(P / "out/equations.json")
        add(P / "out/validation_report.md")
        for pat in ("agent/tables/*.md", "work/tables_hires/*.png", "out/tables/*.csv", "out/parts/table*.md", "agent/equations/*.md"):
            for p in sorted(P.glob(pat))[:30]:
                add(p)
    elif focus == "claims":
        for rel in (
            "agent/header.md",
            "agent/overview.md",
            "agent/claims.json",
            "raw/metadata.json",
            "out/index.json",
            "out/validation_report.md",
            "out/paper.slim.md",
        ):
            add(P / rel)
    return ev


def _write_audit_prompt(P, focus, wl):
    """Write a narrow, independent reviewer prompt for one audit focus."""
    spec = AUDIT_SPECS[focus]
    ev = _audit_evidence_files(P, focus)
    lines = [
        f"You are an INDEPENDENT REVIEWER running a focused audit pass (`focus={focus}`: {spec['title']}) "
        "on the verified paper bundle in the folder where you start. Paths are relative to it.",
        "",
        "## Hard rules",
        "- Write ONLY inside `agent/` if you find a genuine defect.",
        "- NEVER edit `raw/`, `work/`, `out/`, or any file outside this paper directory.",
        "- Stay strictly within this focus checklist. Do not rewrite stylistic phrasing that is already accurate.",
        "- If you inspected every item on the checklist below and all of it is already accurate and complete, make NO file edits and reply with `AUDIT_OK`.",
        "- If you could not inspect something (an image you cannot open, a file that is missing), do NOT reply `AUDIT_OK`: name it instead.",
        "- If you fix a defect, keep every edit grounded in the source bundle. In equation files, table notes and `header.md`, mark added commentary as `Explanation added during extraction (not paper text)`. Add no such label inside figure notes or `overview.md`, which are labelled as a whole.",
        "- Keep every statement that a plotted value was not transcribed, unless you add that value.",
        "",
        f"## Current bundle status: Verdict = {wl['verdict']} (accounted = {wl['accounted']}%)",
        "",
        f"## Focused checklist ({spec['title']})",
        *[f"- {item}" for item in spec["checklist"]],
    ]
    if wl.get("warnings"):
        lines += ["", "### Current validation warnings", *[f"- {w}" for w in wl["warnings"][:15]]]
    if ev:
        lines += ["", f"### Evidence files for `{focus}` audit ({len(ev)})", *[f"- `{p}`" for p in ev]]
    lines += [
        "",
        "When finished, reply with either `AUDIT_OK` (everything inspected, no defects) or a list: each defect fixed, with its `agent/` file, the text before "
        "and after and where the paper shows it; then anything you could not inspect.",
    ]
    pf = P / f"work/audit_prompt_{focus}.md"
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_text(_in_folder(P, "\n".join(lines) + "\n"))
    return pf


def _parse_worker_telemetry(name, stdout_text, requested_model=None):
    """Extract normalized token/turn/cost telemetry from built-in CLI JSON output."""
    meta = {
        "agent": name,
        "model": requested_model,
        "num_turns": None,
        "duration_ms": None,
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "cache_creation_tokens": None,
        "reasoning_tokens": None,
        "cost_usd": None,
        "summary": "",
        "message": "",
    }
    raw = (stdout_text or "").strip()
    if not raw:
        return meta

    def _try_json(s):
        try:
            return json.loads(s)
        except Exception:
            return None

    if name == "claude":
        obj = _try_json(raw)
        if obj is None:
            for line in reversed(raw.splitlines()):
                cand = _try_json(line.strip())
                if isinstance(cand, dict) and ("usage" in cand or "total_cost_usd" in cand):
                    obj = cand
                    break
        if isinstance(obj, dict):
            mu = obj.get("modelUsage") or {}
            if isinstance(mu, dict) and mu:
                meta["model"] = next(iter(mu.keys()))
            u = obj.get("usage") or {}
            if isinstance(u, dict):
                meta["input_tokens"] = u.get("input_tokens")
                meta["output_tokens"] = u.get("output_tokens")
                meta["cache_read_tokens"] = u.get("cache_read_input_tokens")
                meta["cache_creation_tokens"] = u.get("cache_creation_input_tokens")
            meta["num_turns"] = obj.get("num_turns")
            meta["duration_ms"] = obj.get("duration_ms")
            if obj.get("total_cost_usd") is not None:
                meta["cost_usd"] = round(float(obj["total_cost_usd"]), 6)
            res_txt = str(obj.get("result") or "").strip()
            meta["summary"], meta["message"] = res_txt[:240], res_txt
        return meta

    if name == "codex":
        turns = 0
        in_tok = out_tok = cache_r = cache_w = reason_tok = 0
        last_msg = ""
        for line in raw.splitlines():
            ev = _try_json(line.strip())
            if not isinstance(ev, dict):
                continue
            et = ev.get("type")
            if et == "turn.completed" and isinstance(ev.get("usage"), dict):
                u = ev["usage"]
                turns += 1
                in_tok += int(u.get("input_tokens") or 0)
                out_tok += int(u.get("output_tokens") or 0)
                cache_r += int(u.get("cached_input_tokens") or 0)
                cache_w += int(u.get("cache_write_input_tokens") or 0)
                reason_tok += int(u.get("reasoning_output_tokens") or 0)
            elif et == "item.completed" and isinstance(ev.get("item"), dict):
                it = ev["item"]
                if it.get("type") == "agent_message" and it.get("text"):
                    last_msg = str(it["text"]).strip()
            if not meta["model"] and ev.get("model"):
                meta["model"] = str(ev["model"])
        if turns:
            meta["num_turns"] = turns
            meta["input_tokens"] = in_tok
            meta["output_tokens"] = out_tok
            meta["cache_read_tokens"] = cache_r
            meta["cache_creation_tokens"] = cache_w
            meta["reasoning_tokens"] = reason_tok
        meta["summary"], meta["message"] = last_msg[:240], last_msg
        return meta

    if name == "droid":
        obj = _try_json(raw)
        if obj is None:
            for line in reversed(raw.splitlines()):
                cand = _try_json(line.strip())
                if isinstance(cand, dict):
                    obj = cand
                    break
        if isinstance(obj, dict):
            u = obj.get("usage") or {}
            if isinstance(u, dict):
                meta["input_tokens"] = u.get("input_tokens")
                meta["output_tokens"] = u.get("output_tokens")
                meta["cache_read_tokens"] = u.get("cache_read_input_tokens") or u.get("cached_input_tokens")
                meta["cache_creation_tokens"] = u.get("cache_creation_input_tokens")
            meta["num_turns"] = obj.get("num_turns")
            meta["duration_ms"] = obj.get("duration_ms")
            if obj.get("total_cost_usd") is not None:
                meta["cost_usd"] = round(float(obj["total_cost_usd"]), 6)
            res_txt = str(obj.get("result") or obj.get("text") or "").strip()
            meta["summary"], meta["message"] = res_txt[:240], res_txt
        return meta

    return meta


def _build_builtin_worker(name, P, prompt_file, model=None, external_sandbox=False):
    """Return (cmd, stdin_text) for a built-in headless CLI worker, or None if unavailable."""
    m = model or os.environ.get("PAPER_EXTRACT_AGENT_MODEL")
    if name == "droid":
        exe = shutil.which("droid") or str(pathlib.Path.home() / ".local/bin/droid")
        if not pathlib.Path(exe).exists():
            return None
        cmd = [exe, "exec", "--auto", "medium", "-o", "json", "--cwd", str(P), "-f", str(prompt_file)]
        if m:
            cmd += ["-m", m]
        return cmd, None
    if name == "claude":
        exe = shutil.which("claude") or str(pathlib.Path.home() / ".local/bin/claude")
        if not pathlib.Path(exe).exists():
            return None
        cmd = [
            exe, "-p", "--restricted", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
            "--permission-mode", "acceptEdits",
            "--tools", "Read,Write,Edit,Glob,Grep",
            "--output-format", "json",
        ]
        if m:
            cmd += ["--model", m]
        return cmd, prompt_file.read_text()
    if name == "codex":
        exe = shutil.which("codex")
        if not exe:
            return None
        # macOS Seatbelt does not permit nested sandbox-exec; when already wrapped in an
        # outer OS sandbox (which restricts writes to agent/ only), skip Codex's inner sandbox.
        sb_flags = (
            ["--dangerously-bypass-approvals-and-sandbox"]
            if external_sandbox
            else ["-s", "workspace-write", "-c", 'approval_policy="never"']
        )
        cmd = [
            exe, "exec", *sb_flags, "--ephemeral", "--skip-git-repo-check",
            "--ignore-user-config", "--json", "-C", str(P), "-",
        ]
        if m:
            cmd += ["-m", m]
        return cmd, prompt_file.read_text()
    return None


def _run_agent_worker(P, prompt_file, agent="auto", agent_cmd=None, model=None, quiet=False, sandbox=None):
    import sandbox as sb_mod  # local import

    tpl = agent_cmd or os.environ.get("PAPER_EXTRACT_AGENT")
    if tpl:
        tokens = shlex.split(tpl)
        if "{prompt_file}" in tpl or "{paper_dir}" in tpl:
            cmd = [t.replace("{prompt_file}", str(prompt_file)).replace("{paper_dir}", str(P)) for t in tokens]
        else:
            cmd = tokens + [prompt_file.read_text()]
        t0 = time.monotonic()
        with sb_mod.make_sandbox_tmpdir("pe_worker_") as td:
            wrapped, active_sb = sb_mod.wrap_command(
                cmd,
                mode="worker",
                requested=sandbox,
                paper_dir=P,
                tmp_dir=pathlib.Path(td),
            )
            env = sb_mod.agent_env(cmd, **({"TMPDIR": td} if active_sb != "none" else {}))
            if not quiet:
                print(f"== agent worker [sandbox={active_sb}]: {' '.join(cmd[:6])} ...")
            cp = sb_mod.run(wrapped, cwd=str(P), env=env, stdout=sys.stderr if quiet else None)
        wall_s = round(time.monotonic() - t0, 3)
        return cp.returncode, {
            "agent": "custom",
            "model": model,
            "sandbox": active_sb,
            "exit_code": cp.returncode,
            "wall_s": wall_s,
            "num_turns": None,
            "duration_ms": int(wall_s * 1000),
            "input_tokens": None,
            "output_tokens": None,
            "cache_read_tokens": None,
            "cache_creation_tokens": None,
            "reasoning_tokens": None,
            "cost_usd": None,
            "summary": "",
        }

    order = ["droid", "claude", "codex"] if agent == "auto" else [agent]
    active_backend = sb_mod.resolve_backend(sandbox)
    ext_sb = active_backend != "none"
    candidates = []
    for name in order:
        spec = _build_builtin_worker(name, P, prompt_file, model=model, external_sandbox=ext_sb)
        if spec:
            candidates.append((name, spec[0], spec[1]))
    if not candidates:
        raise SystemExit(
            f"decompose: no headless agent CLI found for --agent {agent} (checked: {', '.join(order)}). "
            "Set PAPER_EXTRACT_AGENT or pass --agent-cmd."
        )

    last_rc = 1
    last_meta = {"agent": candidates[0][0], "model": model, "sandbox": active_backend, "exit_code": 1, "wall_s": 0.0}
    for i, (name, cmd, stdin_text) in enumerate(candidates):
        before = _agent_snapshot(P)
        t0 = time.monotonic()
        with sb_mod.make_sandbox_tmpdir(f"pe_worker_{name}_") as td:
            wrapped, active_sb = sb_mod.wrap_command(
                cmd,
                mode="worker",
                requested=sandbox,
                paper_dir=P,
                tmp_dir=pathlib.Path(td),
                cli_name=name,
            )
            env = sb_mod.agent_env(cmd, **({"TMPDIR": td} if active_sb != "none" else {}))
            if not quiet:
                print(f"== agent worker ({name}, sandbox={active_sb}): {' '.join(cmd[:6])} ...")
            cp = sb_mod.run(
                wrapped,
                cwd=str(P),
                env=env,
                input=stdin_text,
                text=True,
                capture_output=True,
            )
        wall_s = round(time.monotonic() - t0, 3)
        last_rc = cp.returncode
        meta = _parse_worker_telemetry(name, cp.stdout, requested_model=model or os.environ.get("PAPER_EXTRACT_AGENT_MODEL"))
        meta["sandbox"] = active_sb
        meta["exit_code"] = last_rc
        meta["wall_s"] = wall_s
        if meta["duration_ms"] is None:
            meta["duration_ms"] = int(wall_s * 1000)
        last_meta = meta
        if not quiet:
            tok_s = ""
            if meta["input_tokens"] is not None or meta["output_tokens"] is not None:
                tok_s = f" | in={meta['input_tokens']} out={meta['output_tokens']}"
                if meta["cache_read_tokens"]:
                    tok_s += f" cache_r={meta['cache_read_tokens']}"
                if meta["cost_usd"] is not None:
                    tok_s += f" cost=${meta['cost_usd']:.4f}"
            print(f"   worker ({name}) rc={last_rc} wall={wall_s:.1f}s turns={meta['num_turns']}{tok_s}")
            if meta["summary"]:
                print(f"   summary: {meta['summary'][:200]}")
            elif last_rc != 0 and cp.stderr:
                print(cp.stderr[-400:], file=sys.stderr)
        after = _agent_snapshot(P)
        if last_rc == 0 or after != before:
            return last_rc, meta
        if i + 1 < len(candidates) and not quiet:
            print(f"warning: `{name}` exited {last_rc} without writing to agent/; trying `{candidates[i + 1][0]}`")
    return last_rc, last_meta


def cmd_run(args):
    # Even with --json the command prints the summary and echoes failed stages to stderr.
    res = run_pipeline(args.input, out_root=args.out, paper_dir=args.dir, route=args.route, ocr=getattr(args, "ocr", "auto"),
                       quiet=args.json, prints_summary=True)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"\nSummary: {res['verdict']} | accounted={res['accounted']}% exact={res['exact']}% | "
            f"route={res['route']} | missing_agent_files={len(res['missing_agent_files'])} | "
            f"bundle={res['bundle']['paper_slim']}"
        )
        if res["in_plain_words"]:
            print(f"\n{res['in_plain_words']}\n\nThe whole report: {res['bundle']['validation_report']}")
    return 0 if res["verdict"] in NO_FAILURE and res["exit_code"] == 0 else 1


def cmd_worklist(args):
    wl = build_worklist(args.paper_dir)
    if args.json:
        print(json.dumps(wl, indent=2, ensure_ascii=False))
    else:
        print(f"Paper: {wl['paper_dir']}")
        print(f"Verdict: {wl['verdict']} (accounted={wl['accounted']}%)")
        print(f"Failures ({len(wl['failures'])}): {wl['failures']}")
        print(f"Warnings ({len(wl['warnings'])}):")
        for w in wl["warnings"][:15]:
            print(f"  - {w}")
        print(f"Missing agent files ({wl['missing_count']}):")
        for it in wl["items"]:
            print(f"  - {it['target']} ({it['kind']}) -> evidence: {', '.join(it['evidence'][:4])}")
    return 0


def _agent_snapshot(P):
    A = P / "agent"
    if not A.exists():
        return {}
    return {str(f.relative_to(A)): (f.stat().st_size, _file_sha256(f)) for f in A.rglob("*") if f.is_file()}


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _protected_snapshot(P):
    """Snapshot read-only directories (raw/, work/, out/) excluding CLI-generated prompt files."""
    snap = {}
    for top in ("raw", "work", "out"):
        root = P / top
        if not root.exists():
            continue
        for f in root.rglob("*"):
            if not f.is_file():
                continue
            rel = str(f.relative_to(P))
            if rel == "work/decompose_prompt.md" or (rel.startswith("work/audit_prompt_") and rel.endswith(".md")):
                continue
            snap[rel] = (f.stat().st_size, _file_sha256(f))
    return snap


def _diff_protected_snapshots(before, after):
    """Return sorted violation strings when a worker created, modified, or deleted protected files."""
    violations = []
    for k in sorted(set(before) | set(after)):
        if k not in before:
            violations.append(f"added: {k}")
        elif k not in after:
            violations.append(f"deleted: {k}")
        elif before[k] != after[k]:
            violations.append(f"modified: {k}")
    return violations


def _auto_reader_env(base_env=None):
    """Build env with PAPER_EXTRACT_READER(_2) auto-populated from installed vision-capable CLIs."""
    env = dict(base_env or os.environ)
    if env.get("PAPER_EXTRACT_READER"):
        return env
    readers = []
    if shutil.which("claude") or (pathlib.Path.home() / ".local/bin/claude").exists():
        readers.append(f"{shlex.quote(PY)} {shlex.quote(str(HARNESS / 'claude_reader.py'))}")
    if shutil.which("codex"):
        readers.append(f"{shlex.quote(PY)} {shlex.quote(str(HARNESS / 'codex_reader.py'))}")
    if readers:
        env["PAPER_EXTRACT_READER"] = readers[0]
        if len(readers) >= 2 and not env.get("PAPER_EXTRACT_READER_2"):
            env["PAPER_EXTRACT_READER_2"] = readers[1]
    return env


def _maybe_run_auto_readers(P, quiet=False, include_omitted=False):
    """Run dual-model crop_read.py --tiebreak on pending raster charts (and omitted-plot figures when requested)."""
    charts_dir = P / "work/charts"
    pending_raster = (
        [
            f.name[:-len("_raster.json")]
            for f in sorted(charts_dir.glob("*_raster.json"))
            if not (charts_dir / (f.name[:-len("_raster.json")] + "_reading.json")).exists()
        ]
        if charts_dir.is_dir()
        else []
    )
    pending_omitted = []
    if include_omitted and (P / "work/manifest.json").exists():
        import crop_read as crop_read_mod  # local import
        man = json.loads((P / "work/manifest.json").read_text())
        pending_omitted = crop_read_mod.find_omitted_plot_figures(P, man)
    pending = sorted(set(pending_raster) | set(pending_omitted))
    if not pending:
        return False
    env = _auto_reader_env()
    if not env.get("PAPER_EXTRACT_READER"):
        return False
    before_readings = {f.name for f in charts_dir.glob("*_reading.json")} if charts_dir.is_dir() else set()
    if not quiet:
        r2 = " + reader2" if env.get("PAPER_EXTRACT_READER_2") else ""
        extra = " + omitted-plot fallback" if pending_omitted else ""
        print(f"\n== 4c auto chart readers ({len(pending)} chart(s); reader1{r2}{extra}, tiebreak enabled)")
    cmd = [PY, str(HARNESS / "crop_read.py"), "--paper", str(P), "--tiebreak"]
    if pending_omitted:
        cmd.append("--omitted")
    import sandbox as sb_mod  # local import
    readers = [shlex.split(env.get(name, "")) for name in ("PAPER_EXTRACT_READER", "PAPER_EXTRACT_READER_2", "PAPER_EXTRACT_READER_3")]
    env = sb_mod.agent_env(*readers, base=env)
    rc, _ = _run_stage(cmd, HARNESS, env, quiet=quiet)
    after_readings = {f.name for f in charts_dir.glob("*_reading.json")} if charts_dir.is_dir() else set()
    if after_readings - before_readings:
        _run_stage([PY, str(HARNESS / "chart_values.py"), str(P)], HARNESS, env, quiet=quiet)     # what the agent reads next
    return rc == 0 and bool(after_readings - before_readings)


def _sum_opt(items, key):
    vals = [x.get(key) for x in items if x.get(key) is not None]
    if not vals:
        return None
    total = sum(vals)
    return round(total, 6) if isinstance(total, float) else total


def cmd_decompose(args):
    t_start = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    audit_focuses = _parse_audit_focuses(
        audit=getattr(args, "audit", False),
        audit_focus=getattr(args, "audit_focus", None),
    )
    ocr_mode = getattr(args, "ocr", "auto")
    t_pipe0 = time.monotonic()
    res = run_pipeline(args.input, out_root=args.out, paper_dir=args.dir, route=args.route, ocr=ocr_mode, quiet=args.json)
    deterministic_s = time.monotonic() - t_pipe0
    P = pathlib.Path(res["paper_dir"])
    if args.skip_agent:
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["verdict"] in NO_FAILURE else 1
    auto_readers_s = 0.0
    if not getattr(args, "no_auto_readers", False):
        t_ar0 = time.monotonic()
        _maybe_run_auto_readers(P, quiet=args.json, include_omitted=True)
        auto_readers_s += time.monotonic() - t_ar0

    rounds = 0
    round_metrics = []
    worker_error = None
    integrity_violations = []
    new_readings_pending = False
    while rounds < args.max_rounds and not res.get("stopped_in"):     # an agent cannot repair a stage of ours that stopped
        wl = build_worklist(P)
        if wl["verdict"] in NO_FAILURE and wl["missing_count"] == 0 and not wl["failures"] and not new_readings_pending:
            break
        new_readings_pending = False
        rounds += 1
        if not args.json:
            print(
                f"\n== decompose round {rounds}/{args.max_rounds}: "
                f"verdict={wl['verdict']}, missing_agent={wl['missing_count']}, failures={len(wl['failures'])}"
            )
        pf = _write_decompose_prompt(P, wl, rounds)
        before = _agent_snapshot(P)
        prot_before = _protected_snapshot(P)
        sb_mode = getattr(args, "sandbox", None)
        rc, w_meta = _run_agent_worker(
            P, pf, agent=args.agent, agent_cmd=args.agent_cmd, model=args.model, quiet=args.json, sandbox=sb_mode
        )
        after = _agent_snapshot(P)
        changed_files = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        prot_after = _protected_snapshot(P)
        violations = _diff_protected_snapshots(prot_before, prot_after)
        rm = dict(w_meta, round=rounds, changed_files=changed_files, revalidate_s=0.0)
        if violations:
            integrity_violations = violations
            worker_error = (
                f"agent worker modified protected files outside {P / 'agent'}: "
                + ", ".join(violations[:10])
                + (f" (+{len(violations) - 10} more)" if len(violations) > 10 else "")
            )
            rm["status"] = "integrity_violation"
            round_metrics.append(rm)
            if not args.json:
                print(f"error: {worker_error}", file=sys.stderr)
            break
        if rc != 0 and before == after:
            worker_error = (
                f"agent worker exited {rc} without writing to {P / 'agent'}. "
                f"Prompt saved at {pf}; check authentication (e.g. FACTORY_API_KEY) or set PAPER_EXTRACT_AGENT."
            )
            rm["status"] = "worker_error"
            round_metrics.append(rm)
            if not args.json:
                print(f"error: {worker_error}", file=sys.stderr)
            break
        if rc != 0 and not args.json:
            print(f"warning: agent worker exited with code {rc}; re-validating bundle anyway")
        t_rv0 = time.monotonic()
        res = run_pipeline(str(P), paper_dir=str(P), route=args.route, ocr=ocr_mode, quiet=args.json)
        rv_s = round(time.monotonic() - t_rv0, 3)
        deterministic_s += rv_s
        rm["revalidate_s"] = rv_s
        rm["verdict_after"] = res["verdict"]
        rm["missing_after"] = len(res["missing_agent_files"])
        rm["status"] = "ok" if res["verdict"] in NO_FAILURE else "retrying"
        round_metrics.append(rm)
        if not getattr(args, "no_auto_readers", False) and rounds < args.max_rounds:
            t_ar0 = time.monotonic()
            new_readings_pending = _maybe_run_auto_readers(P, quiet=args.json, include_omitted=True)
            auto_readers_s += time.monotonic() - t_ar0

    audit_passes = []
    if audit_focuses and res["verdict"] in NO_FAILURE and not res["missing_agent_files"] and not worker_error:
        audit_agent = getattr(args, "audit_agent", None) or args.agent
        audit_model = getattr(args, "audit_model", None) or args.model
        for focus in audit_focuses:
            wl_a = build_worklist(P)
            if not args.json:
                print(f"\n== independent audit pass ({focus}: {AUDIT_SPECS[focus]['title']})")
            pf = _write_audit_prompt(P, focus, wl_a)
            before = _agent_snapshot(P)
            prot_before = _protected_snapshot(P)
            sb_mode = getattr(args, "sandbox", None)
            rc, a_meta = _run_agent_worker(
                P, pf, agent=audit_agent, agent_cmd=args.agent_cmd, model=audit_model, quiet=args.json, sandbox=sb_mode
            )
            after = _agent_snapshot(P)
            prot_after = _protected_snapshot(P)
            violations = _diff_protected_snapshots(prot_before, prot_after)
            if violations:
                integrity_violations = violations
                worker_error = (
                    f"audit reviewer ({focus}) modified protected files outside {P / 'agent'}: "
                    + ", ".join(violations[:10])
                    + (f" (+{len(violations) - 10} more)" if len(violations) > 10 else "")
                )
                audit_passes.append({
                    "focus": focus,
                    "status": "integrity_violation",
                    "changed_files": [],
                    "integrity_violations": violations,
                    "telemetry": a_meta,
                })
                if not args.json:
                    print(f"error: {worker_error}", file=sys.stderr)
                break
            changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
            if rc != 0 and not changed:
                worker_error = (
                    f"audit reviewer ({focus}) exited {rc} without writing to {P / 'agent'}. "
                    f"Prompt saved at {pf}."
                )
                audit_passes.append({"focus": focus, "status": "worker_error", "changed_files": [], "telemetry": a_meta})
                if not args.json:
                    print(f"error: {worker_error}", file=sys.stderr)
                break
            if changed:
                if rc != 0 and not args.json:
                    print(f"warning: audit reviewer ({focus}) exited {rc}; re-validating updated bundle")
                t_rv0 = time.monotonic()
                res = run_pipeline(str(P), paper_dir=str(P), route=args.route, ocr=ocr_mode, quiet=args.json)
                rv_s = round(time.monotonic() - t_rv0, 3)
                deterministic_s += rv_s
                st = "interrupted" if rc != 0 else "updated_pass" if res["verdict"] in NO_FAILURE else "updated_fail"
                audit_passes.append({
                    "focus": focus,
                    "status": st,
                    "changed_files": changed,
                    "verdict_after": res["verdict"],
                    "accounted_after": res["accounted"],
                    "revalidate_s": rv_s,
                    "telemetry": a_meta,
                })
                if res["verdict"] not in NO_FAILURE:
                    break
            else:
                audit_passes.append({
                    "focus": focus,
                    "status": "clean" if a_meta.get("agent") == "custom" or "AUDIT_OK" in (a_meta.get("message") or "") else "unconfirmed",
                    "changed_files": [],
                    "verdict_after": res["verdict"],
                    "accounted_after": res["accounted"],
                    "revalidate_s": 0.0,
                    "telemetry": a_meta,
                })

    total_wall_s = round(time.monotonic() - t_start, 3)
    audit_metas = [ap["telemetry"] for ap in audit_passes if isinstance(ap.get("telemetry"), dict)]
    all_worker_metas = round_metrics + audit_metas
    telemetry = {
        "paper_dir": str(P),
        "route": res.get("route"),
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "wall_s": total_wall_s,
        "deterministic_s": round(deterministic_s, 3),
        "auto_readers_s": round(auto_readers_s, 3),
        "agent_wall_s": round(sum(float(m.get("wall_s") or 0.0) for m in round_metrics), 3),
        "audit_wall_s": round(sum(float(m.get("wall_s") or 0.0) for m in audit_metas), 3),
        "rounds": round_metrics,
        "audit_passes": [
            {
                "focus": ap["focus"],
                "status": ap["status"],
                "changed_files": ap["changed_files"],
                "revalidate_s": ap.get("revalidate_s", 0.0),
                **(ap.get("telemetry") or {}),
            }
            for ap in audit_passes
        ],
        "totals": {
            "num_turns": _sum_opt(all_worker_metas, "num_turns"),
            "input_tokens": _sum_opt(all_worker_metas, "input_tokens"),
            "output_tokens": _sum_opt(all_worker_metas, "output_tokens"),
            "cache_read_tokens": _sum_opt(all_worker_metas, "cache_read_tokens"),
            "cache_creation_tokens": _sum_opt(all_worker_metas, "cache_creation_tokens"),
            "reasoning_tokens": _sum_opt(all_worker_metas, "reasoning_tokens"),
            "cost_usd": _sum_opt(all_worker_metas, "cost_usd"),
            "final_verdict": res["verdict"],
            "missing_agent_files": len(res["missing_agent_files"]),
        },
    }
    try:
        (P / "work").mkdir(parents=True, exist_ok=True)
        (P / "work/decompose_telemetry.json").write_text(json.dumps(telemetry, indent=2, ensure_ascii=False) + "\n")
    except OSError:
        pass

    res["decompose_rounds"] = rounds
    res["telemetry"] = telemetry
    if audit_passes:
        res["audit_passes"] = audit_passes
    if worker_error:
        res["worker_error"] = worker_error
    if integrity_violations:
        res["integrity_violations"] = integrity_violations
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        aud_s = f", {len(audit_passes)} audit pass(es)" if audit_passes else ""
        t_tot = telemetry["totals"]
        cost_s = f" | cost=${t_tot['cost_usd']:.4f}" if t_tot["cost_usd"] is not None else ""
        print(
            f"\nDecompose finished ({rounds} agent round(s){aud_s}, wall={total_wall_s:.1f}s{cost_s}): {res['verdict']} | "
            f"accounted={res['accounted']}% | missing_agent_files={len(res['missing_agent_files'])} | "
            f"slim={res['bundle']['paper_slim']}"
        )
    return 0 if res["verdict"] in NO_FAILURE and not res["missing_agent_files"] and not worker_error else 1


def cmd_read(args):
    P = pathlib.Path(args.paper_dir).resolve()
    O = P / "out"
    if not (O / "index.json").exists():
        raise SystemExit(f"read: {P} has no out/index.json (run `paper-extract run` first)")
    idx = json.loads((O / "index.json").read_text())
    rep = _parse_report(P)
    markdown_stop = _markdown_stop(rep)
    if markdown_stop:
        details = {k: rep[k] for k in ("failures", "markdown_findings", "pdf_comparison_markdown_findings") if k in rep}
        notice = plain_words.markdown_notice(rep["failures"], markdown_stop, rep.get("markdown_findings"), rep.get("pdf_comparison_markdown_findings"))

    if args.status:
        payload = {
            "paper": idx.get("paper"),
            "id": idx.get("arxiv_id"),
            "verdict": rep["verdict"],
            "accounted": rep["accounted"],
            "exact": rep["exact"],
            "pdf_words": rep["pdf_words"],
            "missing_agent_files": rep["missing_agent_files"],
            "files": idx.get("files"),
            "counts": {
                "sections": len(idx.get("sections", [])),
                "figures": sum(1 for o in idx.get("objects", []) if o["kind"] == "figure"),
                "tables": sum(1 for o in idx.get("objects", []) if o["kind"] == "table"),
                "equations": sum(1 for o in idx.get("objects", []) if o["kind"] == "equation"),
                "parts": len(idx.get("parts", {})),
            },
        }
        axes = plain_words.chart_warning(O, idx.get("objects", []))
        if args.json:
            if markdown_stop:
                payload.update(details)
            if axes:
                payload["warnings"] = [axes]
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"{payload['paper']} ({payload['id']})")
            print(f"Verdict: {payload['verdict']} | accounted={payload['accounted']}% | exact={payload['exact']}% | words={payload['pdf_words']}")
            if markdown_stop:
                print(*notice, sep="\n")
            if axes:
                print(axes, plain_words.CHECK_AXES)
            finfo = payload["files"] or {}
            print(
                f"Tokens: full={finfo.get('paper.md', {}).get('tokens')} | "
                f"slim={finfo.get('paper.slim.md', {}).get('tokens')} | "
                f"counts={payload['counts']}"
            )
            if payload["missing_agent_files"]:
                print(f"Missing agent files ({len(payload['missing_agent_files'])}): {payload['missing_agent_files'][:8]}")
        return 0

    def _confined(base, name):
        if "/" in name or "\\" in name or ".." in name:
            raise SystemExit(f"read: invalid identifier {name!r}")
        p = (base / name).resolve()
        if not p.is_relative_to(base.resolve()):
            raise SystemExit(f"read: identifier escapes {base}: {name!r}")
        return p

    def _typed_warning(fid, text=None):
        """Older exports have the original coordinates but no table warning. Never infer one from measured or curated data."""
        if text is None:
            path = _confined(O / "figures", f"{fid}.json")
            if not path.is_file():
                return ""
            text = path.read_text()
        if PGFPLOTS_SOURCE in text:
            try:
                pg = json.loads(text)
                if isinstance(pg, dict) and pg.get("source") == PGFPLOTS_SOURCE:
                    return pgfplots_warning(pg)
            except (ValueError, KeyError, TypeError):
                pass  # leave a nonstandard sidecar readable as before
        return ""

    def _part_text(key, path):
        text = path.read_text()
        fid = key.removesuffix("_pgfplots")
        if fid.startswith("fig") and PGFPLOTS_INTRO in text.splitlines() and (warning := _typed_warning(fid)):
            text = text.replace(PGFPLOTS_INTRO, pgfplots_note(warning, fid), 1)
        return text

    if args.slim:
        def pointer(m):
            warning = _typed_warning(m[1])
            return m[0] + (" · " + warning if warning and warning not in m[0] else "")

        print(re.sub(r"(?m)^> \*\*Slim view:\*\* figure data omitted .*? · data: `figures/(\w+)\.json`.*$",
                     pointer, (O / "paper.slim.md").read_text()))
        return 0

    if args.part:
        key = args.part.removesuffix(".md")
        pf = _confined(O / "parts", f"{key}.md")
        if not pf.exists():
            avail = sorted(p.stem for p in (O / "parts").glob("*.md"))
            raise SystemExit(f"part {args.part!r} not found. Available: {avail}")
        print(_part_text(key, pf))
        return 0

    def _uncertain(kind, number_or_id):
        """{label: why its page of the PDF is not certain} for the labels of an object."""
        man_f = P / "work/manifest.json"
        doubt, man = idx.get("labels_without_page") or {}, json.loads(man_f.read_text()) if man_f.exists() else {}
        return {name: doubt[name] for x in (man.get(kind, []) if doubt else []) if number_or_id == x.get("id")
                for name in [x.get("label"), x.get("label_beside"), *x.get("labels", ())] if name in doubt}

    def _printed(kind, q):
        """The objects of the index with this id, or else with this printed number, which two of them can have."""
        those = [o for o in idx.get("objects", []) if o["kind"] == kind]
        return [o for o in those if o.get("id") == q] or [o for o in those if q in (o.get("number"), *(o.get("numbers") or ()))]

    def _several(kind, q):
        """Say so when a printed number belongs to several objects."""
        if len(found := _printed(kind, q)) < 2:
            return False
        print(f"{len(found)} {kind}s are printed as {q}. Ask for one by its id:")
        for o in found:
            print(f"- {o.get('id') or 'no id (convert the paper again)'}: paper.md lines {o['line_start']} to {o['line_end']}, section {o.get('section') or '-'}")
        return True

    if args.figure:
        if _several("figure", args.figure):
            return 0
        key = args.figure if args.figure.startswith("fig") else f"fig{args.figure}"
        if not (O / "parts" / f"{key}.md").exists() and _confined(O / "charts", f"{args.figure}.json").exists():
            key = args.figure          # an id without "fig" in front, such as unnumbered1
        if (found := _printed("figure", args.figure)) and found[0].get("id"):
            key = found[0]["id"]
        pf = _confined(O / "parts", f"{key}.md")
        if pf.exists():
            print(_part_text(key, pf))
        elif found and found[0].get("id"):            # nothing was written about it: its caption and the line under it
            print("\n".join((O / "paper.md").read_text().split("\n")[found[0]["line_start"] - 1:found[0]["line_end"]]))
        jf = _confined(O / "figures", f"{key}.json")
        if jf.exists():
            raw = jf.read_text()
            if (warning := _typed_warning(key, raw)) and warning not in raw:
                print(pgfplots_note(warning, key))
            print(f"\n--- sidecar: {jf} ---\n" + raw)
        cf = _confined(O / "charts", f"{key}.json")
        if cf.exists():
            import chart_values as chart_values_mod  # local import
            print("\n" + chart_values_mod.text(json.loads(cf.read_text()), cf.with_suffix(".csv"), cf, chart_values_mod.stopped_methods(P)))
        said = []
        if not cf.exists() and (O / "validation_report.md").exists():
            import chart_values as chart_values_mod  # local import
            number = found[0].get("number") if found else None
            repeated = number and len(_printed("figure", number)) > 1
            said = chart_values_mod.without_values((O / "validation_report.md").read_text(), number or key.removeprefix("fig"),
                                                   object_id=key if repeated else None)
            if said:
                print(f"\n--- no measured values of {key} ---\n" + "\n".join(said))
        doubt = _uncertain("figures", key)
        for name, reason in doubt.items():
            print(f"\nPage of the PDF not certain for label {name}: {reason}")
        if not pf.exists() and not jf.exists() and not cf.exists() and not said and not doubt and not found:
            raise SystemExit(f"figure {args.figure!r} not found in {O}")
        return 0

    if args.table:
        raw_t = args.table
        if "/" in raw_t or "\\" in raw_t or ".." in raw_t:
            raise SystemExit(f"read: invalid table identifier {raw_t!r}")
        if _several("table", raw_t):
            return 0
        cands = [raw_t, *(o["id"] for o in _printed("table", raw_t) if o.get("id"))]
        if raw_t.isdigit():
            cands.append(f"table{int(raw_t):02d}")
        elif not raw_t.startswith("table"):
            cands += [f"table{raw_t}", f"table_{raw_t}"]
        hit = next((p for c in cands if (p := _confined(O / "parts", f"{c}.md")).exists()), None)
        csv_hit = next((p for c in cands if (p := _confined(O / "tables", f"{c}.csv")).exists()), None)
        if hit:
            print(hit.read_text())
        if csv_hit:
            print(f"\n--- sidecar CSV: {csv_hit} ---\n" + csv_hit.read_text())
        if not hit and not csv_hit:
            raise SystemExit(f"table {args.table!r} not found in {O}")
        for name, reason in _uncertain("tables", (hit or csv_hit).stem).items():
            print(f"\nPage of the PDF not certain for label {name}: {reason}")
        return 0

    if args.equation:
        eqs = json.loads((O / "equations.json").read_text()) if (O / "equations.json").exists() else []
        q = args.equation.strip()
        hits = [e for e in eqs if e.get("id") == q] or [e for e in eqs if q in (str(e.get("number")), *(e.get("numbers") or ()))]
        if len(hits) > 1:                 # each with its id, which finds that one alone
            places = {o.get("id"): {"lines": [o["line_start"], o["line_end"]], "section": o.get("section")} for o in idx.get("objects", []) if o["kind"] == "equation"}
            print(json.dumps({"ambiguous": f"{len(hits)} equations are printed as ({q}); ask for one by its id", "matches": [{**e, **places.get(e["id"], {})} for e in hits]}, indent=2, ensure_ascii=False))
            return 0
        hit = hits[0] if hits else None
        if not hit:
            raise SystemExit(f"equation {q!r} not found (ids: {[e.get('id') for e in eqs[:15]]})")
        doubt = _uncertain("equations", hit.get("id"))
        print(json.dumps({**hit, **({"page_not_certain": doubt} if doubt else {})}, indent=2, ensure_ascii=False))
        return 0

    if args.section or args.search:
        lines = (O / "paper.md").read_text().splitlines()
        # A search can expose one row without its heading. Limit the notice to the generated
        # table inside the indexed figure, leaving its transcription and any following text alone.
        table_notes = {}
        for obj in idx.get("objects", []):
            if obj["kind"] != "figure" or not (fid := obj.get("id")):
                continue
            notice = ""
            for i in range(obj["line_start"] - 1, min(len(lines), obj["line_end"])):
                if not notice:
                    if lines[i] != PGFPLOTS_INTRO and not lines[i].startswith("> **Extraction note:** Unverified pgfplots table."):
                        continue
                    if not (warning := _typed_warning(fid)):
                        break
                    notice = pgfplots_note(warning, fid)
                elif lines[i - 1].startswith("|") and not lines[i].startswith("|"):
                    break
                table_notes[i + 1] = notice

    if args.section:
        q = args.section.lower()
        secs = [s for s in idx.get("sections", []) if q in s["title"].lower()]
        if not secs:
            raise SystemExit(f"no section matching {args.section!r}")
        s = secs[0]
        for i, notice in table_notes.items():
            if lines[i - 1] == PGFPLOTS_INTRO:
                lines[i - 1] = notice
        print("\n".join(lines[s["line_start"] - 1 : s["line_end"]]))
        return 0

    if args.search:
        try:
            rx = re.compile(args.search, re.I)
        except re.error as ex:
            raise SystemExit(f"read: invalid --search regex {args.search!r}: {ex}")
        secs = idx.get("sections", [])
        hits = []
        for i, line in enumerate(lines, 1):
            if rx.search(line):
                sec = next((s["title"] for s in reversed(secs) if s["line_start"] <= i <= s["line_end"]), None)
                hit = {"line": i, "section": sec, "text": line}
                if i in table_notes and line != table_notes[i]:
                    hit["table_warning"] = table_notes[i]
                hits.append(hit)
        if args.json:
            print(json.dumps(hits[:50], indent=2, ensure_ascii=False))
        else:
            last_warning = None
            for h in hits[:40]:
                if h.get("table_warning") and h["table_warning"] != last_warning:
                    print(h["table_warning"])
                last_warning = h.get("table_warning")
                print(f"L{h['line']} [{h['section'] or '-'}]: {h['text']}")
            if len(hits) > 40:
                print(f"... ({len(hits) - 40} more matches)")
        return 0

    # Default / --index: compact map of sections & objects
    axes = plain_words.chart_warning(O, idx.get("objects", []))
    if args.json:
        if markdown_stop:
            idx.update(verdict=rep["verdict"], **details)
        if axes and axes not in idx.get("warnings", []):
            idx.setdefault("warnings", []).append(axes)
        print(json.dumps(idx, indent=2, ensure_ascii=False))
    else:
        print(f"# {idx.get('paper')} ({idx.get('arxiv_id')}) | Verdict: {rep['verdict']} ({rep['accounted']}%)")
        if markdown_stop:
            print(*notice, sep="\n")
        if axes:
            print(axes, plain_words.CHECK_AXES)
        print("## Sections")
        for s in idx.get("sections", []):
            indent = "  " * max(0, s["level"] - 1)
            print(f"{indent}- {s['title']} (L{s['line_start']}-L{s['line_end']}, {s['tokens']} tok)")
        print("\n## Objects")
        for o in idx.get("objects", []):
            part = f" -> {o['part']}" if o.get("part") else ""
            side = f" sidecars={o['sidecars']}" if o.get("sidecars") else ""
            name = o.get("number") or o.get("id")
            name = f"{name} [{o['id']}]" if o.get("id") and len(_printed(o["kind"], o.get("number"))) > 1 else name
            if o["kind"] == "figure" and o.get("page"):
                name += f" (page {o['page']} of the PDF)"
            print(f"- {o['kind']} {name} (L{o['line_start']}-L{o['line_end']}, {o['tokens']} tok){part}{side}")
        if idx.get("labels_without_page"):
            print("\n## Labels whose page of the PDF is not certain")
            for name, reason in idx["labels_without_page"].items():
                print(f"- {name}: {reason}")
    return 0


# what `doctor` says about a program that is not there: what does not work without it, and how to install it
MISSING = {
    "pymupdf4llm": "The PDF route needs this layout reader, including when a LaTeX build fails",
    "pandoc": "papers with LaTeX source cannot be converted without it; install it with `brew install pandoc` or from https://pandoc.org/installing.html",
    "poppler": "nothing can be converted without it; install poppler (`brew install poppler`, `apt install poppler-utils`)",
    "pdflatex": "papers with LaTeX source are read from their PDF instead. Of 12 test papers, 4 then pass all checks instead of 12, and 29% of the "
                "numbers in tables do not reach the table files. Install TeX Live or MacTeX (https://tug.org/texlive/)",
    "bibtex": "papers that need BibTeX have no reference list unless they bring a finished one; install TeX Live or MacTeX (https://tug.org/texlive/)",
    "xelatex": "papers written for XeLaTeX are read from their PDF instead; it is part of a full TeX Live or MacTeX",
    "lualatex": "papers written for LuaLaTeX are read from their PDF instead, or built with XeLaTeX; it is part of a full TeX Live or MacTeX",
    "biber": "papers that use biblatex have no reference list unless they bring a finished one; it is part of a full TeX Live or MacTeX",
    "gs": "papers with EPS figures are read from their PDF instead; install Ghostscript (`brew install ghostscript`, `apt install ghostscript`)",
    "tesseract": "scans cannot be read, and charts stored as images are not measured; install it (`brew install tesseract`, `apt install tesseract-ocr`)",
    "docling": "equations of papers without LaTeX source are printed from the PDF's characters, without a LaTeX version; install Docling (https://github.com/docling-project/docling) so that `docling` is on your PATH",
    "agent": "`decompose` cannot write notes; `run` and `read` work. Install one of the command-line agents claude, codex or droid",
}


def run_doctor():
    """Probe local Python deps, system binaries, TeX engines, OS sandbox, agent CLIs, and API key presence."""
    import contextlib
    import importlib
    import importlib.metadata
    import sandbox as sb_mod  # local import

    checks = []

    def add(category, name, status, required, detail):
        checks.append({
            "category": category,
            "name": name,
            "status": status,
            "required": required,
            "detail": detail,
        })

    def probe_version(exe, args=("--version",), timeout=8):
        try:
            cp = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
            lines = [ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()]
            if not lines:
                lines = [ln.strip() for ln in (cp.stderr or "").splitlines() if ln.strip()]
            ver_line = lines[0] if lines else f"exit {cp.returncode}"
            return cp.returncode == 0, ver_line[:120]
        except Exception as ex:
            return False, str(ex)

    # 1. Python runtime and core packages
    py_ok = sys.version_info >= (3, 12)
    add("python", "python>=3.12", "ok" if py_ok else "fail", True, f"{sys.version.split()[0]} ({sys.executable})")
    for pkg, mod in (
        ("pymupdf", "pymupdf"),
        ("pymupdf4llm", "pymupdf4llm.helpers.document_layout"),
        ("numpy", "numpy"),
        ("psutil", "psutil"),
        ("bibtexparser", "bibtexparser"),
        ("pylatexenc", "pylatexenc"),
        ("tiktoken", "tiktoken"),
        ("fonttools", "fontTools"),
        ("pyyaml", "yaml"),
        ("requests", "requests"),
        ("tabulate", "tabulate"),
    ):
        try:
            # A package may print a notice on import. Keep stdout usable by doctor --json.
            with contextlib.redirect_stdout(sys.stderr):
                m = importlib.import_module(mod)
            if pkg == "pymupdf4llm" and not callable(getattr(m, "parse_document", None)):
                raise ImportError(f"{mod}.parse_document is missing or not callable")
            try:
                ver = importlib.metadata.version(pkg)
            except Exception:
                ver = getattr(m, "__version__", "")
            add("python", pkg, "ok", True, str(ver)[:60] if ver else "installed")
        except Exception as ex:
            reason = MISSING.get(pkg, "A required package is unavailable")
            add("python", pkg, "fail", True, f"does not load ({ex}). {reason}. Run `pip install -e . -c constraints.txt` again.")

    # 2. Core system binaries
    pandoc = shutil.which("pandoc")
    if pandoc:
        ok_sb, ver = probe_version(pandoc, ("--sandbox", "--version"))
        add("core", "pandoc --sandbox", "ok" if ok_sb else "fail", True, f"{pandoc} ({ver})")
    else:
        add("core", "pandoc --sandbox", "fail", True, f"not found: {MISSING['pandoc']}")

    for exe, args in (("pdftotext", ("-v",)), ("pdftoppm", ("-v",)), ("pdfinfo", ("-v",))):
        p = shutil.which(exe)
        if p:
            _, ver = probe_version(p, args)
            add("core", exe, "ok", True, f"{p} ({ver})")
        else:
            add("core", exe, "fail", True, f"not found: {MISSING['poppler']}")

    # 3. TeX engines and bibliography tools (pdflatex/bibtex required for TeX route; xelatex/lualatex/biber optional)
    for exe, req in (("pdflatex", True), ("bibtex", True), ("xelatex", False), ("lualatex", False), ("biber", False)):
        p = shutil.which(exe)
        if p:
            starts, ver = probe_version(p, ("--version",))
            if starts:
                add("tex", exe, "ok", req, f"{p} ({ver})")
            else:
                add("tex", exe, "fail" if req else "warn", req, f"{p} is installed but does not start: {ver}")
        else:
            add("tex", exe, "fail" if req else "warn", req, f"not found: {MISSING[exe]}")

    gs = shutil.which("gs")
    if gs:
        version = probe_version(gs, ("--version",))[1]
        packaged = str(pathlib.Path(gs).resolve()).startswith("/usr/bin/") and shutil.which("dpkg-query")
        package = probe_version("dpkg-query", ("-W", "-f=${Version}", "ghostscript"))[1] if packaged else ""
        flaw = build_mod.ghostscript_flaw(version, package)
        add("optional", "gs", "warn" if flaw else "ok", False, f"{gs} ({package or version})" + (f": {flaw}" if flaw else ""))
    else:
        add("optional", "gs", "warn", False, f"not found: {MISSING['gs']}")

    # 4. Optional OCR and PDF-layout extras
    tess = shutil.which("tesseract")
    if tess:
        _, ver = probe_version(tess, ("--version",))
        add("optional", "tesseract", "ok", False, f"{tess} ({ver})")
    else:
        add("optional", "tesseract", "warn", False, f"not found: {MISSING['tesseract']}")

    docling_env = os.environ.get("PAPER_EXTRACT_DOCLING", "")
    docling_path = None
    if docling_env.lower() == "off":
        add("optional", "docling", "warn", False, "switched off by the environment variable PAPER_EXTRACT_DOCLING=off")
    else:
        for cand in (docling_env, shutil.which("docling"), str(pathlib.Path.home() / "miniconda3/bin/docling")):
            if cand and pathlib.Path(cand).exists():
                docling_path = cand
                break
        if docling_path:
            add("optional", "docling", "ok", False, docling_path)
        else:
            add("optional", "docling", "warn", False, f"not found: {MISSING['docling']}")

    # 5. OS sandbox backend
    active_sb = sb_mod.resolve_backend("auto")
    sb_detail = (f"LaTeX and agents run in the {active_sb} sandbox" if active_sb != "none" else
                 "none on this computer: LaTeX and agents can read your files, so convert only papers you trust. macOS has a sandbox built in")
    add("sandbox", "os-sandbox", "ok" if active_sb != "none" else "warn", False, sb_detail)

    # 6. Headless agent CLIs (for decompose / --audit / raster readers)
    found_agents = []
    for name in ("droid", "claude", "codex"):
        p = shutil.which(name) or (str(pathlib.Path.home() / f".local/bin/{name}") if (pathlib.Path.home() / f".local/bin/{name}").exists() else None)
        if p:
            found_agents.append(f"{name}={p}")
    custom_agent = os.environ.get("PAPER_EXTRACT_AGENT")
    if custom_agent:
        found_agents.append("PAPER_EXTRACT_AGENT=set")
    add("agents", "headless-agent-cli", "ok" if found_agents else "warn", False, ", ".join(found_agents) if found_agents else f"none found: {MISSING['agent']}")

    # 7. API credentials (presence only; never read or echo secret values)
    or_set = bool(os.environ.get("OPENROUTER_API_KEY"))
    add("credentials", "OPENROUTER_API_KEY", "ok" if or_set else "warn", False, "set" if or_set else "not set: `extract` cannot run without it, everything else can. "
        "Set it to an API key from https://openrouter.ai/keys; `extract` calls a paid model")

    # 8. Converted papers, when there are any
    c_root = corpus_mod.papers_root(REPO)
    c_count = sum(1 for p in c_root.iterdir() if p.is_dir() and (p / "out/paper.md").exists()) if c_root.is_dir() else 0
    if c_count:
        add("papers", "converted papers", "ok", False, f"{c_count} in {c_root}")

    failed_req = [c["name"] for c in checks if c["required"] and c["status"] != "ok"]
    warnings = [c["name"] for c in checks if not c["required"] and c["status"] != "ok"]
    return {
        "ok": not failed_req,
        "failed_required": failed_req,
        "warnings": warnings,
        "checks": checks,
    }


def cmd_doctor(args):
    rep = run_doctor()
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        for c in rep["checks"]:
            tag = {"ok": " ok ", "warn": "warn", "fail": "FAIL"}[c["status"]]
            req = "req" if c["required"] else "opt"
            print(f"[{tag}] ({req}) {c['category']:11s} {c['name']:20s} {c['detail']}")
        print(f"\nDoctor: {'PASS' if rep['ok'] else 'FAIL'} (required_failures={len(rep['failed_required'])}, optional_warnings={len(rep['warnings'])})")
    return 0 if rep["ok"] else 1

def main(argv=None):
    ap = argparse.ArgumentParser(prog="paper-extract", description="Verified research paper extraction CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run deterministic extraction + validation on any paper")
    p_run.add_argument("input", help="arXiv ID or URL, DOI with a doi: prefix, DOI link, direct PDF URL, "
                                     "local PDF path, or existing paper directory")
    p_run.add_argument("--out", help="Root for new paper folders. The default is papers/ in the checkout "
                                     "for an editable install or in site-packages for a wheel. If you set "
                                     "PAPER_EXTRACT_CORPUS, the default is that folder or its papers/ "
                                     "subfolder if one exists. Existing paper directories with raw/paper.pdf "
                                     "are reused in place unless you pass --dir.")
    p_run.add_argument("--dir", help="Explicit output paper directory")
    p_run.add_argument("--route", choices=("auto", "pdf", "tex"), default="auto")
    p_run.add_argument("--ocr", choices=("auto", "force", "off"), default="auto",
                       help="OCR pre-pass mode (auto: image-only scans; force: re-OCR scan images; off: skip)")
    p_run.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    p_run.set_defaults(func=cmd_run)

    p_wl = sub.add_parser("worklist", help="List remaining agent/ files and validation issues for a paper")
    p_wl.add_argument("paper_dir", help="Path to paper directory")
    p_wl.add_argument("--json", action="store_true")
    p_wl.set_defaults(func=cmd_worklist)

    p_dec = sub.add_parser("decompose", help="End-to-end extraction + headless agent authoring + validation loop")
    p_dec.add_argument("input", help="arXiv ID or URL, DOI with a doi: prefix, DOI link, direct PDF URL, "
                                     "local PDF path, or existing paper directory")
    p_dec.add_argument("--out", help="Root for new paper folders. The default is papers/ in the checkout "
                                     "for an editable install or in site-packages for a wheel. If you set "
                                     "PAPER_EXTRACT_CORPUS, the default is that folder or its papers/ "
                                     "subfolder if one exists. Existing paper directories with raw/paper.pdf "
                                     "are reused in place unless you pass --dir.")
    p_dec.add_argument("--dir", help="Explicit output paper directory")
    p_dec.add_argument("--route", choices=("auto", "pdf", "tex"), default="auto")
    p_dec.add_argument("--ocr", choices=("auto", "force", "off"), default="auto",
                       help="OCR pre-pass mode (auto: image-only scans; force: re-OCR scan images; off: skip)")
    p_dec.add_argument("--max-rounds", type=int, default=3, help="Max agent authoring/fix rounds (default: 3)")
    p_dec.add_argument("--agent", choices=("auto", "droid", "claude", "codex"), default="auto",
                       help="Headless agent CLI to use (default: auto: tries droid, claude, codex)")
    p_dec.add_argument("--agent-cmd", help="Override headless agent command (supports {prompt_file}, {paper_dir})")
    p_dec.add_argument("--model", help="Optional model ID passed to the headless agent CLI")
    p_dec.add_argument("--no-auto-readers", action="store_true", help="Do not auto-run dual-model raster chart readers before authoring")
    p_dec.add_argument("--skip-agent", action="store_true", help="Run deterministic stages only")
    p_dec.add_argument("--audit", action="store_true",
                       help="Run focused independent reviewer passes (figures, tables, claims) after PASS")
    p_dec.add_argument("--audit-focus", default=None,
                       help="Comma-separated subset of audit focuses (figures,tables,claims or all); implies --audit")
    p_dec.add_argument("--audit-agent", choices=("auto", "droid", "claude", "codex"), default=None,
                       help="Optional independent headless agent CLI for audit passes (defaults to --agent)")
    p_dec.add_argument("--audit-model", default=None,
                       help="Optional model ID for audit passes (defaults to --model)")
    p_dec.add_argument("--sandbox", choices=("auto", "seatbelt", "docker", "none"), default=None,
                       help="OS sandbox backend for agent workers (default: PAPER_EXTRACT_SANDBOX, else auto: seatbelt on macOS, docker if configured)")
    p_dec.add_argument("--json", action="store_true")
    p_dec.set_defaults(func=cmd_decompose)

    p_rd = sub.add_parser("read", help="Agent-friendly reader for verified paper bundles")
    p_rd.add_argument("paper_dir", help="Path to extracted paper directory")
    p_rd.add_argument("--status", action="store_true", help="Show verdict, accounting %%, token counts")
    p_rd.add_argument("--index", action="store_true", help="Show section and object index (default)")
    p_rd.add_argument("--slim", action="store_true", help="Print paper.slim.md")
    p_rd.add_argument("--part", help="Print parts/<id>.md")
    p_rd.add_argument("--figure", help="Print a figure's transcription, its data JSON and the values measured in it (all of them are in out/charts/<id>.csv and .json)")
    p_rd.add_argument("--table", help="Print table Markdown and CSV sidecar")
    p_rd.add_argument("--equation", help="Print equation JSON entry by id or number")
    p_rd.add_argument("--section", help="Print first section whose heading matches query")
    p_rd.add_argument("--search", help="Regex search across paper.md with section labels")
    p_rd.add_argument("--json", action="store_true")
    p_rd.set_defaults(func=cmd_read)

    import extract_table as extract_table_mod  # noqa: E402
    p_ext = sub.add_parser(
        "extract",
        help="Multi-paper schema extraction over verified bundles with deterministic verbatim-quote verification",
    )
    extract_table_mod.add_extract_args(p_ext)
    p_ext.set_defaults(func=extract_table_mod.run_cli)

    p_doc = sub.add_parser("doctor", help="Check Python packages, system binaries, TeX engines, OS sandbox, and agent CLIs")
    p_doc.add_argument("--json", action="store_true", help="Print machine-readable JSON diagnostics")
    p_doc.set_defaults(func=cmd_doctor)

    args = ap.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
