"""Tests of the checks that compare tables, scans and agent-written numbers with the paper, and of paper folder naming.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_source_checks.py
"""
import argparse
import contextlib
import csv
import hashlib
import inspect
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

import numpy as np
import pymupdf

HARNESS = pathlib.Path(__file__).resolve().parent.parent
REPO = HARNESS.parent
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests")]
import agentnums  # noqa: E402
import build_tex  # noqa: E402
import chart_points  # noqa: E402
import chart_values  # noqa: E402
from test_chart_drawings import TESTS as CHART_DRAWINGS  # noqa: E402
import cli as cli_mod  # noqa: E402
import extract_table  # noqa: E402
import fetch  # noqa: E402
import glyphs  # noqa: E402
import meaning  # noqa: E402
import noterefs  # noqa: E402
import raster_chart  # noqa: E402
import scan  # noqa: E402
import tablecheck  # noqa: E402
from needs import FAILED, PAPERS, SKIPPED, Skip, attempt, can_run, restored, summary  # noqa: E402
from numtrace import Pool, parse  # noqa: E402
from texmath import cell_to_text, tex_to_text  # noqa: E402
from views import VALUES_LINK, Views, link_values, without_explanations  # noqa: E402

PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable


def clone(pid, folder):
    if not restored(pid):
        raise Skip(pid)
    shutil.copytree(PAPERS / pid, folder / pid)
    return folder / pid


def validate(P, env=None):
    """(exit code, verdict line, whole report) of one validator run."""
    cp = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True, env=env)
    assert "**Verdict:" in cp.stdout, cp.stdout + cp.stderr
    return cp.returncode, next(l for l in cp.stdout.splitlines() if l.startswith("**Verdict:")), (P / "out/validation_report.md").read_text()


def replace_once(path, old, new):
    text = path.read_text()
    assert text.count(old) >= 1, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1))


def _pdf(path, text):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()


def test_paper_folders(td):
    """Two different files with one name get two folders, and a folder never takes a second paper."""
    (td / "a").mkdir(); (td / "b").mkdir()
    one, two, root = td / "a/paper.pdf", td / "b/paper.pdf", td / "papers"
    _pdf(one, "The first paper"); _pdf(two, "The second paper")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        d1 = fetch.resolve_paper_dir(fetch.resolve_input(str(one)), root)
        fetch.main(str(one), d1)
        d2 = fetch.resolve_paper_dir(fetch.resolve_input(str(two)), root)
        assert d1 == root / "paper" and d2 != d1 and d2.name.startswith("paper-"), (d1, d2)
        fetch.main(str(two), d2)
        assert fetch.resolve_paper_dir(fetch.resolve_input(str(one)), root) == d1
        try:
            fetch.main(str(two), d1)
        except SystemExit as ex:
            assert "already holds a different paper" in str(ex), ex
        else:
            raise AssertionError("a second paper was accepted into the first one's folder")
    assert "first paper" in pymupdf.open(d1 / "raw/paper.pdf")[0].get_text()
    assert "second paper" in pymupdf.open(d2 / "raw/paper.pdf")[0].get_text()


def test_folder_of_another_source(td):
    """An arXiv ID, an address and a local file each see that a folder holds one of the others."""
    def held(folder, meta, spec):
        raw = td / folder / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        if not (raw / "paper.pdf").exists():
            _pdf(raw / "paper.pdf", folder)
        (raw / "metadata.json").write_text(json.dumps(dict(meta, title="Held")))
        return fetch.held_paper_conflict(fetch.resolve_input(spec), td / folder)

    arxiv, url = {"id": "1706.03762v7"}, "https://example.org/papers/1706.03762.pdf"
    assert held("1706.03762", arxiv, "1706.03762") is None and held("1706.03762", arxiv, "1706.03762v5") == "Held"
    assert held("1706.03762", arxiv, url) == "Held", "an address was accepted into the folder of an arXiv paper"
    assert held("1706.03762", dict(arxiv, requested_url=url), url) is None
    assert held("1706.03762", {"id": "1706.03762", "source_type": "url_pdf", "source_url": url, "requested_url": url}, "1706.03762") == "Held"
    assert held("attention", dict(arxiv, requested_url="https://example.org/attention"), "2305.18290") == "Held"
    assert held("attention", arxiv, "https://example.org/attention") is None        # fetched before the address was kept


ROWS = [["Method", "Recall", "Precision", "Steps"], ["Alpha", "71.4", "80.2", "1200"], ["Beta", "73.9", "82.5", "1450"],
        ["Gamma", "75.1", "", "1700"], ["Delta", "78.6", "88.3", "1950"], ["Epsilon", "79.8", "90.7", "2300"]]


def _table_paper(folder, rows, csv_rows=None):
    """Write one table's CSV and Markdown the way the assembler does; the page always prints ROWS."""
    O = folder / "out"
    for sub in ("tables", "parts"):
        (O / sub).mkdir(parents=True, exist_ok=True)
    with open(O / "tables/table01.csv", "w", newline="") as fh:
        csv.writer(fh).writerows(csv_rows or rows)
    md = "\n".join("| " + " | ".join(r) + " |" for r in rows[:1] + [["---"] * len(rows[0])] + rows[1:])
    (O / "parts/table01.md").write_text(md + "\n")
    (O / "paper.md").write_text(f"# A paper\n\n**Table 1.** Results\n\n{md}\n")
    doc = pymupdf.open()
    page = doc.new_page()
    for i, r in enumerate(ROWS):
        for x, cell in zip((72, 180, 290, 400), r):
            page.insert_text((x, 100 + 18 * i), cell, fontsize=10)
    return tablecheck.run(O, {"tables": [{"id": "table01", "page": "1"}]}, doc)


def test_table_rows(td):
    """Same numbers in other cells: a bag of numbers cannot see it, the printed rows can."""
    def edited(change):
        rows = [list(r) for r in ROWS]
        change(rows)
        return rows

    def swap(a, b):
        def change(rows):
            (r1, c1), (r2, c2) = a, b
            rows[r1][c1], rows[r2][c2] = rows[r2][c2], rows[r1][c1]
        return change

    lines, failures, warnings = _table_paper(td, ROWS)
    assert not failures and not warnings and any("5/5" in l for l in lines), lines
    for what, change in (("two cells of one row swapped", swap((1, 1), (1, 2))), ("two cells of one column swapped", swap((1, 1), (2, 1))),
                         ("two row labels swapped", swap((1, 0), (2, 0))), ("a value moved into the empty cell beside it", swap((3, 2), (3, 3))),
                         ("one digit changed", lambda rows: rows[4].__setitem__(1, "76.8"))):
        lines, failures, _ = _table_paper(td, edited(change))
        assert "table rows differ from the page" in failures, (what, lines)
    lines, failures, _ = _table_paper(td, ROWS, csv_rows=edited(swap((1, 1), (2, 1))))
    assert "table cells differ between CSV and Markdown" in failures, lines


def test_table_beside_text(td):
    """The other column's words on a row's line are not its label, and a | after a backtick stays in its cell."""
    doc = pymupdf.open()
    page = doc.new_page()
    left = ["the beta release of", "alpha was reported by", "delta and by gamma", "in a note on epsilon", "and later on beta"]
    for i, (words, r) in enumerate(zip(left, ROWS[1:])):
        page.insert_text((72, 100 + 18 * i), words, fontsize=10)
        for x, cell in zip((320, 380, 440, 500), r):
            page.insert_text((x, 100 + 18 * i), cell, fontsize=10)
    res = tablecheck.check_table(ROWS, [tablecheck.PageNumbers(page)])
    assert res["checked"] == 5 and not res["wrong"] and not res["columns"], res
    swapped = [list(r) for r in ROWS]
    swapped[1][0], swapped[2][0] = swapped[2][0], swapped[1][0]
    assert len(tablecheck.check_table(swapped, [tablecheck.PageNumbers(page)])["wrong"]) == 2
    assert tablecheck.split_row(r"| Mark ` or \| | 1 | `a\|b` |") == ["Mark ` or |", "1", "`a|b`"]


def test_formula_row_labels(td):
    """H₂ is printed as H with a small lowered 2, which must not make it the label of the row for H."""
    rows = [["Species", "Rate", "Share"], ["H", "4.10", "0.62"], ["H₂", "7.25", "0.11"], ["H₂O", "5.45", "0.08"], ["O", "1.90", "0.03"]]
    page = pymupdf.open().new_page()
    for i, (name, *values) in enumerate(rows[1:]):
        x, y = 100, 100 + 18 * i
        for c in name:
            size, dy = (7, 2) if c == "₂" else (10, 0)
            page.insert_text((x, y + dy), c.replace("₂", "2"), fontsize=size)
            x += pymupdf.get_text_length(c.replace("₂", "2"), fontsize=size)
        for x, v in zip((200, 260), values):
            page.insert_text((x, y), v, fontsize=10)
    nums = tablecheck.PageNumbers(page)
    res = tablecheck.check_table(rows, [nums])
    assert res["checked"] == 4 and not res["wrong"], res
    rows[1][0], rows[2][0] = rows[2][0], rows[1][0]
    assert tablecheck.check_table(rows, [nums])["wrong"], "swapped labels of H and H₂ were accepted"


FIRST_RUN_TEX = r"""
\documentclass{article}
\usepackage[margin=1in]{geometry}
\usepackage{amsmath,graphicx,longtable,tikz}
\newcommand{\extraction}{yield}
\newcommand{\panel}{board}
\newcommand{\printed}{typeset}
\DeclareMathOperator{\image}{im}
\def\keywords#1{\date{\textbf{Key words.} #1}}
\title{A Catalogue of Small Rivers}
\author{Ada Brook\thanks{Work done at the Water Institute.}}
\date{}
\keywords{rivers -- gauges -- calibration of weirs}
\begin{document}
\maketitle
\begin{abstract}
We measure the flow of many small rivers over one season and list every gauge reading in full.
\end{abstract}
\section{Model}
The \extraction{} of a river follows its slope, as each \panel{} of Figure~\ref{fig:two} shows with \printed{} labels.
\begin{equation}
q = a \sqrt{s} + b_{\text{rain}}
\label{eq:flow}
\end{equation}
Equation~\ref{eq:flow} holds for every river that we visited between March and October of the same year.
\begin{equation*}
\image(f) = V
\end{equation*}

The yearly mean of every gauge that we read in spring $\int_{0}^{T}$ outweighs $\int_{0}^{S}$ the mean of the same gauge read again in autumn.

The yearly mean of every gauge that we read in spring is near the mean of the same gauge read again in autumn.
\begin{figure}[h]
\begin{tabular}{cc}
\textsf{muddy channel} & \textsf{rocky channel} \\
\includegraphics[width=0.4\textwidth]{left.pdf} &
\includegraphics[width=0.4\textwidth]{right.pdf}
\end{tabular}
\caption{Flow against slope for shallow rivers (left) and deep rivers (right).}
\label{fig:two}
\end{figure}
\begin{figure}[h]
\begin{tikzpicture}
\draw (0,0) -- (2,1) node[right] {weir};
\end{tikzpicture}
\caption{The weir used for calibration.}
\end{figure}
\section{Readings}
\begin{longtable}{lrrr}
@@HEAD@@
{\bfseries Mark} ` or $|$ & \underline{1.5} & \bfseries 2.5 & \ensuremath{3.5} \\
@@ROWS@@
\hline
\end{longtable}
Readings from the last week agree with the readings from the first week to within the error of the gauge.

The yearly mean of every gauge that we read in spring $\int_{0}^{T}$ outweighs $\int_{0}^{S}$ the mean of the same gauge read again in autumn.
\end{document}
"""


LONG_HEADS = {
    "a caption on every page": r"""\caption{Every gauge reading of the season.}\\
\hline
Gauge & Depth & Speed & Flow \\
\hline
\endhead""",
    "a continued line": r"""\caption{Every gauge reading of the season.}\\
\hline
Gauge & Depth & Speed & Flow \\
\hline
\endfirsthead
\multicolumn{4}{l}{{\bfseries \tablename\ \thetable{} -- continued from previous page}} \\
\hline
Gauge & Depth & Speed & Flow \\
\hline
\endhead
\hline \multicolumn{4}{r}{Continued on next page} \\
\endfoot
\hline
\endlastfoot"""}


def test_first_run(td):
    """A new paper with no agent files passes: what the assembler writes itself is not read as invented text."""
    for k, (what, head) in enumerate(LONG_HEADS.items()):
        P = td / str(k) / "2401.00001"
        src = P / "raw/src"
        src.mkdir(parents=True)
        names = ("Alder", "Birch", "Cedar", "Dogwood", "Elder", "Fir")
        rows = "\n".join(rf"{names[n % 6]} {n} & {1 + (n * 37 % 89) / 10:.1f} & {2 + (n * 53 % 97) / 10:.1f} & {100 + n * 71 % 883} \\" for n in range(110))
        (src / "main.tex").write_text(FIRST_RUN_TEX.replace("@@HEAD@@", head).replace("@@ROWS@@", rows))
        for name, words in (("left", "shallow slope"), ("right", "deep slope")):
            doc = pymupdf.open()
            page = doc.new_page(width=200, height=150)
            for end in ((180, 130), (20, 20), (170, 40)):
                page.draw_line((20, 130), end)
            page.insert_text((60, 145), words, fontsize=9)
            writer = pymupdf.TextWriter(page.rect)      # c^S, on one line of the file
            _, at = writer.append((60, 60), "c", fontsize=12)
            writer.append((at.x, at.y - 5), "S", fontsize=7)
            writer.write_text(page)
            doc.save(str(src / f"{name}.pdf"))
        (P / "raw/metadata.json").write_text(json.dumps({
            "id": "2401.00001v1", "title": "A catalogue of small rivers", "authors": ["Ada Brook"], "published": "2024-01-02T00:00:00Z",
            "updated": "2024-01-02T00:00:00Z", "abstract": "", "categories": ["physics.geo-ph"], "comment": "3 printed figures"}))
        for _ in range(3):
            cp = subprocess.run(["pdflatex", "-interaction=nonstopmode", f"-output-directory={P.parent}", "main.tex"], cwd=src, capture_output=True, text=True)
        assert cp.returncode == 0, cp.stdout[-2000:]
        shutil.copy(P.parent / "main.pdf", P / "raw/paper.pdf")
        assert len(pymupdf.open(P / "raw/paper.pdf")) >= 4
        with contextlib.redirect_stdout(io.StringIO()):
            res = cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
        report = (P / "out/validation_report.md").read_text()
        assert res["verdict"] == "PASS" and "111/111" in report, (what, res["failures"], report[:7000])
        md = (P / "out/paper.md").read_text()
        for printed in ("**Key words (as printed):** rivers", "- around the panels (typed in the LaTeX): muddy channel rocky channel", "c^{S}"):
            assert printed in md, (printed, md[:5000])
        at = md.rindex("∫_0^T outweighs ∫_0^S ")
        assert at != md.index("∫_0^T outweighs ∫_0^S "), md[:5000]
        (P / "out/paper.md").write_text(md[:at] + md[at + len("∫_0^T outweighs ∫_0^S "):])
        assert "unaccounted text" in validate(P)[1], "words deleted from one copy of a passage were found in the other"
        (P / "out/paper.md").write_text(md.replace("| Gauge | Depth | Speed | Flow |", "| | | | |"))
        assert "unaccounted text" in validate(P)[1], "a deleted column header was excused as one of its repeats"
    with contextlib.redirect_stdout(io.StringIO()):
        res = cli_mod.run_pipeline(str(P), route="pdf", ocr="off", quiet=True)
    wrong = {"inserted/ungrounded text", "LaTeX left in the text", "table rows differ from the page"} & set(res["failures"])
    assert not wrong, (wrong, (P / "out/validation_report.md").read_text()[:7000])


def test_crash_leaves_no_old_report(td):
    """After a validator crash there is no report of the last run with its PASS, but one that says what stopped, also when validate.py was started alone."""
    P = clone("2611.34624", td)
    (P / "work/manifest.json").write_text("{")
    cp = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True)
    assert cp.returncode and "**Verdict: FAIL**" in cp.stdout, cp.stdout
    report = (P / "out/validation_report.md").read_text()
    assert cli_mod._parse_report(P)["verdict"] == "FAIL" and "stopped in stage 6 validate" in report and "nothing in it has been checked" in report, report


def test_missing_chart_reading(td):
    """Line segments with no chart reading to compare them with are a listed failure, not a crash."""
    (td / "agent/figures").mkdir(parents=True)
    (td / "agent/figures/fig3.md").write_text("| Panel | Head |\n")
    line, ok = meaning._check_segments(td, 3, "fig3", {"panels": [{"source_file": "vis/lines.pdf", "segments": [{}, {}]}]})
    assert not ok and "2 line segments" in line and "`work/charts/lines.json` is missing" in line, line


def test_published_text(td):
    """Edits to paper.md that leave the agent's own files alone, words added to an appendix, and no files left behind."""
    P = clone("2611.34624", td)
    tmp = td / "scratch"
    tmp.mkdir()
    code, verdict, report = validate(P, dict(os.environ, TMPDIR=str(tmp)))
    assert code == 0 and "PASS" in verdict, verdict       # the paper links to addresses it does not print
    left = [f.name for f in tmp.iterdir() if f.name != "data-gym-cache"]        # the token counter's own download cache
    assert not left, f"left behind: {left[:5]}"
    saved = (P / "out/paper.md").read_text()
    at = saved.index("\n## A Appendix")
    para = next(p for p in saved[at:].split("\n\n")[1:] if len(p) > 200 and p[0].isalpha() and "|" not in p and "`" not in p)
    (P / "out/paper.md").write_text(saved.replace(para, para + " Further unrelated experiments never confirmed these wholly invented findings.", 1))
    code, verdict, _ = validate(P)
    assert code != 0, "a sentence added to the appendix was not caught"
    overview = next(l for l in (P / "agent/overview.md").read_text().splitlines() if len(l) > 80)
    (P / "out/paper.md").write_text(saved.replace(overview, overview[:40] + overview[60:], 1))
    code, verdict, _ = validate(P)
    assert "agent text differs from paper.md" in verdict, verdict


def test_labelled_text_is_not_evidence(td):
    """Every way a label is written hides its own text and nothing after it."""
    label = "Explanation added during extraction (not paper text)"
    for hidden in (f"*{label}:*\n\n- `x`: secret\n  secret\n", f"**{label}** secret\n", f"*{label}:* secret\n",
                   f"> **{label}** secret\n> secret\n", f"> **Extraction note:** secret\n> secret\n",
                   f"*{label}*\n\nsecret line\nsecret line\n", f"*{label}:*\n\n*Crop: secret*\n\n- `x`: secret\n"):
        text = f"before\n\n{hidden}\nafter\n\n- paper list\n"
        got = without_explanations(text)
        assert "secret" not in got and got.split() == ["before", "after", "-", "paper", "list"], (hidden, got)
        assert got.count("\n") == text.count("\n"), hidden
    assert without_explanations(f"kept **{label}** secret").strip() == "kept"
    assert without_explanations("The extraction note is paper text.\n") == "The extraction note is paper text.\n"


def _automatic_equations(td, pid):
    raw, archive = PAPERS / pid / "raw", PAPERS.parent / "docling_formulas.json"
    if not (raw / "paper.pdf").is_file():
        raise Skip(pid)
    if not can_run(archive.is_file(), "automatic equation attribution", "needs docling_formulas.json from the corpus"):
        return
    P = td / pid
    shutil.copytree(raw, P / "raw")
    cache = P / "work/docling/formulas.json"
    cache.parent.mkdir(parents=True)
    record = json.loads(archive.read_text())[pid]
    cache.write_text(json.dumps(record, indent=1, ensure_ascii=False))
    # Only the PDF assembly and the normal validator are needed. The cache supplies every proposal.
    env = dict(os.environ, PAPER_EXTRACT_DOCLING=str(td / "no-executable"))
    subprocess.run([PY, "-B", str(HARNESS / "assemble_pdf.py"), str(P)], env=env, check=True)
    equations = json.loads((P / "out/equations.json").read_text())
    lines = (P / "out/paper.md").read_text().splitlines()
    objects = {o["id"]: o for o in json.loads((P / "out/index.json").read_text())["objects"] if o["kind"] == "equation"}
    return P, record, equations, lines, objects


def test_automatic_equation_attribution(td):
    """The PDF route publishes three checked proposals, two with repairs. Their attribution must survive validation."""
    if not (case := _automatic_equations(td, "2611.32084")):
        return
    P, record, equations, lines, objects = case
    assert [len(e["proposal_check"]["repairs"]) for e in equations] == [1, 0, 2]
    for e in equations:
        note = lines[objects[e["id"]]["line_end"] - 1]
        assert e["rendering"] == "proposal" and e["proposal_check"]["status"] == "match"
        assert record["engine"] in note and e["crop"] in note and all(r in note for r in e["proposal_check"]["repairs"])
    rc, verdict, _ = validate(P)
    assert rc == 0 and "**Verdict: PASS**" in verdict, verdict


def test_rejected_equation_attribution(td):
    """A rejected proposal supplies the diagnostic. The printed display supplies the formula in both views."""
    import eqlayout
    from safetext import esc

    if not (case := _automatic_equations(td, "2611.34798")):
        return
    P, record, equations, lines, objects = case
    assert len(record["formulas"]) == 36
    e, obj = equations[31], objects["eq32"]
    check = e["proposal_check"]
    assert e["id"] == "eq32" and e["page"] == "34" and e["rendering"] == "layout"
    assert check["status"] == "mismatch" and not check["ok"] and not e["glyphs_unmapped"]
    assert any(k.startswith("word «") for k in check["missing"]) and check["extra"]
    display = lines[obj["line_start"] - 1:obj["line_end"]]
    with pymupdf.open(P / "raw/paper.pdf") as doc:
        formula = eqlayout.layout(doc[33], pymupdf.Rect(e["bbox"]) + (-1, -1, 1, 1)).strip()
    assert display[2:5] == ["```text", formula, "```"] and meaning.glyph_check(formula, e["glyphs_checked"])[0]
    assert "\n".join(display) in (P / "out/paper.slim.md").read_text()
    note = display[-1]
    assert record["engine"] in note and "did not match the PDF glyphs" in note and e["crop"] in note
    assert all(esc(json.dumps(check[key], ensure_ascii=False)) in note for key in ("missing", "extra"))
    rc, verdict, report = validate(P)
    assert rc == 0 and "**Verdict: PASS**" in verdict, verdict
    assert "- eq32: automatic rendering (no agent block): OK" in report


def test_added_words(td):
    """Words added to a paragraph's end, a caption, a footnote or a reference are named; the harness's own labels are not."""
    P = clone("1512.03385", td)
    assert "inserted/ungrounded text" not in validate(P)[1]
    md = P / "out/paper.md"
    lines = md.read_text().split("\n")
    import hashlib
    at = {what: next(i for i, l in enumerate(lines) if test(l)) for what, test in {
        "paragraph end": lambda l: hashlib.sha256(l.encode()).hexdigest() ==
                         "8e0c676fa4202ccc030a44ad39b3e33f5bccd342f613ca861f2b8fadc751629e",
        "one word": lambda l: hashlib.sha256(l.encode()).hexdigest() ==
                    "d8b1785d81bfcd94f100a408a981a92e77eff533c327f2890d91619980e26ac1",
        "caption": lambda l: l.startswith("**Figure 2.**"), "footnote": lambda l: "[footnote:" in l,
        "reference": lambda l: l.startswith("- **[21]**")}.items()}
    lines[at["paragraph end"]] += " Later replications quietly abandoned everything."
    lines[at["one word"]] = lines[at["one word"]].replace("able to start", "able to belatedly start")
    lines[at["caption"]] += " Reproduced from Schmidhuber."
    lines[at["footnote"]] = lines[at["footnote"]].replace("[footnote: ", "[footnote: Unofficially ", 1)
    lines[at["reference"]] += " Retracted."
    lines[at["one word"]] += " mathcalF"          # a command name glued to its argument
    md.write_text("\n".join(lines))
    _, verdict, report = validate(P)
    assert "inserted/ungrounded text" in verdict and "LaTeX left in the text" in verdict, verdict
    for what, word in (("paragraph end", "abandoned"), ("one word", "belatedly"), ("caption", "schmidhuber"),
                       ("footnote", "unofficially"), ("reference", "retracted")):
        assert any(l.startswith(f"  - L{at[what] + 1}: ") and word in l for l in report.splitlines()), (what, report[:6000])


def test_tex_leftovers(td):
    """TeX that prints nothing, or only its argument, leaves none of its own spelling in the text."""
    assert cell_to_text(r"\baselineskip=11pt We study") == "We study" and cell_to_text(r"\parindent 0pt\parskip=2pt plus 1pt Text") == "Text"
    assert "in total" in cell_to_text(r"\parskip in total"), "words after a length that sets nothing were dropped"
    assert tex_to_text(r"\mathord{\sim} 0.1") == tex_to_text(r"{\sim} 0.1") and "math" not in tex_to_text(r"x \mathrel{=} y")
    assert tex_to_text(r"\binom{n}{k} p^k").startswith("C(n, k)")
    assert cell_to_text(r"{\bfseries Ours} & \itshape\underline{0.5} & \textsf{x}") == "Ours & 0.5 & x"
    # an operator name takes the whole fraction, whatever stands between them, and is never glued to its argument
    for tex, text in ((r"\log\!\frac{ab}{c}\,di", "log(ab/c) di"), (r"\log_2\frac{a}{b}", "log_2(a/b)"), (r"\log x\frac{a}{b}", "log xa/b"),
                      (r"\log\bar{C}", "log C̄"), (r"\max_{i}\ell_i", "max_i ℓ_i"), (r"\operatorname{rank}\frac{a}{b}", "rank(a/b)"),
                      (r"\alpha\operatorname*{argmax}_x f", "α argmax_x f")):
        assert tex_to_text(tex) == text, (tex, tex_to_text(tex))

    assert tex_to_text(r"q\in{\cal M}\subset\cal{S}") == "q∈ℳ⊂𝒮", tex_to_text(r"q\in{\cal M}\subset\cal{S}")
    assert tex_to_text(r"a \xrightarrow{k} b") == "a →^k b" and tex_to_text(r"\xrightarrow[n\to\infty]{d} X") == "→^d_{n→∞} X"

    for sub in ("raw/src", "build", "work"):
        (td / sub).mkdir(parents=True)
    (td / "raw/src/main.tex").write_text(r"""
\documentclass{article}
\usepackage{natbib}
\usepackage[version=4]{mhchem}
\def\harbortime{\tau_{\rm tide}}
\newcommand{\Vs}{V_{\!s}}
\newcommand{\of}[1]{f_{#1}}
\title{Ice}
\author{A. Smith}
\begin{document}
\maketitle
\begin{abstract}
\baselineskip=11pt
We study ice.
\end{abstract}
\section{Rates}
The rate $\partial\Vs/\partial t$ and $\alpha\of{x}$ follow \citep{brown}. A \text{plain $u_\text{max}$ aside} ends.
\begin{multline*}
x_\text{max} = \underbrace{a}_\text{growth of $y_w$} \\[2pt] + \text{melt}
\end{multline*}
\begin{table}
\caption{Energies.}
\begin{tabular}{ll}
Ice & Energy \\
Water & 4800 \citep{brown} \\
\end{tabular}
\end{table}
Ions such as \ce{H2+}, \ce{CH5+}, \ce{C++}, \ce{H-} and \ce{SO4^{2-}} form. First $a=\harbortime$ holds.
\def\harbortime{t_{\rm tide}}
Then $b=\harbortime$ holds, {\renewcommand{\harbortime}{s_0} here $c=\harbortime$,} and after it $d=\harbortime$.
\end{document}
""")
    (td / "build/paper_extract.json").write_text(json.dumps({"version": build_tex.BUILD_VERSION}))
    (td / "build/main.aux").write_text(r"\bibcite{brown}{{1}{2007}{{{Brown} \& {Bolina}}}{{}}}" + "\n")
    (td / "build/main.bbl").write_text("\\begin{thebibliography}{1}\n\\bibitem[{Brown} \\& {Bolina}(2007)]{brown} Brown, W. \\& Bolina, A. 2007.\n"
                                       "\\end{thebibliography}\n")
    (td / "work/build.json").write_text(json.dumps({"main": "main.tex"}))
    cp = subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(td)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    body, man = (td / "work/body.tex").read_text(), json.loads((td / "work/manifest.json").read_text())
    assert "11pt" not in body + json.dumps(man["title_block"]), body
    assert r"\partial V_" in body and r"\alpha f_" in body, body
    # a digit is part of a charge only after "^"
    assert "Ions such as H₂⁺, CH₅⁺, C⁺⁺, H⁻ and SO₄²⁻ form." in body, body
    # a macro defined again means the new thing from there to the end of its group
    for use in (r"a=\tau_{\rm tide}", r"b=t_{\rm tide}", "c=s_0", r"d=t_{\rm tide}"):
        assert use in body, (use, body)
    # \text{} is unwrapped in prose only: in a display it holds the script together, and may hold math itself
    assert r"A plain $u_\text{max}$ aside ends." in body, body
    display = json.dumps(man["equations"])
    assert r"x_\\text{max}" in display and r"\\text{growth of $y_w$}" in display and r"\\text{melt}" in display, display
    # a bare & from the citation's label would start another column
    assert r"Brown \& Bolina, 2007" in man["tables"][0]["tabular"], man["tables"][0]
    assert man["citations"]["brown"]["label"] == "Brown & Bolina", man["citations"]


def test_products_of_scripted_letters(td):
    """n_OR_1 and n_O R_1 are the same product; a dropped factor or another subscript still fails."""
    (td / "agent/equations").mkdir(parents=True)
    man = {"equations": [{"id": "eq1", "number": "1", "latex": r"q = n_{\rm O}R_1 + n_{\rm OH}R_4"}]}

    def fails(block):
        (td / "agent/equations/eq1.md").write_text(f"**Eq. (1)**\n\n```text\n{block}   (1)\n```\n")
        return meaning.check_equations(td, td, man)[1]
    assert not fails("q = n_O R_1 + n_{OH} R_4") and not fails("q = n_OR_1 + n_{OH}R_4")
    assert fails("q = n_O + n_{OH} R_4") and fails("q = n_O R_1 + n_O R_4") and fails("q = n_O R_2 + n_{OH} R_4")


def test_scan_detection(td):
    def page(draw):
        doc = pymupdf.open()
        draw(doc.new_page(width=400, height=600))
        return pymupdf.open("pdf", doc.tobytes())

    words = "A survey of distance and water velocity among high-altitude streams. " * 4
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 60))
    pix.clear_with(240)
    box = pymupdf.Rect(40, 40, 360, 300)
    invisible = page(lambda p: (p.insert_image(p.rect, pixmap=pix), p.insert_textbox(box, words, render_mode=3)))
    under = page(lambda p: (p.insert_textbox(box, words), p.insert_image(p.rect, pixmap=pix)))
    printed = page(lambda p: p.insert_textbox(box, words))
    on_photo = page(lambda p: (p.insert_image(p.rect, pixmap=pix), p.insert_textbox(box, words)))
    assert scan.is_scan(invisible) and scan.is_scan(under)
    assert not scan.is_scan(printed) and not scan.is_scan(on_photo)


def test_scan_repair_places(td):
    """A fix also reaches a caption, and a repair is looked up where it was made, not at the first copy of its text."""
    (td / "agent/tables").mkdir(parents=True); (td / "out").mkdir()
    table = "| Year | Flow |\n| --- | --- |\n| 1929 | 41 |"
    (td / "agent/tables/table01.md").write_text(table)
    fixes = [{"page": 1, "ocr": "rjver", "printed": "river", "count": 3}]
    (td / "agent/ocr_fixes.json").write_text(json.dumps(fixes))
    agent_note = "**Figure 2.** Speed of the rjver.\n\nThe rjver is wide."        # the note quotes the OCR text
    block, was = f"**Table 1.** Flow of the rjver.\n\n{table}", "**Table 1.** Flow of the rjver.\n\n| Yeer | F1ow |"
    blocks = [agent_note, "The rjver is wide.", block, "The end."]
    new, old, repairs = scan.repair_blocks(blocks, {block: ("table", "table01", 1, was)}, fixes, lambda s: s)
    ocr = scan.place_repairs("\n\n".join(old), repairs)
    published = "\n\n".join(new)
    assert ocr == "\n\n".join([agent_note, "The rjver is wide.", was, "The end."]), ocr
    assert published.startswith("**Figure 2.** Speed of the river.\n\nThe rjver is wide.\n\nThe river is wide.\n\n**Table 1.** Flow of the river."), published
    (td / "out/ocr_repairs.json").write_text(json.dumps(repairs))
    lines, problems = scan.check_repairs(td, ocr, published)
    assert not problems, problems
    for bad in (0, -1, "2", True, 1.0):
        (td / "agent/ocr_fixes.json").write_text(json.dumps([dict(fixes[0], count=bad)]))
        assert any("whole number above 0" in p for p in scan.load_fixes(td)[1]), bad
        scan.check_repairs(td, ocr, published)


def test_scan_verdict_and_repairs(td):
    """A scan never gets PASS; paper.md is the OCR text plus the repairs on file, and nothing else."""
    P = clone("hubble-1929", td)
    r = subprocess.run([PY, "-B", str(HARNESS / "assemble_pdf.py"), str(P)], capture_output=True, text=True,
                       env=dict(os.environ, PAPER_EXTRACT_DOCLING="off"))
    assert r.returncode == 0, r.stdout + r.stderr
    # TABLE 2 has its label inside its own box, below TABLE 1 on another page: two tables, not one continued
    assert all((P / f"out/tables/{t}.csv").exists() for t in ("table01", "table02")), list((P / "out/tables").iterdir())
    code, verdict, report = validate(P)
    assert code == 0 and "SCAN" in verdict and "PASS**" not in verdict, verdict
    assert "Automatic rendering" not in report.split("## 2.")[0], "the assembler's own note was read as an insertion"
    assert cli_mod._parse_report(P)["verdict"] == "SCAN"

    saved = (P / "out/paper.md").read_text()
    replace_once(P / "out/paper.md", "radial velocities", "radial distances")
    assert "scan repairs" in validate(P)[1], "a change no repair lists was accepted"
    (P / "out/paper.md").write_text(saved)

    fixes = json.loads((P / "agent/ocr_fixes.json").read_text())
    (P / "agent/ocr_fixes.json").write_text(json.dumps([dict(fixes[0], count=fixes[0].get("count", 1) + 1)] + fixes[1:]))
    assert "scan repairs" in validate(P)[1], "a fix that matches another number of times than it says was accepted"
    (P / "agent/ocr_fixes.json").write_text(json.dumps(fixes))

    claims = [("sign set apart", "cell('table02', '404', 'v')", -25), ("exact case", "cell('table02', '278', 'M_t')", -13.9),
              ("either case", "cell('table02', '278', 'm_T')", 12.0)]
    (P / "agent/claims.json").write_text(json.dumps([{"claim": c, "where": "Table 2", "expr": e, "stated": v} for c, e, v in claims]))
    report = validate(P)[2]
    assert "OK sign set apart" in report and "OK exact case" in report, report[-3000:]
    assert "is ambiguous: ['m_t', 'M_t']" in report, "a column name that fits two columns picked one of them"


def test_agent_table_words(td):
    """A table an agent arranged from a digital page must hold exactly the words the PDF prints there."""
    P = clone("2611.33634", td)
    f = P / "agent/tables/unnumbered1.md"
    text = f.read_text()
    assert "agent table words" not in validate(P)[1]
    f.write_text(text.replace("dataset construction", "dataset destruction", 1))
    assert f.read_text() != text and "agent table words" in validate(P)[1]


def test_audit_statuses(td):
    """An audit that never says it finished is not clean, and one that crashed after editing is not an accepted update."""
    (td / "agent").mkdir(); (td / "raw").mkdir(); (td / "work").mkdir(); (td / "out").mkdir()
    (td / "agent/overview.md").write_text("Overview.\n")
    (td / "agent/header.md").write_text("# Paper\n")
    (td / "work/manifest.json").write_text(json.dumps({"figures": [], "equations": []}))
    for name in ("paper.md", "paper.slim.md"):
        (td / "out" / name).write_text("# Paper\n")
    (td / "out/index.json").write_text(json.dumps({"paper": "T", "sections": [], "objects": []}))
    (td / "out/validation_report.md").write_text("**Verdict: PASS**\nAccounted for: **100.00%**\n")
    ns = argparse.Namespace(input=str(td), out=None, dir=str(td), route="pdf", ocr="off", max_rounds=0, agent="codex", agent_cmd=None,
                            model=None, no_auto_readers=True, skip_agent=False, audit=False, audit_focus="figures", audit_agent=None,
                            audit_model=None, sandbox="none", json=True)

    def run(worker):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            cli_mod._run_agent_worker = worker
            cli_mod.cmd_decompose(ns)
        return json.loads(buf.getvalue())["audit_passes"][0]["status"]

    def edits_then_fails(P, *a, **k):
        (P / "agent/overview.md").write_text("Half an edit\n")
        return 1, {"agent": "codex", "message": ""}

    pipeline, worker = cli_mod.run_pipeline, cli_mod._run_agent_worker
    cli_mod.run_pipeline = lambda *a, **k: {"paper_dir": str(td), "route": "pdf", "fallback_from_tex": False, "exit_code": 0,
                                            **cli_mod._parse_report(td), "tokens": {}, "bundle": {
                                                "paper_slim": "", "paper_full": "", "index": "", "validation_report": ""}}
    try:
        assert run(lambda *a, **k: (0, {"agent": "codex", "message": "AUDIT_OK"})) == "clean"
        assert run(lambda *a, **k: (0, {"agent": "codex", "message": "I could not open the page images."})) == "unconfirmed"
        assert run(edits_then_fails) == "interrupted"
    finally:
        cli_mod.run_pipeline, cli_mod._run_agent_worker = pipeline, worker


def test_extrema_notation(td):
    """A peak or minimum in a figure note is read whichever way its power of ten is written."""
    for text in ("a minimum of 7.40 × 10−24", "a minimum of 7.40 × 10⁻²⁴", "a minimum of 7.40 × 10^{−24}", "a minimum of 7.40e-24"):
        value = meaning._parse_sci_num(meaning._PEAK_CLAIM_RE.search(text).group(2))
        assert abs(value - 7.4e-24) < 1e-30, (text, value)


def test_peaks_in_unmeasured_panels(td):
    """A peak read from a panel whose axis was not measured can't be checked against the other panels, so it is a
    warning; with every panel measured, the same mismatch fails."""
    axis = lambda *v: {"ticks": [{"value": x} for x in v], "scale": None}
    panel = {"x_axis": axis(0, 10), "y_axis": axis(0, 1), "lines": [{"points": [[1, 0.2], [4, 0.9], [9, 0.1]]}]}
    man = {"figures": [{"id": "fig1", "number": "1", "sources": ["a.pdf"]}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "agent/figures").mkdir(parents=True)
    (td / "agent/figures/fig1.md").write_text("The dashed curve peaks near 55 on the lower panel.\n")
    chart = td / "work/charts/a.json"
    chart.write_text(json.dumps({"panels": [panel, dict(panel, x_axis=None)]}))
    before = len(meaning.WARNINGS)
    rep, fails = meaning.check_figure_extrema(td, td / "out", man)
    assert fails == [] and "1 not compared" in "\n".join(rep) and len(meaning.WARNINGS) == before + 1, (rep, fails)
    del meaning.WARNINGS[before:]
    chart.write_text(json.dumps({"panels": [panel, panel]}))
    assert meaning.check_figure_extrema(td, td / "out", man)[1] == ["figure 1 extrema"]


def test_labels_with_two_scripts(td):
    """The PDF stores a label v_dr² as "v2" and "dr"; writing it properly in the transcription is not a missing word."""
    (td / "work/charts").mkdir(parents=True)
    (td / "agent/figures").mkdir(parents=True)
    (td / "work/charts/a.json").write_text(json.dumps({"text_blocks": [{"text": "v2\ndr (t = 0)\nx0"}]}))
    man = {"figures": [{"id": "fig1", "number": "1", "sources": ["a.pdf"]}]}
    for label, ok in (("⟨v_dr²⟩ (t = 0)", True), ("v_{dr}^{2} (t = 0)", True), ("v_dr^2 (t = 0)", True), ("v2 dr (t = 0)", True),
                      ("⟨v_dr³⟩ (t = 0)", False), ("⟨v²⟩ (t = 0)", False)):
        (td / "agent/figures/fig1.md").write_text(f"Legend: {label}; x axis x₀.\n")
        rep, fails = meaning.check_figure_text(td, td / "out", man)
        assert fails == ([] if ok else ["figure 1 text"]), (label, rep, fails)


def test_glyph_labels_kept(td):
    """Labels matched against a font this machine no longer has survive a rerun, but only for the same printed glyph."""
    g = {"id": "9:38", "font": "AAAAAL+Demo", "where": [[1, 10.0, 20.0]], "label": "μ", "label_source": "exact outline match with Demo"}
    path = td / "unmapped.json"
    path.write_text(json.dumps({"glyphs": [g, dict(g, id="9:39", label="x", label_source="agent/glyphs.json")]}))
    kept = glyphs._earlier_exact(path)
    assert list(kept) == [("9:38", "AAAAAL+Demo", json.dumps([[1, 10.0, 20.0]]))], kept
    label, source = kept[("9:38", "AAAAAL+Demo", json.dumps([[1, 10.0, 20.0]]))]
    path.write_text(json.dumps({"glyphs": [dict(g, label=label, label_source=source)]}))
    assert label == "μ" and glyphs._earlier_exact(path)[("9:38", "AAAAAL+Demo", json.dumps([[1, 10.0, 20.0]]))][1] == source


def _saved_note_copy(td, pid):
    if not (PAPERS / pid / "raw/paper.pdf").exists():
        raise Skip(pid)
    p = td / pid
    for folder in ("raw", "agent", "out"):
        shutil.copytree(PAPERS / pid / folder, p / folder)
    return p


def _saved_note_case(td, pid, name, line, stale, current, evidence):
    """Use the real saved publication unchanged, with each historical spelling of the note."""
    p = _saved_note_copy(td, pid)
    path = p / name
    lines = path.read_text().splitlines(keepends=True)
    original = lines[line - 1]
    assert original.count(stale) + original.count(current) == 1
    place = f"{name}:{line}:"
    for value in (stale, current):
        lines[line - 1] = original.replace(stale, value).replace(current, value)
        path.write_text("".join(lines))
        report, failures = noterefs.run(p)
        findings = [s for s in report if place in s]
        if value == stale:
            assert failures == ["saved note references"] and len(findings) == 1, report
            assert all(t in findings[0] for t in (stale, *evidence)), findings
            assert any("run the conversion again" in s for s in report)
        else:
            assert not findings, findings
            rows = [r for r in noterefs.audit(p)["references"] if r["file"] == name and r["line"] == line and r["reference"] == current]
            assert len(rows) == 1 and rows[0]["status"] == "match", rows


def test_saved_note_image(td):
    """The whole page in the old note was replaced by a figure crop."""
    _saved_note_case(td, "2611.31334", "agent/figures/fig5.md", 1,
                     "figures/fig5_page8.png", "figures/fig5.png", ("figures/fig5.png", "absent"))


def test_saved_note_footnote(td):
    """The old number still exists but now refers to different content on another page."""
    _saved_note_case(td, "2611.34722", "agent/header.md", 14, "footnote 6", "footnote 5",
                     ("data URL", "[^5]", "p.8", "[^6]", "p.15"))


def test_saved_note_numbering(td):
    """A valid extracted definition can have a different mark in print."""
    for pid, equation, line, label, printed, page in (
            ("1706.03762", "eq1", 12, 1, 4, 4), ("2001.08361", "eq34", 8, 8, 9, 21)):
        p = _saved_note_copy(td, pid)
        name = f"agent/equations/{equation}.md"
        path = p / name
        lines = path.read_text().splitlines(keepends=True)
        old = lines[line - 1]
        bare = f"footnote {label}"
        pair = f"PDF footnote {printed} (extracted {bare})"
        pattern = rf"(?i)\b(?:{re.escape(pair)}|{bare}\b)"
        lines[line - 1], count = re.subn(pattern, bare, old)
        assert count == 1
        path.write_text("".join(lines))
        report, failures = noterefs.run(p)
        findings = [s for s in report if f"{name}:{line}:" in s]
        assert failures == ["saved note references"] and len(findings) == 1, findings
        assert pair in findings[0] and f"p.{page})" in findings[0], findings
        if label == 8:
            assert "PDF footnote 8 leads to [^7]" in findings[0] and "p.18)" in findings[0], findings
        lines[line - 1] = re.sub(pattern, pair, old)
        path.write_text("".join(lines))
        rows = [r for r in noterefs.audit(p)["references"] if r["file"] == name and r["line"] == line and r["kind"].endswith("footnote")]
        assert [(r["kind"], r["target"]) for r in rows] == [("pdf footnote", str(printed)), ("extracted footnote", str(label))], rows
        assert all(r["status"] == "match" and f"[^{label}]" in r["evidence"] and f"p.{page})" in r["evidence"] for r in rows), rows


def test_saved_note_data_file(td):
    """Two different JSON files have this name. The second mention also promised a link."""
    p = _saved_note_copy(td, "2611.34234")
    name = "agent/figures/fig1.md"
    lines = (p / name).read_text().splitlines(keepends=True)
    target, bare = "figures/fig1.json", "fig1.json"
    assert (p / "out" / target).read_bytes() == (p / "agent/data" / bare).read_bytes() != (p / "out/charts" / bare).read_bytes()
    text = lines[8].replace(target, bare).replace(" (linked below)", "")
    assert text.count(bare) == 2
    end = text.rindex(bare) + len(bare)
    if text[end:].startswith("`"):
        end += 1
    for stale in (True, False):
        lines[8] = text[:end] + " (linked below)" + text[end:] if stale else text.replace(bare, target)
        (p / name).write_text("".join(lines))
        rows = [r for r in noterefs.audit(p)["references"] if r["file"] == name and r["line"] == 9 and r["target"].endswith(bare)]
        assert len(rows) == 2, rows
        if stale:
            assert all(r["status"] == "FAIL" and "ambiguous" in r["evidence"] for r in rows), rows
            assert "link" not in rows[0]["evidence"] and "link" in rows[1]["evidence"], rows
        else:
            assert all(r["status"] == "match" and r["evidence"] == "out/" + target for r in rows), rows


def test_saved_note_caption_order(td):
    """A continuation joined to the caption also appears in the transcription."""
    p = _saved_note_copy(td, "2611.31536")
    name = "agent/overview.md"
    lines = (p / name).read_text().splitlines(keepends=True)
    for order, expected in (("after", "FAIL"), ("before", "match")):
        lines[2], count = re.subn(r"\b(before|after)\b(?= the Figure 4 transcription\b)", order, lines[2])
        assert count == 1
        (p / name).write_text("".join(lines))
        rows = [r for r in noterefs.audit(p)["references"]
                if r["file"] == name and r["line"] == 3 and r["kind"] == "page" and r["target"] == "21"]
        # The range on the same line also covers p.21, independently of the direction.
        assert [r["status"] for r in rows] == ["match", expected], rows
        assert all(place in rows[1]["evidence"] for place in ("paper.md:", "paper.slim.md:", "parts/fig4.md:")), rows


def test_saved_note_chart_inputs(td):
    """The wildcard applies to the current drawing set. The explicit comparison cites both sets."""
    p = _saved_note_copy(td, "2611.31334")
    rows = noterefs.audit(p)["references"]
    for fid in ("fig6", "fig7"):
        chart = json.loads((p / f"out/charts/{fid}.json").read_text())
        expected = {f"work/charts/{pathlib.Path(panel['source_file']).stem}.json" for panel in chart["panels"]}
        hits = [r for r in rows if r["file"] == f"agent/figures/{fid}.md" and r["target"] == "work/charts/spectrum_*.json"]
        assert len(hits) == 1 and hits[0]["status"] == "method" and len(expected) == 4, hits
        assert hits[0]["evidence"].startswith(f"out/charts/{fid}.json") and all(s in hits[0]["evidence"] for s in expected), hits
    both = [r for r in rows if r["file"] == "agent/figures/fig10.md" and r["line"] == 15 and r["kind"] == "file"]
    assert [r["evidence"].split()[0] for r in both] == ["out/charts/fig10.json", "out/charts/fig9.json"], both


def test_saved_note_lists(td):
    """Descriptions between labels, panel sides, and two definitions with the same URL."""
    for pid, line, targets in (("2611.33634", 15, ["S1", "S2", "S3"]), ("2305.18290", 76, ["2", "4"])):
        rows = noterefs.audit(_saved_note_copy(td, pid))["references"]
        group = [r for r in rows if r["file"] == "agent/overview.md" and r["line"] == line and r["kind"] == "figure"]
        assert [r["target"] for r in group] == targets and all(r["status"] == "match" for r in group), group
        if pid == "2305.18290":
            for r in group:
                assert f"fig{r['target']}_2.png" in r["evidence"] and "right panel" in r["evidence"], r
            pairs = [r for r in rows if r["file"] == "agent/header.md" and r["line"] == 15 and r["kind"].endswith("footnote")]
            assert [r["target"] for r in pairs] == ["2", "4", "1", "3"] and all(r["status"] == "match" for r in pairs), pairs


def test_agent_numbers(td):
    """Every number in an agent's text gets the support it has, and the unsupported ones are named."""
    paper = ("## 3 Training\n\nThe large model reaches a held-out accuracy of 84.62 percent after 1,450 optimizer updates, while the "
             "compact variant stops at 79.31 percent on the identical validation split.\n\n## 4.2 Ablations\n\nRemoving dropout "
             "costs 2.7 points of calibration quality.\n\n**Table 2.** Runtime\n\n| Model | Seconds |\n| --- | --- |\n| Large | 41.8 |\n")
    man = {"figures": [{"id": "fig3", "number": "3"}], "tables": [{"id": "table02", "number": "2"}], "equations": []}
    passages, refs = agentnums.Passages(paper), agentnums.References(man, paper)
    chart = agentnums.Measured([{"series": [{"points": [[10, 0.352], [20, 0.417], [30, 0.563]]}]}])
    claims = Pool(parse("91.44"))

    def levels(text, measured=None):
        return {r["number"].split()[0]: r["level"] for r in agentnums.trace_file(text, passages, refs, None, measured, claims)}

    good = levels("The large model reaches a held-out accuracy of 84.62 percent (Section 4.2, Table 2).")
    assert good == {"84.62": "passage", "4.2": "reference", "2": "reference"}, good
    typo = levels("The large model reaches a held-out accuracy of 84.92 percent on the validation split.")
    assert typo == {"84.92": "suspect"}, typo
    assert levels("The appendix adds 613.77 of something.") == {"613.77": "untraced"}
    assert levels("See Table 9 for more.") == {"9": "untraced"}
    assert levels("The ratio works out to 91.44 overall.") == {"91.44": "calculated"}
    gap = levels("Held-out accuracy is 84.62 percent for the large model and 79.31 percent for the compact variant, a gap of 5.31.")
    assert gap["5.31"] == "calculated", gap
    read = levels("The curve passes (20, 0.417) and ends at (30, 0.563).", chart)
    assert read["0.417"] == "measured" and read["0.563"] == "measured", read
    assert levels("The curve passes (20, 0.497).", chart)["0.497"] == "untraced"

    # an agent's own data file may use the chart reader's names for something else
    odd = [{"panels": ["a", "b"], "segments": 4, "x_axis": "epoch"}, {"panels": [{"x_axis": {"slope": 1, "intercept": 0}, "y_axis": {"slope": 1, "intercept": 0},
            "bbox_pt": "none"}], "segments": ["up", {"start_pt": 3, "end_pt": [1, 2]}], "filled_boxes": [{"bbox_pt": [1, 2]}]}]
    agentnums.Measured(odd)
    long = "1 " * 40000 + "and 5"
    last = parse(long)[-1]
    began = time.process_time()  # not wall time, which a busy computer stretches
    assert not agentnums._arithmetic(long, last) and time.process_time() - began < 1
    assert agentnums._arithmetic("weights: 2 × (3·3) = 18", parse("weights: 2 × (3·3) = 18")[-1])


def test_skips_are_named(td):
    """A test this computer cannot run is named with its reason, and the run does not end with ALL TESTS PASSED."""
    code = ("import needs\nassert needs.summary() == 'ALL TESTS PASSED'\nassert needs.can_run(True, 'a', 'b') and needs.summary() == 'ALL TESTS PASSED'\n"
            "assert not needs.can_run(None, 'the lock holds', 'no lock here')\nprint(needs.summary())")
    out = subprocess.run([PY, "-B", "-c", code], cwd=HARNESS / "tests", capture_output=True, text=True)
    last = out.stdout.split("EVERY TEST THAT RAN PASSED, 1 SKIPPED")
    assert len(last) == 2 and "the lock holds: no lock here" in last[1] and "ALL TESTS PASSED" not in out.stdout, out
    # the sandbox tests must report what they skip: with no sandbox-exec, nothing of them may read as verified
    if not pathlib.Path("/usr/bin/sandbox-exec").exists():
        code = "import run_all, needs\nrun_all.test_round37_security_sandboxing()\nprint(needs.summary())"
        out = subprocess.run([PY, "-B", "-c", code], cwd=HARNESS / "tests", capture_output=True, text=True)
        assert out.returncode == 0 and "2 SKIPPED" in out.stdout and "LuaLaTeX" in out.stdout and "containment verified" not in out.stdout, out


def test_failures_do_not_stop_the_run(td):
    """After a test fails the others still run, every failure is listed at the end, and the exit code says so."""
    code = ("import os, sys, run_all, test_source_checks as checks\n"
            "def one():\n    os.environ['LEFT'] = 'x'\n    assert False, 'the first reason'\n"
            "def two():\n    assert 'LEFT' not in os.environ\n    print('two ran')\n"
            "def three():\n    sys.exit('the third reason')\n"
            "def inner_a(td):\n    raise KeyError('inner reason')\n"
            "def inner_b(td):\n    print('inner b ran')\n"
            "checks.TESTS = [inner_a, inner_b]\n"
            "run_all.SECTIONS, run_all.CORPUS_SECTIONS = (one, two, three, checks.main), ()\n"
            "sys.exit(run_all.main())")
    out = subprocess.run([PY, "-B", "-c", code], cwd=HARNESS / "tests", capture_output=True, text=True)
    end = out.stdout.split("3 FAILED, 0 SKIPPED")
    assert out.returncode == 1 and len(end) == 2 and "two ran" in end[0] and "inner b ran" in end[0], out
    assert all(why in end[1] for why in ("one: AssertionError: the first reason", "three: SystemExit: the third reason", "inner_a: KeyError")), end[1]
    assert "PASSED" not in out.stdout, out.stdout


def _prepared(P, tex, files):
    """(manifest, printed lines) of prepare_tex.py on a small source folder; `files` are written as one-page PDFs with their name."""
    for sub in ("raw/src", "build", "work"):
        (P / sub).mkdir(parents=True, exist_ok=True)
    (P / "raw/src/main.tex").write_text("\\documentclass{article}\n\\usepackage{graphicx}\n" + tex)
    (P / "build/main.aux").write_text("\\relax\n")
    (P / "build/paper_extract.json").write_text(json.dumps({"version": build_tex.BUILD_VERSION}))
    for f in files:
        (P / "raw/src" / f).parent.mkdir(parents=True, exist_ok=True)
        _pdf(P / "raw/src" / f, f)
    cp = subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(P)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    return json.loads((P / "work/manifest.json").read_text()), cp.stdout


def test_figure_file_that_is_a_link(td):
    """No stage opens a figure file through a link that leads out of the paper, whether prepare_tex.py or a manifest names it."""
    import raster_chart
    fig = lambda name: "\\begin{figure}\\includegraphics{" + name + "}\\caption{Flow.}\\end{figure}\n"
    P = td / "p"
    (P / "raw/src").mkdir(parents=True)
    _pdf(td / "secret.pdf", "SECRETWORD 12345 of the north")
    pymupdf.open(td / "secret.pdf")[0].get_pixmap().save(td / "secret.png")
    for name in ("secret.pdf", "secret.png"):
        (P / "raw/src" / name.replace("secret", "flow")).symlink_to(td / name)
    man, out = _prepared(P, "\\begin{document}\nText.\n" + fig("flow.pdf") + fig("flow.png") + fig("../../../secret.png") + fig("gone.png") + "\\end{document}\n", [])
    assert [f["sources"] for f in man["figures"]] == [[], [], [], ["gone.png"]] and "flow.pdf: it leads out of raw/src; flow.png" in out, (man["figures"], out)

    names = ["flow.pdf", "flow.png", "../../../secret.pdf", "../../../secret.png"]
    man["figures"] = [{"id": "fig1", "number": "1", "caption": "Flow.", "sources": names, "source_file": names[0]}]
    (P / "work/manifest.json").write_text(json.dumps(man))
    cp = subprocess.run([PY, "-B", str(HARNESS / "chart_points.py"), "--paper", str(P)], capture_output=True, text=True)
    assert cp.returncode == 0 and not list((P / "work/charts").glob("*.json")), cp
    # the file of an earlier run is marked as such, and its numbers are not published
    (P / "work/charts/flow.json").write_text(json.dumps({"file": "flow.pdf", "text_blocks": [], "panels": []}))
    subprocess.run([PY, "-B", str(HARNESS / "chart_points.py"), "--paper", str(P)], check=True, capture_output=True)
    assert "not in the paper's folder" in json.loads((P / "work/charts/flow.json").read_text())["stale"] and [f.name for f in (P / "work/charts").glob("*.json")] == ["flow.json"]
    for stem in ("flow", "secret"):
        (P / "work/charts" / f"{stem}.json").write_text(json.dumps({"text_blocks": []}))
    assert raster_chart._vector_fallback_pdfs(P, man, man["figures"][0]) == []
    assert raster_chart.figure_sources(P, man, man["figures"][0], None) == []
    numbers = lambda sources: [v for v, _ in agentnums._figure_evidence(P, {"id": "fig1", "caption": "Flow.", "sources": sources}, [])[0].items]
    shutil.copy(td / "secret.png", P / "raw/src/mine.png")
    assert numbers(["mine.png"]) and not numbers(names), "the size of a picture outside the paper"

    # a text file with the name of a picture stops no stage; the report names it (test_ocr_reads_only_images)
    (P / "raw/src/words.png").write_text("not a picture\n")
    agentnums._figure_evidence(P, {**man["figures"][0], "sources": ["words.png"]}, [])


def test_figure_file_letter_case(td):
    """A figure file is found whatever the case of its letters; of two that differ only in case the exact name wins, else both are reported."""
    fig = lambda name: "\\begin{figure}\\includegraphics{" + name + "}\\caption{Flow in " + name.replace("_", " ") + ".}\\end{figure}\n"
    body = lambda *names: "\\begin{document}\nText.\n" + "".join(map(fig, names)) + "\\end{document}\n"
    man, out = _prepared(td / "one", "\\graphicspath{{Plots/}}\n" + body("Riskspread.pdf", "deep", "PLOTS/Low", "gone.pdf"),
                         ["plots/RiskSpread.pdf", "plots/Deep.PDF", "plots/low.pdf"])
    got = [f["sources"] for f in man["figures"]]
    assert got == [["plots/RiskSpread.pdf"], ["plots/Deep.PDF"], ["plots/low.pdf"], ["gone.pdf"]], (got, out)
    assert all((td / "one/raw/src" / s[0]).is_file() for s in got[:3]) and "figure_file_problems" not in man, (got, out)

    (td / "a").write_text("")
    if not can_run(not (td / "A").exists(), "two figure files that differ only in case", "this disk ignores the case of letters"):
        return
    man, out = _prepared(td / "two", body("Flow.pdf", "Slope.pdf"), ["Flow.pdf", "flow.pdf", "slope.pdf", "SLOPE.pdf"])
    assert man["figures"][0]["sources"] == ["Flow.pdf"], man["figures"]
    assert len(man["figure_file_problems"]) == 1 and all(f in man["figure_file_problems"][0] for f in ("Slope.pdf", "slope.pdf", "SLOPE.pdf")), man
    assert man["figures"][1]["sources"] == ["Slope.pdf"] and "WARNING" in out, (man["figures"], out)      # neither file was picked

    P = clone("2611.34624", td)
    man = json.loads((P / "work/manifest.json").read_text())
    man["figure_file_problems"] = ["Slope.pdf: slope.pdf, SLOPE.pdf"]
    (P / "work/manifest.json").write_text(json.dumps(man))
    code, verdict, report = validate(P)
    assert code and "figure files" in verdict and "SLOPE.pdf" in report, verdict


def _label_pages(P, main, env=None):
    """{label: its page in the manifest}, and what prepare_tex.py printed, for a paper with this main file."""
    cp, _ = _build(P, {"main.tex": main}, env=env)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    cp = subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(P)], capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    return {k: v["page"] for k, v in json.loads((P / "work/manifest.json").read_text())["labels"].items()}, cp.stdout


def test_label_pages(td):
    """A label has the page of the PDF that prints it, also when equations and pages are numbered from 1 again; without proof it has none."""
    eq = lambda name: f"\\begin{{equation}}a = b\\label{{eq:{name}}}\\end{{equation}}\n"
    main = lambda packages="": ("\\documentclass{article}\n" + packages + "\\usepackage{amsmath,hyperref}\n\\begin{document}\n"
        "\\section{Model}\\label{sec:model}\nFirst. " + eq("first") + "\\newpage\nSecond. " + eq("second") + "\\newpage\nThird. " + eq("third")
        + "\\newpage\n\\setcounter{equation}{0}\\setcounter{page}{1}\\section{Supplement}\\label{sec:supplement}\nFourth. " + eq("again") + "\\newpage\n"
        "Fifth. " + eq("alone") + "\\newpage\n\\renewcommand{\\thepage}{S\\arabic{page}}\\setcounter{equation}{0}\nSixth. " + eq("sixth") + "\\end{document}\n")
    right = {"sec:model": "1", "eq:first": "1", "eq:second": "2", "eq:third": "3", "sec:supplement": "4", "eq:again": "4", "eq:alone": "5", "eq:sixth": "6"}
    pages, said = _label_pages(td / "pdf", main())
    assert pages == right and "WARNING: the page" not in said, (pages, said)
    if can_run(shutil.which("xelatex"), "pages of labels with XeLaTeX", "xelatex is not installed"):
        pages, _ = _label_pages(td / "xe", main("\\usepackage{fontspec}\n"))
        assert pages == right, pages

    # a heading at the top of a page: the target of its link stays on the page before
    filler = "\\vspace*{0.93\\textheight}\nA line.\n\n"
    pages, _ = _label_pages(td / "heading", "\\documentclass{article}\n\\usepackage{hyperref}\n\\begin{document}\n" + filler
                            + "\\section{Next}\\label{sec:next}\nText.\n\n\\section{Last}\\label{sec:last}\nText.\n\\end{document}\n")
    printed = [i for i, p in enumerate(pymupdf.open(td / "heading/build/main.pdf"), 1) if "Next" in p.get_text()]
    assert [pages["sec:next"]] == [str(i) for i in printed] == ["2"], (pages, printed)

    # page numbers in another typeface or with an accent build as they do without us, and still give the page
    for i, number in enumerate(("\\textbf{\\arabic{page}}", "\\'e--\\arabic{page}", "\\arabic{page} of 2")):
        pages, _ = _label_pages(td / f"format{i}", "\\documentclass{article}\n\\renewcommand{\\thepage}{" + number + "}\n\\begin{document}\n"
                                "First. " + eq("a") + "\\newpage\nSecond. " + eq("b") + "\\end{document}\n")
        assert pages == {"eq:a": "1", "eq:b": "2"}, (number, pages)

    # a label that LaTeX did not write while it finished a page, here on page 2 before that page is finished
    pages, said = _label_pages(td / "immediate", "\\documentclass{article}\n\\begin{document}\nA.\\label{a}\\newpage\nB.\\label{b}\n\\makeatletter"
                               "\\immediate\\write\\@auxout{\\string\\newlabel{early}{{7}{2}}}\\makeatother\n\\end{document}\n")
    assert pages == {"a": "1", "b": "2", "early": None} and "not known for 1 of 3 labels. None was guessed: early" in said, (pages, said)

    # a build with another number of pages than the published PDF says nothing about the pages of that PDF
    shutil.copy(td / "pdf/build/main.pdf", td / "immediate/raw/paper.pdf")
    pages, said = _label_pages(td / "immediate", (td / "immediate/raw/src/main.tex").read_text())
    assert set(pages.values()) == {None} and "our build has 2 pages and the published PDF has 6" in said, (pages, said)
    man = json.loads((td / "immediate/work/manifest.json").read_text())
    assert man["labels_without_page"]["labels"] == ["a", "b", "early"], man["labels_without_page"]
    P = clone("2611.34624", td)
    real = json.loads((P / "work/manifest.json").read_text())
    real["labels_without_page"] = man["labels_without_page"]
    (P / "work/manifest.json").write_text(json.dumps(real))
    assert "not known for 3 of 3 labels, because our build has 2 pages" in validate(P)[2]


def test_label_pages_of_the_published_pdf(td):
    """A label gets its page only when that page of the published PDF prints the text around it; as many pages prove nothing."""
    line = lambda i: f"Reach {i} of the river carries sand number {i} to the {i}th gauge.\\\\\n"
    eq = lambda i: f"The balance of reach {i} is\\begin{{equation}}q_{{{i}}} = {i} w h\\label{{eq:{i}}}\\end{{equation}}\n"
    body = "".join(line(i) + (eq(i) if i % 2 == 0 else "") for i in range(1, 35))
    main = lambda margin: ("\\documentclass{article}\n\\usepackage{hyperref}\n\\addtolength{\\topmargin}{%s}\\addtolength{\\textheight}{-%s}\n" % (margin, margin)
                           + "\\begin{document}\n\\noindent " + body + "\\end{document}\n")
    ours, _ = _label_pages(td / "ours", main("0pt"))
    other, _ = _label_pages(td / "other", main("40pt"))
    P = td / "ours"
    moved = {k for k in ours if ours[k] != other[k]}
    count = lambda p: len(pymupdf.open(p / "build/main.pdf"))
    assert moved and moved != set(ours) and count(P) == count(td / "other"), (ours, other)

    shutil.copy(td / "ours/build/main.pdf", P / "raw/paper.pdf")
    pages, said = _label_pages(P, main("0pt"))
    assert pages == ours and "WARNING: the page" not in said, (pages, said)
    shutil.copy(td / "other/build/main.pdf", P / "raw/paper.pdf")
    pages, said = _label_pages(P, main("0pt"))
    assert {k for k in pages if pages[k] is None} == moved and all(pages[k] in (None, other[k]) for k in pages), (pages, other)
    assert f"not known for {len(moved)} of {len(ours)} labels" in said and "could not be confirmed" in said, said
    record = json.loads((P / "work/manifest.json").read_text())["labels_without_page"]
    assert record["not_confirmed"] == sorted(moved)
    # the build and the report name every label, however many there are
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00005", "title": "Rivers", "authors": ["Ada Brook"], "source_type": "arxiv"}))
    names = [f"eq:{i}" for i in range(12)]
    manifest = json.loads((P / "work/manifest.json").read_text())
    for stage in ("latex_tables.py", "assemble.py"):
        assert subprocess.run([PY, "-B", str(HARNESS / stage), str(P)], capture_output=True).returncode == 0, stage
    (P / "work/manifest.json").write_text(json.dumps({**manifest, "labels_without_page": {"labels": names, "of": 17, "not_confirmed": names}}))
    subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(P)], capture_output=True)
    assert ", ".join(names) in (P / "out/validation_report.md").read_text() and ", ".join(sorted(moved)) in said, said


def test_reason_for_each_label_without_a_page(td):
    """The report names every label without a page, each with its own reason."""
    river = "The river carries sand and gravel from the hills to the sea, and it cuts new channels into the plain every spring. "
    figure = "\\begin{figure}[t]\\rule{6cm}{6cm}\\caption{Samples of the lake.}\\end{figure}"
    source = ("\\documentclass{article}\\usepackage{lastpage}\\setlength\\textheight{%dpt}\\begin{document}\n\\section{Loads}The gauge stands on the left bank.\\label{sec:away}\\label{thm:away}\n\n" + river * 8 + "Nobody knows how deep the channel was."
              "\n\n" + figure + "\\label{fig:map}\n\nSnow lies on the hills until May. " + river * 7 + "\\begin{equation}a=b\\label{eq:late}\\end{equation}\n\nIt ends.\n\n" + river * 4 + "\\makeatletter"
              "\\immediate\\write\\@auxout{\\string\\newlabel{early}{{7}{9}}}\\makeatother\\end{document}\n")
    _label_pages(td / "other", source % 380)
    P = td / "ours"
    _label_pages(P, source % 500)
    shutil.copy(td / "other/build/main.pdf", P / "raw/paper.pdf")
    pages, said = _label_pages(P, source % 500)
    assert len(pymupdf.open(P / "build/main.pdf")) == len(pymupdf.open(P / "raw/paper.pdf")) and set(pages.values()) == {None}, (pages, said)
    assert "not known for 6 of 6 labels" in said and "None was guessed: " in said, said
    groups = said.split("None was guessed: ")[1].split("; ")
    reason = {name: next(group for group in groups if group.startswith(name)) for name in pages}
    assert "not at the object" in reason["thm:away"] and "begins before the label" in reason["sec:away"] and "stands next to" in reason["fig:map"] and "could not be confirmed" in reason["eq:late"] and "no certain page" in reason["early"] and "did not record" in reason["LastPage"], said


def _published(P, ours, theirs):
    """({label: its page in our build}, {label: its page in the published PDF}, {label: the page that prepare_tex.py gives}, what it printed). Both have equally many pages."""
    a, _ = _label_pages(P, ours)
    b, _ = _label_pages(P.with_name(P.name + "_published"), theirs)
    shutil.copy(P.with_name(P.name + "_published") / "build/main.pdf", P / "raw/paper.pdf")
    count = [len(pymupdf.open(p / "build/main.pdf")) for p in (P, P.with_name(P.name + "_published"))]
    assert count[0] == count[1], f"{P.name}: {count} pages, so no label would have a page"
    pages, said = _label_pages(P, ours)
    return a, b, pages, said


def test_object_of_a_label_moved(td):
    """What the review of 25 December found: the text near a label is still on its page, but its object is on another page of the published PDF."""
    lower = lambda pt: "\\addtolength{\\textheight}{-%spt}" % pt
    start = "\\documentclass{article}\n\\usepackage{%s}\n%s\n\\begin{document}\n"
    river = "The river carries sand and gravel from the hills to the sea, and it cuts new channels into the plain every spring. "
    items = "".join(f"{river * 3}Survey {i} is about reach {i}.\n\nThese are the steps of survey {i}.\n\\begin{{enumerate}}\\item\\label{{a{i}}} Read gauge {i} twice.\n"
                    f"\\item\\label{{b{i}}} Weigh sample {i} of the sand.\\end{{enumerate}}\n\n" for i in range(15))
    # three figures at the foot of one page each, whose captions end alike; in the published PDF each stands one page later
    figure = lambda i: f"\\begin{{figure}}[b]\\centering\\rule{{4cm}}{{2cm}}\\caption{{{('First', 'Second', 'Third')[i - 1]} view. {river}Bars show the standard deviation over five seeds.}}\\label{{fig:{i}}}\\end{{figure}}\n"
    page = lambda i: f"Reach {i} is wide. {river}\\newpage\n"
    figures = lambda late: "".join((figure(i) if late < i <= late + 3 and not late else "") + (figure(i - 1) if late and 1 < i <= 4 else "") + page(i) for i in range(1, 6))
    # the label of the second column's formula stands closer to the text of the first column than to its own formula
    formula = "Reach %d is wide.\n\\begin{equation}q_{%d} = w h\\label{eq:%d}\\end{equation}\n"
    fill = "\\clearpage\\loop\\ifnum\\value{page}<%d \\null\\newpage\\repeat\n"
    columns = "".join(river * (2 + i % 3) + formula % (i, i, i) for i in range(70)) + fill % 9
    # a figure without a caption that is on another one of two pages, whose text is the same in both PDFs
    names = "sand", "gravel", "water", "silt", "clay"
    bare = lambda n: "".join(f"Here the {names[i]} of the {names[-1 - i]} bank lies deep.\n\n" + ("\\begin{figure}[h]\\centering\\rule{4cm}{2cm}\\label{bare}\\end{figure}\n" if i == n else "") + "\\newpage\n" for i in range(5))
    cases = {
        "items": (start % ("hyperref", "") + items, start % ("hyperref", lower(24)) + items),
        "caption after its label": tuple(start % ("graphicx", lower(pt)) + "".join(f"{river * 4}\n\n\\begin{{figure}}[h]\\label{{f{i}}}\\centering\\rule{{4cm}}{{1cm}}\\caption{{Reach {i} of the river.}}\\end{{figure}}\n" for i in range(20)) for pt in (0, 24)),
        "captions that end alike": tuple(start % ("graphicx", "") + figures(late) for late in (0, 1)),
        "two columns": tuple((start % ("amsmath", lower(pt))).replace("\\documentclass", "\\documentclass[twocolumn]") + columns for pt in (0, 24)),
        "no caption": tuple(start % ("graphicx", "") + bare(n) for n in (2, 3)),
    }
    for name, (ours, theirs) in cases.items():
        a, b, pages, said = _published(td / name.replace(" ", "_"), ours + "\n\\end{document}\n", theirs + "\n\\end{document}\n")
        moved = {k for k in a if a[k] != b[k]}
        assert moved, (name, a, b)
        assert not {k: pages[k] for k in moved if pages[k]}, (name, a, b, pages)
        assert all(k in said for k in moved) and all(pages[k] in (None, b[k]) for k in pages), (name, said)
        if name != "no caption":        # a label at the top of a page can lose its page, because what stands before it is another page
            assert sum(not pages[k] for k in a if k not in moved) <= len(a) // 10, (name, "a label that did not move lost its page", a, b, pages)
    # a label that LaTeX leaves at the foot of the page before its theorem has no page that is certain
    left = (start % ("amsthm", "\\newtheorem{thm}{Theorem}") + f"{river}\\vspace*{{520pt}}\n\n\\label{{thm}}\\begin{{thm}}Every river ends in the sea.\\end{{thm}} {river}\n\\end{{document}}\n")
    a, _, pages, said = _published(td / "theorem", left, left)
    assert [i for i, page in enumerate(pymupdf.open(td / "theorem/build/main.pdf"), 1) if "Theorem 1" in page.get_text()] == [2]
    assert pages["thm"] is None and "thm" in said, (a, pages)


def test_label_in_a_scaled_box(td):
    """A label in a scaled box is where the box prints it. TeX's own record of the place knew no scaling: it was on a line of the text above the box, which stays
    on the page when the box moves to the next one."""
    import labelpages
    import random
    import random_labels
    r = random.Random(6)
    lines = [" ".join(r.choice(random_labels.NOUNS) for _ in range(9)).capitalize() + "." for _ in range(24)]
    box = ("\\resizebox{\\linewidth}{!}{\\begin{minipage}{1.4\\linewidth}\\begin{thm}\\label{t}Snow stays in the north. \\\\[%dpt]Snow melts late in the hills. \\\\[%dpt]Ice breaks in May."
           "\\end{thm}\\end{minipage}}")
    source = "\\documentclass{article}\\usepackage{graphicx}\\newtheorem{thm}{Theorem}\\begin{document}\n%s\n\n%s%s\n\nThe end.\\newpage Last.\n\\end{document}\n"
    kept = []
    for gap in range(0, 24, 2):
        ours, theirs = (random_labels.build(td / f"{gap}{name}", source % (" ".join(lines), new, box % (gap, gap)), passes=1) for name, new in (("a", ""), ("b", "\\newpage ")))
        assert (ours[1]["t"]["page"], theirs[1]["t"]["page"]) == (1, 2)
        assert labelpages.labels_not_there(ours[0], theirs[0], ours[1]) == ["t"], gap
        kept += [not labelpages.labels_not_there(ours[0], ours[0], ours[1])]
    assert all(kept)


def test_random_labels(td):
    """Random documents with other page breaks in the published PDF: no label that moved keeps its page. The seeds are fixed; random_labels.py runs more."""
    import random_labels
    total, wrong, failed = random_labels.run(500, 10, td)
    moved = sum(v for k, v in total.items() if k.endswith("moved"))
    kept = sum(v for k, v in total.items() if k.endswith("stayed")) - sum(v for k, v in total.items() if k.endswith("lost"))
    assert not wrong and len(failed) < 3 and moved > 80 and kept > 150, (wrong, failed, total)
    total, wrong, failed = random_labels.run(52024, 1, td)       # small pages full of objects that are printed alike: the first version of the check gave a formula there a wrong page
    assert not wrong and not failed and total["small pages, moved"] > 5, (wrong, failed, total)
    total, wrong, failed = random_labels.run(32430, 1, td)       # text and boxes: a label in a scaled one had a wrong page while TeX's own record of the place was used
    assert not wrong and not failed and total["boxes, moved"] > 1, (wrong, failed, total)


def test_grader_of_random_labels(td):
    """random_labels.py finds the object of a label by the number that the page prints, and says why when it cannot: the number is not the object's own, or two objects have it. A
    counter that starts again or a tag takes away only the numbers that are really given twice."""
    import random_labels
    pages = ["Figure 2: Sand.\nq = w      (2)\nx = y   (P)\n", "Theorem 2. Silt.\nTable 2. Loads.\n"]
    box = "\\begin{figure}%s\\caption{Sand.}%s\\end{figure}"
    formula = "\\begin{equation}q%s\\end{equation}"
    label, one, two = "\\label{a}", box % ("", ""), box % ("", "\\label{a}")
    found = lambda source, number="2": random_labels.printed_object(source, "a", number, pages)
    assert found(one + two) == (1, "") and found((one + two).replace("figure", "table")) == (2, "") and found("\\begin{thm}Sand.\\end{thm}\\begin{lem}\\end{lem}".replace("lem", "thm") + "") [0] is None
    assert found("\\begin{thm}Sand.\\end{thm}\\begin{thm}\\label{a}Silt.\\end{thm}") == (2, "") and found(formula % "" + formula % label) == (1, "")
    assert found("\\begin{align}a\\\\ b\\label{a}\\end{align}") == (1, "") and found("\\[x\\tag{P}\\label{a}\\]", "P") == (1, "")
    assert "of the section" in found(one + box % (label, ""))[1] and "no figure" in found("Sand.\\label{a}")[1] and "package" in found("Sand.")[1] and "no number" in found(one + two, "")[1]
    # the counter starts again: only a number that both runs reach is given twice
    again = "\\setcounter{equation}{0}"
    assert found(formula % "" + formula % label + again + formula % "") == (1, "") and found(formula % "" + formula % label + again + formula % "" * 2)[1] == "two objects have its number"
    assert found(formula % "" + formula % label + "\\setcounter{figure}{0}") == (1, "") and found("\\[x\\tag{2}\\]" + formula % "" + formula % label)[1] == "two objects have its number"
    assert found(one + two + "\\setcounter{figure}{0}\\renewcommand{\\thefigure}{S\\arabic{figure}}" + one * 2) == (1, "") and "not in digits" in found(one + two, "ii")[1]
    assert "no line" in random_labels.printed_object(one + two, "a", "2", ["Sand."])[1] and "several" in random_labels.printed_object(one + two, "a", "2", pages[:1] * 2)[1]


def test_label_number_elsewhere_on_the_page(td):
    """The number of a label also stands elsewhere on its page. When the label itself is on another page of the published PDF, that number proves nothing."""
    fancy = "\\usepackage{fancyhdr}\\pagestyle{fancy}\\fancyhead{}\\fancyfoot{}\\fancyhead[L]{%s}\n"
    cases = {        # name: (preamble, text at the top of the page, the labelled object at its bottom)
        "tag": ("\\pagestyle{empty}\\makeatletter\\def\\tagform@#1{\\maketag@@@{[#1]}}\\makeatother", "The balance is known (1) from many gauges of the river.", "\\begin{equation}q = w h\\label{x}\\end{equation}"),
        "figure": ("\\renewcommand{\\figurename}{Supplementary Figure}\\setcounter{figure}{1}", "\\begin{enumerate}\\setcounter{enumi}{1}\\item The river carries sand and gravel.\\end{enumerate}",
                   "\\begin{figure}[h]\\centering\\rule{2cm}{5pt}\\caption{The channel and its banks.}\\label{x}\\end{figure}"),
        "table": (fancy % "\\thepage\\ Rivers and sand of the north" + "\\renewcommand{\\tablename}{Extended Data Table}\\setcounter{table}{1}\\setcounter{page}{2}", "The river carries sand.",
                  "\\begin{table}[h]\\caption{Loads of the river.}\\label{x}\\begin{tabular}{l}sand\\end{tabular}\\end{table}"),
        "heading": (fancy % "2 Methods of the survey" + "\\setcounter{section}{1}", "\\section{Methods of the survey}", "\\subsection*{Data from the gauges}\\label{x}Every gauge was read twice."),
        "running text": ("\\pagestyle{empty}\\setcounter{section}{1}", "\\section{Methods of the survey}", "Every gauge\\label{text:x} was read twice."),
    }
    for name, (preamble, top, bottom) in cases.items():
        main = lambda margin: ("\\documentclass{article}\n\\usepackage{amsmath}\n%s\n\\addtolength{\\topmargin}{%s}\\addtolength{\\textheight}{-%s}\n" % (preamble, margin, margin)
                               + "\\begin{document}\n" + top + "\n\nThe first words after it are the same in both.\n\n\\vspace{%dpt}\n\n" % 330
                               + "Here the water is deep.\n\n\\vspace{%dpt}\n\n" % 70 + bottom + "\n\n\\vspace{100pt}\n\nThe last words.\n\\end{document}\n")
        P = td / name.replace(" ", "_")
        ours, _ = _label_pages(P, main("0pt"))
        other, _ = _label_pages(td / "other" / P.name, main("100pt"))
        count = [len(pymupdf.open(p / "build/main.pdf")) for p in (P, td / "other" / P.name)]
        x, = ours                     # a label in running text has a page only when its name says that it marks the text
        assert (ours[x], other[x], count) == ("1", "2", [2, 2]), (name, ours, other, count)
        shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
        assert _label_pages(P, main("0pt"))[0] == ours, name
        shutil.copy(td / "other" / P.name / "build/main.pdf", P / "raw/paper.pdf")
        pages, said = _label_pages(P, main("0pt"))
        assert pages[x] is None and "could not be confirmed" in said, (name, pages, said)
        if name == "running text":                          # a name that does not say so has the number of the section, whose heading is on page 1: \\ref and the place agree while the text stays
            bare = main("0pt").replace("{text:x}", "{x}").replace("\\setcounter{section}{1}", "")
            for published, stays in ((P, True), (td / "other" / P.name, False)):
                Q = td / f"bare_{stays}"
                _label_pages(Q, bare)
                _label_pages(td / f"bare_published_{stays}", main("0pt" if stays else "100pt").replace("{text:x}", "{x}").replace("\\setcounter{section}{1}", ""))
                shutil.copy(td / f"bare_published_{stays}/build/main.pdf", Q / "raw/paper.pdf")
                pages, said = _label_pages(Q, bare)
                assert pages == {"x": "1" if stays else None} and stays == ("None was guessed: x (" not in said), (pages, said)


def test_page_check_rules(td):
    """Each rule of labelpages.py by itself, on a pair of small documents: our build and the published PDF."""
    import labelpages
    import random_labels
    made = {}

    def built(source):
        if source not in made:
            made[source] = random_labels.build_with_anchors(td / str(len(made)), source, passes=2 if "\\listof" in source else 1)
        return made[source]

    def kept(ours, theirs, preamble="", published=None):
        """The labels of our build that keep their page. Without our own check of the look of whole pages, unless `published` changes the PDF."""
        document = lambda body: "\\documentclass{article}\n\\usepackage{amsmath,graphicx}\n" + preamble + "\n\\begin{document}\n" + body + "\n\\end{document}\n"
        (a, labels), (b, _) = built(document(ours)), built(document(theirs))
        return {name.removeprefix("text:") for name in labels} - set(random_labels.lost(a, published(b) if published else b, labels))

    river = "The river carries sand and gravel from the hills to the sea, and it cuts new channels into the plain every spring."
    gauge = "Every gauge was read twice a day by two people who did not know the result of each other."
    other = "Nothing else on this page is like the page of the other document."
    hill = "Snow stays on the northern hills until May and feeds the smaller streams for some weeks after that."
    new = "\n\n\\newpage "
    thms = "\\newtheorem{thm}{Theorem}\\pagestyle{empty}"

    # the text of the object has to be there, on this page only, and as often as in our build
    item = f"\n\nThe survey of the river has one step, which the people of the valley carry out in spring.\n\\begin{{enumerate}}\\item \\label{{x}}{gauge}\\end{{enumerate}}"
    assert kept(river + item, other + item) == {"x"}
    assert not kept(river + item + new + river, river + new + item + river), "it is on the next page"
    assert not kept(river + item + new + item.replace("\\label{x}", ""), other + item + new + item.replace("\\label{x}", "")), "nothing tells two copies apart"
    assert not kept(river + item, other + item + new + item.replace("\\label{x}", "")), "one copy more in the published PDF"
    assert not kept(river + item + new + item.replace("\\label{x}", ""), other + item), "one copy less in the published PDF"
    # the same words in letters of another size are something else, such as a heading in the table of contents
    small = new + f"Twice. {{\\footnotesize\\begin{{enumerate}}\\item {gauge}\\end{{enumerate}}}}"
    assert kept(river + item + small, other + item + small) == {"x"}
    # the published PDF can break a line, and the page, earlier than ours: only the first part of a long line counts
    words = gauge.split()
    broken = item.replace(gauge, " ".join(words[:14]) + "\\pagebreak\\linebreak{} " + " ".join(words[14:]))
    assert kept(river + item, river + broken) == {"x"}

    # a label between two paragraphs can stay on the page before its text: what stands before it has to be there too
    between = f"{gauge}\n\n\\label{{x}}\n\n{river}"
    assert kept(other + "\n\n" + between, "Something else.\n\n" + between) == {"x"}
    assert not kept(other + new + between, "Something else. " + gauge + new + river + "\\label{x}"), "the text before it is on another page"
    # a label whose text starts on the next page of our own build
    foot = f"{river}\\vspace*{{530pt}}\n\n\\label{{x}}\\begin{{enumerate}}\\item {gauge}\\end{{enumerate}}"
    source = "\\documentclass{article}\n\\begin{document}\n%s\n\\end{document}\n" % foot
    pdf, labels = built(source)
    assert labels["x"]["start"][0] == labels["x"]["page"] + 1 and random_labels.lost(pdf, pdf, labels) == ["x"], labels
    # what stands before the label is the text printed last before it, and it is above the label, not between the label and its text
    sand = "\\hbox{Sand of the north, gravel of the south and water of the west, all from the last year}"
    assert not kept(f"Water.{new}{gauge}\n\n\\label{{x}}{sand}\n\n{river}", f"{gauge}\n\n\\label{{x}}{new}{sand}\n\n{river}"), "the label is on page 1"
    # both sides of a label in running text
    inside = lambda first, second: f"{first}\\label{{x}} {second}"
    assert kept(river + "\n\n" + inside(gauge, hill), other + "\n\n" + inside(gauge, hill)) == {"x"}
    assert not kept(river + "\n\n" + inside(gauge, hill), river + gauge + new + "\\label{x}" + hill), "only the text before it is there"
    assert not kept(other + new + inside(gauge, hill), other + gauge + new + hill + "\\label{x}"), "only the text after it is there"
    copy = f"{gauge} {hill}"         # printed twice; the page break is in the second copy of our build and in the first of the published PDF, at the label
    assert not kept(new + inside(gauge, hill) + "\n\n" + gauge + new + hill, gauge + "\\label{x}" + new + hill + "\n\n" + copy + new)
    assert not kept(new + "Sand" + "\\label{x} " + hill + " Sand.", "Sand\\label{x}" + new + hill + " Sand."), "one word before the label, on the page before"

    # Two objects that are printed alike. In our build something stands between the second one and the text before it: a page break with the number
    # of the page, a header, or the head of a table. In the published PDF that is so for the first one, which is on another page. Only the
    # object's own line tells that there are two
    alike = {"formula": "\\begin{equation}q = w h\\tag{P}%s\\end{equation}", "row": "\\begin{center}\\begin{tabular}{ll}%sbasalt & 2\\end{tabular}\\end{center}",
             "box": "\n\n\\noindent\\fbox{Sand and water%s}"}
    for name, thing in alike.items():
        first, second = thing % "\\label{x}", thing % ""
        assert not kept(river + new + river + new + gauge + first + new + gauge + new + second, gauge + new + first + new + gauge + second + new + river), name
        assert kept(river + "\n\n" + gauge + first, other + "\n\n" + gauge + first) == {"x"}, name
    # the same for a label at the end of a short line, when the text after it goes on on the next page as well
    after = "\n\nSnow stays in the north.%s\n\nThe water is deep there."
    first, second = "\n\nBasalt.\\label{x}", "\n\nBasalt."
    assert kept(river + "\n\n" + gauge + first + after % "", other + "\n\n" + gauge + first + after % "") == {"x"}
    assert not kept(river + new + river + new + gauge + first + after % "" + new + gauge + new + second + after % new,
                    gauge + new + first + after % new + "\n\n" + gauge + second + after % "" + new + river)

    # the published PDF has one object more, so its Theorem 2 is our Theorem 1, and what is our Theorem 2 stands on another page
    theorem = lambda mark: f"\\begin{{thm}}{mark}Every river ends in the sea.\\end{{thm}}\n\n"
    caption = lambda mark: f"\\begin{{figure}}[h]\\centering\\rule{{2cm}}{{1cm}}\\caption{{{gauge}}}{mark}\\end{{figure}}\n"
    formula = lambda mark: f"\\begin{{equation}}q = w h{mark}\\end{{equation}}"
    for thing, more in (theorem, "\\begin{thm}Sand.\\end{thm}"), (caption, "\\begin{figure}[h]\\caption{Sand.}\\end{figure}"), (formula, "\\begin{equation}a\\end{equation}"):
        assert not kept(river + thing("") + new + hill + thing("\\label{x}") + new + other, more + river + new + thing("") + new + hill + thing("") + other, thms), thing("")
        assert kept(river + "\n\n" + gauge + thing("\\label{x}") + new + hill, other + "\n\n" + gauge + thing("\\label{x}") + new + hill, thms) == {"x"}, thing("")

    # a high formula, whose number is alone on its line
    tall = lambda mark: "\\begin{equation}\\left(\\begin{array}{c}a\\\\+\\\\b\\end{array}\\right)%s\\end{equation}" % mark
    assert not kept(river + tall("") + new + gauge + tall("\\label{x}") + new, river + "\\begin{equation}+\\end{equation}" + new + gauge + tall("") + new + gauge + tall(""), thms)
    # the same with other numbers that tell two texts apart: the marker of an item, the number of a line, and a citation, here in another order
    items = lambda *texts: "\\begin{enumerate}" + "".join(f"\\item {text}" for text in texts) + "\\end{enumerate}"
    letter = "\\pagestyle{empty}\\renewcommand\\labelenumi{(\\alph{enumi})}"
    assert kept(river + items("Basalt.", "\\label{x}Basalt."), other + "\n\n" + river + items("Basalt.", "Basalt."), letter) == {"x"}
    lies = ["Basalt lies deep there."] * 5
    assert not kept(river + items(*lies[1:], "\\label{x}" + lies[0]) + new, river + items("Snow.", *lies[1:], new + lies[0]), letter), "(e) is (f) there"
    line = lambda number, mark="": f"\n\n\\noindent\\llap{{{number}\\quad}}{mark}Basalt lies here.\n\n{gauge}"
    assert not kept(line(1) + line(2, "\\label{x}") + new, line(2) + new + line(3), "\\pagestyle{empty}"), "a line more"
    # as lineno prints them: each fifth line has a number, after the line and left of it
    fifth = lambda *numbers: "".join(f"\n\n\\noindent{'\\label{x}' if number == '5' else ''} Basalt.\\rlap{{\\kern-90pt {number}}}\n\n{gauge}" for number in numbers)
    assert not kept(river + new + fifth("", "5", "") + new + gauge, fifth("", "") + new + fifth("5") + river, "\\pagestyle{empty}"), "one more line without a number"
    cited = lambda number, mark="": f"\n\n{mark}Basalt lies here [{number}].\n\n{gauge}"
    assert not kept(cited(1) + cited(2, "\\label{x}") + new, cited(2) + new + cited(1), "\\pagestyle{empty}"), "another order"

    # the label of a long table is after its last row, and the caption can be on the page before
    rows = lambda text: "\\\\ ".join(f"{word} & {k}" for k, word in enumerate(text.split()))
    long = lambda gap, caption="Loads of all rivers": f"\\begin{{longtable}}{{ll}}\\caption{{{caption}}}\\\\ {rows('Basalt granite marble')}\\\\{gap} {rows('slate chalk flint opal agate')}\\label{{x}}\\end{{longtable}}"
    tables = "\\usepackage{longtable}"
    assert kept(river + long(""), other + long(""), tables) == {"x"}
    assert not kept(river + new + long(""), other + long("\\pagebreak"), tables), "the caption is on page 1"
    assert not kept(river + long("\\pagebreak"), other + long("\\pagebreak"), tables), "the caption is on page 1 of both"
    assert kept(river + "\\listoftables " + new + long(""), other + "\\listoftables " + new + long(""), tables + "\\setcounter{page}{4}") == {"x"}, "the list of tables is not the caption"

    # two columns: the label is at the right edge of the first one, and the line beside it in the second one is not its own
    side = lambda left, right: f"\\noindent\\begin{{minipage}}[t]{{160pt}}{left}\\end{{minipage}}\\hspace{{12pt}}\\begin{{minipage}}[t]{{160pt}}{right}\\end{{minipage}}\n\n"
    mark = "\\noindent\\hbox to 160pt{Tag of the north\\hfil 7\\label{x}}"
    assert not kept(side(mark, gauge) + new + river, side("Another line of words.", gauge) + new + mark + river)
    assert kept(river + side(mark, gauge) + new + river, "Another first line.\n\n" + river + side(mark, gauge) + new + river) == {"x"}
    # a formula whose number is alone on its line: the text above it and the number of the page at its foot are not that formula
    paged = "\\pagestyle{plain}\\setcounter{equation}{0}\\textheight=300pt\\footskip=20pt"
    formula = "\\begin{equation}+ = -\\label{x}\\end{equation}"
    assert kept(other + "\n\n" + gauge + formula, river + "\n\n" + gauge + formula) == {"x"}
    assert not kept("\\thispagestyle{empty}" + other + "\n\n" + gauge + formula + new, "\\thispagestyle{empty}\\vspace*{0pt}\\vfill " + gauge + "\n\n\\hfil 1\\hfil\\newpage\\setcounter{equation}{0}\\begin{equation}+ = -\\tag{B}\\end{equation}", paged)

    high = "\\begin{equation}\\left(\\begin{array}{c}a\\\\+\\\\b\\end{array}\\right)\\label{x}\\end{equation}"
    assert kept(river + high + new + "Gauge 1.", river + high + "Sand." + new + "Gauge 1.") == set(), "nothing but its number is on its line, and that is printed on two pages"
    # the published PDF has one formula more, so the same number belongs to another formula
    assert kept(river + high + new + other, hill + "\n\n" + river + high + new + other, "\\pagestyle{empty}") == {"x"}
    assert not kept(river + high + new + other, river + "\\begin{equation}+\\end{equation}" + new + high + other, "\\pagestyle{empty}")
    # the label of a box is in the first line of the box, or above it
    for lift in "\\kern-14pt", "\\kern-6pt":
        box = f"\\hbox{{\\label{{x}}}}\\nobreak{lift}\\noindent {gauge}"
        assert kept(river + "\n\n" + box, river + "\n\n" + box + " " + hill) == {"x"}, lift

    # a label in a float has the page of the caption, and no other text near it counts: not the end of the caption, not the text below it
    figure = lambda caption, first="": f"\\begin{{figure}}[h]\\centering {first}\\rule{{2cm}}{{1cm}}\\caption{{{caption}}}\\label{{x}}\\end{{figure}}\n"
    assert kept(river + figure(gauge) + other, other + figure(gauge) + river) == {"x"}
    assert not kept(river + "\n\nHere \\textbf{Figure 1: Sand.} stands in the text." + new + figure("Sand of the north.") + river, river + new + "Figure 1 shows sand." + new + figure("Sand of the north."))
    # the number at the start of a line of text is not the caption, which stands between the points that LaTeX recorded
    short = lambda text: f"{text}\n\n\\noindent Figure 1 shows sand.\n\n\\begin{{figure}}[h]\\centering\\rule{{2cm}}{{1cm}}\\caption[Short]{{Gravel.}}\\label{{x}}\\end{{figure}}\n"
    assert kept(short(river), short(other)) == {"x"}
    assert not kept(short(river) + new + other, other + "\n\n\\noindent Figure 1 shows sand." + new + figure("Gravel.")), "the text stayed, the figure moved"
    # two lines start like the caption, and only LaTeX could tell which one it is
    twice = lambda text: f"{text}\n\n\\noindent Figure 1: Gravel and sand, which people carry to the gauge.\n\n"
    drift = figure("Gravel and sand, which the river takes to the sea.")
    assert not kept(twice(river) + drift + new + other, twice(other) + new + drift)
    # a class can leave out the list of figures; then the label has the number of the caption
    silent = "\\renewcommand\\addcontentsline[3]{}"
    assert kept(river + figure(gauge), other + figure(gauge), silent) == {"x"}
    # a label in a wrapped figure has no paragraph of its own, and the paragraph after the next label does not stand for it
    pdf, labels = built("\\documentclass{article}\\usepackage{wrapfig}\\begin{document}" + river + "\n\n\\begin{wrapfigure}{r}{3cm}\\rule{2cm}{1cm}\\caption{Sand}\\label{x}\\end{wrapfigure}\n"
                        + "\\label{y}\n\n" + gauge * 3 + "\\end{document}")
    text = labelpages.Printed(pdf)
    text.marks = {99: [(0, (1, 0, 0, -1, text.at[9][1] + 1, text.at[9][2]))]}
    assert labels["x"]["mode"] == "x" and text.row(0, text.point(0, 99)) and labelpages._own_text(text, {**labels["x"], "at": 99}) == [], labels
    # a header is a paragraph of its own, which LaTeX sets between this label and its text
    head = "\\makeatletter\\def\\@oddhead{\\vbox{\\hsize=5cm\\noindent Page \\thepage\\ of the survey\\par}}\\makeatother"
    pdf, labels = built(f"\\documentclass{{article}}{head}\\begin{{document}}{river}\n\n\\label{{x}}\\newpage {gauge}\\end{{document}}")
    assert labels["x"]["start"][0] == 2, labels

    # an object without text of its own: both PDFs have to look the same from the first page to the page after it
    bare = "\\begin{figure}[h]\\centering\\rule{2cm}{1cm}\\label{x}\\end{figure}\n"
    pages = [f"Here the {name} of the bank lies deep.\n\n" for name in ("sand", "gravel", "water", "silt")]
    same = pages[0] + new + pages[1] + bare + new + pages[2] + new + pages[3]
    assert kept(same, same + " More.") == {"x"}
    assert not kept(same, same.replace("Here the sand", "There the sand")), "the first page differs"
    assert not kept(same, same.replace("Here the water", "There the water")), "the page after it differs"
    assert not kept(same, pages[0] + new + bare + pages[1] + new + pages[2] + new + pages[3]), "it stands at another place"
    assert not kept(same, same.replace(bare, "\\vspace*{60pt}")), "it is not there"
    assert not kept(same, same.replace("gravel", "gravle")), "another word"
    assert not kept(same.replace(bare, bare + "Silt."), same.replace(bare, bare + "\\vspace*{9pt}Silt.")), "a line stands lower"
    rows = lambda first: "".join((f"\\begin{{figure}}[h]\\rule{{2cm}}{{1cm}}{'\\label{x}' if i == first + 1 else ''}\\end{{figure}}\n" if first <= i < first + 3 else "") + "Sand.\n\\newpage " for i in range(6))
    assert not kept(rows(1), rows(2)), "three figures that look alike, one page later"
    # arXiv's stamp up the margin of the first page of the published PDF is no difference

    def stamped(pdf):
        doc = pymupdf.open(pdf)
        doc[0].insert_text((20, 500), "arXiv:2401.00005v1  [physics.geo-ph]  3 Jan 2024", fontsize=20, rotate=90)
        doc.save(str(td / "stamped.pdf"))
        return td / "stamped.pdf"

    assert kept(same, same, published=stamped) == {"x"}
    # LaTeX does not follow rotated text: on a page in landscape its points mean nothing, but a caption is found by its number and text
    wide = lambda text, inside: f"{text}\\begin{{landscape}}{river}\n\n{inside}\\end{{landscape}}{text}"
    for inside, expected in ((item, set()), (figure("Sand of the north."), {"x"})):
        assert kept(wide("Sand.", inside), wide("Gravel.", inside), "\\usepackage{pdflscape}") == expected, inside
    # on a page in landscape too, a label can stay on the page before its text
    left = "\\documentclass{article}\\usepackage{pdflscape}\\begin{document}\\begin{landscape}%s\\vspace*{327pt}\n\n\\label{x}\\begin{itemize}\\item %s\\end{itemize}\\end{landscape}\\end{document}" % (river, gauge)
    pdf, labels = built(left)
    assert (labels["x"]["page"], labels["x"]["start"][0]) == (1, 2) and random_labels.lost(pdf, pdf, labels) == ["x"], labels
    # two pages printed on one sheet: LaTeX counts its own pages, and the PDF has fewer
    sheets = "\\usepackage{pgfpages}\\pgfpagesuselayout{2 on 1}[a4paper,landscape]"
    assert not kept(river + new + hill + new + item + new + other, river + new + hill + new + item + new + other, sheets)
    paged = river + new + figure(gauge) + (new + hill) * 4
    assert kept(paged, paged) == {"x"} and not kept(paged, paged, sheets), "page 2 of LaTeX is on sheet 1, also when both PDFs look the same"
    # a page without text proves nothing
    assert not kept("\\pagestyle{empty}\\rule{2cm}{1cm}\\label{x}", "\\pagestyle{empty}\\rule{2cm}{2cm}\\label{x}")


def test_pages_that_only_seem_to_look_the_same(td):
    """Two objects change places that differ in a sign, a colour, a font, a line style or the pixels of a picture. Letters and outlines of the two pages are the same."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    for name, colour in ("red", (200, 30, 30)), ("blue", (30, 30, 200)), ("pale", (225, 225, 225)), ("paler", (250, 250, 250)):
        picture = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 40, 20), False)
        picture.set_rect(picture.irect, colour)
        picture.save(str(td / f"{name}.png"))
    formula = lambda x: f"\\begin{{equation}}\\label{{%s}}{x}\\tag{{$*$}}\\end{{equation}}"
    figure = lambda x: f"\\begin{{center}}\\label{{%s}}{x}\\end{{center}}"
    photo = lambda name: figure(f"\\includegraphics[width=3cm]{{{td}/{name}.png}}")
    drawing = lambda how: figure(f"\\tikz\\draw[{how}] (0,0) rectangle (3,1);")
    pairs = {"sign": (formula("A\\cup B"), formula("A\\cap B")), "order": (formula("a \\le b"), formula("a \\ge b")), "plus": (formula("a+b"), formula("a-b")), "prime": (formula("x'"), formula("x")),
             "font": (formula("\\mathbf{A}"), formula("\\mathsf{A}")), "ink": (formula("\\color{black}A"), formula("\\color[rgb]{0,0,.3}A")), "photo": (photo("red"), photo("blue")),
             "pale photo": (photo("pale"), photo("paler")), "fill": (drawing("fill=red"), drawing("fill=blue")), "line": (drawing(""), drawing("dashed")),
             "slope": (figure("\\tikz\\draw (0,0) -- (2mm,2mm);"), figure("\\tikz\\draw (0,2mm) -- (2mm,0);"))}
    source = lambda first, second: ("\\documentclass{article}\\usepackage{amsmath,tikz}\\begin{document}\nThe river carries sand from the hills to the sea.\n\n" + first % "a" + "\n\nSnow melts late in the north."
                                    "\\newpage\nThe gauge stands on the left bank.\n\n" + second % "b" + "\n\nGrain settles where the slope is low.\n\\end{document}\n")

    def pair(name):
        first, second = pairs[name]
        ours, labels = random_labels.build_with_anchors(td / name / "ours", source(first, second), passes=1)
        theirs, _ = random_labels.build_with_anchors(td / name / "theirs", source(second, first), passes=1)
        return name, random_labels.lost(ours, ours, labels), random_labels.lost(ours, theirs, labels)

    with ThreadPoolExecutor(4) as pool:
        for name, same, swapped in pool.map(pair, pairs):
            assert (same, swapped) == ([], ["a", "b"]), (name, same, swapped)
    # a line or a word too pale for the comparison of the pictures counts by its place
    def pale(name, *boxes, at=700, word="Silt"):
        page = pymupdf.open().new_page()
        page.insert_text((60, 60), "Sand")
        page.insert_text((60, at), word, color=(.99, .99, .99))
        for box in boxes:
            page.draw_rect(box, color=(.99, .99, .99))
        page.parent.save(str(td / name))
        return labelpages.Printed(td / name)
    lines = pale("p1.pdf", (60, 80, 200, 90))
    assert labelpages._same_look(lines, lines, 0) and not labelpages._same_look(lines, pale("p2.pdf", (60, 180, 200, 190)), 0) and not labelpages._same_look(lines, pale("p3.pdf"), 0)
    assert not any(labelpages._same_look(lines, pale("p4.pdf", (60, 80, 200, 90), **more), 0) for more in ({"at": 600}, {"word": "Sift"}))
    # what is printed beside the paper is on no page
    beside = "\\documentclass{article}\\begin{document}The river.\n\n%s\n\\newpage The gauge.\n\n%s\n\\end{document}"
    hidden = "\\noindent\\rlap{\\hspace*{700pt}Sand and gravel\\label{x}}"
    ours, labels = random_labels.build_with_anchors(td / "beside", beside % (hidden, ""), passes=1)
    assert random_labels.lost(ours, ours, labels) == ["x"]
    # a box that is printed twice, the second time so far right that its label is beside the paper: LaTeX calls the page of the second time the label's
    box = "\\newsavebox\\keep\\savebox\\keep{Sand and gravel of the lower river\\label{x} from the hills.}\\usebox\\keep"
    (ours, labels), (theirs, _) = (random_labels.build_with_anchors(td / f"twice{k}", beside % (box + again, last), passes=1) for k, (again, last) in enumerate((
        ("\n\n\\noindent\\hspace*{400pt}\\usebox\\keep", "Water."), ("", "\\noindent\\hspace*{400pt}\\usebox\\keep"))))
    assert labels["x"]["page"] == 1 and random_labels.lost(ours, theirs, labels) == ["x"]


def test_objects_that_differ_a_little(td):
    """The whole of an object's own text counts, with its signs: two objects that change places differ in one sign, one word at the end of a long caption, the first
    letter of a long formula, or only in the figure above equal captions. And one long formula less in the published PDF moves the others up."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    around = ("The river carries sand from the hills to the sea.", "Snow melts late in the north and feeds the lake.")
    document = lambda preamble, *pages: ("\\documentclass{article}\\usepackage{amsmath,array,longtable,breqn,tikz}\\newtheorem{thm}{Theorem}\\pagestyle{empty}" + preamble + "\\begin{document}\n" + "\n\\newpage\n".join(f"This is the {name} reach. {around[0]} Now the {name} result follows.\n\n{page}\n\nSo much for the {name} reach. {around[1]}" for name, page in zip(("first", "second"), pages))
                                         + "\n\\end{document}\n")
    formula = lambda text, name: f"\\begin{{equation}}\\label{{{name}}}{text}\\end{{equation}}"
    figure = lambda box, caption, name: f"\\begin{{figure}}[h]\\centering\\fbox{{{box}}}\\caption{{{caption}}}\\label{{{name}}}\\end{{figure}}"
    long = lambda first: first + "".join(f"+a_{{{k}}}" for k in range(10, 34))
    split = lambda first: f"\\begin{{split}}{first}&=" + "\\\\ &".join("".join(f"+a_{{{k}}}" for k in range(10 * i, 10 * i + 9)) for i in range(1, 4)) + "\\end{split}"
    wide = "Learning curves of all methods over the whole year, with the mean of five seeds, on "
    pairs = {"sign": [formula(f"a+b+c+d {sign} 0", "%s") for sign in "<>"], "prime": [formula("x'+y+z", "%s"), formula("x+y'+z", "%s")], "case": [formula("a+b+c=X", "%s"), formula("a+b+c=x", "%s")],
             "long formula": [formula(split(first), "%s") for first in "XY"], "equal captions": [figure(box, "Results.", "%s") for box in ("Sand", "Clay")],
             "end of a caption": [figure("Net", wide + name, "%s") for name in ("Iris.", "Wine.")], "formula in a caption": [figure("Net", f"{wide}data with $x {sign} 0$.", "%s") for sign in "<>"],
             "label in front": [figure("Net", "\\label{%s}" + wide + name, "none") for name in ("Iris.", "Wine.")]}

    def pair(name):
        first, second = pairs[name]
        sources = document("", first % "a", second % "b"), document("", second % "b", first % "a")
        (ours, labels), (theirs, _) = (random_labels.build_with_anchors(td / name.replace(" ", "_") / str(k), source, passes=1) for k, source in enumerate(sources))
        other, _ = random_labels.build_with_anchors(td / name.replace(" ", "_") / "other", sources[0].replace("The end", "").replace("\\end{document}", "\n\nOne line more.\\end{document}").replace("\\begin{document}", "\\begin{document}First of all, "), passes=1)
        wrong = {"a", "b"} - set(random_labels.lost(ours, theirs, labels))
        return name, wrong, {"a", "b"} & set(random_labels.lost(ours, other, labels))

    # the whole of a theorem, a heading, a table or a formula: what differs is later, or an index, a font, an accent, a line, a colour
    theorem = lambda text: f"\\begin{{thm}}\\label{{%s}}{text}\\end{{thm}}"
    shared = "For every river the load is bounded by the slope of the bank and the depth of the channel at each gauge, and in all years "
    row = lambda last: "\\begin{align}\\label{%s} a &= b \\\\ c &= " + last + " \\notag\\end{align}"
    rows = lambda last: "\\begin{longtable}{ll}\\caption{Loads of the river.}\\label{%s}\\\\ sand & 1\\\\ gravel & 2\\\\ " + last + "\\end{longtable}"
    heading = lambda text: f"\\subsection*{{{text}}}\\label{{%s}}"
    # items have their number in front, and those of two lists or pages can be equal; theorems whose first lines are equal have no page at all
    item = lambda text: f"\\begin{{enumerate}}\\setcounter{{enumi}}{{\\value{{page}}}}\\item\\label{{%s}}{text}\\end{{enumerate}}"
    pairs |= {"end of a theorem": [theorem(shared + x) for x in ("the flow is stable.", "no lake has this property.")], "end of a long theorem": [theorem(shared * 10 + x) for x in ("the flow is stable.", "no lake has this property.")],
              "comma": [item(shared + x) for x in ("sand, and gravel is known.", "sand; and gravel is known.")], "end of an item": [item(shared + x) for x in ("the flow is stable.", "no lake has this property.")],
              "colour in a theorem": [theorem(x) for x in ("The load of the river is known.", "The \\colorbox{yellow}{load} of the river is known.")],
              "star": [formula(f"f{x}*=g", "%s") for x in "_^"], "only a sign": [formula(x, "%s") for x in ("=", "\\neq")], "tall bar": [formula(f"f=a\\left{x}\\begin{{array}}{{c}}a\\\\b\\end{{array}}\\right.", "%s") for x in ".|"], "colour in another row": [formula(f"\\begin{{split}}{x}a &= {x}b+c \\\\ &= d+e \\\\ &= f+g+h\\end{{split}}", "%s") for x in ("", "\\color{red}")], "rule in a matrix": [formula(f"x=\\begin{{array}}{{{x}}}a & b\\\\ c & d\\end{{array}}", "%s") for x in ("cc", "c|c")],
              "rule elsewhere": [formula(f"x=\\begin{{array}}{{{x}}}a & b & c\\\\ d & e & f\\end{{array}}", "%s") for x in ("c|cc", "cc|c")],
              "sketch in a formula": [formula(f"Mxyz=\\vcenter{{\\hbox{{\\tikz\\draw (0,{x}) -- (1,{y});}}}}", "%s") for x, y in ((0, 1), (1, 0))],
              "one of two figures": ["\\begin{figure}[h]\\begin{minipage}{4cm}\\rule{%s}{1cm}\\caption{River.}\\label{%%s}\\end{minipage}\\hfill\\begin{minipage}{4cm}\\rule{2cm}{%s}\\caption{Sand.}\\end{minipage}\\end{figure}" % x
                                     for x in (("2cm", "1cm"), ("3cm", ".9cm"))],
              "grey sign": [formula(x, "%s") for x in ("=", "\\color{gray}=")],
              "a sign after a formula in the text": ["Then it is $O(xy)$." + formula(x, "%s") for x in ("=", "\\neq")],
              "display in a theorem": [theorem(f"The river ends in the sea. \\[ x = {x} \\] It is so.") for x in "yz"],
              "index": [formula(f"a+b+c=x{x}2", "%s") for x in "_^"], "script": [formula(f"{x}+b+c", "%s") for x in ("L", "\\mathcal{L}")], "arrow": [formula(f"{x}+b+c", "%s") for x in ("x", "\\vec{x}")],
              "overline": [formula(f"\\{x}{{a+b}}+c", "%s") for x in ("overline", "underline")], "root": [formula(x, "%s") for x in ("\\sqrt{a+b}+c", "\\sqrt{a}+b+c")], "bar": [formula(x, "%s") for x in ("\\frac{a}{b}+cxyz", "\\genfrac{}{}{0pt}{}{a}{b}+cxyz")], "frame": [formula(x, "%s") for x in ("a+b+c", "\\boxed{a+b+c}")],
              "fraction": [formula(x, "%s") for x in ("\\frac{a+b}{c}+dxyz", "\\frac{a+b}{c+dxyz}")], "colour": [formula(x, "%s") for x in ("a+b+c", "\\color{red}a+b+c")],
              "other row": [row(x) for x in "de"], "last row of a table": [rows(x) for x in ("clay & 3", "mud & 4")],
              "heading": [heading(x) for x in ("Upper bounds", "Upper Bounds")], "index later on": [item(shared + f"x{x}2 is known.".replace("x_2", "$x_2$").replace("x^2", "$x^2$")) for x in "_^"],
              "size later on": [item(shared + x) for x in ("the load is known.", "the {\\scriptsize load} is known.")],
              "typewriter": [theorem(f"The {x} of the river is known.") for x in ("load", "\\texttt{load}")]}

    with ThreadPoolExecutor(4) as pool:
        for name, wrong, lost in pool.map(pair, pairs):
            assert not wrong, (name, wrong)
            assert not lost or name in ("equal captions", "formula in a caption", "end of a theorem", "end of a long theorem", "colour in a theorem", "display in a theorem", "typewriter", "only a sign", "grey sign", "one of two figures", "a sign after a formula in the text", "last row of a table"), (
                name, "a label that did not move lost its page", lost)       # their letters, or those of the first line, are equal
    # one of two equal formulas is another one there, with the same letters: the label's own may be the one that is gone
    two = lambda sign: "Sand is\n" + formula(f"xy{sign}ab", "a").replace("equation", "equation*") + "Gravel is\n" + formula("xy=ab", "b").replace("equation", "equation*")
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"gone{k}", document("", two(sign)), passes=1) for k, sign in enumerate(("=", "\\neq ")))
    assert set(random_labels.lost(ours, ours, a)) == set() and set(random_labels.lost(ours, theirs, a)) == {"a", "b"}
    # one of two equal formulas is gone, and it may be the label's own: the other one is the last on the page, so nothing after it can tell
    twin = "\\begin{equation*}%sa+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z+a+b+c+d+e+f\\end{equation*}"
    twins = lambda first: "\\documentclass{article}\\usepackage{amsmath}\\begin{document}\n" + first + shared + twin % "" + "\n\\newpage The gauge.\n\\end{document}\n"
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"twins{k}", twins(first), passes=1) for k, first in enumerate((twin % "\\label{a}", "")))
    assert random_labels.lost(ours, theirs, a) == ["a"] and random_labels.lost(ours, ours, a) == []
    # another version of TeX or a font package: \cref prints another word further on, also in a caption, and an index is a little larger. No object moved
    text = "\\begin{thm}\\label{a}" + shared + "%s\\end{thm}" + figure("Net", wide + "all rivers of the north and of the south, as %s says.", "b") + "\n\nSo it goes on for all the other gauges of the valley.\n\n" + formula("a_b+c_d=x_{yz}", "c")
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"version{k}", document(sizes, text % (word, word)), passes=1) for k, (word, sizes) in
                              enumerate((("the appendix shows", ""), ("the section shows", "\\DeclareMathSizes{10}{10}{7.6}{5}"))))
    assert set(random_labels.lost(ours, theirs, a)) == set()
    # a formula without letters at the top of a page, where nothing but its number is text
    top = lambda first, second: ("\\documentclass{article}\\usepackage{amsmath}\\pagestyle{empty}\\begin{document}" + formula(first, "a") + "\\newpage " + formula(second, "b") + "\\end{document}")
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"top{k}", top(*signs), passes=1) for k, signs in enumerate((("=", "\\neq"), ("\\neq", "="))))
    assert random_labels.lost(ours, ours, a) == [] and random_labels.lost(ours, theirs, a) == ["a", "b"]
    # with other spaces, a line of text and a formula cannot be compared as pictures. Then the letters are, one by one
    wider = "\\thickmuskip=6mu\\medmuskip=5mu\\spaceskip=.45em "
    text = [formula(x, name) for x, name in (("\\overline{a}+b+c=dxyz", "a"), ("a+\\overline{b}+c=dxyz", "b"))] + ["\\subsection*{Loads}\\label{c}Every gauge of the valley was read twice."]
    (ours, a), (theirs, _), (swapped, _) = (random_labels.build_with_anchors(td / f"wider{k}", document("", x, y + "\n\n" + text[2]).replace("\\begin{document}", "\\begin{document}" + spaces), passes=1)
                                           for k, (x, y, spaces) in enumerate(((text[0], text[1], ""), (text[0], text[1], wider), (text[1], text[0], wider))))
    assert random_labels.lost(ours, theirs, a) == [] and random_labels.lost(ours, swapped, a) == ["a", "b"]
    here, there = labelpages.Printed(ours), labelpages.Printed(swapped)
    k, m = here.text.index("abcdxyz"), there.text.index("abcdxyz")
    assert not labelpages._same_drawing(here, there, k, k + 7, m, False)
    for letter in there.at[m:m + 7]:
        letter[9] += 3
    assert labelpages._same_cells(here, there, k, k + 7, m), "a letter that is a part of a ligature in one of them has another width there and cannot be compared"
    there.at[m][8] = "Times"
    assert not labelpages._same_cells(here, there, k, k + 7, m), "in another font nothing can be compared, and no formula is proven"
    # lines that end elsewhere: hyphens there are no signs of the text, and a bracket belongs to the letter after it
    broken = "\\label{a}Every gauge of the valley was read. " + "Measurements (every morning) and interpretations (every evening) of extraordinary sedimentation, transportation and cut-off, run-off, spin-off, drop-off, take-off follow. " * 5
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"broken{k}", document(f"\\addtolength{{\\textwidth}}{{-{k * 9}pt}}", broken), passes=1) for k in (0, 1))
    assert random_labels.lost(ours, theirs, a) == []
    # one formula less: the same number and the same end of a formula, but another formula
    for kind in ("equation", "dmath"):
        set_as = lambda letter: f"\\begin{{{kind}}}\\label{{{letter}}}{split(letter) if kind == 'equation' else long(letter)}\\end{{{kind}}}\n\nReach {letter * 9} is wide.\n\n{around[0]}\n\n"
        size = "\\textheight=300pt"
        (ours, a), (theirs, b) = (random_labels.build_with_anchors(td / f"{kind}{len(letters)}", document(size, "".join(map(set_as, letters))), passes=1) for letters in ("XYZUVWRSTB", "XZUVWRSTB"))
        moved = {k for k in b if a[k]["page"] != b[k]["page"]}
        assert moved and moved <= set(random_labels.lost(ours, theirs, a)), (kind, moved)
    # breqn sets the number of a wide formula below it, away from the label, so the text after the formula stands for it, and the formula before that has to be there
    # from its first letter
    display = lambda letter: f"\\begin{{dmath}}[label={{{letter}}}]{letter}=" + "+".join(f"a_{{{k}}}" for k in range(40)) + "\\end{dmath}\n\n"
    ours, theirs = ("\\documentclass{article}\\usepackage{amsmath,breqn}\\pagestyle{empty}\\begin{document}\n" + body + around[1] + "\n\n" + display("Z") + "The end.\n\\end{document}\n"
                    for body in (around[0] + "\n\n" + display("X") + "\\newpage\n" + display("Y"), around[0] + "\n\n" + display("Y") + "\\newpage\n"))
    (ours, a), (theirs, b) = (random_labels.build_with_anchors(td / f"breqn{k}", source, passes=1) for k, source in enumerate((ours, theirs)))
    assert (a["Y"]["page"], b["Y"]["page"]) == (2, 1) and "Y" in random_labels.lost(ours, theirs, a)
    # a caption without any text is proven when no other figure has one
    bare = lambda second, start: document("", start + figure("Net", "", "x"), figure("Net", second, "y"))
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"bare{k}", bare("Loads of the river.", start), passes=1) for k, start in enumerate(("", "As the survey shows. ")))
    assert random_labels.lost(ours, theirs, a) == []
    (ours, a), (theirs, _) = (random_labels.build_with_anchors(td / f"bares{k}", bare("", start), passes=1) for k, start in enumerate(("", "As the survey shows. ")))
    assert set(random_labels.lost(ours, theirs, a)) == {"x", "y"}


def test_label_inside_a_float(td):
    """A label on a row, an item or a panel of a float needs its own text on the page, not only the caption of the float: it can move to another float, or go."""
    import labelpages
    import random_labels
    box = {"row": ("\\begin{tabular}{l}%s\\end{tabular}", ["Granite 5", "Basalt 7\\label{x}", "Marble 9"], "\\\\ "), "item": ("\\begin{itemize}%s\\end{itemize}", ["\\item Granite.", "\\item\\label{x} Basalt.", "\\item Marble."], ""),
           "theorem": ("%s", ["\\begin{thm}Granite is hard.\\end{thm}", "\\begin{thm}\\label{x}Basalt is dark.\\end{thm}"], ""),
           "panel": ("%s", [f"\\begin{{subfigure}}{{3cm}}\\rule{{2cm}}{{1cm}}\\caption{{{name}}}{label}\\end{{subfigure}}" for name, label in (("Granite", ""), ("Basalt", "\\label{x}"))], ""),
           "row of a turned table": ("\\rotatebox{90}{\\begin{tabular}{l}%s\\end{tabular}}", ["Granite 5", "Basalt 7\\label{x}", "Marble 9"], "\\\\ ")}
    for name, (frame, parts, between) in box.items():
        table = lambda caption, rows, top=True: "\\begin{table}[h]\\centering" + f"\\caption{{{caption}}}\\label{{{caption[0]}}}" * top + frame % between.join(rows) + f"\\caption{{{caption}}}\\label{{{caption[0]}}}" * (not top) + "\\end{table}"
        rest = [part for part in parts if "{x}" not in part]
        for top in (True, False):
            source = lambda first, second, word="": ("\\documentclass{article}\\usepackage{amsthm,graphicx,subcaption}\\newtheorem{thm}{Theorem}\\begin{document}\n" + word + "The river.\n" + table("Early loads", first, top)
                                                     + "\n\\newpage The gauge.\n" + table("Late loads", second, top) + "\n\\end{document}\n")
            other = ["Silt 2"] if "row" in name else ["\\item Silt."] if name == "item" else ["\\begin{thm}Silt is wet.\\end{thm}"] if name == "theorem" else ["\\begin{subfigure}{3cm}\\rule{2cm}{1cm}\\caption{Silt}\\end{subfigure}"]
            moved = [part for part in parts if "{x}" in part]
            ours, there, gone, same = (random_labels.build(td / f"{name}{top}{k}".replace(" ", "_"), source(*rows), passes=1) for k, rows in
                                       enumerate(((parts, other), (rest, other + moved), (rest, other), (parts, other, "A word. "))))
            assert "x" in labelpages.labels_not_there(ours[0], there[0], ours[1]) and "x" in labelpages.labels_not_there(ours[0], gone[0], ours[1]), (name, top)
            lost = labelpages.labels_not_there(ours[0], same[0], ours[1])
            assert not lost or name == "row of a turned table" and lost == ["x"], (name, top, lost)


def test_label_after_a_heading(td):
    """The label of a heading stands before the text after it. The heading right before the label has to be the same one, letter by letter and with its lines: here the same
    text follows another heading of the same number, and the label's own heading stands on the next page before other text."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    document = lambda body, preamble="", word="": "\\documentclass{article}" + preamble + "\\usepackage{color,amsmath}\\begin{document}\n" + word + "Gravel fills the late channel and the south bank moves with every storm of the year.\n\n" + body + "\n\\end{document}\n"
    snow = "Snow falls on the hills and stays there until May, and it feeds the river for some weeks after that."
    sand = "Sand moves with every storm."
    pairs = {"start": ("Case I", "Case II"), "line": ("Loads of $\\underline{ab}$", "Loads of $\\underline{a}b$"), "colour": ("Loads", "\\color{red}Loads"), "space": ("Snow in Ma bn", "Snow in Mabn"),
             "sign": ("Loads of A+", "Loads of A-"), "stroke": ("Snow in M\\l{}n", "Snow in Mln")}

    def pair(name):
        (one, two), follow = pairs[name], "\\subsection{Setup} " + snow if name == "start" else snow
        ours, labels = random_labels.build_with_anchors(td / name / "ours", document(f"\\section{{{one}}}\\label{{a}}{follow}\n\n\\newpage\\section{{{two}}}{sand}"), passes=1)
        theirs, _ = random_labels.build_with_anchors(td / name / "theirs", document(f"\\section{{{two}}}{follow}\n\n\\newpage\\section{{{one}}}\\label{{a}}{sand}"), passes=1)
        wide, _ = random_labels.build_with_anchors(td / name / "wide", document(f"\\spaceskip=.5em\\section{{{two}}}{follow}\n\n\\newpage\\section{{{one}}}\\label{{a}}{sand}"), passes=1)
        assert random_labels.lost(ours, wide, labels) == ["a"], (name, "with wider spaces no line can be compared as a whole, and its letters are, one by one")
        same, _ = random_labels.build_with_anchors(td / name / "same", document(f"\\section{{{one}}}\\label{{a}}{follow}\n\n\\newpage\\section{{{two}}}{sand}", word="A word. "), passes=1)
        return name, random_labels.lost(ours, theirs, labels), random_labels.lost(ours, same, labels)
    with ThreadPoolExecutor(4) as pool:
        for name, moved, stayed in pool.map(pair, pairs):
            assert (moved, stayed) == (["a"], []), (name, moved, stayed)
    # a label at the paragraph after a long formula: the whole formula before it counts, here its first letter
    long = lambda x: f"\\begin{{equation*}}\\begin{{split}}{x} = {{}}& a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r \\\\ & +s+t+u+v+w+a+b+c+d+e+f+g+h+i+j+k+l \\\\ & +m+n+o+p+q+r+s+t+u+v+w+a+b+c+d+e+f\\end{{split}}\\end{{equation*}}"
    for name, (first, second), lost in ("moved", "yx", ["a"]), ("stayed", "xy", []):
        source = lambda one, two, a="", word="": document(long(one) + f"\n\n{a}{snow}\n\n\\newpage {word}" + long(two) + "\n\n" + "\\label{a}" * (not a) + sand)
        (ours, labels), (theirs, _) = (random_labels.build_with_anchors(td / f"formula {name}{k}", text, passes=1) for k, text in enumerate((
            source("x", "y", "\\label{a}"), source(first, second, "\\label{a}" * (not lost), "A word. "))))
        assert random_labels.lost(ours, theirs, labels) == lost, name
    # another font has a letter of its own for l with a stroke, which the fonts of plain TeX print as two
    (ours, labels), (theirs, _) = (random_labels.build_with_anchors(td / f"stroke{k}", document(body, how), passes=1) for k, (body, how) in enumerate((
        (f"\\label{{a}}Snow in M\\l{{}}n is deep.\n\n\\newpage {sand}", ""), (f"Snow in Mln is deep.\n\n\\newpage\\label{{a}}Snow in M\\l{{}}n is deep.\n\n{sand}", "\\usepackage[T1]{fontenc}\\usepackage{lmodern}"))))
    assert random_labels.lost(ours, theirs, labels) == ["a"]


def test_label_right_after_a_figure(td):
    """Authors put the label of a figure behind \\end{figure} by mistake. It stays with the text when the figure floats to the next page, and LaTeX gives the page of the
    text. Then the label has a page only when the figure is on it as well."""
    import labelpages
    import random_labels
    river = "The river carries sand and gravel from the hills to the sea, and it cuts new channels into the plain every spring. "
    frost = "Late frost covers the bank of the lake while the wind turns, and the storm moves on to the delta in the north. "
    source = ("\\documentclass{article}\\setlength\\textheight{%dpt}\\begin{document}\n" + river * 12 + "Nobody knows how deep the old channel under the village once was.\n\n\\begin{figure}[t]\\centering\\rule{6cm}{6cm}\\caption{Samples of the river.}"
              "\\end{figure}%s\\label{fig:f}\n\nSnow lies on the northern hills until the first warm week of May. " + frost * 12 + "\n\\end{document}\n")
    for name, between in ("blank", "\n"), ("same line", ""), ("a paragraph", "\n\nThe gauge stands on the left bank.\n\n"):
        (ours, labels), (moved, there), (same, _) = (random_labels.build(td / f"{name}{height}", source % (height, between), passes=1) for height in (500, 330, 498))
        assert labels["fig:f"]["page"] == there["fig:f"]["page"] == 1 and [bool(lab.get("figure")) for lab in (labels["fig:f"], there["fig:f"])] == [name != "a paragraph"] * 2, name
        assert "fig:f" in labelpages.labels_not_there(ours, moved, labels), name
        assert labelpages.labels_not_there(ours, same, labels) == ["fig:f"] * (name == "a paragraph"), name
        # a name that does not say what is meant: \\ref prints the number of the section, so it has no page, whether the figure moves or not
        (ours, labels), (moved, _) = (random_labels.build(td / f"{name}{height}f", (source % (height, between)).replace("fig:f", "f"), passes=1) for height in (500, 330))
        assert set(labels) == {"f"} and labels["f"]["page"] == 1 and labels["f"]["apart"] is True and labelpages.labels_not_there(ours, ours, labels) == labelpages.labels_not_there(ours, moved, labels) == ["f"], (name, labels)


def test_label_outside_its_object(td):
    """A label before a figure, at the end of the paragraph before it, before a heading, or after the end of a formula stands in text that stays where it is, while the object
    goes to the next page. What the label borders on, the counter of its number and its name say which object is meant."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    river = "The river carries sand and gravel from the hills to the sea, and it cuts new channels into the plain every spring. "
    first, after = "Nobody knows how deep the old channel under the village once was.", "\n\nSnow lies on the northern hills until the first warm week of May. " + river * 12
    figure = "\\begin{figure}[%s]\\centering\\rule{6cm}{6cm}\\caption{Samples of the river.%s}\\end{figure}"
    formula = "\\begin{align}a+b+c &= d+e+f \\\\ g+h &= k%s\\end{align}"
    float_ = figure % ("t", "")
    #        name: (what stands after the first paragraph, the class, has the label a page when nothing moves)
    kinds = {"before the figure": ("\n\n\\label{fig:f}\n" + float_ + after, "article", True), "end of the paragraph": ("\\label{fig:f}\n\n" + float_ + after, "article", True),
             "after it in IEEEtran": ("\n\n" + float_ + "\\label{fig:f}" + after, "[journal,onecolumn]{IEEEtran}", True), "in it in IEEEtran": ("\n\n" + figure % ("t", "\\label{f}") + after, "[journal,onecolumn]{IEEEtran}", True),
             "a paragraph between": ("\n\n" + float_ + "\n\nThe gauge stands on the left bank.\\label{fig:f}" + after, "article", False),
             "before a heading": ("\\label{f}\n\n\\section{Loads}" + after, "article", False), "after a formula": ("\n\n" + formula % "" + "\\label{eq:f}" + after, "article", False),
             "after a formula, text goes on": ("\n\n" + formula % "" + "\\label{eq:f}\n" + after.strip(), "article", False), "of a figure in a formula": ("\n\n" + float_ + "\n\n" + formula % "\\label{fig:f}" + after, "article", True), "a paragraph before the figure": ("\n\n\\label{text:f}The gauge stands on the left bank.\n\n" + float_ + after, "article", True), "after a counter stepped by hand": ("\n\n\\refstepcounter{hyp}Hypothesis \\thehyp.\n\nThe gauge stands on the left bank.\\label{fig:f}\n" + float_ + after, "article", True),
             "in the text of a section": ("\n\n\\section{Loads}The gauge stands on the left bank.\\label{sec:f}" + after, "article", True),
             "of the section in its text": ("\n\n\\section{Loads}The gauge stands on the left bank.\\label{sub:f}" + after, "article", True),
             "of the theorem in its proof": ("\n\n\\begin{thm}The river bends to the south.\\end{thm}\n\nProof. The gauge stands on the left bank.\\label{thm:f}" + after, "article", False),
             "in the theorem": ("\n\n\\begin{thm}\\label{thm:f}The river bends to the south.\\end{thm}" + after, "article", True),
             "without a telling name": ("\n\n" + float_ + "\n\nThe gauge stands on the left bank.\\label{flowMap}" + after, "article", False),
             "of a formula in the item after it": ("\n\n" + formula % "" + "\\begin{enumerate}\\item The gauge stands on the left bank.\\label{eq:f}\\end{enumerate}" + after, "article", False),
             "of the item after the list": ("\n\n\\begin{enumerate}\\item The gauge.\\end{enumerate}The bank is low.\\label{item:f}" + after, "article", False),
             "of a line of text": ("\n\nThe gauge stands on the left bank.\\label{line:f}" + after, "article", True),
             "in the figure before its caption": ("\n\n" + figure.replace("\\centering", "\\centering\\label{f}") % ("t", "") + after, "article", True),
             "a paragraph between it and the figure": ("\n\n\\label{fig:f}The gauge stands on the left bank.\n\nThe bank is low.\n\n" + float_ + after, "article", False),
             "in the text, in REVTeX": ("\n\n\\section{Loads}The gauge stands on the left bank.\\label{sec:f}" + after, "[aps,onecolumn]{revtex4-2}", True),
             "after a heading in REVTeX": ("\n\n\\section{Loads}\\label{sec:f}" + after, "[aps,onecolumn]{revtex4-2}", True),
             "in a formula in REVTeX": ("\n\n" + formula % "\\label{eq:f}" + after, "[aps,onecolumn]{revtex4-2}", True),
             "after a heading of titlesec": ("\n\n\\section{Loads}\\label{sec:f}" + after, "[10pt]{article}\\usepackage{titlesec}", True),
             "in a heading": ("\n\n\\section{Loads\\label{sec:f}}" + after, "article", True), "after a heading on the line": ("\n\n\\paragraph{Loads}\\label{sec:f}The gauge stands on the left bank." + after, "article", True),
             "in the text after a heading on the line": ("\n\n\\paragraph{Loads}The gauge stands on the left bank.\\label{sec:f}" + after, "article", False),
             "after a heading": ("\n\n\\section{Loads}\\label{f}\n\n" + float_ + after, "article", True), "in a formula": ("\n\n" + formula % "\\label{eq:f}" + after, "article", True),
             "caption without a float": ("\n\n\\begin{center}\\rule{2cm}{1cm}\\captionof{figure}{Samples.}\\label{fig:f}\\end{center}" + after, "article", False)}

    stay = "after a heading", "after a heading in REVTeX", "in a formula in REVTeX", "after a heading of titlesec", "in a heading", "after a heading on the line", "in a formula", "a paragraph before the figure", "in the theorem", "of a line of text", "of a figure in a formula", "in the text of a section", "of the section in its text", "in the text, in REVTeX"

    def pair(name):
        body, cls, stays = kinds[name]
        cls = cls if cls.startswith("[") else "{%s}" % cls
        source = "\\documentclass%s\\usepackage{amsmath,caption}\\newcounter{hyp}\\newtheorem{thm}{Theorem}\\setlength\\textheight{%dpt}\\begin{document}\n" + river * 12 + first + body + "\n\\end{document}\n"
        (ours, labels), (moved, apart), (same, _) = (random_labels.build(td / f"{name}{height}", source % (cls, height), passes=1) for height in (500, 300, 498))
        label, = named = re.findall(r"\\label\{(.*?)\}", body)
        # REVTeX writes a label of its own. It is the only other one, the build has no place for it, and it never has a page
        own = {"LastPage"} if "revtex" in cls else set()
        assert set(labels) == {*named, *own}, (name, set(labels))
        shown = {height: set(labelpages.labels_not_there(ours, pdf, labels)) for height, pdf in ((300, moved), (498, same))}
        assert all("apart" in labels[x] and x in lost for x in own for lost in shown.values()) and labels[label]["at"], (name, labels)
        there = {n - 1 for n in _pages_with(moved, "Samples of the river")}
        if there and "in it" not in name and apart[label]["page"] == 1:
            assert label in labelpages.labels_not_there(moved, moved, apart) or name in stay, (name, "two equal PDFs, and the figure is on the page after the label in both")
        assert name not in stay or "figure" not in labels[label], (name, "the label has an object of its own")
        return name, stays, there, labels[label]["page"], label in shown[300], label in shown[498]

    with ThreadPoolExecutor(4) as pool:
        for name, stays, there, page, lost, lost_too in pool.map(pair, kinds):
            assert page == 1 and (not there or there == {1}), (name, page, there, "the figure has to move")
            assert lost or name in stay, name
            assert lost_too == (not stays), (name, lost_too)
    # a label that the build did not record can stand anywhere
    assert "apart" in labelpages.places("% paper-extract page: 1\n\\newlabel{sec:a}{{1}{1}{}{}{}}\n")["sec:a"]
    # the name says that a formula is meant, and the counter that the label is in none
    text = "% paper-extract page: 1\n% paper-extract at: 5 @\n\\newlabel{eq:a}{{1}{1}{}{}{}}\n"
    assert ["apart" in labelpages.places(text.replace("@", how))["eq:a"] for how in ("h 1 0 of section", "h 1 0 of equation", "m 1 0", "m 1 0 of section own")] == [True, False, True, False]
    # the same for a figure and a section. A float of the paper's own kind has a counter of its own
    program = "% paper-extract caption: 3 v 100 1 program Program\n"
    for name, how, apart in (("fig:a", "m 1 0 of equation", False), ("fig:a", "h 1 0 of program", False), ("sec:a", "h 1 0 of section", True), ("sec:a", "v 1 0 of section headed 3", False),
                             ("a", "h 1 0 of section", True), ("a", "v 1 0 of ", True), ("a", "h 1 0 of note", True), ("fn:a", "h 1 0 of footnote", False), ("eq:a", "h 1 0 of enumi", False), ("eq:a", "h 1 0 from 4 of enumi", True),
                             ("eq:a", "h 1 0 of parentequation", False), ("a", "m 1 0 of section", True), ("thm:a", "m 1 0 of equation", False), ("thm:a", "h 1 0 of lemma", False), ("thm:a", "h 1 0 of section", True)):
        assert ("apart" in labelpages.places(program + text.replace("@", how).replace("eq:a", name))[name]) == apart, (name, how)
    # a table over pages has a number 1, and so has the section of the next label
    text = "% paper-extract page: 1\n\\@writefile{lot}{\\contentsline {table}{\\numberline {1}{Loads}}{1}{}}\n% paper-extract at: 5 v 1 0 of %s\n\\newlabel{a}{{1}{1}{}{}{}}\n"
    assert "long_table" in labelpages.places(text.replace("%s", "table"))["a"] and "long_table" not in labelpages.places(text.replace("%s", "section"))["a"]


def _pages_with(pdf, words):
    """The pages on which Poppler reads these words."""
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout.split("\f")[:-1]
    return [n for n, page in enumerate(text, 1) if re.sub(r"\W+", "", words) in re.sub(r"\W+", "", page)]


def test_label_and_object_on_two_pages(td):
    """The cases of the review of 26 December, each with a control, through the ordinary command line. The object that a label names is on one page and the label on another one, in
    both PDFs or only in the published one. The label then has no page, and the report, paper.md, the index and `read` name it. Where the object is comes from the words that the
    published PDF prints."""
    import label_objects
    from concurrent.futures import ThreadPoolExecutor
    from test_first_run import latex_paper
    if not can_run(shutil.which("pandoc"), "papers through the command line", "pandoc is not installed"):
        return
    start = "\\documentclass{article}\n\\usepackage{amsmath,amsthm,graphicx,hyperref}\n\\newtheorem{thm}{Theorem}[section]\n\\setlength\\textheight{%dpt}\n\\begin{document}\n"
    shore, dune, estuary = "Cobalt shoreline at the eastern jetty", "The Copper Dune crest bends to the south.", "Violet Estuary"

    def lines(n):                      # n sentences that stand nowhere else in the paper, and the same ones in each variant of it
        w = label_objects.Writer(n)
        return " ".join(w.sentence(6) for _ in range(n))

    figure = lambda name, place="t": f"{lines(18)}\n\n\\section{{Estuary observations}}\n\\begin{{figure}}[{place}]\\centering\\rule{{6cm}}{{6cm}}\\caption{{{shore}}}\\end{{figure}}\\label{{{name}}}\n\n{lines(7)} See \\autoref{{{name}}}.\n\n{lines(11)}"
    subsection = lambda x: f"\\section{{Rivers}}\n{lines(9)}\n\n\\subsection{{{estuary}}}\n{lines(31)}\n\n{lines(6)}\n\nThe depth is {x} at the gauge. {lines(5)} See \\ref{{sub:math}}."
    theorem = lambda x: f"\\section{{Rivers}}\n{lines(28)}\n\n\\begin{{thm}}{dune}\\end{{thm}}\n\n\\begin{{proof}}{lines(16)}\n\nThe slope is {x} at the gauge. {lines(6)} See \\ref{{thm:math}}.\\end{{proof}}"
    long = lambda env, first, last: f"{lines(24)}\n\n\\begin{{{env}}}{'\\item' * (env != 'thm')}{first} {dune} {lines(26)}\n\n{lines(9)}{last}\\end{{{env}}}\n\n{lines(4)}"
    #        name: (the text, the label, the words of its object, page heights of our build and the two published PDFs, the page in each one or None)
    cases = {name: (figure(name), name, shore, (520, 330, 519), (None, 1)) for name in ("a", "odd:outer", "line", "sec:outer")}
    cases |= {"on a page of figures": (figure("b", "p"), "b", shore, (520, 519), (None,)),
              "subsection": (subsection("\\(h\\label{sub:math}\\)"), "sub:math", estuary, (300, 299), (None,)), "beside the formula": (subsection("\\(h\\)\\label{sub:math}"), "sub:math", estuary, (300, 299), (None,)),
              "in a formula of its own": (subsection("\\[h\\label{sub:math}\\]"), "sub:math", estuary, (300, 299), (None,)),
              "proof": (theorem("\\(k\\label{thm:math}\\)"), "thm:math", dune, (300, 299), (None,)),
              "end of a theorem": (long("thm", "", "\\label{thm:x}"), "thm:x", dune, (300, 299), (None,)), "end of an item": (long("enumerate", "", "\\label{it:x}"), "it:x", dune, (300, 299), (None,)),
              "end of a short theorem": (long("thm", "", "\\label{thm:x}"), "thm:x", dune, (520, 519), (1,)),
              "start of a theorem": (long("thm", "\\label{thm:x}", ""), "thm:x", dune, (300, 299), (1,)), "start of an item": (long("enumerate", "\\label{it:x}", ""), "it:x", dune, (300, 299), (1,))}

    def paper(job):
        name, k = job
        body, label, words, heights, pages = cases[name]
        source = start + body.replace("%", "%%") + "\n\\end{document}\n"
        P = td / f"{name.replace(':', '_').replace(' ', '_')}{k}"
        res, md, report = latex_paper(td, source % heights[0], name=P.name, published=source % heights[k + 1])
        page = json.loads((P / "work/manifest.json").read_text())["labels"][label]["page"]
        index = json.loads((P / "out/index.json").read_text())
        read = lambda *what: subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "read", str(P), *what], capture_output=True, text=True).stdout
        return name, k, res, md, report, page, index, read(), read("--figure", "1") if words == shore else "", _pages_with(P / "raw/paper.pdf", words), _pages_with(P / "build/main.pdf", words)

    with ThreadPoolExecutor(4) as pool:
        for name, k, res, md, report, page, index, shown, figure_shown, there, ours in pool.map(paper, [(name, k) for name in cases for k in range(len(cases[name][4]))]):
            _, label, words, _, pages = cases[name]
            assert res["verdict"] == "PASS" and len(there) == len(ours) == 1, (name, res, there)
            assert page == (pages[k] and str(pages[k])) and page in (None, str(there[0])), (name, k, page, there)
            warning = next((line for line in report.splitlines() if "the page in the PDF is not known" in line), "")
            if page:
                assert not warning and index["label_pages"][label] == int(page) and "not certain" not in md + shown, (name, warning)
            else:
                assert "not known for 1 of 1 labels" in warning and f"None was guessed: {label} (" in warning and list(index["labels_without_page"]) == [label] and f"- {label}: " in shown, (name, warning)
            if words == shore:
                assert (f"page {page} of the PDF" if page else f"not certain: that of its label `{label}`") in md and (page or f"not certain for label {label}: " in figure_shown), (name, md[:900])
            assert "not labelled in the source" not in md, name
    assert _pages_with(td / "a0/raw/paper.pdf", shore) == [2] and _pages_with(td / "a0/build/main.pdf", shore) == [1], "the figure has to move"


def test_objects_of_labels(td):
    """Random documents in which the object of each label is known beforehand (label_objects.py), graded by the words that the published PDF prints. The real stages give the same
    pages as the helper of the tests, and name each label that has none."""
    import label_objects
    (total, bad, failed, each), (_, bad_too, failed_too, stages) = label_objects.run(1, 24, td / "helper"), label_objects.run(1, 8, td / "stages", cli=True)
    right, none, moved = (sum(v for (way, how), v in total.items() if way in ("moved", "stayed")[k:k + 1] + ("stayed",) * (k == 2) and how == what) for k, what in ((1, "right page"), (1, "no page, named"), (0, "no page, named")))
    assert not bad and not bad_too and not failed and not failed_too and moved > 50 and right > 100, (bad, bad_too, failed, failed_too, total)
    assert len(stages) > 80 and stages == {key: what for key, what in each.items() if key in stages}, "the helper and the stages do not agree about every label"
    ways = {way for way, _ in total}
    assert len(ways) == 17 and all(total[way, "right page"] for way in ways if way not in ("moved", "in the proof", "after a group of formulas")), total


def test_each_label_of_a_revtex_paper(td):
    """REVTeX without hyperref has a \\label of its own. Every label of the paper is recorded, also one with "Page" in its name, and each one is judged by itself: it has the page
    that prints its object, or none and is named. The LastPage of the class itself is no label of the paper; it has no page, with that reason."""
    import label_objects
    w = label_objects.Writer(8)
    lines = lambda n: " ".join(w.sentence(6) for _ in range(n))
    body = (f"\\section{{Violet Estuary}}\\label{{sec:FrontPage}}\n{lines(4)}\n\nThe Copper gauge\\label{{text:gauge}} stands on the bank. {lines(5)}\n\n\\begin{{figure}}[t]\\rule{{3cm}}{{1cm}}\\caption{{Cobalt shoreline}}\\label{{fig:PageMap}}\\end{{figure}}\n\n"
            f"{lines(15)}\n\nHere sinks\\label{{sec:away}} the load. {lines(3)}\\begin{{equation}}\\mathrm{{flowrate}}=1\\label{{eq:PageFlow}}\\end{{equation}}{lines(4)}\\begin{{equation}}\\mathrm{{seepage}}=2\\label{{eq:f}}\\end{{equation}}\n{lines(20)} Far\\label{{sec:far}} away.")
    words = {"sec:FrontPage": "VIOLET ESTUARY", "text:gauge": "The Copper gauge", "fig:PageMap": "Cobalt shoreline", "eq:PageFlow": "flowrate", "eq:f": "seepage", "sec:away": "Here sinks", "sec:far": None}
    source = "\\documentclass[aps,onecolumn]{revtex4-2}\\usepackage{amsmath}\\setlength\\textheight{%dpt}\\begin{document}\n" + body + "\n\\end{document}\n"
    for name, height, moved in ("stays", 389, set()), ("moves", 300, {"eq:f"}):
        ours, _, pages, said = _published(td / name, source % 390, source % height)
        there = {label: _pages_with(td / name / "raw/paper.pdf", text) for label, text in words.items() if text}
        assert set(pages) == {*words, "LastPage"} and {label for label, on in there.items() if on != [int(ours[label])]} == moved, (name, pages, there)
        assert {label: page for label, page in pages.items() if page} == {label: str(on[0]) for label, on in there.items() if label not in moved}, (name, pages, there, said)
        groups = dict(re.findall(r"([\w:, ]+) \(([^()]+)\)", said.split("None was guessed: ")[1]))
        reasons = {label: reason for labels, reason in groups.items() for label in labels.strip().split(", ")}
        assert set(reasons) == {label for label, page in pages.items() if not page}, (name, reasons)
        assert "did not record" in reasons["LastPage"] and "begins before the label" in reasons["sec:far"] and all("could not be confirmed" in reasons[label] for label in moved), (name, reasons)


WORDS = "first second third fourth fifth sixth seventh eighth ninth tenth old new high low north south east west long short".split()


def _reading(n, k=0):
    """n sentences in ordinary words, which stand nowhere else in a paper that asks for other k."""
    return "".join(f"The river carries sand past the {WORDS[(i + k) % 20]} gauge in the {WORDS[(i * 7 + k // 20) % 20]} week of May. " for i in range(n))


def test_names_do_not_decide_a_page(td):
    """One printed page and one place of the label, under names that say nothing, that fit and that mislead. What decides is the object that owns the number, the one that a link
    goes to, and whether the paper refers to the label at all; no name can give a page that the others do not get."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    head = "\\documentclass{article}\\usepackage{amsmath,amsthm,hyperref}\\newtheorem{thm}{Theorem}[section]\\setlength\\textheight{%dpt}\\begin{document}\n"
    subsection = lambda label, n, how: f"\\section{{Rivers}}\n{_reading(3)}\n\n\\subsection{{Violet Estuary}}\n{_reading(n, 20)}\n\nThe depth is {how % label} at the gauge. {_reading(3, 60)}See \\ref{{{label}}}."
    proof = lambda label, n, how: f"\\section{{Rivers}}\n{_reading(3)}\n\n\\begin{{thm}}The Copper Dune crest bends south.\\end{{thm}}\n\\begin{{proof}}{_reading(n, 20)}\n\nThe slope is {how % label} at the gauge. {_reading(3, 60)}See \\autoref{{{label}}}.\\end{{proof}}"
    far = lambda label, n, how: (f"\\section{{Rivers}}\n{_reading(9)}\n\n\\begin{{figure}}[t]\\centering\\rule{{6cm}}{{6cm}}\\caption{{Cobalt shoreline}}\\end{{figure}}\n\nThe pines stand on the ridge.\n\n"
                                 f"The willow bends over the water {how % label}. {_reading(3, 40)}See \\autoref{{{label}}}.\n\n{_reading(n, 60)}")
    inline, beside = "\\(h\\label{%s}\\)", "\\(h\\)\\label{%s}"
    #       the text, its length, the place, page heights (ours, published), words of the object that the reference names, is it on the label's page
    cases = {"subsection": (subsection, 26, inline, (300, 299), "Violet Estuary", False), "beside it": (subsection, 26, beside, (300, 299), "Violet Estuary", False),
             "short subsection": (subsection, 5, inline, (500, 499), "Violet Estuary", True), "proof": (proof, 26, inline, (300, 299), "The Copper Dune crest", False),
             "short proof": (proof, 5, inline, (500, 499), "The Copper Dune crest", True), "a figure that moves": (far, 14, beside, (430, 320), "Cobalt shoreline", False),
             "a figure that stays": (far, 14, beside, (430, 429), "Cobalt shoreline", True)}
    names = "q", "flowMap", "sub:x", "sec:x", "eq:x", "thm:x", "fig:x", "text:x", "line", "line:x"

    def pages(job):
        case, name = job
        make, n, how, heights, words, _ = cases[case]
        source = head + make(name, n, how).replace("%", "%%").replace("%%dpt", "%dpt") + "\n\\end{document}\n"
        (ours, labels), (theirs, _) = (random_labels.build(td / f"{case} {name}{k}".replace(":", "_").replace(" ", "_"), source % height) for k, height in enumerate(heights))
        assert len(pymupdf.open(ours)) == len(pymupdf.open(theirs)), case
        return case, name, None if name in labelpages.labels_not_there(ours, theirs, labels) else labels[name]["page"], _pages_with(theirs, words), hashlib.md5("".join(p.get_text() for p in pymupdf.open(theirs)).encode()).hexdigest()

    got = {case: {} for case in cases}
    with ThreadPoolExecutor(4) as pool:
        for case, name, page, there, printed in pool.map(pages, [(case, name) for case in cases for name in names]):
            assert len(there) == 1 and page in (None, there[0]), (case, name, page, there, "a page that does not print the object")
            got[case][name] = page, printed
    for case, (*_, together) in cases.items():
        assert len({printed for _, printed in got[case].values()}) == 1, (case, "the names must not change what is printed")
        assert {name for name in names if got[case][name][0]} == (set(names) - {"eq:x", "fig:x", "thm:x"} if together else set()), (case, got[case])


def test_place_in_the_text(td):
    """A label that the paper names text: or line:, and to which it refers with \\pageref or not at all, marks its place, wherever the last figure went. With \\ref it is a reference to
    an object like any other."""
    import labelpages
    import random_labels
    source = ("\\documentclass{article}\\usepackage{hyperref}\\setlength\\textheight{%dpt}\\begin{document}\\section{Rivers}\n" + _reading(9) + "\n\n\\begin{figure}[t]\\centering\\rule{6cm}{6cm}\\caption{Cobalt shoreline}"
              "\\end{figure}\n\nThe pines stand on the ridge.\n\nThe willow\\label{line:quartz} bends over the water. " + _reading(3, 40) + "@\n\n" + _reading(14, 60) + "\n\\end{document}\n")
    for use, stays in ("", True), ("See page~\\pageref{line:quartz}.", True), ("See \\hyperref[line:quartz]{there}.", False), ("See \\ref{line:quartz}.", False):
        (ours, labels), (theirs, _) = (random_labels.build(td / f"{len(use)}{height}", source.replace("@", use) % height) for height in (430, 320))
        assert (_pages_with(theirs, "Cobalt shoreline"), _pages_with(theirs, "The willow")) == ([2], [1])
        assert labelpages.labels_not_there(ours, theirs, labels) == ([] if stays else ["line:quartz"]), use
    # of the section only the heading has to be there: another TeX prints another word between it and the label
    text = "\\documentclass{article}\\begin{document}\\section{Rivers}\n" + _reading(4) + "So the %s shows. " + _reading(3, 80) + "The willow\\label{q} bends over the water." + _reading(3, 40) + "\n\\end{document}\n"
    (ours, labels), (theirs, _) = (random_labels.build(td / word, text % word) for word in ("appendix", "section"))
    assert labels["q"]["object"] and labelpages.labels_not_there(ours, theirs, labels) == []


def test_two_objects_with_one_number(td):
    """Two figures S1, two tables 1 and two displays (1), as a paper with a supplement has them: each keeps its own text, id, page and range in the index, and `read` says that the
    number alone does not tell which one is meant."""
    from test_first_run import latex_paper
    from concurrent.futures import ThreadPoolExecutor
    if not can_run(shutil.which("pandoc"), "papers through the command line", "pandoc is not installed"):
        return
    start = "\\documentclass{article}\n\\usepackage{amsmath,graphicx,hyperref}\n\\setlength\\textheight{420pt}\n\\begin{document}\n"
    inside = {"figure": "\\rule{4cm}{2cm}", "table": "\\begin{tabular}{ll}%s & 3\\\\ Depth & 4\\end{tabular}"}
    words = "Cobalt shoreline", "Saffron lighthouse"

    def twice(env, first, second, again="\\setcounter{@}{0}", named="S", use=""):
        thing = lambda k, label: f"\\begin{{{env}}}[h]\\centering {inside[env].replace('%s', words[k].split()[0])}\\caption{{{words[k]} at the coast}}\\end{{{env}}}\n" + f"\\label{{{label}}}" * bool(label) + "\n\n"
        name = f"\\renewcommand{{\\the{env}}}{{S\\arabic{{{env}}}}}" * bool(named)
        return f"{start}{name}\\section{{Estuary}}\n{_reading(5)}\n\n{thing(0, first)}{_reading(6, 20)}{use}\\clearpage{again.replace('@', env)}\n{_reading(4, 40)}\n\n{thing(1, second)}{_reading(7, 60)}\n\\end{{document}}\n"
    links = " See \\hyperref[a:shore]{Figure S1} and \\hyperref[a:light]{Figure S1}. "
    cases = {}
    for env, k in ("figure", "fig"), ("table", "tab"):
        both = [f"{k}:shore", f"{k}:light"]
        cases |= {f"{env} both": (env, twice(env, *both), [1, 2]), f"{env} second": (env, twice(env, "", both[1]), [None, 2]), f"{env} first": (env, twice(env, both[0], ""), [1, None]),
                  f"{env} none": (env, twice(env, "", ""), [None, None]), f"{env} S1 and S2": (env, twice(env, *both, again=""), [1, 2]), f"{env} linked": (env, twice(env, *both, use=links.replace("a:", f"{k}:")), [1, 2]),
                  f"{env} plain": (env, twice(env, *both, named=""), [1, 2]),
                  f"{env} far": (env, twice(env, "", "", use="\n\nFar\\label{far} from it stand the pines. "), [None, None])}          # a link to it goes to the first one, but it is no label of that

    def paper(name):
        env, source, pages = cases[name]
        P = td / name.replace(" ", "_")
        res, md, _ = latex_paper(td, source, name=P.name)
        man, index = json.loads((P / "work/manifest.json").read_text()), json.loads((P / "out/index.json").read_text())
        read = lambda *what: subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "read", str(P), *what], capture_output=True, text=True).stdout
        return name, res, md, man[f"{env}s"], [o for o in index["objects"] if o["kind"] == env], [_pages_with(P / "raw/paper.pdf", w) for w in words], read(f"--{env}", "S1" if "plain" not in name else "1"), {
            x["id"]: read(f"--{env}", x["id"]) for x in man[f"{env}s"]}, read("--search", "page . of the PDF|not labelled", "--json"), (P / "out/paper.slim.md").read_text()

    with ThreadPoolExecutor(4) as pool:
        for name, res, md, objects, places, there, by_number, by_id, search, slim in pool.map(paper, cases):
            env, _, pages = cases[name]
            # (the text of a \\hyperref link comes out with its key behind it, which fails another check; that has nothing to do with the figures)
            assert (res["verdict"] == "PASS" or "linked" in name) and there == [[1], [2]], (name, res, there)
            assert [x["caption"].split(" at")[0] for x in objects] == list(words) and [x["page"] and int(x["page"]) for x in objects] == pages, (name, [(x["caption"], x["page"], x.get("label_beside")) for x in objects])
            assert [bool(x.get("label_beside")) for x in objects] == [bool(p) for p in pages], name
            raw = md.encode()
            texts = [raw[o["byte_start"]:o["byte_end"]].decode() for o in places]
            assert [o["id"] for o in places] == [x["id"] for x in objects] and len({o["id"] for o in places}) == 2, (name, places)
            assert all(text.startswith(f"**{env.capitalize()} ") and w in text and other not in text for text, w, other in zip(texts, words, words[::-1])), (name, texts)
            assert all("\n".join(md.split("\n")[o["line_start"] - 1:o["line_end"]]) == text for o, text in zip(places, texts)), name
            assert ("Ask for one by its id" in by_number) == ("S2" not in name), (name, by_number)
            if name == "figure first":                # when nothing tells which of the two the label belongs to, the text says so
                P = td / "figure_first"
                man = json.loads((P / "work/manifest.json").read_text())
                man["figures"][1]["labels_nearby"] = ["fig:shore"]
                (P / "work/manifest.json").write_text(json.dumps(man))
                assert subprocess.run([PY, "-B", str(HARNESS / "assemble.py"), str(P)], capture_output=True).returncode == 0
                assert "several figures are printed as Figure S1, and nothing tells which one `fig:shore` belongs to" in (P / "out/paper.md").read_text()
            assert all(w.split()[0] in by_id[x["id"]] and other.split()[0] not in by_id[x["id"]] for x, w, other in zip(objects, words, words[::-1])), (name, by_id)
            if env == "figure":                      # the same page in both views and in the search
                said = [f"page {page} of the PDF" if page else "page not labelled in the source" for page in pages]
                assert all(re.findall(r"page \d of the PDF|page not labelled in the source", view) == said for view in (md, slim, search)), (name, search)


def test_figures_and_floats(td):
    """Which float of LaTeX a figure of the source is: by order and caption among those with its number. When one is missing and the captions do not tell, none is taken."""
    import labelpages
    floats = {"4": [{"number": "S1", "words": "saffronligh"}], "2": [{"number": "S1", "words": "cobaltshoreline"}], "3": [{"number": "2", "words": ""}]}
    same = lambda *objects: labelpages.same_float(objects, floats)
    assert same(("S1", "Cobalt shoreline"), ("2", "Net"), ("S1", "Saffron lighthouse")) == ["2", "3", "4"]
    assert same(("S1", "Saffron lighthouse")) == ["4"] and same(("S1", "Net")) == [["2", "4"]] and same(("S1", "")) == [["2", "4"]] and same(("S1", "Saffron"), ("S1", "Saffron"), ("S1", "Cobalt")) == [["2", "4"], ["2", "4"], "2"]
    twins = {"1": [{"number": "S1", "words": "saffronone"}], "2": [{"number": "S1", "words": "saffronone"}]}
    assert labelpages.same_float([("S1", "Saffron one")], twins) == [["1", "2"]]
    assert same(("S1", "Saffron lighthouse"), ("S1", "Cobalt shoreline")) == ["4", "2"] and same(("7", "Net")) == [[]]

    # For an unlabeled, turned drawing only the published caption can give the page.
    from figsource import turned_figure_pages
    f = {"id": "fig2", "number": "2", "caption": "Cobalt shoreline at the coast.",
         "sources": ["plot.pdf"], "quarter_turns": [0], "preview_angles": [-90]}
    caption = "Fig. 2: Cobalt shoreline\nat the coast."
    locate = lambda *pages, **fields: turned_figure_pages([{**f, **fields}], pages)
    assert locate("See Figure 2.", caption) == {"fig2": "2"}
    assert locate(caption, "See Figure 2.") == {"fig2": "1"}
    assert locate(caption.replace("Fig. ", "FIGURE\n")) == {"fig2": "1"}
    assert not locate(caption, f["caption"]) and not locate(caption, "Figure 2: Saffron lighthouse.")
    for bad in ("", "Figure 2 shows the coast.", "See " + caption, caption.replace("2:", "1:"),
                caption.replace("coast.", "lighthouse."), caption + " More words.", caption + "\n" + caption):
        assert not locate(bad), bad
    assert not locate(caption, caption) and not locate(*caption.splitlines())
    assert not turned_figure_pages([f, dict(f, id="fig1", number="1")], [caption])
    assert not turned_figure_pages([f, dict(f, id="fig3", caption="Saffron lighthouse")], [caption])
    for fields in ({"label": "fig:x"}, {"label_beside": "fig:x"}, {"labels_nearby": ["fig:x"]}, {"page": "2"},
                   {"preview_angles": []}, {"quarter_turns": []}, {"parent": "fig1"}, {"caption": ""}):
        assert not locate(caption, **fields), fields


def test_range_of_each_object(td):
    """Each figure, table and display of index.json has the range that the assembler wrote, with notes and without: a figure without a part ends before the next object or at the end of the
    paper, and two displays (1) that read the same are two objects with two ids."""
    from test_first_run import latex_paper
    if not can_run(shutil.which("pandoc"), "papers through the command line", "pandoc is not installed"):
        return
    figure = lambda caption, label: f"\\begin{{figure}}[h]\\centering\\rule{{4cm}}{{2cm}}\\caption{{{caption}}}\\label{{{label}}}\\end{{figure}}\n\n"
    display = lambda label: f"\\begin{{equation}}a = b + c\\label{{{label}}}\\end{{equation}}\n"
    source = ("\\documentclass{article}\n\\usepackage{amsmath,graphicx}\n\\setlength\\textheight{420pt}\n\\begin{document}\n\\section{Rivers}\n" + _reading(4) + figure("Net of the river", "fig:a") + _reading(3, 20) + display("eq:one") + _reading(2, 40)
              + "\\begin{align}x &= 1\\\\ y &= 2\\end{align}\n" + _reading(2, 60) + "\\[ z = 3 \\]\n" + _reading(2, 80) + "\\begin{equation*}w = 5\\tag{P}\\end{equation*}\n" + _reading(3, 100)
              + "\\clearpage\\setcounter{equation}{0}\\section{Supplement}\n" + _reading(4, 120) + display("eq:two") + _reading(3, 140) + "\n\n" + figure("Bed of the lake", "fig:b") + "\\end{document}\n")
    note = "**Eq. (1): the balance**\n\n```text\na = b + c  (1)\n```\n\n*Explanation added during extraction (not paper text):* a is the flow.\n\n- b: the rain.\n- c: the snow."
    for notes in False, True:
        P = td / f"paper{notes}"
        if notes:
            (P / "agent/equations").mkdir(parents=True), (P / "agent/figures").mkdir()
            (P / "agent/equations/eq5.md").write_text(note + "\n"), (P / "agent/figures/fig1.md").write_text("A black bar.\n")
        res, md, report = latex_paper(td, source, name=P.name)
        assert res["verdict"] == "PASS" and "reproduces paper.md exactly: OK" in report, (res, notes)
        objects = json.loads((P / "out/index.json").read_text())["objects"]
        assert [(o["kind"], o["number"], o["id"]) for o in objects] == [("figure", "1", "fig1"), ("equation", "1", "eq1"), ("equation", "2", "eq2"), ("equation", None, "eq3"), ("equation", "P", "eq4"),
                                                                       ("equation", "1", "eq5"), ("figure", "2", "fig2")], objects
        raw, last = md.encode(), 0
        for o in objects:
            text = raw[o["byte_start"]:o["byte_end"]].decode()
            assert last <= o["byte_start"] < o["byte_end"] and text.count("**Eq. (") + text.count("**Unnumbered equation (") + text.count("**Figure ") == 1, (notes, o, text)
            assert text == "\n".join(md.split("\n")[o["line_start"] - 1:o["line_end"]]) and text.startswith("**"), (notes, o, text)
            last = o["byte_end"]
        ends = [raw[o["byte_start"]:o["byte_end"]].decode() for o in objects]
        assert ends[5] == (note if notes else "**Eq. (1).**\n\n```text\na = b + c (1)\n```") and ("A black bar." in ends[0]) == notes and md.rstrip().rstrip("-").rstrip().endswith(ends[-1]), (notes, ends)
        assert objects[2]["numbers"] == ["2", "3"] and objects[0]["part"] == ("parts/fig1.md" if notes else None) and (objects[1]["section"], objects[5]["section"]) == ("1 Rivers", "2 Supplement")
        read = lambda number: json.loads(subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "read", str(P), "--equation", number], capture_output=True, text=True).stdout)
        assert [(x["id"], x["label"], x["lines"][0]) for x in read("1")["matches"]] == [("eq1", "eq:one", objects[1]["line_start"]), ("eq5", "eq:two", objects[5]["line_start"])], read("1")
        assert (read("eq1")["label"], read("eq5")["label"], read("3")["id"], read("P")["id"], read("eq3")["id"]) == ("eq:one", "eq:two", "eq2", "eq4", "eq3")


def test_objects_that_look_alike(td):
    """Two objects that look the same can have changed pages, and both PDFs still look the same. Nobody can tell then which one is on which page, so neither label has a page.
    With one difference, however small, both have it."""
    import labelpages
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    page = "\\documentclass{article}\\usepackage{amsmath,graphicx,wrapfig}\\newtheorem{thm}{Theorem}\\newcounter{pic}\\begin{document}\nThe river carries sand.\n\n%s\n\nSnow melts late.\\newpage\nThe gauge stands here.\n\n%s\n\nGrain settles.\n\\end{document}\n"
    figure = "\\begin{figure}[h]\\centering\\rule{%s}{1cm}\\label{%%s}\\end{figure}"
    captioned = "\\setcounter{figure}{0}\\begin{figure}[h]\\centering\\rule{2cm}{1cm}\\caption{%s}\\label{%%s}\\end{figure}"
    turned = "\\begin{figure}[h]\\centering\\rotatebox{90}{\\fbox{Sand and %s\\label{%%s}}}\\end{figure}"
    pairs = {"pictures": (figure % "2cm", figure % "2.2cm"), "captions": (captioned % "The bank.", captioned % "The bed."), "formulas": tuple(f"\\begin{{equation}}q=w{x}h\\tag{{P}}\\label{{%s}}\\end{{equation}}" for x in "+-"),
             "tall formulas": tuple(f"\\setcounter{{equation}}{{0}}\\begin{{equation}}\\left(\\begin{{array}}{{c}}{x}\\\\+\\\\b\\end{{array}}\\right)\\label{{%s}}\\end{{equation}}" for x in "ac"),
             "numbers": tuple(f"\\setcounter{{equation}}{{{x}}}\\begin{{equation}}q=wh\\label{{%s}}\\end{{equation}}" for x in (0, 15)),
             "items": tuple(f"\\begin{{itemize}}\\item\\label{{text:%s}}Sand is {x}.\\end{{itemize}}" for x in ("wet", "dry")), "headings": tuple(f"\\subsection*{{{x}}}\\label{{sec:%s}}" for x in ("Loads", "Load")),
             "theorems": tuple(f"\\setcounter{{thm}}{{0}}\\begin{{thm}}\\label{{%s}}Sand {x}.\\end{{thm}}" for x in ("sinks", "swims")), "turned": (turned % "silt", turned % "clay"),
             "wrapped": tuple(f"\\setcounter{{figure}}{{0}}\\begin{{wrapfigure}}{{r}}{{3cm}}\\rule{{2cm}}{{1cm}}\\caption{{{x}}}\\label{{%s}}\\end{{wrapfigure}}" for x in ("Bank", "Bed"))}

    def pair(name):
        one, other = pairs[name]
        out = []
        for k, second in enumerate((one, other)):
            pdf, labels = random_labels.build(td / f"{name}{k}", page % (one % "a", second % "b"), passes=1)
            assert [lab["page"] for lab in labels.values()] == [1, 2] and not any("apart" in lab for lab in labels.values()), (name, labels)
            out.append(sorted(label.split(":")[-1] for label in labelpages.labels_not_there(pdf, pdf, labels)))
        return name, out

    with ThreadPoolExecutor(4) as pool:
        for name, out in pool.map(pair, pairs):
            assert out == [["a", "b"], []], (name, out)


def test_long_object_with_its_label_at_the_end(td):
    """An item of two paragraphs whose label is at its end: each of its lines has to look the same, wherever TeX puts it by a fraction of a point more. A word in another colour in its
    last line is another item."""
    import label_objects
    import labelpages
    import random_labels
    w = label_objects.Writer(3)
    first, second, end = w.text(4, 4), w.text(3, 3), w.sentence()
    item = lambda gap="", last=end: ("\\documentclass{article}\\usepackage{color}\\begin{document}\nSand.\n\n\\begin{enumerate}\\item Silt.\\item " + first + "\n\n" + gap + second + " " + last
                                     + "\\label{it:x}\\end{enumerate}\n\nThe end.\\newpage Last%s.\\end{document}\n" % gap)
    (ours, labels), (wider, _), (other, _) = (random_labels.build(td / str(k), source, passes=1) for k, source in enumerate((
        item(), item("\\vskip.7pt "), item("\\vskip.7pt ", "\\textcolor[rgb]{0,0,.6}{" + end.split()[0] + "} " + " ".join(end.split()[1:])))))
    assert labels["it:x"]["object"] and labelpages.labels_not_there(ours, wider, labels) == [] and labelpages.labels_not_there(ours, other, labels) == ["it:x"]


def test_what_a_label_belongs_to(td):
    """What the build records about the object of a label, and what follows from it: does a label need a float, a heading or the start of its object on its page, or has it none."""
    import random_labels
    figure = "\\begin{figure}[h]\\rule{1cm}{1cm}\\caption{Net}\\end{figure}"
    group = "\\begin{subequations}%s\\begin{align}a\\\\b\\end{align}%s\\end{subequations}"
    cases = {        # what stands in the document: what is asked of the label
        "\\section{A}\\label{x}": "", "\\section{A}" + figure + "\\label{x}": "figure object", "\\section{A}" + figure + "\\label{text:x}": "figure", "\\section*{A}" + figure + "\\label{x}": "figure object",
        "Sand." + figure + "\n\n\\label{x}\n\nSand.": "figure object", "\\section{A}Sand.\\label{x} Silt.": "object", "\\section{A}Sand.\\label{sec:x} Silt.": "object", "\\section{A}Sand.\\label{thm:x} Silt.": "apart", "\\section{A}Sand." + figure + "\n\nSand.\\label{x} Silt.": ("object", "figure object"), "Sand.\n\n" + figure + "\\label{text:x}\n\nSand.": "figure", "Sand.\n\n\\label{text:x}\n\n" + figure: "figure", "Sand.\\label{text:x}\n\n" + figure: "",
        figure + "\\paragraph{A}\\label{x}Sand.": "", figure + "\\section{A}\\label{fig:x}": "",
        "\\section{A}\\begin{longtable}{l}a\\end{longtable}\\label{x}": ("object", "apart"), "\\section{A}\\begin{thm}Sand.\\end{thm}\\label{sec:x}": "object", "\\section{A}\\begin{thm}\\label{sec:x}Sand.\\end{thm}": "", "\\section*{A}\\label{x}": "",
        "\\section{A}Sand $a\\label{x}$.": "object", "Sand $a\\label{eq:x}$.": "apart", "Sand $a\\label{text:x}$.": "", "\\section{A}Sand \\[a\\label{x}\\]": "object", "\\[a\\label{eq:x}\\]": "apart", "\\section{A}Sand\\label{text:x}. \\ref{text:x}": "object", "\\begin{thm}Sand.\\label{eq:x}\\end{thm}": "apart", "Sand\\label{text:x}. \\pageref{text:x}": "",
        "\\begin{equation}a\\label{thm:x}\\end{equation}": "", "\\begin{subequations}\\begin{align}a\\end{align}Sand $b\\label{x}$.\\end{subequations}": "apart", "\\[a\\tag{P}\\label{x}\\]": "", "\\begin{align*}a\\tag{P}\\label{x}\\end{align*}": "",
        "\\begin{dmath}\\label{x}a\\end{dmath}": "", "\\begin{equation}a\\label{x}\\end{equation}": "", "\\begin{equation}a\\label{x}\\end{equation}\\begin{figure}[h]\\rule{1cm}{1cm}\\end{figure}": "", "\\begin{thm}Sand $a\\label{x}$.\\end{thm}": "object", "\\begin{thm}\\label{x}Sand.\\end{thm}": "",
        "\\begin{thm}Sand.\n\n\\label{x}\\end{thm}": "object", "\\begin{thm}Sand.\\label{text:x}\\end{thm}": "", "\\begin{thm}" + figure + "\\label{x}Sand.\\end{thm}": "figure",
        "\\begin{enumerate}\\item Sand.\\label{x}\\end{enumerate}": "object", "\\begin{enumerate}\\item\\label{thm:x} Sand.\\end{enumerate}": "", "\\begin{thm}\\begin{enumerate}\\item Sand.\\label{thm:x}\\end{enumerate}\\end{thm}": "apart",
        "\\begin{enumerate}\\item Sand.\\label{item:x}\\end{enumerate}": "object", "Sand.\\footnote{Sand.\\label{x}}": "object",
        "Sand.\\par " + group % ("\\label{x}", ""): "", "Sand " + group % ("\\label{eq:x}", ""): "", "Sand " + group % ("", "\\label{eq:x}"): "object", "Sand \\refstepcounter{hyp}H\\thehyp\\label{x}.": "object",
        "\\section{A}\\begin{figure}[h]\\label{x}\\caption{Net}\\end{figure}": "object", "\\section{A}\\begin{figure}[h]\\label{fig:x}\\caption{Net}\\end{figure}": "", "\\section{A}\\begin{figure}[h]\\caption{Net}\\label{x}\\end{figure}": "",
        "Sand.\n\n\\refstepcounter{hyp}\\label{x}Sand.": "", "\\section{A}Sand.\n\n\\makeatletter\\def\\@currentlabel{A}\\makeatother Sand.\\label{x}": "apart"}
    heads = ("{article}\\usepackage{amsmath,breqn,longtable}", "{article}\\usepackage{amsmath,breqn,longtable,hyperref,cleveref}")
    for n, head in enumerate(heads):
        bodies = [(body.replace("{x}", "{x%d}" % k).replace(":x}", ":x%d}" % k), want) for k, (body, want) in enumerate(cases.items())]
        _, labels = random_labels.build(td / str(n), f"\\documentclass{head}\\newcounter{{hyp}}\\newtheorem{{thm}}{{Theorem}}\\begin{{document}}\\section{{First}}Sand.\n\n" + "\n\n\\clearpage Sand.\n\n".join(b for b, _ in bodies) + "\n\\end{document}\n")
        labels = {int(re.search(r"x(\d+)$", name)[1]): lab for name, lab in labels.items() if re.search(r"x(\d+)$", name)}
        assert len(labels) == len(cases), sorted(labels)
        for k, (body, want) in enumerate(cases.items()):
            got = "apart" if "apart" in labels[k] else " ".join(x for x in ("figure", "object") if x in labels[k])
            want = want[n] if isinstance(want, tuple) else want          # with hyperref a link goes to the long table, whose place nobody recorded
            assert got == want, (head, body, got, want)
    # the first formula of breqn has the number of the first section. Between two figures a label can be meant for either. Line numbers are a counter too, which comes between a heading and its label
    for n, (body, want) in enumerate((("\\section{A}\\begin{dmath}\\label{x}a\\end{dmath}", ""), ("\\section{A}" + figure + "\\label{fig:x}\n" + figure, "figure figure"), (
            "\\linenumbers Sand.\n\n" * 9 + "\\section{A}\\label{x}Sand.", ""))):
        _, labels = random_labels.build(td / f"one{n}", f"\\documentclass{{article}}\\usepackage{{amsmath,breqn,lineno}}\\begin{{document}}{body}\\end{{document}}\n", passes=1)
        lab, = labels.values()
        assert ("apart" * ("apart" in lab) or " ".join("figure" for _ in lab.get("figure", ()))) == want, (body, lab)


def test_label_beside_a_picture(td):
    """The captions stay, and two pictures change places with their labels: a panel with the same words under it, above it, or without a caption of its own. A wide
    panel puts its label far left of its caption."""
    import labelpages
    import random_labels
    slope = lambda up: "\\tikz\\draw (0,%d) -- (3,%d);" % ((0, 1) if up else (1, 0))
    rule = lambda up: "\\rule{%dcm}{1cm}" % (2 + up)
    tall = lambda up: "\\rule{2cm}{%dmm}" % (10 + 5 * up)
    part = lambda up: "\\rule{2cm}{1cm}" + "\\hspace{4pt}\\rule{1cm}{1cm}" * up
    panel = "\\begin{subfigure}{.8\\linewidth}\\centering %s\\end{subfigure}"
    kinds = {"below": (panel % "%s\\caption{Loss}\\label{%s}", slope), "above": (panel % "\\caption{Loss}\\label{%.0s%s}%s", slope), "plain": ("%s\\par{\\small Loss}\\label{%s}", slope),
             "wide": ("%s\\par{\\small Loss}\\label{%s}", rule), "tall": ("%s\\par{\\small Loss}\\label{%s}", tall),
             "one more part": ("%s\\par{\\small Loss}\\label{%s}", part), "far above": ("%s\\par\\vspace{2cm}{\\small Loss}\\label{%s}", slope)}

    def source(frame, picture, swap, word=""):
        def figure(up, caption):
            drawn, name = picture(up), "ba"[up]
            body = panel % f"\\caption{{Loss}}\\label{{{name}}}{drawn}" if frame.startswith("\\begin") and "%.0s" in frame else frame % (drawn, name)
            return f"\\begin{{figure}}[h]\\centering {body}\\caption{{Results on the {caption} data.}}\\end{{figure}}"
        return ("\\documentclass{article}\\usepackage{subcaption,tikz}\\begin{document}\n" + word + "The river.\n\n" + figure(not swap, "river") + "\n\n\\newpage The gauge.\n\n" + figure(swap, "coast") + "\n\\end{document}\n")
    for name, (frame, picture) in kinds.items():
        (ours, labels), (swapped, _), (same, _) = (random_labels.build(td / f"{name}{k}", source(frame, picture, *how), passes=1) for k, how in enumerate(((False,), (True,), (False, "A word. "))))
        assert {"a", "b"} <= set(labelpages.labels_not_there(ours, swapped, labels)) and labelpages.labels_not_there(ours, same, labels) == [], name
    # text of the other column at the height of the label is not the panel's
    columns = lambda word: ("\\documentclass[twocolumn]{article}\\begin{document}\\begin{figure}[t]\\rule{2cm}{1cm}\\caption{Sand of the river.}\\vbox{\\label{a}}\\end{figure}Left\\newpage "
                            + f"The {word} " * 40 + "\\end{document}")
    (ours, labels), (theirs, _) = (random_labels.build(td / word, columns(word), passes=1) for word in ("gauge", "bank"))
    assert labelpages.labels_not_there(ours, theirs, labels) == []


def test_label_in_the_last_line_of_a_caption(td):
    """That line does not have to be the same one in the published PDF: its first letter can be an index, which is larger there."""
    import labelpages
    import random_labels
    source = ("\\documentclass{article}\\usepackage[singlelinecheck=off]{caption}\\begin{document}The %s.\\begin{figure}[h]\\rule{2cm}{1cm}\\caption[Sand]{Sand of the valley at the "
                           "mill.\\\\{\\fontsize{%s}{8}\\selectfont c} is the level of the gauge.\\label{c}}\\end{figure}\\end{document}")
    (ours, a), (theirs, _) = (random_labels.build(td / size, source % (word, size), passes=1) for word, size in (("river", "7"), ("stream of the valley", "8")))
    assert labelpages.labels_not_there(ours, theirs, a) == []
    # the lines of an algorithm look like more of its caption, and are none
    steps = lambda *lines: "\\begin{algorithm}[h]\\caption{Early values of the bank.}\\begin{algorithmic}[1]" + "".join(f"\\State {line}" for line in lines) + "\\end{algorithmic}\\end{algorithm}"
    mine = "Grain size depends on the slope\\label{x}"
    source = lambda first, second: ("\\documentclass{article}\\usepackage{algorithm,algpseudocode}\\begin{document}The river.\n\n" + steps("Gravel fills the channel", *first) + "\\newpage The gauge.\n\n"
                                    + steps("Late water cuts the bed", *second).replace("Early values of the bank", "Late storms") + "\\end{document}")
    (ours, a), (theirs, _) = (random_labels.build(td / f"steps{k}", source(*lines), passes=1) for k, lines in enumerate((([mine], []), ([], [mine]))))
    assert labelpages.labels_not_there(ours, theirs, a) == ["x"]


def test_page_check_places(td):
    """labelpages.py takes the line that a mark belongs to, and the caption between two marks."""
    import labelpages

    def pdf(name, *lines, rotate=0):
        page = pymupdf.open().new_page(width=600, height=800)
        for x, y, text in lines:
            page.insert_text((x, y), text, fontsize=10, rotate=rotate)
        page.parent.save(str(td / name))
        return labelpages.Printed(td / name)

    left, right = "Sand of the north.", "Gravel of the south."
    end = 60 + pymupdf.get_text_length(left, fontsize=10)
    text = pdf("columns.pdf", (60, 100, left), (60, 130, "Water"), (end + 4, 100, right))
    read = lambda x, y, **more: (row := text.row(0, (x, y, 1), **more)) and text.text[row[0]:row[1]]
    assert (read(end + 1, 100), read(end + 2.5, 100)) == ("sandofthenorth", "gravelofthesouth"), "the nearer one"
    assert read(end - .5, 100, starts=True) == "gravelofthesouth", "a paragraph does not start at the end of a line"
    # a line of the left column that is too wide runs over the right one
    wide = "A line of the left column runs over into the column on its right"
    text = pdf("wide.pdf", (60, 100, wide), (250, 100, "Stone"), (60, 130, wide))
    assert read(250, 100, starts=True) is None and read(252, 100) is None, "nothing tells which of the two lines is the label's"
    text = pdf("over.pdf", (60, 100, wide), (150, 100, "Stone"), (60, 130, wide))
    assert read(150.3 + pymupdf.get_text_length("Stone", fontsize=10), 100) is None, "the label is at the end of a formula that is printed over a line of text"
    text = pdf("wide.pdf", (60, 100, wide), (250, 100, "Stone"), (60, 130, wide))
    assert read(250, 130, starts=True) is None and read(252, 130) == labelpages.letters(wide), "a paragraph does not start inside a line"
    text = pdf("columns.pdf", (60, 100, left), (60, 130, "Water"), (end + 4, 100, right))
    # rules for one text in two PDFs: the font, the case of small capitals, and as many copies on the page
    same = lambda a, b, fonts={}: labelpages._same_letters(a, b, fonts, 0, 4, 0, 0)
    (one, two) = (pdf(name, (60, 100, "Sand")) for name in ("one.pdf", "two.pdf"))
    assert same(one, two)
    for letter in two.at:
        letter[8] = "Courier"
    assert not same(one, two) and same(one, two, {"Helvetica": "Courier"}), "another font, unless the whole published PDF has it in the place of ours"
    (one, two) = (pdf(name, (60, 100, "Sand")) for name in ("one.pdf", "two.pdf"))
    two.all[1] = ("A", *two.all[1][1:])
    assert same(one, two), "small capitals can be called capitals: the font and the width are the same"
    two.at[1][9] += 2
    assert not same(one, two), "a real capital is wider"
    twice = pdf("twice.pdf", (60, 100, "Sand"), (60, 130, "Sand"))
    assert labelpages._on_page_too(twice, twice, {}, 0, 4, 0, (60, 100)) and not labelpages._on_page_too(twice, one, {}, 0, 4, 0, (60, 100)), "one of the two rows is gone, and nothing tells which"
    # the pieces of a tall | have the code of a form feed, and are no space
    import random_labels
    bar, _ = random_labels.build(td / "bar", "\\documentclass{article}\\begin{document}$$\\left|\\begin{array}{c}a\\\\b\\end{array}\\right.$$\\end{document}\n", passes=1)
    pieces = [char["c"] for block in pymupdf.open(bar)[0].get_text("rawdict")["blocks"] for line in block["lines"] for span in line["spans"] for char in span["chars"]].count("\x0c")
    assert [sign for sign, *_ in labelpages.Printed(bar).all].count("\x0c") == pieces > 0
    # the lines that belong to a formula: not a frame as wide as the page, and not what is at its number
    page = pymupdf.open().new_page(width=600, height=800)
    for x, word in (60, "abc"), (86, "7"):
        page.insert_text((x, 100), word, fontsize=10)
    for box in (40, 60, 560, 300), (60, 104, 76, 104.4), (84, 104, 92, 104.4):
        page.draw_rect(box, width=.2)
    page.parent.save(str(td / "lines.pdf"))
    place, lines = labelpages.Printed(td / "lines.pdf").figure_of(0, 3)
    assert place and len(lines) == 1 and lines[0][0] < 62, lines
    assert all(box[2] - box[0] < 400 for box in labelpages.Printed(td / "lines.pdf").figure_of(3, 4)[1])
    # every text with other numbers in the same places, in order
    numbers = pdf("numbers.pdf", (60, 100, "Table V: Sand"), (60, 120, "Table IV: Sand"), (60, 140, "Reach [3] here"), (60, 160, "Reach here"), (60, 180, "Reach [12] here"),
                  (60, 200, "q 18"), (60, 220, "1"), (60, 240, "b Mud"), (60, 260, "c Mud"), (60, 280, "between a Mud"), (90, 300, "Basalt"), (60, 300, "15"), (60, 320, "Basalt"), (60, 340, "Silt"),
                  (60, 380, "7 Clay"), (60, 400, "of 9 Clay"), (60, 420, "Clay"), (60, 440, "Hill 2020a net"), (60, 460, "Hill 2020b net"))
    assert numbers.alike("tableivsand", 10, (5, 7)) == ["tablevsand", "tableivsand"], "in the order of the document"
    assert numbers.alike("reach3here", 10) == ["reach3here", "reachhere", "reach12here"], "citations; a number can be missing"
    assert numbers.alike("q18", 10, (1, 3)) == ["q18"], "the number of the page below it is not a part of it"
    assert numbers.alike("bmud", 10, (0, 1)) == ["bmud", "cmud"], "the number is all that stands before the text on its line"
    assert numbers.alike("basalt15", 10) == ["basalt15", "basalt"], "the number of a line stands left of it"
    assert numbers.alike("hill2020anet", 10) == ["hill2020anet", "hill2020bnet"], "the letter after a year"
    assert labelpages._spots("theoremhsand", "h") == [(0, 0), (1, 2), (7, 8)] and labelpages._spots("sand", "") == labelpages._spots("b", "b") == [(0, 0)]
    assert numbers.alike("7clay", 10) == ["7clay", "9clay", "clay"] and numbers.alike("mud", 10) == numbers.alike("15", 10, (0, 2)) == []
    assert numbers.alike("tableivsand", 12, (5, 7)) == [], "letters of another size"
    assert not labelpages._no_other(numbers, numbers, "mud9", 10, (3, 4), False), "a text that is found in neither PDF is no proof"
    signs = pdf("signs.pdf", (60, 100, "- a + b!"), (60, 130, "Figure 1: Sand."), (60, 160, "See Figure 2: Sand."), (60, 190, "The grav-"), (60, 202, "el of the hill"), (60, 230, "(c)"), (60, 238, "+"))
    assert signs.whole(0, 2) == "-a+b!" and signs.whole(1, 2) == "+b!", "signs before the first and after the last letter"
    assert signs.alike("figure1sand", 10, (6, 7), caption=True) == ["figure1sand"] and len(signs.alike("figure1sand", 10, (6, 7))) == 2, "a caption starts its line"
    k = signs.text.index("thegravel")
    assert signs.whole(k, k + 9) == "Thegravel", "a hyphen at the end of a line"
    signs.all[signs.at[0][7]] = ("\ufb01", *signs.all[signs.at[0][7]][1:])
    assert signs.whole(0, 2) == "-fi+b!", "a ligature is its letters"
    assert read(30, 130, starts=True) == "water" and read(30, 130) is None and read(60, 115) is None, "an indented line; no line there"
    assert text.row(0, None) is None
    # text set at twice its size: the distances around a mark are twice as long
    assert text.text[slice(*text.row(0, (10, 130, 2), starts=True)[:2])] == "water" and read(10, 130, starts=True) is None

    text = pdf("captions.pdf", (60, 80, "Figure 1 shows sand."), (320, 200, "Figure 1 shows gravel."), (60, 200, "Figure 1: Sand."), (60, 270, "Figure 1 is new."))
    line = lambda y: next(k for k, at in enumerate(text.at) if at[1] == 60 and abs(at[2] - y) < 1)

    def caption(top, to=None, words="", x=60, mode="v", turn=1, **more):
        text.marks = {1: [(0, (turn, 0, 0, -1, x, top))], 2: [(0, (1, 0, 0, -1, *to[:2]))] if to else []}
        return labelpages._caption(text, {"page": 1, "from": (1, mode), "to": to and (2, to[2]), "width": 240, "names": ("Figure", "figure"), "number": "1", "words": words, **more})

    found = (line(200), line(200) + len("figure1sand"))
    assert caption(190, (60, 205, "v")) == caption(190, (130, 200, "h")) == caption(190) == caption(190, x=290, mode="h") == found
    assert caption(190, (60, 280, "v")) is None and caption(100) is None and caption(10, (60, 205, "v")) is None, "two such lines, or none close by"
    assert caption(500, words="sand") == found and caption(190, number="2") is None and caption(190, number=None) is None
    assert caption(190, turn=-1) is None and caption(500, words="sand", turn=-1) == found, "in a mirrored box only the words count"


def test_marks(td):
    """The marks of build_tex.py are where the text beside them is printed, whatever scales, turns or moves it, with every engine."""
    import build_tex
    import labelpages
    words = {"plain": "%s", "resize": "\\resizebox{7cm}{!}{\\begin{minipage}{14cm}\\noindent %s and more words\\end{minipage}}", "scale": "\\scalebox{.5}{%s}", "flat": "\\scalebox{2}[.5]{%s}",
             "mirror": "\\reflectbox{%s}", "turn": "\\rotatebox{90}{%s}", "raise": "\\raisebox{9pt}{%s}", "node": "\\tikz[scale=2]\\node[scale=.5,transform shape]{%s};",
             "tilt": "\\tikz\\node[rotate=30]{%s};", "group": "\\begin{tikzpicture}\\begin{scope}[transparency group,opacity=.5,scale=.7,transform shape]\\node{%s};\\end{scope}\\end{tikzpicture}", "nested": "\\scalebox{.7}{\\tikz\\node[scale=1.5]{\\scalebox{.8}{%s}};}",
             "saved": "\\savebox\\keep{%s}\\scalebox{.6}{\\usebox\\keep}", "margin": "\\marginpar{%s}", "top": "\\parbox[t][3cm][b]{4cm}{%s}", "cell": "\\begin{tabular}{l}%s\\end{tabular}",
             "shrink": "\\adjustbox{max width=1cm}{%s and more}", "wide": "\\begin{landscape}%s\\end{landscape}", "form": "\\ifdefined\\pdfxform\\setbox0\\hbox{Text before %s}\\pdfxform0\\pdfrefxform\\pdflastxform\\else%s\\fi", "string": "a (b \\textbackslash{}) ( q Q c %s"}
    source = ("\\documentclass{article}\\usepackage{graphicx,tikz,adjustbox,pdflscape}\\newsavebox\\keep\\begin{document}\n"
              + "\n\n".join(text.replace("%s", f"\\mbox{{\\label{{{name}}}W{name}}}") for name, text in words.items())
              + "\n\n\\savebox\\keep{\\label{both}Both}\\usebox\\keep\\usebox\\keep\n\\end{document}\n")
    for engine in ("pdflatex", "lualatex", "xelatex"):
        if not shutil.which(engine):
            continue
        folder = td / engine
        folder.mkdir()
        (folder / "main.tex").write_text(source)
        env = build_tex._tex_env("a", folder / "tmp")
        subprocess.run(build_tex.tex_command(engine, "main.tex"), cwd=folder, capture_output=True, env=env)
        if engine == "xelatex":
            command, own = build_tex.driver_command("main", folder, env)
            subprocess.run(command, cwd=folder, capture_output=True, env=own)
        labels, text = labelpages.places((folder / "main.aux").read_text()), labelpages.Printed(folder / "main.pdf")
        found = labelpages.marks(text.pdf)
        for name in words:
            (n, matrix), = found[labels[name]["at"]]
            k = text.text.index("w" + name, text.pages[n][0])
            long = (matrix[0] ** 2 + matrix[1] ** 2) ** .5
            c, s = matrix[0] / long, matrix[1] / long
            along = matrix[4] * c + matrix[5] * s, matrix[5] * c - matrix[4] * s
            assert n == labels[name]["page"] - 1 and abs(along[0] - text.at[k][1]) < .1 and abs(along[1] - text.at[k][2]) < .1, (engine, name, matrix, text.at[k])
            assert bool(text.point(n, labels[name]["at"])) == (name not in ("mirror", "turn", "tilt", "wide")), (engine, name)
        assert len(found[labels["both"]["at"]]) == 2 and text.point(labels["both"]["page"] - 1, labels["both"]["at"]) is None, engine
        if engine == "pdflatex":            # a form can have a matrix of its own, which pdfTeX never writes
            for x in range(1, text.pdf.xref_length()):
                if text.pdf.xref_get_key(x, "Subtype")[1] == "/Form":
                    text.pdf.xref_set_key(x, "Matrix", "[.5 0 0 .5 0 0]")
            text.pdf.save(str(folder / "matrix.pdf"))
            text = labelpages.Printed(folder / "matrix.pdf")
            (_, matrix), = labelpages.marks(text.pdf)[labels["form"]["at"]]
            k = text.text.index("wform")
            assert matrix[0] == .5 and abs(matrix[4] - text.at[k][1]) < .1 and abs(matrix[5] - text.at[k][2]) < .1, (matrix, text.at[k])


def test_recording_moves_nothing(td):
    """What the build records about labels and captions leaves every word where plain LaTeX puts it."""
    import random_labels
    full = "\\begin{figure}[h]\\centering\n\\rule{\\linewidth}{2cm}\n\\caption{A picture as wide as the text.}\n\\label{a}\n\\end{figure}\n"
    wrapped = ("\\subsection{Gauges}\n\\label{b}\n\\begin{wraptable}{r}{4cm}\\small\\vspace{-10mm}\\begin{tabular}{c}1\\end{tabular}\n\\caption{Loads.}\n\\vspace{-3mm}\n\\label{c}\n"
               "\\end{wraptable}\n\n" + "Every gauge was read twice a day by two people. " * 12 + "\n\n\\subsection{Sand}\\label{d}\nThe river carries sand. " * 2)
    source = ("\\documentclass{article}\n\\usepackage{graphicx,wrapfig}\n\\begin{document}\n\\section{Rivers}\\label{e}\n" + full + "\\begin{itemize}\\item\\label{f}\nOne.\n\\item Two.\\label{g}\\end{itemize}\n"
              + wrapped + "\n\\end{document}\n").replace("\\label{d}", "", 1)
    ours, labels = random_labels.build(td / "ours", source)
    (td / "plain").mkdir()
    (td / "plain/main.tex").write_text(source)
    for _ in range(2):
        subprocess.run(["pdflatex", "-no-shell-escape", "-interaction=batchmode", "main.tex"], cwd=td / "plain", capture_output=True)
    places = lambda pdf: [[(round(w[0], 1), round(w[1], 1), w[4]) for w in page.get_text("words")] for page in pymupdf.open(pdf)]
    assert set(labels) == set("abcdefg") and places(ours) == places(td / "plain/main.pdf")


def test_marks_beside_wrapped_figures(td):
    """The marks for labels, headings and the start of numbered objects move nothing either, above all in the paragraph on which wrapfig hangs its box: there a mark was a line of
    its own, and the page breaks of our build were not those of the paper."""
    import random_labels
    from concurrent.futures import ThreadPoolExecutor
    text = "Every gauge was read twice a day by two people. " * 9 + "\n\n"
    step = "\\refstepcounter{hyp}"
    cases = {}
    for name, box in ("caption", "\\begin{wrapfigure}{r}{4cm}\\rule{3cm}{1cm}\\caption{Net.}\\end{wrapfigure}\n"), ("bare", "\\begin{wrapfigure}{r}{4cm}\\rule{3cm}{1cm}\\end{wrapfigure}\n"):
        cases |= {f"{name} {k}": body for k, body in enumerate((
            "\\section{A}" + box + text * 2, "\\section{A}\\label{a}" + box + text * 2, "\\section{A}\n" + box + "\\label{a}" + text * 2, text + box + "\\begin{thm}" + text + "\\end{thm}" + text,
            text + "\\begin{thm}" + box + text + "\\end{thm}" + text, text + box + step + text * 2, text + box + "\\begin{enumerate}\\item " + text + "\\end{enumerate}" + text, text + step + box + text * 2,
            text + box + "\\label{a}" + text * 2, "\\begin{enumerate}\\item " + box + text + "\\end{enumerate}" + text))}
    cases |= {"footnote": f"{text}Sand\\footnote{{{text}}}. {text}", "caption without a float": text + "\\begin{center}\\rule{2cm}{1cm}\\captionof{figure}{Net}\\end{center}" + text,
              "long table": text + "\\begin{longtable}{l}\\caption{Net}\\\\a\\\\b\\end{longtable}" + text, "large letter": "\\lettrine{A}{ll} " + text * 2, "in the line": f"{text}a {step}b~{step}c. {text}",
              "columns": f"\\begin{{multicols}}{{2}}{text}\\begin{{enumerate}}\\item A\\item B\\end{{enumerate}}{text}\\end{{multicols}}", "margin": f"{text}A\\marginpar{{{step}Note}}. {text}",
              "title": "\\title{T}\\author{A\\thanks{B}}\\maketitle\\begin{abstract}Sand.\\end{abstract}\\tableofcontents\\section{A}" + text}
    words = lambda pdf: [[(w[0], w[1], w[4]) for w in page.get_text("words")] for page in pymupdf.open(pdf)]

    def pair(name):
        source = ("\\documentclass{article}\\usepackage{graphicx,wrapfig,caption,longtable,lettrine,multicol}\\newcounter{hyp}\\newtheorem{thm}{Theorem}\\begin{document}\n" + cases[name] + "\n\\end{document}\n")
        ours, _ = random_labels.build(td / name / "ours", source)
        (td / name / "plain").mkdir()
        (td / name / "plain/main.tex").write_text(source)
        for _ in range(2):
            subprocess.run(["pdflatex", "-no-shell-escape", "-interaction=batchmode", "main.tex"], cwd=td / name / "plain", capture_output=True)
        return name, words(ours), words(td / name / "plain/main.pdf")

    with ThreadPoolExecutor(4) as pool:
        for name, ours, plain in pool.map(pair, cases):
            assert [[w[2] for w in page] for page in ours] == [[w[2] for w in page] for page in plain], name
            assert max(max(abs(p[0] - q[0]), abs(p[1] - q[1])) for a, b in zip(ours, plain) for p, q in zip(a, b)) < .1, name


def test_labels_of_included_files(td):
    """A reference to a label in a file read with \\include prints its number, and the label has its page."""
    P = td / "p"
    (P / "raw/src/parts").mkdir(parents=True)
    (P / "raw/src/parts/one.tex").write_text("One. \\begin{equation}a = b\\label{eq:one}\\end{equation}\n")
    pages, _ = _label_pages(P, "\\documentclass{article}\n\\usepackage{hyperref}\n\\begin{document}\nSee Eq.~\\ref{eq:one} and Eq.~\\ref{eq:two}.\n"
                            "\\include{parts/one}\nTwo. \\begin{equation}c = d\\label{eq:two}\\end{equation}\n\\end{document}\n")
    assert pages == {"eq:one": "2", "eq:two": "3"}, pages
    assert "See Eq. 1 and Eq. 2." in (P / "work/body.tex").read_text(), (P / "work/body.tex").read_text()[:300]


EPS = """%!PS-Adobe-3.0 EPSF-3.0
%%BoundingBox: 0 0 200 100
/Helvetica findfont 14 scalefont setfont 20 40 moveto (shallow channel) show
0 0 moveto 200 100 lineto stroke
"""


def test_eps_figures(td):
    """An EPS figure is converted before LaTeX runs, by a fixed command that no file name and no figure can change; LaTeX starts no program."""
    P = td / "p"
    src = P / "raw/src"
    (src / "figures").mkdir(parents=True)
    (src / "main.tex").write_text(r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
\immediate\write18{touch by_latex}
A river.
\begin{figure}\includegraphics{figures/tree.eps}\caption{A tree.}\end{figure}
\end{document}
""")
    (src / "figures/tree.eps").write_text(EPS + "showpage\n")
    name = "|cd;touch by_name;.eps"      # a bare cd goes to $HOME, which is td here: the marker outlives the converter's temporary folder
    (src / "figures" / name).write_text(EPS + "showpage\n")
    secret, made = td / "secret.txt", td / "by_figure.txt"
    secret.write_text("a private line")
    (src / "reads.eps").write_text(EPS + f"({secret}) (r) file 40 string readline pop 20 20 moveto show showpage\n")
    (src / "writes.eps").write_text(EPS + f"({made}) (w) file (x) writestring showpage\n")
    if not can_run(shutil.which("gs"), "conversion of EPS figures", "ghostscript (gs) is not installed"):
        return
    env = {**os.environ, "HOME": str(td)}
    unsafe = [f"-sOutputFile={name}" if a.startswith("-sOutputFile") else a for a in build_tex.EPS_COMMAND]
    shutil.copy(src / "figures/tree.eps", td / "in.eps")
    (td / "elsewhere").mkdir()
    subprocess.run([*unsafe[:-1], str(td / "in.eps")], cwd=td / "elsewhere", env=env, capture_output=True, stdin=subprocess.DEVNULL)
    assert (td / "by_name").exists(), "the file name starts nothing even in a command that contains it, so this test would prove nothing"
    (td / "by_name").unlink()
    cp = subprocess.run([PY, "-B", str(HARNESS / "build_tex.py"), str(P)], capture_output=True, text=True, env=env)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "shallow channel" in "".join(p.get_text() for p in pymupdf.open(P / "build/main.pdf")), "the figure is not in the compiled paper"
    assert not [f for f in td.rglob("by_*")], "a figure, its name or the LaTeX started a program or wrote a file"
    assert "reads.eps" in cp.stdout and "writes.eps" in cp.stdout and not (P / "build/reads-eps-converted-to.pdf").exists(), cp.stdout

    # without Ghostscript the message says what is missing
    path = os.environ["PATH"]
    try:
        os.environ["PATH"] = ""
        failed = build_tex.convert_eps(src, "none")
    finally:
        os.environ["PATH"] = path
    assert "not installed" in failed["figures/tree.eps"], failed


def test_build_of_another_version(td):
    """prepare_tex.py stops at a build/ that another version made, instead of writing a text without pages; build_tex.py makes it again."""
    P, main = td / "p", "\\documentclass{article}\n\\begin{document}\nA river.\\label{a}\n\\end{document}\n"
    assert _label_pages(P, main)[0] == {"a": "1"}
    record = P / "build/paper_extract.json"
    for old in ({"version": build_tex.BUILD_VERSION - 1}, None):
        record.write_text(json.dumps(old)) if old else record.unlink()
        before = (P / "work/manifest.json").read_text()
        cp = subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(P)], capture_output=True, text=True)
        assert cp.returncode and "made by another version" in cp.stderr and (P / "work/manifest.json").read_text() == before, cp
        for stage in ("build_tex.py", "prepare_tex.py"):
            cp = subprocess.run([PY, "-B", str(HARNESS / stage), str(P)], capture_output=True, text=True, env={**os.environ, "PAPER_EXTRACT_SANDBOX": "none"})
            assert cp.returncode == 0 and "build exists" not in cp.stdout, (stage, cp)
        assert json.loads((P / "work/manifest.json").read_text())["labels"]["a"]["page"] == "1"


def test_label_of_a_part_left_out(td):
    """With \\includeonly a part keeps the .aux file of an earlier build. Its labels give their numbers, but no page: this PDF lacks the part."""
    part = lambda name: f"Part {name}. \\begin{{equation}}a = b\\label{{eq:{name}}}\\end{{equation}}\n"
    P = td / "p"
    (P / "raw/src/parts").mkdir(parents=True)
    for name in ("one", "two", "three"):
        (P / f"raw/src/parts/{name}.tex").write_text(part(name))
    (P / "raw/src/parts/two.aux").write_text("\\relax \n\\newlabel{eq:two}{{2}{1}{}{equation.0.2}{}}\n\\@setckpt{parts/two}{\\setcounter{page}{2}\\setcounter{equation}{2}}\n")
    pages, said = _label_pages(P, "\\documentclass{article}\n\\usepackage{hyperref}\n\\includeonly{parts/one,parts/three}\n\\begin{document}\n\\include{parts/one}\n"
                               "\\include{parts/two}\n\\include{parts/three}\nBack to \\ref{eq:two}. " + part("last") + "\\end{document}\n")
    assert pages == {"eq:one": "1", "eq:two": None, "eq:three": "2", "eq:last": "3"} and "1 of 4 labels. None was guessed: eq:two" in said, (pages, said)


def _build(P, files, main="main.tex", env=None):
    """Compile a paper made of `files` ({name: text}) without an OS sandbox. (finished process, text of the PDF or None)"""
    for name, text in files.items():
        (P / "raw/src" / name).parent.mkdir(parents=True, exist_ok=True)
        (P / "raw/src" / name).write_bytes(text if isinstance(text, bytes) else text.encode())
    cp = subprocess.run([PY, "-B", str(HARNESS / "build_tex.py"), str(P), "--force"], capture_output=True, text=True,
                        env={**os.environ, "PAPER_EXTRACT_SANDBOX": "none", **(env or {})})
    pdf = P / "build" / (pathlib.Path(main).stem + ".pdf")
    return cp, "".join(p.get_text() for p in pymupdf.open(pdf)) if cp.returncode == 0 else None


def _driver_of_2022(td):
    """The installed pdftex.def, changed back to what it did until April 2024: epstopdf-base only when LaTeX may start programs."""
    path = subprocess.run(["kpsewhich", "pdftex.def"], capture_output=True, text=True).stdout.strip()
    text = pathlib.Path(path).read_text()
    if "\\ifnum\\pdfshellescape>0" in text:
        return text
    start, load = "\\edef\\Gin@extensions{\\Gin@extensions,.eps}%", "\\RequirePackage{epstopdf-base}[2009/07/12]%"
    assert text.count(start) == 1 and text.count(load) == 1, f"{path} has changed; look for the place where it loads epstopdf-base"
    return text.replace(start, "\\ifnum\\pdfshellescape>0 %\n" + start).replace(load, load + "\n\\fi")


def test_eps_figures_with_an_old_driver(td):
    """An EPS figure is in the compiled paper also with the pdftex.def of 2022, on the same pages; one that LaTeX leaves out fails the run."""
    if not can_run(shutil.which("gs"), "EPS figures with an old pdftex.def", "ghostscript (gs) is not installed"):
        return
    lines = [f"We measured the flow of the {name} in spring and again in autumn, and both times the gauge at the bridge agreed with the weir."
             for name in ("Alder", "Birch", "Cedar", "Dogwood", "Elder")]
    def files(preamble, old=True):
        doc = ("\\documentclass{article}\n" + preamble + "\\begin{document}\n" + "\n\n".join(lines)
               + "\n\\begin{figure}[h]\\includegraphics{figs/tree.eps}\\caption{A tree.}\\end{figure}\n\\newpage\nThe end.\n\\end{document}\n")
        return {"main.tex": doc, "figs/tree.eps": EPS + "showpage\n", **({"pdftex.def": _driver_of_2022(td)} if old else {})}

    pages = lambda P: [" ".join(p.get_text().split()) for p in pymupdf.open(P / "build/main.pdf")]
    graphicx = "\\usepackage{graphicx}\n"
    _, text = _build(td / "new", files(graphicx, old=False))
    assert "shallow channel" in text and len(pages(td / "new")) == 2, text
    for name, preamble in {"plain": graphicx, "epstopdf": graphicx + "\\usepackage{epstopdf}\n",
                           "folder": graphicx + "\\usepackage[update,outdir=./elsewhere/]{epstopdf}\n"}.items():
        cp, text = _build(td / name, files(preamble))
        assert text and pages(td / name) == pages(td / "new"), (name, text, cp)
        assert json.loads((td / name / "build/paper_extract.json").read_text())["missing_figures"] == [], cp
    drawn = pages(td / "plain")

    # this paper tells the driver not to use converted figures: LaTeX prints a box with the file name and exits 0
    P = td / "2401.00004"
    cp, text = _build(P, files("\\newcommand{\\DoNotLoadEpstopdf}{}\n" + graphicx))
    assert cp.returncode == 0 and "shallow channel" not in text and "figs/tree.eps" in cp.stdout, cp
    shutil.copy(td / "new/build/main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00004v1", "title": "Rivers", "authors": ["Ada Brook"], "abstract": "",
                                                     "published": "2024-01-02T00:00:00Z", "updated": "2024-01-02T00:00:00Z"}))
    with contextlib.redirect_stdout(io.StringIO()):
        res = cli_mod.run_pipeline(str(P), route="auto", ocr="off", quiet=True)
    report = (P / "out/validation_report.md").read_text()
    assert res["verdict"] == "FAIL" and "figures missing from the build" in res["failures"] and not res["fallback_from_tex"], res
    assert "figs/tree.eps: converted, but LaTeX did not put it into the PDF" in report, report[:3000]

    # a build folder of an older version of the script is not used again
    (P / "build/paper_extract.json").unlink()
    (P / "raw/src/main.tex").write_text(files(graphicx)["main.tex"])
    build = lambda: subprocess.run([PY, "-B", str(HARNESS / "build_tex.py"), str(P)], capture_output=True, text=True).stdout
    assert "build exists" not in build() and pages(P) == drawn and "build exists" in build()



def test_doctor_names_an_old_ghostscript(td):
    """doctor warns about a Ghostscript that a crafted EPS figure can break out of; a package with the fix in it is fine."""
    flaw = build_tex.ghostscript_flaw
    assert not any(map(flaw, ("10.08.0", "10.08.1", "10.10.0", "11.00.0")))
    assert all("10.08.0" in flaw(v) and "CVE-2026-101258" in flaw(v) for v in ("10.05.1", "10.07.1", "9.55.0", "10.05.1", "no version"))
    assert not flaw("10.05.1", "10.05.1~dfsg-1+deb13u3") and flaw("10.05.1", "10.05.1~dfsg-1+deb13u2") and flaw("10.05.1", "10.05.1~dfsg-1")
    assert not flaw("10.02.1", "10.02.1~dfsg1-0ubuntu7.10") and flaw("10.02.1", "10.02.1~dfsg1-0ubuntu7.9")
    for number, status in (("10.05.1", "warn"), ("10.08.0", "ok")):
        (td / "gs").write_text(f"#!/bin/sh\necho {number}\n")
        (td / "gs").chmod(0o755)
        cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "doctor", "--json"], capture_output=True, text=True,
                            env={**os.environ, "PATH": f"{td}{os.pathsep}{os.environ['PATH']}"})
        found = next(c for c in json.loads(cp.stdout)["checks"] if c["name"] == "gs")
        assert found["status"] == status and number in found["detail"] and ("CVE" in found["detail"]) == (status == "warn"), found


def test_doctor_checks_the_pdf_layout_reader(td):
    """The PDF route needs a working parse_document even when PyMuPDF itself is installed."""
    import tomllib

    dependencies = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    assert any(re.match(r"(?i)^pymupdf4llm\b", dep) for dep in dependencies), dependencies
    helpers = td / "pymupdf4llm" / "helpers"
    helpers.mkdir(parents=True)
    for package in (helpers.parent, helpers):
        (package / "__init__.py").touch()
    env = {**os.environ, "PYTHONPATH": str(td) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    for layout in (None, "print('layout notice')\nparse_document = None\n"):
        if layout:
            (helpers / "document_layout.py").write_text(layout)
        cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "doctor", "--json"],
                            capture_output=True, text=True, env=env, timeout=30)
        result = json.loads(cp.stdout)
        checks = {c["name"]: c for c in result["checks"]}
        assert checks["pymupdf"]["status"] == "ok", checks
        row = checks["pymupdf4llm"]
        assert cp.returncode == 1 and not result["ok"] and "pymupdf4llm" in result["failed_required"], result
        assert row["required"] and row["status"] == "fail" and "PDF" in row["detail"] and "pip install" in row["detail"], row


def test_doctor_speaks_to_a_user(td):
    """On a computer with nothing installed, doctor says for each missing program what does not work without it and how to get it. It names
    no internal test and no private paper collection."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PAPER_EXTRACT_", "OPENROUTER"))}
    env.update(PATH=str(td), HOME=str(td), PAPER_EXTRACT_CORPUS=str(td / "papers"))
    cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "doctor", "--json"], capture_output=True, text=True, env=env)
    checks = {c["name"]: c for c in json.loads(cp.stdout)["checks"]}
    missing = {n: c["detail"] for n, c in checks.items() if c["status"] != "ok"}
    assert cp.returncode == 1 and {"pandoc --sandbox", "pdfinfo", "pdflatex", "bibtex", "biber", "gs", "docling", "headless-agent-cli", "OPENROUTER_API_KEY"} <= set(missing), cp.stdout
    for name, detail in missing.items():
        assert re.search(r"install|part of|https://|sandbox", detail, re.I) and len(detail) > 40, (name, detail)
    assert not re.search(r"\bTrack\b|\bevals?\b|corpus|PATH$", cp.stdout), cp.stdout
    # measured: harness/tests/results/tex_setups_2026-12-24.md
    assert "Of 12 test papers, 4 then pass" in missing["pdflatex"] and "29% of the numbers in tables" in missing["pdflatex"], missing["pdflatex"]


def test_a_list_marker_does_not_replace_a_word_in_the_comparison(td):
    """When two items share eleven words, the twelfth can show a swap behind unchanged markers."""
    import inplace
    intro = "the crews agreed on two simple rules".split()
    words = "the last boat in the summer race always leaves the harbour".split()
    left, right = [*words, "northbound"], [*words, "southbound"]
    pdf = [*intro, "iv", *left, "v", *right]
    marks = {len(intro), len(intro) + 1 + len(left)}
    swapped = [intro, ["iv", *right], ["v", *left]]
    links = inplace.after_each(pdf, swapped, marks=marks, items={1, 2})
    assert links.get(0) == {2}, links


def test_list_item_order(td):
    """Exercise printed list markers and unrelated short labels through the full validator on synthetic papers."""
    cp = subprocess.run([PY, "-B", str(HARNESS / "tests/test_list_order.py")], cwd=REPO, text=True, capture_output=True)
    assert cp.returncode == 0 and "ALL TESTS PASSED" in cp.stdout.splitlines(), cp.stdout + cp.stderr
    assert "ok  test_roman_and_arabic_marks" in cp.stdout and "ok  test_parenthesized_marks" in cp.stdout, cp.stdout


def test_font_metrics_and_first_run_routes(td):
    """Check the missing font messages and the first-run route counts, including PDF fallbacks."""
    cp = subprocess.run([PY, "-B", str(HARNESS / "tests/test_font_metric.py"), "-v"], cwd=REPO, text=True, capture_output=True)
    assert cp.returncode == 0 and "OK" in cp.stderr.splitlines(), cp.stdout + cp.stderr
    assert "test_source_is_there " in cp.stderr and "test_old_rounds " in cp.stderr, cp.stderr


def test_what_is_missing_from_tex_is_named(td):
    """The report names a package, class, TikZ library or BibTeX style that TeX does not have, also when the paper builds without it, and how to install it."""
    text = "\n\n".join(f"We measured the flow of the {n} in spring and again in autumn, and both times the gauge agreed with the weir." for n in ("Alder", "Birch", "Cedar"))
    page = "\\documentclass{%s}\n%s\\begin{document}\n" + text + "\n%s\\end{document}\n"
    cases = {"package": (page % ("article", "\\usepackage{no-such-package}\n", ""), "the package no-such-package.sty", "tlmgr install no-such-package"),
             "class": (page % ("no-such-class", "", ""), "the document class no-such-class.cls", "/no-such-class.cls"),
             "tikz": (page % ("article", "\\usepackage{tikz}\\usetikzlibrary{nosuchlibrary}\n", ""), "the TikZ library nosuchlibrary", "/tikzlibrarynosuchlibrary.code.tex")}
    good = td / "good"
    cp, _ = _build(good, {"main.tex": page % ("article", "", "")})
    assert not build_tex.missing_from_tex(good / "build") and "missing from" not in cp.stdout, cp
    for name, (source, want, command) in cases.items():
        P = td / name
        cp, _ = _build(P, {"main.tex": source})
        said = cp.stdout + cp.stderr
        assert "missing from this computer's TeX: " + want in said and command in said, (name, said[-900:])
        if name != "package":
            continue
        shutil.copy(good / "build/main.pdf", P / "raw/paper.pdf")       # and in the report, after the fallback to the PDF
        (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00005v1", "title": "Rivers", "authors": ["Ada Brook"], "abstract": "",
                                                         "published": "2024-01-02T00:00:00Z", "updated": "2024-01-02T00:00:00Z"}))
        with contextlib.redirect_stdout(io.StringIO()):
            cli_mod.run_pipeline(str(P), route="auto", ocr="off", quiet=True)
        assert want in (P / "out/validation_report.md").read_text().split("## 1.")[0]

    # a missing BibTeX style does not stop LaTeX: the paper is built, without its references
    bib = "@article{a, author={Ada Brook}, title={Rivers}, journal={Water}, year={2020}}\n"
    P = td / "style"
    source = page % ("article", "", "As shown before \\cite{a}.\n\\bibliographystyle{%s}\\bibliography{refs}\n")
    cp, _ = _build(P, {"main.tex": source % "nosuchstyle", "refs.bib": bib})
    assert (P / "build/main.pdf").exists() and "the BibTeX style nosuchstyle.bst" in cp.stdout, cp
    shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text((td / "package/raw/metadata.json").read_text())
    with contextlib.redirect_stdout(io.StringIO()):
        cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
    assert "- missing from this computer's TeX: the BibTeX style nosuchstyle.bst." in (P / "out/validation_report.md").read_text().split("## 1.")[0]
    # once it is there, the next run builds the paper again
    shutil.copy(subprocess.run(["kpsewhich", "plain.bst"], capture_output=True, text=True).stdout.strip(), P / "raw/src/nosuchstyle.bst")
    cp = subprocess.run([PY, "-B", str(HARNESS / "build_tex.py"), str(P)], capture_output=True, text=True)
    assert "build exists" not in cp.stdout and "missing from" not in cp.stdout and "Water" in (P / "build/main.bbl").read_text(), cp


def test_figure_placed_with_epsfbox(td):
    """A figure that LaTeX leaves out because it is placed with a PostScript command is named, and the run fails."""
    long = "a_long_folder_name_for_the_figures_of_this_paper/the_tree_of_the_river_and_its_channels.eps"
    text = " ".join(f"The {n} river runs from the {h} hills to the sea, and nobody has measured its depth in the cold months of the year." for n, h in (
        ("first", "northern"), ("second", "southern"), ("third", "eastern"), ("fourth", "western")))
    main = ("\\documentclass{article}\n%s\\begin{document}\nA river. " + text + "\n\\begin{figure}[h]%s\\caption{A tree.}\\end{figure}\n\\end{document}\n")
    for name, before, figure, files in (("epsfbox", "\\input epsf\n", "\\epsfbox{tree.eps}", ["tree.eps"]),
                                        ("special", "", f'\\special{{psfile="{long}" hscale=50}}\\special{{PSfile=two.ps}}\\special{{color push gray 0}}', [long, "two.ps"])):
        P = td / name
        cp, _ = _build(P, {"main.tex": main % (before, figure), **{f: EPS + "showpage\n" for f in files}})
        missing = json.loads((P / "build/paper_extract.json").read_text())["missing_figures"]
        assert cp.returncode == 0 and [m.split(":")[0] for m in missing] == files and "PostScript command" in missing[0], (missing, cp)
    if can_run(shutil.which("lualatex"), "figures that LuaLaTeX leaves out", "lualatex is not installed"):
        # build_tex.py never runs it without a sandbox; its command is run here as it would be inside one
        for name, names in (("epsfbox", ["tree.eps"]), ("special", [long, "two.ps"])):
            work = td / f"lua_{name}"
            shutil.copytree(td / name / "raw/src", work)
            subprocess.run(build_tex.tex_command("lualatex", "main.tex"), cwd=work, env=build_tex._tex_env(openin_mode="r", tmp_dir=td), capture_output=True, timeout=120)
            assert build_tex.ignored_figures(work, "main") == names, (build_tex.ignored_figures(work, "main"), (work / "main.log").read_text()[-500:])
    P = td / "epsfbox"
    shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00004", "title": "Rivers", "authors": ["Ada Brook"], "source_type": "arxiv"}))
    cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P)], capture_output=True, text=True,
                        env={**os.environ, "PAPER_EXTRACT_SANDBOX": "none"})
    report = (P / "out/validation_report.md").read_text()
    assert cp.returncode and "figures missing from the build" in report and "tree.eps" in report, (cp, report)


def test_drawing_in_raw_postscript(td):
    """A drawing that the paper gives as PostScript code is reported when it is not in the built PDF, with each engine."""
    main = "\\documentclass{article}\n%s\\begin{document}\nA river.\\special{%s}\n\\end{document}\n"
    simple, hard = '" 0 0 moveto 50 50 lineto 100 0 lineto closepath fill', '" 0 1 5 { 10 mul 0 moveto 0 50 rlineto stroke } for'
    missing = lambda P: json.loads((P / "build/paper_extract.json").read_text())["missing_figures"]
    cp, _ = _build(td / "pdf", {"main.tex": main % ("", simple)})
    assert cp.returncode == 0 and len(missing(td / "pdf")) == 1 and "PostScript code" in missing(td / "pdf")[0], cp
    for name, code in (("ps", "ps: 0 0 moveto 50 50 rlineto stroke"), ("pss", "ps::[begin] 0 0 moveto (sand) show")):
        cp, _ = _build(td / name, {"main.tex": main % ("", code)})
        assert cp.returncode == 0 and len(missing(td / name)) == 1 and "PostScript code" in missing(td / name)[0], (name, cp)
    for name, code in (("none", "color push gray 0"), ("nothing", "ps: /strokes 5 def")):
        _build(td / name, {"main.tex": main % ("", code)})
        assert missing(td / name) == [], name
    if can_run(shutil.which("xelatex"), "raw PostScript with XeLaTeX", "xelatex is not installed"):
        for name, code in (("simple", simple), ("hard", hard)):
            cp, _ = _build(td / name, {"main.tex": main % ("\\usepackage{fontspec}\n", code)})
            drawn = len(pymupdf.open(td / name / "build/main.pdf")[0].get_drawings())
            assert cp.returncode == 0 and bool(drawn) == (name == "simple") and len(missing(td / name)) == (0 if drawn else 1), (name, drawn, missing(td / name))
    if can_run(shutil.which("lualatex"), "raw PostScript with LuaLaTeX", "lualatex is not installed"):
        work = td / "lua"        # its command is run here as it would be inside a sandbox
        work.mkdir()
        for code, expected in ((simple, 1), ("ps: 0 0 moveto 50 50 rlineto stroke", 1), ("ps: /strokes 5 def", 0)):
            (work / "main.tex").write_text(main % ("", code))
            subprocess.run(build_tex.tex_command("lualatex", "main.tex"), cwd=work, env=build_tex._tex_env(openin_mode="r", tmp_dir=td), capture_output=True, timeout=120)
            assert build_tex.raw_postscript(work, "main") == (expected, 0), code


def test_drawing_that_the_log_cuts_off(td):
    """pdfLaTeX's log has the first 64 characters of a PostScript command: a drawing whose painting comes later, stands on several lines, or in the paper's own .sty or .cls file is
    reported too, and a long command that paints nothing is not."""
    long = "ps: gsave " + "/boat 12 def /river 14 def " * 4
    main = "\\documentclass{article}\\usepackage{boats}\n\\begin{document}\nA river.\\drawboat\n%s\n\\end{document}\n"
    cases = {"late": (long + "0 0 moveto 9 9 lineto stroke", 1), "lines": ("ps: gsave\n/boat 12 def /river 14 def /harbour 99 def /quay 7 def\n/oar 3 def 0 0 moveto\n9 9 lineto stroke", 1), "none": (long, 0)}
    for name, (code, expected) in cases.items():
        for suffix, files in {"tex": {"main.tex": main % ("\\special{%s}" % code), "boats.sty": "\\def\\drawboat{}\n"},
                              "sty": {"main.tex": main % "", "boats.sty": "\\def\\drawboat{\\special{%s}}\n" % code}}.items():
            P = td / f"{name}_{suffix}"
            cp, _ = _build(P, files)
            missing = json.loads((P / "build/paper_extract.json").read_text())["missing_figures"]
            assert cp.returncode == 0 and len(missing) == expected, (name, suffix, missing, cp)


def test_results_that_the_paper_ships(td):
    """Files of the paper with the names of our own results do not count as such: its main.pdf and main.aux when LaTeX stops, a paper_extract.json that says that all is done, an
    .aux in a folder. Its .bbl is kept, and so is the .aux of another paper that \\externaldocument reads."""
    made = {"version": build_tex.BUILD_VERSION, "missing_figures": [], "pages_built": 1, "pages_arxiv": 1}
    forged = "\\relax\n\\newlabel{fig:boat}{{99}{99}}\n"
    shipped = {"main.aux": forged, "MAIN.OUT": "x", "main.log": "x", "main.bcf": "x", "l1.log": "x", "x.log": "Interpreting PS code failed", "error.txt": "x", "paper_extract.json": json.dumps(made),
               "part/one.aux": "% paper-extract figure: boat-eps-converted-to.pdf\n"}
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "somebody's own copy")
    P = td / "stops"
    cp, _ = _build(P, {"main.tex": "\\documentclass{article}\n\\begin{document}\n\\end{document}\n", **shipped, "main.pdf": doc.tobytes()})
    for again in (1, 2):
        assert cp.returncode and not any((P / "build" / n).exists() for n in ("main.pdf", "paper_extract.json")) and "newlabel" not in (
            (P / "build/main.aux").read_text() if (P / "build/main.aux").exists() else ""), (again, cp.stdout[-300:])
        cp = subprocess.run([PY, str(HARNESS / "build_tex.py"), str(P)], capture_output=True, text=True, env={**os.environ, "PAPER_EXTRACT_SANDBOX": "none"})
    P = td / "runs"
    cp, _ = _build(P, {"main.tex": "\\documentclass{article}\\usepackage{xr}\\externaldocument{other}\n\\begin{document}\nSee \\ref{fig:boat} and \\cite{ada}.\\include{part/one}\n"
                       "\\bibliography{lost}\n\\end{document}\n", "part/one.tex": "A river.\n", **shipped, "other.aux": forged,
                       "main.bbl": "\\begin{thebibliography}{1}\\bibitem{ada} Ada Example, Boats.\\end{thebibliography}\n"})
    text = pymupdf.open(P / "build/main.pdf")[0].get_text()
    assert cp.returncode == 0 and "See 99 and [1]" in text and json.loads((P / "build/paper_extract.json").read_text())["missing_figures"] == [], text
    (P / "build/paper_extract.json").write_text("[broken")
    cp = subprocess.run([PY, str(HARNESS / "build_tex.py"), str(P)], capture_output=True, text=True, env={**os.environ, "PAPER_EXTRACT_SANDBOX": "none"})
    assert cp.returncode == 0 and json.loads((P / "build/paper_extract.json").read_text())["version"] == build_tex.BUILD_VERSION, cp.stderr[-300:]


def test_names_for_kpsewhich(td):
    """The name of a paper's class goes to kpsewhich as a name only: nothing that starts like an option or leads elsewhere, with a time limit, and without the program there is no crash."""
    import ast
    code = (HARNESS / "prepare_tex.py").read_text()
    space = {n: __import__(n) for n in ("re", "shutil", "subprocess", "pathlib")}
    exec(ast.get_source_segment(code, next(n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef) and n.name == "tex_file")), space)
    assert code.count('"kpsewhich"') == code.count('"kpsewhich"', code.index("def tex_file"), code.index("# the journal names of the class")), "kpsewhich is called elsewhere too"
    tools, asked = td / "tools", td / "asked"
    tools.mkdir()
    (tools / "kpsewhich").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> '{asked}'\necho '{td}/boats.cls'\n")
    (tools / "kpsewhich").chmod(0o755)
    (td / "boats.cls").write_text("a class")
    with mock.patch.dict(os.environ, {"PATH": f"{tools}:/usr/bin:/bin"}):
        for bad in ("-var-value=HOME", "--format=tfm", ".hidden", "../boats.cls", "a b.cls", "$(id).cls", "_x.cls", "a..b", ""):
            assert space["tex_file"](bad) == "" and not asked.exists(), bad
        assert space["tex_file"]("boats.cls") == "a class"
        said = asked.read_text().split("\n")
        assert "--no-mktex=tex" in said and said.index("--") == said.index("boats.cls") - 1
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("kpsewhich", 1)) as run:
            assert space["tex_file"]("boats.cls") == "" and run.call_args.kwargs["timeout"] <= 60
    with mock.patch.dict(os.environ, {"PATH": str(td / "nothing")}):
        assert space["tex_file"]("boats.cls") == ""


def test_eps_time_limit(td):
    """All EPS figures of a paper share one time limit; the figures it leaves out are named with that reason."""
    (td / "bin").mkdir()
    (td / "bin/gs").write_text("#!/bin/sh\nexec sleep 1\n")
    (td / "bin/gs").chmod(0o755)
    (td / "src").mkdir()
    for i in range(8):
        (td / f"src/{i}.eps").write_text(EPS)
    path, limit = os.environ["PATH"], getattr(build_tex, "EPS_TOTAL_TIMEOUT", None)
    start = time.monotonic()
    try:
        os.environ["PATH"], build_tex.EPS_TOTAL_TIMEOUT = f"{td / 'bin'}{os.pathsep}{path}", 1.5
        failed = build_tex.convert_eps(td / "src", "none")
    finally:
        os.environ["PATH"], build_tex.EPS_TOTAL_TIMEOUT = path, limit
    assert time.monotonic() - start < 5 and len(failed) == 8, (time.monotonic() - start, failed)
    assert "Ghostscript stopped" in failed["0.eps"] and all("1.5 seconds together" in failed[f"{i}.eps"] for i in range(1, 8)), failed


def test_paper_starts_no_program(td):
    """Without an OS sandbox, a paper starts no program with pdfLaTeX, XeLaTeX or LuaLaTeX: not by LaTeX, a file name, a figure or Lua."""
    marker = td / "started"
    pipe = EPS + f"(%pipe%touch {marker}_figure) (w) file closefile showpage\n"
    doc = lambda body, font="": f"\\documentclass{{article}}\n{font}\\usepackage{{graphicx}}\n\\begin{{document}}\nA river. {body}\n\\end{{document}}\n"
    fontspec = "\\usepackage{fontspec}\n"
    tries = (f"\\immediate\\write18{{touch {marker}_write}}\\IfFileExists{{|touch {marker}_pipe}}{{}}{{}}"
             f"\\openin5=\"|touch {marker}_open\" ")
    font = f"\\font\\x=\"zz;touch ../../started_font\" "       # TeX looks for a missing font with its script mktextfm, and then stops
    lua = "".join(f"\\directlua{{pcall(function() {call} end)}}" for call in (
        f"os.execute('touch {marker}_execute')", f"io.popen('touch {marker}_popen'):read('*a')", f"os.spawn{{'touch','{marker}_spawn'}}",
        f"require('ffi').cdef('int system(const char*);') require('ffi').C.system('touch {marker}_ffi')", f"os.exec{{'touch','{marker}_exec'}}"))
    started = lambda: sorted(f.name for f in td.rglob("started_*"))
    assert subprocess.run(["sh", "-c", f"touch {marker}_x"]).returncode == 0 and started() == ["started_x"], "the marker itself does not work"
    (td / "started_x").unlink()

    # a stand-in for the script with which xdvipdfmx starts Ghostscript
    (td / "bin").mkdir()
    (td / "bin/rungs").write_text(f"#!/bin/sh\ntouch {marker}_rungs\nexit 1\n")
    (td / "bin/rungs").chmod(0o755)
    env = {"PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"}

    cp, text = _build(td / "pdf", {"main.tex": doc(tries), "pdflatex.fmt": "not a format"}, env=env)
    assert text and "A river" in text and not started(), (started(), cp)
    cp, _ = _build(td / "font", {"main.tex": doc(font)}, env=env)
    assert "not loadable" in cp.stdout + cp.stderr and not started(), (started(), cp)          # the build may go on without the font, as arXiv's does

    if can_run(shutil.which("xelatex") and shutil.which("gs"), "XeLaTeX starts no program", "xelatex or ghostscript is not installed"):
        cp, _ = _build(td / "xe_font", {"main.tex": doc(font, fontspec)}, env=env)
        assert "not loadable" in cp.stdout + cp.stderr and not started(), (started(), cp)
        cp, text = _build(td / "xe", {"main.tex": doc(tries + "\\includegraphics[width=5cm]{figs/tree.eps}", fontspec), "figs/tree.eps": EPS + "showpage\n"}, env=env)
        assert text and "A river" in text and "shallow channel" in text and not started(), (started(), cp)       # our PDF of the figure
        # figures that nobody converted: the driver would hand them to Ghostscript, with the paper's name in its command line
        quoted = "x' --permit-file-all --permit-file-write=%pipe%* 'y"
        named = "{\\catcode`\\%=12 \\gdef\\name{" + quoted + "}}\\includegraphics{\\name.foo}"
        rule = "\\DeclareGraphicsRule{.foo}{eps}{.foo}{}"
        for e in (env, {}):     # with the stand-in, and with the real Ghostscript
            cp, _ = _build(td / f"xe{len(e)}", {"main.tex": doc(rule + named, fontspec), "x": "%!PS\n", "y.foo": pipe, quoted + ".foo": pipe}, env=e)
            assert not started() and cp.returncode and "xdvipdfmx stopped" in cp.stderr and "y.foo" in cp.stderr, (started(), cp)
        # XeLaTeX passes the name of the main file to a shell
        name = "m$(touch $PWD.started_main).tex"
        cp, text = _build(td / "xe_main", {name: doc("", fontspec)}, main=name)
        assert text and "A river" in text and not list(td.rglob("*started_main")), cp

    if can_run(shutil.which("lualatex"), "LuaLaTeX starts no program", "lualatex is not installed"):
        # build_tex.py never runs it without a sandbox; its command is run here as it would be inside one
        work = td / "lua"
        work.mkdir()
        (work / "main.tex").write_text(doc(tries + lua))
        subprocess.run(build_tex.tex_command("lualatex", "main.tex"), cwd=work, env=build_tex._tex_env(openin_mode="r", tmp_dir=td),
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        assert "A river" in "".join(p.get_text() for p in pymupdf.open(work / "main.pdf")) and not started(), started()


def test_xdvipdfmx_finds_no_program(td):
    """xdvipdfmx has a second, built-in way to start Ghostscript: for the calculations of a PSTricks drawing. It finds none, also in a container,
    and the report says what the drawing lost."""
    if not can_run(shutil.which("xelatex"), "PSTricks starts no Ghostscript", "xelatex is not installed"):
        return
    (td / "bin").mkdir()
    for tool in ("gs", "rungs", "mktexpk"):
        (td / "bin" / tool).write_text(f"#!/bin/sh\n: > '{td}/started_{tool}'\nexit 1\n")
        (td / "bin" / tool).chmod(0o755)
    env = {"PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    main = "\\documentclass{article}\n\\usepackage{fontspec}\n\\begin{document}\nA river.\\special{PST: 45 RotBegin} It turns.\\special{PST: RotEnd}\n\nThe first list names every boat that leaves the harbour before noon.\n\\end{document}\n"
    P = td / "p"
    (P / "raw/src").mkdir(parents=True)
    shutil.copy2(td / "bin/gs", P / "raw/src/gs")      # an empty PATH would mean the paper's own folder
    cp, text = _build(P, {"main.tex": main}, env=env)
    started = lambda: sorted(f.name for f in td.glob("started_*"))
    assert "It turns" in text and cp.returncode == 0 and not started(), (started(), cp)
    # as the container would run it: the command looks up xdvipdfmx itself, and nothing of our environment is needed
    work = td / "container"
    work.mkdir()
    (work / "main.tex").write_text(main)
    shutil.copy2(td / "bin/gs", work / "gs")
    subprocess.run(build_tex.tex_command("xelatex", "main.tex"), cwd=work, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    (td / "driver").mkdir()
    cmd, _ = build_tex.driver_command("main", td / "driver", {}, (), "docker")
    cp = subprocess.run(cmd, cwd=work, env={**os.environ, **env}, capture_output=True, text=True, errors="replace")
    assert cp.returncode == 0 and "It turns" in pymupdf.open(work / "main.pdf")[0].get_text() and not started(), (started(), cp)
    assert not any(str(shutil.which("xdvipdfmx")) in part for part in cmd), cmd

    # the build and the report say it; a paper that only loads PSTricks has nothing to say
    assert "WARNING: this paper draws with PSTricks" in _build(P, {}, env=env)[0].stdout
    shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00006", "title": "Rivers", "authors": ["Ada Brook"], "source_type": "arxiv"}))
    cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P)], capture_output=True, text=True,
                        env={**os.environ, **env, "PAPER_EXTRACT_SANDBOX": "none"})
    assert "draws with PSTricks" in (P / "out/validation_report.md").read_text(), cp
    assert not build_tex.draws_with_pstricks(b"PST: tx@Dict begin  gsave STV CP T /ps@rot 0 def grestore  end")
    assert build_tex.draws_with_pstricks(b"PST: tx@Dict begin { 28 28 } InitNC end") and build_tex.draws_with_pstricks(b"pst:  tx@Dict begin STP newpath")


def test_no_font_tool_starts(td):
    """A font without a ready file starts none of TeX's font tools, with any engine; a font that exists only as a bitmap still builds."""
    tools = ("mktexpk", "mktextfm", "mktexmf", "mktexfmt", "mktextex", "mf", "mf-nowin", "gsftopk")
    (td / "bin").mkdir()
    for tool in tools:
        (td / "bin" / tool).write_text(f"#!/bin/sh\n: > '{td}/started_{tool}'\nexit 1\n")
        (td / "bin" / tool).chmod(0o755)
    path = f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"
    papers = {"bitmap": "\\documentclass{article}\n%s\\usepackage{bbm}\n\\begin{document}\nShapes $\\mathbbm{1}_{\\mathbbm{1}}$ and {\\Large $\\mathbbm{1}$}.\\end{document}\n",
              "metrics": "\\documentclass{article}\n%s\\begin{document}\n\\font\\none=nosuchfont10 \\none Text.\n\\end{document}\n"}
    for engine in ("pdflatex", "xelatex", "lualatex"):
        if not can_run(shutil.which(engine), f"{engine} starts no font tool", f"{engine} is not installed"):
            continue
        for name, main in papers.items():
            work = td / f"{engine}_{name}"
            work.mkdir()
            (work / "main.tex").write_text(main % "")
            env = {**build_tex._tex_env(openin_mode="r" if engine == "lualatex" else "p", tmp_dir=td), "PATH": path}
            subprocess.run(build_tex.tex_command(engine, "main.tex"), cwd=work, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    started = sorted(f.name for f in td.glob("started_*"))
    assert not started, f"TeX started a font tool: {started}"
    for name, package in (("pdf", ""), ("xe", "\\usepackage{fontspec}\n")):
        if name == "xe" and not can_run(shutil.which("xelatex"), "bitmap fonts with XeLaTeX", "xelatex is not installed"):
            continue
        cp, _ = _build(td / name, {"main.tex": papers["bitmap"] % package}, env={**os.environ, "PATH": path})
        assert cp.returncode == 0 and "Shapes" in pymupdf.open(td / name / "build/main.pdf")[0].get_text(), cp.stdout + cp.stderr
    assert not list(td.glob("started_*")), list(td.glob("started_*"))


def test_no_format_from_the_paper(td):
    """TeX never loads a compiled format from the paper's folder: not one that LaTeX writes there in the first pass, nor a link to one."""
    main = ("\\documentclass{article}\n%s\\begin{document}\nA river.\n\\newwrite\\f\\immediate\\openout\\f=%s.fmt "
            "\\immediate\\write\\f{not a format}\\immediate\\closeout\\f\n\\end{document}\n")
    for engine, package in (("pdflatex", ""), ("xelatex", "\\usepackage{fontspec}\n")):
        if not can_run(shutil.which(engine), f"{engine} loads no format from the paper", f"{engine} is not installed"):
            continue
        cp, text = _build(td / engine, {"main.tex": main % (package, engine)})
        assert (td / engine / "build" / f"{engine}.fmt").exists() and cp.returncode == 0 and "A river" in text, cp.stdout + cp.stderr
        assert json.loads(cp.stdout.splitlines()[-1])["exit_codes"] == [0] * (4 if engine == "xelatex" else 3), cp.stdout
    P = td / "link"
    (P / "raw/src").mkdir(parents=True)
    (P / "raw/src/notes.txt").write_text("not a format")
    (P / "raw/src/pdflatex.fmt").symlink_to("notes.txt")
    cp, text = _build(P, {"main.tex": "\\documentclass{article}\n\\begin{document}\nA river.\n\\end{document}\n"})
    assert cp.returncode == 0 and "A river" in text and not (P / "build/pdflatex.fmt").is_symlink(), cp.stdout + cp.stderr


def test_build_leaves_the_users_tex_folder_alone(td):
    """Every engine and bibtex get a temporary folder for TeX's caches, also when the user's own is set in the environment."""
    mine = td / "mine"
    (td / "bin").mkdir()
    for tool in ("pdflatex", "xelatex", "bibtex"):
        if shutil.which(tool):
            (td / "bin" / tool).write_text(f'#!/bin/sh\necho "{tool} $TEXMFVAR $TEXMFCACHE" >> "{td}/seen"\nPATH="{os.environ["PATH"]}" exec {tool} "$@"\n')
            (td / "bin" / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}", "TEXMFVAR": str(mine), "TEXMFCACHE": str(mine)}
    doc = "\\documentclass{article}\n%s\\begin{document}\nA river \\cite{a}.\\bibliographystyle{plain}\\bibliography{r}\n\\end{document}\n"
    bib = "@article{a,title={Rivers},author={Ada Brook},journal={River J},year=2020}\n"
    for name, package in (("pdf", ""), ("xe", "\\usepackage{fontspec}\n")):
        if name == "xe" and not can_run(shutil.which("xelatex"), "XeLaTeX leaves the user's TeX folder alone", "xelatex is not installed"):
            continue
        cp, text = _build(td / name, {"main.tex": doc % package, "r.bib": bib}, env=env)
        assert cp.returncode == 0 and "Ada Brook" in text, cp.stdout + cp.stderr
    seen = [l.split() for l in (td / "seen").read_text().splitlines()]
    assert {s[0] for s in seen} >= {"pdflatex", "bibtex"} and all("pe_tex_" in s[1] and s[1] == s[2] for s in seen), seen
    assert not mine.exists()


def _with_stand_in_biber(td, script, paper):
    """build_tex.main() on `paper` with this shell script as biber, as if inside a sandbox that lets everything through. (exit code, what it printed)"""
    (td / "bin").mkdir(exist_ok=True)
    (td / "bin/biber").write_text("#!/bin/sh\n" + script)
    (td / "bin/biber").chmod(0o755)
    path, wrap, backend = os.environ["PATH"], build_tex.sb_mod.wrap_command, build_tex.sb_mod.resolve_backend
    try:
        os.environ["PATH"] = f"{td / 'bin'}{os.pathsep}{path}"
        build_tex.sb_mod.wrap_command, build_tex.sb_mod.resolve_backend = lambda cmd, **kw: (cmd, "stand-in"), lambda *a: "stand-in"
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = build_tex.main(paper, force=True)
    finally:
        os.environ["PATH"] = path
        build_tex.sb_mod.wrap_command, build_tex.sb_mod.resolve_backend = wrap, backend
    return code, said.getvalue()


BIBLATEX = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n\\addbibresource{r.bib}\n"
            "\\begin{document}\n\\tableofcontents\nA river \\cite{a}. \\printbibliography\n\\end{document}\n")


def test_tool_that_runs_too_long(td):
    """A tool that reaches the time limit ends in a log that names the limit and a clear stop, whatever it printed before, not in a crash."""
    limit, path = build_tex.TEX_TIMEOUT, os.environ["PATH"]
    (td / "bin").mkdir()
    tool = td / "bin/pdflatex"
    cases = {"out": "echo 'a line é'\n", "err": "echo 'a line é' >&2\n", "both": "echo 'a line é'\necho more >&2\n", "nothing": ""}
    try:
        os.environ["PATH"], build_tex.TEX_TIMEOUT = f"{td / 'bin'}{os.pathsep}{path}", 0.4
        for name, says in cases.items():
            P = td / name
            (P / "raw/src").mkdir(parents=True)
            (P / "raw/src/main.tex").write_text("\\documentclass{article}\n\\begin{document}\nA river.\n\\end{document}\n")
            # it leaves the start of a PDF, as pdfLaTeX does
            tool.write_text("#!/bin/sh\n" + says + "echo '%PDF-1.5' > main.pdf\nexec sleep 5\n")
            tool.chmod(0o755)
            try:
                build_tex.main(P, force=True)
                why = "it did not stop"
            except SystemExit as ex:
                why = str(ex)
            log = (P / "build/l1.log").read_text()
            assert "[TIMEOUT after 0.4s]" in log and ("a line é" in log) == bool(says) and ("more" in log) == (name == "both"), (name, log)
            assert "pdflatex was stopped after 0.4 seconds" in why and why.strip() == (P / "build/error.txt").read_text().strip(), (name, why)
    finally:
        os.environ["PATH"], build_tex.TEX_TIMEOUT = path, limit


def test_no_link_out_of_the_build_folder(td):
    """A link that a tool makes in build/ is gone after it, our own files there never follow one, and later stages read none."""
    secret, victim = td / "secret.txt", td / "victim.txt"
    secret.write_text("\\contentsline {section}{SECRETWORD}{1}{}%\n")
    victim.write_text("mine")
    P = td / "p"
    (P / "raw/src").mkdir(parents=True)
    (P / "raw/src/main.tex").write_text(BIBLATEX)
    (P / "raw/src/r.bib").write_text("@article{a,title={Rivers},author={Ada Brook},journal={River J},year=2020}\n")
    code, said = _with_stand_in_biber(td, f"ln -s '{secret}' main.bbl\nln -s '{secret}' extra.toc\nln '{secret}' hard.lof\n"
                                          f"for f in b.log l2.log l3.log paper_extract.json error.txt; do rm -f $f; ln -s '{victim}' $f; done\n", P)
    left = [f.name for f in (P / "build").rglob("*") if f.is_symlink() or f.is_file() and f.stat().st_nlink > 1]
    assert code == 0 and not left and victim.read_text() == "mine" and "SECRETWORD" in secret.read_text(), (left, victim.read_text(), said)

    # a build/ with links in it, whoever made them
    prepare = lambda: subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(P)], capture_output=True, text=True)
    for ext in ("bbl", "toc", "lof", "lot", "brf"):
        (P / f"build/main.{ext}").unlink(missing_ok=True)
        (P / f"build/main.{ext}").symlink_to(secret)
    cp = prepare()
    assert cp.returncode == 0 and "SECRETWORD" not in (P / "work/body.tex").read_text() + cp.stdout + cp.stderr, cp
    aux = (P / "build/main.aux").read_text()
    (P / "build/main.aux").write_text(f"{aux}\n\\@input{{{secret}}}\n\\@input{{../../secret.txt}}\n")
    assert prepare().returncode == 0
    (P / "build/main.aux").unlink()
    secret.write_text(aux)
    (P / "build/main.aux").symlink_to(secret)
    cp = prepare()
    assert cp.returncode and "a link out of build/" in cp.stderr, cp

    # the same with hard links, whose path is inside build/
    (P / "build/main.aux").unlink()
    (P / "build/main.aux").write_text(aux)
    secret.write_text("\\contentsline {section}{SECRETWORD}{1}{}%\n")
    for ext in ("bbl", "toc", "lof", "lot", "brf"):
        (P / f"build/main.{ext}").unlink()
        os.link(secret, P / f"build/main.{ext}")
    cp = prepare()
    assert cp.returncode == 0 and "SECRETWORD" not in (P / "work/body.tex").read_text() + (P / "work/manifest.json").read_text() + cp.stdout + cp.stderr, cp
    (P / "build/main.aux").unlink()
    os.link(victim, P / "build/main.aux")
    assert "a file with a second name" in prepare().stderr


def test_ocr_reads_only_images(td):
    """A figure file that is no image never reaches Tesseract, which would read it as a list of image files elsewhere. The report names the file."""
    import meaning
    if not can_run(meaning._tesseract(), "OCR reads only images", "tesseract is not installed"):
        return
    page = pymupdf.open().new_page(width=400, height=100)
    page.insert_text((20, 60), "Riverbank gravel", fontsize=36)
    page.get_pixmap(dpi=150).save(td / "secret.png")
    page.get_pixmap(dpi=150, colorspace=pymupdf.csCMYK).save(td / "cmyk.jpg")
    before = len(meaning.WARNINGS)
    for f in td.glob("*.[jp][pn]g"):
        assert {"riverbank", "gravel"} <= set(meaning._ocr_scan(f)["words"]), f
    assert len(meaning.WARNINGS) == before
    (td / "fig1.png").write_text(f"{td / 'secret.png'}\n")
    exe = meaning._tesseract()
    cp = subprocess.run([exe, str(td / "fig1.png"), "stdout", "--psm", "11"], capture_output=True, text=True)
    assert "gravel" in cp.stdout, "Tesseract no longer follows such a list, so this test proves nothing"
    assert meaning._ocr_scan(td / "fig1.png") is None and meaning._ocr_scan(td / "fig1.png", td / "cache") is None
    said = meaning.WARNINGS[before:]
    del meaning.WARNINGS[before:]
    assert len(said) == 2 and all("fig1.png` is not an image" in w for w in said), said


def test_our_pdf_is_a_link(td):
    """A link in the place of the PDF that we built, a hard link too, proves no page."""
    P, main = td / "p", "\\documentclass{article}\n\\begin{document}\n\\section{Rivers}\\label{here}\nA river carries sand.\n\\end{document}\n"
    _label_pages(P, main)
    shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
    shutil.copy(P / "build/main.pdf", td / "elsewhere.pdf")
    assert _label_pages(P, main)[0] == {"here": "1"}
    for link in (lambda: (P / "build/main.pdf").symlink_to(td / "elsewhere.pdf"), lambda: os.link(td / "elsewhere.pdf", P / "build/main.pdf")):
        (P / "build/main.pdf").unlink()
        link()
        cp = subprocess.run([PY, "-B", str(HARNESS / "prepare_tex.py"), str(P)], capture_output=True, text=True)
        pages = {k: v["page"] for k, v in json.loads((P / "work/manifest.json").read_text())["labels"].items()}
        assert cp.returncode == 0 and pages == {"here": None} and "None was guessed: here" in cp.stdout, (pages, cp)


def test_command_names_from_a_linked_bbl_file(td):
    """validate.py takes the paper's command names from a .bbl file in build/, but not from one that is a hard link to another file."""
    P = clone("2611.34624", td)
    (P / "build").mkdir(exist_ok=True)
    (P / "out/paper.md").write_text((P / "out/paper.md").read_text() + "\nThe zyxcommand stands here.\n")
    (td / "other.bbl").write_text("\\zyxcommand{}\n")
    named = lambda: "`zyxcommand` in" in validate(P)[2]
    shutil.copy(td / "other.bbl", P / "build/extra.bbl")
    assert named()
    (P / "build/extra.bbl").unlink()
    os.link(td / "other.bbl", P / "build/extra.bbl")
    assert not named()


def test_agents_see_only_the_names_they_need(td):
    """A stand-in agent writes down the names in its environment, as `decompose`, `--audit`, a chart reader and the two readers of ours start it: no secret of
    the shell and no other agent's key is among them, and what it needs and what the user lists is."""
    import sandbox
    secrets = {"OPENROUTER_API_KEY": "made-up", "MADE_UP_SECRET": "made-up", "GH_TOKEN": "made-up", "AWS_SECRET_ACCESS_KEY": "made-up"}
    keys = {"ANTHROPIC_API_KEY": "made-up", "CODEX_API_KEY": "made-up", "FACTORY_API_KEY": "made-up"}
    (td / "bin").mkdir()
    for name in ("claude", "codex", "droid", "own-agent"):
        (td / f"bin/{name}").write_text(f"#!{PY}\nimport os, pathlib, sys\n"
                                        f"with open({str(td)!r} + '/seen_{name}', 'a') as f: f.write(' '.join(sorted(os.environ)) + '\\n')\n"
                                        "if 'agent' in os.listdir('.') and not sys.stdin.isatty(): pathlib.Path('agent/note').write_text('x')\n"
                                        "print('{\"series\": []}')\n")
        (td / f"bin/{name}").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not re.match(r"PAPER_EXTRACT_(?:AGENT|READER|DOCKER)", k)}
    env |= {**secrets, **keys, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}", "LC_TIME": "C", "HTTPS_PROXY": "http://127.0.0.1:9", "SSL_CERT_FILE": "/x.pem",
            "LISTED_BY_USER": "yes", "PAPER_EXTRACT_AGENT_ENV": "LISTED_BY_USER, NOT_SET", "PAPER_EXTRACT_SANDBOX": "none"}
    P = td / "paper"
    (P / "agent").mkdir(parents=True), (P / "work").mkdir()
    (P / "work/prompt.md").write_text("Write the notes.")
    script = "import sys, pathlib; sys.path.insert(0, sys.argv[1]); import cli\nP = pathlib.Path(sys.argv[2])\n"
    for start in ("agent='claude'", "agent='codex'", "agent='droid'", "agent_cmd='own-agent {prompt_file}'"):          # what both decompose and --audit call
        cp = subprocess.run([PY, "-c", script + f"cli._run_agent_worker(P, P / 'work/prompt.md', {start}, quiet=True)", str(HARNESS), str(P)], capture_output=True, text=True, env=env)
        assert cp.returncode == 0, cp.stderr
    D = P / "work/reading/fig1"
    D.mkdir(parents=True)
    reader = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import crop_read as c\nD = pathlib.Path(sys.argv[2])\n"
              "for n, cmd in enumerate((['own-agent'], [sys.executable, sys.argv[1] + '/claude_reader.py'], [sys.executable, sys.argv[1] + '/codex_reader.py']), 1): c.run_reader(D, 1, n, 'Read it.', cmd, True)")
    cp = subprocess.run([PY, "-c", reader, str(HARNESS), str(D)], capture_output=True, text=True, env=env)
    assert cp.returncode == 0, cp.stderr
    wanted = {"claude": "ANTHROPIC_API_KEY", "codex": "CODEX_API_KEY", "droid": "FACTORY_API_KEY", "own-agent": None}
    for name, times in (("claude", 2), ("codex", 2), ("droid", 1), ("own-agent", 2)):
        runs = (td / f"seen_{name}").read_text().splitlines()
        assert len(runs) == times, (name, runs)
        for seen in map(set, map(str.split, runs)):
            more = {n for n in seen if n not in (*sandbox._BASE_NAMES, *sandbox._SIGN_IN_NAMES.get(name, ()), "LISTED_BY_USER") and not n.startswith(sandbox._BASE_PREFIXES)}
            # macOS adds this one to every program that starts: a number for the user and one for the language
            assert more <= ({"__CF_USER_TEXT_ENCODING"} if sys.platform == "darwin" else set()), (name, sorted(more))
            assert not seen & set(secrets) and seen & set(keys) == {wanted[name]} - {None}, (name, sorted(seen))
            assert {"PATH", "LC_TIME", "HTTPS_PROXY", "SSL_CERT_FILE", "LISTED_BY_USER", "PAPER_EXTRACT_SANDBOX"} <= seen, (name, sorted(seen))


def test_prompts_name_no_folder_of_the_user(td):
    """The prompts for `decompose`, `--audit` and the chart readers name files relative to the folder where the agent starts. Only our README has a full path,
    because it is outside. The answer of a model to an old prompt with full paths is still used."""
    P = td / "home/ada.brook/papers/2401.00001"
    for d in ("agent/figures", "work/charts", "work/reading/fig1", "out/figures", "out/tables"):
        (P / d).mkdir(parents=True)
    man = {"route": "tex", "figures": [{"id": "fig1", "number": "1", "caption": "Flow of a river."}], "tables": [{"id": "table01"}], "equations": [{"id": "eq1", "number": "1"}]}
    (P / "work/manifest.json").write_text(json.dumps(man))
    (P / "out/validation_report.md").write_text(f"# Validation report\n\n**Verdict: FAIL** (failures: unaccounted text)\n\n**Warnings**\n\n- see {P}/work/log.txt in {P}.\n")
    for f in ("out/paper.md", "out/index.json", "out/equations.json", "out/tables/table01.csv", "agent/figures/fig2.md", "agent/overview.md", "work/charts/fig1_raster.json"):
        (P / f).write_text("{}")
    wl = cli_mod.build_worklist(P)
    texts = [cli_mod._write_decompose_prompt(P, wl, 1).read_text()] + [cli_mod._write_audit_prompt(P, focus, wl).read_text() for focus in cli_mod.AUDIT_FOCUSES]
    readme = str(HARNESS / "README.md")
    for text in texts:
        assert "ada.brook" not in text.replace(readme, "") and "`out/" in text and "Write ONLY inside `agent/`" in text, text
    assert "see work/log.txt in ." in texts[0] and "`out/paper.md`" in texts[0], texts[0]
    # chart readers
    import crop_read
    import sandbox
    D = P / "work/reading/fig1"
    images = "Image 1, the whole figure (for the legend and context): {}figure.png\nImage 2, one panel of it: {}panel2.png"
    form = dict(number="1", caption="Flow, as in /data/x.txt.", target="this chart")
    prompt = crop_read.PROMPT.format(images=images.format("", ""), **form)
    assert "{D" not in "".join(inspect.getsource(crop_read.packets).split()) and "folder where you start" in prompt
    assert sandbox.images_in(prompt) == ["figure.png", "panel2.png"] and sandbox.images_in("Read /tmp/a.png") == ["/tmp/a.png"]
    before = crop_read.PROMPT.replace(", in the folder where you start;", ";").format(images=images.format(f"{D}/", f"{D}/"), **form)
    elsewhere = re.sub(r"/\S*?/work/reading/", "<paper>/work/reading/", before)
    for old in (before, elsewhere):          # what the key was made of until December 2026
        key = hashlib.sha256((old + "reader --fast" + "1").encode()).hexdigest()[:16]
        assert crop_read._key_matches(key, prompt, ["reader", "--fast"], 1, D), old
        assert not crop_read._key_matches(key, prompt.replace("Flow", "Depth"), ["reader", "--fast"], 1, D)
    # the comparison takes the saved answer to the old prompt, and leaves out one to another prompt
    (P / "work/charts/fig1_raster.json").write_text(json.dumps({"figure": "fig1", "panels": [{"panel": 1, "plot_box_px": [0, 0, 9, 9], "series": [], "x_axis": None, "y_axis": None}]}))
    (D / "panel1.prompt.txt").write_text(prompt)
    for n, asked in ((1, elsewhere), (2, elsewhere.replace("Flow", "Depth"))):
        key = hashlib.sha256((asked + "reader --fast" + str(n)).encode()).hexdigest()[:16]
        (D / f"panel1.run{n}.meta.json").write_text(json.dumps({"key": key, "command": ["reader", "--fast"], "exit": 0, "stderr": ""}))
        (D / f"panel1.run{n}.txt").write_text(json.dumps({"x_axis": {"ticks": [0, 9]}, "y_axis": {"ticks": [0, 9]}, "series": [{"name": "flow", "points": [[1, n]]}]}))
    out = crop_read.compare(P, "fig1")
    assert len(out["problems"]) == 1 and out["problems"][0].startswith("panel1.run2.txt: answer to an older prompt"), out
    (D / "panel1.prompt.txt").write_text(before.replace(str(D), "/elsewhere/paper/work/reading/fig1"))          # a prompt file that is as old as the answer
    assert len(crop_read.compare(P, "fig1")["problems"]) == 1


def test_requests_name_the_project(td):
    """Check for the project URL and the absence of an email address in the User-Agent."""
    import fetch
    asked = []
    opener = fetch.urllib.request.Request
    try:
        fetch.urllib.request.Request = lambda url, headers=None, **k: asked.append(headers) or opener(url, headers=headers, **k)
        with contextlib.suppress(Exception):
            fetch.get("http://127.0.0.1:9/paper.pdf")
        with contextlib.suppress(Exception):
            fetch.get("https://192.0.2.1/paper.pdf")
    finally:
        fetch.urllib.request.Request = opener
    for headers in [fetch.UA, *asked]:
        said = headers["User-Agent"]
        assert "https://github.com/JustinPerea/paper-extract" in said and "@" not in said and "mailto" not in said, said


def test_container_ends_at_the_time_limit(td):
    """At the time limit of a tool its container is stopped too: Python ends only the `docker` program. With a stand-in for docker, and with a real container
    when this computer has one."""
    (td / "bin").mkdir()
    (td / "bin/docker").write_text(f'#!/bin/sh\necho "$@" >> {td}/calls\n[ "$1" = run ] && exec sleep 30\nexit 0\n')
    (td / "bin/docker").chmod(0o755)
    (td / "src").mkdir()
    (td / "src/tree.eps").write_text(EPS + "showpage\n")
    limit, path = build_tex.EPS_TIMEOUT, os.environ["PATH"]
    try:
        os.environ["PATH"], build_tex.EPS_TIMEOUT = f"{td / 'bin'}{os.pathsep}{path}", 1
        if can_run(shutil.which("gs"), "time limit of a container", "ghostscript is not installed"):
            failed = build_tex.convert_eps(td / "src", "docker")
            calls = (td / "calls").read_text().splitlines()
            name = re.search(r"--name (\S+)", calls[0])
            assert "took over 1 seconds" in failed["tree.eps"] and name and calls[1:] == [f"rm -f {name[1]}"], (failed, calls)
    finally:
        os.environ["PATH"], build_tex.EPS_TIMEOUT = path, limit
    image = os.environ.get("PAPER_EXTRACT_DOCKER_IMAGE", "paper-extract:latest")
    there = shutil.which("docker") and subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0
    if can_run(there, "time limit of a real container", f"docker does not run here or has no image {image}"):
        cmd, _ = build_tex.sb_mod.wrap_command(["sleep", "120"], mode="tex", requested="docker", build_dir=td, tmp_dir=td, env={})
        listed = lambda: subprocess.run(["docker", "ps", "-aq", "--filter", f"name={cmd[cmd.index('--name') + 1]}"], capture_output=True, text=True).stdout.strip()
        seen = []
        threading.Timer(4, lambda: seen.append(listed())).start()
        try:
            build_tex.sb_mod.run(cmd, capture_output=True, timeout=6)
            raise AssertionError("the time limit was not reached")
        except subprocess.TimeoutExpired:
            assert seen and seen[0] and not listed(), (seen, listed())


def test_docker_command(td):
    """In a container the command itself starts, not the image's own program, as the user who runs this, with the TeX settings and no other variable."""
    sb = build_tex.sb_mod
    which, key = shutil.which, os.environ.get("OPENROUTER_API_KEY")
    try:
        sb.shutil.which = lambda name, *a, **k: "/usr/bin/docker" if name == "docker" else which(name, *a, **k)
        os.environ["OPENROUTER_API_KEY"] = "[BOX.TEST]"
        env = {**build_tex._tex_env(openin_mode="p", tmp_dir=td), "OPENROUTER_API_KEY": "[BOX.TEST]"}
        tex, backend = sb.wrap_command(["pdflatex", "main.tex"], mode="tex", requested="docker", build_dir=td, tmp_dir=td, allow_network=False, env=env)
        reader, _ = sb.wrap_command(["claude"], mode="reader", requested="docker", packet_dir=td, tmp_dir=td, env=env)
    finally:
        sb.shutil.which = which
        os.environ.pop("OPENROUTER_API_KEY") if key is None else os.environ.update(OPENROUTER_API_KEY=key)
    image = os.environ.get("PAPER_EXTRACT_DOCKER_IMAGE", "paper-extract:latest")
    options, command = tex[:tex.index(image)], tex[tex.index(image) + 1:]
    assert backend == "docker" and command == ["pdflatex", "main.tex"] and "--network=none" in options
    given = dict(options[i + 1].split("=", 1) for i, part in enumerate(options) if part == "-e")
    host = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TEXMFHOME", "TEXMFCONFIG", "OPENROUTER_API_KEY")
    assert given == {**{k: v for k, v in env.items() if k not in host}, "HOME": "/tmp"}, given
    assert given["openin_any"] == given["openout_any"] == "p" and given["shell_escape"] == "f" and given["MKTEXPK"] == "0" and "SYSVAR" in given["TEXFORMATS"]
    assert options[options.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    for made in (tex, reader):
        assert made[made.index("--entrypoint") + 1] == "" and made.index("--entrypoint") < made.index(image) and not [part for part in made if "[BOX.TEST]" in part], made          # Use the full marker to avoid matches in temporary paths.


def test_link_in_a_closed_folder(td):
    """A folder without permissions hides no link: it is opened first. Pipes and other special files go too."""
    build = td / "build"
    (build / "open/closed/deep").mkdir(parents=True)
    secret = td / "secret.txt"
    secret.write_text("secret")
    (build / "open/closed/deep/out.toc").symlink_to(secret)
    (build / "open/closed/kept.toc").symlink_to(build / "main.aux")
    (build / "main.aux").write_text("aux")
    os.link(secret, build / "open/closed/hard.toc")
    os.mkfifo(build / "open/pipe.tex")
    for folder in ("open/closed/deep", "open/closed", "open"):
        (build / folder).chmod(0)
    if os.geteuid() == 0:        # root may read every folder, so do it as another user
        td.chmod(0o755)
        for p in (build, *build.rglob("*")):
            os.chown(p, 65534, 65534, follow_symlinks=False)
        os.seteuid(65534)
    try:
        build_tex.drop_outside_links(build)
        left = sorted(str(p.relative_to(build)) for p in build.rglob("*") if not p.is_dir())
    finally:
        os.seteuid(os.getuid())
    assert left == ["main.aux", "open/closed/kept.toc"] and secret.read_text() == "secret", left


def test_style_file_that_is_a_link(td):
    """prepare_tex.py takes no macro from a .sty file that is a link out of the paper."""
    (td / "outside.sty").write_text("\\newcommand{\\river}{SECRETWORD}\n")
    P = td / "p"
    (P / "raw/src").mkdir(parents=True)
    (P / "raw/src/mine.sty").symlink_to(td / "outside.sty")
    (P / "raw/src/plain.sty").write_text("\\newcommand{\\lake}{A lake}\n")
    _prepared(P, "\\documentclass{article}\n\\begin{document}\nHere is \\river{} and \\lake{}.\n\\end{document}\n", {})
    body = (P / "work/body.tex").read_text()
    assert "SECRETWORD" not in body and "A lake" in body, body


def test_xdv_file_of_the_paper(td):
    """xdvipdfmx runs only after XeLaTeX and only on XeLaTeX's own output, never on an .xdv file that came with the paper or that LaTeX wrote."""
    (td / "bin").mkdir()
    (td / "bin/xdvipdfmx").write_text(f"#!/bin/sh\ntouch '{td}/started'\nexit 1\n")
    (td / "bin/xdvipdfmx").chmod(0o755)
    env = {**os.environ, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    doc = "\\documentclass{article}\n\\begin{document}\nA river.%s\n\\end{document}\n"
    writes = "\\newwrite\\f\\immediate\\openout\\f=main.xdv \\immediate\\write\\f{x}\\immediate\\closeout\\f"
    for name, files in (("shipped", {"main.tex": doc % "", "main.xdv": "x"}), ("written", {"main.tex": doc % writes})):
        cp, text = _build(td / name, files, env=env)
        assert cp.returncode == 0 and "A river" in text and not (td / "started").exists(), (name, cp)
    assert not (td / "shipped/build/main.xdv").exists()


def test_compressed_figure_names_with_quotes(td):
    """A compressed EPS or PostScript figure with a quote in its name is refused as an uncompressed one is."""
    for name in ("a'b.eps.gz", "a'b.EPS.GZ", 'a"b.ps.gz', "a'b.eps"):
        (td / name).write_text("x")
        assert build_tex.unsafe_figure_names(td) == [name], (name, build_tex.unsafe_figure_names(td))
        (td / name).unlink()
    (td / "a'b.tar.gz").write_text("x")
    (td / "plain.eps.gz").write_text("x")
    assert build_tex.unsafe_figure_names(td) == []


def test_page_count_of_a_folder_that_starts_with_a_dash(td):
    """pdfinfo gets the path of a paper after "--", because some versions read "-v/raw/paper.pdf" as an option. The stand-in is such a version."""
    (td / "bin").mkdir()
    (td / "bin/pdfinfo").write_text('#!/bin/sh\n[ "$1" = -- ] || { echo "unknown option $1" >&2; exit 99; }\n[ -f "$2" ] && echo "Pages:           1"\n')
    (td / "bin/pdfinfo").chmod(0o755)
    env = {**os.environ, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    (td / "-v/raw").mkdir(parents=True)
    _pdf(td / "-v/raw/paper.pdf", "A river")
    code = ("import pathlib, sys\nsys.path.insert(0, sys.argv[1])\nimport views\n"
            "print(views.auto_header(pathlib.Path('-v'), {'id': '2401.00001', 'title': 'T', 'authors': ['A B']}, {}))")
    cp = subprocess.run([PY, "-B", "-c", code, str(HARNESS)], cwd=td, capture_output=True, text=True, env=env)
    assert "1 PDF pages" in cp.stdout, cp


def test_pages_with_little_text_start_no_ocrmypdf(td):
    """A PDF without a real text layer that the OCR step let pass is read by our own OCR. ocrmypdf, which starts Ghostscript, never runs."""
    if not can_run(shutil.which("tesseract"), "OCR of a PDF with little text", "tesseract is not installed"):
        return
    (td / "bin").mkdir()
    (td / "bin/ocrmypdf").write_text(f"#!/bin/sh\ntouch '{td}/started'\nexit 1\n")
    (td / "bin/ocrmypdf").chmod(0o755)
    P = td / "p"
    (P / "raw").mkdir(parents=True)
    page = pymupdf.open().new_page()
    for i in range(8):
        page.insert_text((72, 90 + 24 * i), "The river carries sand and gravel to the sea", fontsize=16)
    image = page.get_pixmap(dpi=200, clip=pymupdf.Rect(60, 60, 460, 290))      # words in a picture that covers a third of the page
    doc = pymupdf.open()
    doc.new_page().insert_image(pymupdf.Rect(60, 60, 460, 290), pixmap=image)
    doc.save(str(P / "raw/paper.pdf"))
    (P / "raw/metadata.json").write_text(json.dumps({"id": "paper", "title": "Rivers", "authors": [], "source_type": "local_pdf", "source_file": "p.pdf"}))
    env = {**os.environ, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}", "PAPER_EXTRACT_OCRMYPDF": str(td / "bin/ocrmypdf")}
    for stage in ("ocr_pdf.py", "assemble_pdf.py"):
        cp = subprocess.run([PY, "-B", str(HARNESS / stage), str(P)], capture_output=True, text=True, env=env)
        assert cp.returncode == 0 and not (td / "started").exists(), (stage, cp)
        assert stage != "ocr_pdf.py" or "skipped" in cp.stdout, cp      # that step alone does not see a scan here
    assert "sand and gravel" in (P / "out/paper.md").read_text(), (P / "out/paper.md").read_text()
    assert "OCR" in json.loads((P / "work/manifest.json").read_text())["ocr"]


def test_biber_that_does_not_start(td):
    """A biber that is installed but does not start is told apart from one that fails on the paper: by the build, by doctor and by the tests."""
    P = td / "p"
    (P / "raw/src").mkdir(parents=True)
    (P / "raw/src/main.tex").write_text(BIBLATEX)
    (P / "raw/src/r.bib").write_text("@article{a,title={Rivers},author={Ada Brook},journal={River J},year=2020}\n")
    code, said = _with_stand_in_biber(td, "echo 'lipo: cannot unpack' >&2\nexit 1\n", P)
    assert code == 0 and "biber was not run: it is installed but does not start (exit 1: lipo: cannot unpack)" in said, said
    env = {**os.environ, "PATH": f"{td / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    cp = subprocess.run([PY, "-B", str(HARNESS / "cli.py"), "doctor", "--json"], capture_output=True, text=True, env=env)
    found = next(c for c in json.loads(cp.stdout)["checks"] if c["name"] == "biber")
    assert found["status"] == "warn" and "does not start: lipo: cannot unpack" in found["detail"], found
    code = ("import pathlib, sys, needs, test_source_checks as t\nt.test_biber_needs_a_sandbox(pathlib.Path(sys.argv[1]))\nprint(needs.summary())")
    cp = subprocess.run([PY, "-B", "-c", code, str(td)], cwd=HARNESS / "tests", capture_output=True, text=True, env=env)
    assert cp.returncode == 0 and "1 SKIPPED" in cp.stdout and "installed but does not start" in cp.stdout, cp

    code, said = _with_stand_in_biber(td, '[ "$1" = --version ] && exit 0\nexit 2\n', P)
    assert code == 0 and "biber failed (exit 2" in said, said


def test_biber_needs_a_sandbox(td):
    """Biber runs Perl code from a paper's LaTeX or biber.conf, so without an OS sandbox it is not started; the paper's own .bbl is used."""
    replace = "@{[system(q(touch started_NAME))]}"
    conf = ('<?xml version="1.0"?>\n<config><sourcemap><maps datatype="bibtex" level="user"><map><map_step map_field_source="title" '
            f'map_match="R" map_replace="{replace.replace("NAME", "conf")}"/></map></maps></sourcemap></config>\n')
    main = ("\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n{\\catcode`\\_=12 \\gdef\\perl{" + replace.replace("NAME", "latex") + "}}\n"
            "\\DeclareSourcemap{\\maps[datatype=bibtex]{\\map{\\step[fieldsource=journal,match=\\regexp{R},replace=\\perl]}}}\n"
            "\\addbibresource{r.bib}\n\\begin{document}\nA river \\cite{a}. \\printbibliography\n\\end{document}\n")
    files = {"main.tex": main, "biber.conf": conf, "r.bib": "@article{a,title={Rivers},author={Ada Brook},journal={River J},year=2020}\n"}
    if not can_run(shutil.which("biber"), "biber is not started without a sandbox", "biber is not installed"):
        return
    cp = subprocess.run(["biber", "--version"], capture_output=True, text=True, errors="replace")
    broken = build_tex.why_it_does_not_start(cp.returncode, cp.stdout + cp.stderr)
    if not can_run(not broken, "biber is not started without a sandbox", f"biber: {broken}"):
        return
    cp, text = _build(td / "none", files)
    assert "A river" in text and not list(td.rglob("started_*")), (list(td.rglob("started_*")), cp)
    assert "needs an OS sandbox" in cp.stdout and "bibliography is missing" in cp.stdout, cp.stdout

    bbl = subprocess.run(["biber", "--noconf", "main"], cwd=td / "none/build", capture_output=True)      # outside the test: does the paper work?
    ran = sorted(f.name for f in td.rglob("started_*"))
    assert "started_latex" in ran, f"this test paper runs no Perl code, so it proves nothing: {bbl.stdout[-800:]}"
    for f in td.rglob("started_*"):
        f.unlink()
    shipped = (td / "none/build/main.bbl").read_text()
    cp, text = _build(td / "bbl", {**files, "main.bbl": shipped})
    assert "Ada Brook" in text and "using shipped .bbl" in cp.stdout and not list(td.rglob("started_*")), (text, cp)

    # a biber that fails deletes the .bbl file
    code, said = _with_stand_in_biber(td, "[ \"$1\" = --version ] && exit 0\nrm -f main.bbl\nexit 2\n", td / "bbl")
    assert code == 0 and "biber failed (exit 2" in said and "Ada Brook" in "".join(p.get_text() for p in pymupdf.open(td / "bbl/build/main.pdf")), said


def test_figure_names_with_quotes(td):
    """A figure file whose name holds a quote or a control character stops the build, and the report says which one."""
    P = td / "2401.00003"
    lines = [f"We measured the flow of the {name} in spring and again in autumn, and both times the gauge at the bridge agreed with the weir."
             for name in ("Alder", "Birch", "Cedar", "Dogwood", "Elder")]
    main = "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n" + "\n\n".join(lines) + "\n\\end{document}\n"
    for name in ("a'b.eps", 'a"b.PDF', "a`b.png", "a\nb.jpg", "it's/plot.pdf"):
        cp, text = _build(td / "q", {"main.tex": main, name: "x"})
        assert text is None and "quotes or control characters (1)" in cp.stderr and repr(name) in cp.stderr, (name, cp)
        (td / "q/raw/src" / name).unlink()
    cp, text = _build(td / "q", {"main.tex": main, "Bob's notes.txt": "x", "plot (1)_é.pdf": "x"})
    assert text and "Alder" in text, cp

    (P / "raw").mkdir(parents=True)
    shutil.copy(td / "q/build/main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00003v1", "title": "Rivers", "authors": ["Ada Brook"], "abstract": "",
                                                     "published": "2024-01-02T00:00:00Z", "updated": "2024-01-02T00:00:00Z"}))
    (P / "raw/src").mkdir()
    (P / "raw/src/main.tex").write_text(main)
    (P / "raw/src/a'b.eps").write_text(EPS)
    with contextlib.redirect_stdout(io.StringIO()):
        res = cli_mod.run_pipeline(str(P), route="auto", ocr="off", quiet=False)
    report = (P / "out/validation_report.md").read_text()
    assert res["fallback_from_tex"] and "quotes or control characters" in report and "a'b.eps" in report, report[:2000]



def test_chart_file_without_figure(td):
    """After a fallback to the PDF, chart files of a figure that this conversion does not have give a report that says so and fails."""
    P = td / "2401.00002"
    src = P / "raw/src"
    src.mkdir(parents=True)
    lines = [f"We measured the flow of the {name} in spring and again in autumn, and both times the gauge at the bridge agreed with the weir."
             for name in ("Alder", "Birch", "Cedar", "Dogwood", "Elder")]
    (src / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n" + "\n\n".join(lines) + "\n\\end{document}\n")
    cp = subprocess.run(["pdflatex", "-interaction=nonstopmode", f"-output-directory={td}", "main.tex"], cwd=src, capture_output=True, text=True)
    assert cp.returncode == 0, cp.stdout[-2000:]
    shutil.copy(td / "main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00002v1", "title": "Rivers", "authors": ["Ada Brook"], "abstract": "",
                                                     "published": "2024-01-02T00:00:00Z", "updated": "2024-01-02T00:00:00Z"}))
    (src / "main.tex").write_text("\\documentclass{article}\n\\usepackage{not-a-package}\n\\begin{document}\nx\n\\end{document}\n")
    (P / "work/charts").mkdir(parents=True)
    (P / "work/charts/figB3_raster.json").write_text(json.dumps({"figure": "figB3", "panels": [], "unread_regions": []}))
    with contextlib.redirect_stdout(io.StringIO()):
        res = cli_mod.run_pipeline(str(P), route="auto", ocr="off", quiet=True)
    report = (P / "out/validation_report.md").read_text()
    assert res["fallback_from_tex"] and res["verdict"] == "FAIL" and "chart files without a figure" in res["failures"], (res, report[:3000])
    line = next(l for l in report.splitlines() if "figB3_raster.json" in l)
    assert "figB3" in line and "fell back automatically" in report, line
    cp = subprocess.run([PY, "-B", str(HARNESS / "crop_read.py"), "--paper", str(P)], capture_output=True, text=True)
    assert cp.returncode == 0 and "figB3" in cp.stdout and "StopIteration" not in cp.stderr, cp
    assert not (P / "work/charts/figB3_reading.json").exists(), "a reading was written for a figure that is not there"
    (P / "work/charts/figB3_raster.json").unlink()
    assert "chart files without a figure" not in validate(P)[1]


def _chart_rows(P, fid):
    return list(csv.DictReader(io.StringIO((P / f"out/charts/{fid}.csv").read_text())))


def test_chart_values_are_published(td):
    """The values measured in a chart are in out/charts/ after a conversion on either route, one CSV and one JSON per figure; a figure that
    is gone leaves none, and a changed file fails the run."""
    synth = (HARNESS / "tests/chart_panels/synth.pdf").read_bytes()
    text = "\n\n".join(f"We measured the flow of the {n} in spring and again in autumn, and both times the gauge agreed with the weir."
                       for n in ("Alder", "Birch", "Cedar", "Dogwood", "Elder"))
    figure = ("\\begin{figure}\\centering\\includegraphics[width=.45\\textwidth]{left}\n\n\\includegraphics[width=.45\\textwidth]{right}"
              "\\caption{Flow of five rivers.}\\end{figure}\n")
    main = "\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n%s" + text + "\n\\end{document}\n"
    P = td / "2401.00004"
    (P / "raw/src").mkdir(parents=True)
    for name in ("left", "right"):
        (P / f"raw/src/{name}.pdf").write_bytes(synth)
    (P / "raw/src/main.tex").write_text(main % figure)
    cp = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-output-directory", str(td), "main.tex"], cwd=P / "raw/src", capture_output=True)
    assert cp.returncode == 0, cp.stdout[-2000:]
    shutil.copy(td / "main.pdf", P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00004v1", "title": "Rivers", "authors": ["Ada Brook"], "abstract": "",
                                                     "published": "2024-01-02T00:00:00Z", "updated": "2024-01-02T00:00:00Z"}))
    shutil.copytree(P, td / "pdf_route")
    for paper, route, files in ((P, "tex", ("left.json", "right.json")), (td / "pdf_route", "pdf", ("fig1.json",))):
        with contextlib.redirect_stdout(io.StringIO()):
            res = cli_mod.run_pipeline(str(paper), route=route, ocr="off", quiet=True)
        report = (paper / "out/validation_report.md").read_text()
        assert res["route"] == route and res["verdict"] == "PASS", (route, res, report[:3000])
        assert sorted(f.name for f in (paper / "out/charts").iterdir()) == ["fig1.csv", "fig1.json"], route
        assert "- Figure 1: `charts/fig1.csv`" in report, report
        assert "charts/fig1.csv" in next(o for o in json.loads((paper / "out/index.json").read_text())["objects"] if o["kind"] == "figure")["sidecars"]
        # the line under the caption names the CSV, in both views and in the figure's part, and nothing else in the text changes
        full, kept = (paper / "out/paper.md").read_text(), json.loads((paper / "work/views.json").read_text())
        line = next(l for l in full.splitlines() if "`figures/fig1.png`" in l)
        assert "Measured values: `charts/fig1.csv`. The transcription below" in line and full.count("charts/fig1.csv") == 1, line
        plain = Views(paper / "out", {}, {})
        plain.parts = {k: tuple(v) for k, v in kept["parts"].items()}
        assert full.replace(" Measured values: `charts/fig1.csv`.", "") == plain.expand(plain.with_note(kept["doc"])), route
        assert "charts/fig1.csv" in (paper / "out/paper.slim.md").read_text()
        # every mark of work/charts/ is there with the same number, and every row says how it was obtained and from which panel
        want = []
        for name in files:
            for p in json.loads((paper / "work/charts" / name).read_text())["panels"]:
                want += [(m["x"], m["y"]) for m in p["markers"]] + [(None, b["value"]) for b in p["bars"]]
                if p["x_axis"]:       # a line or a dot without a scale on x is left out
                    want += [tuple(q) for l in p["lines"] for q in l["points"]] + [tuple(q) for q in p.get("point_cloud", {}).get("points", [])]
        rows, num = _chart_rows(paper, "fig1"), lambda v: float(v) if v else None
        assert len(want) > 100 and sorted(((num(r["x"]) if r["mark"] != "bar" else None, num(r["y"])) for r in rows), key=str) == sorted(want, key=str), route
        assert {r["how_obtained"] for r in rows} == {"from the drawing"} and all(r["panel"] for r in rows)
        data = json.loads((paper / "out/charts/fig1.json").read_text())
        assert sum(len(s["points"]) for q in data["panels"] for m in q["measurements"] for s in m["series"]) == len(rows)
        assert "left out where that is certain" in data["methods"]["from the drawing"]
        y = data["panels"][0]["measurements"][0]["axes"]["y"]
        assert y["scale"] == "linear" and y["calibrated"] and y["printed_ticks"] and y["largest_tick_label_error"] is not None, y
    assert {q["name"].split(":")[0] for q in json.loads((P / "out/charts/fig1.json").read_text())["panels"]} == {"left", "right"}

    # the words of the link do not stand in for words of the paper
    unlinked = td / "unlinked"
    shutil.copytree(P, unlinked)
    for f in ("paper.md", "paper.slim.md"):
        replace_once(unlinked / "out" / f, " Measured values: `charts/fig1.csv`.", "")
    words = lambda report: re.search(r"used as evidence: (\d+)", report).group(1)
    assert words(validate(P)[2]) == words(validate(unlinked)[2])

    # with a note right under that line, the line stands in parts/ too, and the shorter view points to the image and the values
    (P / "agent/figures").mkdir(parents=True)
    (P / "agent/figures/fig1.md").write_text("Type: seven small charts, given twice. Labels were read off the image.\n")
    with contextlib.redirect_stdout(io.StringIO()):
        cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
        cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
    part, slim = (P / "out/parts/fig1.md").read_text(), (P / "out/paper.slim.md").read_text()
    assert part.startswith("*Image") and part.count("charts/fig1.csv") == 1 and "Type: seven small charts" in part and part.strip() in (P / "out/paper.md").read_text(), part
    assert "image: `figures/fig1.png` · measured values: `charts/fig1.csv`" in slim and "expanding every pointer in paper.slim.md reproduces paper.md exactly: OK" in validate(P)[2]
    assert "working files" not in part
    failures = lambda report: re.search(r"\*\*Verdict: [^\n]*", report).group()
    before = validate(P)[2]
    # a note that names a working file, which a reader of out/ does not have: the line above it says so and where the values are, and the note stays as it is
    note = "Type: seven small charts, given twice. The vertices are in `work/charts/left.json`.\n"
    (P / "agent/figures/fig1.md").write_text(note)
    with contextlib.redirect_stdout(io.StringIO()):
        cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
    report, part = validate(P)[2], (P / "out/parts/fig1.md").read_text()
    assert (failures(report), words(report)) == (failures(before), words(before)), "the sentence is no evidence and no fault"
    assert part.count("work/charts/ that the text below names are working files that are not in this folder") == 1 and note.strip() in part and (P / "out/paper.md").read_text().count("are working files that are not in this folder") == 1, part
    shutil.rmtree(P / "agent")

    # a changed value fails the run, and so does a file of a figure that is not there; converting again repairs both
    replace_once(P / "out/charts/fig1.csv", "from the drawing", "from pixels")
    (P / "out/charts/fig9.csv").write_text("panel\n")
    code, verdict, report = validate(P)
    assert code == 1 and "chart values" in verdict and "fig1.csv, fig9.csv" in report, (verdict, report[-1500:])
    # the source without its figure: nothing is left of it
    (P / "raw/src/main.tex").write_text(main % "")
    with contextlib.redirect_stdout(io.StringIO()):
        subprocess.run([PY, str(HARNESS / "build_tex.py"), str(P), "--force"], capture_output=True, check=True)
        cli_mod.run_pipeline(str(P), route="tex", ocr="off", quiet=True)
    assert not (P / "out/charts").exists() and "chart values" not in (P / "out/validation_report.md").read_text().split("\n**Warnings")[0]


def _measured_paper(P):
    """A paper folder with one image chart, measured in pixels (one panel, a second whose y axis was not read) and read by a model."""
    axis = lambda ticks: {"ticks": [[t, 10.0 * t] for t in ticks], "units_per_pixel": 0.25, "max_tick_residual": 0.01}
    ink = lambda **k: {"color": "#ff0000", "bars": [], "markers": [], "dotted_line_dots": [], "horizontal_lines_y": [], "vertical_lines_x": [], "curves": [], **k}
    raster = {"figure": "fig2", "image": {"source": "plots/two.png"}, "unread_regions": [{"letter": "c", "box_px": [0, 0, 9, 9]}], "panels": [
        {"panel": 1, "letter": "a", "x_axis": axis([0, 5, 10]), "y_axis": axis([0, 50, 100]), "series": [
            ink(markers=[{"x": 1.25, "y": 40.123456789, "px": [1, 1]}], curves=[[[2.5, 41.5], [3.5, 42.5]]])]},
        {"panel": 2, "letter": "b", "x_axis": None, "y_axis": axis([0, 1]), "series": [
            ink(bars=[{"x": None, "category": "Stock", "top": 0.75, "px": [0, 0, 10, 40]}, {"x": None, "category": "Bond", "top": 0.5, "px": [30, 0, 40, 30]}], curves=[[[133, 0.5]]])]},
        {"panel": 3, "x_axis": axis([0, 5]), "y_axis": None, "series": [ink(markers=[{"x": 3.0, "y": 777.0, "px": [1, 1]}])]}]}
    point = lambda x, y, status, **k: {"x": x, "y": y, "runs": [y, y], "status": status, **k}
    reading = {"figure": "fig2", "name": "fig2", "panels": [
        {"panel": 1, "letter": "a", "runs": 2, "series": [{"name": "Trout", "colour": "red", "style": "solid", "points": [
            point(1.0, 40.0, "confirmed", pixel=40.1), point(9.0, 88.0, "check", runs=[84.0, 92.0], why=["runs differ by 9.0% of the y span"])]}]},
        {"panel": "c", "letter": "c", "runs": 2, "value_axis": "x (horizontal chart: points are [category, value])", "series": [
            {"name": "Mass", "colour": "grey", "style": "bars", "points": [point("Pike", 3.5, "one run")]}]}]}
    man = {"figures": [{"id": "fig1", "number": "1", "caption": "A diagram.", "sources": ["d.pdf"]}, {"id": "fig2", "number": "2", "caption": "Fish.", "sources": ["plots/two.png"]}]}
    for rel, what in (("work/manifest.json", man), ("work/charts/fig2_raster.json", raster), ("work/charts/fig2_reading.json", reading),
                      ("out/index.json", {"paper": "Fish", "objects": []})):
        (P / rel).parent.mkdir(parents=True, exist_ok=True)
        (P / rel).write_text(json.dumps(what))
    for run in (1, 2):
        (P / "work/reading/fig2").mkdir(parents=True, exist_ok=True)
        (P / f"work/reading/fig2/panel1.run{run}.txt").write_text(json.dumps({"x_axis": {"label": "Time (s)"}, "y_axis": {"label": f"Fish {run}"}, "series": []}))
    return man


def test_chart_values_say_how_they_were_obtained(td):
    """Pixels, a model's reading and a scale that was not read: each row names its source, and a panel without a scale has no values."""
    man = _measured_paper(td)
    chart_values.main(td)
    rows = _chart_rows(td, "fig2")
    got = [(r["panel"], r["panel_name"], r["series"], r["category"], r["x"], r["y"], r["how_obtained"], r["agreement"]) for r in rows]
    assert got == [
        ("1", "a", "", "", "1.25", "40.12345679", "from pixels", ""),
        ("1", "a", "Trout", "", "1.0", "40.0", "read by a model", "confirmed"), ("1", "a", "Trout", "", "9.0", "", "read by a model", "check"),
        ("4", "c", "Mass", "Pike", "3.5", "", "read by a model", "one run")], got
    # 88 is the middle of two readings and lies perhaps between two curves, where nothing is drawn: both readings are given, and no value
    assert "runs differ" in rows[2]["note"] and "the model read 84 and 92" in rows[2]["note"] and rows[2]["readings"] == "84; 92" and not rows[1]["readings"], rows
    assert "88" not in (td / "out/charts/fig2.csv").read_text(), rows
    assert all(("measured in the pixels" in r["note"]) == (r["how_obtained"] == "from pixels") for r in rows), "every value from pixels says so"
    data = json.loads((td / "out/charts/fig2.json").read_text())
    pixels, model = data["panels"][0]["measurements"]
    assert (pixels["axes"]["x"]["label"], pixels["axes"]["x"]["unit"], pixels["axes"]["x"]["one_pixel"]) == ("Time (s)", "s", 0.25), pixels["axes"]
    assert pixels["axes"]["y"]["label"] is None, "the two runs read different labels"
    assert model["axes"]["y"]["calibrated"] and not data["panels"][1]["measurements"][0]["axes"]["x"]["calibrated"]
    assert "777" not in json.dumps(data["panels"]), "a value from a panel whose y axis was not read"
    report, failures = chart_values.report(td, td / "out", man)
    said = "\n".join(report)
    assert not failures and "- Figure 2: `charts/fig2.csv` and `.json`; 2 panels; 3 values (1 from pixels, 2 read by a model), 1 withheld because the readings of the model differ" in said, said
    assert [bool(r["readings"]) for r in rows if r["how_obtained"] == "read by a model"] == [False, True, False] and sum(r["how_obtained"] == "read by a model" for r in rows) == 3, ("three points were read, and two of them have a value", [(r["how_obtained"], r["y"], r["readings"]) for r in rows])
    assert data["values"] == {"from pixels": 1, "read by a model": 2} and data["withheld"] == {"read by a model": 1}, (data["values"], data.get("withheld"))
    assert "- Figure 2, panel 2 (b): no values from pixels: nothing in its plot area is sure enough to publish: 1 line beside bars, 2 rectangles" in said and "panel 1 (a): drawn but not measured: 1 short piece of a line" in said, said
    assert "- Figure 2, panel 3: no values from pixels: the scale of its y axis could not be read" in said and "found in Figure 1:" in said, said

    # someone compared the image with the reading and found it wrong: the value stays, marked
    (td / "agent").mkdir()
    (td / "agent/measure_disputes.json").write_text(json.dumps({"fig2": ["Pike"]}))
    chart_values.main(td)
    assert [r["category"] for r in _chart_rows(td, "fig2") if "disputed" in r["note"]] == ["Pike"]
    data = json.loads((td / "out/charts/fig2.json").read_text())
    assert "Unverified" in next(line for line in chart_values.text(data, "a.csv", "a.json").splitlines() if "x 3.5 to 3.5" in line)


def test_images_with_two_scales_or_two_plots(td):
    """2611.32084 Figure 4: an image has a second y axis, which the pixel measurement does not know. The saved readings show it: the trace that confirms a series on the left scale keeps its
    values, the other one has none. 2611.34867 Figure U4: marks behind the last number of the x axis belong to the plot beside it. Plots whose axes were found and not measured are named."""
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    line = lambda color, pts: {"color": color, "markers": [], "curves": [pts]}
    births, salary = [[x, 1000 - 10 * (x - 2012)] for x in range(2012, 2025)], [[x, 750 + 5 * (x - 2012)] for x in range(2012, 2025)]
    raster = {"figure": "fig1", "axes_without_panel": 1, "unread_regions": [{"letter": "b", "box_px": [0, 0, 9, 9]}], "panels": [
        {"panel": 1, "x_axis": axis([2012, 2016, 2020, 2024]), "y_axis": axis([1050, 950, 850, 750]), "plot_box_px": [0, 0, 13, 100], "series": [line("#000000", births), line("#868686", salary)]},
        {"panel": 2, "x_axis": axis([0, 10, 20]), "y_axis": axis([2, 1, 0]), "plot_box_px": [0, 0, 40, 40], "series": [{"color": "#ff0000", "curves": [], "markers": [
            {"x": 5.0, "y": 1.0, "px": [1, 1]}, {"x": 31.0, "y": 1.5, "px": [1, 1]}, {"x": 33.0, "y": 1.6, "px": [1, 1]}]}]}]}
    pt = lambda x, y, status: {"x": x, "y": y, "runs": [y, y], "status": status}
    reading = {"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "series": [
        {"name": "Births", "colour": "black", "style": "solid", "pixel_track": "#000000 curve 0", "points": [pt(*q, "confirmed") for q in births[:5]]},
        {"name": "Salary", "colour": "grey", "style": "solid", "points": [pt(x, 5 + 0.1 * k, "runs agree") for k, (x, _) in enumerate(salary[:5])]}]}]}
    for rel, what in (("work/manifest.json", {"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}), ("work/charts/fig1_raster.json", raster), ("work/charts/fig1_reading.json", reading)):
        (td / rel).parent.mkdir(parents=True, exist_ok=True)
        (td / rel).write_text(json.dumps(what))
    chart_values.main(td)
    rows = _chart_rows(td, "fig1")
    pixels = [r for r in rows if r["how_obtained"] == "from pixels"]
    assert {r["colour"] for r in pixels if r["panel"] == "1"} == {"#000000"} and [r["x"] for r in pixels if r["panel"] == "2"] == ["5.0"], pixels
    assert "a second y axis: Salary is read on another scale" in pixels[0]["panel_left_out"] and "13 pixel values" in pixels[0]["panel_left_out"], pixels[0]
    assert all("no error bars, bands or bars" in r["panel_left_out"] for r in pixels if r["panel_left_out"] != "yes"), pixels
    assert "nothing was measured in part b of the image" in pixels[0]["panel_left_out"], pixels[0]
    assert "1 more set of axis numbers" in pixels[0]["panel_left_out"] and "2 values beyond the numbers of the x axis" in [r for r in pixels if r["panel"] == "2"][0]["panel_left_out"], [r["panel_left_out"] for r in pixels]
    # without the numbers of the right axis (also: work files of an older version) the salaries stand under no title, and each says that its axis was not read
    by = lambda rows, name: [r for r in rows if r["series"] == name]
    raster["panels"][0]["plot_box_px"] = [0, 0, 100, 100]
    assert [r["y"] for r in by(rows, "Salary")][0] == "5.0" and all("belongs to another axis" in r["note"] and "750 to 1050" in r["note"] and not r["y_label"] and not r["y_axis"] for r in by(rows, "Salary")), by(rows, "Salary")
    assert not any("another axis" in r["note"] for r in by(rows, "Births")), by(rows, "Births")
    # with them: the right axis, its numbers and its title, for the salaries alone
    raster["other_axes"] = [{"along": "y", "at_px": 110, "ticks": [[7.0, 10], [6.0, 40], [5.0, 70]], "units_per_pixel": 0.03, "max_tick_residual": 0.0}]
    reading["panels"][0]["notes"] = ["Salary is read against the right axis, labelled 'Million JPY' (ticks 5, 6, 7).", "The right y-axis is labeled Million JPY and has ticks at 5, 6 and 7."]
    for rel, what in (("work/charts/fig1_raster.json", raster), ("work/charts/fig1_reading.json", reading)):
        (td / rel).write_text(json.dumps(what))
    chart_values.main(td)
    rows = _chart_rows(td, "fig1")
    assert {(r["y_axis"], r["y_label"]) for r in by(rows, "Salary")} == {("right", "Million JPY")} and {r["y_axis"] for r in by(rows, "Births")} == {"left"} and len(by(rows, "Salary")) == 5, by(rows, "Salary")
    data = json.loads((td / "out/charts/fig1.json").read_text())
    assert [m["axes"]["y"]["printed_ticks"] for m in data["panels"][0]["measurements"] if m.get("y_axis") == "right"] == [[7.0, 6.0, 5.0]], data["panels"][0]["measurements"]
    assert not any("wrong y axis" in r["note"] for r in rows)
    # The same plot with no saved reading. Both traces span the 100 pixels, and neither has been assigned to an axis.
    alone = td / "pixels"
    (alone / "work/charts").mkdir(parents=True)
    man = json.loads((td / "work/manifest.json").read_text())
    (alone / "work/manifest.json").write_text(json.dumps(man))
    image = json.loads((td / "work/charts/fig1_raster.json").read_text())
    image["panels"][0]["x_axis"]["units_per_pixel"] = 12 / 100
    (alone / "work/charts/fig1_raster.json").write_text(json.dumps(image))
    chart_values.main(alone)
    raw = _chart_rows(alone, "fig1")
    both = [r for r in raw if r["panel"] == "1"]
    assert [(float(r["x"]), float(r["y"])) for r in both] == [tuple(pt) for pt in births + salary]
    assert all(not r["y_axis"] and "wrong y axis" in r["note"] and "Unverified line joins" in r["note"] for r in both)
    assert [r for r in raw if r["panel"] == "2"] == [r for r in pixels if r["panel"] == "2"]
    export = json.loads((alone / "out/charts/fig1.json").read_text())
    for s in export["panels"][0]["measurements"][0]["series"]:
        assert any("wrong y axis" in w for w in s["warnings"]) and all("wrong y axis" in p["note"] for p in s["points"])
    report, failures = chart_values.report(alone, alone / "out", man)
    assert not failures and any("26 rows from pixels" in line and "wrong y axis" in line for line in report)
    preview = chart_values.text(export, "a.csv", "a.json")
    assert sum("wrong y axis" in line and "13 values" in line for line in preview.splitlines()) == 2
    # The old single-panel export retained the caption and extra ticks notice, but no tick positions. Keep its other warnings.
    legacy = {**export, "caption": "Births on the left axis, salary on the right.", "panels": export["panels"][:1]}
    m = legacy["panels"][0]["measurements"][0]
    warning = m["axes"]["y"].pop("warning")
    for s in m["series"]:
        s["warnings"].remove(warning)
        for p in s["points"]:
            p["note"] = p["note"].replace(warning, "").strip()
    before = json.dumps(legacy)
    old = chart_values.text(legacy, "a.csv", "a.json")
    assert json.dumps(legacy) == before
    assert sum("wrong y axis" in line and "Unverified line joins" in line and "13 values" in line for line in old.splitlines()) == 2
    # an axis whose numbers do not hold the values is not theirs
    raster["other_axes"][0]["ticks"] = [[70.0, 10], [60.0, 40], [50.0, 70]]
    (td / "work/charts/fig1_raster.json").write_text(json.dumps(raster))
    chart_values.main(td)
    assert all("belongs to another axis" in r["note"] and not r["y_axis"] for r in by(_chart_rows(td, "fig1"), "Salary"))
    assert all("wrong y axis" in r["note"] for r in by(_chart_rows(td, "fig1"), "Births"))


def test_readings_on_two_scales_with_one_name(td):
    """An independent review: when both series of a reading have one name, or none, both went to the other axis, and the births lost theirs: ten readings without an axis, five of them with a false warning.
    The series are told apart by what they are and not by their names. What is missing from the image as a whole is still said when its first plot loses its values."""
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    births, salary = [[x, 1000 - 10 * (x - 2012)] for x in range(2012, 2025)], [[x, 750 + 5 * (x - 2012)] for x in range(2012, 2025)]
    line = lambda color, pts: {"color": color, "markers": [], "curves": [pts]}
    pt = lambda x, runs, status: {"x": x, "y": sum(runs) / len(runs), "runs": runs, "status": status, **({"why": ["runs differ"]} if runs[0] != runs[-1] else {})}
    (td / "work/charts").mkdir(parents=True)
    (td / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}))
    for width in (13, 100):
        for ticks in ((7.0, 6.0, 5.0), None, (70.0, 60.0, 50.0)):
            for names in (("Births", "Salary"), ("Births", None), (None, "Salary"), ("Births", "Births"), (None, None)):
                raster = {"figure": "fig1", "unread_regions": [{"letter": "b", "box_px": [0, 0, 9, 9]}], "panels": [
                    {"panel": 1, "x_axis": axis([2012, 2016, 2020, 2024]), "y_axis": axis([1050, 950, 850, 750]), "plot_box_px": [0, 0, width, 100], "series": [line("#000000", births), line("#868686", salary)]}]}
                if ticks:
                    raster["other_axes"] = [{"along": "y", "at_px": width + 5 if width < 50 else 110, "ticks": [[t, 10 + 30 * k] for k, t in enumerate(ticks)], "units_per_pixel": 0.03, "max_tick_residual": 0.0}]
                    if width < 50:
                        raster["other_axes"][0]["at_px"] = 14
                reading = {"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "notes": ["The right y-axis is labeled Million JPY and has ticks at 5, 6 and 7."], "series": [
                    {"name": names[0], "colour": "black", "style": "solid", "pixel_track": "#000000 curve 0", "points": [pt(x, [y, y], "confirmed") for x, y in births[:5]]},
                    {"name": names[1], "colour": "grey", "style": "solid", "points": [pt(x, [5 + 0.1 * k] * 2 if k != 2 else [5.1, 5.3], "runs agree") for k, (x, _) in enumerate(salary[:5])]}]}]}
                (td / "work/charts/fig1_raster.json").write_text(json.dumps(raster)), (td / "work/charts/fig1_reading.json").write_text(json.dumps(reading))
                chart_values.main(td)
                rows = _chart_rows(td, "fig1")
                case = (width, ticks, names, [(r["series"], r["colour"], r["y"], r["y_axis"], r["y_label"], r["note"][:60]) for r in rows])
                black, grey = ([r for r in rows if r["how_obtained"] == "read by a model" and r["colour"] == c] for c in ("black", "grey"))
                assert [float(r["y"]) for r in black] == [1000, 990, 980, 970, 960] and not any("another axis" in r["note"] or r["y_unit"] for r in black), case
                assert [r["y"] and round(float(r["y"]), 2) for r in grey] == [5, 5.1, "", 5.3, 5.4] and grey[2]["readings"] == "5.1; 5.3", case
                if ticks == (7.0, 6.0, 5.0):
                    assert {(r["y_axis"], r["y_label"], r["y_unit"]) for r in grey} == {("right", "Million JPY", "Million JPY")} and {r["y_axis"] for r in black} == {"left"}, case
                    assert not any("another axis" in r["note"] for r in grey), case
                else:
                    assert all("it belongs to another axis" in r["note"] and not r["y_axis"] and not r["y_label"] for r in grey), case
                views = (td / "out/charts/fig1.csv").read_text(), (td / "out/charts/fig1.json").read_text(), chart_values.text(json.loads((td / "out/charts/fig1.json").read_text()), "a.csv", "a.json")
                assert all("nothing was measured in part b of the image" in v for v in views), (case, views[0][:600])


def test_bars_of_an_image_with_their_printed_values(td):
    """2611.32326 Figure 7: bars measured in an image are only counted, unless the number printed over each of them says the same. The pairs go by colour and order, not by a label that OCR
    misread. The pale edge of a band and the two ends of one interval are no data."""
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    bars = lambda tops, x0: [{"x": None, "category": c, "top": t, "px": [x0 + 40 * k, 10, x0 + 40 * k + 15, 90]} for k, (c, t) in enumerate(zip(("P1", "P2", "PS"), tops))]
    empty = {"markers": [], "curves": [], "bars": []}

    def run(last):
        raster = {"figure": "fig1", "panels": [
            {"panel": 1, "x_axis": None, "y_axis": axis([100, 50, 0]), "scale_trouble": {"y": "something printed at the end of its y axis"}, "plot_box_px": [0, 0, 200, 100],
             "series": [{**empty, "color": "#2a78d6", "bars": bars([59.7, 15.6, last], 0)}, {**empty, "color": "#eb6834", "bars": bars([99.9, 83.8, 88.0], 16)}]},
            {"panel": 2, "x_axis": axis([0, 10, 20]), "y_axis": axis([2, 1, 0]), "plot_box_px": [0, 0, 40, 40], "series": [
                {**empty, "color": "#eb6834", "curves": [[[k, 1.0 + 0.01 * k] for k in range(20)]]}, {**empty, "color": "#f7c4b1", "curves": [[[k, 1.2] for k in range(20)]]},
                {**empty, "color": "#232323", "markers": [{"x": 5.0, "y": 0.5, "px": [10, 30]}, {"x": 5.0, "y": 1.5, "px": [11, 10]}]}]}]}
        pts = lambda ys: [{"x": c, "y": y, "runs": [y, y], "status": "confirmed", "printed": True} for c, y in zip(("P1", "P2", "P5"), ys)]
        reading = {"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "series": [
            {"name": "Water", "colour": "blue", "style": "bars", "pixel_track": "#2a78d6 bars", "points": pts([60.0, 16.0, 36.0])},
            {"name": "Salt", "colour": "orange", "style": "bars", "pixel_track": "#eb6834 bars", "points": pts([100.0, 84.0, 88.0])}]}]}
        for rel, what in (("work/manifest.json", {"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}), ("work/charts/fig1_raster.json", raster), ("work/charts/fig1_reading.json", reading)):
            (td / rel).parent.mkdir(parents=True, exist_ok=True)
            (td / rel).write_text(json.dumps(what))
        chart_values.main(td)
        return [r for r in _chart_rows(td, "fig1") if r["how_obtained"] == "from pixels"]
    rows = run(35.9)
    assert [(r["colour"], r["category"], r["y"]) for r in rows if r["mark"] == "bar"] == [("#2a78d6", "P1", "59.7"), ("#2a78d6", "P2", "15.6"), ("#2a78d6", "P5", "35.9"),
                                                                                          ("#eb6834", "P1", "99.9"), ("#eb6834", "P2", "83.8"), ("#eb6834", "P5", "88.0")], rows
    other = [r for r in rows if r["panel"] == "2"]
    assert {(r["mark"], r["colour"]) for r in other} == {("line", "#eb6834")} and "1 edge of a filled band" in other[0]["panel_left_out"] and "2 end" in other[0]["panel_left_out"], other
    assert not [r for r in run(55.0) if r["mark"] == "bar"], "one bar that does not end at its number: the scale or the pairs are wrong"


def test_plots_whose_numbers_are_shapes(td):
    """1602.03837: the numbers of the axes are drawn as shapes and read with OCR. Three that stand at tick marks of their own are a scale (Figure 3); one taken from the plot beside it
    (Figure 4: 9.5% too high), a factor beside the axis that was not read, a curve stored as its outline and what stands in a frame are not. Every value has a note."""
    axis = lambda vals, at, **k: {"slope": (vals[-1] - vals[0]) / (at[-1] - at[0]), "intercept": vals[0] - (vals[-1] - vals[0]) / (at[-1] - at[0]) * at[0], "max_residual": 1e-6, "snapped_to_lines": len(vals),
                                  "ticks": [{"value": v, "pos": p} for v, p in zip(vals, at)], **k}
    red = [[k, k] for k in range(30)]
    plot = lambda x0, **k: {"bbox_pt": [x0, 0, x0 + 100, 100], "x_axis": axis([0.0, 10.0, 20.0], [x0, x0 + 30, x0 + 60]), "y_axis": axis([0.0, 20.0, 40.0], [100, 60, 20]), "bars": [], "markers": [],
                            "lines": [{"stroke": [1, 0, 0], "kind": "polyline", "points": red}], **k}
    mark = lambda x, y, shape="circle": {"shape": shape, "fill": [0, 0, 1], "center_pt": [x, y], "x": round(x / 3, 6), "y": 50 - y / 2}          # its place on the scales of plot(0)
    given = lambda *ps: [[len(s["points"]) for s in q["series"]] or q["why"] for q in (dict(m) for m in _drawn(td, ps))]

    def _drawn(td, ps):
        (td / "work/charts").mkdir(parents=True, exist_ok=True)
        (td / "work/charts/a.json").write_text(json.dumps({"axis_calibration": "ocr_vector", "panels": list(ps)}))
        return list(chart_values._from_drawing(td, "work/charts/a.json", "a.pdf"))
    ok = plot(0, markers=[mark(5 + 9 * k, 50) for k in range(6)])
    q = _drawn(td, [ok])[0]
    assert [len(s["points"]) for s in q["series"]] == [30, 6] and [p["y"] for p in q["series"][1]["points"]] == [25.0] * 6 and all("read with OCR" in p["note"] for s in q["series"] for p in s["points"]), q
    assert "the last number that was read" in q["series"][0]["points"][-1]["note"] and "the last number" not in q["series"][0]["points"][20]["note"], q["series"][0]["points"][-1]
    # a scale that chart_points.py took from another plot is marked by it; two plots whose own numbers stand at the same heights are two scales
    shared = plot(150)
    shared["y_axis"] = {**shared["y_axis"], "shared": True}
    a, b = given(ok, shared)
    assert a == [30, 6] and "could only be taken from another plot" in b, b
    assert given(shared, ok)[1] == [30, 6] and "another plot" in given(shared, ok)[0], "also when it is the left one"
    tenfold = plot(150)
    tenfold["y_axis"] = axis([0.0, 200.0, 400.0], [100, 60, 20])
    a, b = _drawn(td, [ok, tenfold])
    assert [q["axes"]["y"]["printed_ticks"] for q in (a, b)] == [[0, 20, 40], [0, 200, 400]] and len(b["series"]) == 1, b
    # marks that are left out are named, with the line that stays; what an earlier stage said stays too
    some = _drawn(td, [plot(0, markers=[mark(5 + 9 * k, 50) for k in range(4)] + [mark(8 + 9 * k, 30, "triangle") for k in range(6)], not_measured=[{"what": "curve", "count": 2}], doubts=["an earlier doubt"])])[0]
    assert [len(s["points"]) for s in some["series"]] == [30], some
    assert "4 marks of a look that fewer than five have" in chart_values._what(some["not_measured"]) and "6 triangles, whose centre is not certain" in chart_values._what(some["not_measured"]), some["not_measured"]
    assert "2 curves" in chart_values._what(some["not_measured"]) and "an earlier doubt" in some["remarks"], some
    dark = [{**mark(5 + 9 * k, 50), "fill": [0, 0, 0]} for k in range(6)]
    q = _drawn(td, [plot(0, markers=dark)])[0]
    assert [len(s["points"]) for s in q["series"]] == [30] and "6 marks in the colour of the text" in chart_values._what(q["not_measured"]), q["not_measured"]
    q = _drawn(td, [plot(0, markers=[mark(5 + 9 * k, 50) for k in range(6)], frames_inside=[[60, 0, 90, 30]], lines=[{"stroke": [1, 0, 0], "kind": "polyline", "points": red},
                                                                                                          {"stroke": [0, 1, 0], "kind": "polyline", "points": [[22, 45], [25, 40], [28, 44]]}])])[0]
    assert [len(s["points"]) for s in q["series"]] == [30] and "6 marks beside an inset" in chart_values._what(q["not_measured"]), (q["series"], q["not_measured"])
    # a line that leaves the plot: the points around the gap are two segments (1602.03837 Figure 4: four chords through nothing). A point drawn twice is no gap
    pts = [(0, 0), (1, 1), (1, 9), (2, 9), (2, 1), (2, 1), (3, 1), (3, 9)]
    assert chart_points._where_it_leaves([0, 1, 4, 5, 6], pts) == {"breaks_after": [1], "goes_on_at": [4]} and chart_points._where_it_leaves([0, 1, 2, 3], pts[:4]) == {}
    assert "text of the plot is drawn as shapes" in " ".join(q["gaps"]), q
    gap = _drawn(td, [plot(0, lines=[{"stroke": [1, 0, 0], "kind": "polyline", "points": red, "breaks_after": [11], "goes_on_at": [29]}])])[0]["series"][0]["points"]
    assert [p["segment"] for p in gap] == [1] * 12 + [2] * 18 and "not joined to the next one" in gap[11]["note"] and "that piece is not given" in gap[29]["note"], gap[10:13]
    assert "can be a factor" in given(plot(0, axis_ends=["y"]))[0]
    assert "filled outlines" in given(plot(0, lines=[{"fill": [1, 0, 0], "kind": "outlined_stroke", "points": red}]))[0]
    assert given(plot(0, frames_inside=[[0, 40, 60, 60]], markers=[mark(5 + 9 * k, 50) for k in range(6)]))[0] != [30, 6], "what stands in a frame"
    two = plot(0)
    two["y_axis"] = {**two["y_axis"], "ticks": two["y_axis"]["ticks"][:2], "snapped_to_lines": 2}
    assert "could not be read for certain" in given(two)[0]


def test_what_is_withheld_is_no_value(td):
    """Readings that differ are records and no measurements: the counts, the range of a series, the line in paper.md and `read` keep the two apart, for upright and for level charts, for a part of a
    series, a whole one and a whole figure. Two readings are one point."""
    def pt(x, *runs, status="runs agree", **k):
        return {"x": x, "y": sum(runs) / len(runs), "runs": list(runs), "status": status, **k}
    differ = lambda x, a, b: pt(x, a, b, status="check", why=[f"runs differ by {abs(a - b):g}% of the y span"])
    line = lambda name, *points: {"name": name, "style": "solid", "points": list(points)}
    readings = {"fig1": [{"panel": 1, "runs": 2, "series": [line("mixed", pt(1, 10, 10), differ(9, 20, 60), pt(3, 30, 30, status="confirmed"), pt(4, 35, 35, interpolated_runs=1)), line("none", differ(5, 1, 50), differ(6, 2, 70))]}],
                "fig2": [{"panel": 1, "runs": 2, "series": [line("all", differ(1, 10, 90), differ(2, 20, 80))]}],
                "fig3": [{"panel": 1, "runs": 2, "value_axis": "x", "series": [line("level", pt("Perch", 5, 5), differ("Trout", 5, 55))]}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "raw").mkdir(), (td / "out/parts").mkdir(parents=True)
    man = {"figures": [{"id": k, "number": k[3:], "caption": "", "sources": ["a.png"]} for k in readings], "tables": [], "equations": []}
    (td / "work/manifest.json").write_text(json.dumps(man)), (td / "raw/metadata.json").write_text(json.dumps({"id": "x", "title": "Fish"}))
    for k, panels in readings.items():
        (td / f"work/charts/{k}_reading.json").write_text(json.dumps({"figure": k, "name": k, "panels": panels}))
    V = Views(td / "out", {"id": "x", "title": "Fish"}, man)
    V.write("\n\n".join(["# Fish", *(f"**Figure {k}.** Trout.\n\n*Image: `figures/fig{k}.png` (page {k} of the PDF). The transcription below was written during extraction; it is not text from the paper.*" for k in "123"), ""]))
    chart_values.main(td)
    one, two, three = (json.loads((td / f"out/charts/{k}.json").read_text()) for k in readings)
    assert [(v["values"], v["withheld"]) for v in (one, two, three)] == [({"read by a model": 3}, {"read by a model": 3}), ({}, {"read by a model": 2}), ({"read by a model": 1}, {"read by a model": 1})], (one["values"], two["values"])
    said = chart_values.text(one, "a.csv", "a.json")
    assert "3 values (3 read by a model), 3 withheld" in said and "3 values, 1 withheld (two readings differ" in said and "x 1 to 4, y 10 to 35" in said, said
    assert "none, " in said and "no values, 2 withheld" in said.split("none, ", 1)[1].split("|")[0] and " to " not in said.split("none, ", 1)[1].split("\n")[0].split("withheld", 1)[1].split("rows")[0], said
    level = chart_values.text(three, "a.csv", "a.json")
    assert "1 value (1 read by a model), 1 withheld" in level and "x 5 to 5" in level and "5; 55" in level, level
    # every record is there: two readings, one row
    rows = _chart_rows(td, "fig2")
    assert [(r["x"], r["y"], r["readings"]) for r in rows] == [("1", "", "10; 90"), ("2", "", "20; 80")], rows
    report = "\n".join(chart_values.report(td, td / "out", man)[0])
    assert "2 of 3 figures have measured values" in report and "- Figure 2: `charts/fig2.csv` and `.json`; 1 panel; 0 values, 2 withheld" in report, report
    full = (td / "out/paper.md").read_text()
    assert "Measured values: `charts/fig1.csv`" in full and "Measured values: none: the readings of the model differ at all 2 points, and both stand in charts/fig2.csv" in full and "Measured values: `charts/fig2.csv`" not in full, full


def test_a_confirmation_that_is_not_published(td):
    """"confirmed" speaks of a pixel trace. When the trace is left out of the file, the row says what it was compared with. Control: a trace that is there."""
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    curve = [[k, 1.0 + 0.02 * k] for k in range(20)]
    raster = {"figure": "fig1", "panels": [{"panel": 1, "x_axis": axis([0, 10, 20]), "y_axis": axis([2, 1, 0]), "plot_box_px": [0, 0, 40, 40], "series": [{"color": "#ff0000", "markers": [], "bars": [], "curves": [curve]}]}]}
    pts = [{"x": k, "y": y, "runs": [y, y], "status": "confirmed", "pixel": y} for k, y in ((2, 1.04), (5, 1.1), (9, 1.18))]
    reading = {"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "series": [{"name": n, "style": "solid", "pixel_track": track, "points": pts} for n, track in (("Trout", "#ff0000 curve 0"), ("Pike", "#0000ff curve 0"))]}]}
    for rel, what in (("work/manifest.json", {"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}), ("work/charts/fig1_raster.json", raster), ("work/charts/fig1_reading.json", reading)):
        (td / rel).parent.mkdir(parents=True, exist_ok=True)
        (td / rel).write_text(json.dumps(what))
    chart_values.main(td)
    rows = [r for r in _chart_rows(td, "fig1") if r["how_obtained"] == "read by a model"]
    assert [(r["series"], "compared with 1.04" in r["note"], r["agreement"]) for r in rows if r["x"] == "2"] == [("Trout", False, "confirmed"), ("Pike", True, "confirmed")], rows


def test_the_letter_of_a_panel_is_no_factor(td):
    """2611.32084 Figure S3: the letter "a" over the axis was not read by the OCR, and the plot lost its values for an unread factor. Control: ink as wide as 1e6."""
    import numpy as np
    import raster_chart
    label = lambda v, y: {"v": v, "x0": 60, "x1": 78, "y0": y - 5, "y1": y + 5}
    panel = {"box": (90, 60, 280, 280), "x": None, "y": {"labels": [label(4.0, 70), label(2.0, 160), label(0.0, 250)]}}

    def trouble(width):
        arr = np.full((300, 300, 3), 255, np.uint8)
        arr[40:50, 66:66 + width] = 0
        return raster_chart.scale_trouble(arr, [], panel)
    assert trouble(10) == {} and "perhaps a factor" in trouble(20)["y"], (trouble(10), trouble(20))


def test_labels_of_a_model_reading(td):
    """A label printed on two lines is one label (2611.32326 Figure 3); two spellings of one row say so (2611.33634 Figure S1); a mark without a name is no "None"; intervals are named as not given."""
    pt = lambda x, y, **k: {"x": x, "y": y, "runs": [y], "status": "one run", "printed": True, **k}
    reading = {"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "series": [
        {"name": "A", "style": "markers", "points": [pt("Before drink\n(first scan)", 3.0), pt("Fritziana goeldii", 86.0), pt("Frizziana goeldii", 86.0), pt("Fritziana ohausi", 87.0), pt("None", 108.0)]},
        {"name": "B", "style": "markers", "points": [pt("Before drink (first scan)", 4.0)]}]}]}
    for rel, what in (("work/manifest.json", {"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}), ("work/charts/fig1_reading.json", reading)):
        (td / rel).parent.mkdir(parents=True, exist_ok=True)
        (td / rel).write_text(json.dumps(what))
    chart_values.main(td)
    rows = _chart_rows(td, "fig1")
    assert [r["category"] for r in rows] == ["Before drink (first scan)", "Fritziana goeldii", "Frizziana goeldii", "Fritziana ohausi", "(no name)", "Before drink (first scan)"], rows
    assert ["can be one row of the figure" in r["note"] for r in rows] == [False, True, True, False, False, False], rows
    assert "error bars, intervals and bands around them are not given" in rows[0]["panel_left_out"], rows[0]


def test_chart_values_of_files_with_one_name(td):
    """work/charts/ holds one file for a/plot.pdf and b/plot.pdf. Its values go only to the figure whose file was measured."""
    axis = {"slope": 1.0, "intercept": 0.0, "max_residual": 0.0, "ticks": [{"value": 0.0, "pos": 0}, {"value": 9.0, "pos": 9}]}
    chart = {"file": "/old/place/raw/src/b/plot.pdf", "panels": [{"title": "T", "x_axis": axis, "y_axis": {**axis, "scale": "log10"}, "bars": [],
             "markers": [], "lines": [{"stroke": [1, 0, 0], "series": "S", "points": [[1.0, 2.0], [9.0, 10.0]], "clipped_vertices": [1],
                                       "error_bars": [{"x": 1.0, "y": 2.0, "lo": 1.5, "hi": 2.5}]}]}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "work/charts/plot.json").write_text(json.dumps(chart))
    man = {"figures": [{"id": f"fig{n}", "number": str(n), "caption": "", "sources": [s]} for n, s in ((1, "a/plot.pdf"), (2, "b/plot.pdf"))]}
    (td / "work/manifest.json").write_text(json.dumps(man))
    chart_values.main(td)
    assert sorted(f.name for f in (td / "out/charts").iterdir()) == ["fig2.csv", "fig2.json"]
    first, second = _chart_rows(td, "fig2")
    assert (first["y_low"], first["y_high"], first["series"], first["colour"]) == ("1.5", "2.5", "S", "#ff0000") and "limit of the axis" in second["note"]
    assert json.loads((td / "out/charts/fig2.json").read_text())["panels"][0]["measurements"][0]["axes"]["y"]["scale"] == "log10"
    # a page that prepare_tex.py cut out of a PDF is named by a way out of raw/src
    (td / "work/charts/cut_p2.json").write_text(json.dumps({**chart, "file": str(td / "work/pages/cut_p2.pdf")}))
    cut = {"figures": [{"id": "fig3", "number": "3", "caption": "", "sources": ["../../work/pages/cut_p2.pdf"]}]}
    assert len(chart_values.build(td, cut)["fig3"]["panels"]) == 1
    assert "- Figure 1, `a/plot.pdf`: no values" in "\n".join(chart_values.report(td, td / "out", man)[0])


def test_chart_values_need_a_scale(td):
    """A line without a scale on its x axis is left out, bars are kept, scales without a plot area give nothing, and a file without any is named."""
    fit = lambda scale=None: {"slope": 1.0, "intercept": 0.0, "max_residual": 0.0, "ticks": [{"value": 1.0, "pos": 0}, {"value": 9.0, "pos": 9}], **({"scale": scale} if scale else {})}
    line = {"stroke": [0, 0, 0], "series": None, "points": [[None, 2.0], [None, 3.0]]}
    bar = {"category_word": "Elbe", "series": None, "fill": [0, 0, 1], "value": 4.0, "baseline_value": 0.0}
    files = {"lines": {"panels": [{"x_axis": None, "y_axis": fit(), "lines": [line], "bars": [], "markers": []}]},
             "both": {"panels": [{"x_axis": None, "y_axis": fit(), "lines": [line], "bars": [bar], "markers": []}]},
             "whole": {"panels": [], "x_axis": fit("log10"), "y_axis": fit(), "markers": [], "paths": [{"kind": "dashed_polyline", "stroke": [1, 0, 0], "points_data": [[0.01, 5.0], [0.1, 6.0]]}]},
             "diagram": {"panels": [], "x_axis": None, "y_axis": fit(), "markers": [{"x": None, "y": 7.0, "shape": "circle"}], "paths": []},
             "photo": {"panels": [], "x_axis": None, "y_axis": None, "markers": [], "paths": []}}
    (td / "work/charts").mkdir(parents=True)
    for name, chart in files.items():
        (td / f"work/charts/{name}.json").write_text(json.dumps({"file": f"/x/{name}.pdf", **chart}))
    man = {"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": [f"{n}.pdf" for n in files]}, {"id": "fig2", "number": "2", "sources": ["photo.pdf"]},
                      {"id": "fig3", "number": "3", "sources": ["diagram.pdf"]}]}
    (td / "work/manifest.json").write_text(json.dumps(man))
    chart_values.main(td)
    assert [(r["panel_name"], r["category"], r["x"], r["y"]) for r in _chart_rows(td, "fig1")] == [("both", "Elbe", "", "4.0")]
    said = "\n".join(chart_values.report(td, td / "out", man)[0])
    assert "panel 1 (lines): no values from the drawing: the scale of its x axis could not be read" in said and "found in Figure 2, Figure 3:" in said, said
    assert "panel 2 (both): 2 values of lines or dots left out" in said and "- Figure 1, `photo.pdf`: no values; no scale was found in it" in said, said


def _plot(path, draw, spines=True):
    """A one-page chart: the plot area is x 100 to 400 (0 to 10) and y 50 to 250 (100 to 0), with tick marks and labels; draw(page, X, Y) adds the rest."""
    doc = pymupdf.open()
    page = doc.new_page(width=460, height=300)
    X, Y = (lambda v: 100 + 30 * v), (lambda v: 250 - 2 * v)
    if spines:
        page.draw_line((100, 50), (100, 250), color=(0, 0, 0), width=0.8)
        page.draw_line((100, 250), (400, 250), color=(0, 0, 0), width=0.8)
    for v in range(0, 11, 2):
        page.draw_line((X(v), 250), (X(v), 254), color=(0, 0, 0), width=0.8)
        page.insert_text((X(v) - 3 * len(str(v)), 266), str(v), fontsize=10)
        page.draw_line((96, Y(10 * v)), (100, Y(10 * v)), color=(0, 0, 0), width=0.8)
        page.insert_text((92 - 6 * len(str(10 * v)), Y(10 * v) + 3.5), str(10 * v), fontsize=10)
    draw(page, X, Y)
    doc.save(path)
    return path


def _only_panel(path):
    found = chart_points.analyse(str(path))
    assert len(found["panels"]) == 1, found["panels"]
    return found["panels"][0], found


def test_axis_frame_is_no_series(td):
    """The frame of a plot, drawn as one stroke, is no line of data. A line of data that runs along the same edges is, and so is a flat line at 0 or at the
    maximum."""
    corner = lambda page, X, Y: page.draw_polyline([(100, 50), (100, 250), (400, 250)], color=(0.3, 0.4, 0.4), width=1.2)
    box = lambda page, X, Y: page.draw_polyline([(100, 50), (100, 250), (400, 250), (400, 50), (100, 50)], color=(0, 0, 0), width=1)
    grid = lambda page: [page.draw_line((100, y), (400, y), color=(0.9, 0.9, 0.9), width=0.5) for y in (50, 90, 130, 170, 210, 250)]
    data = lambda page, X, Y: page.draw_polyline([(X(0), Y(20)), (X(5), Y(60)), (X(10), Y(40))], color=(1, 0, 0), width=1)
    for frame in (corner, box):
        p, _ = _only_panel(_plot(td / "frame.pdf", lambda *a: (grid(a[0]), frame(*a), data(*a)), spines=False))
        assert len(p["lines"]) == 1 and len(p["lines"][0]["points"]) == 3, p
        assert frame is box or len(p["axis_frames"]) == 1, "a rectangle is stored as one, and was never a line"
    # with the axes drawn on their own, the same path is a curve that falls to 0 at once, in any colour
    for colour in ((0, 0, 0), (0, 0, 1)):
        p, _ = _only_panel(_plot(td / "drop.pdf", lambda page, X, Y: page.draw_polyline([(100, 50), (100, 250), (400, 250)], color=colour, width=1.2)))
        assert [[round(x), round(y)] for x, y in p["lines"][0]["points"]] == [[0, 100], [0, 0], [10, 0]] and "axis_frames" not in p, p
    # flat lines from point to point: at 0, at the maximum, and in black over the axis
    for value, colour in ((0, (1, 0, 0)), (100, (1, 0, 0)), (0, (0, 0, 0)), (40, (0, 0, 0))):
        flat = lambda page, X, Y: (grid(page), page.draw_polyline([(X(v), Y(value)) for v in range(0, 11, 2)], color=colour, width=1.5))
        p, _ = _only_panel(_plot(td / "flat.pdf", flat))
        assert [[round(y) for _, y in l["points"]] for l in p["lines"]] == [[value] * 6] and "clipped_vertices" not in p["lines"][0], (value, colour, p["lines"])
    p, _ = _only_panel(_plot(td / "grid.pdf", lambda *a: (grid(a[0]), data(*a))))
    assert len(p["lines"]) == 1, "a grid line is no data"


def _legend(page, x, y, entries, box=True, line=False):
    if box:
        page.draw_rect((x - 8, y - 12, x + 100, y + 16 * len(entries) - 4), color=(0.7, 0.7, 0.7), fill=(1, 1, 1), width=0.5)
    for k, (name, colour) in enumerate(entries):
        if line:
            page.draw_line((x - 6, y + 16 * k), (x + 14, y + 16 * k), color=colour, width=1)
        page.draw_circle((x + 4, y + 16 * k), 3, color=None, fill=colour)
        page.insert_text((x + 22, y + 16 * k + 3.5), name, fontsize=10)


def test_legend_symbols_are_no_points(td):
    """The symbols of a legend are no points of the data; they give the points of their look a name. A point with a name beside it stays."""
    red, blue, green = (1, 0, 0), (0, 0, 1), (0, 0.6, 0)
    dots = lambda page, X, Y, colour, pts: [page.draw_circle((X(x), Y(y)), 3, color=None, fill=colour) for x, y in pts]
    up, down = [(1, 10), (3, 30), (5, 50)], [(1, 90), (3, 70), (4, 60)]
    for box, line in ((True, False), (True, True), (False, True)):
        def draw(page, X, Y):
            _legend(page, X(6), Y(85), [("Trout", red), ("Pike", blue)], box, line)
            dots(page, X, Y, red, up), dots(page, X, Y, blue, down)
        p, whole = _only_panel(_plot(td / "legend.pdf", draw))
        got = {n: sorted((round(m["x"]), round(m["y"])) for m in p["markers"] if m.get("series") == n) for n in ("Trout", "Pike")}
        assert got == {"Trout": up, "Pike": sorted(down)} and len(p["markers"]) == 6, (box, line, p["markers"])
        assert [s["label"] for s in p["legend_symbols"]] == ["Trout", "Pike"] and len(whole["markers"]) == 6, "also gone from the list of the whole figure"
    # a point of the data behind the legend stays
    p, _ = _only_panel(_plot(td / "behind.pdf", lambda page, X, Y: (_legend(page, X(6), Y(85), [("Trout", red), ("Pike", blue)]), dots(page, X, Y, red, up + [(9, 80)]), dots(page, X, Y, blue, down))))
    assert (9, 80) in [(round(m["x"]), round(m["y"])) for m in p["markers"]] and len(p["markers"]) == 7, p["markers"]
    # named points under each other, evenly spaced, each of its own colour: they may be the last values of three series
    named = [("Trout", red), ("Pike", blue), ("Perch", green)]
    p, _ = _only_panel(_plot(td / "named.pdf", lambda page, X, Y: (_legend(page, X(6), Y(50), named, box=False), dots(page, X, Y, red, up), dots(page, X, Y, blue, down))))
    assert len(p["markers"]) == 9 and "legend_symbols" not in p, p["markers"]
    assert sum("may be the symbol of a legend" in m.get("note", "") for m in p["markers"]) == 3, "in doubt it stays, and says so"

    # lines that end in a mark with the name of the line beside it, in a box or not
    def ends(page, X, Y):
        page.draw_rect((X(6.8), Y(70), 395, Y(40)), color=(0.7, 0.7, 0.7), width=0.5)
        for (name, colour), y in zip(named[:2], (60, 52)):
            page.draw_polyline([(X(1), Y(y - 30)), (X(4), Y(y + 5)), (X(7), Y(y))], color=colour, width=1)
            dots(page, X, Y, colour, [(1, y - 30), (4, y + 5), (7, y)])
            page.insert_text((X(7) + 12, Y(y) + 3.5), name, fontsize=10)
    p, _ = _only_panel(_plot(td / "ends.pdf", ends))
    assert len(p["markers"]) == 6 and "legend_symbols" not in p and not any(m.get("note") for m in p["markers"]), p["markers"]


def test_arrowheads_are_no_points(td):
    """Filled triangles that end strokes in different directions are arrows. Triangles of one shape on a line are points, and large circles are points."""
    def arrow(page, a, b):
        page.draw_bezier(a, ((a[0] + b[0]) / 2, a[1]), (b[0], (a[1] + b[1]) / 2), b, color=(0.3, 0.3, 0.5), width=1)
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = (dx * dx + dy * dy) ** 0.5
        u, v = dx / n, dy / n
        page.draw_polyline([(b[0] + 6 * u, b[1] + 6 * v), (b[0] - 4 * v, b[1] + 4 * u), (b[0] + 4 * v, b[1] - 4 * u)], color=None, fill=(0.3, 0.3, 0.5), closePath=True)
    circles = [(2, 40), (5, 70), (8, 20)]

    def draw(page, X, Y):
        arrow(page, (X(2) + 12, Y(40)), (X(5) - 16, Y(70) + 4))
        arrow(page, (X(5), Y(70) + 12), (X(8) - 4, Y(20) - 18))
        for x, y in circles:
            page.draw_circle((X(x), Y(y)), 12, color=(0, 0.4, 0.6), width=2)
        page.draw_circle((X(9), Y(90)), 5, color=(0.8, 0, 0), fill=(1, 1, 1), width=2)       # white inside: the outline is its colour
    whole = _only_panel(_plot(td / "arrows.pdf", draw))[1]
    (td / "work/charts").mkdir(parents=True)
    (td / "work/charts/fig1.json").write_text(json.dumps({**whole, "file": "work/figsrc/fig1.pdf"}, default=list))
    fig = chart_values.build(td, {"figures": [{"id": "fig1", "number": "1", "drawn_in_tex": True}]})["fig1"]
    assert sorted({r["colour"] for r in chart_values.rows(fig)}) == ["#006699", "#cc0000"], list(chart_values.rows(fig))
    p = whole["panels"][0]
    p["markers"] = [m for m in p["markers"] if m["size_pt"] > 11]
    assert sorted((round(m["x"]), round(m["y"])) for m in p["markers"]) == circles and len(p["arrowheads"]) == 2, p

    def triangles(page, X, Y):
        page.draw_polyline([(X(x), Y(y)) for x, y in circles], color=(0.3, 0.3, 0.5), width=1)
        for x, y in circles:
            page.draw_polyline([(X(x), Y(y) - 4), (X(x) - 4, Y(y) + 3), (X(x) + 4, Y(y) + 3)], color=None, fill=(0.3, 0.3, 0.5), closePath=True)
    p, _ = _only_panel(_plot(td / "triangles.pdf", triangles))
    assert len(p["markers"]) == 3 and "arrowheads" not in p, p


def test_legends_of_image_charts(td):
    """In an image the line samples of a legend and the drawn axes are no lines of the data, and a named point stays."""
    if not can_run(shutil.which("tesseract"), "legends of image charts", "tesseract is not installed"):
        return
    red, blue = (0.9, 0.1, 0.1), (0.1, 0.2, 0.9)

    def draw(page, X, Y):
        for (name, colour), y, d in ((("Trout", red), 0, 20), (("Pike", blue), 16, 0)):
            page.draw_line((X(6), Y(90) + y), (X(7), Y(90) + y), color=colour, width=2)
            page.insert_text((X(7) + 8, Y(90) + y + 3.5), name, fontsize=10)
            page.draw_polyline([(X(0.5), Y(15 + d)), (X(5), Y(35 + d)), (X(9.5), Y(20 + d))], color=colour, width=2)
        for x, y in ((2, 70), (4, 80), (5, 65)):
            page.draw_circle((X(x), Y(y)), 4, color=None, fill=(0, 0.6, 0.2))
        page.insert_text((X(2) + 9, Y(70) + 3.5), "Dorset", fontsize=10)
    pdf = _plot(td / "image.pdf", draw)
    pix = pymupdf.open(pdf)[0].get_pixmap(dpi=200)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
    found, _ = raster_chart.analyse(arr, 26)
    p = found["panels"][0]
    assert sorted(l["label"] for s in p["series"] for l in s["legend_lines"]) == ["Pike", "Trout"], p
    assert [len(s["curves"]) for s in p["series"] if s["legend_lines"]] == [1, 1] and not any(s["horizontal_lines_y"] or s["vertical_lines_x"] for s in p["series"]), p
    green = [s for s in p["series"] if s["markers"]]
    assert len(green) == 1 and sorted(round(m["x"]) for m in green[0]["markers"]) == [2, 4, 5], green
    assert ["Dorset" in m.get("note", "") for m in sorted(green[0]["markers"], key=lambda m: m["x"])] == [True, False, False], green


def test_extract_treats_chart_values_as_measurements(td):
    """`extract` searches the chart values last, reads them once, and calls a number quoted from them a measurement, not text of the paper."""
    _measured_paper(td)
    chart_values.main(td)
    O = td / "out"
    (O / "paper.md").write_text("# Fish\n\nThe trout weighed 41.5 grams in spring.\n")
    files = extract_table._list_bundle_files(O, bundle="full")
    assert files[-1] == "charts/fig2.csv" and "charts/fig2.json" not in files and "paper.md" in files, files
    row = next(l for l in (O / "charts/fig2.csv").read_text().splitlines() if "40.12345679" in l)
    got = extract_table.verify_quote(O, row, "charts/fig2.csv", "40.12345679")
    assert (got["verified"], got["source_kind"], got["matched_file"]) == (True, "chart_measurement", "charts/fig2.csv"), got
    assert extract_table.verify_quote(O, "The trout weighed 41.5 grams", "paper.md", "41.5")["source_kind"] == "paper_verbatim"
    # a quote that differs in its spaces is looked for in a chart file only when it names that file
    spaced = row.replace("from pixels", "from  pixels")
    assert extract_table.verify_quote(O, spaced, "charts/fig2.csv", "40.12345679")["verified"] and extract_table.verify_quote(O, spaced, "paper.md", "40.12345679")["status"] == "unverified"


def test_link_to_values_on_a_scan(td):
    """On a scan the link stands in the OCR text too, and the repairs keep their places, so that paper.md is still the OCR text plus the repairs."""
    line = "*Printed label: \"Fig. 1\". Image: `figures/fig1.png` (page 1 of the PDF, cropped). The transcription below was written during extraction; it is not text from the paper.*"
    for d in ("raw", "work", "out"):
        (td / d).mkdir()
    (td / "raw/metadata.json").write_text(json.dumps({"id": "x", "title": "Fish"}))
    (td / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": "1"}], "tables": [], "equations": []}))
    text = lambda word: f"# Fish\n\nA first rjver.\n\n**Figure 1.** Trout.\n\n{line}\n\nA note.\n\nThe {word} is wide.\n"
    V = Views(td / "out", {"id": "x", "title": "Fish"}, json.loads((td / "work/manifest.json").read_text()))
    ocr = V.with_note(text("rjver"))
    V.write(text("river").replace("A note.", V.part("fig1", "A note.", "note")))
    (td / "work/paper_ocr.md").write_text(ocr)
    (td / "out/ocr_repairs.json").write_text(json.dumps([{"kind": "text", "ocr": "The rjver is wide.", "published": "The river is wide.", "at": ocr.index("The rjver")}]))
    (td / "agent").mkdir()
    (td / "agent/ocr_fixes.json").write_text(json.dumps([{"page": 1, "ocr": "The rjver", "printed": "The river", "why": "a misread letter"}]))
    for _ in range(2):
        link_values(td, {"fig1": "charts/fig1.csv"})
        full = (td / "out/paper.md").read_text()
        said, problems = scan.check_repairs(td, (td / "work/paper_ocr.md").read_text(), full)
        assert not problems and full.count("charts/fig1.csv") == 1 and "A first rjver." in full, (problems, said, full)


def test_pgfplots_table_warning(td):
    """The table in Figure 2 combines seven axes and keeps only the first y of a step. Keep all pairs in the typed JSON."""
    P = clone("2612.07908", td)
    O = P / "out"
    man = json.loads((P / "work/manifest.json").read_text())
    pg = next(f["pgfplots"] for f in man["figures"] if f["id"] == "fig2")
    sizes = [len(s["points"]) for s in pg["series"]]
    distinct = [len({x for x, y in s["points"]}) for s in pg["series"]]
    assert (pg["n_axes"], len(sizes), sum(sizes), sum(sizes) - sum(distinct)) == (7, 14, 1560, 287)
    subprocess.run([PY, "-B", str(HARNESS / "assemble.py"), str(P)], check=True, capture_output=True)
    path = "figures/fig2.json"
    data = json.loads((O / path).read_text())
    assert all(data[k] == v for k, v in pg.items())
    assert data.get("table_status") == "unverified", "the shared labels and missing step values went unmarked"
    warning = data["table_warning"]
    assert all(t in warning for t in ("Unverified pgfplots table", "multiple axes", "repeated x", "first y"))
    part = (O / "parts/fig2_pgfplots.md").read_text()
    assert part in (O / "paper.md").read_text() and warning in part.split("|", 1)[0] and path in part
    assert warning not in without_explanations(part)
    pointer = next(l for l in (O / "paper.slim.md").read_text().splitlines() if "parts/fig2_pgfplots.md" in l)
    assert warning in pointer and path in pointer
    assert warning not in (O / "parts/fig1.md").read_text()

    def read(*args):
        return subprocess.check_output([PY, "-B", str(HARNESS / "cli.py"), "read", str(P), *args], text=True)

    figure = read("--figure", "2")
    assert warning in figure.split('"axis"', 1)[0] and (O / path).read_text() in figure
    assert warning in read("--part", "fig2_pgfplots") and warning in read("--slim")
    first = next(l for l in part.splitlines() if l.startswith("| "))
    hits = json.loads(read("--search", "^" + re.escape(first) + "$", "--json"))
    assert len(hits) == 1 and hits[0]["text"] == first and warning in hits[0]["table_warning"]
    assert warning in read("--section", hits[0]["section"])

    # The two series on the first axis share their x values. Only later panels repeat x within a series.
    from figsource import pgfplots_warning
    assert not pgfplots_warning({"series": pg["series"][:2]})
    assert "multiple axes" in pgfplots_warning({"n_axes": 2, "series": pg["series"][:4]})
    assert "repeated x" in pgfplots_warning({"series": pg["series"][6:10]})


def test_read_prints_chart_values(td):
    """`read --figure` prints the measured values with their source, says how many rows it left out, and names both files."""
    _measured_paper(td)
    f = td / "work/charts/fig2_raster.json"
    raster = json.loads(f.read_text())
    raster["panels"][0]["series"][0]["curves"] = [[[k / 60, k / 70] for k in range(500)]]          # on its axis, which is printed to 10
    f.write_text(json.dumps(raster))
    chart_values.main(td)
    (td / "out/parts").mkdir()
    (td / "out/parts/fig2.md").write_text("The note about fish.\n")
    read = lambda fid: subprocess.run([PY, str(HARNESS / "cli.py"), "read", str(td), "--figure", fid], capture_output=True, text=True)
    out = read("2").stdout
    assert out.startswith("The note about fish.\n\n\n--- chart values of fig2: 2 panels, 503 values (501 from pixels, 2 read by a model), 1 withheld because the readings of the model differ (both stand in the row) ---"), out[:600]
    assert str(td / "out/charts/fig2.csv") in out and str(td / "out/charts/fig2.json") in out
    assert "How, read by a model: crop_read.py" in out and "How exact, from pixels" in out, out
    assert "Stock" not in out and "(12 of 500 rows, evenly spaced)" in out and "16 of 504 rows are printed here" in out, out
    assert len(out.splitlines()) < 100
    assert "Unverified line joins" in next(line for line in out.splitlines() if "500 values" in line)
    assert "Unverified" in next(line for line in out.splitlines() if "1 withheld (two readings" in line)
    # A failed measurement can leave even a current export in place. Reading must leave both files intact.
    files = list((td / "out/charts").glob("fig2.*"))
    original = [f.read_bytes() for f in files]
    error = td / "work/stage_errors.json"
    error.write_text(json.dumps([{"stage": "4b raster charts", "error": "KeyboardInterrupt"}]))
    interrupted = read("2").stdout
    assert "earlier run" in next(line for line in interrupted.splitlines() if "500 values" in line)
    assert [f.read_bytes() for f in files] == original
    error.unlink()
    assert read("2").stdout == out
    # a line that runs out of its axis (to 71 on numbers that end at 10 and 100): what lies beyond is counted and named, not published
    raster["panels"][0]["series"][0]["curves"] = [[[k / 10, k / 7] for k in range(500)]]
    keep = {n: (td / f"out/charts/fig2.{n}").read_text() for n in ("csv", "json")}
    f.write_text(json.dumps(raster))
    chart_values.main(td)
    beyond = read("2").stdout
    assert "347 values beyond the numbers of the x axis" in beyond and "156 values (154 from pixels, 2 read by a model), 1 withheld" in beyond, beyond[:900]
    for n, t in keep.items():
        (td / f"out/charts/fig2.{n}").write_text(t)
    (td / "out/charts/fig2.json").rename(td / "out/charts/unnumbered1.json")
    assert "503 values" in read("unnumbered1").stdout and read("7").returncode != 0
    # a figure without any file of its own, whose omission the report records: the reason, and no "not found"
    (td / "out/validation_report.md").write_text("# Validation report\n\n## 5b. Values measured in charts\n\n- Figure 8, panel 1: no values from the drawing: only one number is printed\n\n## 6. More\n")
    eight = read("8")
    assert eight.returncode == 0 and "only one number is printed" in eight.stdout and "not found" not in eight.stderr + eight.stdout, (eight.stdout, eight.stderr)
    assert read("9").returncode != 0 and "not found" in read("9").stderr


def test_scaled_pictures_give_their_memory_back(td):
    """Every picture of a paper is enlarged for the OCR. PyMuPDF's own call kept each enlarged copy until the program ended."""
    import numpy as np
    import raster_chart
    status = pathlib.Path("/proc/self/statm")
    a = (np.arange(900 * 1200 * 3) % 251).astype(np.uint8)
    pix = pymupdf.Pixmap(pymupdf.csRGB, 1200, 900, a.tobytes(), 0)
    assert raster_chart.scaled(pix, 600, 450).samples == pymupdf.Pixmap(pix, 600, 450, None).samples, "the same pixels as before"
    if not status.exists():
        return                       # only Linux tells a program its size this way
    size = lambda: int(status.read_text().split()[1]) * 4096 / 1e6
    raster_chart.scaled(pix, 1800, 1350)
    was = size()
    for _ in range(40):
        raster_chart.scaled(pix, 1800, 1350)
    assert size() - was < 60, f"{size() - was:.0f} MB left behind by 40 pictures of 7 MB"


def test_a_figure_named_like_our_own_files(td):
    """foo_raster.pdf and fig1_reading.pdf are measured under names of their own: what a stage found in an image, or a model read, stays."""
    man = {"src_root": "raw/src", "figures": [{"id": "fig1", "number": "1", "sources": ["foo_raster.pdf"]}, {"id": "fig2", "number": "2", "sources": ["fig1_reading.pdf"]}]}
    for d in ("work/charts", "raw/src"):
        (td / d).mkdir(parents=True)
    for name in ("foo_raster", "fig1_reading"):
        _plot(td / f"raw/src/{name}.pdf", lambda page, X, Y: [page.draw_circle((X(x), Y(y)), 3, color=None, fill=(1, 0, 0)) for x, y in ((1, 10), (3, 30), (5, 20))])
        (td / f"work/charts/{name}.json").write_text('{"ours": 1}')
    (td / "work/manifest.json").write_text(json.dumps(man))
    chart_points.paper_mode(td)
    assert all(json.loads((td / f"work/charts/{n}.json").read_text()) == {"ours": 1} for n in ("foo_raster", "fig1_reading"))
    chart_values.main(td)
    assert len(_chart_rows(td, "fig1")) == 3 and len(_chart_rows(td, "fig2")) == 3, "and the figures have their values"


def test_a_measurement_that_stops_leaves_no_old_file(td):
    """2001.08361 Figure 8: one of its two files has a hole in its table of objects, which the test for hatching ran into. The measurement stopped, the file of an earlier run stayed in work/charts/ and was
    published as if it were current. Such a file is measured now; and when a measurement does stop, the old numbers go, and the report and the CSV of the figure say so."""
    for d in ("work/charts", "raw/src"):
        (td / d).mkdir(parents=True)
    dots = lambda page, X, Y: [page.draw_circle((X(x), Y(y)), 3, color=None, fill=(1, 0, 0)) for x, y in ((1, 10), (3, 30), (5, 20))]
    for name in ("sound", "hole"):
        _plot(td / f"raw/src/{name}.pdf", dots)
    # leave one object out of the table: "xref 0 N" becomes two sections
    f = td / "raw/src/hole.pdf"
    doc = pymupdf.open(f)
    x = doc.get_new_xref()
    doc.update_object(x, "<</A 1>>"), doc.update_object(doc.get_new_xref(), "<</B 1>>")
    data = doc.tobytes()
    at = data.rfind(b"\nxref\n") + 1
    head, first, *lines = data[at:].split(b"\n")
    n = int(first.split()[1])
    f.write_bytes(data[:at] + b"\n".join([head, b"0 %d" % x, *lines[:x], b"%d %d" % (x + 1, n - x - 1), *lines[x + 1:]]))
    try:
        pymupdf.open(f).xref_object(x)
        raise AssertionError("the file of this test has no hole")
    except RuntimeError:
        pass
    man = {"src_root": "raw/src", "figures": [{"id": "fig1", "number": "1", "sources": ["sound.pdf", "hole.pdf"]}]}
    (td / "work/manifest.json").write_text(json.dumps(man))
    chart_points.paper_mode(td), chart_values.main(td)
    assert len(_chart_rows(td, "fig1")) == 6, _chart_rows(td, "fig1")
    whole = chart_points.analyse
    try:
        def stops(path, caption=""):
            if "hole" in path:
                raise RuntimeError("no such object in /fixture-root/somebody")
            return whole(path, caption)
        chart_points.analyse = stops
        chart_points.paper_mode(td), chart_values.main(td)
    finally:
        chart_points.analyse = whole
    rows = _chart_rows(td, "fig1")
    assert len(rows) == 3 and "stopped with an error" in rows[0]["panel_left_out"] and "somebody" not in (td / "out/charts/fig1.csv").read_text() + (td / "work/charts/hole.json").read_text(), rows
    assert len(json.loads((td / "work/charts/hole.json").read_text())["panels"][0]["markers"]) == 3 and "work/charts/hole.json" in rows[0]["panel_left_out"], "what the earlier run measured stays in the work folder"


def test_numbers_of_an_earlier_run_are_not_published_as_new(td):
    """An independent review: when a source file is gone, when the caption of a figure drawn in the LaTeX is not found, or when the image stage skips or fails a figure, the ordinary run left the file of an earlier
    run in work/charts/ and published it again. It stays there, with the reason, and the CSV, the JSON, the report and read say that it is not given. Control: what is measured again is given."""
    import raster_chart
    for d in ("work/charts", "raw/src"):
        (td / d).mkdir(parents=True)
    dots = lambda page, X, Y: [page.draw_circle((X(x), Y(y)), 3, color=None, fill=(1, 0, 0)) for x, y in ((1, 10), (3, 30), (5, 20))]
    for name in ("one", "two", "three"):
        _plot(td / f"raw/src/{name}.pdf", dots)
    pymupdf.open(td / "raw/src/one.pdf").save(td / "raw/paper.pdf")          # a PDF without any caption
    figs = [{"id": "fig1", "number": "1", "sources": ["one.pdf", "two.pdf"]}, {"id": "fig2", "number": "2", "sources": ["three.pdf"]}, {"id": "fig3", "number": "3", "sources": [], "drawn_in_tex": True},
            {"id": "fig4", "number": "4", "sources": ["photo.png"]}]
    (td / "work/manifest.json").write_text(json.dumps({"src_root": "raw/src", "figures": figs}))
    chart_points.paper_mode(td)
    shutil.copy(td / "work/charts/three.json", td / "work/charts/fig3.json")
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    raster = {"figure": "fig4", "panels": [{"panel": 1, "x_axis": axis([0, 10, 20]), "y_axis": axis([2, 1, 0]), "plot_box_px": [0, 0, 40, 40], "series": [{"color": "#ff0000", "curves": [], "markers": [
        {"x": 5.0, "y": 1.0, "px": [1, 1]}]}]}]}
    (td / "work/charts/fig4_raster.json").write_text(json.dumps(raster))
    pt = {"x": 5, "y": 1.0, "runs": [1.0, 1.0], "status": "runs agree"}
    (td / "work/charts/fig4_reading.json").write_text(json.dumps({"figure": "fig4", "name": "fig4", "panels": [{"panel": 1, "runs": 2, "series": [{"name": "A", "colour": "red", "style": "solid", "points": [pt]}]}]}))
    chart_values.main(td)
    before = {f"fig{k}": len(_chart_rows(td, f"fig{k}")) for k in (1, 2, 3, 4)}
    assert before == {"fig1": 6, "fig2": 3, "fig3": 3, "fig4": 2}, before
    old = {n: json.loads((td / f"work/charts/{n}.json").read_text()) for n in ("two", "three", "fig3", "fig4_raster")}
    (td / "raw/src/two.pdf").unlink(), (td / "raw/src/three.pdf").unlink()
    for _ in range(2):                                   # the second run finds what the first one left
        chart_points.paper_mode(td)
        subprocess.run([PY, str(HARNESS / "raster_chart.py"), "--paper", str(td)], check=True, capture_output=True)
        chart_values.main(td)
        rows = _chart_rows(td, "fig1")
        assert len(rows) == 3 and "its file is not in the paper's folder" in rows[0]["panel_left_out"] and "work/charts/two.json" in rows[0]["panel_left_out"], rows
        assert not (td / "out/charts/fig2.csv").exists() and not (td / "out/charts/fig3.csv").exists(), sorted(p.name for p in (td / "out/charts").iterdir())
        four = _chart_rows(td, "fig4")
        assert [r["how_obtained"] for r in four] == ["read by a model"] and "no image of it was found to measure" in four[0]["panel_left_out"], four
        said = "\n".join(chart_values.report(td, td / "out", json.loads((td / "work/manifest.json").read_text()))[0])
        assert all(w in said for w in ("its file is not in the paper's folder", "its caption was not found in the PDF", "no image of it was found to measure")), said
        now = {n: json.loads((td / f"work/charts/{n}.json").read_text()) for n in old}
        assert all({k: v for k, v in now[n].items() if k != "stale"} == old[n] and now[n]["stale"] for n in old), "the old numbers stay in the work folder"
    _plot(td / "raw/src/two.pdf", dots)                  # the file is there again: measured, and given
    chart_points.paper_mode(td), chart_values.main(td)
    assert len(_chart_rows(td, "fig1")) == 6 and "stale" not in json.loads((td / "work/charts/two.json").read_text())
    # A whole-stage interruption leaves no per-file stale flag. Preserve the six values with an explicit caution.
    errors = td / "work/stage_errors.json"
    errors.write_text(json.dumps([{"stage": "4 chart points", "error": "KeyboardInterrupt"}]))
    chart_values.main(td)
    rows = _chart_rows(td, "fig1")
    assert len(rows) == 6 and all("Unverified" in r["note"] and "earlier run" in r["note"] for r in rows)
    assert "earlier run" in (td / "out/charts/fig1.json").read_text()
    assert all("earlier run" not in r["note"] for r in _chart_rows(td, "fig4"))
    errors.unlink()
    chart_values.main(td)
    assert all("earlier run" not in r["note"] for r in _chart_rows(td, "fig1"))


def test_pale_edges_of_a_line_are_no_marks(td):
    """2611.32326 Figure 6: along the edges of a dark blue line an image has pale blue pixels, and 17 of them were given as marks. The 25 dots of the line are its marks. Control: real pale dots beside the line, and
    the same pale dots without any dark ink."""
    import numpy as np
    import raster_chart
    dark, pale = (54, 120, 203), (168, 211, 255)

    def picture(line, dots):
        arr = np.full((200, 300, 3), 255, np.uint8)
        px = []
        if line:
            for x in range(20, 280):                     # a steep line with an edge of one or two pale pixels
                y = 150 - x // 3
                arr[y - 2:y + 3, x] = dark
                if x % 9 < 2:
                    arr[y - 3, x], arr[y + 3, x] = pale, pale
                    px.append([x + 0.0, y - 3.0])
        for x, y in dots:
            arr[y - 3:y + 4, x - 3:x + 4] = pale
            px.append([x + 0.0, y + 0.0])
        series = [{"color": "#a8d3ff", "markers": [{"x": 0, "y": 0, "px": p} for p in px]}]
        if line:
            series.append({"color": "#3678cb", "markers": [{"x": 0, "y": 0, "px": [100.0, 117.0]}]})
        raster_chart.edges_are_no_marks(arr, series)
        return series
    s = picture(True, [])
    assert not s[0]["markers"] and s[0]["edge_dots"] > 40 and len(s[1]["markers"]) == 1, s
    real = [(50, 40), (90, 124), (200, 170)]              # one of them touches the line
    for line in (True, False):
        s = picture(line, real)
        assert [tuple(int(v) for v in m["px"]) for m in s[0]["markers"]][-3:] == real and len(s[0]["markers"]) == 3, (line, s)
    # 2611.31536 Figure 5: a small spot where pale points overlap, 4 pixels from a dark mark, is ink of its own; its note says what is not known. A strip of 14 by 1 pixels is an edge
    arr = np.full((60, 60, 3), 255, np.uint8)
    arr[20:32, 30:42], arr[24:28, 23:26], arr[45, 20:34], arr[46:50, 20:34] = dark, pale, pale, dark
    series = [{"color": "#a8d3ff", "markers": [{"x": 1, "y": 1, "px": [24.0, 26.0]}, {"x": 2, "y": 2, "px": [27.0, 45.0]}]}, {"color": "#3678cb", "markers": []}]
    raster_chart.edges_are_no_marks(arr, series)
    assert [m["x"] for m in series[0]["markers"]] == [1] and series[0]["edge_dots"] == 1 and "several points that overlap" in series[0]["markers"][0]["note"], series
    # the edge as a line, and a pale line of its own: scales of 2 units for a pixel in x, and of -1 with 200 at the top in y
    arr = np.full((200, 300, 3), 255, np.uint8)
    for x in range(20, 280):
        y = 150 - x // 3
        arr[y - 2:y + 3, x], arr[y - 3, x], arr[30:33, x] = dark, pale, pale
    X, Y = {"a": 2, "b": 0}, {"a": -1, "b": 200}
    edge, own = [[2 * x, 200 - (147 - x // 3)] for x in range(20, 280, 10)], [[2 * x, 200 - 31] for x in range(20, 280, 10)]
    series = [{"color": "#a8d3ff", "markers": [], "curves": [edge, own]}, {"color": "#3678cb", "markers": [], "curves": [own]}]
    raster_chart.edges_are_no_marks(arr, series, X, Y)
    assert series[0]["curves"] == [own] and series[0]["edge_lines"] == 1 and series[1]["curves"] == [own], series
    # 2611.32084 Figure S7: a real line in a paler blue, 3 pixels wide, that runs right beside the dark one
    for x in range(20, 280):
        y = 150 - x // 3
        arr[y - 5:y - 2, x] = pale
    beside = [[2 * x, 200 - (146 - x // 3)] for x in range(20, 280, 10)]
    series = [{"color": "#a8d3ff", "markers": [], "curves": [beside]}, {"color": "#3678cb", "markers": [], "curves": []}]
    raster_chart.edges_are_no_marks(arr, series, X, Y)
    assert series[0]["curves"] == [beside] and "edge_lines" not in series[0], series
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    raster = {"figure": "fig1", "panels": [{"panel": 1, "x_axis": axis([0, 10, 20]), "y_axis": axis([2, 1, 0]), "plot_box_px": [0, 0, 40, 40], "series": [
        {"color": "#3678cb", "curves": [], "markers": [{"x": 5.0, "y": 1.0, "px": [1, 1]}]}, {"color": "#a8d3ff", "curves": [], "markers": [], "edge_dots": 17}]}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]})), (td / "work/charts/fig1_raster.json").write_text(json.dumps(raster))
    chart_values.main(td)
    rows = _chart_rows(td, "fig1")
    assert len(rows) == 1 and "17 pale pieces without a solid spot" in rows[0]["panel_left_out"], rows
    assert "Unverified" in rows[0]["note"] and "overlap" in rows[0]["note"]
    report, failures = chart_values.report(td, td / "out", json.loads((td / "work/manifest.json").read_text()))
    assert not failures and any("Panel 1, 1 row from pixels. Unverified image marks" in line for line in report), report


def test_the_pdf_route_with_an_image(td):
    """2611.33634: a figure of the PDF route that is an image has no drawing to look for. A file without the fields that the validator reads was written for it, and the whole run stopped in the last stage.
    The same fields are there when a measurement stops."""
    P = td / "paper"
    (P / "raw").mkdir(parents=True)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 240, 160))
    pix.clear_with(200)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Rivers in spring", fontsize=16)
    for k in range(9):
        page.insert_text((72, 120 + 14 * k), f"In week {k + 1} the gauge at the weir stood at {20 + 3 * k} and the boats went out as before.", fontsize=10)
    page.insert_image((140, 280, 380, 440), pixmap=pix)
    page.insert_text((140, 456), "Figure 1. The weir seen from the bridge on the first day.", fontsize=9)
    for k in range(9):
        page.insert_text((72, 490 + 14 * k), f"In month {k + 1} the reader counted {40 + 2 * k} boats, and the list was closed at noon.", fontsize=10)
    doc.save(P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "local", "title": "Rivers in spring", "authors": []}))
    with contextlib.redirect_stdout(io.StringIO()):
        res = cli_mod.run_pipeline(str(P), route="pdf", ocr="off", quiet=True)
    man = json.loads((P / "work/manifest.json").read_text())
    assert len(man["figures"]) == 1 and res["stopped_in"] is None, (man["figures"], res["stopped_in"])
    # the figure as the PDF route has it in that paper: with a number, whose caption is not found in the form the drawing stage looks for, and no source file
    man["figures"][0]["number"] = "9"
    (P / "work/manifest.json").write_text(json.dumps(man))
    fid = man["figures"][0]["id"]
    chart_points.paper_mode(P)

    def validated():
        cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True)
        return "Traceback" not in cp.stderr and "Verdict" in cp.stdout, cp.stderr[-600:]
    assert validated()[0], validated()
    assert not (P / f"work/charts/{fid}.json").exists(), "nothing is written for a figure that has no drawing"
    chart_points.not_measured(P / f"work/charts/{fid}.json", f"{fid}.pdf", "its measurement stopped with an error (ValueError)")
    assert validated()[0], validated()


def test_a_measurement_beside_two_readings(td):
    """2611.33634 Figure S2: the model read 0 and 91.7, and the pixels gave 83.36. The row has no value, and its note said that the measurement differs by 37.5%: from 45.85, the middle of the two, which is
    given nowhere. It lies 83.36 from the one and 8.34 from the other. Files written now, and older ones that are published again. Controls: a value that both runs gave and the pixels do not, and one that all
    three agree on. Whether the measurement is in the file is told by its value: a line can be measured in several pieces."""
    import crop_read
    runs = [{"series": [{"name": "A", "colour": "grey", "style": "markers", "points": [[1, a], [2, 40.0], [3, 60.0], *([k, 5.0 * k] for k in range(4, 12))]}]} for a in (0.0, 91.7)]
    axis = lambda ticks: {"units_per_pixel": 0.1, "max_tick_residual": 0.0, "ticks": [[t, 10 * k] for k, t in enumerate(ticks)]}
    dots = lambda ys: [{"x": float(k + 1), "y": y, "px": [10 * k, 5]} for k, y in enumerate(ys)]
    panel = {"panel": 1, "x_axis": axis([0, 6, 12]), "y_axis": axis([100, 50, 0]), "plot_box_px": [0, 0, 40, 40], "series": [{"color": "#868686", "curves": [], "markers": dots([83.36, 48.0, 60.0, *(5.0 * k for k in range(4, 12))]), "bars": []}]}
    said = crop_read.against_readings(83.36, [0.0, 91.7], 100.0)
    assert "83.36 (83.4% of the axis span of 100) from the reading 0" in said and "8.34 (8.3% of the axis span of 100) from the reading 91.7" in said, said
    fresh = crop_read.compare_panel(runs, panel)[0][0]["points"]
    assert [q["runs"] for q in fresh[:3]] == [[0, 91.7], [40, 40], [60, 60]] and fresh[0]["pixel"] == 83.36, fresh
    assert said in fresh[0]["why"] and not any("37.5%" in w for w in fresh[0]["why"]) and fresh[1]["why"] == ["pixel measurement 48 differs by 8.0% of the y span"] and fresh[2]["status"] == "confirmed", fresh
    old = json.loads(json.dumps(fresh))
    old[0]["why"] = ["runs differ by 91.7% of the y span", "pixel measurement 83.36 differs by 37.5% of the y span"]
    assert old[0]["y"] == 45.85
    (td / "work/charts").mkdir(parents=True)
    (td / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}))
    for points in (fresh, old):
        for track, there in (("#868686 markers", True), (["#868686 curve 0", "#868686 curve 1"], True), ("#868686 markers", False)):
            shown = {**panel, "series": [{**panel["series"][0], "markers": panel["series"][0]["markers"] if there else dots([k + 0.5 for k in range(11)])}]}
            (td / "work/charts/fig1_raster.json").write_text(json.dumps({"figure": "fig1", "panels": [shown]}))
            (td / "work/charts/fig1_reading.json").write_text(json.dumps({"figure": "fig1", "name": "fig1", "panels": [{"panel": 1, "runs": 2, "y_span": 100.0, "x_span": 12.0, "series": [
                {"name": "A", "colour": "grey", "style": "markers", "pixel_track": track, "points": points}]}]}))
            chart_values.main(td)
            rows = [r for r in _chart_rows(td, "fig1") if r["how_obtained"] == "read by a model"]
            first, second, third = rows[:3]
            assert first["y"] == "" and first["readings"] == "0; 91.7" and said in first["note"] and "37.5" not in first["note"] and first["note"].count("pixel measurement") == 1, first
            assert ("the pixel rows of this plot show that measurement" if there else "that measurement is not in this file") in first["note"], (there, track, first)
            assert float(second["y"]) == 40 and "pixel measurement 48 differs by 8.0% of the y span" in second["note"] and ("not in this file" in second["note"]) != there, (there, second)
            assert float(third["y"]) == 60 and third["agreement"] == "confirmed" and ("not in this file" in third["note"]) != there and "pixel measurement 60" not in third["note"], (there, third)
            text = (td / "out/charts/fig1.json").read_text()
            shown_ = chart_values.text(json.loads(text), "a.csv", "a.json")          # what "read --figure" prints
            assert all(said in t and "37.5" not in t and "45.85" not in t for t in (text, shown_, (td / "out/charts/fig1.csv").read_text())), shown_[:900]
            assert "Unverified" in first["note"] and "Unverified" in next(line for line in shown_.splitlines() if "1 withheld (two readings" in line)
            # The same disagreement in an existing export, read directly without republishing the work file.
            saved = json.loads(text)
            series = saved["panels"][0]["measurements"][-1]["series"][0]
            series.pop("warnings", None)
            series["points"][0]["note"] = "; ".join(old[0]["why"])
            before = json.dumps(saved)
            direct = chart_values.text(saved, "a.csv", "a.json")
            assert "midpoint" in next(line for line in direct.splitlines() if "1 withheld (two readings" in line), direct
            sample = next(line for line in direct.splitlines() if "0; 91.7" in line)
            assert "Unverified" in sample and "midpoint" in sample and "83.36" in sample and json.dumps(saved) == before
            assert "8.34 from the reading 91.7" in sample and "37.5%" not in sample
            assert "midpoint" not in next(line for line in direct.splitlines() if "pixel measurement 48 differs" in line)


def test_a_measured_line_is_not_joined_across_a_bend(td):
    """2611.32326 Figure 6: between two samples of a line the image has a peak, and the CSV gave the two points one after the other, with nothing between them: a reader who joins them reads 50 for 59. They are two
    segments now, with the reason at both. 2611.32084 Figure S3: a mark covers the line. Controls: a straight line, and a dashed one with another line of its colour far below, stay whole."""
    import numpy as np
    import crop_read
    import raster_chart
    h, w = 200, 400
    ink, other = np.zeros((h, w), bool), np.zeros((h, w), bool)

    def stroke(mask, pts):
        for (a, b), (c, d) in zip(pts, pts[1:]):
            for x in range(a, c + 1):
                y = round(b + (d - b) * (x - a) / (c - a))
                mask[y - 1:y + 2, x] = True
    stroke(ink, [(0, 100), (100, 100), (150, 40), (200, 100), (399, 100)])
    track = [(x, 100) for x in range(0, 101, 20)] + [(x, 100) for x in range(200, 400, 20)]
    assert raster_chart.unjoined(track, ink, other, 20) == [[5, "bends"]]
    straight = np.zeros((h, w), bool)
    stroke(straight, [(0, 100), (399, 100)])
    assert raster_chart.unjoined(track, straight, other, 20) == []
    covered = straight.copy()
    covered[90:111, 120:181], other[90:111, 120:181] = False, True
    assert raster_chart.unjoined(track, covered, other, 20) == [[5, "covered"]]
    dashed = np.zeros((h, w), bool)
    for a in range(0, 400, 24):
        dashed[99:102, a:a + 14] = True
    dashed[159:162] = True                               # another line of this colour
    assert raster_chart.unjoined([(x, 100) for x in range(0, 400, 20)], dashed, other, 20) == []
    blank = straight.copy()
    blank[:, 105:195] = False
    assert raster_chart.unjoined(track, blank, np.zeros((h, w), bool), 20) == [[5, "blank"]]

    # what a reader gets
    axis = lambda ticks: {"units_per_pixel": 1.0, "max_tick_residual": 0.0, "ticks": [[t, 100 * k] for k, t in enumerate(ticks)]}
    curve = [[float(x), 100.0] for x, _ in track]
    raster = lambda **more: {"figure": "fig1", "panels": [{"panel": 1, "x_axis": axis([0, 100, 200, 300, 400]), "y_axis": axis([200, 100, 0]), "plot_box_px": [0, 0, 400, 200], "series": [
        {"color": "#3678cb", "markers": [], "curves": [curve], **more}]}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": "1", "caption": "", "sources": ["a.png"]}]}))
    for more, why in (({"curve_gaps": [[[5, "bends"]]]}, "the image has the line elsewhere than on the straight connection"), ({"curve_gaps": [[[5, "covered"]]]}, "something else lies over the line"),
                      ({"curve_gaps": [[]]}, None), ({}, "the line was not measured")):
        (td / "work/charts/fig1_raster.json").write_text(json.dumps(raster(**more)))
        chart_values.main(td)
        rows = _chart_rows(td, "fig1")
        assert len(rows) == 16 and [r["segment"] for r in rows] == ["1"] * 6 + (["2"] if why else ["1"]) * 10, (more, [r["segment"] for r in rows])
        said = [k for k, r in enumerate(rows) if "not joined" in r["note"]]
        assert said == ([5, 6] if why else []) and all(why in rows[k]["note"] for k in said), (more, rows[5], rows[6])
        text = chart_values.text(json.loads((td / "out/charts/fig1.json").read_text()), "a.csv", "a.json")
        assert ("not joined" in text) == bool(why), text[:900]
        assert all("Unverified line joins" in r["note"] for r in rows)
        assert "switch curves" in (td / "out/charts/fig1.json").read_text()
        assert "miss a bend" in next(line for line in text.splitlines() if "16 values" in line and ", line: " in line)
        assert "12 of 16 rows" in text
    # the comparison of a reading with the pixels does not read the straight connection either
    panel = raster(curve_gaps=[[[5, "bends"]]])["panels"][0]
    track_ = crop_read._pixel_tracks(panel)[0]
    assert crop_read._pixel_value("curve", track_[2], 150.0, 4000.0) is None and crop_read._pixel_value("curve", track_[2], 90.0, 4000.0) == 100.0 and crop_read._pixel_value("curve", track_[2], 100.0, 4000.0) == 100.0


def test_words_of_a_paper_are_no_formula_and_no_markup(td):
    """A cell that a spreadsheet would run, and a title with a tag or a link in it. Printed numbers stay numbers, and the JSON keeps the words as they are."""
    evil = '=HYPERLINK("https://example.org","x")'
    fig = {"panels": [{"panel": 1, "name": evil, "measurements": [{"how_obtained": "from the drawing", "axes": {"x": {"label": "@SUM(A1)"}, "y": {"label": "-rate"}}, "series": [
        {"name": "+pol", "colour": None, "mark": "bar", "points": [{"category": "-5", "y": -1.5}, {"category": "-1e-3", "y": 2.0}, {"category": "\t=1", "y": 3.0}]}]}]}]}
    got = list(csv.DictReader(io.StringIO(chart_values.as_csv(fig))))
    assert [r["category"] for r in got] == ["-5", "-1e-3", "'\t=1"] and got[0]["y"] == "-1.5", got
    assert (got[0]["panel_name"], got[0]["series"], got[0]["x_label"], got[0]["y_label"]) == ("'" + evil, "'+pol", "'@SUM(A1)", "'-rate"), got[0]
    man = _measured_paper(td)
    chart_values.main(td)
    figs, keep = chart_values.build(td, man), chart_values.build
    title = "<img src=x onerror=alert(1)> [a](https://example.org)"
    for v in figs.values():
        for q in v["panels_without_values"]:
            q["name"] = title
    chart_values.build = lambda *a: figs
    try:
        said = "\n".join(chart_values.report(td, td / "out", man)[0])
    finally:
        chart_values.build = keep
    escaped = r"\<img src=x onerror=alert(1)> [a\](https&#58;//example.org)"
    assert said.count("onerror") == said.count("<img") == said.count(escaped) == 2 and "](https://" not in said, said
    for panel in (2, 3):
        assert f"Figure 2, panel {panel} ({escaped}): no values" in said, said
    if can_run(shutil.which("pandoc"), "plain text of chart panel titles", "pandoc is not installed"):
        import judge
        assert judge.works(said, addresses=False) == [], said
        assert judge._said(judge.tree(said)).count(title) == 2, said


def test_numbers_are_the_same_on_every_computer(td):
    """Ten digits and no -0.0: the digits behind them differ between a Mac and Linux."""
    a, b = ({"panels": [{"points": [{"x": x, "y": -1e-300 * 0}], "n": 3, "ok": True}]} for x in (0.12345678901234567, 0.12345678901234121))
    assert chart_values.tidy(a) == chart_values.tidy(b) == {"panels": [{"points": [{"x": 0.123456789, "y": 0.0}], "n": 3, "ok": True}]}
    assert str(chart_values.tidy(-0.0)) == "0.0" and chart_values.tidy(-1234.5) == -1234.5 and chart_values.tidy(1e-30) == 1e-30


def test_tick_labels_that_nearly_touch(td):
    """q-bio/0407025: the numbers of an axis stand so close that the text layer gives them as one. A long number stays one."""
    def page_with(numbers, turn, gap=0.12):
        page = pymupdf.open().new_page(width=400, height=400)
        at = 30.0
        for v in numbers:
            page.insert_text((at, 200) if not turn else (200, 400 - at), v, fontsize=10, rotate=90 if turn else 0)
            at += pymupdf.get_text_length(v, fontsize=10) + 10 * gap
        return chart_points._text_blocks(page)
    ticks = [str(v) for v in range(9900, 10301, 50)]
    for turn in (False, True):
        assert "9900 9950 10000 10050 10100 10150 10200 10250 10300" in " ".join(b["text"] for b in page_with(ticks, turn)).replace("\n", " "), page_with(ticks, turn)
        assert any(b["text"] == "123456789012" for b in page_with(["123456789012"], turn))
        for gap in (0.012, 0.0):          # no gap to see: each number is a text command of its own (hosted first run, arndt2.eps: turned by 90 degrees)
            assert "9900 9950 10000 10050 10100 10150 10200 10250 10300" in " ".join(b["text"] for b in page_with(ticks, turn, gap)).replace("\n", " "), (gap, page_with(ticks, turn, gap))
        one = page_with(["".join(ticks[2:])], turn)          # one command for all digits: no evidence, so nothing is split, and it is marked
        assert [b["text"] for b in one] == ["".join(ticks[2:])] and one[0]["digits_in_a_row"] and not any(b.get("digits_in_a_row") for b in page_with(ticks, turn)), one
        assert "10 7 99 4123 5" not in " ".join(b["text"] for b in page_with(["10", "7", "99", "4123", "5"], turn)), "no even steps"

    # The EPS conversion stores the ticks on their sides, with no PDF rotation flag. Only the TeX turns the picture upright.
    from test_chart_drawings import BOX, UP, Plot
    src, build, out = td / "raw/src", td / "build", td / "out"
    src.mkdir(parents=True)
    build.mkdir()
    times = list(map(int, ticks))
    fig = r"\begin{figure}\includegraphics[%s]{%s}\caption{%s}\end{figure}" + "\n"
    angle = "angle=-90,scale=0.4"
    captions = ["Key to the fish.", "Fish at the first gauge.", "Fish at the second gauge.", "Fish at the last gauge.", "Fish."]
    body = fig % (angle, "key.pdf", captions[0])
    key, published = pymupdf.open(), pymupdf.open()
    key.new_page(width=300, height=460).insert_text((150, 300), "key.pdf", rotate=90)
    key.save(src / "key.pdf")
    published.new_page().insert_text((60, 80), "See Figure 2 and Figure 4.")
    sheet = published.new_page()
    sheet.show_pdf_page(pymupdf.Rect(50, 50, 510, 350), key, 0, rotate=-90)
    sheet.insert_text((60, 375), "Figure 1: " + captions[0])
    expected = {}
    for k, (xs, ys) in enumerate([(times, list(range(10, 83, 12))), (times, [10, 30, 90]), (times[1:-1], [10, 30, 50, 70, 90])], 2):
        # Two linear scales and one logarithmic scale whose numbers have no tick marks.
        upright, turned = pymupdf.open(), pymupdf.open()
        page = upright.new_page(width=460, height=300)
        page.draw_rect(BOX)
        if k == 3:
            plot = Plot(page, BOX, xs, [], ylim=(ys[0], ys[-1]), ylog=True, frame=False)
            for y in ys:
                plot.text(str(y), BOX[0] - 7, plot.Y(y) + 3, "end")
        else:
            plot = Plot(page, BOX, xs, ys, frame=False)
        points = [(xs[i * (len(xs) - 1) // UP[-1][0]], count) for i, count in UP]
        plot.line(points)
        expected[k] = xs, ys, points
        other = turned.new_page(width=300, height=460)
        other.show_pdf_page(other.rect, upright, 0, rotate=90)
        (src / f"plot{k}.eps").write_text("%!PS-Adobe-3.0 EPSF-3.0\n")
        turned.save(build / f"plot{k}-eps-converted-to.pdf")
        body += fig % (angle, f"plot{k}.eps", captions[k - 1])
        if k != 4:
            sheet = published.new_page()
        y = 430 if k == 4 else 50
        sheet.show_pdf_page(pymupdf.Rect(50, y, 510, y + 300), upright, 0)
        sheet.insert_text((60, y + 325), f"Figure {k}: " + captions[k - 1])
        if k == 2:
            upright.save(src / "upright.pdf")
    published.save(td / "raw/paper.pdf")
    (td / "raw/metadata.json").write_text(json.dumps({"id": "x", "title": "Fish"}))
    body += fig % ("scale=0.4", "upright.pdf", captions[-1])
    man, _ = _prepared(td, "\\begin{document}\n" + body + "\\end{document}\n", [])
    vectors = [src / f["source_file"] for f in man["figures"]]
    saved = [v.read_bytes() for v in vectors]
    chart_points.paper_mode(td)
    subprocess.run([PY, "-B", str(HARNESS / "assemble.py"), str(td)], check=True, capture_output=True)
    original = (out / "paper.md").read_text()
    chart_values.main(td)
    report, failures = chart_values.report(td, out, man)
    assert not failures, report
    preview = lambda k: subprocess.check_output([PY, "-B", str(HARNESS / "cli.py"), "read", str(td), "--figure", str(k)], text=True)
    # Compare every pixel with the independent raster of the stored drawing. A negative TeX turn goes clockwise.
    def pixels(image):
        pix = pymupdf.Pixmap(image)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    stored = [pixels(subprocess.check_output(["pdftoppm", "-png", "-r", "150", "-singlefile", str(v)])) for v in vectors]
    for k, raw in enumerate(stored, 1):
        image = pixels(str(out / f"figures/fig{k}.png"))
        assert np.array_equal(image, raw if k == 5 else raw[::-1].transpose(1, 0, 2)), (k, image.shape, raw.shape)
    assert saved == [v.read_bytes() for v in vectors]
    pages = ["2", "3", "4", "4", None]
    assert [f["page"] for f in man["figures"]] == pages
    warning = "Unverified axes and values. Measurements follow the stored drawing. The exported x and y axes may be reversed. Check the printed page."
    for k, (xs, ys, points) in expected.items():
        rows = _chart_rows(td, f"fig{k}")
        assert [(round(float(r["y"])), round(float(r["x"]))) for r in rows] == points, rows
        assert all(warning in r["note"] for r in rows), rows[0]
        assert chart_values.CUT in rows[0]["note"] and "no label was found" in rows[0]["panel_left_out"]
        data = json.loads((out / f"charts/fig{k}.json").read_text())
        measured, = data["panels"][0]["measurements"]
        assert data["orientation_warning"] == warning
        assert data["page"] == pages[k - 1]
        assert all(a["calibrated"] and a["orientation"] == "unverified" and a["warning"] == warning for a in measured["axes"].values())
        assert measured["axes"]["x"]["printed_ticks"] == ys[::-1] and measured["axes"]["y"]["printed_ticks"] == xs[::-1]
        assert measured["axes"]["x"]["scale"] == ("log10" if k == 3 else "linear")
        if k == 3:
            assert all("no tick marks" in r["note"] for r in rows)
        series, = measured["series"]
        assert warning in series["warnings"] and [p["note"] for p in series["points"]] == [r["note"] for r in rows]
        legacy = json.loads(json.dumps(data).replace(warning, chart_values.OLD_ROTATED_AXES))
        old = chart_values.text(legacy, "a.csv", "a.json")
        assert chart_values.OLD_ROTATED_AXES in old and warning not in old
        assert any(f"charts/fig{k}.csv" in header and warning in panel for header, panel in zip(report, report[1:]))
        rotated = preview(k)
        part = (out / f"parts/fig{k}.md").read_text()
        assert part in rotated and part.index(warning) < part.index("Text printed inside") and f"figures/fig{k}.png" in part
        for what in ("printed labels", ", line: "):
            line = next(l for l in rotated.splitlines() if what in l)
            assert line.index(warning) < line.index("x: " if what == "printed labels" else ", x "), line
    image = preview(1)
    assert "Unverified image orientation" in image and warning not in image and not (out / "charts/fig1.csv").exists()
    assert "omits" not in image and "page 2 of the PDF" in image
    assert any(chart_values.ROTATED_IMAGE in line and "Figure 1" in line for line in report)
    normal = _chart_rows(td, "fig5")
    assert warning not in preview(5) and not any(warning in r["note"] for r in normal)
    assert [(round(float(r["x"])), round(float(r["y"]))) for r in normal] == expected[2][2]
    # The turn belongs to the use. Even without that option, both rows of sideways ticks warn of the swap.
    figures = man["figures"]
    assert [f.get("quarter_turns") for f in figures] == [[0], [0], [0], [0], None]
    for f in (dict(figures[1], quarter_turns=[]), dict(figures[-1], quarter_turns=[0])):
        rows = list(chart_values.rows(chart_values.figure_values(td, man, f)))
        assert len(rows) == len(normal) and all(warning in r["note"] for r in rows)
    objects = json.loads((out / "index.json").read_text())["objects"]
    assert [o.get("orientation_warning") for o in objects if o["kind"] == "figure"] == [chart_values.ROTATED_IMAGE, warning, warning, warning, None]
    assert [o.get("page") for o in objects if o["kind"] == "figure"] == [2, 3, 4, 4, None]
    listing = subprocess.check_output([PY, "-B", str(HARNESS / "cli.py"), "read", str(td), "--index"], text=True)
    assert re.findall(r"figure (\d+) \(page (\d+) of the PDF\)", listing) == [(str(k), p) for k, p in enumerate(pages, 1) if p]
    for name in ("paper.md", "paper.slim.md"):
        shown = (out / name).read_text()
        assert shown.count(warning) == 3 and shown.count(chart_values.ROTATED_IMAGE) == 1, shown
        for k, page in enumerate(pages, 1):
            target = f"`figures/fig{k}.png` (" + (f"page {page} of the PDF" if page else "page not labelled in the source") + ")"
            assert shown.count(target) == 1, (target, shown)
            if page:
                assert target in (out / f"parts/fig{k}.md").read_text()
    evidence = lambda s: VALUES_LINK.sub("", without_explanations(s)).split()
    assert evidence((out / "paper.md").read_text()) == evidence(original)

    # Reuse the same vector. Sideways ticks, a doubled angle or an old unsigned flag cannot choose a direction.
    again = td / "reuse"
    (again / "raw/src").mkdir(parents=True)
    (again / "raw/src/plot.pdf").write_bytes(saved[1])
    shutil.copy(td / "raw/metadata.json", again / "raw")
    shutil.copy(td / "raw/paper.pdf", again / "raw")
    options = ["scale=1", "angle=+90.0", "angle=-90,angle=90", "angle=45", angle]
    uses = "".join(r"\includegraphics[%s]{plot.pdf}" % opt for opt in options)
    reuse, _ = _prepared(again, r"\begin{document}\begin{figure}" + uses + r"\caption{Fish.}\end{figure}\end{document}", [])
    assemble = [PY, "-B", str(HARNESS / "assemble.py"), str(again)]
    subprocess.run(assemble, check=True, capture_output=True)
    raw = stored[1]
    for name, want in zip(("fig1", "fig1_2", "fig1_3", "fig1_4", "fig1_5"),
                          (raw, raw[:, ::-1].transpose(1, 0, 2), raw, raw, raw[::-1].transpose(1, 0, 2))):
        assert np.array_equal(pixels(str(again / f"out/figures/{name}.png")), want), name
    del reuse["figures"][0]["preview_angles"]
    (again / "work/manifest.json").write_text(json.dumps(reuse))
    subprocess.run(assemble, check=True, capture_output=True)
    assert np.array_equal(pixels(str(again / "out/figures/fig1_2.png")), raw)

    # Only the measured, flagged drawings need an axis check, even when there is no saved report.
    notice = "The x and y axes may be reversed in the measured values for Figures 2, 3 and 4."
    read = lambda *args: subprocess.check_output([PY, "-B", str(HARNESS / "cli.py"), "read", str(td), *args], text=True)
    for option in ("--status", "--index"):
        shown = read(option)
        assert shown.count(notice) == 1 and "printed page" in shown, shown
        payload = json.loads(read(option, "--json"))
        assert payload["warnings"] == [notice], payload
        if option == "--index":
            assert payload["objects"] == objects
    import plain_words
    axes = plain_words.chart_warning(out, objects)
    head = plain_words.explain("PASS", [], 100, [], [], [], [], [], "papers/x", chart_warning=axes, warnings=["existing warning"])
    assert head.count("- " + notice) == 1 and "- existing warning" in head
    said = plain_words.from_report("\n".join(head))
    assert "You can use the text." in said and "You can use it." not in said and "printed page" in said and said.count(notice) == 1, said


def test_numbers_that_differ_in_the_last_digit(td):
    """A number of a quote supports a value that is written the same or rounded, however small or long it is, and no other one."""
    import numtrace
    ok = lambda claimed, source: numtrace.value_match(numtrace.parse(claimed)[0], numtrace.parse(source)[0])
    assert all(ok(*q) for q in (("40.12345679", "40.12345679"), ("40.12", "40.12345679"), ("3e-10", "3e-10"), ("7%", "0.07"), ("0.29", "29%"), ("1,234,567,891", "1234567891")))
    assert not any(ok(*q) for q in (("40.12345678", "40.12345679"), ("40.123456789", "40.12345679"), ("3e-10", "5e-10"), ("1234567891", "1234567892"), ("0.0000000012", "0.0000000021")))


def test_ten_digits_on_every_path(td):
    """work/charts/ has 40.123456789. JSON, CSV and `read` give it with ten digits, 40.12345679, and `extract` finds a quote with that number and no quote with another one."""
    _measured_paper(td)
    chart_values.main(td)
    O = td / "out"
    (O / "paper.md").write_text("# Fish\n\nNo number here.\n")
    raw = json.loads((td / "work/charts/fig2_raster.json").read_text())["panels"][0]["series"][0]["markers"][0]["y"]
    data = json.loads((O / "charts/fig2.json").read_text())
    y = next(p["y"] for q in data["panels"] for m in q["measurements"] for s in m["series"] for p in s["points"] if p.get("x") == 1.25)
    assert raw == 40.123456789 and y == 40.12345679, (raw, y)
    row = next(l for l in (O / "charts/fig2.csv").read_text().splitlines() if ",1.25," in l)
    assert ",40.12345679," in row and "40.123456789" not in row, row
    assert "40.12345679" in chart_values.text(data, "a.csv", "a.json")
    verify = lambda quote, value: extract_table.verify_quote(O, quote, "charts/fig2.csv", value)
    assert verify(row, "40.12345679")["verified"]
    for quote, value in ((row, "40.12345678"), (row, "41.12345679"), (row, "40.123456789"), (row.replace("40.12345679", "40.12345678"), "40.12345678"), (row.replace("40.12345679", "14.12345679"), "14.12345679")):
        assert not verify(quote, value)["verified"], (quote, value, verify(quote, value))


def test_numbers_that_contradict_each_other(td):
    """An axis printed 6, 4, 5, 3, 2 gives no values, and the reason with the printed numbers stands in the report, in the JSON or, when no plot of the figure has values, in
    paper.md's line under the figure and in `read --figure`. The same axis in order gives its values, from the drawing through the scale to the CSV."""
    def draw(path, *plots):
        doc = pymupdf.open()
        page = doc.new_page(width=360 * len(plots), height=300)
        for j, printed in enumerate(plots):
            x0 = 60 + 360 * j
            page.draw_line((x0, 30), (x0, 250)), page.draw_line((x0, 250), (x0 + 260, 250))
            for k, t in enumerate(printed):
                y = 40 + 200 * k / (len(printed) - 1)
                page.draw_line((x0 - 4, y), (x0, y)), page.insert_text((x0 - 12, y + 3.5), t, fontsize=10)
            for k in range(4):
                page.draw_line((x0 + 80 * k, 250), (x0 + 80 * k, 254)), page.insert_text((x0 - 3 + 80 * k, 266), str(k), fontsize=10)
            page.draw_polyline([(x0 + 20, 140), (x0 + 120, 90), (x0 + 220, 190)], color=(0.1, 0.3, 0.8), width=1.2)
        doc.save(path)
    bad, good = ["6", "4", "5", "3", "2"], ["6", "5", "4", "3", "2"]
    for d in ("raw/src", "work", "out/parts"):
        (td / d).mkdir(parents=True)
    draw(td / "raw/src/one.pdf", bad), draw(td / "raw/src/two.pdf", bad, good)
    man = {"src_root": "raw/src", "figures": [{"id": "fig1", "number": "1", "sources": ["one.pdf"]}, {"id": "fig2", "number": "2", "sources": ["two.pdf"]}, {"id": "fig3", "number": "3", "sources": ["three.pdf"]}],
           "tables": [], "equations": []}
    doc = pymupdf.open()          # a diagram: no plot, and its note names a working file as well
    doc.new_page(width=300, height=200).draw_rect((40, 40, 90, 80), color=(0, 0, 0))
    doc.save(td / "raw/src/three.pdf")
    (td / "work/manifest.json").write_text(json.dumps(man))
    (td / "raw/metadata.json").write_text(json.dumps({"id": "x", "title": "Fish"}))
    line = lambda k: f"*Image: `figures/fig{k}.png` (page {k} of the PDF). The transcription below was written during extraction; it is not text from the paper.*"
    V = Views(td / "out", {"id": "x", "title": "Fish"}, man)
    V.write("\n\n".join(["# Fish", "**Figure 1.** Trout.", line(1), V.part("fig1", "Measured (`work/charts/fig1.json`): 5 at x = 1.5.", "note"), "**Figure 2.** Pike.", line(2), "**Figure 3.** Perch.", line(3), V.part("fig3", "Boxes (`work/charts/three.json`): one.", "note"), "The end.", ""]))
    chart_points.paper_mode(td)
    chart_values.main(td)
    why = "the numbers of its y axis contradict each other (from top to bottom: 6, 4, 5, 3, 2): they neither rise nor fall all the way, so one of them can be misprinted, or two plots were taken for one"
    rows = _chart_rows(td, "fig2")
    assert [(r["panel"], round(float(r["x"]), 3), round(float(r["y"]), 3)) for r in rows] == [("2", 0.25, 4.0), ("2", 1.5, 5.0), ("2", 2.75, 3.0)], rows
    data = json.loads((td / "out/charts/fig2.json").read_text())
    assert not (td / "out/charts/fig1.csv").exists() and why in data["panels_without_values"][0]["reason"] and why in chart_values.text(data, "a.csv", "a.json")
    said, failures = chart_values.report(td, td / "out", man)
    assert not failures and sum(why in l for l in said) == 2, said
    (td / "out/validation_report.md").write_text("# Validation report\n" + "\n".join(said) + "\n\n## 6. More\n")
    full = (td / "out/paper.md").read_text()
    assert full.count("cite work/charts/ are estimates which no published measurement confirms (section 5b") == 2, full
    assert "Measured values: none: no plot with axes was found in it. Chart numbers" in full and "Boxes (`work/charts/three.json`): one." in full, full
    assert f"Measured values: none: {why}" in full and "Measured values: `charts/fig2.csv`." in full, full
    assert VALUES_LINK.sub("", full).count("The transcription below") == 3 and "contradict" not in VALUES_LINK.sub("", full), "the check of the text does not see our sentence"
    read = lambda fid: subprocess.run([PY, str(HARNESS / "cli.py"), "read", str(td), "--figure", fid], capture_output=True, text=True).stdout
    assert "no measured values of fig1" in read("1") and why in read("1") and why in read("2") and "4.0" in read("2"), (read("1"), read("2"))


def test_only_the_parts_of_one_product_are_joined(td):
    """4, ×, 10 and a raised 0 that the PDF writes one by one are the tick label 4 × 10^0. A 4 that stands a line lower, or a number and a power beside each other, are none."""
    import plot_areas
    size = 10

    def runs(*pieces):
        page = pymupdf.open().new_page(width=300, height=200)
        for x, y, text, s in pieces:
            page.insert_text((x, y), text, fontsize=s)
        return [w[7] for w in plot_areas.products(plot_areas.text_runs(page))]
    ten = pymupdf.get_text_length("10", fontsize=size)
    power = lambda x, y: ((x, y, "10", size), (x + ten, y - 4, "0", 7))
    assert runs((83, 100, "4", size), (91.5, 100, "×", size), *power(100, 100)) == ["4 × 10^{0}"]
    assert "4 × 10^{0}" not in runs((83, 112, "4", size), (91.5, 100, "×", size), *power(100, 100)), "another line"
    assert sorted(runs((83, 100, "4", size), *power(100, 100))) == ["10^{0}", "4"], "no sign between them"
    assert "4 × 10^{0}" not in runs((60, 100, "4", size), (91.5, 100, "×", size), *power(100, 100)), "too far away"


def test_requests_to_openrouter_name_nobody(td):
    """A user's requests to OpenRouter carry the key and the question, and no address of this project or its author."""
    sys.path.insert(0, str(HARNESS / "qa"))
    import run_track_d
    sent = []

    class Answer(io.BytesIO):
        headers = {}
    for module in (extract_table, run_track_d):
        was = module.urllib.request.urlopen
        module.urllib.request.urlopen = lambda req, timeout=0: sent.append(req) or Answer(json.dumps({"choices": [{}]}).encode())
        try:
            module._or_call({"model": "m", "messages": []}, "a-key", retries=1)
        finally:
            module.urllib.request.urlopen = was
    assert len(sent) == 2 and all(set(r.headers) == {"Authorization", "Content-type"} for r in sent), [r.headers for r in sent]
    assert all(json.loads(r.data) == {"model": "m", "messages": []} for r in sent)


def test_no_private_paths_in_public_files(td):
    """Code, messages and docs name no personal folder, no wrapper script with a key's label and no link to a chat session."""
    private = re.compile(r"(?i)/Users/[\w.-]+|/home/(?!(?-i:user)/)[\w.-]+|~/\.[a-z]+/scripts|\bwith-(?:[\w-]*key)\b|claude\.ai/(?:code/session|share|chat)")
    found = []
    for top in ("harness", "docs", "explainer", "paper", "README.md", "AGENTS.md", "Dockerfile", "pyproject.toml"):
        for f in [REPO / top] if (REPO / top).is_file() else sorted((REPO / top).rglob("*")):
            if f.suffix in (".py", ".md", ".sh", ".html", ".json", ".tex", ".toml", "") and f.is_file() and f != pathlib.Path(__file__).resolve():
                found += [f"{f.relative_to(REPO)}:{n}: {l.strip()[:120]}" for n, l in enumerate(f.read_text(errors="replace").splitlines(), 1) if private.search(l)]
    assert not found, "\n".join(found)


TESTS = [f for name, f in list(globals().items()) if name.startswith("test_")] + CHART_DRAWINGS


def main():
    for t in TESTS:
        with tempfile.TemporaryDirectory(prefix="pe_test_") as td:
            try:
                passed = attempt(t, pathlib.Path(td).resolve())
            except Skip as ex:
                SKIPPED.append((t.__name__, str(ex)))
                print(f"  SKIPPED  {t.__name__}, from the point where it needs {ex}: no raw/ or work/ in this checkout")
                continue
        if passed:
            print(f"  ok  {t.__name__}: {' '.join((t.__doc__ or 'hidden text over or under a page image').split())}")


if __name__ == "__main__":
    main()
    print("\n" + summary())
    sys.exit(1 if FAILED else 0)
