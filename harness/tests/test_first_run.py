"""Tests of what a paper that nobody has seen meets on its first run. Every document here is our own; none holds text of a paper.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_first_run.py [part of a test's name ...]
"""
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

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


def test_chart_crash_keeps_the_text(td):
    """A crash while measuring charts does not lose the text: the run goes on to the checks, which then fail by name."""
    P, H = _stub_pipeline(td, {"raster_chart": "1 / 0\n", "validate": REPORT})
    res, err = _run_stubs(P, H)
    assert res["stopped_in"] is None and "4b raster charts" in err, (res, err)
    assert [e["stage"] for e in json.loads((P / "work/stage_errors.json").read_text())] == ["4b raster charts"]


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
