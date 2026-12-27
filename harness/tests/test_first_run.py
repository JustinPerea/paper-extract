"""Tests of what a paper that nobody has seen meets on its first run. Every document here is our own; none holds text of a paper.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_first_run.py [part of a test's name ...]
"""
import concurrent.futures
import contextlib
import inspect
import io
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from unittest import mock

import pymupdf

HARNESS = pathlib.Path(__file__).resolve().parent.parent
REPO = HARNESS.parent
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests")]
import cli as cli_mod  # noqa: E402
import glyphs  # noqa: E402
from needs import FAILED, SKIPPED, Skip, attempt, can_run, summary  # noqa: E402

PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable


def test_font_without_charset(td):
    """A Type1C font that leaves out its glyph order uses the standard one; reading it does not crash."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder([".notdef", "space", "exclam"])
    pens = {}
    for g in (".notdef", "space", "exclam"):
        pens[g] = T2CharStringPen(500, None)
        pens[g].moveTo((0, 0)); pens[g].lineTo((100, 0)); pens[g].lineTo((100, 700)); pens[g].closePath()
    fb.setupCFF("Own", {}, {g: p.getCharString() for g, p in pens.items()}, {})
    cff = fb.font["CFF "].cff
    raw = io.BytesIO()
    cff.compile(raw, fb.font)
    # fontTools always writes the entry, so it is taken away again when the font is read
    from fontTools.cffLib import TopDict
    was = TopDict.decompile

    def without(self, data):
        was(self, data)
        self.rawDict.pop("charset", None)
    TopDict.decompile = without
    try:
        font = glyphs._CFFFont(raw.getvalue())
        assert "exclam" in font.getGlyphSet() and font.getGlyphOrder()[:3] == [".notdef", "space", "exclam"], font.getGlyphOrder()[:5]
    finally:
        TopDict.decompile = was


def test_font_with_a_short_table(td):
    """A TrueType font whose table of widths is cut short (a Word export) can still be drawn."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    fb = FontBuilder(1000, isTTF=True)
    names = [".notdef", "a", "b", "c"]
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({97: "a", 98: "b", 99: "c"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0)); pen.lineTo((100, 0)); pen.lineTo((100, 700)); pen.closePath()
    fb.setupGlyf({n: pen.glyph() for n in names})
    fb.setupHorizontalMetrics({n: (500 + k, 0) for k, n in enumerate(names)})
    fb.setupHorizontalHeader(), fb.setupPost(), fb.setupOS2()
    whole = io.BytesIO()
    fb.save(whole)
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables.DefaultTable import DefaultTable
    font = TTFont(io.BytesIO(whole.getvalue()), lazy=True)
    short = DefaultTable("hmtx")
    short.data = font.reader["hmtx"][:6]
    font.tables["hmtx"] = short
    cut = io.BytesIO()
    font.save(cut)
    try:
        TTFont(io.BytesIO(cut.getvalue())).getGlyphSet()
    except Exception:
        pass
    else:
        raise AssertionError("the test font is not damaged")
    assert "c" in glyphs.open_font(cut.getvalue()).getGlyphSet()


def _stub_pipeline(td, bodies, tex=False):
    """A paper folder and a harness folder whose stages are the given scripts; every other stage does nothing."""
    P, H = td / "paper", td / "harness"
    (P / "raw").mkdir(parents=True), H.mkdir()
    (P / "raw/paper.pdf").write_bytes(b"%PDF-1.4")
    if tex:
        (P / "raw/src").mkdir()
    for name in ("build_tex", "prepare_tex", "latex_tables", "chart_points", "raster_chart", "crop_read", "assemble", "assemble_pdf", "ocr_pdf", "chart_values", "validate"):
        (H / f"{name}.py").write_text(bodies.get(name, "pass\n"))
    return P, H


REPORT = "import pathlib, sys\nP = pathlib.Path(sys.argv[1]); (P / 'out').mkdir(exist_ok=True)\n(P / 'out/validation_report.md').write_text('**Verdict: PASS** (ok)\\n')\n"


def _run_stubs(P, H, **kw):
    was = cli_mod.HARNESS
    cli_mod.HARNESS = H
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            res = cli_mod.run_pipeline(str(P), paper_dir=str(P), **kw)
    finally:
        cli_mod.HARNESS = was
    return res, err.getvalue()


def test_crash_ends_in_a_report(td):
    """A stage that crashes ends the run with FAIL, a report that names the stage, and what the user can do."""
    crash = "raise KeyError('a glyph')\n"
    for quiet in (False, True):
        for stage, script in (("2 PDF route", "assemble_pdf"), ("6 validate", "validate"), ("1c OCR check", "ocr_pdf")):
            P, H = _stub_pipeline(td / f"{script}{quiet}", {"validate": REPORT, script: crash})
            res, err = _run_stubs(P, H, quiet=quiet)
            report = (P / "out/validation_report.md").read_text()
            assert res["verdict"] == "FAIL" and res["exit_code"] and res["failures"] == [f"stage {stage} stopped"], res
            assert "KeyError: 'a glyph'" in report and "fault in paper-extract" in report and stage in err, (report, err)
            assert "KeyError" in (P / "work/stage_error.log").read_text()


def test_ocr_runs_on_one_thread(td):
    """Every stage tells Tesseract to use one thread, unless the user has set a number."""
    for given, want in ((None, "1"), ("3", "3")):
        P, H = _stub_pipeline(td / want, {"raster_chart": "import os, pathlib, sys\npathlib.Path(sys.argv[2], 'threads').write_text(os.environ['OMP_THREAD_LIMIT'])\n",
                                          "validate": REPORT})
        was = os.environ.pop("OMP_THREAD_LIMIT", None)
        try:
            if given:
                os.environ["OMP_THREAD_LIMIT"] = given
            _run_stubs(P, H)
        finally:
            os.environ.pop("OMP_THREAD_LIMIT", None)
            if was:
                os.environ["OMP_THREAD_LIMIT"] = was
        assert (P / "threads").read_text() == want


def test_missing_program_is_no_fault_of_ours(td):
    """A stage that stops with a message passes it on as something the user can solve."""
    P, H = _stub_pipeline(td, {"ocr_pdf": "import sys; sys.exit('tesseract is not installed')\n"})
    res, _ = _run_stubs(P, H)
    report = (P / "out/validation_report.md").read_text()
    assert res["verdict"] == "FAIL" and "tesseract is not installed" in report and "fault in paper-extract" not in report, report


def test_late_latex_crash_falls_back(td):
    """A crash in any stage of the LaTeX route, the last ones too, sends the paper to the PDF route."""
    for script in ("prepare_tex", "latex_tables", "assemble"):
        P, H = _stub_pipeline(td / script, {script: "1 / 0\n", "validate": REPORT}, tex=True)
        res, _ = _run_stubs(P, H)
        assert res["verdict"] == "PASS" and res["route"] == "pdf" and res["fallback_from_tex"], res
        assert "ZeroDivisionError" in json.loads((P / "work/tex_fallback.json").read_text())["error"]


def test_latex_that_lost_text_is_compared_with_the_pdf(td):
    """When the LaTeX gives far fewer words than the page prints, the PDF is converted too; the better result stays, and agent files never change the route."""
    report = ("import pathlib, sys\nP = pathlib.Path(sys.argv[1]); (P / 'out').mkdir(exist_ok=True); (P / 'work').mkdir(exist_ok=True)\n"
              "pdf = (P / 'work/from_pdf').exists()\nshare = PDF_SHARE if pdf else 91.5\n"
              "(P / 'out/paper.md').write_text('from the ' + ('PDF' if pdf else 'LaTeX'))\n"
              "(P / 'out/validation_report.md').write_text(f'**Verdict: FAIL** (failures: unaccounted text)\\nAccounted for: **{share}%**\\n')\nsys.exit(1)\n")
    for share, agent, want in ((99.7, False, "PDF"), (93.0, False, "LaTeX"), (99.7, True, "LaTeX")):
        P, H = _stub_pipeline(td / f"{share}{agent}", {"validate": report.replace("PDF_SHARE", str(share)),
                                                       "assemble_pdf": "import pathlib, sys\n(pathlib.Path(sys.argv[1]) / 'work/from_pdf').write_text('')\n"}, tex=True)
        if agent:
            (P / "agent").mkdir()
            (P / "agent/header.md").write_text("x")
        res, _ = _run_stubs(P, H)
        assert (P / "out/paper.md").read_text() == f"from the {want}" and res["accounted"] == (share if want == "PDF" else 91.5) and res["verdict"] == "FAIL", res
        assert res["route"] == ("pdf" if want == "PDF" else "tex") and not (P / ".latex_route").exists(), res
        if want == "PDF":           # agent files that were then written for the PDF's text keep it
            assert "91.5%" in (P / "work/tex_fallback.json").read_text()
            (P / "agent").mkdir()
            (P / "agent/header.md").write_text("x")
            assert _run_stubs(P, H)[0]["route"] == "pdf"


def test_chart_crash_keeps_the_text(td):
    """A crash while measuring charts does not lose the text: the run goes on to the checks, which then fail by name."""
    P, H = _stub_pipeline(td, {"raster_chart": "1 / 0\n", "validate": REPORT})
    res, err = _run_stubs(P, H)
    assert res["stopped_in"] is None and "4b raster charts" in err, (res, err)
    assert [e["stage"] for e in json.loads((P / "work/stage_errors.json").read_text())] == ["4b raster charts"]


def latex_paper(td, main, files=(), name="paper", published=None, metadata_title=None):
    """A paper of our own with LaTeX source, converted by a plain run: (summary, paper.md, report). Its published PDF is what pdfLaTeX makes of it."""
    if not can_run(shutil.which("pdflatex") and shutil.which("pandoc"), "papers of our own with LaTeX source", "needs LaTeX and pandoc"):
        raise Skip("LaTeX or pandoc is not installed")
    P, B = td / name, td / f"{name}_pdf"
    (P / "raw/src").mkdir(parents=True, exist_ok=True), B.mkdir(exist_ok=True)
    data = lambda t: t if isinstance(t, bytes) else t.encode()
    for rel, text in (("main.tex", main), *files):
        (P / "raw/src" / rel).write_bytes(data(text)), (B / rel).write_bytes(data(text))
    (B / "main.tex").write_bytes(data(published or main))         # `published`: the source as arXiv's own TeX, with other classes installed, set it
    for _ in range(3):
        cp = subprocess.run(["pdflatex", "-interaction=nonstopmode", "main.tex"], cwd=B, capture_output=True, text=True, errors="replace")
        assert (B / "main.pdf").exists(), cp.stdout[-1500:]
        if (B / "main.bcf").exists() and not (B / "main.bbl").exists() and shutil.which("biber"):         # biblatex; arXiv's sources bring the .bbl
            subprocess.run(["biber", "main"], cwd=B, capture_output=True)
            if (B / "main.bbl").exists():
                shutil.copy2(B / "main.bbl", P / "raw/src/main.bbl")
    main = main if isinstance(main, str) else main.decode("latin-1")
    shutil.copy2(B / "main.pdf", P / "raw/paper.pdf")
    title = re.search(r"\\title\{([^{}]*)", main)
    (P / "raw/metadata.json").write_text(json.dumps({"id": name, "title": metadata_title or (title[1] if title else name), "authors": ["Ada Example"], "published": "", "updated": "", "abstract": "",
                                                     "categories": [], "links": {}}))
    cp = subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P), "--json"], capture_output=True, text=True)
    res = json.loads(cp.stdout[cp.stdout.index("{"):])
    return res, (P / "out/paper.md").read_text(), (P / "out/validation_report.md").read_text()


def passes(res, md, report, *said):
    assert res["route"] == "tex" and res["verdict"] == "PASS", "\n".join(l for l in report.splitlines() if re.match(r"\*\*Verdict|- p\d+: |  - |.*(?:FAIL|MISMATCH)", l))
    lost = [t for t in said if t not in md]
    assert not lost, (lost, md[:3000])


FILLER = ("The first reader counts every boat that leaves the harbour before noon. The second reader writes down which of them return in the evening, and "
          "in what order they come. Both lists are compared at the end of the week by a third person. ")
CONFERENCE = r"""\\NeedsTeXFormat{LaTeX2e}\\ProvidesPackage{ownconf}
\\newcommand{\\startlist}{\\begin{tabular}[t]{c}}
\\newcommand{\\authorcell}{\\hbox to\\z@\\bgroup\\hss\\startlist}
\\newcommand{\\finishcell}{\\end{tabular}\\hss\\egroup}
\\newcommand{\\authorrow}{\\hbox to\\linewidth\\bgroup\\hfil\\authorcell}
\\newcommand{\\finishrow}{\\finishcell\\hfil\\egroup}
\\def\\And{\\finishcell\\hskip 1in plus 2fil\\relax\\authorcell}
\\def\\AND{\\finishrow\\vskip .2in plus 1fil minus .1in\\relax\\authorrow}
\\newcommand{\\newterm}[1]{{\\em #1}}
\\renewcommand{\\maketitle}{\\begin{center}{\\Large\\bf\\csname @title\\endcsname\\par}\\vskip 1em
\\authorrow\\csname @author\\endcsname\\finishrow\\end{center}\\vskip 1em}
\\newenvironment{keywords}{\\par\\noindent{\\bf Keywords:} }{\\par}
""".replace("\\\\", "\\")


def test_title_block_and_notes(td):
    """Author blocks of conference styles, spacing commands, keywords, short notes with an address, and notes in an abstract."""
    main = r"""\documentclass{article}\usepackage{ownconf,url,hyperref,booktabs}
\title{Counting Boats \enspace in a Harbour}
\author{Ada Example$^{a}$\enskip Bo Sample$^{b}$ \\ \addlinespace[0.3em] Harbour Lab \And Cy Specimen \\ Tide Office}
\begin{document}\maketitle
\begin{abstract}\looseness=-1 We count boats and compare two lists of them.\footnote{The lists are at \url{example.org/lists}.} The lists agree on most days of the year and in most weather.\end{abstract}
\begin{keywords}boats, harbours\end{keywords}
\section{Counting}
FILLER The boats are listed.\footnote{\url{https://example.org/boats_a}} FILLER The code is public.\footnote{\href{https://example.org/a/very/long/way}{example.org/code}} FILLER

A \newterm{tide table} gives CO\textsubscript{2} and the 1\textsuperscript{st} hour.\footnotemark{} FILLER
\footnotetext{The hour is local time.}

\hypersetup{colorlinks=true}\raisebox{1pt}{The raised words stay.} FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("ownconf.sty", CONFERENCE)])
    passes(res, md, report, "# Counting Boats in a Harbour", "Ada Example", "Cy Specimen", "Harbour Lab", "Keywords:", "CO₂", "1^{st}", "The hour is local time.", "The raised words stay.",
           "](https://example.org/a/very/long/way)")
    assert not re.search(r"enskip|egroup|looseness|addlinespace", md), md[:3000]


def test_citations_references_and_tables(td):
    """Two years of one author, cleveref's names and ranges, a caption for each subtable, {\\bf10.2} in a cell, and an unresolved reference that the page prints."""
    row = lambda n, cap: "\\begin{table}[t]\\centering\\caption{" + cap + "}\\label{t" + str(n) + "}\\begin{tabular}{lr}\\toprule Day & Boats\\\\\\midrule Monday & {\\bf10." + str(n) + "}\\\\ Tuesday & " + str(20 + n) + "\\\\\\bottomrule\\end{tabular}\\end{table}\n"
    main = r"""\documentclass{article}\usepackage{natbib,booktabs,subcaption}\usepackage[capitalize]{cleveref}
\title{Lists of Boats}\author{Ada Example}
\begin{document}\maketitle
\section{Lists}\label{s}
FILLER Others counted boats before us \citep{one,two}, and \citet{one,two} explain how. FILLER The results are in \cref{t1,t2,t3}, the method in \Cref{app}, and more in \ref{nowhere}. FILLER
TABLES
\begin{table}[t]\caption{Two harbours in one week.}\label{t4}
\begin{subtable}{0.45\textwidth}\centering\begin{tabular}{lr}\toprule Quay & Ships\\\midrule North & 31\\ South & 32\\\bottomrule\end{tabular}\caption{The old harbour}\end{subtable}
\begin{subtable}{0.45\textwidth}\centering\begin{tabular}{lr}\toprule Pier & Sails\\\midrule East & 41\\ West & 42\\\bottomrule\end{tabular}\caption{The new harbour}\end{subtable}
\end{table}
\begin{thebibliography}{2}
\bibitem[Moor et~al.(2023a)Moor, Quay, and Pier]{one} A. Moor, B. Quay, and C. Pier. First list of boats. 2023a.
\bibitem[Moor et~al.(2023b)Moor, Quay, and Pier]{two} A. Moor, B. Quay, and C. Pier. Second list of boats. 2023b.
\end{thebibliography}
\appendix\section{Method}\label{app} FILLER
\end{document}
""".replace("FILLER", FILLER).replace("TABLES", "".join(row(n, f"Boats in week {n}.") for n in (1, 2, 3)))
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "(Moor et al., 2023a,b)", "Moor et al. (2023a,b)", "Tables 1 to 3", "(a) The old harbour", "(b) The new harbour", "| 10.1 |")
    assert re.search(r"(?:Appendix|Section) A, and more in \?\?", md) and "## Abstract" not in md and "> Lists" not in md, md[:3000]


def test_listings_and_symbols(td):
    """Code keeps its % signs and its **, its printed line numbers are no missing numbers, and symbols of AMS and mathtools have their characters."""
    main = r"""\documentclass{article}\usepackage{listings,amsmath,amssymb}
\lstset{numbers=left,basicstyle=\ttfamily,columns=fixed,escapeinside={(|}{|)}}
\title{Code for Boats}\author{Ada Example}
\begin{document}\maketitle
\section{Code}
FILLER The function below counts them.
\begin{lstlisting}
def boats(n, share):
    left = n % 7
    area = share**2 - 4*left
    if area > 0:
        return math.sqrt(area)

    return (|\textbf{left}|)
\end{lstlisting}
FILLER We write $a \triangleq b \mp c$ and $D \not\subset E$ with $\ddot{x}\div 2 2 = \mathtt{rate}$. FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "left = n % 7", "share**2", "return left", "a ≜ b ∓ c", "D ⊄ E", "÷ 22 = rate")


def test_known_outlines(td):
    """A symbol font without a usable map: a glyph whose outline known_glyphs.json lists gets its character, and one that it does not list stays unknown."""
    class Glyph:
        def __init__(self, x):
            self.x = x

        def draw(self, pen):
            pen.moveTo((0, 0)); pen.lineTo((self.x, 0)); pen.lineTo((self.x, 700)); pen.closePath()
    glyph_set = {"a": Glyph(100), "b": Glyph(300)}
    font = type("Font", (), {"getGlyphSet": lambda self: glyph_set})()
    was, glyphs._known = glyphs._known, {"OwnPi": {glyphs.outline_hash(glyph_set, "a"): "±"}}
    try:
        got = glyphs.exact_labels({"name": "OwnPi", "font": font, "unmapped": [1, 2], "glyph_of": {1: "a", 2: "b"}})
    finally:
        glyphs._known = was
    assert {c: x[0] for c, x in got.items()} == {1: "±"} and got[1][1].startswith("exact"), got
    assert {"=", "±", "⊙"} <= {c for font in json.loads(glyphs.KNOWN.read_text())["fonts"].values() for c in font.values()}


def pdf_paper(td, pages, name="paper", harness=HARNESS, **meta):
    """A PDF of our own without LaTeX source: pages of [(x, y, text)] lines. (folder, summary, paper.md, report) of a plain run."""
    P = td / name
    (P / "raw").mkdir(parents=True)
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page()
        for x, y, text, *size in lines:
            page.insert_text((x, y), text, fontsize=(size or [10])[0])
    doc.save(P / "raw/paper.pdf")
    (P / "raw/no_tex_source").write_text("own test\n")
    (P / "raw/metadata.json").write_text(json.dumps({"id": name, "title": "Boats in the Harbour", "authors": ["Ada Example"], "published": "", "updated": "", "abstract": "",
                                                     "categories": [], "links": {}, **meta}))
    cp = subprocess.run([PY, str(harness / "cli.py"), "run", str(P), "--dir", str(P), "--json"], capture_output=True, text=True)
    return P, json.loads(cp.stdout[cp.stdout.index("{"):]), (P / "out/paper.md").read_text(), (P / "out/validation_report.md").read_text()


def _paragraph(y, words, n=11):
    return [(72, y + 13 * k, " ".join(words[k * n:(k + 1) * n])) for k in range((len(words) + n - 1) // n)]


def test_running_heads_and_broken_addresses(td):
    """PDF without LaTeX: a line printed in every margin is no text of the paper, and an address cut at a dot at the end of a line is one address."""
    pages = []
    for n in range(4):
        words = [w.replace("boat", f"boat{n}{k % 7}") for k, w in enumerate((FILLER + FILLER).split())]
        body = _paragraph(120, words)
        y = body[-1][1] + 26
        pages.append([(72, 40, "The Journal of Harbours, 12:3, 2020", 8), *([(72, 80, "Boats in the Harbour", 18)] if not n else []), *body,
                      (72, y, f"The lists of part {n} can be read by everybody who asks for them at https://doi.org/10"), (72, y + 13, f".5555/BOATS{n}7 and nowhere else.")])
    P, res, md, report = pdf_paper(td, pages)
    assert res["verdict"] == "PASS" and "Journal of Harbours" not in md and all(f"doi.org/10.5555/BOATS{n}7" in md for n in range(1, 4)), (report[:300], md[:3000])
    # the text under the title, with the first of the addresses, is text and stands among no authors
    assert md.count("doi.org/10.5555/BOATS07") == 1 and "> The" not in md and "Author block" not in md, md[:3000]


def test_sections_as_running_heads(td):
    """The title of the section beside the page number is a running head, also when the section is only a page long."""
    pages = []
    for n, head in enumerate(("Boats", "Bells", "Ropes", "Sails")):
        words = [w.replace("boat", f"boat{n}{k % 7}") for k, w in enumerate(FILLER.split())]
        body = _paragraph(110, words)
        pages.append([(72, 40, head.upper() + " OF THE HARBOUR", 9), (520, 40, str(n + 11), 9), *([(72, 70, "Things in the Harbour", 18)] if not n else []), (72, 95, f"{head} of the harbour", 14), *body])
    P, res, md, report = pdf_paper(td, pages)
    assert res["verdict"] == "PASS" and "OF THE HARBOUR" not in md and "Ropes of the harbour" in md, (report[:1500], md[:2500])


def test_title_with_latex(td):
    """arXiv writes titles in LaTeX; the header of a paper without LaTeX source gives them as text."""
    from views import auto_header
    (td / "raw").mkdir()
    doc = pymupdf.open()
    doc.new_page()
    doc.save(td / "raw/paper.pdf")
    head = auto_header(td, {"id": "x", "title": r"Boats of $\sim 3.4 M_{\odot}$", "authors": []}, {"route": "pdf"}, venue=False)
    assert head.startswith("# Boats of ~ 3.4 M_⊙"), head


def test_fonts_that_stop_the_check(td):
    """When the fonts of a PDF cannot be checked, the text is still converted, but the run fails and says so."""
    (td / "h").mkdir()
    for f in HARNESS.glob("*.py"):
        shutil.copy2(f, td / "h")
    (td / "h/known_glyphs.json").write_text((HARNESS / "known_glyphs.json").read_text())
    text = (td / "h/glyphs.py").read_text()
    (td / "h/glyphs.py").write_text(text.replace("def repair(pdf_path, paper_dir):\n", "def repair(pdf_path, paper_dir):\n    raise KeyError('a table')\n"))
    P, res, md, report = pdf_paper(td, [[(72, 80, "Boats in the Harbour", 18), *_paragraph(120, FILLER.split())]], harness=td / "h")
    assert res["verdict"] == "FAIL" and res["failures"] == ["fonts not checked"] and "every boat that leaves" in md and "letters and symbols can be wrong" in report, report[:1500]


def test_bounds_that_the_layout_mixes(td):
    """0.46 with a raised and a lowered bound: the pieces of both come sorted by their place, and each bound is put together again."""
    import ast
    source = (HARNESS / "assemble_pdf.py").read_text()
    part = next(n for n in ast.parse(source).body if getattr(n, "name", None) == "unstack")
    space = {"re": re}
    exec(compile(ast.Module([part], []), "assemble_pdf.py", "exec"), space)
    span = lambda text, x, low=False, size=7: {"text": text, "size": size, "bbox": [x, 100 + 1.4 * low, x + 8, 110 + 0.9 * low]}
    mixed = [span("0.46", 50, size=10), span("+0", 70), span("−0", 70, True), span(".", 80), span(".", 80, True), span("036", 83), span("035", 83, True), span("which", 99, size=10)]
    assert [s["text"] for s in space["unstack"](mixed)] == ["0.46", "+0.036", "−0.035", "which"]
    plain = [span("x", 50, size=10), span("2", 60), span("and", 70, size=10), span("y", 90, size=10), span("3", 99, True)]
    assert space["unstack"](plain) == plain
    words = [span("We", 50, size=10), span("we", 60), span("constrained", 61, True), span("find", 80), span("to", 83, True), span("that", 90)]          # two lines of words that overlap
    assert space["unstack"](words) == words


def test_rows_that_hold_one_block(td):
    """A row of align that holds only an aligned block has a number too: the numbers after it were one too low. And S1, S2 at the foot of a supplement are page numbers."""
    main = r"""\documentclass{article}\usepackage{amsmath}\numberwithin{equation}{section}\title{Rows of Boats}\author{Ada Example}\date{}
\renewcommand{\thepage}{S\arabic{page}}\begin{document}\maketitle
\section{Counting}FILLER
\begin{align}\begin{aligned}a &= b + c\\ &+ d\end{aligned}\\ \begin{aligned}&= e + f\\ &+ g\end{aligned}\end{align}
FILLER
\begin{equation}k = m + n\end{equation}
FILLER\newpage FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "k = m + n (1.3)")


def test_word_that_is_gone(td):
    """A word that is gone from a sentence is found although a heading of one word says the same, and although its letters stand in the words around a formula."""
    main = r"""\documentclass{article}\usepackage{amsmath,graphicx}\title{Words That Are Gone}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER The harbour has two parts, and we add a rope to the sum of the boats in both the lighthouse and warehouse piles. The rate for small boats is $r=1$.
\subsubsection*{Lighthouse}FILLER
\section{Candidates}The master and the ferryman jointly choose the list $\Pi$ in Eq.~\eqref{one}, and the clerk computes $E$ in Eq.~\eqref{two} for each candidate $c_i$ admitted to the final count.
\begin{equation}\Pi = \{c_1, \dots, c_n\}\label{one}\end{equation}\begin{equation}E(c_i) = c_i^2\label{two}\end{equation}FILLER All candidates are named.
\begin{figure}[h]\includegraphics{boat.png}\caption{A blue boat.}\end{figure}FILLER The stern of the boat appears in Figure 2.
\begin{figure}[b]\includegraphics{boat.png}\caption{The same boat, seen from the quay.}\end{figure}
\section{Ropes}FILLER
\end{document}
""".replace("FILLER", FILLER)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 50))
    pix.set_rect(pix.irect, (40, 90, 160))
    res, md, report = latex_paper(td, main, [("boat.png", pix.tobytes("png"))])
    passes(res, md, report)
    P = td / "paper"
    for right, wrong in (("both the lighthouse and warehouse", "both the and warehouse"), ("for each candidate c", "for each c"), ("appears in Figure 2.", "appears in Figure 9.")):
        assert right in md, right
        (P / "out/paper.md").write_text(md.replace(right, wrong))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        report = (P / "out/validation_report.md").read_text()
        assert "unaccounted text" in re.search(r"\*\*Verdict:.*", report)[0], (wrong, report[:600])


def test_page_two_of_three(td):
    """The foot of the page says "2 of 3". It is left out once, as a page number, and takes no "of" from the text: an "of" that is gone there is found."""
    main = r"""\documentclass{article}\usepackage{fancyhdr}\pagestyle{fancy}\fancyhf{}\fancyhead[L]{Counting boats}\fancyfoot[R]{\thepage\ of 3}\renewcommand{\headrulewidth}{0pt}
\title{Feet of Pages}\author{Ada Example}\date{}\begin{document}\maketitle\thispagestyle{fancy}
\section{Counting}FILLER\newpage FILLER The mouth of the river is wide.\newpage FILLER The end of the river is far.
\end{document}
""".replace("FILLER", FILLER)
    latex_paper(td, main)
    P = td / "pdf_only"
    (P / "raw").mkdir(parents=True)
    shutil.copy2(td / "paper/raw/paper.pdf", P / "raw/paper.pdf"), shutil.copy2(td / "paper/raw/metadata.json", P / "raw/metadata.json")
    subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P), "--route", "pdf"], capture_output=True)
    md, verdict = (P / "out/paper.md").read_text(), lambda: re.search(r"\*\*Verdict: (\w+)", (P / "out/validation_report.md").read_text())[1]
    assert verdict() == "PASS", (P / "out/validation_report.md").read_text()[:900]
    (P / "out/paper.md").write_text(md.replace("The mouth of the river", "The mouth the river"))
    subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
    assert verdict() == "FAIL"


def test_not_that_was_put_in(td):
    """A "not" that the page does not print is found although the PDF has other ones a few lines before and after it, and also beside a figure."""
    main = r"""\documentclass{article}\usepackage{graphicx}\title{Words That Turn a Sentence}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER The first list does not name the small boats of the river. The second list is better than the first one in every week of the year.
The harbour master can easily read both lists, and nobody has complained about them so far. The third list was not printed at all in that year.
\begin{figure}[h]\centering\fbox{Boat}\caption{A boat that is not in the harbour, drawn by a child.}\end{figure}
The river has no list, and its boats are counted by the ferryman, who can neither read nor write but remembers every boat. FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    P = td / "paper"
    for right, wrong in (("The second list is better", "The second list is not better"), ("can easily read both", "can not easily read both"), ("write but remembers every", "write but not remembers every")):
        assert right in md
        (P / "out/paper.md").write_text(md.replace(right, wrong))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        report = (P / "out/validation_report.md").read_text()
        assert "inserted/ungrounded text" in re.search(r"\*\*Verdict:.*", report)[0], (wrong, report[:600])


def test_numbers_of_equations_and_figures(td):
    """subequations count (1a), (1b); words between the rows of align; a figure without a label after \\thefigure became S1; a command that starts the supplement."""
    main = r"""\documentclass{article}\usepackage{amsmath,graphicx}\newcommand{\startsupplement}{\setcounter{figure}{0}\renewcommand{\thefigure}{S\arabic{figure}}}
\title{Numbers of Boats}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER
\begin{subequations}\begin{align}a &= b + c,\\ d &= e + f.\end{align}\end{subequations}
FILLER
\begin{align}g &= h + k \intertext{where the harbour master counts} m &= n + p\end{align}
FILLER
\begin{figure}[h]\centering\fbox{Boat}\caption{A boat in the harbour.}\end{figure}
\startsupplement\section{More}FILLER
\begin{figure}[h]\centering\fbox{Rope}\caption{A rope on the quay.}\end{figure}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "a = b + c, (1a)", "d = e + f. (1b)", "g = h + k (2)", "where the harbour master counts", "m = n + p (3)", "**Figure 1.** A boat", "**Figure S1.** A rope")


def test_small_macros_of_round_five(td):
    """The package acronym, \\si{\\num{360}~\\second}, \\noalign, \\setstretch, \\/, \\includegraphics*, LyX's \\lyxmathsym, \\tnote, a footnote in dollars, and a list called Bibliography."""
    main = r"""\documentclass{article}\usepackage{amsmath,siunitx,acronym,setspace,threeparttable}\acrodef{GPU}{graphics processing unit}\acrodef{BOT}[BoT]{boat of tides}
\newcommand{\lyxmathsym}[1]{\ifmmode\begingroup\def\b@ld{bold}\text{\ifx\math@version\b@ld\bfseries\fi#1}\endgroup\else#1\fi}\def \spn{\operatorname{span}}
\renewcommand{\refname}{Bibliography}
\title{Small Macros}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}\setstretch{1.1}FILLER A \ac{GPU} counts boats, and two \acp{GPU} count more. The \acs{BOT} is new. It took \si{\num{360}~\second} in all$\footnote{The harbour was closed for a week.}$. The \mbox{$\gamma$-boats} are fast.
FILLER The $\spn A$ is small \cite{moor}.
\begin{table}[h]\caption{Boats}\begin{threeparttable}\begin{tabular}{lr}\hline\noalign{\smallskip} North & 17\tnote{*}\\ South & 5\\ \noalign{\smallskip}\hline\end{tabular}\end{threeparttable}\end{table}
\begin{thebibliography}{1}\bibitem{moor} A. Moor. Rain and wind over the boats of the north. {\em Annals of Rope\/} 7, 1999.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "A graphics processing unit (GPU) counts", "two GPUs count", "The BoT is new", "360 s in all", "The γ-boats are", "## Bibliography", "Annals of Rope", "| North | 17")
    assert not re.search(r"Rope\S*/|noalign|setstretch|tnote|lyx", md), md[-900:]


def test_small_macros_of_round_six(td):
    """\\it#1 in a macro, IJCAI's \\citeauthoryear, a figure in an environment of the paper's own, \\Bbb of a paper that loads its letters itself, gensymb, \\bibAnnoteFile."""
    main = r"""\documentclass{article}\usepackage{caption,graphicx,gensymb,siunitx}\DeclareSIUnit\boatyear{b\cdot y}\newcommand{\runin}[1]{{\it#1}---}\newenvironment{Picture}{\par\noindent\minipage{\linewidth}}{\endminipage\par}
\makeatletter\font\twelvemsb=msbm10\newfam\msbfam\textfont\msbfam=\twelvemsb\def\Bbb#1{{\fam\msbfam\relax#1}}
\def\citeauthoryear#1#2{#1, #2}\makeatother\providecommand{\urlprefix}{URL }\providecommand{\url}[1]{\texttt{#1}}\providecommand{\bibAnnoteFile}[1]{\IfFileExists{#1}{Key: #1 \input{#1}}{}}
\title{More Macros}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}\runin{Beginning}The first boat came at 2\celsius, when the river $\Bbb R$ was cold \cite{moor}. It cost \SI{1.5}{\boatyear} of work. FILLER
\begin{Picture}\begin{center}\includegraphics[width=2in]{boat.png}\captionof{figure}{A boat on the river}\label{boat}\end{center}\end{Picture}
FILLER
\begin{thebibliography}{1}\bibitem[\protect\citeauthoryear{Moor \bgroup \em et al.\egroup }{1999}]{moor} A. Moor, B. Quay, and C. Pier. Rain and wind over the boats of the north. 1999.\newline\urlprefix\url{https://example.org/moor} \bibAnnoteFile{moor}\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100))
    pix.set_rect(pix.irect, (40, 90, 160))
    res, md, report = latex_paper(td, main, [("boat.png", pix.tobytes("png"))])
    passes(res, md, report, "*Beginning*", "at 2^∘C, when", "ℝ", "1.5 b · y of work", "**Figure 1.** A boat on the river", "Moor et al., 1999")
    assert not re.search(r"<img|IfFileExists|msbfam|bgroup|Key:|newline", md), md[-900:]


def test_lists_in_lists(td):
    """A numbered list inside a numbered list counts with (a), (b) and one inside that with i., ii., as LaTeX prints them. And a bullet of Word's Symbol font is a bullet."""
    main = r"""\documentclass{article}\title{Lists in Lists}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER
\begin{enumerate}\item The harbour has boats:\begin{enumerate}\item large boats with sails\item small boats:\begin{enumerate}\item those with ropes\item those without\end{enumerate}
\item no other boats\end{enumerate}\item The river has none.\end{enumerate}
FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "(a) large boats", "(b) small boats", "i\\. those with", "ii\\. those without", "(c) no other", "2.  The river")
    f = {"name": "ABCDEF+SymbolMT", "unmapped": [3, 4, 5], "extracted": {3: "\uf0b7", 4: "\uf0b1", 5: "\uf0ea"}}
    assert {c: t for c, (t, _) in glyphs.code_labels(f).items()} == {3: "\u2022", 4: "\u00b1"}          # a piece of a tall bracket stays unknown
    assert not glyphs.code_labels({**f, "name": "ABCDEF+Frutiger"})


def test_reference_list_of_biblatex(td):
    """biblatex writes the list from data, and the style decides what is printed: the entries are those of the page, with its initials and its et al."""
    if subprocess.run(["biber", "--version"], capture_output=True).returncode if shutil.which("biber") else True:
        raise Skip("biber is not installed or does not start")
    bib = r"""@article{quay, author={Quayside, Anna Berta and Harbour, Carl and Ropemaker, Dora and Mast, Emil}, title={Rain on the boats}, journal={Annals of Rope}, volume={7}, pages={11--19}, year={2003}}
@article{lock, author={Lock, Hans-Peter}, title={Fog over the locks}, journal={Annals of Rope}, volume={8}, pages={21--29}, year={2005}}
"""
    main = r"""\documentclass{article}\usepackage[backend=biber,style=numeric,sorting=none,giveninits=true,maxnames=2,minnames=1]{biblatex}\addbibresource{boats.bib}
\title{Lists of Boats}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER It is known \cite{quay,lock}. FILLER
\printbibliography
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("boats.bib", bib)])
    assert "bibnamedelim" not in md and "UNRESOLVED" not in md and "Berta" not in md, md[-600:]
    passes(res, md, report, "A. B. Quayside et al.", "H.-P. Lock")


def test_marks_of_a_large_collaboration(td):
    """Marks set in math after a name, $^{12A,12C}$ and $^{6,b}$: the letters are compared, a wrong one is found. With REVTeX's date and PACS line."""
    main = r"""\documentclass[twocolumn,showpacs,aps,prd]{revtex4-2}\begin{document}\title{Boats of Many Hands}
\author{A.~Quayside$^{12A,12C}$, B.~Harbour$^{6,b}$, C.~Ropemaker$^{7,31}$, D.~Li$^{8}$, E.~Mastwright$^{12A}$\\
(Harbour Collaboration)\\
{\it $^{6}$ School of Ropes, $^{7}$ School of Sails, $^{8}$ School of Oars, $^{12}$ School of Tides, $^{31}$ School of Wind\\ $^{b}$ Also at the School of Rain}}\affiliation{}
\date{\today}\begin{abstract}Many hands build one boat, and nobody counts them. FILLER\end{abstract}\pacs{11.80.Et, 13.25.Gv}\maketitle
\section{Counting}FILLER FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "Quayside^{12A,12C}", "Harbour^{6,b}", "**Classification (as printed):** PACS numbers: 11.80.Et, 13.25.Gv", "(as printed):** Dated: ")
    P = td / "paper"
    for right, wrong in (("Quayside^{12A,12C}", "Quayside^{12B,12C}"), ("Harbour^{6,b}", "Harbour^{6,d}")):
        (P / "out/paper.md").write_text(md.replace(right, wrong))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        assert "**Verdict: FAIL**" in (P / "out/validation_report.md").read_text(), wrong


def test_authors_of_aip_proceedings(td):
    """\\author{Name}{address={...}} of a class that no TeX system has, and its own environment for the thanks."""
    main = r"""\documentclass[final]{CLASS}EXTRA\begin{document}\title{Boats at a Conference}
AUTHOR
\begin{abstract}Many boats meet once a year. FILLER\end{abstract}\maketitle
\section{Counting}FILLER FILLER
THANKS
\end{document}
""".replace("FILLER", FILLER)
    src = main.replace("CLASS", "aipproc").replace("EXTRA", "").replace("AUTHOR", "\\author{Ada Example}{address={School of Ropes, North Quay}\n ,altaddress={School of Sails, South Quay}}") \
        .replace("THANKS", r"\begin{theacknowledgments}We thank the winter for its patience.\end{theacknowledgments}")
    pdf = main.replace("CLASS", "article").replace("EXTRA", "").replace("AUTHOR", r"\author{Ada Example\\School of Ropes, North Quay\\School of Sails, South Quay}\date{}") \
        .replace("THANKS", r"\section*{Acknowledgments}We thank the winter for its patience.")
    res, md, report = latex_paper(td, src, published=pdf)
    passes(res, md, report, "> School of Ropes, North Quay", "> School of Sails, South Quay", "## Acknowledgments")
    assert "address=" not in md


def test_picture_that_takes_too_long_to_read(td):
    """A heat map can keep Tesseract busy for many minutes: the chart reader gives up on that figure, says so, and does not wait."""
    import time
    slow = td / "slow-tesseract"
    slow.write_text("#!/bin/sh\nexec sleep 30\n")
    slow.chmod(0o755)
    code = f"import sys; sys.path.insert(0, {str(HARNESS)!r}); import numpy as np, raster_chart as r; r.TESS = {str(slow)!r}; r.OCR_SECONDS = 1; r.OCR_SLOW_IN_ALL = 2\n" \
        "for k in range(9):\n    try: r.ocr_words(np.full((50, 50, 3), 255, np.uint8))\n    except RuntimeError as e: print(e)"
    start = time.time()
    res = subprocess.run([PY, "-c", code], capture_output=True, text=True)
    said = res.stdout.splitlines()
    assert time.time() - start < 20 and len(said) == 9 and "not read within 1 seconds" in said[0] and "take too long to read" in said[-1] and all("picture itself is kept" in t for t in said), res


def test_heads_that_come_in_pieces(td):
    """The head of a page as OCR reads it: in one piece or in two, with a point or a comma. All of the row is left out, and the first line of the text stays."""
    import pdftext
    doc = pymupdf.open()
    heads = [["168", "BOATS: A, EXAMPLE", "Proc. of Rope"], ["Vol. 15, 1929", "BOATS: A.", "EXAMPLE", "169"], ["170", "BOATS: A.", "EXAMPLE", "Proc. of Rope:-"], ["Vou. 15, 1929", "BOATS: A. EXAMPLE", "171"]]
    for n, row in enumerate(heads):
        page = doc.new_page(width=400, height=600)
        for k, t in enumerate(row):
            page.insert_text((40 + 90 * k, 64), t, fontsize=8)
        page.insert_text((40, 90), ["The harbour is", "wide and the", "river is", "narrow at its"][n] + " mouth in winter", fontsize=10)
    said = pdftext.running_heads(doc)
    for n, row in enumerate(heads):
        assert sorted(t for (p, _, _), t in said.items() if p == n) == sorted(t for t in row if not t.isdigit()), (n, said)


def test_labels_are_no_heads(td):
    """Lines that stand alone at the top of several pages and differ only in their number are no running head: "Table 1", "Figure 2", "Lemma 4", "Theorem 3 holds for boats". A
    head whose number counts with the pages, or stays, is one."""
    import pdftext
    def heads(rows):
        doc = pymupdf.open()
        for n, t in enumerate(rows):
            page = doc.new_page(width=400, height=600)
            for k, x in enumerate([t] if isinstance(t, str) else t):
                page.insert_text((40 + 200 * k, 40), x, fontsize=9)
            page.insert_text((40, 120), f"The {['first', 'second', 'third', 'fourth', 'fifth'][n]} harbour is wide at its mouth", fontsize=10)
        return sorted(set(pdftext.running_heads(doc).values())), pdftext.Margins(doc)
    for t in ("Table {}", "TABLE {}.", "Figure S{}", "Fig. {}:", "Appendix {}", "Lemma {}", "Table {} (continued)", "Exhibit {}"):
        rows = [t.format("ABCDE"[n] if "App" in t else n + 1) for n in range(5)]
        said, margins = heads(rows)
        assert said == [] and not any(margins.is_head(r, n) for n, r in enumerate(rows)), (t, said)
    rows = [f"Theorem {n} holds for boats" for n in (3, 4, 9, 11, 17)]          # the first two count with the pages, the others do not
    said, margins = heads(rows)
    assert said == [] and not any(margins.is_head(r, n) for n, r in enumerate(rows)), said
    for rows in ([f"Boats and rivers, page {n + 7} of 40" for n in range(5)], ["Journal of Boats 15 (1929)"] * 5, [["Journal of Boats", str(n + 200)] for n in range(5)]):
        said, margins = heads(rows)
        assert len({t for t in said if not t.isdigit()}) in (1, 5), said
        assert all(margins.is_head(r if isinstance(r, str) else " ".join(r), n) for n, r in enumerate(rows)), rows
    said, margins = heads(["Journal of Boats", "Journal of Boats", "And for a wide river its", "Journal of Boats", "Journal of Boats"])
    assert said == ["Journal of Boats"] and not margins.is_head("And for a wide river its", 2) and margins.is_head("Journal of Boats", 3)


def test_tables_with_their_label_at_the_top_of_a_page(td):
    """Five tables at the end of a PDF, each with its label alone on the first line of a page: paper.md has all five labels, and a paper.md without one of them fails."""
    doc = pymupdf.open()
    for n in range(5):
        page = doc.new_page()
        for x, y, text in _paragraph(100, FILLER.split(), 8):
            page.insert_text((x, y), text, fontsize=11)
    for n in range(5):
        page = doc.new_page()
        page.insert_text((280, 60), f"Table {n + 1}", fontsize=11)
        page.insert_text((200, 78), ["Boats in spring", "Rain by month", "Wages of rowers", "Depth of rivers", "Length of oars"][n], fontsize=11)
        for r in range(6):
            for c, t in enumerate(("Place", "First", "Second") if not r else (f"Town {'ABCDEF'[r]}", f"{n + 1}{r}.{r + 2}", f"{r + 3}{n}.{r}")):
                page.insert_text((150 + 110 * c, 110 + 16 * r), t, fontsize=10)
    P = td / "paper"
    doc.save(td / "boats.pdf")
    subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(td / "boats.pdf"), "--dir", str(P)], capture_output=True)
    md = (P / "out/paper.md").read_text()
    for n in range(1, 6):
        assert re.search(rf"Table {n}\b", md), (n, md[-1500:])
    assert "unnumbered" not in md
    k = [m.start() for m in re.finditer(r"Table 3\b", md)]
    (P / "out/paper.md").write_text(re.sub(r"Table 3\b", "Table", md))
    out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
    assert k and "failures: []" not in out, out[-600:]


def _live(markdown, bare=True):
    """What works in this Markdown as HTML or as a link, by pandoc's reading of GitHub's Markdown. bare: also a printed address, which leads where it says."""
    html = subprocess.run(["pandoc", "-f", "gfm" if bare else "gfm-autolink_bare_uris", "-t", "html"], input=markdown, capture_output=True, text=True).stdout
    return re.findall(r"<(?:a|img|script|b|details|h1)\b[^>]*>", html.split("</h1>", 1)[-1])


def test_a_paper_cannot_write_into_the_report(td):
    """Text of a paper does not become HTML or a link in validation_report.md: an error message of its LaTeX, words of its pages, names of glyphs and files, with backticks or without."""
    import plain_words
    import safetext
    bad = ["<img src=x onerror=1>", "`<script>alert(1)</script>", "[boats](https://example.org)", "``` <b>x</b> `y` <b>", "\\`<b>x</b>`", "<https://example.org>", "www.example.org/a", "a ` b", "![b](c)", "[b][c]", "<!-- x"]
    for b in bad:
        for line in (f"- {b}", f"- {safetext.code(b)}", f"- said: {b} and `more` {b}"):
            assert not _live(f"# Report\n\n- one ` tick\n{safetext.harmless(line)}\n\n{safetext.harmless('[c]: https://example.org')}\n"), (b, line, safetext.harmless(line))
    assert safetext.harmless("- `a < b` and 3 < 4, **bold** (`x_1`)") == "- `a < b` and 3 < 4, **bold** (`x_1`)"
    lines = plain_words.explain("FAIL", ["unaccounted text"], 100, [(1, ["boats"], "boats` <img src=x>", "`[a](https://example.org)")], [(3, ["`<b>x</b>"])], [], [], [], "papers/x", fell_back="`<b>! an error</b>")
    text = "\n".join(lines)
    assert not _live("# R\n\n" + text), text
    assert "<img src=x>" in plain_words.from_report(safetext.harmless(text + "\n## 1"))          # readable in the terminal
    main = r"""\documentclass{article}\title{Errors}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER\errmessage{`<img src=x onerror=1> [boats](https://example.org)} FILLER
\end{document}
""".replace("FILLER", FILLER)
    _, _, report = latex_paper(td, main)
    assert "onerror=1" in report and not _live(report), [l for l in report.split("\n") if "onerror" in l]
    P = td / "stopped"
    P.mkdir()
    with contextlib.redirect_stderr(io.StringIO()):
        cli_mod._stopped_report(P, "2 prepare TeX", 1, "Traceback (most recent call last):\nFileNotFoundError: `<img src=x>` [a](https://example.org)", "tex", False)
    said = (P / "out/validation_report.md").read_text()
    assert "FileNotFoundError" in said and not _live(said), said


def test_a_paper_cannot_write_html_into_paper_md(td):
    """What a paper prints as "<img ...>" or "[a](address)" is no HTML and no link in paper.md: in a subscript, in a table outside a float, in a paragraph that pandoc cannot read, in
    a formula. "<EOS>" stays readable, and so do "<" in a formula and in the text, and code."""
    main = r"""\documentclass{article}\usepackage{fixltx2e}\title{Signs}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER The end is marked by \textless EOS\textgreater{} and H\textsubscript{\textless img src=x onerror=1\textgreater} is bad. We take 3 \textless{} 4 and $a < b$ and $i<j$ with $x<img>y$.

\begin{tabular}{ll}\multicolumn{2}{c}{Boats \textless img src=x onerror=2\textgreater}\\ one & [boats](https://example.org/t) \\ 1 \textless{} 2 & two\end{tabular}

FILLER \begin{tabular}{l} [boats](https://example.org/p) \textless img src=x onerror=3\textgreater{} and 5 \textless{} 6 \verb|a FILLER

\begin{verbatim}
if a <b> c
\end{verbatim}
FILLER
\end{document}
""".replace("FILLER", FILLER)
    P = td / "paper"
    latex_paper(td, main.replace("\\begin{tabular}{l} [", "[").replace("\\verb|a", ""))
    md = (P / "out/paper.md").read_text()
    body = md[md.index("Counting"):]
    live = [t for t in _live(body, bare=False) if t.startswith(("<img", "<script")) or "example.org" in t]
    assert not live and body.count("onerror") >= 2, (live, body)
    for said in ("EOS", "3 \\< 4", "a < b", "i<j", "if a <b> c"):
        assert said in body, (said, body)
    assert "<EOS>" not in body.replace("\\<EOS>", "")
    # the paragraph reader for what pandoc cannot read, and the reader of pandoc's HTML tables
    import safetext
    import texmath
    own_text, unescape, _, _, _, put_back = _functions("assemble.py", "own_text", "unescape_prose", "table_of", "plain_html", "keep", "put_back", re=re, done=[], rich=safetext.rich, esc=safetext.esc,
                                                       cell_to_text=texmath.cell_to_text, small_script=texmath.small_script)
    done = lambda t: safetext.settle(put_back(unescape(t)))
    for t in (own_text(r"[a](https://example.org) \textless img src=x\textgreater{} and 5 \textless{} 6"), r"H<sub>\<img src=x\></sub> and x<sup>\[a\]\(https://example.org\)</sup>",
              "<table><tr><td>&lt;img src=x&gt;</td><td>[a](https://example.org) 5 &lt; 6</td></tr></table>", '<a href="#t" data-reference="t">1</a> and \\<img src=x\\>'):
        out = done(t)
        assert not _live(out, bare=False) and "\\\\" not in out, (t, out)
    assert "5 < 6" in done(own_text(r"5 \textless{} 6")) and done("CO<sub>2</sub> and 1<sup>st</sup>") == "CO₂ and 1^{st}"


def _functions(script, *names, **space):
    """These functions of a script that runs as a whole, to be tested without a paper."""
    import ast
    text = (HARNESS / script).read_text()
    for f in ast.walk(ast.parse(text)):
        if isinstance(f, ast.FunctionDef) and f.name in names:
            exec(ast.get_source_segment(text, f), space)
    return [space[n] for n in names]


def test_boxes_in_text_whatever_pandoc_does(td):
    """The words of \\mbox{$\\gamma$-rays} stay in the text because the box is taken away before pandoc reads it: some versions of pandoc keep such a box, others drop it."""
    from texmath import find_group
    boxes, = _functions("prepare_tex.py", "boxes_in_text", re=re, find_group=find_group)
    assert boxes(r"The \mbox{$\gamma$-rays} and \mbox {two $x$ boats} left.") == r"The $\gamma$-rays and two $x$ boats left."
    for kept in (r"In $a \mbox{ if $b$} c$ here", r"\begin{equation} a \mbox{ when $b$ } \end{equation}", r"\[ a \mbox{ when $b$ } \]", r"A \mbox{plain box}"):
        assert boxes(kept) == kept, kept


def test_heads_in_pieces_in_the_pdf_route(td):
    """A line of the page that the PDF stores as several pieces, all of them heads, is a head for the PDF route too, also with a page number; a line with one word more is text."""
    of_heads, = _functions("assemble_pdf.py", "_of_heads", re=re)
    known = {"BOATS:A.", "EXAMPLE", "Proc.ofRope"}
    for said in ("BOATS:A.EXAMPLEProc.ofRope", "168BOATS:A.EXAMPLE", "EXAMPLE", "BOATS:A.EXAMPLE171"):
        assert of_heads(said, known), said
    for said in ("BOATS:A.EXAMPLEandthetext", "171", "Therope", "", "EXAMPLES"):
        assert not of_heads(said, known), said


def test_run_that_was_killed_while_it_compared(td):
    """While the PDF is read to compare it with the LaTeX result, that result lies aside. A run that is killed then leaves it there: the next run puts it back, and compares again.
    It is left alone while the run that put it there is still going."""
    P = td / "paper"
    for d in ("out", "work/charts"):
        (P / ".latex_route" / d).mkdir(parents=True)
    (P / ".latex_route/out/paper.md").write_text("from the LaTeX")
    (P / ".latex_route/work/charts/fig1.json").write_text("{}")
    (P / "out").mkdir()
    (P / "out/paper.md").write_text("half a PDF")
    gone = subprocess.Popen(["true"])
    gone.wait()
    (P / ".latex_route/run").write_text(str(os.getpid()))
    cli_mod._put_back(P)
    assert (P / "out/paper.md").read_text() == "half a PDF" and (P / ".latex_route").exists()
    (P / ".latex_route/run").write_text(str(gone.pid))
    cli_mod._put_back(P)
    assert (P / "out/paper.md").read_text() == "from the LaTeX" and (P / "work/charts/fig1.json").exists() and not (P / ".latex_route").exists()
    # a real kill in the middle of the comparison, and what the run after it does
    stage = f"import pathlib, time; pathlib.Path({str(td / 'started')!r}).touch(); time.sleep(60)"
    code = (f"import sys; sys.path.insert(0, {str(HARNESS)!r}); import cli, pathlib, os\n"
            f"cli._pdf_is_better(pathlib.Path({str(P)!r}), [('2 PDF route', [sys.executable, '-c', {stage!r}])], dict(os.environ), {{'accounted': 50.0}}, True)")
    run = subprocess.Popen([PY, "-c", code], start_new_session=True)
    for _ in range(300):
        if (td / "started").exists():
            break
        time.sleep(0.1)
    os.killpg(run.pid, signal.SIGKILL)
    run.wait()
    assert (P / ".latex_route/out/paper.md").exists() and not (P / "out/paper.md").exists()
    tried = []
    with mock.patch.object(cli_mod, "_run_stage", lambda cmd, *a, **k: tried.append(cmd) or (1, "")):
        cli_mod._put_back(P)
        assert (P / "out/paper.md").read_text() == "from the LaTeX"
        cli_mod._pdf_is_better(P, [("2 PDF route", ["x"])], {}, {"accounted": 50.0}, True)
    assert tried == [["x"]] and (P / "out/paper.md").read_text() == "from the LaTeX" and not (P / ".latex_route").exists()
    assert "_put_back(P)" in inspect.getsource(cli_mod.run_pipeline)


def test_with_care(td):
    """\"Can you use it?\" is a plain yes only when words of the text are missing and nothing else: a number, a "not", a sign, a word that was put in, a table, a figure or an unread
    font gives "with care", and the line above names the place."""
    import plain_words
    lost = lambda w: [(3, w.split(), w, "the boats of")]
    said = lambda failures, **k: "\n".join(plain_words.explain("FAIL", failures, 9000, k.pop("missing", []), k.pop("added", []), [], [], [], "papers/x", **k))
    plain = said(["unaccounted text"], missing=lost("the harbour"))
    assert "**Can you use it?** Yes. Only words" in plain and "with care" not in plain, plain
    for text, place in ((said(["unaccounted text"], missing=lost("in 1929")), "page 3"), (said(["unaccounted text"], missing=lost("not")), "page 3"), (said(["unaccounted text"], missing=lost("2026a")), "page 3"),
                        (said(["inserted/ungrounded text"], added=[(4, ["not"])]), "line 4"), (said(["inserted/ungrounded text"], added=[(4, ["rope"])]), "line 4"),
                        (said(["signs"], signs=[(2, 7, "5 % of", "5 of")]), "page 2, line 7"), (said(["other numbers"], other=[(2, 7, "in 99.9 percent", "in 9.99 percent")]), "page 2, line 7"), (said(["word order"], order=[(2, 7, "3 and 5", "5 and 3")]), "page 2, line 7"),
                        (said(["figures"]), "A figure is missing"), (said(["tables"]), "A table is missing"), (said(["fonts not checked"]), "fonts"),
                        (said(["unaccounted text"], missing=lost("the harbour"), unknown=2), "page 3")):
        assert "**Can you use it?** Yes, with care" in text and place in text, text
    fifty = [(p, ["rope"], "rope", "a") for p in range(1, 50)] + lost("1929")
    assert '"1929"' in said(["unaccounted text"], missing=fifty)          # among many places, the number is one of those that are shown


def test_order_carries_meaning(td):
    """Words of a formula that the PDF cuts in another way are the same words only in the printed order: no letters or digits in another order, no part of a longer number, none used
    twice, and no "not"."""
    import itertools
    from collections import Counter, defaultdict
    cut, = _functions("validate.py", "cut_elsewhere", re=re, itertools=itertools, Counter=Counter, defaultdict=defaultdict, NEGATIONS={"not", "no"}, operator_letters=defaultdict(list),
                      operator_glyphs=defaultdict(Counter))
    same = lambda printed, ours: cut(printed.split(), [1] * len(printed.split()), ours.split(), Counter())
    for printed, ours in (("a2k", "a 2k"), ("a 2k", "a2k"), ("lett", "l e t t"), ("c1 c2 1 2", "c 1 1 2 c 2"), ("dk 3", "d k 3"), ("expression 5", "expression13 5")):
        assert same(printed, ours), (printed, ours)
    for printed, ours in (("28", "82"), ("83 8", "38 8"), ("1 28", "12 8"), ("13 3", "133"), ("12", "21"), ("2014", "2104"), ("2 m", "12"), ("2023", "1023"), ("2026a", "9026a"), ("12", "1 2"), ("2", "12"),
                          ("a2k", "ak2"), ("is", "this"), ("candidate", "candidates"), ("a a", "a"), ("a2k a", "a 2k"), ("not", "n o t"), ("the boats", "the")):
        assert not same(printed, ours), (printed, ours)


def test_not_beside_another(td):
    """A short word that was put in is found although its letters stand inside a word that the PDF prints there: "not" in "another", "no" in "know", "or" in "work"."""
    main = r"""\documentclass{article}\title{Letters Inside Words}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER To support the work of another reader we know that they cannot count the boats before noon. The list is short.
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    P = td / "paper"
    for right, wrong in (("To support", "Not to support"), ("of another reader", "of not another reader"), ("we know that", "we know no that"), ("the work of", "the work or of"), ("they cannot", "they cannot not")):
        assert right in md
        (P / "out/paper.md").write_text(md.replace(right, wrong))
        out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
        assert "inserted/ungrounded text" in out, (right, wrong, out[-300:])


CHANGES = r"""\documentclass{article}\usepackage{graphicx}\usepackage{verbatim}\title{Changes That Turn a Result}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting the Boats}FILLER The first reader reaches 83.8\% on the lists of 2012, which is a 28\% gain, and 1.28 million boats were seen in 14 harbours. FILLER
To support the work of another reader, we counted $a^2 K + 3 b_1$ boats beside $n \times 512$ rowers, and $p < 0.05$ holds for the lists of 2026a and Hausdorff pairs. FILLER
The temperature was $-3$ degrees on 5 days and 7 nights, see Table 1 and Figure 1 for more. The set of 1,024 ropes is kept at the quay \cite{one,two}. The keeper of the quay reads the lists aloud on every market day, and the rowers of the town correct them.

\begin{figure}[h!]\centering\fbox{Boat 2 of 128 and 34}\caption{The share of 128 boats with 34 rowers each, after 12 weeks in the harbour of the town.}\end{figure}

The mole has no list and no lamp, so its rowers are not connected with the independent keepers\footnote{The first keeper came from the north with two sons, the second one from the south with ten.}, and Pagel's $\lambda$ was $10^{-9}$ there. An independent reader is connected with nobody.

A bell is rung when the last boat is home, so that the lamp at the end of the mole can be put out. The readers of the lists agree in 96.5\% of all cases, and they never met before the end of the year.
\begin{thebibliography}{9}\bibitem{one} A. Pier. Lists of boats. 2003.\bibitem{two} B. Moor. Ropes. 1999.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER, 1).replace("FILLER", "Nobody knows who wrote the oldest of these lists, but its paper is dry and its ink is still black.", 1).replace(
    "FILLER", "In winter the harbour is closed for ships with a deep keel, while small boats can still pass the chain.", 1).replace("FILLER", "The town keeps them all.")


def test_changes_that_must_be_found(td):
    """One small change in paper.md at a time, in the text beside formulas, in a caption, and with the same letters and digits in another order: each fails, on both routes, and the
    lines at the top of the report say that care is needed."""
    res, md, report = latex_paper(td, CHANGES)
    passes(res, md, report)
    Q = td / "pdf_only"
    (Q / "raw").mkdir(parents=True)
    shutil.copy2(td / "paper/raw/paper.pdf", Q / "raw/paper.pdf"), shutil.copy2(td / "paper/raw/metadata.json", Q / "raw/metadata.json")
    subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(Q), "--dir", str(Q), "--route", "pdf"], capture_output=True)
    changes = [("83.8", "38.8"), ("83.8", "8.38"), ("83.8", "883.8"), ("83.8%", "83.8"), ("of 2012", "of 2102"), ("28% gain", "82% gain"), ("1.28 million", "12.8 million"), ("1.28 million", "128 million"),
               ("in 14 harbours", "in 41 harbours"), ("in 14 harbours", "in 144 harbours"), ("To support", "Not to support"), ("of another reader", "of not another reader"), ("512", "521"),
               ("0.05", "0.50"), ("2026a", "9026a"), ("2026a", "2062a"), ("-3 degrees", "3 degrees"), ("on 5 days", "on −5 days"), ("5 days and 7 nights", "7 days and 5 nights"), ("Table 1", "Table 11"),
               ("Figure 1 for", "Figure 2 for"), ("1,024", "1,042"), ("128 boats with", "182 boats with"), ("34 rowers each", "43 rowers each"), ("34 rowers each", "rowers each"), ("12 weeks", "21 weeks"),
               ("they never met", "they met"), ("met before", "not met before"), ("96.5%", "96.5"), ("p < 0.05", "p > 0.05"), ("96.5%", "9.65%"), ("96.5%", "965%"), ("## 1 Counting", "## 2 Counting"), ("Counting the Boats", "Boats the Counting"),
               ("has no list and no lamp", "has list and no lamp"), ("no list and no lamp", "no list and lamp"), ("the independent keepers", "the in dependent keepers"), ("not connected", "notconnected"), ("The mole has no list", "The not mole has no list"),
               ("Lists of boats", "Boats of lists"), ("from the north with two sons, the second one from the south with ten", "from the south with two sons, the second one from the north with ten"),
               ("1 Counting the Boats", "1 No Counting the Boats"), ("1,024 ropes", "1.024 ropes"), ("ink is still black.", "ink is still black. The keeper of the quay reads the lists aloud on every market day."),
               ("mole can be put out. The", "mole can be put out? The"), ("−9", "9"), ("before the end of the year", "before the year of the end"), ("Table 1 and Figure 1", "Table 1 and Figure 3"), ("we counted", "we never counted"), ("the work of another", "the work not of another")]
    for P in (td / "paper", Q):
        md = (P / "out/paper.md").read_text()
        verdict = re.search(r"\*\*Verdict: (\w+)", (P / "out/validation_report.md").read_text())[1]
        assert verdict == "PASS", (P, (P / "out/validation_report.md").read_text()[:1500])

        def one(k, right, wrong):
            right = next((x for x in (right, right.replace("-", "−"), right.replace("−", "-"), right.replace("−", "{-")) if x in md), right)
            if md.count(right) < 1:
                return f"no {right!r} in {P.name}"
            C = td / f"copy_{P.name}_{k}"
            shutil.copytree(P, C, symlinks=True)
            at = md.rindex(right) if "rowers each" in right or "boats with" in right else md.index(right)
            (C / "out/paper.md").write_text(md[:at] + wrong + md[at + len(right):])
            said = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(C)], capture_output=True, text=True).stdout
            text = (C / "out/validation_report.md").read_text()
            failed = re.search(r"(?m)^failures: (\[.*\])", said)          # paper.md alone was changed, so the slim view and the index never fit
            if not set(json.loads(failed[1].replace("'", '"'))) - {"index ranges", "slim view expansion"}:
                return f"{P.name}: {right!r} as {wrong!r} passes"
            return "" if "with care" in text else f"{P.name}: {right!r} as {wrong!r} is said to be usable without care"
        with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) - 1)) as pool:
            bad = [x for x in pool.map(lambda a: one(*a), [(k, *c) for k, c in enumerate(changes)]) if x]
        assert not bad, bad


def test_order_of_sentences(td):
    """inplace.after_each finds the sentence that the PDF prints behind each one, also across a heading and the number of a point in a list; out_of_order names what was moved."""
    import inplace
    a, b, c, d = ("the boats left the harbour".split(), "nobody counted them at noon today".split(), "a bell rang twice that day".split(), "then the lamp went out again".split())
    pdf = [*a, *b, "2", "results", *c, "4", *d]
    said = lambda *order: inplace.after_each(pdf, list(order), {("2", "results")})
    assert said(a, b, c, d) == {0: {1}, 1: {2}, 2: {3}}, said(a, b, c, d)
    assert said(a, c, b, d) == {0: {2}, 2: {1}, 1: {3}}, "the exchanged sentences are not seen"
    assert inplace.out_of_order([10, 20, 30, 40]) == [] and inplace.out_of_order([10, 40, 20, 30]) == [1]


def test_words_at_their_place(td):
    """inplace.at_home compares a paragraph with the place where the PDF prints it, also where another paragraph has nearly the same words; two names that differ only in their lowered part
    are two names."""
    import inplace
    left = "the share of boats with a lamp in the harbour of the town at noon while the market is open".split()
    right = "the share of boats without a lamp in the harbour of the town at night when all the rowers sleep".split()
    pdf = [*left, *"between them stands a long sentence that has nothing to do with either of the two".split() * 6, *right]
    find = lambda ours: inplace.at_home(pdf, ours, [(0, len(ours))], lambda a, b: False, " " + " ".join(pdf) + " ")
    assert not find(left) and not find(right)
    assert find([w.replace("without", "with") for w in right]), "with for without, as in the other caption"
    near = [f"we measured the flow of the {x} in spring and again in autumn and both times the gauge agreed".split() for x in ("alder", "birch", "cedar", "dogwood", "elder")]
    pdf = [w for x in near for w in x]
    assert not find(near[4]) and not find(near[0]), "one of five paragraphs that are nearly the same"
    assert inplace._names("bertbase", "bertlarge") and not inplace._names("boats", "ships")


def test_text_where_no_check_looked(td):
    """A sentence that was put into a block of code, a quotation, the lines before the first heading, or a paper without headings is found; our own sentences there are no alarm."""
    import structure
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    words = norm("the boats left the harbour at noon and nobody counted them")
    grams = set(zip(words, words[1:], words[2:])) | structure.own_words(HARNESS, norm)
    said = lambda t: structure.foreign([(3, t)], grams, "".join(words), norm)
    assert said("> The boats sank in the harbour because nobody had looked.")
    for t in ("> The boats left the harbour at noon.", "for (i = 0; i < n; i++) { boats[i] += 1; }", "\\frac{a}{b} \\quad \\text{for all} \\quad t"):
        assert not said(t), t
    main = r"""\documentclass{article}\title{A Letter Without Headings}\author{Ada Example}\date{}\begin{document}\maketitle
FILLER

The keeper of the lamp reads the lists aloud on every market day, and the rowers of the town correct them before they go home for the night, which is late in summer.
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    P = td / "paper"
    for right, wrong in (("The keeper of the lamp", "All of these lists were later found to be forged by a clerk.\n\nThe keeper of the lamp"), ("reads the lists", "never reads the lists"),
                         ("The keeper of the lamp", "```\nAll of these lists were later found to be forged.\n```\n\nThe keeper of the lamp")):
        assert right in md
        (P / "out/paper.md").write_text(md.replace(right, wrong))
        out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
        assert "inserted/ungrounded text" in out, (wrong, out[-300:])


def test_raised_characters(td):
    """Another exponent, isotope, unit or mark beside the same words is found, whichever way the script is written; two ways to write the same one are no difference."""
    import signs
    printed = ["a mass of 10^{13} km from here and a rate of 5 Gpc^{−3} each year\nthe nucleus ^{31}P was seen in Jones^{2,3} and others today\nwe multiply by 2^{n} here first"]
    find = lambda *lines: signs.compare_scripts(printed, list(enumerate(lines, 1)))[0]
    good = ("a mass of 10^{13} km from here and a rate of 5 Gpc^{-3} each year", "the nucleus ³¹P was seen in Jones^{2},^{3} and others today", "we multiply by 2^n here first")
    assert not find(*good), find(*good)
    for k, right, wrong in ((0, "10^{13}", "10^{31}"), (0, "10^{13}", "1013"), (0, "^{-3}", "^{3}"), (0, "^{-3}", "^{-2}"), (1, "³¹P", "³²P"), (1, "^{2},^{3}", "^{2},^{4}")):
        lines = list(good)
        assert right in lines[k]
        lines[k] = lines[k].replace(right, wrong)
        assert find(*lines), (right, wrong)
    powers = ["the size exponent τ and time exponent τ_{t} truncated there, where F^{s-1} denoted the matrix"]
    other = lambda ours: signs.compare_scripts(powers, [(1, ours)])[0]
    assert not other("the size exponent τ and time exponent τ_t truncated there, where F^{s-1} denoted the matrix")
    assert other("the size exponent τ_t and time exponent τ truncated there, where F^{s-1} denoted the matrix") and other("the size exponent τ and time exponent τ_t truncated there, where F^{s+1} denoted the matrix")
    number = lambda ours: signs.compare_numbers(["we train with a rate of 2e-5 for all boats"], [(1, f"we train with a rate of {ours} for all boats")])[0]
    written = lambda ours: signs.compare_written(["about 46.7% of the 36M sentences and (1, 3) boats"], [(1, ours)])[0]
    assert not written("about 46.7 % of the 36M sentences and (1,3) boats") and written("about 46/7% of the 36M sentences") and written("of the 3 6M sentences and")
    assert not number("`2e-5`") and number("`2e5`")
    cold = lambda ours: signs.compare(["the pellets were stored at - 80 °C for later analysis"], [(1, f"the pellets were stored at {ours} ﹾC for later analysis")])[0]
    listed = [(1, "the last pellets were stored at"), (2, "80 °C for later analysis of the pellets")]
    assert not signs.compare(["the last pellets were stored at - 80 °C for later analysis of the pellets"], listed)[0], "a point of a list in two lines"
    assert not cold("- 80") and not cold("−80") and cold("80")
    assert not number("2e-5") and number("3e-5") and number("2e-4")


def test_numbers_marks_and_floats(td):
    """structure: a number that was put into a formula, the mark of a note behind another word, a table behind one with a higher number, a caption at another figure's file, a key that does
    not fit its reference; the untouched lines are no alarm."""
    import structure
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    printed = "we take the span where j ≥ i is used as a bound for all of the boats, and 30 boats have x2 = 0.25 y there"
    find = lambda t: structure.numbers_nowhere([(1, t)], printed)
    assert not find(printed) and not find("we take the span where j ≥ i is used as a bound for all of the boats, and 30 boats have x_2 = 0.25 y there")
    assert find(printed.replace("≥ i is", "≥ i + 30 is")) and find(printed.replace("0.25 y", "0.35 y"))
    marked = ["we leave out the problematic set.^{8} Both of these models are single models of one single task. More"]
    marks = lambda t: structure.moved_marks([t], marked, norm)
    good = "we leave out the problematic set.[^8] Both of these models are single models of one single task. More"
    assert not marks(good) and marks(good.replace("[^8]", "").replace("single task.", "single task.[^8]"))
    page = ["**Table 1.** Boats.", "", "*Data: `tables/table01.csv`*", "", "Text.", "", "**Table 2.** Lamps.", "", "*Data: `tables/table02.csv`*"]
    man = {"figures": [], "tables": [{"id": "table01", "number": "1"}, {"id": "table02", "number": "2"}]}
    assert not structure.moved_floats(structure.floats(page)) and structure.moved_floats(structure.floats(page[6:] + [""] + page[:6]))
    assert not structure.captions(structure.floats(page), man, lambda lines: None)
    assert structure.captions(structure.floats([page[6], *page[1:6], page[0], *page[7:]]), man, lambda lines: None)
    keys = lambda key, times=1: structure.reference_keys([(1, f"- **[{key}]** Ada Pier and Bo Moor. 2003. Lists of the boats in the harbour.")] * times, norm, lambda t: 1)
    assert not keys("Pier and Moor, 2003") and keys("Pier and Moor, 2004") and keys("Oar, 2003")


def _say(body, front="", preamble=""):
    return rf"""\documentclass{{article}}{preamble}\begin{{document}}{front}
{body}
\end{{document}}
"""


def _noticed(td, main, changes):
    """Convert this paper, which has to pass, then make one change in paper.md at a time: [the changes that no check names as expected]."""
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    P, bad = td / "paper", []
    for right, wrong, name in changes:
        assert right in md, (right, md)
        (P / "out/paper.md").write_text(md.replace(right, wrong, 1))
        out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
        if f"'{name}'" not in out:
            bad.append((right, wrong, name, out[out.rfind("failures:"):][:200]))
    return bad


def test_paper_of_a_few_words(td):
    """A paper of a few words passes when they are right, although eight in a row are nowhere, and fails when a word is put in, doubled, lost or exchanged. It says how many words were compared."""
    main = _say("Cedar observed 540 samples in Harbor.")
    bad = _noticed(td, main, [("540 samples", "450 samples", "text not in the PDF"), ("Harbor.", "Harbor. Deleted 369.", "text not in the PDF"), ("in Harbor", "", "unaccounted text"),
                              ("Cedar observed 540 samples in Harbor.", "Cedar observed 540 samples in Harbor.\n\nCedar observed 540 samples in Harbor.", "copied text")])
    assert not bad, bad
    report = latex_paper(td / "again", main)[2]
    assert "6 of the 6 words of the paper" in report and "the title in paper.md comes from arXiv's data" in report, report[:1500]


def test_front_matter_and_short_lines(td):
    """Text that is not printed, or printed once and there twice, is found before the first heading, among the authors, in a point of a list, in a caption and as a heading's number."""
    main = _say(r"""\section{Results}The lists of the harbour were kept by hand until the new office was built beside the mole. The boats came home late, and their crews were tired.
\begin{itemize}\item $<$5 days of rain\item No gain for Atlas \emph{today}\item Yes is $+$ here\end{itemize}
\begin{figure}[h!]\centering\fbox{Drawing}\caption{No gain}\end{figure}
\section{Northwest}The survey ends here.""", front=r"\maketitle", preamble=r"\title{Lists of the Harbour}\author{Ada Example}\date{}")
    bad = _noticed(td, main, [("## 1 Results", "Deleted 369\n\n## 1 Results", "text not in the PDF"), ("> Ada Example", "> Ada Example\n> Figure 1: No gain", "copied text"),
                              ("> Ada Example", "> Ada Example\n> The survey ends here.", "copied text"), ("> Ada Example", "> Ada Example\n> Bo Sample", "text not in the PDF"),
                              ("<5 days", "5 days", "signs"), ("Atlas *today*", "Atlas*today*", "words joined or cut"), ("Northwest", "North west", "words joined or cut"), ("## 1 Results", "## Results", "other captions or headings"),
                              ("**Figure 1.** No gain", "**Figure 1.** Gain", "other captions or headings"), ("Yes is + here", "Yes is ✓ here", "symbols not in the PDF")])
    assert not bad, bad
    P = td / "paper"
    (P / "out/paper.md").write_text((P / "out/paper.md").read_text().replace("Yes is ✓ here", "Yes is + here").replace("No gain for Atlas", "Gain for no Atlas").replace("were tired", "were tired. The boats came home late, and their crews were tired"))
    out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
    names = json.loads(re.search(r"(?m)^failures: (\[.*\])", out)[1].replace("'", '"'))
    assert names and len(names) == len(set(names)), names


def test_code_and_marks_of_our_own(td):
    """A listing with a command that LaTeX carries out, and the characters with which the converter marks places while it works, are not the paper's text."""
    main = _say(r"""The lists of the harbour were kept by hand until the new office was built beside the mole.
\begin{lstlisting}
A Salem B
\end{lstlisting}
The survey ends here.""", preamble=r"\usepackage{listings}")
    bad = _noticed(td, main, [("A Salem B", "A !\\textbf{Salem}! B", "code not in the PDF"), ("A Salem B", "A |Salem| B", "code not in the PDF"), ("survey ends", "survey \ue500 ends", "internal characters")])
    assert not bad, bad


def test_order_in_a_short_reference_and_a_table_in_a_sentence(td):
    """The year behind the title in a reference of three words is another order; a table that the source has in the middle of a sentence is only said, because every word is right."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    page = passages.Page(norm("Harbor was the final station. Site Zone Lake North. References Kite. 2018. Results. Pier. Boats. 1999"))
    assert passages.reordered([(1, "- **[Kite, 2018]** Kite. *Results.* 2018")], page, norm) and not passages.reordered([(1, "- **[Pier, 1999]** Pier. *Boats.* 1999")], page, norm)
    cut = [(1, "Harbor was"), (9, "the final station.")]
    assert passages.interrupted(cut, {4}, page, norm) and not passages.interrupted(cut, set(), page, norm) and not passages.interrupted([(1, "Harbor was the final station."), (9, "Kite.")], {4}, page, norm)


def test_what_is_no_error_in_short_lines(td):
    """No alarm for a line through words, a link's target, a number that touches a word cut at the end of the line, a command that a listing prints with a space, and the gap that a ligature
    takes up in the text layer."""
    import passages, signs
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    page = passages.Page(norm("the least payofffor the coalition and data 742 archived"))
    found = passages.pieces([(1, "the least payoff for the coalition"), (2, "[data 742](https://example.org/281) archived")], norm)
    assert not passages.not_printed(found, page) and not passages.boundaries(found, page, "the least payofffor the coalition")
    assert signs.markdown("~~old~~ and a ~ b") == "old and a ~ b"
    main = _say(r"""\section{Lists}The lists of the harbour were kept by hand until the new office was built beside the mole.
\begin{verbatim}
\sys
\end{verbatim}
The survey ends here.""", front=r"\maketitle", preamble=r"\title{Lists of the Harbour}\author{Ada Example}\date{}")
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "\\sys")
    # "691Har-/bor": two words, when paper.md has the second one
    from collections import Counter
    import unicodedata
    read, = _functions("validate.py", "norm", re=re, unicodedata=unicodedata, plain=lambda t: t, should_join=lambda a, b, n="": True, word_count=Counter(harbor=1))
    assert read("active 691Har-\nbor was", {"harbor"}) == ["active", "691", "harbor", "was"] and read("active 691Har-\nbar was", {"harbor"})[1] == "691harbar"


def _rewritten(P, C, doc=None, part=None):
    """A copy of the paper P in the folder C, written once more by views.Views from what the conversion kept, with these changes in the document or in its parts: paper.md, paper.slim.md and
    index.json fit each other. Returns the names of the failed checks and the report."""
    from views import Views
    shutil.copytree(P, C, symlinks=True)
    kept, man, meta = (json.loads((C / f).read_text()) for f in ("work/views.json", "work/manifest.json", "raw/metadata.json"))
    V = Views(C / "out", meta, man)
    text = kept["doc"]
    for right, wrong in doc or ():
        assert right in text, (right, text[:900])
        text = text.replace(right, wrong, 1)
    V.parts = {k: tuple(v) for k, v in kept["parts"].items()}
    for right, wrong in part or ():
        k = next(k for k, v in V.parts.items() if right in v[0])
        V.parts[k] = (V.parts[k][0].replace(right, wrong, 1), V.parts[k][1])
    V.write(text)
    out = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(C)], capture_output=True, text=True)
    return json.loads(re.search(r"(?m)^failures: (\[.*\])", out.stdout)[1].replace("'", '"')), (C / "out/validation_report.md").read_text()


def test_title_block_word_for_word(td):
    """The label **Authors:** excuses only the names of raw/metadata.json, in their order and once. Another name, two names exchanged, a second line of authors, a line more, and a claim behind
    a label of ours fail and are named; so does text before the first heading. Valid blocks pass: no authors, a long list, special characters, a local file, a title that differs."""
    text = r"""\section{Observations}The boats left the harbour before noon, and their crews came home late in the evening with fish for the town.
\end{document}"""
    main = r"\documentclass{article}\title{Text Probe}\author{Ada Example\thanks{She counts the boats.}}\date{}\begin{document}\maketitle" + "\n" + text
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    P = td / "paper"
    assert "come from arXiv's data, not from the page; the family names of 1 of the 1 authors are printed" in report, report[:3000]
    said = "**Authors:** Ada Example\n"
    for k, (right, wrong, name, shown) in enumerate([(said, "**Authors:** Deleted 116\n", "title block", "Deleted 116"), (said, "**Authors:** Bo Sample\n", "title block", "Bo Sample"),
                                                     (said, said + "**Authors:** Bo Sample\n", "title block", "Bo Sample"), (said, "**Authors:** Ada Example, Deleted 116\n", "title block", "Deleted 116"),
                                                     (said, said + "**Funding:** Harbour Trust\n", "title block", "Harbour Trust"), ("# Text Probe", "# Deleted Probe", "title block", "Deleted Probe"),
                                                     ("> Ada Example", "> Ada Example  \n> Bo Sample", "title block", "Bo Sample"), ("## 1 Observations", "Deleted 116\n\n## 1 Observations", "text not in the PDF", "Deleted 116"),
                                                     ("## 1 Observations", "**Authors:** Deleted 116\n\n## 1 Observations", "text not in the PDF", "Deleted 116"),
                                                     ("## 1 Observations", "Data: Deleted crews\n\n## 1 Observations", "text not in the PDF", "Deleted crews"),
                                                     ("## 1 Observations", "> **Extraction note:** the crews were bribed.\n\n## 1 Observations", "text not in the PDF", "bribed")]):
        failed, said_so = _rewritten(P, td / f"copy{k}", [(right, wrong)])
        assert name in failed and shown in said_so, (wrong, failed, said_so[:1500])
    assert not _rewritten(P, td / "same")[0]
    # valid title blocks of other kinds, written by the program itself
    many = [f"Ann B. O'Neil-{chr(65 + k % 26)}{chr(97 + k // 26)}é" for k in range(300)]
    for k, change in enumerate([{"authors": []}, {"authors": many}, {"authors": ["Ada *Star* <Example>", "José Müller-Şahin", "李 雷"]}, {"source_type": "local_pdf", "source_file": "a_b*c.pdf", "authors": []},
                                {"title": "A Text $\\alpha$ Probe & More"}, {"authors": ["Ada Example"] * 2}, {"comment": "12 pages", "license": "http://example.org/l", "categories": ["cs.XX", "math.YY"]}]):
        C = td / f"valid{k}"
        shutil.copytree(P, C, symlinks=True)
        meta = json.loads((C / "raw/metadata.json").read_text())
        (C / "raw/metadata.json").write_text(json.dumps({**meta, **change}))
        cp = subprocess.run([PY, str(HARNESS / "assemble.py"), str(C)], capture_output=True, text=True)
        out = subprocess.run([PY, str(HARNESS / "validate.py"), str(C)], capture_output=True, text=True).stdout
        assert cp.returncode == 0 and "\nfailures: []" in out, (change, cp.stderr[-300:], out[-600:])
        if "title" in change:
            assert "differs from the printed title" in (C / "out/paper.md").read_text()


def test_words_of_a_drawing(td):
    """A clause that was put into the words drawn in a figure fails, with the figure and the words named, also beside a single letter of the drawing; the real letters and words do not."""
    main = r"""\documentclass{article}\usepackage{tikz}\title{Drawn Words}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Drawing}FILLER
\begin{figure}[h!]\centering\begin{tikzpicture}\draw (-5,-3) rectangle (5,1);\node at (0,0) {A The boats returned before noon today};\node at (0,-1) {p q lamps y};\node at (0,-2) {Market bell};\end{tikzpicture}
\caption{Boats of the harbour.}\end{figure}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    assert "- A The boats returned before noon today" in md, md
    P, line = td / "paper", "The boats returned before noon today"
    for k, (right, wrong, shown) in enumerate([(line, "The boats returned but crews vanished before noon today", "crews vanished"), (line, "The crews vanished", "crews vanished"),
                                               ("A " + line, "A sad crews vanished B " + line, "sad crews vanished"), ("- Market bell", "- Market bell\n- crews vanished", "crews vanished"),
                                               ("- Market bell", "- Market bell rings never", "rings never"), ("lamps y", "lamps y no lamps burn", "lamps burn")]):
        failed, said = _rewritten(P, td / f"copy{k}", part=[(right, wrong)]) if any(right in v[0] for v in json.loads((P / "work/views.json").read_text())["parts"].values()) else _rewritten(P, td / f"copy{k}", [(right, wrong)])
        assert "drawing text" in failed and re.search(rf"  - L\d+: `Figure 1: [^`]*{shown}", said), (wrong, failed, said[:2500])


def test_nothing_measured_is_no_hundred_percent(td):
    """A paper of one short line has no running text to measure: the report says so and prints no percentage, while the sentences that were compared are still counted."""
    res, md, report = latex_paper(td, _say("Cedar observed 540 samples in Harbor."))
    line = next(l for l in report.splitlines() if "8-gram precision" in l)
    assert "not measured" in line and "%" not in line and "0/0 prose" not in report and "6 of the 6 words" in report, line
    res, md, report = latex_paper(td / "long", _say(r"\section{Boats}" + FILLER))
    assert re.search(r"8-gram precision \(output -> PDF\): \*\*100\.00%\*\* \([1-9]\d*/[1-9]\d* prose tokens\)", report), report[:3000]


def test_a_copy_too_many_is_named(td):
    """Of two copies the report names the one that the page does not have there: among the authors, or in the list of a drawing, not the sentence of the text. A repeat that is printed is none."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    page = passages.Page(norm("We sampled both banks near Cedar. A Checks Retained 708. The end. We sampled both banks near Cedar. Nothing else."))
    text = lambda *lines: passages.pieces(list(enumerate(lines)), norm)
    twice = text("> We sampled both banks near Cedar.", "We sampled both banks near Cedar.", "## A Checks", "Retained 708.", "The end.", "We sampled both banks near Cedar.", "Nothing else.")
    assert [x[0] for x in passages.repeated(twice, page, {0})] == [0] and not passages.repeated(twice[1:], page)
    assert [x[0] for x in passages.repeated(text("Retained 708.", "The end.", "We sampled both banks near Cedar.", "Nothing else.", "Retained 708.", "The end."), page)] in ([4, 5], [0, 5], [4, 1])
    titled = passages.Page(norm("Ada Pier Harbour House Abstract We count boats every day here. Bo Moor wrote it. 7 Lists of ropes"))
    names = text("> Ada Pier", "> Lists of ropes", "We count boats every day here.", "Ada Pier", "Bo Moor wrote it.", "Lists of ropes")
    assert [x[0] for x in passages.repeated(names, titled, {0, 1}, abstract=titled.places("wecountboats")[0])] == [1, 3], "printed above the abstract: the copy below is too many; printed below: the one above"
    words = norm("We saw them. Harbor was Panel 6 a North Figure 1: Sites the final station. The end.")
    shown = passages.Page(words)
    assert passages.cut_in_two(norm("Harbor was the final station"), shown) and not passages.cut_in_two(norm("We saw them the final station"), passages.Page(norm("We saw them by night near the final station")))
    assert passages.cut_in_two(norm("Harbor was the final station"), passages.Page(norm("Harbor was 7 Lists the final station"), pages=[1, 1, 1, 2, 2, 2, 2])), "over the end of a page"
    moved = passages.Page(norm("Harborage was the last one. The survey ends here."))
    assert not passages.cut_in_two(norm("Harborage was the last The survey ends here"), moved), "a word at the wrong place is no float"


def test_caption_of_a_part_once(td):
    """"(a) North" under a part of a drawn figure stands in paper.md as the caption of Figure 1a and not in the list of the words of the drawing too; when it does, the list is named."""
    main = r"""\documentclass{article}\usepackage{subcaption}\title{Parts of a Drawing}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Sites}FILLER
\begin{figure}[h!]\centering\begin{subfigure}{3cm}\fbox{Panel 628}\caption{North}\end{subfigure}\caption{Sites of the harbour.}\end{figure}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "Panel 628")
    assert md.count("(a) North") == 1 and "**Figure 1a.** (a) North" in md, md
    kept = json.loads((td / "paper/work/views.json").read_text())
    where = {"part": [("- Panel 628", "- Panel 628\n- (a) North")]} if any("- Panel 628" in v[0] for v in kept["parts"].values()) else {"doc": [("- Panel 628", "- Panel 628\n- (a) North")]}
    failed, said = _rewritten(td / "paper", td / "copy", **where)
    n = next(k for k, l in enumerate((td / "copy/out/paper.md").read_text().split("\n"), 1) if l == "- (a) North")
    assert "copied text" in failed and f"  - L{n}: `Figure 1: (a) North`: 2 times in paper.md, 1 in the PDF" in said, (failed, said[:2500])


def test_label_that_is_gone(td):
    """A figure without a number in paper.md, whose caption the page prints with one, is found; the word "table" above the numbers of an axis is no caption."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    lines = [(1, "**Figure (unnumbered).**"), (3, "**Table (unnumbered).**"), (5, "The fits are given in table.")]
    assert passages.bare_labels(lines, ["Lake\nFigure 1: No gain\nThe fits are given in table.\n2.5\n3.0"], norm) == [(1, "Figure 1")]
    assert passages.bare_labels(lines, ["Fig. 1. No gain\nTable 2 Rates"], norm) == [(1, "Figure 1"), (3, "Table 2")]
    assert not passages.bare_labels([*lines, (7, "**Figure 1.** No gain")], ["Figure 1: No gain"], norm)


def test_role_mark_and_number(td):
    """The printed title among the authors, a sign in front of the title, a star in front of a line, and a note with another number fail; marks for italics and notes counted from the title's
    note do not."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    main = r"""\documentclass{article}\title{$<$Boats of Cedar}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Notes}The boats left the harbour before noon.\footnotemark[4] \emph{Accepted} lists are kept.\footnotetext[4]{Only in winter.}
\begin{itemize}\item *Accepted later\item third point\end{itemize}
\end{document}
"""
    res, md, report = latex_paper(td, main)
    assert "note numbers" in res["failures"] and "the page has note 4, paper.md has [^1]" in report, (res["failures"], report[:2500])
    found = passages.pieces([(1, "- Accepted later"), (2, "*Accepted* lists are kept.")], norm)
    pages = ["the harbour.4 Accepted lists are kept.\n• *Accepted later\n• third"]
    assert [n for n, _ in passages.lost_stars(found, pages)] == [1] and not passages.lost_stars(passages.pieces([(1, "- \\*Accepted later")], norm), pages)
    notes = lambda mark: passages.note_numbers([(1, f"before noon[^{mark}] they left")], ["left before noon^{4} they left"], norm)
    assert notes(1) == [(1, "before noon", "4", "1")] and not notes(4)
    words = lambda *rows: [[(72.0, y, 300.0, y + h, w, 0, 0, 0) for y, h, w in rows]]
    assert passages.printed_title(words((80, 17, "No"), (80, 17, "Gain"), *[(120 + 12 * k, 10, "boats") for k in range(9)]), norm)[0] == ["no", "gain"]
    assert passages.printed_title(words(*[(120 + 12 * k, 10, "boats") for k in range(9)]), norm) == (None, None)


def test_zero_is_a_measurement(td):
    """measure.py: a share of 0 is printed as 0 and counts, a share that was not measured is a dash and does not; SCAN is no PASS; the median is exact."""
    sys.path.insert(0, str(HARNESS / "tests/first_run"))
    import measure
    row = lambda k, verdict, words, **more: {"id": f"x{k}", "field": "f", "year": 2000, "latex_source": k % 2 == 0, "verdict": verdict, "words_found": words, "seconds": 1, "reasons": [], "unknown_symbols": 0, **more}
    rows = [row(0, "PASS", 100.0), row(1, "SCAN", 99.87), row(2, "FAIL", 0), row(3, "FAIL", None), row(4, "NONE", None), row(5, "FAIL", 99.88, verdict_when_measured="PASS")]
    lines = measure.table(rows).splitlines()
    share = [l.split("|")[7].strip() for l in lines[2:8]]
    assert share == ["100.0", "99.87", "0", "—", "—", "99.88"], share
    assert "1 of 6 end with PASS; with LaTeX source 1 of 3, without 0 of 3. 1 more end with SCAN" in lines[-1] and "1 without a verdict" in lines[-1], lines[-1]
    c = measure.counts([{"id": f"x{k}"} for k in range(8)], rows)
    assert (c["drawn"], c["not_loaded"], c["attempts"], c["without_verdict"], c["words_measured"], c["PASS"], c["SCAN"], c["PASS_when_measured"]) == (8, 2, 6, 1, 4, 1, 1, 2), c
    assert measure.median([99.87, 99.88]) == "99.875" and measure.median([0, None]) == "0" and measure.median([None]) is None and measure.median([99.84, 99.85, 0]) == "99.84"


def _parts_of(box, text):
    return rf"""\documentclass{{article}}\usepackage{{subcaption}}\title{{Parts of a Drawing}}\author{{Ada Example}}\date{{}}\begin{{document}}\maketitle
\section{{Sites}}{text}
\begin{{figure}}[h!]\centering\begin{{subfigure}}{{3cm}}{box}\caption{{North}}\end{{subfigure}}\caption{{Sites of the harbour.}}\end{{figure}}
\end{{document}}
"""


def test_every_printed_word_of_a_drawing_once(td):
    """The list of the words drawn in a figure is compared with that drawing alone, line by line and each occurrence once. A word more, another word, a word that only the text, the caption or
    another figure has, and a word that is gone fail and are named with their figure; labels printed twice, single letters, numbers and several facts in one label pass. The words of the
    paragraph above, cut by the edge of the area, are not in the list."""
    listed = lambda P: [l[2:] for l in (P / "out/paper.md").read_text().split("\n") if l.startswith("- ")]
    read = lambda P: subprocess.run([PY, str(HARNESS / "cli.py"), "read", str(P), "--part", "fig1"], capture_output=True, text=True).stdout
    for name, box, text, want in (("below", r"\fbox{Panel 628}", FILLER, ["Panel 628"]), ("inside_and_below", r"\fbox{\parbox{2.3cm}{Panel 628\par\vspace{8mm}(a) North}}", FILLER, ["Panel 628", "(a) North"]),
                                  ("other_word", r"\fbox{\parbox{2.3cm}{Panel 628\par\vspace{8mm}North}}", FILLER.replace("the harbour", "South Harbour", 1), ["Panel 628", "North"]),
                                  ("labels", r"\fbox{\parbox{2.6cm}{A \hfill 0.5 \hfill B\par\vspace{8mm}A\par\vspace{8mm}East 3, West 4}}", FILLER, ["A 0.5 B", "A", "East 3, West 4"])):
        res, md, report = latex_paper(td / name, _parts_of(box, text))
        P = td / name / "paper"
        passes(res, md, report, "**Figure 1a.** (a) North")
        assert " ".join(listed(P)) == " ".join(want), (name, listed(P))
        assert all(w in read(P) for w in want) and "`parts/fig1.md`" in (P / "out/paper.slim.md").read_text() and "person" not in read(P)
        last = "- " + listed(P)[-1]
        for k, more in enumerate(("- South", "- (a) South", "- S", "- 7", last, "- Harbour", "- Sites")):
            failed, said = _rewritten(P, td / name / f"more{k}", part=[(last, last + "\n" + more)])
            assert "drawing text" in failed and re.search(rf"  - L\d+: `Figure 1: {re.escape(more[2:])}` (?:is not in|stands there more often than in) the drawing", said), (name, more, failed, said[:2500])
            assert more[2:] in read(td / name / f"more{k}")          # what a reader would have been given
        failed, said = _rewritten(P, td / name / "gone", part=[(last, "- Lamp")])
        assert "drawing text" in failed and "is in the drawing and not in the list" in said and "`Figure 1: Lamp` is not in the drawing" in said, (name, failed)
        failed, said = _rewritten(P, td / name / "behind", part=[(last, last + "\n\n- South")])          # behind an empty line it is no point of the list, but text
        assert "text not in the PDF" in failed, (name, failed)


def test_words_of_another_figure(td):
    """Two figures: a word of the second is no word of the first. The same label in two parts, a rotated label, single symbols and a power are right as they are, and a changed one is named."""
    main = r"""\documentclass{article}\usepackage{graphicx,subcaption}\title{Two Drawings}\author{Ada Example}\date{}\begin{document}\maketitle\section{Sites}FILLER
\begin{figure}[h!]\centering\begin{subfigure}{4cm}\fbox{\parbox{3cm}{Panel 628\par\vspace{8mm}$\alpha$\par\vspace{8mm}\rotatebox{90}{Depth}}}\caption{North}\end{subfigure}
\begin{subfigure}{4cm}\fbox{\parbox{3cm}{Panel 628\par\vspace{8mm}$*$ \hfill $x^2$}}\caption{East}\end{subfigure}\caption{First sites.}\end{figure}

The survey goes on.
\begin{figure}[h!]\centering\fbox{\parbox{3cm}{South 7\par\vspace{8mm}$-5$}}\caption{Other sites.}\end{figure}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "**Figure 1.** First sites.", "**Figure 2.** Other sites.")
    P = td / "paper"
    points = [l for l in md.split("\n") if l.startswith("- ")]
    assert points.count("- Panel 628") == 2 and {"- α", "- Depth", "- South 7"} <= set(points), points
    not_drawn, too_often, lost = "is not in the drawing", "stands there more often than in the drawing", "is in the drawing and not in the list"
    for k, (old, new, figure, named) in enumerate((("- α", "- α\n- South 7", 1, [("South 7", not_drawn)]), ("- α", "- β", 1, [("β", not_drawn), ("α", lost)]),
                                                   ("- Depth", "- Death", 1, [("Death", not_drawn), ("Depth", lost)]), ("- α", "- α\n- α", 1, [("α", too_often)]),
                                                   ("- South 7", "- South 7\n- Panel 628", 2, [("Panel 628", not_drawn)]))):
        failed, said = _rewritten(P, td / f"copy{k}", **{"part": [(old, new)]})
        found = re.findall(r"  - L\d+: `Figure (\d+): ([^`]*)` (is .*|stands .*)", said)
        assert "drawing text" in failed and found == [(str(figure), *x) for x in named], (old, new, failed, found, said[:2500])


def test_the_list_is_no_witness_for_itself(td):
    """drawn.py: the saved reading of a drawing is compared with the drawing itself; without the drawing the report says that nobody looked."""
    import drawn
    main = _parts_of(r"\fbox{Panel 628}", FILLER)
    res, md, report = latex_paper(td, main)
    P = td / "paper"
    f = P / "work/charts/fig1.json"
    d = json.loads(f.read_text())
    next(b for b in d["text_blocks"] if b["text"] == "Panel 628")["text"] = "Panel 628 South"
    f.write_text(json.dumps(d))
    failed, said = _rewritten(P, td / "both", part=[("- Panel 628", "- Panel 628 South")])
    assert "drawing text" in failed and "the drawing does not print South" in said, (failed, said[:2500])
    man = json.loads((P / "work/manifest.json").read_text())
    lines = ["**Figure 1.** Sites", "", "Text printed inside the figure, machine-extracted from the vector PDF:", "", "- Panel 628 South"]
    d["crop_of"]["pdf"] = "raw/gone.pdf"
    f.write_text(json.dumps(d))
    odd, gone, unread = drawn.check(P, man, lines)
    assert not odd and not gone and unread == ["Figure 1"], (odd, gone, unread)
    assert drawn.check(P, man, [l.replace("Figure 1.", "Figure 7.") for l in lines])[0][0][1] == "Figure 7"


def test_words_typed_in_a_figure_once(td):
    """"Lake", typed in a figure without any drawing, stands on the page once and in paper.md once; a second copy in the text is named."""
    main = r"""\documentclass{article}\title{Typed Words}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Sites}FILLER
\begin{figure}[h!]\centering Lake\caption{North}\label{f}\end{figure}See Figure~\ref{f}.
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "- Lake")
    assert md.count("Lake") == 1, md
    failed, said = _rewritten(td / "paper", td / "copy", [("See Figure 1.", "Lake\n\nSee Figure 1.")])
    assert "copied text" in failed and re.search(r"  - L\d+: `Lake`: 2 times in paper\.md, 1 in the PDF", said), (failed, said[:2500])


def test_text_is_no_author(td):
    """A letter without a heading: the text under its title is text, on the PDF route too, and no block of authors; when it stands there, it is named. Names, addresses and dates are no text."""
    import passages
    pages = [[(72, 80, "Boats in the Harbour", 18), (72, 110, "Ada Pier and Bo Moor"), (72, 124, "Department of Boats, University of the Harbour"), *_paragraph(150, FILLER.split()), *_paragraph(230, FILLER.split())]]
    P, res, md, report = pdf_paper(td, pages)
    assert res["verdict"] == "PASS" and "> Ada Pier and Bo Moor" in md and "> The first reader" not in md and "\nThe first reader counts" in md, md
    # the paragraph that the page prints twice stands there twice, whole, as two paragraphs below the title block
    assert [l for l in md.split("\n") if "first reader" in l] == [FILLER.strip()] * 2 and md.index("> Department of Boats") < md.index(FILLER.strip()), md
    # an agent's header that has the first paragraph, as an abstract: it stands there and not once more below; the other paragraph is text. A header without the printed title has lost it, and the run fails
    first, other = FILLER, "Every lamp on the mole is lit at dusk by the youngest rower, and it burns until the last boat is back in the harbour."
    Q, _, _, _ = pdf_paper(td / "two", [[(72, 80, "Boats in the Harbour", 18), (72, 110, "Ada Pier and Bo Moor"), *_paragraph(150, first.split()), *_paragraph(260, other.split())]])
    (Q / "agent").mkdir(exist_ok=True)
    for title in ("", "# Boats in the Harbour\n\n"):
        (Q / "agent/header.md").write_text(f"{title}**Authors:** Ada Pier and Bo Moor\n\n> {first}\n")
        (Q / "out/paper.md").unlink()
        cp = subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(Q), "--dir", str(Q), "--route", "pdf", "--json"], capture_output=True, text=True)
        res, md = json.loads(cp.stdout[cp.stdout.index("{"):]), (Q / "out/paper.md").read_text()
        assert res["route"] == "pdf" and res["stopped_in"] is None, (cp.returncode, res, cp.stderr[-1500:])
        if not title:
            assert cp.returncode == 1 and res["verdict"] == "FAIL" and "unaccounted text" in res["failures"], (cp.returncode, res)
    assert cp.returncode == 0 and res["verdict"] == "PASS" and res["failures"] == [], (cp.returncode, res)
    lines = md.split("\n")
    at = {t: [n for n, l in enumerate(lines) if t in l] for t in ("# Boats in the Harbour", "**Authors:** Ada Pier and Bo Moor", first.strip(), "*Extracted by the PDF route", other)}
    assert all(len(n) == 1 for n in at.values()) and md.count("first reader") == 1 and md.count("lamp on the mole") == 1, (at, md)
    (printed,), (names,), (abstract,), (end,), (text,) = at.values()
    assert printed < names < abstract < end < text and lines[abstract].strip() == "> " + first.strip() and lines[text] == other, (at, md)          # the header ends above the note on the route
    man = json.loads((P / "work/manifest.json").read_text())
    man["title_block"]["author"].append(FILLER)
    (P / "work/manifest.json").write_text(json.dumps(man))
    failed, said = _rewritten(P, td / "copy", [("> Department of Boats, University of the Harbour", "> Department of Boats, University of the Harbour  \n> " + FILLER)])
    assert "text among the authors" in failed and "`The first reader counts every boat" in said, (failed, said[:2500])
    P, res, md, report = pdf_paper(td / "short", [[(72, 80, "Boats in the Harbour", 18), (72, 110, "Ada Pier, Department of Boats, University of the Harbour, Quay Street 12, Cedar Town"), (72, 140, "Cedar has 810 boats, 47 rowers and 3 lamps.")]])
    assert "> Cedar has 810 boats, 47 rowers and 3 lamps." in md and res["failures"] == ["text among the authors"], (res["failures"], md)          # a wrong reading of the PDF route, and named
    res, md, report = latex_paper(td / "title", r"\documentclass{article}\title{Boats}\author{Ada Example}\date{}\begin{document}\maketitle\end{document}")          # nothing else is printed
    passes(res, md, report, "> Ada Example")
    P, res, md, report = pdf_paper(td / "names", [[(72, 80, "Boats in the Harbour", 18), (72, 110, "Ada Pier and Bo Moor of the harbour"), (72, 124, "Department of Boats, University of the Harbour, Quay Street 12, Cedar Town")]])
    assert "text among the authors" not in res["failures"], res["failures"]
    for t in ("Ada Pier, Bo Moor and the members of the boat group of the harbour of Cedar", "Received 3 May 2019; revised 7 June 2019; accepted in its final form on the last day of the year.",
              "These authors contributed equally to this work.", "Correspondence to the first author at ada@example.org, who keeps the lists of the harbour for all of us."):
        assert not passages.is_prose(t), t


def test_captions_told_by_their_words(td):
    """The number of a caption is the one that the page prints in front of its words, also in another type, in a line of its own or before the end of a page. A caption that the page prints
    without a number has none, whatever "Table 2" in a sentence or the numbers of an axis say; and calling it unnumbered is no invented text."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    say = lambda label, page, **k: passages.caption_numbers([(1, f"**{label}.** Rates of the boats")], passages.Page(norm(page), **k), norm)
    text = " They count them. Table 2 shows the rates. "
    for page in ("Table 2: Rates of the boats", "Table\n2: Rates of the boats", "Table2. Rates of the boats", "Table 7\n2: Rates of the boats"):
        assert not say("Table 2", text + page) and say("Table (unnumbered)", text + page) == [(1, "Table 2: Rates of the boats")], page
    for page in (text + "Rates of the boats", "given in table. 2.5 3.0 Rates of the boats"):
        assert not say("Table (unnumbered)", page) and say("Table 2", page) == [(1, "Rates of the boats, without a number")], page
    gauge = r"\makeatletter\renewcommand{\@makecaption}[2]{%s}\makeatother"
    for name, cap, right in (("wrapped", r"\centerline{Table}\centerline{\thetable: #2}", "Table 2"), ("bare", r"\centerline{#2}", "Table (unnumbered)")):
        main = r"\documentclass{article}\title{Rates of Boats}\author{Ada Example}\date{}" + gauge % cap + r"\begin{document}\maketitle\section{Sites}Table 2 shows the rates. " + FILLER + r"""

\setcounter{table}{1}\begin{table}[h!]\centering\caption{Rates of the boats}\begin{tabular}{ll}arm&value\\East&948\\West&139\\\end{tabular}\end{table}
\end{document}
"""
        res, md, report = latex_paper(td / name, main)
        said = re.search(r"\*\*(Table [^*]*)\.\*\* Rates", md)[1]
        P = td / name / "paper"
        for k, label in enumerate(("Table 2", "Table (unnumbered)")):
            C = td / name / f"copy{k}"
            shutil.copytree(P, C, symlinks=True)
            man = json.loads((C / "work/manifest.json").read_text())
            man["tables"][0]["number"] = "2" if k == 0 else None
            (C / "work/manifest.json").write_text(json.dumps(man))
            shutil.rmtree(td / name / f"view{k}", ignore_errors=True)
            in_doc = f"**{said}.**" in json.loads((C / "work/views.json").read_text())["doc"]
            change = [(f"**{said}.**", f"**{label}.**")]
            failed, report = _rewritten(C, td / name / f"view{k}", **({"doc": change} if in_doc else {"part": change}))
            assert ("other captions or headings" in failed) == (label != right) and (label != right or not failed), (name, label, failed, report[:2500])


def test_equations_that_the_program_writes(td):
    """A paper without an agent's notes. Its equations are written from the LaTeX, with [braced below: ...] and cancel(...) in our words, one of them printed twice, and B_s^2 beside a formula that
    is like it. They pass as they are, and each word, sign or index that is changed fails, also in the second copy. On the PDF route the glyphs of the display decide."""
    import meaning
    equation = r"D = \underbrace{(1-s)\,K}_{\text{price of public boats}} + \underbrace{r\,L}_{\text{rent of the old mole}} - \cancel{\frac{a}{b}}"
    main = r"""\documentclass{article}\usepackage{amsmath,cancel}\title{Rent of Boats}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Rent}FILLER
\begin{equation}EQUATION\end{equation}
FILLER
\begin{equation}p_j = \frac{((R/A_K)^{1-v}-W^{1-v})}{B_j}\,dI_j + (1-v)q\end{equation}
The keeper of the lamp reads the lists aloud on every market day.
\begin{equation}D = s\,\frac{(R/A_K)^{1-v}W^{1-v}}{B_s^2}\,dI_s - (1-v)q\end{equation}
\appendix\section{Rent Once More}The rent is the same in the winter, when nobody rows.
\begin{equation*}EQUATION\tag{1}\end{equation*}
\end{document}
""".replace("FILLER", FILLER).replace("EQUATION", equation)
    res, md, report = latex_paper(td, main)
    text = "(r L) [braced below: rent of the old mole] - cancel(a/b) (1)"
    passes(res, md, report, "[braced below: price of public boats]", "/(B_s^2) dI_s")
    assert md.count(text) == 2, md
    P = td / "paper"
    first = md[:md.index(text)].count("[braced below: price") and "[braced below: price of public boats] + " + text
    assert first and md.count(first) == 2
    for k, (old, new) in enumerate((("price of public boats", "price of hidden lamps"), ("(r L)", "(r M)"), ("- cancel(a/b)", "- a/b"), ("] + (r", "] - (r"))):
        for copy in (0, 1):
            parts = first.replace(old, new) if copy == 0 else None
            change = [(first, parts)] if copy == 0 else [(first, "THE FIRST"), (first, first.replace(old, new)), ("THE FIRST", first)]
            failed, said = _rewritten(P, td / f"copy{k}{copy}", change)
            assert "equation 1 meaning" in failed, (old, new, copy, failed)
    failed, said = _rewritten(P, td / "index", [("/(B_s^2) dI_s", "/(B_j^2) dI_s")])
    assert "equation 3 meaning" in failed, failed
    man = {"route": "pdf", "equations": [{"id": "eq1", "number": None, "numbers": [], "latex": None, "glyphs": "NPV=−Investment cost0+Cash flowi", "glyphs_unmapped": 0}]}
    block = "**Unnumbered equation (eq1).**\n\n```text\nNPV = −Investment cost_0 + Cash flow_i\n```\n"
    assert meaning.lines_of_right_equations(td, man, "a\n" + block) == {4}
    for wrong in (block.replace("−", ""), block.replace("Cash flow", "Cash lost flow"), block.replace("cost", "gain")):
        assert not meaning.lines_of_right_equations(td, man, wrong), wrong


def test_lowered_letter_in_front_of_a_power(td):
    """signs.py: B_s^2 has a lowered s, as the PDF prints it, so it is not compared with the B_j of a formula that is like it. B_j^2 in its place is another letter."""
    import signs
    printed = ["the unit cost is (R/A_{K})^{1−v}W^{1−v} B^{2}_{s} dI_{s} and more of it"]
    like = (1, "it falls by ((R/A_K)^{1-v}-W^{1-v})/B_j dI_j and more of it")
    say = lambda t: signs.compare_scripts(printed, [like, (3, t)])[0]
    right = "the unit cost is ((R/A_K)^{1-v}W^{1-v})/(B_s^2) dI_s and more of it"
    assert not say(right), say(right)
    assert signs.compare_scripts(printed, [(3, right.replace("B_s^2", "B_j^2"))])[0]


def test_our_labels_are_no_printed_words(td):
    """structure.py: "y-axis:" in front of a printed label is ours. The label itself has to be printed."""
    import structure
    norm = lambda t: re.findall(r"[a-z0-9]+", t.lower())
    page = norm("Boats of the Old Harbour. Lamp Dev Accuracy. Rowing Steps (Thousands).")
    say = lambda t: structure.foreign([(1, t)], set(zip(page, page[1:], page[2:])), "".join(page), norm)
    assert not say("title: Boats of the Old Harbour · x-axis: Rowing Steps (Thousands) · y-axis: Lamp Dev Accuracy")
    assert say("x-axis: Rowing Steps (Thousands) · y-axis: Lamp Test Failure of Nobody") == [(1, "Lamp Test Failure of Nobody")]


def _drawing(words):
    """A figure file of our own: a PDF with these words."""
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=120)
    for k, w in enumerate(words.split()):
        page.insert_text((20, 25 + 18 * k), w)
    return doc.tobytes()


def test_printed_once_published_once(td):
    """The converter reads the top of page 1 in several ways: a permission above the title is text and no author, "Corresponding author(s)" stands there with its label and in no note as well, and the day in
    the head of the page is in the authors' block or in the margin's line. What the page prints twice stays twice."""
    from views import auto_header
    import passages
    permission = "Permission is granted to reproduce the lists and the figures of this paper only for use in the reports of the harbour town."
    main = r"""\documentclass{article}\title{Lists of Boats}\author{Ada Pier\\ Harbour Office\\ \texttt{ada@example.org} \And Bo Moor\\ Harbour Office\\ \texttt{bo@example.org}}\date{}
\newcommand{\And}{\\[2ex]}\begin{document}
\begin{center}\large PERMISSION\end{center}
\maketitle
\section{Counting}FILLER
\end{document}
""".replace("FILLER", FILLER).replace("PERMISSION", permission)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "Ada Pier")
    assert md.count(permission) == 1 and "> Permission" not in md and md.count("ada@example.org") == 1, md
    P = td / "head"
    (P / "raw").mkdir(parents=True)
    doc = pymupdf.open()
    page = doc.new_page()
    for y, t in ((60, "Harbour Town Journal"), (100, "Lists of Boats"), (130, "Ada Pier"), (150, "Office of the Harbour"), (170, "Office of the Harbour"), (400, "We count."), (760, "Corresponding author(s): ada@example.org"), (775, "Office of the Harbour")):
        page.insert_text((72, y), t)
    doc.save(P / "raw/paper.pdf")
    meta = {"id": "x", "title": "Lists of Boats", "authors": ["Ada Pier"], "links": {}}
    block = {"title": "Lists of Boats", "author": ["Ada Pier", "Office of the Harbour", "Office of the Harbour"], "correspondingauthor": "ada@example.org", "source": "pdf",
             "page_notes": ["Corresponding author(s): ada@example.org", "Office of the Harbour", "Kept by the town"]}
    head = auto_header(P, meta, {"title_block": block}, "the PDF", venue=False)
    assert head.count("ada@example.org") == 1 and head.count("Office of the Harbour") == 3 and "- Kept by the town" in head, head


def test_title_page_that_is_text(td):
    """A title page that the author has typed as text, with an address that the page prints twice, a reference that is set like a note at the foot of page 1, and a note with the word "published", which looks
    like a line of the class: each line stands in paper.md as often as the PDF prints it, and the notes behind the names are not lost."""
    main = r"""\documentclass{article}\begin{document}
\begin{center}{\bf Boats of the Old Harbour}\\[2ex]
Report 47/05\\ Ada Pier\footnote{E-mail: ada@example.org} and Bo Moor\footnote{Most of these lists were published in the harbour town.}\\
$^1$Department of Boats\\ University of the Harbour\\ $^2$Department of Ropes\\ University of the Harbour\end{center}
\section{Counting}FILLER The lists are old \cite{quay}.
{\footnotesize\begin{thebibliography}{1}\bibitem{quay} C. Quay. Ropes and Sails 67, 12, 1999.\end{thebibliography}}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "Boats of the Old Harbour", "ada@example.org")
    for t, n in (("Report 47/05", 1), ("Department of Boats", 1), ("Department of Ropes", 1), ("University of the Harbour", 2), ("ada@example.org", 1), ("Most of these lists were published", 1), ("Ropes and Sails 67", 1)):
        assert md.count(t) == n, (t, md)

    # Two report lines above a title written across two lines, with a ligature in the PDF.
    first = r"""\documentclass{article}\pdfglyphtounicode{fi}{FB01}\begin{document}\vspace*{1ex}
\begin{flushright}Report 47/05\\ Harbour Office 31/04\\ \end{flushright}
\vspace{2ex}
\begin{center}
{\Large {\bf Boats of the fishing fleet \\ \vspace{1ex} at the Old Harbour}}\\
\vspace{2ex} {\large \bf Ada Pier\,\footnote{\noindent E-mail: {\tt ada@example.org}},
Bo Moor\,\footnote{\noindent E-mail: {\tt bo@example.org}} and Cy Quay\,${}^{1,}$\footnote{\noindent E-mail: {\tt cy@example.org}}}\\
\vspace{2ex} {${}^1$}\em Department of Boats\\ University of the Harbour\\
\vspace{2ex} {${}^3$} Department of Ropes\\ University of the Harbour\\ Cedar Town\\
\vspace{2ex} {${}^2$\em \it Department of Sails\\ School of Wind\\ South Quay}
\end{center}
\begin{abstract}\noindent We count boats and compare two lists of them. FILLER\end{abstract}
\newpage\section{Counting}FILLER
\end{document}""".replace("FILLER", FILLER * 5, 1).replace("FILLER", FILLER)
    # The metadata stops at the first centered line. No section separates the keywords from the text.
    # The last page has only figures, after the bibliography.
    second = r"""\documentclass{article}\usepackage{graphicx}\begin{document}
\centerline{\bf Boats of the Old Harbour}
\medskip
\centerline{\bf The northern fleet}
\bigskip
\centerline{Ada Pier$^1$ and Bo M\"uller$^2$}
\bigskip
\centerline{University of the Harbour}
\bigskip
$^1$ Department of Boats

$^2$ Department of Ropes\\
\begin{abstract}We count boats and compare two lists of them. FILLER\end{abstract}
Keywords: cedar, harbour\medskip

The lists are old \cite{quay}. FILLER
\newpage FILLER
\newpage\begin{thebibliography}{1}\bibitem{quay} C. Quay. A list of vessels and crews in use at the harbour. Ropes and Sails 67, 12, 1999.\end{thebibliography}
\clearpage
\begin{figure}[h!]\includegraphics{north}\caption{Boats at the pier.}\end{figure}
\begin{figure}[h!]\includegraphics{south}\caption{Ropes at the quay.}\end{figure}
\end{document}""".replace("FILLER", FILLER)
    title = "Boats of the fishing fleet at the Old Harbour"
    reports = latex_paper(td / "reports", first, metadata_title=title)
    # A last \\ before \end{center} leaves the same eight printed address lines.
    last_break = first.replace("South Quay}", r"South Quay}\\")
    assert last_break != first
    reports_break = latex_paper(td / "reports_break", last_break, metadata_title=title)
    report_order = ("Report 47/05", "Harbour Office 31/04", "# " + title, "Ada Pier", "Bo Moor", "Cy Quay", "Department of Boats",
                    "Department of Ropes", "Department of Sails", "South Quay", "## Abstract", "We count boats", "## 1 Counting")
    drawings = latex_paper(td / "drawings", second, [("north.pdf", _drawing("Waves 5200 5400")), ("south.pdf", _drawing("Tides 7400 7600"))],
                           metadata_title="Boats of the Old Harbour")
    for folder, (res, md, report), order in (
        ("reports", reports, report_order),
        ("reports_break", reports_break, report_order),
        ("drawings", drawings, ("# Boats of the Old Harbour", "The northern fleet", "Ada Pier", "Bo Müller", "University of the Harbour",
                                "Department of Boats", "Department of Ropes", "## Abstract", "We count boats", "Keywords:", "The lists are old",
                                "## References", "Boats at the pier.", "Ropes at the quay."))):
        paper = td / folder / "paper"
        with pymupdf.open(paper / "raw/paper.pdf") as pdf:
            if folder != "drawings":
                assert pdf[0].get_text().count("ﬁshing") == 1
                block = json.loads((paper / "work/manifest.json").read_text())["title_block"]
                assert block["title_from_body"] and block["title"] == title.replace("fi", "ﬁ") and "ﬁshing" in block["source_text"]
            else:
                assert len(pdf) == 4 and "References" in pdf[2].get_text()
                assert all(t in pdf[3].get_text() and t not in pdf[0].get_text() for t in ("Waves", "5200", "Tides", "7400"))
        for view in (md, (paper / "out/paper.slim.md").read_text()):
            text = unicodedata.normalize("NFKC", view)
            assert "differs from the printed title" not in text and "Also printed on page 1" not in text, text
            assert all(text.count(t.lstrip("# ")) == 1 for t in order), text
            at = [text.index(t) for t in order]
            assert at == sorted(at) and "\n\n## Abstract\n\n" in view, text
            if folder != "drawings":
                assert "# " + title in view.splitlines(), view
                assert text.count("Boats of the fishing fleet") == text.count("at the Old Harbour") == 1, text
                assert text.count("University of the Harbour") == 2 and text.count("@example.org") == 3, text
                assert all(text.count(f"[^{i}]") == 2 for i in (1, 2, 3)) and "^{1,}[^3]" in text, text
                address = ("Department of Boats", "University of the Harbour", "^3 Department of Ropes", "University of the Harbour",
                           "Cedar Town", "^2Department of Sails", "School of Wind", "South Quay")
                html = subprocess.check_output(["pandoc", "--sandbox", "-f", "gfm", "-t", "html", "--wrap=none"], input=view, text=True)
                assert "</strong><br />\n^1<em>" + "<br />\n".join(address) + "</em></p>" in html, html
                assert "**  \n^1*" + "  \n".join(address) + "*\n\n## Abstract" in view, view
            else:
                assert "Ada Pier^1 and Bo Müller^2" in text and "^1 Department of Boats" in text and "^2 Department of Ropes" in text, text
                assert all(t not in text.split("## References")[0] for t in ("Waves", "5200", "Tides", "7400")), text
        index = json.loads((paper / "out/index.json").read_text())
        if folder == "drawings":
            assert all(md.count(t) == 1 for t in ("Waves", "5200", "Tides", "7400")), md
            assert [o["id"] for o in index["objects"]] == ["fig1", "fig2"]
            for obj, label in zip(index["objects"], ("Waves", "Tides")):
                assert label in md.encode()[obj["byte_start"]:obj["byte_end"]].decode()
                assert label in (paper / "out" / obj["part"]).read_text()
        heading, abstract = index["sections"][:2]
        assert unicodedata.normalize("NFKC", heading["title"]) == index["paper"] and abstract["title"] == "Abstract"
        assert md.splitlines()[heading["line_start"] - 1] == "# " + heading["title"]
        assert md.encode()[heading["byte_start"]:].startswith(("# " + heading["title"] + "\n").encode())
        assert md.splitlines()[abstract["line_start"] - 1] == "## Abstract" and md.encode()[abstract["byte_start"]:].startswith(b"## Abstract\n")
        for section in (heading, abstract):
            lines = md.splitlines(keepends=True)[section["line_start"] - 1:section["line_end"]]
            assert md.encode()[section["byte_start"]:section["byte_end"]].decode() == "".join(lines)
        if folder != "drawings":
            assert heading["title"] == index["paper"] == title
            hits = subprocess.check_output([PY, "-B", str(HARNESS / "cli.py"), "read", str(paper), "--search", title, "--json"], text=True)
            assert json.loads(hits) == [{"line": heading["line_start"], "section": title, "text": "# " + title}]
        assert "The heading matches the centered LaTeX title and the printed page." in report
        passes(res, md, report)


def test_labels_typed_around_a_drawing(td):
    """Labels that the LaTeX types around the files of a figure stand on the page one by one, and paper.md has them in one line: no sentence. One that the page does not print is named."""
    main = r"""\documentclass{article}\usepackage{graphicx}\title{Two Networks}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Boats}FILLER
\begin{figure}[h!]\centering\begin{tabular}{ccc}1 au & 10 au & 100 au med.\\ network full & \includegraphics[width=2cm]{one.pdf} & network ProDiMo\\ tiny & \includegraphics[width=2cm]{two.pdf} & harbour net\end{tabular}\caption{Networks.}\end{figure}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("one.pdf", _drawing("masts sails ropes")), ("two.pdf", _drawing("tiller anchor deck"))])
    passes(res, md, report, "- around the panels (typed in the LaTeX): ")
    line = next(l for l in md.split("\n") if "around the panels" in l)
    P = td / "paper"
    man = json.loads((P / "work/manifest.json").read_text())
    f = next(f for f in man["figures"] if f.get("source_text"))
    f["source_text"] = f["source_text"].replace("ProDiMo", "Unprinted")
    (P / "work/manifest.json").write_text(json.dumps(man))
    failed, said = _rewritten(P, td / "copy", part=[(line, line.replace("ProDiMo", "Unprinted"))])
    assert "drawing text" in failed and "is typed in the LaTeX, but the PDF does not print Unprinted" in said, (failed, said[:2500])


def test_drawing_with_repaired_letters(td):
    """A drawing whose font has no table of its characters: glyphs.py has read them from their shape into work/text.pdf, and the list of drawn words is compared with that file."""
    import drawn
    (td / "raw").mkdir(), (td / "work").mkdir()
    for name, words in (("raw/paper.pdf", ()), ("work/text.pdf", ("observed", "LEP", "0.5"))):
        doc = pymupdf.open()
        page = doc.new_page()
        for k, w in enumerate(words):
            page.insert_text((100, 100 + 20 * k), w)
        page.insert_text((72, 400), "Figure 1. Rates of the boats.")
        doc.save(td / name)
    man = {"route": "pdf", "text_pdf": "work/text.pdf", "figures": [{"id": "fig1", "number": "1", "page": 1, "bbox": [80, 80, 300, 200], "source_text": "observed\nLEP\n0.5"}]}
    lines = ["**Figure 1.** Rates of the boats.", "", "Text printed inside the figure, machine-extracted from the PDF text layer:", "", "- observed", "- LEP", "- 0.5"]
    assert drawn.check(td, man, lines) == ([], [], [])
    assert {(x[1], x[2]) for x in drawn.check(td, man, [*lines, "- Lamp"])[0]} == {("Figure 1", "Lamp")}
    man["figures"][0]["source_text"] += "\nLamp"          # the program's own reading is no witness
    assert "is not printed there: lamp" in drawn.check(td, man, [*lines, "- Lamp"])[0][0][3]


def test_one_number_of_an_axis_above_a_caption(td):
    """"The scale is given in table.", then 2.5 in a line of its own, then a caption that the class prints without a number: the 5 is no number of the table. The right reading passes, and every number
    that is put into it fails. A label in small letters without a full stop, "table 2", and one with a full stop, "Table. 2", stay labels."""
    import passages
    main = r"""\documentclass{article}
\makeatletter
\long\def\@makecaption#1#2{%
  \par\centerline{#2}\par\vskip5pt}
\makeatother
\title{Rates of Boats}\author{Ada Example}\date{}
\begin{document}\maketitle
\section{Sites}FILLER

The scale is given in table.\par
\noindent 2.5\par
\setcounter{table}{1}
\begin{table}[h!]\centering
\caption{Rates}
\begin{tabular}{lr}
Arm&Value\\East&2\\West&5
\end{tabular}
\end{table}
FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    P = td / "paper"
    assert "in table. 2.5 Rates Arm" in _printed(P)
    said = re.search(r"\*\*(Table [^*]*)\.\*\* Rates", md)[1]
    for k, number in enumerate((None, "1", "2", "5")):
        C, label = td / f"paper{k}", f"Table {number or '(unnumbered)'}"
        shutil.copytree(P, C, symlinks=True)
        man = json.loads((C / "work/manifest.json").read_text())
        man["tables"][0]["number"] = number
        (C / "work/manifest.json").write_text(json.dumps(man))
        failed, report = _rewritten(C, td / f"view{k}", [(f"**{said}.**", f"**{label}.**")])
        assert failed == ([] if number is None else ["other captions or headings"]) and ("`Rates, without a number`" in report) == (number is not None), (label, failed, report[:2500])
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    def says(label, *texts):
        words = [norm(t) for t in texts]
        return passages.caption_numbers([(1, f"**{label}.** Rates of the boats")], passages.Page(sum(words, []), ended=passages.sentence_ends(texts, words, norm)), norm)
    for page in ("table 2\nRates of the boats", "Table. 2: Rates of the boats", "Table 2.\nRates of the boats", "See the table. Table 2: Rates of the boats"):
        assert not says("Table 2", page) and says("Table (unnumbered)", page) == [(1, "Table 2: Rates of the boats")], page
    for texts in (("It is given in table.\n2.5\nRates of the boats",), ("It is given in table.\n2", "Rates of the boats")):
        assert not says("Table (unnumbered)", *texts) and all(says(f"Table {n}", *texts) for n in (1, 2, 5)), texts


def test_integral_and_prime(td):
    """An equation written by an agent, against its LaTeX: an integral sign that is gone and a prime that is gone from a letter with scripts fail; every usual way to write them passes. An
    equation that the program rendered itself has to be that rendering, sign by sign."""
    import meaning
    P = td / "paper"
    (P / "agent/equations").mkdir(parents=True), (P / "out").mkdir()
    latex = r"E = \int (r + 3)\,\mathrm{d} u'_k - \operatorname{var}(z)"
    def said(block, tex=latex, agent=True):
        f = P / "agent/equations/eq1.md"
        f.unlink(missing_ok=True)
        if agent:
            f.write_text(f"```text\n{block}\n```\n")
        (P / "out/paper.md").write_text(f"**Eq. (1).**\n\n```text\n{block}\n```\n")
        return meaning.check_equations(P, P / "out", {"equations": [{"id": "eq1", "number": "1", "numbers": ["1"], "latex": tex}]})
    good = "E = ∫ (r + 3) d u′_k − var(z)"
    for block in (good, good.replace("′", "'"), good.replace("u′_k", "u_k′"), good.replace("u′_k", "u^{′}_k"), good.replace("u′_k", "u_{k}^′")):
        assert not said(block)[1], (block, said(block)[0])
    for wrong, name in (("∫ ", "∫"), ("′", "u'_k")):
        rep, fails = said(good.replace(wrong, "", 1))
        assert fails == ["equation 1 meaning"] and name in rep[-1], (wrong, rep)
    assert said(good.replace("u′_k", "u_{k′}"))[1] and said(good.replace("u′_k", "u″_k"))[1] and said(good.replace("∫", "∮"))[1]
    for tex, block in ((r"x''_i + y_{k'} = \oint f'^2", "x″_i + y_{k′} = ∮ f′^2"), (r"\hat{u}'_{k,j} + g_{n'}'", "û′_{k,j} + g′_{n′}"), (r"y_{k'} + v_{\max}", "y_k′ + v_{max}")):
        assert not said(block, tex)[1], said(block, tex)[0]
        assert said(block.replace("′", "", 1).replace("″", "′", 1), tex)[1], block
    own = meaning.tex_to_text(latex).strip() + " (1)"
    assert not said(own, agent=False)[1] and "as rendered from the LaTeX" in said(own, agent=False)[0][-1]
    for wrong, right in (("'", ""), ("∫ ", ""), ("r + 3", "r - 3"), ("(r", "[r")):
        assert said(own.replace(wrong, right, 1), agent=False)[1] == ["equation 1 meaning"], wrong


def test_box_beside_a_sentence(td):
    """A box of four lines beside a sentence, and a kern whose unit touches the next word. From the LaTeX the words are right. The PDF has the sentence at the height of the box's third line, and the
    PDF route puts it between "last" and "one.": that is a wrong reading, and it has to fail and be named."""
    main = r"""\documentclass{article}\begin{document}
The lists of the harbour were kept by hand until the new office was built beside the mole.
\begin{verbatim}
\sys
\end{verbatim}
\parbox{4.4cm}{\hyphenation{Har-bor}Boats 691\kern0ptHarborage Harborage Harborage was the last one.} The survey ends here.
\end{document}
"""
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "691Harborage Harborage Harborage was the last one.", "\\sys")
    P = td / "paper"
    subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P), "--route", "pdf"], capture_output=True)
    md, report = (P / "out/paper.md").read_text(), (P / "out/validation_report.md").read_text()
    assert ("was the last one." in md) == ("**Verdict: PASS" in report) and "last The survey ends here. one." in md and "other words in place" in report[:300], (report[:900], md[-600:])


def test_letter_in_a_circle(td):
    """A letter in a circle that the PDF prints as a letter and a ring, "r" and "O" on top of each other, is no missing word; the same two letters without a circle in paper.md are."""
    main = r"""\documentclass{article}\title{Marks}\author{Ada Example}\date{}\begin{document}\maketitle\section{Marks}FILLER The lists with the mark MARK are kept in the harbour office for ever.
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main.replace("MARK", r"\textcircled{r}"), published=main.replace("MARK", r"r\kern-0.55em O"))
    passes(res, md, report, "ⓡ")
    failed, said = _rewritten(td / "paper", td / "copy", [("mark ⓡ are", "mark are")])
    assert "unaccounted text" in failed, (failed, said[:1500])


def test_footer_of_a_class_once(td):
    """The line that a journal's class prints at the foot of page 1 stands in paper.md once, in a paper of a few words too; a second copy is named."""
    if not can_run(subprocess.run(["kpsewhich", "elsarticle.cls"], capture_output=True, text=True).stdout.strip(), "footer of a class", "needs the class elsarticle"):
        raise Skip("elsarticle is not installed")
    main = r"""\documentclass{elsarticle}\makeatletter\def\ps@pprintTitle{\let\@oddhead\@empty\let\@evenhead\@empty\def\@oddfoot{\footnotesize\itshape Preprint submitted to Elsevier\hfill May 3, 2024}\let\@evenfoot\@oddfoot}\makeatother

\begin{document}\begin{frontmatter}\title{Regional Estimates}\author{Ada Example}\end{frontmatter}
Maple Stable samples 810 and 476. Lagoon
\end{document}
"""
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "Preprint submitted to Elsevier May 3, 2024")
    assert md.count("Preprint submitted") == 1, md
    failed, said = _rewritten(td / "paper", td / "copy", [("Maple Stable", "Preprint submitted to Elsevier May 3, 2024\n\nMaple Stable")])
    assert "copied text" in failed and "2 times in paper.md, 1 in the PDF" in said, (failed, said[:2000])


def test_which_copy_is_too_many(td):
    """passages.repeated with an abstract: a paragraph of the text that was put into the abstract, and a third "Low tide." where the page has two, are named at their own line; copies that fit
    equally well are all named and none is called the wrong one."""
    import passages
    norm = lambda t: re.findall(r"[^\W_]+", t.lower())
    page = passages.Page(norm("Ada Pier. We count the boats of the town. The mole is old and long. Low tide. It ends early. Low tide. The end of it."))
    start = page.places("wecountthe")[0]
    text = lambda *lines: passages.pieces(list(enumerate(lines)), norm)
    where = lambda *lines: passages.repeated(text(*lines), page, {0}, abstract=start)
    good = ("> Ada Pier", "We count the boats of the town.", "The mole is old and long.", "Low tide.", "It ends early.", "Low tide.", "The end of it.")
    assert not where(*good)
    assert [x[0] for x in where(*good[:1], "Low tide.", *good[1:])] == [1] and [x[0] for x in where(*good[:2], "It ends early.", *good[2:])] == [2]
    assert [x[0] for x in where(*good, "> Ada Pier")] == [7]
    alone = passages.repeated(text("Low tide here.", "x y z", "Low tide here."), passages.Page(norm("Nothing. Low tide here. More.")))
    assert [(x[0], x[4]) for x in alone] == [(2, [0])], alone
    # the raised number in front of an address, which one reading of the page has elsewhere
    page = passages.Page(norm("Harbour House of the old town 1 Abstract We count the boats"))
    lines = text("> 1 Harbour House of the old town", "We count the boats", "1 Harbour House of the old town")
    assert not passages.repeated(lines, page, {0}, abstract=page.places("wecount")[0]) or [x[0] for x in passages.repeated(lines, page, {0}, abstract=page.places("wecount")[0])] == [2]


def test_things_at_the_wrong_place(td):
    """Exchanged captions, tables, headings, notes, keys and halves of references, a doubled reference, exchanged paragraphs and sentences: each fails, on both routes."""
    main = r"""\documentclass{article}\title{Things at Their Places}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Boats of the North}FILLER The first keeper counts the boats before noon\footnote{He came from the north with his two sons and a dog.}. The second keeper reads the lists aloud after the bell. The third keeper writes them down again in the evening.

\begin{table}[h!]\centering\caption{Weight of the boats that left the harbour in the first week of the spring.}\begin{tabular}{lll}boat&weight&crew\\Anna&311&four\\Berta&422&five\\Clara&533&six\\\end{tabular}\end{table}

The mole has a lamp that burns the whole night, and the rowers of the town pay for its oil with a small part of what they earn in the summer.

\section{Lamps of the South}Every lamp in the south is fed with oil from the hills, and it is put out when the sun stands above the roof of the old church\footnote{The church lost its tower in a storm long ago.}.

\begin{table}[h!]\centering\caption{Price of the oil that the lamps of the southern hills burn in one winter.}\begin{tabular}{lll}hill&price&year\\Dora&71&old\\Emil&82&new\\Fritz&93&new\\\end{tabular}\end{table}

A dry summer makes the oil dear, so the keepers buy it early in the year and store it in the cellar below the market, where it stays cold until the days get short.

Nobody knows who built the cellar, but its walls are thick, and its door has three locks whose keys are kept by three families that do not talk to each other.

\newpage The rowers go home late when the harbour is full, and their children wait at the end of the street with bread, cheese and a jug of milk for them.

In the last week of the year the lists are bound into a book, and the oldest keeper signs it on the first page with a pen that is used for nothing else.
\begin{thebibliography}{9}\bibitem{one} A. Pier. Lists of the boats in the northern harbours. Journal of Harbours, 2003.\bibitem{two} B. Moor. Ropes and their knots in old and new times. Annals of Rowing, 1999.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report)
    Q = td / "pdf_only"
    (Q / "raw").mkdir(parents=True)
    shutil.copy2(td / "paper/raw/paper.pdf", Q / "raw/paper.pdf"), shutil.copy2(td / "paper/raw/metadata.json", Q / "raw/metadata.json")
    subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(Q), "--dir", str(Q), "--route", "pdf"], capture_output=True)

    def swap(a, b):
        def change(md):
            x, y = (re.search(p, md) for p in (a, b))
            assert x and y and x.end() <= y.start(), (a, b, bool(x), bool(y))
            return md[:x.start()] + y.group() + md[x.end():y.start()] + x.group() + md[y.end():]
        return change
    line = lambda start: rf"(?m)^[^\n]*{start}[^\n]*$"
    changes = {"captions": swap(r"Weight of the boats[^\n]*spring\.", r"Price of the oil[^\n]*winter\."), "tables": swap(r"(?m)(?:^\|.*\n)+(?=(?:.*\n)*?.*Price of)", r"(?m)(?:^\|.*\n)+(?=\n*(?:\*Data[^\n]*\n+)?A dry)"),
               "headings": swap("Boats of the North", "Lamps of the South"), "notes": swap("He came from[^\n]*", "The church lost[^\n]*"), "references": swap(r"Lists of the boats[^\n]*", r"Ropes and their knots[^\n]*"),
               "doubled reference": lambda md: re.sub(line("Ropes and their knots"), lambda m: m.group() + "\n" + m.group(), md), "paragraphs": swap(line("A dry summer"), line("The rowers go home late")),
               "sentences": swap("The second keeper[^.]*\\.", "The third keeper[^.]*\\."), "a paragraph moved away": lambda md: (m := re.search(line("The mole has a lamp"), md)) and
               md.replace(m.group(), "").replace("In the last week", m.group() + "\n\nIn the last week")}
    for P in (td / "paper", Q):
        md = (P / "out/paper.md").read_text()
        assert "**Verdict: PASS" in (P / "out/validation_report.md").read_text(), (P / "out/validation_report.md").read_text()[:1500]

        def one(name):
            C = td / f"copy_{P.name}_{name.replace(' ', '_')}"
            shutil.copytree(P, C, symlinks=True)
            wrong = changes[name](md)
            assert wrong != md, name
            (C / "out/paper.md").write_text(wrong)
            said = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(C)], capture_output=True, text=True).stdout
            failed = re.search(r"(?m)^failures: (\[.*\])", said)
            return "" if set(json.loads(failed[1].replace("'", '"'))) - {"index ranges", "slim view expansion"} else f"{P.name}: exchanged {name} pass"
        with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) - 1)) as pool:
            bad = [x for x in pool.map(one, changes) if x]
        assert not bad, bad


def test_tilde_in_code_and_addresses(td):
    """In LaTeX ~ is a space, but in a listing, in \\verb and in \\url it is a character that the page prints: "EC & ~B" is not "EC & B"."""
    main = r"""\documentclass{article}\usepackage{url}\title{Signs of Code}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER The lists are at \url{https://example.org/~ada/lists} and \verb|a = ~b| turns the bits of~all boats. The next lines count them \cite{one}.
\begin{verbatim}
last = seen & ~gone
\end{verbatim}
FILLER
\begin{thebibliography}{9}\bibitem{one} A. Pier. Lists. \url{https://example.org/~pier/a.pdf}.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "https://example.org/~ada/lists", "a = ~b", "bits of all boats", "last = seen & ~gone", "https://example.org/~pier/a.pdf")


def test_printed_tags_from_a_pdf(td):
    """What a PDF without LaTeX prints as "<img ...>" or "<EOS>" is text in paper.md, in a heading, a paragraph, a caption, a table and the words of a figure; "a < b" stays as it is, the
    CSV file has the cell as printed, and the run still passes. The files of an agent are not touched."""
    lines = _paragraph(150, FILLER.split(), 8)
    end = lines[-1][1]
    table = [("Mark", "First", "Second"), ("<EOS>", "1.5", "2.5"), ("<img src=x onerror=4>", "3.5", "4.5"), ("plain", "5.5", "6.5"), ("last", "7.5", "8.5")]
    page = [(72, 80, "Boats in the Harbour", 18), (72, 120, "1 The <EOS> mark and <img src=x onerror=1>", 14), *lines, (72, end + 14, "The list ends with <img src=x onerror=2> or <EOS> when a < b and 3 < 4."),
            (72, end + 60, "Table 1: The <EOS> mark and <img src=x onerror=3> in two lists.", 10)]
    page += [(80 + 150 * c, end + 90 + 18 * r, t, 10) for r, row in enumerate(table) for c, t in enumerate(row)]
    P, res, md, report = pdf_paper(td, [page, [*_paragraph(80, FILLER.split(), 8)]])
    body = md[md.index("Boats in the Harbour"):]
    assert res["verdict"] == "PASS", report[:1500]
    assert body.count("onerror") >= 4 and not [t for t in _live(body, bare=False) if t.startswith(("<img", "<eos", "<EOS"))] and "<EOS>" not in body.replace("\\<EOS>", ""), body
    assert "a < b and 3 < 4" in body
    for f in (P / "out/parts").glob("*.md"):
        assert not re.search(r"(?<!\\)<(?:img|EOS)", f.read_text()), f
    csv_text = "".join(f.read_text() for f in (P / "out/tables").glob("*.csv"))
    assert not csv_text or "<EOS>" in csv_text and "\\<" not in csv_text, csv_text
    (P / "agent").mkdir()
    from html import escape
    overview = "The mark <EOS> ends a list. See <b>below</b>."
    note = f"## About this file\n\n{overview}\n"
    source = P / "agent/overview.md"
    source.write_text(note)
    subprocess.run([PY, str(HARNESS / "assemble_pdf.py"), str(P)], capture_output=True, check=True)
    # The original note stays byte for byte. Both Markdown views escape the tags so that a reader sees every bracket.
    assert source.read_bytes() == note.encode()
    for name in ("paper.md", "paper.slim.md"):
        view = (P / "out" / name).read_text()
        assert view.count(r"The mark \<EOS> ends a list. See \<b>below\</b>.") == 1 and overview not in view and r"\<EOS> mark and" in view, name
        rendered = subprocess.run(["pandoc", "--sandbox", "-f", "gfm", "-t", "html", "--wrap=none"], input=view, capture_output=True, text=True, check=True).stdout
        assert rendered.count(f"<p>{escape(overview)}</p>") == 1, name
        assert escape("The <EOS> mark and <img src=x onerror=1>") in rendered, name
        assert escape("<img src=x onerror=2> or <EOS> when a < b and 3 < 4.") in rendered, name
    from tablecheck import split_row
    assert split_row("| \\<EOS> | a \\| b | 3 < 4 |") == ["<EOS>", "a | b", "3 < 4"]


def test_reading_order_of_two_columns(td):
    """Two columns that have a gap at the same height are still read one after the other: the text of the left column does not come below the heading of the right one. A row of authors
    above them stays on top, and a page whose file has another order is left as the layout model gives it."""
    from columns import column_order, reading_order
    #        title              authors left     authors right      left: text, heading, text                                        right: text, heading, text
    boxes = [(50, 60, 560, 90), (90, 110, 230, 150), (380, 110, 540, 150), (36, 200, 290, 400), (36, 420, 160, 430), (324, 200, 578, 410), (324, 425, 460, 435), (36, 450, 290, 700), (324, 450, 578, 700)]
    columns = [0, 1, 2, 3, 4, 7, 5, 6, 8]
    inside = lambda b: ((b[0] + b[2]) / 2 - 5, (b[1] + b[3]) / 2 - 5, (b[0] + b[2]) / 2 + 5, (b[1] + b[3]) / 2 + 5)
    assert reading_order(boxes, 612, [inside(boxes[k]) for k in columns]) == columns
    assert reading_order(boxes, 612, [inside(b) for b in boxes]) == list(range(9))          # the file agrees with the given order
    assert reading_order(boxes, 612, []) == list(range(9))          # no witness
    assert column_order([(72, 100 * k, 540, 100 * k + 80) for k in range(6)], 612) is None
    figure = [(36, 60, 290, 200), (324, 60, 578, 200), (60, 210, 550, 400), (36, 420, 290, 700), (324, 420, 578, 700), (36, 205, 290, 208), (324, 710, 578, 730)]
    assert column_order(figure, 612) == [0, 5, 1, 2, 3, 4, 6]          # what goes over both columns cuts them
    left, right = FILLER.split(), "Many a harbour has a tower whose light can be seen from far away at sea by those who come home late".split()
    y1, y2 = _paragraph(120, left * 2, 6), _paragraph(120, right * 2, 6)
    page = [(72, 60, "Two Harbours", 18), *[(x - 36, y, t, 9) for x, y, t in y1], (36, 330, "II. LEFT HARBOUR", 11), *[(36, y + 230, t, 9) for _, y, t in _paragraph(120, ["Boats", "in", "the", "left", "one."] * 8, 6)],
            *[(330, y, t, 9) for _, y, t in y2], (330, 338, "III. RIGHT HARBOUR", 11), *[(330, y + 230, t, 9) for _, y, t in _paragraph(120, ["Ropes", "in", "the", "right", "one."] * 8, 6)]]
    P, res, md, report = pdf_paper(td, [page])
    places = [md.find(t) for t in ("The first reader", "LEFT HARBOUR", "Boats in the left", "Many a harbour", "RIGHT HARBOUR", "Ropes in the right")]
    assert -1 not in places and places == sorted(places), (places, md[-2500:])


def test_scan_with_old_text(td):
    """A scan that carries somebody's older OCR as hidden text is read again from its images by a plain run; a page with visible text keeps it."""
    import ocr_pdf
    if not can_run(ocr_pdf.find_tesseract(), "a scan with an older OCR text", "needs tesseract"):
        raise Skip("tesseract is not installed")
    P = td / "paper"
    (P / "raw").mkdir(parents=True)
    doc = pymupdf.open()
    for n in range(3):
        print_ = pymupdf.open()
        page = print_.new_page()
        for x, y, text in _paragraph(100, FILLER.split(), 8):
            page.insert_text((x, y), text, fontsize=12)
        if n == 2:              # a page added by the archive, not scanned
            doc.insert_pdf(print_)
            continue
        scan_ = doc.new_page()
        scan_.insert_text((72, 100), "Thc fjrst rcader countz evcry b0at that leavcs thc harb0ur bef0re n00n and wr1tes it d0wn in a b00k at 0nce", render_mode=3)
        scan_.insert_image(scan_.rect, pixmap=page.get_pixmap(dpi=200))
    doc.save(P / "raw/paper.pdf")
    with contextlib.redirect_stdout(io.StringIO()):
        info = ocr_pdf.ocr_paper(P)
    assert info["ran"] and info["pages_ocred"] == 2, info
    text = [p.get_text() for p in pymupdf.open(P / "work/ocr.pdf")]
    assert all("every boat" in t for t in text) and not any("rcader" in t for t in text), text


def test_report_in_plain_words(td):
    """The top of the report and the end of a run say what is missing, where, how much it is, whether the rest can be used, and what to do; the verdict stays."""
    import plain_words
    say = lambda *a, **k: "\n".join(plain_words.explain(*a, "papers/x", **k))
    small = say("FAIL", ["unaccounted text"], 10000, [(17, ["example", "org", "lists"], "https://example.org/lists", "read the")], [], [], [], [])
    assert all(t in small for t in ("3 of the 10,000 words", "0.03%", "page 17: a web address, `\"https://example.org/lists\"`, after `\"read the\"`", "**Can you use it?** Yes.",
                                    "decompose papers/x", "nothing is wrong on your side")), small
    large = say("FAIL", ["unaccounted text", "table rows differ from the page"], 100, [(1, ["a"] * 9, "a a a", "")], [], [], [], ["table01.csv row 2: other numbers"])
    assert "Not as it is: 9% of the words" in large and "table01.csv row 2" in large and "--route pdf" in large, large
    only = say("FAIL", ["missing numbers"], 100, [], [], [], [("10.7935", 9)], [])
    assert "Every word that the PDF prints was found" in only and "10.7935 (page 9)" in only, only
    fine = say("PASS", [], 100, [], [], [], [], [], no_figure_notes=2)
    assert "You can use it." in fine and "2 figures have no description" in fine, fine
    assert all(t in fine for t in ("The checks do not see", "formula", "bracket", "punctuation", "moved past a figure", "description of a figure")), fine
    assert "tlmgr install own" in say("FAIL", ["unaccounted text"], 100, [(1, ["x"], "x", "")], [], [], [], [], install="LaTeX lacks own.sty: tlmgr install own.")
    # a real run that fails: a word of the paper is taken out of the published text
    pages = [[(72, 80, "Boats in the Harbour", 18), *_paragraph(120, FILLER.split())]]
    P, res, md, report = pdf_paper(td, pages)
    assert res["verdict"] == "PASS" and "You can use it" in res["in_plain_words"], res["in_plain_words"]
    assert "x and y" not in res["in_plain_words"] and not any("x and y" in w for w in res["warnings"])
    for option in ("--status", "--index"):
        payload = json.loads(subprocess.check_output([PY, str(HARNESS / "cli.py"), "read", str(P), option, "--json"]))
        assert "warnings" not in payload
    (P / "out/paper.md").write_text(md.replace("evening", "", 1))
    subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
    report = (P / "out/validation_report.md").read_text()
    assert report.index("**Verdict: FAIL**") < report.index("## In plain words") < report.index("## 1. Text accounting") and 'a word, `"evening' in report, report[:2500]


def test_old_and_faulty_latex(td):
    """A paper with an error in its LaTeX, letters in Latin-1, parts that are switched off, plain TeX definitions and boxes, and commands of the physics package."""
    main = r"""\documentclass{article}\usepackage[latin1]{inputenc}\usepackage{amsmath,amssymb,ifthen}\usepackage{natbib}
\def\norm#1{\Vert #1\Vert}\def\sqr{\vbox{\hrule\hbox{\vrule\kern3pt\vbox{\kern6pt}\kern3pt\vrule}\hrule}}
\newcommand{\rate}[1]{\ifthenelse{\equal{#1}{}}{R}{R_{#1}}}
\title{Boats of Jos\'e}\author{Jos\xe9 Example}
\begin{document}\maketitle
\section{Counting}\undefinedcommand
FILLER The café opens at seven. \iffalse This part was never printed. \ifx a b no \else maybe \fi Nor was this. \fi FILLER
\if0
A whole draft that nobody sees.
\fi
We use $\norm{x+y} \le \norm{x}$, $\rate{}$ and $\rate{3}$, and $\overline{ABC}$. \sqr\ FILLER As \cite%
{one} and \citet*{one} say, it rains. \vskip 0.2 cm FILLER

\emph{The rules hold for
\begin{itemize}\item[(a)] every boat, and \item[(b)] every harbour.\end{itemize}
as before.}
\begin{thebibliography}{1}
\bibitem[Moor et~al.(1999)Moor, Quay, and Pier]{one} A. Moor, B. Quay, and C. Pier. Rain on boats. 1999.
\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER).replace("\\xe9", "é").encode("latin-1")
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "The café opens", "‖ x+y‖", "(ABC)̅", "R_3", "Moor, Quay, and Pier (1999)", "(a) every boat")
    assert not re.search(r"never printed|nobody sees|Nor was this|0\.2|\bcm\b", md) and "undefinedcommand" in report, md[:3000]


def test_error_in_the_second_pass(td):
    """An error that shows only when LaTeX reads the files of its first pass leaves no numbers behind; the build goes on after it too."""
    main = r"""\documentclass{article}\title{Boats Again}\author{Ada Example}\begin{document}\IfFileExists{\jobname.toc}{\undefinedlater}{}\maketitle\begin{abstract}Lists of boats, counted twice.\end{abstract}
\tableofcontents\section{Counting}\label{s}FILLER
\section{Sailing}In Section~\ref{s} we counted boats. FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "In Section 1 we counted")
    assert "undefinedlater" in report, report[:1500]


def test_contents_are_no_authors(td):
    """Without an abstract the list of contents stands right behind the authors. It is not taken into the title block; when it is, as before, the check names each line."""
    main = r"""\documentclass{article}\title{Boats Again}\author{Ada Example}\begin{document}\IfFileExists{\jobname.toc}{\undefinedlater}{}\maketitle
\tableofcontents\section{Counting}\label{s}FILLER
\section{Sailing}In Section~\ref{s} we counted boats. FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "In Section 1 we counted", "**Contents**")
    block = md[md.index("**Author block"):md.index("**Contents**")]
    assert "> Ada Example" in block and "Counting" not in block and "> Contents" not in md, block
    P = td / "paper"
    man = json.loads((P / "work/manifest.json").read_text())
    man["title_block"]["author"] += ["Contents", "Counting", "Sailing"]          # what the converter wrote before
    (P / "work/manifest.json").write_text(json.dumps(man))
    subprocess.run([PY, str(HARNESS / "assemble.py"), str(P)], capture_output=True)
    out = subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True).stdout
    report = (P / "out/validation_report.md").read_text()
    front = [n for n, l in enumerate((P / "out/paper.md").read_text().split("\n"), 1) if l.strip() in ("> Contents", "> Counting", "> Sailing")]
    assert "copied text" in out and len(front) == 3 and all(f"  - L{n}: " in report for n in front), (front, report[:2500])


def test_numbers_of_captions(td):
    """PDF without LaTeX: "Table 1.A" of an appendix is not Table 1, and two tables with one number keep a file each."""
    table = lambda y, cap, rows: [(72, y, cap)] + [(72 + 130 * c, y + 24 + 15 * r, v) for r, row in enumerate(rows) for c, v in enumerate(row)]
    pages = [[(72, 80, "Boats in the Harbour", 18), *_paragraph(120, FILLER.split()), *table(260, "Table 1: Boats of the first year", [["Harbour", "Boats", "Bells"], ["North", "17", "3"], ["South", "29", "5"]])],
             [*_paragraph(120, FILLER.split()), *table(260, "Table 1.A: Boats of the last year", [["Harbour", "Boats", "Bells"], ["North", "43", "7"], ["South", "61", "11"]])]]
    P, res, md, report = pdf_paper(td, pages)
    first, last = md.index("Boats of the first year"), md.index("Boats of the last year")
    assert "**Table 1.A.** Boats of the last" in md and first < md.index("17", first) < last < md.index("43", last), md
    assert res["verdict"] == "PASS", report[:2500]


def test_numbers_as_printed(td):
    """Theorems that share a counter, numbers with a colour, IEEE's section numbers, lists numbered (i), and algorithms without end lines."""
    main = r"""\documentclass[journal]{IEEEtran}\usepackage{amsmath,amsthm,xcolor,enumerate,algorithm,cite}\usepackage[noend]{algorithmic}\usepackage{hyperref}
\newtheorem{theorem}{Theorem}[section]\newtheorem{remark}[theorem]{Remark}
\renewcommand{\theequation}{\textcolor{red}{\arabic{equation}}}
\title{Rules for Boats}\author{Ada Example}
\begin{document}\maketitle
\begin{abstract}Rules for boats are few and simple, and this short paper lists all of them for the harbour.\end{abstract}
\section{The First Rule}FILLER
\begin{theorem}Every boat that leaves the harbour in the morning returns to it.\end{theorem}
\begin{remark}[Moor {[7]}]Nobody has proved this for the boats of the other harbour.\end{remark}
FILLER
\begin{equation}\label{e}a+b=c\end{equation}
By \eqref{e} we are done. FILLER
\subsection{Lists of Boats}FILLER
\begin{enumerate}[(i)]\item the long boats, \item the short boats.\end{enumerate}
\begin{algorithm}\caption{Count}\begin{algorithmic}[1]\STATE start at zero\FOR{each boat}\STATE add one\ENDFOR\STATE stop here\end{algorithmic}\end{algorithm}
\section{The Second Rule}FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "I The First Rule", "II The Second Rule", "A Lists of Boats", "**Theorem I.1.**", "**Remark I.2 (Moor", "By (1) we", "(ii) the short boats", "4: stop here")


def test_definitions_of_other_files(td):
    """A file of definitions for another TeX does not replace \\section, a plain \\cite takes its brackets from the page, and journal names and link macros of a class or a
    reference list print what they print there."""
    other = (r"\@ifundefined{section}{\def\section#1{\par(Section head:)#1\par }}{}\@ifundefined{abstract}{\def\abstract{(Abstract:)}}{}\def\harbour#1{Port of #1}"
             r'\def\Greekmath#1#2#3#4{\mathchar"#1#2#3#4 }\def\delta{{\Greekmath 010E}}')
    cls = r"\ProvidesClass{owncls}\LoadClass{article}\RequirePackage{natbib}\def\ref@jnl#1{{\rmfamily #1}}\newcommand\apjl{\ref@jnl{ApJL}}\newcommand\jobo{\ref@jnl{J.~Boats}}"
    cls += r"\gdef\own@note{}\newcommand\altaffiliation[1]{\gdef\own@note{#1}}\newcommand\facility[1]{\newpage\textit{Facility:} #1{\def\thefootnote{*}\footnotetext{\own@note}}\newpage}"
    main = r"""\documentclass{owncls}\makeatletter\input{other}\makeatother
\title{Boats in the Harbour}\newcommand*{\BoatScale}[2][3]{\scalebox{#1}{$#2$}}\usepackage{graphicx}
\author{Ada Example\altaffiliation{Visiting the harbour office of a small town.}}\begin{document}\maketitle\begin{abstract}How many boats are out at sea in the evening? FILLER\end{abstract}
\section{Counting}FILLER The share $\delta$ is small. We follow the lists that were proposed by \cite{one} in the \harbour{Example}. FILLER Others keep no list at all \citep{two}.
\section{\BoatScale[0.975]{\mbox{How many boats are out at sea in the evening?}}}FILLER
\facility{HARBOUR (BELL, LIGHT)}
\begin{thebibliography}{2}\providecommand{\dodoi}[1]{doi:~#1}
\bibitem[Moor(1999)]{one} Moor, A. 1999, \apjl, 8, 14, \dodoi{10.5555/boats.8}
\bibitem[Pier(2003)]{two} Pier, C. 2003, \jobo, 3, 7, \dodoi{10.5555/boats.9}
\end{thebibliography}\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("other.tex", other), ("owncls.cls", cls)])
    passes(res, md, report, "## 1 Counting", "proposed by Moor (1999) in the Port of Example", "at all (Pier, 2003)", "The share δ is", "## 2 How many boats are out", "Visiting the harbour office",
           "Facility:* HARBOUR (BELL, LIGHT)", "ApJL, 8, 14, doi: 10.5555/boats.8", "J. Boats, 3, 7")
    assert "head:" not in md and "(Abstract:)" not in md, md[:2000]


def test_plain_tex_fractions_and_lyx(td):
    """{a \\over b}, LyX's names of theorems, a comma in a label, an equation's label inside a theorem, numbers of citations in full, and a cell over two rows."""
    main = r"""\documentclass{article}\usepackage{amsmath,amsthm,multirow,titlesec,pbox}
\theoremstyle{plain}\newtheorem{thm}{\protect\theoremname}[section]\newtheorem{assumption}[thm]{\protect\assumptionname}
\providecommand{\assumptionname}{Assumption}\providecommand{\theoremname}{Theorem}
\title{Shares of Boats}\author{Ada Example}\begin{document}\maketitle
\titleformat{\section}{\bfseries}{\arabic{section}}{0.3em}{}
\section{Counting}FILLER The share is $x={a+1\over 4b}$ and $y^{1\over 2}$ of ${n\choose k}$ boats. FILLER
\begin{thm}\label{big,small}Every boat that leaves the harbour returns to it before the bell rings.\end{thm}
\begin{assumption}The bell rings when all boats are back in the harbour, so that\begin{equation}\label{bell}a=b.\end{equation}\end{assumption}
\begin{thm}\label{third}No boat sails when the wind is too strong for its sails and ropes.\end{thm}
By Theorem~\ref{big,small}, Theorem~\ref{third} and (\ref{bell}) it is so, as others say \cite{a,b,c,d}. FILLER
\begin{table}[h]\caption{Boats that came back}\begin{tabular}{lrr}\hline \multirow{ 2}{*}{harbour} & big & \pbox{2cm}{small\\ or old}\\ & 17 & 23\\ \hline\end{tabular}\end{table}
\begin{thebibliography}{4}\bibitem{a} A. Moor. Rain. 1999.\bibitem{b} B. Quay. Wind. 2001.\bibitem{c} C. Pier. Snow. 2003.\bibitem{d} D. Lock. Fog. 2005.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "x=(a+1)/4b and y^{1/2} of C(n, k) boats", "**Theorem 1.1.** Every", "**Assumption 1.2.** The bell", "**Theorem 1.3.** No boat", "By Theorem 1.1, Theorem 1.3 and (1)", "[1, 2, 3, 4]", "| harbour |")
    assert not re.search(r"multirow|titleformat|\bover\b|pbox|name\b", md), md[:3000]


def test_parts_of_a_figure(td):
    """The words drawn in part (b) of a figure are compared with part (b), "Fig. 1" in print is "Figure 1", and -2^53 has its minus sign; a word or a sign that is gone is found."""
    def drawing(words):
        d = pymupdf.open()
        page = d.new_page(width=170, height=120)
        for k, w in enumerate(words.split()):
            page.insert_text((15 + 50 * (k % 3), 30 + 25 * (k // 3)), w, fontsize=9)
        return d.tobytes()
    main = r"""\documentclass{article}\usepackage{graphicx,subfig}\renewcommand{\figurename}{Fig.}
\title{Parts of Boats}\author{Ada Example}\begin{document}\maketitle
\section{Counting}FILLER The numbers lie in $[-2^{53},2^{53}]$ on both sides. FILLER

\begin{figure}[h]\subfloat[Small boats]{\includegraphics{one}}\subfloat[Large boats]{\includegraphics{two}}
\caption{Names that people in the harbour give to the parts of their boats.}\end{figure}

FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("one.pdf", drawing("masts sails ropes rudder keel bow")), ("two.pdf", drawing("tiller anchor deck cabin wheel stern"))])
    passes(res, md, report, "(b) Large boats", "-2^53")
    P = td / "paper"
    for was, now, said in (("tiller", "", "tiller"), ("Large boats", "boats", "large"), ("-2^53", "2^53", "-253")):
        assert was in md, was
        (P / "out/paper.md").write_text(md.replace(was, now))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        report = (P / "out/validation_report.md").read_text()
        assert "**Verdict: FAIL**" in report and said in report, (was, report[:1500])


def test_references_of_physics_and_economics(td):
    """REVTeX's reference list with accents deep in its labels and INSPIRE's comment lines, harvard's citations, and a file read by \\input without braces."""
    bbl = r"""\begin{thebibliography}{3}\providecommand \bibitemStop [0]{}\providecommand \BibitemOpen [0]{}\providecommand \BibitemShut [1]{\csname bibitem#1\endcsname}%
\providecommand \bibitemNoStop [0]{.}\providecommand \bibinfo [2]{#2}\providecommand \bibfield [2]{#2}\providecommand \bibnamefont [1]{#1}\providecommand \citenamefont [1]{#1}%
\bibitem [{\citenamefont {Moor-L{\'{o}}pez}\ and\ \citenamefont {Quay}(1999)}]{one}%
  \BibitemOpen
  \bibfield  {author} {\bibinfo {author} {A. \bibnamefont {Moor-L{\'{o}}pez}}\ and\ \bibinfo {author} {B. \bibnamefont {Quay}},\ }\href {http://example.org/1} {\bibinfo {journal} {J. Boats}\ \textbf {8}} (\bibinfo {year} {1999})\BibitemShut
  {NoStop}%
%%CITATION = BOATS,8,14;%%
\bibitem [{\citenamefont {Pier}(2003)}]{two}%
  \BibitemOpen
  \bibinfo {author} {C. \bibnamefont {Pier}}, \bibinfo {journal} {J. Harbours}\ \textbf {3} (\bibinfo {year} {2003})\BibitemShut {NoStop}%
\end{thebibliography}
"""
    main = r"""\documentclass{article}\usepackage[numbers]{natbib}\usepackage{hyperref}\title{Lists of Others}\author{Ada Example}
\begin{document}\maketitle\section{Counting}FILLER Others keep lists too \cite{one,two}. FILLER
\input parts/more.tex
\bibliography{nothing}\end{document}
""".replace("FILLER", FILLER)
    (td / "paper_pdf/parts").mkdir(parents=True), (td / "paper/raw/src/parts").mkdir(parents=True)
    res, md, report = latex_paper(td, main, [("main.bbl", bbl), ("parts/more.tex", "Boats without sails are listed on a sheet of their own.\n")])
    passes(res, md, report, "**[1]** A. Moor-López and B. Quay, J. Boats 8 (1999).", "**[2]** C. Pier, J. Harbours 3 (2003).", "lists too [1, 2]", "listed on a sheet of their own")


def test_algorithms_with_words_of_their_own(td):
    """algorithm2e's commands become the lines that it prints, with the words that the paper sets; so do the words of algorithmic."""
    main = r"""\documentclass{article}\usepackage[ruled]{algorithm2e}\title{Counting Rules}\author{Ada Example}\begin{document}\maketitle\section{Counting}FILLER
\begin{algorithm}[h]\SetKwInOut{Given}{given}\SetKwFunction{Ring}{RingBell}\LinesNumbered\DontPrintSemicolon\caption{Count the boats}
\KwIn{a harbour with $n$ boats}\Given{a bell}
$k \leftarrow 0$\;
\For{$i\leftarrow 1$ \KwTo $n$}{look at boat $i$\; \eIf{it is at home}{add one to $k$\;}{\Ring{$i$}\;}}
\While{the light is on}{wait\tcp*{until dawn}}
\Return{$k$}\;
\end{algorithm}
FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "**Input:** a harbour with n boats", "**given:** a bell", "**for** i← 1 **to** n **do**", "**if** it is at home **then**", "RingBell(i)", "**return** k", "// until dawn")
    main = r"""\documentclass{article}\usepackage{algorithm,algorithmic}\renewcommand{\algorithmicrequire}{\textbf{Input:}}\title{Counting Rules}\author{Ada Example}\begin{document}\maketitle
\section{Counting}FILLER\begin{algorithm}[h]\caption{Count}\begin{algorithmic}[1]\REQUIRE all boats of the harbour\STATE count them\end{algorithmic}\end{algorithm}
FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, name="second")
    passes(res, md, report, "**Input:** all boats")


def test_blocks_and_environments(td):
    """Braces around paragraphs (one pair never closed), Stata's \\sym, an environment with an argument for notes, \\subcaptionbox, \\texorpdfstring, a macro that uses one with a
    longer name, and operators that print their own name."""
    main = r"""\documentclass{article}\usepackage{amsmath,amsthm,subcaption,graphicx,xcolor}\usepackage{hyperref}
\def\sym#1{\ifmmode^{#1}\else\(^{#1}\)\fi}\DeclareMathOperator{\fav}{fav}\newcommand\harbourname{North Harbour}\newcommand\home{\harbourname}
\newenvironment{proofsketch}{\renewcommand{\proofname}{Proof Sketch}\proof}{\endproof}
\newenvironment{figurenotes}[1][Note]{\begin{minipage}[t]{\linewidth}{\itshape#1: }}{\end{minipage}}
\title{Boats of \texorpdfstring{$\beta$}{beta} Harbours}\author{Ada Example}\begin{document}\maketitle
\section{Counting}FILLER

{\color{blue}The boats of \home{} are blue, and $\fav(x)$ is the one that each reader likes best.

FILLER}
\begin{proofsketch}The boats are counted twice.\end{proofsketch}
\section{Sorting}\textcircled{r} FILLER {The second list is longer. FILLER

\begin{figure}[h]\centering\caption{Order of the boats in two steps of sorting}
\subcaptionbox{Step 1 (all boats)}[0.4\textwidth]{\begin{tabular}{cc}$P_1$ & $P_2$\\ A & B\\ B & A\end{tabular}}
\subcaptionbox{Step 2}[0.4\textwidth]{\begin{tabular}{c}$P_7$\\ C\end{tabular}}
\begin{figurenotes}Each column is one reader.\end{figurenotes}\end{figure}

\begin{table}[h]\caption{Shares of boats}\begin{tabular}{lrr}\hline 2447 & 0.514\sym{***} & -\\ 2448 & 0.316\sym{*} & 19\\ \hline\end{tabular}\end{table}
FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "# Boats of β Harbours", "boats of North Harbour are blue", "*Proof Sketch.* The boats are", "## 2 Sorting", "ⓡ The first reader", "(a) Step 1 (all boats)", "*Note:* Each column is one reader", "0.514^{***}")
    assert not re.search(r"ifmmode|figurenotes|color", md) and md.count("\n\nThe first reader") >= 2, md


def test_arxiv_words_and_compounds(td):
    """arXiv's stamp of 1995 and its notice about a figure are not the paper's; a compound broken after its second hyphen is no word cut in two; and a number
    with the number of a note behind it is that number."""
    y = 120
    first = [(20, 60, "arXiv:acc-phys/9507001v2  9 Aug 1995"), (72, 80, "Boats in the Harbour", 18), *_paragraph(y, FILLER.split())]
    second = [*_paragraph(80, FILLER.split()), (72, 200, "The conditions for a comparison of the two harbours by the difference-in-"), (72, 213, "difference method are met, and the share of boats is as large as 0.94")]
    second.append((72 + pymupdf.get_text_length(second[-1][2], fontsize=10), 209, "31,32", 7))
    pages = [first, second, [(72, 80, "dependent readers would find it hard to say how many boats there were on that day in the year."), *_paragraph(110, FILLER.split())],
             [(72, 80, 'This figure "fig1-1.png" is available in "png"'), (300, 80, "format from:"), (72, 100, "http://arxiv.org/ps/acc-phys/9507001v2")]]
    P, res, md, report = pdf_paper(td, pages)
    assert res["verdict"] == "PASS" and "difference-in-difference" in md and "0.94^{31,32}" in md and "This figure" in md, report[:2500]
    # the same line with a last word that stands beyond the edge of the page: nobody can read it there, and paper.md must not say it without a notice
    far = [list(x) for x in pages]
    far[2][0] = (72, 80, "dependent readers would find it hard to say how many boats there were on that day in the year, or in the weeks before it.")
    _, res, over, said = pdf_paper(td / "beyond", far)
    assert res["verdict"] == "FAIL" and "`it`" in said and "This figure" not in said[said.index("Sentence by sentence"):][:1500], said[:3500]
    for wrong in ("0.94^{31,33}", "0.94"):
        assert _rewritten(P, td / f"copy{len(wrong)}", [("0.94^{31,32}", wrong)])[0], wrong
    (P / "out/paper.md").write_text(md.replace("0.94", "0.49"))
    subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
    assert "**Verdict: FAIL**" in (P / "out/validation_report.md").read_text()


def test_estimates_and_their_errors(td):
    """A table row that the layout model made of several printed lines, an estimate and the standard error below it, is given as the lines that the page prints."""
    import ast
    source = (HARNESS / "assemble_pdf.py").read_text()
    names = {"ESTIMATE", "printed_lines"}
    parts = [n for n in ast.parse(source).body if getattr(n, "name", None) in names or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in names]
    space = {"re": re}
    exec(compile(ast.Module(parts, []), "assemble_pdf.py", "exec"), space)

    def rows(lines):
        words = [((10 + 90 * c, 20 * k, 40 + 90 * c, 20 * k + 10, w), c) for k, line in enumerate(lines) for c, w in enumerate(line) if w]
        return space["printed_lines"]([w for w, _ in words], [c for _, c in words], len(lines[0]))
    assert rows([["Boats", "0.51***", "0.31*"], ["", "(0.09)", "(0.10)"]]) == [["Boats", "0.51***", "0.31*"], ["", "(0.09)", "(0.10)"]]
    assert rows([["Boats", "-", "0.31"], ["", "0.0060***", ""], ["", "(0.09)", "(0.10)"]]) == [["Boats", "-0.0060***", "0.31"], ["", "(0.09)", "(0.10)"]]
    assert rows([["Bells ×", "0.4", "0.5"], ["share", "", ""], ["", "(0.1)", "(0.2)"]]) == [["Bells × share", "0.4", "0.5"], ["", "(0.1)", "(0.2)"]]
    assert rows([["Number of", "", ""], ["boats", "12", "13"]]) is None and rows([["Boats", "many", "0.3"], ["", "of them", "0.4"]]) is None


def test_letters_of_symbol_fonts(td):
    """TeX's fonts extract a big "or" as "W", glued to its upper limit; the letters of the formula itself are still counted."""
    main = r"""\documentclass{article}\usepackage{amsmath}\title{Formulas of Boats}\author{Ada Example}\begin{document}\maketitle
\section{Counting}FILLER The share $\bigvee_{i=1}^{2n}x_i$ is as large as in both. FILLER
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "⋁_{i=1}^{2n}x_i")
    P = td / "paper"
    for wrong in ("⋁_{i=1}^{2k}x_i", "⋁_{i=1}^{3n}x_i", "⋁_{i=1}x_i"):
        (P / "out/paper.md").write_text(md.replace("⋁_{i=1}^{2n}x_i", wrong))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        assert "**Verdict: FAIL**" in (P / "out/validation_report.md").read_text(), wrong


def test_list_with_something_unreadable(td):
    """When pandoc cannot read a paper as a whole, and not one of its lists either, the list keeps its numbers."""
    from safetext import rich
    from texmath import cell_to_text
    by_items, _, _, put_back = _functions("assemble.py", "by_items", "own_text", "keep", "put_back", re=re, done=[], cell_to_text=cell_to_text, rich=rich,
                                          pandoc=lambda t: (None, "") if "\\begin" in t or "broken" in t else (t.strip(), ""))
    said = put_back(by_items("Before:\\begin{enumerate}\n \\item one boat\n\\item a \\emph{broken} one\n\\end{enumerate} After."))
    assert said == "Before:\n\n1. one boat\n\n2. a broken one\n\nAfter.", said
    assert by_items("No list.") is None


def test_area_of_a_drawn_figure(td):
    """A figure drawn in LaTeX is found below its caption too; the short last line of the paragraph above, the note below and the text after it stay out."""
    from chart_points import drawn_region
    page = pymupdf.open().new_page()
    for x, y, text in [*_paragraph(100, FILLER.split()), (72, 152, "Boats are last."), (220, 180, "Figure 3: Order of the boats"), (240, 216, "north"), (330, 216, "south"), (240, 232, "17"), (330, 232, "19"),
                       (72, 262, "Note that each of the columns in this figure is for one reader."), *_paragraph(290, FILLER.split())]:
        page.insert_text((x, y), text, fontsize=10)
    page.draw_line((230, 200), (380, 200))
    page.draw_line((230, 240), (380, 240))
    r = drawn_region(page, "3")
    assert 185 < r.y0 <= 200 and 240 <= r.y1 < 252 and r.x0 >= 200, r
    # titles of panels side by side are no line of text, and neither is small print inside the drawing
    page = pymupdf.open().new_page()
    for x, y, text, size in [(72, 100, " ".join(FILLER.split()[:14]), 11), (72, 113, " ".join(FILLER.split()[14:28]), 11), (80, 150, "Boats of the north", 10), (230, 150, "Boats of the south", 10),
                             (380, 150, "Boats of the west", 10), (80, 172, "Each of these panels is for one of the three harbours", 6), (72, 200, "Figure 4: Boats of three harbours", 11)]:
        page.insert_text((x, y), text, fontsize=size)
    page.draw_line((80, 160), (460, 160))
    r = drawn_region(page, "4")
    assert 130 < r.y0 < 145 and r.x1 > 440, r


def test_keywords_in_the_abstract(td):
    """Keywords that a journal's class takes inside the abstract, and small Roman numbers made by TeX."""
    cls = r"\ProvidesClass{owncls}\LoadClass{article}\newcommand{\keywords}[1]{\par\textbf{Keywords:} #1}"
    main = r"""\documentclass{owncls}\title{Boats in the Harbour}\author{Ada Example}\begin{document}\maketitle
\begin{abstract}FILLER\keywords{boats; bells; harbours}\end{abstract}
\section{Counting}FILLER We show \romannumeral1) that they are few, and \romannumeral 4) that they are small. FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("owncls.cls", cls)])
    passes(res, md, report, "i) that they are few, and iv) that", "boats; bells; harbours")
    assert "keywordsboats" not in md, md[:2500]


def test_units_of_siunitx(td):
    """\\SI, \\num, \\si and their ranges print what siunitx prints, in the text and in formulas."""
    main = r"""\documentclass{article}\usepackage{siunitx}\DeclareSIUnit{\boat}{boat}\title{Units of Boats}\author{Ada Example}\begin{document}\maketitle
\section{Measures}FILLER The harbour is \SI{300}{\metre} long and \SI{12.5}{\kilo\gram\per\cubic\metre} heavy at \SI{20}{\celsius}, with \num{1.5e-3} and \num{12345} bells. FILLER
In $t=\SI{5}{\micro\second}$ and $a\equiv b\pmod{3}$ there are \SIrange{1}{4}{\boat} at \ang{45}. FILLER\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main)
    passes(res, md, report, "300 m long", "12.5 kg m^-3 heavy", "20 °C", "1.5× 10^-3", "12 345 bells", "5 μ s", "a≡ b (mod 3)", "1 boat to 4 boat", "45°")


def test_words_that_journals_print(td):
    """Appendices as an environment, the paper's own counter, list labels with \\alph*, IOP's numbered references, AMS's subject classification, \\nameref, \\ding, a rule with an
    option in a table, and a coloured table's \\multirow upwards."""
    cls = (r"\ProvidesClass{ownsiam}\LoadClass{article}\newenvironment{AMS}{\par\noindent\textbf{AMS subject classifications. }}{\par}"
           r"\newcommand{\numrefs}[1]{\section*{References}\begin{enumerate}}\newcommand{\endnumrefs}{\end{enumerate}}")
    main = r"""\documentclass{ownsiam}\usepackage{enumitem,appendix,pifont,multirow,booktabs,amsthm}\usepackage{hyperref}\newtheorem{rem}{Remark}[section]
\newcounter{cases}\newenvironment{mycases}{\setcounter{cases}{0}\def\case{\par\noindent\refstepcounter{cases}\textbf{Case \thecases.}}}{\par}
\title{Words of Journals}\author{Ada Example\footnote{Harbour office of a small town.}}\date{}\begin{document}\maketitle
\begin{AMS}12F10, 68Q25\end{AMS}
\section{Counting}\label{count}FILLER As \nameref{count} says, \ding{51} is a yes in 2010\footnote{That was a good year.} here.
\begin{enumerate}[label=(\alph*)]\item long boats\item short boats\end{enumerate}
\begin{mycases}\case The bell rings.\case The bell is silent.\end{mycases}
\begin{table}[h]\caption{Boats}\begin{tabular}{llr}\toprule Harbour & Kind & Boats\\ \midrule & big & 17\\ \multirow{-2}{*}{North} & small & 23\\ \cmidrule[0.3pt]{1-3} South & big & 5\\ \bottomrule\end{tabular}\end{table}
\begin{appendices}\section{More}FILLER \begin{rem}Nobody counts the boats of the other harbour in the winter.\end{rem}\end{appendices}
\numrefs{1}\item Moor A 1999 {\it J. Boats} {\bf 8} 14\item Quay B 2001 {\it J. Boats} {\bf 9} 3\endnumrefs
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main, [("ownsiam.cls", cls)])
    passes(res, md, report, "AMS subject classifications.", "As Counting says, ✓ is a yes in 2010", "(a) long boats", "(b) short boats", "**Case 1.** The bell rings", "**Case 2.** The bell is",
           "| North | big | 17 |", "| North | small | 23 |", "**Remark A.1.** Nobody", "**[2]** Quay B 2001", "Harbour office of a small town")
    assert "12F10, 68Q25" in _printed(td / "paper") and [l for l in md.split("\n") if "12F10" in l] == ["**AMS subject classifications.** 12F10, 68Q25"], md


def _printed(P):
    """The text of the paper's PDF, its lines joined."""
    with pymupdf.open(P / "raw/paper.pdf") as doc:
        return " ".join(" ".join(page.get_text() for page in doc).split())


def test_numbers_of_a_classification(td):
    """AMS subject classifications with one and with two digits at the end: each stands in paper.md as the page prints it, and one that lost or got a digit is named."""
    for name, right, wrong in (("two", "68Q25", "68Q5"), ("one", "68Q5", "68Q25")):
        cls = r"\ProvidesClass{ownsiam}\LoadClass{article}\newenvironment{AMS}{\par\noindent\textbf{AMS subject classifications. }}{\par}"
        main = r"""\documentclass{ownsiam}\title{Numbers of Fields}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER
\begin{AMS}12F10, CODE\end{AMS}
\end{document}
""".replace("FILLER", FILLER).replace("CODE", right)
        res, md, report = latex_paper(td / name, main, [("ownsiam.cls", cls)])
        passes(res, md, report, f"12F10, {right}")
        assert f"12F10, {right}" in _printed(td / name / "paper") and wrong not in md
        failed, said = _rewritten(td / name / "paper", td / name / "copy", [(f"12F10, {right}", f"12F10, {wrong}")])
        assert "unaccounted text" in failed and right.lower() in said, (right, wrong, failed, said[:2500])


def test_references_in_own_commands(td):
    """\\ref and \\cite inside the paper's own commands, notes of \\citet, a citation inside a note, a style file in a folder, the large first letter of IEEE, Elsevier's pf and
    \\ack, and two words that a ligature glues in the PDF."""
    main = r"""\documentclass{article}\usepackage{natbib,amsthm,graphicx}\usepackage{styles/species}\newenvironment{pf}{\par\noindent\textbf{Proof. }}{\par}
\newcommand{\figref}[1]{Table~\ref{#1}}\newcommand{\says}[1]{\citet{#1}}\newcommand{\IEEEPARstart}[2]{{\Large #1}#2}\newcommand{\ack}{\section*{Acknowledgements}}
\title{Commands of Boats}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}\IEEEPARstart{D}{evelopment} of harbours is slow. FILLER The payoff matrix is in \figref{one}, as \says{moor} have it. \boatname{} is a boat.
See \citet[page 99]{pier} for details, and others \citep[e.g.][and \citealp{lock}]{moor}. FILLER
\begin{pf}Every boat comes back.\end{pf}
\begin{table}[h]\caption{Payoff matrix}\label{one}\begin{tabular}{lr}\hline North & 17\\ South & 5\\ \hline\end{tabular}\end{table}
\ack We thank everybody in the harbour who counted boats with us in the long nights of the winter.
\begin{thebibliography}{3}\bibitem[Moor and Quay(1999)]{moor} A. Moor, B. Quay. Rain and wind over the boats of the north. 1999.\bibitem[Pier(2003)]{pier} C. Pier. Snow and ice on the ropes of old boats. 2003.\bibitem[Lock(2005)]{lock} D. Lock. Fog and light in the harbours of the south. 2005.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    (td / "paper_pdf/styles").mkdir(parents=True), (td / "paper/raw/src/styles").mkdir(parents=True)
    res, md, report = latex_paper(td, main, [("styles/species.sty", r"\ProvidesPackage{styles/species}\newcommand{\boatname}{\textit{Navis magna}}")])
    passes(res, md, report, "Development of harbours", "is in Table 1, as Moor and Quay (1999) have it", "*Navis magna* is a boat", "See Pier (2003, page 99) for", "(e.g. Moor and Quay, 1999, and Lock, 2005)",
           "Every boat comes back", "## Acknowledgements")


def test_letters_that_the_text_layer_drops(td):
    """A font without a character for an accented letter: the page shows Rodr\u00edguez, and its text layer says Rodrguez. Another wrong letter is still found. And the functions of
    algorithmicx."""
    main = r"""\documentclass{article}\usepackage{algorithm,algpseudocode}\title{Names of Boats}\author{Ada Example}\date{}\begin{document}\maketitle
\section{Counting}FILLER The list of Pablo NAME is the longest of all lists in the harbour. FILLER
\begin{algorithm}[h]\caption{Count}\begin{algorithmic}[1]\Function{Count}{boats}\State add one \Comment{for each boat}\State \Call{Ring}{bell}\EndFunction\end{algorithmic}\end{algorithm}
\end{document}
""".replace("FILLER", FILLER)
    res, md, report = latex_paper(td, main.replace("NAME", r"Rodr\'{\i}guez"), published=main.replace("NAME", "Rodrguez"))
    passes(res, md, report, "Pablo Rodr\u00edguez is", "**function** Count(boats)", "▷ for each boat", "Ring(bell)", "**end function**")
    P = td / "paper"
    (P / "out/paper.md").write_text(md.replace("Rodr\u00edguez", "Rodr\u00edgues"))
    subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
    assert "**Verdict: FAIL**" in (P / "out/validation_report.md").read_text()


def test_class_that_no_tex_has(td):
    """A journal class that this computer lacks gets a stand-in: the paper keeps the LaTeX route, and the report names the class."""
    body = r"""\usepackage{amsmath}\title{Boats in Print}\author{Ada Example}
\begin{document}\maketitle
\section{Counting}\label{s} FILLER In Section~\ref{s} we count, as \cite{one} did. FILLER
\begin{equation}a+b=c\end{equation}
\begin{lem}\label{first}Every boat that sails out comes back to a harbour.\end{lem}
\begin{thm}Every harbour that has boats has a bell and a light.\end{thm}
By Lemma~\ref{first} and Rule~\ref{own} we wait. \begin{own}\label{own}Nobody sails out alone at night.\end{own}
\begin{thebibliography}{1}\bibitem{one} A. Moor. Rain on boats. 1999.\end{thebibliography}
\end{document}
""".replace("FILLER", FILLER)
    # what the journal's class would define itself
    theorems, own = r"\newtheorem{thm}{Theorem}\newtheorem{lem}[thm]{Lemma}", r"\newtheorem{own}[thm]{Rule}"
    res, md, report = latex_paper(td, r"\documentclass{ownharbourjournal}" + own + body, published=r"\documentclass{article}" + theorems + own + body)
    passes(res, md, report, "In Section 1 we count, as [1] did", "a+b=c", "**Lemma 1.** Every boat", "**Theorem 2.** Every harbour", "By Lemma 1 and Rule 3 we wait", "**Rule 3.** Nobody")
    assert "ownharbourjournal.cls" in report, report[:1500]


def test_fonts_without_characters(td):
    """A PDF whose fonts do not say which characters they draw is read from its pages, like a scan."""
    import ocr_pdf
    if not can_run(ocr_pdf.find_tesseract(), "a PDF with fonts without characters", "needs tesseract"):
        raise Skip("tesseract is not installed")
    P = td / "paper"
    (P / "raw").mkdir(parents=True)
    doc = pymupdf.open()
    page, font, writer = doc.new_page(), pymupdf.Font("helv"), None
    writer = pymupdf.TextWriter(page.rect)
    for x, y, text in _paragraph(100, FILLER.split(), 8):
        writer.append((x, y), text, font=font, fontsize=12)
    writer.write_text(page)
    for xref in {f[0] for f in page.get_fonts()}:
        cmap = int(doc.xref_get_key(xref, "ToUnicode")[1].split()[0])
        table, size = glyphs.parse_cmap(doc.xref_stream(cmap))
        doc.update_stream(cmap, glyphs.write_cmap({c: chr(0xE001 + c % 8) for c in table}, size))
    doc.save(P / "raw/paper.pdf")
    assert "boat" not in pymupdf.open(P / "raw/paper.pdf")[0].get_text()
    with contextlib.redirect_stdout(io.StringIO()):
        info = ocr_pdf.ocr_paper(P)
    assert info["ran"] and "every boat" in " ".join(pymupdf.open(P / "work/ocr.pdf")[0].get_text().split()), info


def test_sentence_broken_by_a_figure(td):
    """A sentence that starts at the foot of a page and goes on behind the figure at the top of the next is one sentence of paper.md, and a word lost there is still named."""
    fig = pymupdf.open()
    page = fig.new_page(width=340, height=330)
    for k in range(800):        # many words, so the text before and after the figure stands far apart
        page.insert_text((8 + 13 * (k % 25), 10 + 10 * (k // 25)), "abcdefghij"[k % 10] + "klmnopqrst"[k // 80], fontsize=5)
    main_ = (r"\documentclass{article}\usepackage{graphicx}\setlength{\parindent}{0pt}\begin{document}\title{Boats in the Harbour}\author{Ada Example}\date{}\maketitle "
             r"\section{Lists}\suppressfloats[t] " + FILLER + "\n\n" r"\begin{figure}[t]\includegraphics{parts}\caption{Names of the parts that a third person paints.}\end{figure}" "\n\n"
             r"Without naming all the smaller\pagebreak\linebreak{} vessels, we say that $J_c(j)$ of each of them has a flag of its own, which nobody may take down before the owner "
             r"has left the pier and the bell has rung twice. \end{document}")
    res, md, report = latex_paper(td, main_, [("parts.pdf", fig.tobytes())])
    passes(res, md, report, "we say that J_c(j) of each of them")
    P = td / "paper"
    for wrong, said in (("naming the smaller", "all"), ("naming all green the smaller", "green")):
        (P / "out/paper.md").write_text(md.replace("naming all the smaller", wrong))
        subprocess.run([PY, str(HARNESS / "validate.py"), str(P)], capture_output=True)
        report = (P / "out/validation_report.md").read_text()
        assert "**Verdict: FAIL**" in report and said in report, report[:1500]


TESTS = [f for name, f in list(globals().items()) if name.startswith("test_")]


def main(only=()):
    for t in TESTS:
        if only and not any(o in t.__name__ for o in only):
            continue
        with tempfile.TemporaryDirectory(prefix="pe_first_") as td:
            try:
                passed = attempt(t, pathlib.Path(td).resolve())
            except Skip as ex:
                SKIPPED.append((t.__name__, str(ex)))
                print(f"  SKIPPED  {t.__name__}: {ex}")
                continue
        if passed:
            print(f"  ok  {t.__name__}: {' '.join((t.__doc__ or '').split())}")


if __name__ == "__main__":
    main(sys.argv[1:])
    print("\n" + summary())
    sys.exit(1 if FAILED else 0)
