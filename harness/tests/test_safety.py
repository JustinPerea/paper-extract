"""Tests against papers that somebody wrote to do harm, or that are only strange: what may leave the computer, how long a check may take, and what a finished file may hold.
Every document here is our own; none holds text of a paper.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_safety.py [part of a test's name ...]
"""
import concurrent.futures
import contextlib
import errno
import functools
import io
import json
import os
import pathlib
import random
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest import mock

import pymupdf

HARNESS = pathlib.Path(__file__).resolve().parent.parent
REPO = HARNESS.parent
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests")]
import build_tex  # noqa: E402
import cli as cli_mod  # noqa: E402
import extract_table  # noqa: E402
import figsource  # noqa: E402
import guard  # noqa: E402
import inplace  # noqa: E402
import judge  # noqa: E402
import noterefs  # noqa: E402
import pdf_equations  # noqa: E402
import pdftext  # noqa: E402
import safetext  # noqa: E402
import sandbox  # noqa: E402
import signs  # noqa: E402
import texmath  # noqa: E402
from needs import FAILED, SKIPPED, Skip, attempt, can_run, summary  # noqa: E402, F401

PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable


def test_no_folder_of_the_user_in_a_prompt(td):
    """A folder with two names, as /var and /private/var on a Mac, a relative one, and the folders that the error of a stage names: a prompt has none of them in full."""
    real = td / 'private' / 'var' / 'home' / 'ada.brook'
    (real / "papers/x1").mkdir(parents=True)
    (td / "var").symlink_to(td / "private/var")
    P = td / 'var' / 'home' / 'ada.brook' / 'papers' / 'x1'
    assert cli_mod._in_folder(P, f"`{P}/out/paper.md` `{P.resolve()}/out/paper.md` in {P}, {P.resolve()}.") == "`out/paper.md` `out/paper.md` in ., .."
    # a folder of another name that ends alike stays
    assert cli_mod._in_folder(pathlib.Path("/var/x1"), "/other/var/x1/a and /var/x12/a and /var/x1.old/a") == "/other/var/x1/a and /var/x12/a and /var/x1.old/a"
    was = os.getcwd()
    try:
        os.chdir(real)
        for rel in ("papers/x1", "./papers/x1"):
            got = cli_mod._in_folder(pathlib.Path(rel), f"{real}/papers/x1/out/a.md, papers/x1/out/b.md, other/papers/x1/c.md and {real}/papers/x1")
            assert got == "out/a.md, out/b.md, other/papers/x1/c.md and .", got
        os.chdir(real / "papers")
        assert cli_mod._in_folder(pathlib.Path("x1"), "the x1 of x1/out/a.md") == "the x1 of out/a.md"
        os.chdir(real / "papers/x1")
        assert cli_mod._in_folder(pathlib.Path("."), f"{real}/papers/x1/out/a.md. Done ... ok") == "out/a.md. Done ... ok"
    finally:
        os.chdir(was)
    # what a stage prints when it stops: our own folder, a temporary one, and one in the home folder
    with mock.patch.dict(os.environ, {"HOME": str(real), "TMPDIR": str(td / "T")}):
        (td / "T").mkdir()
        tempfile.tempdir, before = None, tempfile.tempdir
        try:
            P = real / "papers/x1"
            for d in ("work", "out"):
                (P / d).mkdir()
            (P / "work/manifest.json").write_text("{}")
            (P / "out/validation_report.md").write_text(
                f"# Validation report\n\n**Verdict: FAIL** (failures: chart stage stopped)\n\n- stage 4: ERROR `{HARNESS}/chart_points.py` {td}/T/pe_1/a.pdf {real}/.venv/lib/a.py {REPO}/x\n")
            text = cli_mod._write_decompose_prompt(P, cli_mod.build_worklist(P), 2).read_text()
        finally:
            tempfile.tempdir = before
    assert "ERROR `harness/chart_points.py` TMPDIR/pe_1/a.pdf ~/.venv/lib/a.py paper-extract/x" in text, text
    assert "ada.brook" not in text and str(td) not in text and text.count(str(HARNESS)) == text.count(f"- Read `{HARNESS}/README.md` only") == 1, text


def test_only_the_program_decides_which_key_an_agent_gets(td):
    """A paper folder named "claude" gives an agent of the user's own no key of Claude; our own reader behind a Python gets the key of its program."""
    keys = {"ANTHROPIC_API_KEY": "made-up", "CODEX_API_KEY": "made-up", "FACTORY_API_KEY": "made-up"}
    gets = lambda *cmd: set(sandbox.agent_env(list(cmd), base=keys))
    for cmd in (["own-agent", "papers/claude"], ["own-agent", str(td / "claude"), "codex"], ["own-agent", "claude_reader.py"], [PY, str(td / "claude_reader.py")], [PY, "own.py", "claude"],
                [PY, "-c", "claude"], [PY, "-m", "claude"], [PY], [], ["own-agent", str(HARNESS / "claude_reader.py")]):
        assert not gets(*cmd), cmd
    for cmd, name in ((["claude", "-p"], "ANTHROPIC_API_KEY"), (["/opt/bin/codex", "exec"], "CODEX_API_KEY"), (["droid"], "FACTORY_API_KEY"), ([PY, str(HARNESS / "claude_reader.py")], "ANTHROPIC_API_KEY"),
                      ([PY, "-B", "-I", str(HARNESS / "codex_reader.py"), "--model", "claude"], "CODEX_API_KEY")):
        assert gets(*cmd) == {name}, cmd


def test_sandbox_setting_counts_without_the_option(td):
    """`decompose` without --sandbox uses PAPER_EXTRACT_SANDBOX; the option goes before it."""
    seen = []

    def stop(P, pf, **kw):
        seen.append(sandbox.resolve_backend(kw["sandbox"]))
        raise KeyboardInterrupt
    with mock.patch.dict(os.environ, {"PAPER_EXTRACT_SANDBOX": "none", "PAPER_EXTRACT_DOCKER_IMAGE": "made-up"}), mock.patch.object(sandbox.shutil, "which", lambda name: f"/bin/{name}"):
        assert sandbox.resolve_backend("auto") != "none"
        with mock.patch.object(cli_mod, "cmd_decompose", lambda args: seen.append(sandbox.resolve_backend(args.sandbox))):
            for more, _ in (([], "none"), (["--sandbox", "docker"], "docker")):
                try:
                    cli_mod.main(["decompose", "x", *more])
                except SystemExit:
                    pass
        assert seen == ["none", "docker"], seen
        # and the worker itself, when nobody says anything
        P = td / "paper"
        (P / "agent").mkdir(parents=True)
        (P / "p.md").write_text("x")
        assert cli_mod._run_agent_worker(P, P / "p.md", agent_cmd=f"{PY} -c pass", quiet=True)[1]["sandbox"] == "none"


def test_nul_byte_in_the_name_of_a_file(td):
    r"""An \input with a NUL byte in its name is a file that does not exist, and no crash."""
    src = (HARNESS / "prepare_tex.py").read_text()
    space = {"re": re}
    exec(src[src.index("def _safe_under"):src.index("INPUTENC = ")], space)
    (td / "a.tex").write_text("x")
    assert space["_safe_under"](td, td / "a.tex") == td / "a.tex" and space["_safe_under"](td, td / "a\0b.tex") is None and space["_safe_under"](td, td / "../b.tex") is None


def _ignored(td, name, source, *said):
    """raw_postscript() for a source and the log of a pdfLaTeX that left these commands out."""
    build = td / name
    build.mkdir()
    (build / "main.tex").write_text(source)
    logged = lambda s: s if len(s) <= 64 else s[:64] + "..."
    (build / "main.log").write_text("".join(f"Non-PDF special ignored!\n<special> {logged(s)}\n" for s in said))
    return build_tex.raw_postscript(build, "main")


def test_every_painting_word_of_postscript(td):
    r"""A drawing of the paper is found by each word of PostScript that paints, by a word that comes behind a \\} in the command, and by one that is far behind its start."""
    words = "fill eofill stroke show ashow kshow xshow yshow cshow xyshow widthshow awidthshow glyphshow rectfill rectstroke shfill image imagemask colorimage ufill ueofill ustroke execform"
    long = "ps: 0 0 moveto 10 10 lineto 20 10 lineto 30 10 lineto 40 10 lineto 50 10 lineto"
    for word in words.split():
        assert _ignored(td, f"short_{word}", "", f"ps: 0 0 9 9 {word}") == (1, 0) == _ignored(td, f"long_{word}", rf"\special{{{long} {word}}}", f"{long} {word}"), word
    assert _ignored(td, "none", rf"\special{{{long} /images 5 def}}", f"{long} /images 5 def") == (0, 0)
    assert build_tex.specials(td / "long_fill") == [f"{long} fill"]
    for n, (inside, whole) in enumerate(((r"a \\} b", r"a \\"), (r"a \} b", r"a \} b"), (r"a {\\} b", r"a {\\} b"), (r"a \\\} b", r"a \\\} b"))):
        (td / f"s{n}").mkdir()
        (td / f"s{n}/a.tex").write_text(rf"\special{{{inside}}} after")
        assert build_tex.specials(td / f"s{n}") == [whole], (inside, build_tex.specials(td / f"s{n}"))


def test_a_macro_can_hide_what_paints(td):
    r"""Behind the 64 characters that the log shows, a macro or its argument can bring the word that paints: then the report says that the command may draw."""
    long = "ps: 0 0 moveto 10 10 lineto 20 10 lineto 30 10 lineto 40 10 lineto 50 10 lineto"
    for n, source in enumerate((rf"\def\ink{{stroke}}\special{{{long} \ink}}", rf"\def\draw#1{{\special{{{long} #1}}}}\draw{{stroke}}", rf"\def\all{{{long} stroke}}\special{{\all}}",
                                rf"\def\at{{0 0}}\special{{ps: \at\space moveto 10 10 lineto \ink}}")):
        assert _ignored(td, str(n), source, f"{long} stroke") == (0, 1), source
    assert _ignored(td, "sure", rf"\special{{{long} \width\space setlinewidth stroke}}", f"{long} 2 setlinewidth stroke") == (1, 0)
    assert _ignored(td, "other", rf"\special{{{long} /x 5 def}}\special{{color push \ink}}", f"{long} /x 5 def") == (0, 0)


def test_a_comment_keeps_no_aux_file(td):
    r"""An .aux that comes with the paper stays for an \externaldocument that LaTeX reads, not for one in a comment, also behind a line break."""
    for n, (line, stays) in enumerate(((r"\externaldocument{other}", True), (r"% \externaldocument{other}", False), (r"a \\% \externaldocument{other}", False), (r"5\% \externaldocument{other}", True))):
        build = td / str(n)
        build.mkdir()
        (build / "main.tex").write_text(line + "\n")
        (build / "other.aux").write_text(r"\newlabel{a}{{1}{1}}")
        build_tex.drop_names_of_ours(build, "main")
        assert (build / "other.aux").exists() == stays, line


class _Copied(str):
    """A text that counts how many characters are copied out of it. Copying is so fast that a clock sees it only in long papers."""
    copied = 0

    def __getitem__(self, k):
        got = str.__getitem__(self, k)
        _Copied.copied += len(got)
        return got


def _words(t):
    return re.findall("[a-z0-9]+", t.lower())


def _in_place(unit, change, line):
    """The comparison of a repeated text with the same text in which some words are others, in lines of so many words."""
    def make(size):
        printed = _words((unit * (size // len(unit) + 1))[:size])
        ours = [change.get(w, w) for w in printed]
        spans = [(k, min(k + line, len(ours))) for k in range(0, len(ours), line)]
        return lambda: inplace.compare(printed, ours, spans, lambda a, b: False, f" {' '.join(printed)} ")
    return make


def _of_text(unit, check):
    return lambda size: functools.partial(check, (unit * (size // len(unit) + 1))[:size])


def _printed_opening(t):
    from views import address_lines, title_text
    assert title_text(t) == title_text(t.replace("ﬁ", "fi"))
    address = ["Department of Boats", "University of the Harbour"]
    assert address_lines(t.splitlines(), [" ".join(address)]) == address * t.count("Harbour")


def _head_lines(size):
    doc = pymupdf.open()
    for k in range(15):
        page = doc.new_page(width=9000)
        page.insert_text((10, 20), "".join("abcdefghijklmnop"[(k * n + n // 7) % 16] for n in range(size // 15)), fontsize=1.5)
        page.insert_text((10, 400), "The boats leave the harbour.")
    return lambda: pdftext.running_heads(doc)


BOATS = "the boat has seen the old harbour in the late year "
REPEATED = {          # a check, and a text of so many characters that says the same again and again
    "label": lambda size: lambda: pdftext.LABEL_LINE.fullmatch("Table 1" + " (continued)" * (size // 12) + "x"),
    "digits": lambda size: lambda: (pdftext._numbers("9" * size), pdftext._numbers_count_with_pages([(1, "a " + "9" * size), (2, "a 2")])),
    "head lines": _head_lines,
    "turned figure caption": _of_text("Figure 2: " + BOATS + "\n", lambda t: figsource.turned_figure_pages(
        [{"id": "fig2", "number": "2", "caption": BOATS, "sources": ["plot.pdf"], "quarter_turns": [0], "preview_angles": [-90]}], [t])),
    "printed title and addresses": _of_text("Boats of the ﬁshing fleet\nDepartment of Boats\nUniversity of the Harbour\n", _printed_opening),
    "indexed equation": _of_text(BOATS + "\n", lambda t: pdf_equations.at_index(t.split("\n"), {"line_start": 1, "line_end": t.count("\n") + 1}, t)),
    "saved note references": _of_text("footnote 6 `figures/fig5_page8.png` ", lambda t: list(noterefs.references(t))),
    "saved figure list": _of_text("Figures 2 (right) and 4 (right) ", lambda t: list(noterefs.references(t))),
    "saved note location": _of_text("fig1.json\n", lambda t: noterefs.line_at(t.splitlines(), "fig1.json")),
    "one long line": _in_place(BOATS, {"seen": "been"}, 10 ** 6),
    "short phrase": _in_place("a boat in the sea ", {"sea": "see"}, 10 ** 6),
    "long lines": _in_place(BOATS, {"seen": "been"}, 50),
    "ends of lines": _in_place(BOATS, {"late": "last"}, 10),
    "words in another order": _in_place(BOATS, {"late": "year", "year": "late"}, 10),
    "no words in a row": _in_place("one two three four five six seven eight ", {"two": "three", "three": "two", "five": "six", "six": "five"}, 10 ** 6),
    "copied passages": _of_text("the seven boats have never left this old harbour ", lambda t: inplace.copied(t.split(), t.split() * 2, [(0, 2 * len(t.split()))], f" {t} ")),
    "words before a place": _of_text("the boats of the harbour ", lambda t: inplace.pieces(t, _words)),
    "words after an open bracket": _of_text("{the boats_ of the harbour ", lambda t: inplace.pieces(t, _words)),
    "numbers": _of_text("7 a ", lambda t: signs._numbers(_Copied(t), lambda at: 1)),
    "numbers in a sentence": _of_text("In the year 1999 the boats were 4 ", lambda t: signs.compare_numbers([t], [(1, t.replace("1999", "1998"))])),
    "signs": _of_text("the share of 5 % in the year = 4 of all. ", lambda t: (signs._places(_Copied(t), lambda at: 1), signs.compare([t], [(1, t.replace("%", "").replace("= 4", "4"))]))),
    **{f"{name} {f.__name__}": _of_text(unit, f) for name, unit in (("tags", "a<b "), ("backticks", "`a `` "), ("links", "[a](b) "), ("addresses", "https://e.example/<`]( "), ("open fences", "```\n"),
                                                                    ("cells", "|a `"), ("lines", "[a\n<b ")) for f in (safetext.settle, safetext.esc, safetext.rich)},
    "one sign that is gone": _of_text("the share of √ 5 in the year ", lambda t: signs.compare([t], [(1, t.replace("√", ""))])),
}


def _grows(make):
    """How a check behaves at 20, 40 and 80 KB: (seconds of computing, characters copied for each one of the text). It is stopped after 10 seconds."""
    took = []

    def stop(*_):
        raise TimeoutError
    was = signal.signal(signal.SIGALRM, stop)
    try:
        for size in (20_000, 40_000, 80_000):
            check, best = make(size), 99.0
            for _ in range(3):
                _Copied.copied, start = 0, time.process_time()
                signal.alarm(10)
                try:
                    check()
                except TimeoutError:
                    return [*took, (99.0, 0)]
                finally:
                    signal.alarm(0)
                best = min(best, time.process_time() - start)
            took.append((best, _Copied.copied / size))
    finally:
        signal.signal(signal.SIGALRM, was)
    return took


def test_checks_take_as_long_as_the_paper(td):
    """Each comparison reads a text that says the same again and again: four times the text takes about four times as long, not sixteen times, and nothing copies the text for every word."""
    for name, make in REPEATED.items():
        took = _grows(make)
        seconds, copied = [t for t, _ in took], took[-1][1]
        assert len(took) == 3 and seconds[-1] < 10 and (seconds[-1] < 0.1 or seconds[-1] < 9 * seconds[0]) and copied < 200, (name, took)


def small_paper(folder, body, pdf_lines=(), notes=""):
    """A paper as a conversion leaves it, with this text in paper.md and these lines in its PDF."""
    P = folder / "paper"
    for d in ("raw", "work", "out/tables", "out/figures", "out/parts"):
        (P / d).mkdir(parents=True)
    doc = pymupdf.open()
    lines = list(pdf_lines) or [l for l in body.splitlines() if l]
    for k in range(0, max(1, len(lines)), 50):
        page = doc.new_page(width=6000)
        for n, l in enumerate(lines[k:k + 50]):
            page.insert_text((60, 100 + 12 * n), l, fontsize=8)
    doc.save(P / "raw/paper.pdf")
    (P / "raw/metadata.json").write_text(json.dumps({"id": "2401.00001", "title": "Boats", "authors": ["Ada Brook"], "source_type": "arxiv"}))
    (P / "raw/no_tex_source").write_text("made for a test\n")
    (P / "work/manifest.json").write_text(json.dumps({"route": "pdf", "title_block": {}, "figures": [], "tables": [], "equations": [], "prompts": [], "bibliography": [], "source_comments": []}))
    (P / "out/paper.md").write_text(f"# Boats\n\n## Boats\n\n{body}\n{notes}")
    return P


def checked(P, **env):
    """(exit code, report, what the check printed, seconds) of validate.py started alone."""
    start = time.monotonic()
    cp = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(P)], capture_output=True, text=True, env={**os.environ, **env})
    return cp.returncode, (P / "out/validation_report.md").read_text(), cp.stdout + cp.stderr, time.monotonic() - start


def test_a_check_that_stops_leaves_a_report(td):
    """validate.py started alone: an error in the check, a check that takes too long and one that the system kills each end with a report that says FAIL and why, and no old report stays."""
    P = small_paper(td, "The boats leave the harbour in the morning.")
    (P / "out/validation_report.md").write_text("**Verdict: PASS**")
    code, report, said, _ = checked(P)
    assert code == 1 and "## 1. Text accounting" in report and "The run stopped" not in report, (code, report)
    man = (P / "work/manifest.json").read_text()
    (P / "work/manifest.json").write_text(man.replace('"tables": [], ', ""))
    code, report, said, _ = checked(P)
    assert code == guard.STOPPED and "**Verdict: FAIL** (failures: stage 6 validate stopped)" in report and "KeyError: 'tables'" in report and "nothing in it has been checked" in report, report
    assert "**Verdict: FAIL**" in said and "failures: ['stage 6 validate stopped']" in said and "KeyError" in (P / "work/stage_error.log").read_text(), said
    (P / "work/manifest.json").write_text(man)
    # a copy of the checks in which one of them never ends, waits for ever, or is killed
    copy = td / "harness"
    shutil.copytree(HARNESS, copy, ignore=shutil.ignore_patterns("tests", "qa", "__pycache__"))
    source = (copy / "signs.py").read_text()
    for what, limit, error in (("while True:\n    pass", "2", "TookTooLong: the check took more than 2 seconds"), ("while True:\n    try:\n        re.match('(a|a)*b', 'a' * 40)\n    except BaseException:\n        pass", "2", "did not stop by itself"),
                               ("import os\nos.kill(os.getpid(), 9)", "", "the system stopped the check")):
        (copy / "signs.py").write_text(source.replace("import re\n", "import re\n" + what + "\n", 1))
        cp = subprocess.run([PY, "-B", str(copy / "validate.py"), str(P)], capture_output=True, text=True, timeout=60, env={**os.environ, "PAPER_EXTRACT_CHECK_SECONDS": limit})
        report = (P / "out/validation_report.md").read_text()
        assert cp.returncode == guard.STOPPED and "**Verdict: FAIL**" in report and error in report and "PAPER_EXTRACT_CHECK_SECONDS" in report, (what, report, cp.stderr[-600:])
    (copy / "signs.py").write_text(source.replace("import re\n", "import re\nraise ValueError('a\\x1b[31mb')\n", 1))
    cp = subprocess.run([PY, "-B", str(copy / "validate.py"), str(P)], capture_output=True, text=True)
    assert "a[31mb" in cp.stderr and "\x1b" not in cp.stdout + cp.stderr + (P / "out/validation_report.md").read_text(), cp.stderr
    # and `run` says the same
    (P / "work/manifest.json").write_text(man.replace('"tables": [], ', ""))
    with mock.patch.object(cli_mod, "_run_stage", lambda cmd, *a, **k: (subprocess.run(cmd, capture_output=True).returncode, "") if "validate.py" in cmd[1] else (0, "")):
        res = cli_mod.run_pipeline(str(P), paper_dir=str(P), quiet=True)
    assert res["verdict"] == "FAIL" and res["stopped_in"] == "6 validate" and res["failures"] == ["stage 6 validate stopped"], res


def test_a_small_paper_does_not_hold_up_the_check(td):
    """Whole small papers, each with one thing that held up the check for minutes or crashed it: a label with many "(continued)", a number with 5,000 digits in a margin, a mark of a note
    that does not exist, a phrase that comes back 400 times, a paragraph of 6,000 words, and 9,000 numbers."""
    sea = " ".join(f"boat {'abcdefghij'[k % 10]}{'klmnopqrst'[k // 10 % 10]}{'uvwxyzabcd'[k // 100 % 10]}{'ae'[k // 1000]} sails" for k in range(2000))
    papers = {
        "label": ("Text.", ["Table 1" + " (continued)" * 28 + "x"], ""),
        "digits": ("Text.", ["9" * 5000, "a " + "9" * 5000], ""),
        "note": ("In 1[^2000000] and 2[^99999999999999999999999] boats.", (), ""),
        "phrase": ("The boat has been the old harbour in the late year. " * 400, [("The boat has seen the old harbour in the late year. " * 400)[k:k + 1040] for k in range(0, 20800, 1040)], ""),
        "paragraph": (sea.replace("boat ekwa sails", "boat ekwa sinks"), [sea[k:k + 1400] for k in range(0, len(sea), 1400)], ""),
        "numbers": ("7 a " * 9000, ["7 a " * 450] * 20, ""),
    }
    for name, (body, lines, notes) in papers.items():
        code, report, said, took = checked(small_paper(td / name, body, lines, notes))
        assert code == 1 and "## 2. Numbers" in report and "The run stopped" not in report and took < 40, (name, code, took, said[-1500:])


PIECES = ["`", "\\", "<", ">", "[", "]", "(", ")", ":", "!", "#", "\n", " ", "a", "|", "-", "$", "*", "&", "img src=x", "https://e.example/", "javascript:x", "/", "~~~", "```", "1.", "\t", "^", "=",
          "    ", "lt;", "_", "{", "}", "www.e.example", "m@e.example", "--", "\n\n", "text"]
SIGNS = PIECES[:14]          # those that the reviewer named, and a letter


def _strings(seed, n):
    r = random.Random(seed)
    return ["".join(r.choice(PIECES if k % 2 else SIGNS) for _ in range(r.randint(1, 30))) for k in range(n)]


TABLE = "| a | b |\n|---|---|\n| {} | `c` |"
WRITERS = {          # each way in which a text of a paper gets into a file, and whether an address in it may be a link to itself
    "a paragraph": (lambda t: safetext.esc(t, start=True), True), "text read from LaTeX": (lambda t: safetext.rich(t, start=True), True), "a table cell": (lambda t: TABLE.format(safetext.esc(t.replace("\n", " "), cell=True)), True),
    "a block without esc()": (safetext.settle, True), "a table without esc()": (lambda t: safetext.settle(TABLE.format(t)), True), "both steps": (lambda t: safetext.settle(safetext.esc(t, start=True)), True),
    "code": (lambda t: f"x {safetext.code(t)} x", True), "a fence": (safetext.fence, True), "a report": (safetext.report, False), "a line of a report": (lambda t: safetext.report(f"- p1: {safetext.code(t)} and {t}"), False)}


def _judged(name, seed, n=250):
    """What pandoc finds alive in these strings after this writer: [(string, what was written, what works in it)]."""
    write, addresses = WRITERS[name]
    strings = _strings(seed, n)
    written = [write(t) for t in strings]
    if not judge.works("\n\n# next\n\n".join(written), addresses=addresses):
        return []
    return [(t, w, found) for t, w in zip(strings, written) if (found := judge.works(w, addresses=addresses))] or [("only together", seed, "")]


def test_random_strings_make_no_html_and_no_link(td):
    """Twelve thousand random strings of the signs that Markdown knows, written in ten ways: pandoc finds no HTML, no picture and no link in any, and writing a file twice changes nothing."""
    if not can_run(shutil.which("pandoc"), "the judge of finished files", "pandoc is not installed"):
        return
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as ex:
        found = list(ex.map(lambda x: (x[0], _judged(*x)), [(name, seed) for name in WRITERS for seed in range(48)]))
    alive = [(name, *x) for name, xs in found for x in xs]
    assert not alive, (len(alive), alive[:3])
    for t in _strings(99, 3000):
        for f in (safetext.settle, safetext.report):
            assert f(f(t)) == f(t), (t, f(t), f(f(t)))
    # what two reviews found alive in files that had been checked
    for t in ("Head \\\\<img src=x onerror=tbl>", "tlmgr \\\\`` a ` <script>alert(2)</script> [evil2](https://evil.example/2) `", "H<javascript:alert(4)>", "[click\\\\](https://evil.example)", "- item\n\n    <img src=x onerror=1>",
              "a <img src=x\nonerror=1> b", "https://e.example/\\<img src=x>", "$`a$ <img src=x> `", "| `a | <img src=x> ` |", "a `x | <b>`\n---|---", "[a\nb]: https://e.example\n\n[a b]", "&lt;b> &#60;b>", "a <img src=xm@e.example]<img src=x>", "|a <img src=https://e.example/|>", "|a\nwww.e.example|_)><javascript:x>", "```\n<b>\n``` x\n<i>"):
        for name, (write, addresses) in WRITERS.items():
            assert not judge.works(write(t), addresses=addresses), (name, t, write(t))
    # the judge itself sees what it should
    for t, n in (("<img src=x>", 1), ("a <b>x</b>", 2), ("[a](https://e.example)", 1), ("![a](b.png)", 1), ("<javascript:alert(4)>", 1), ("https://e.example", 0), ("<https://e.example>", 0), ("a\u202eb", 1), ("a\x1bb", 1),
                 ("- item\n\n    <img src=x>", 1), ("```\n<img>\n```", 0), ("[a]\n\n[a]: https://e.example", 1), ("[a](https://e.example 'https://e.example')", 1)):
        assert len(judge.works(t)) == n, (t, judge.works(t))
    assert not judge.works("[a](https://e.example)", {"https://e.example"}) and judge.works("[a](javascript:x)", {"javascript:x"}) and judge.works("https://e.example", addresses=False)


def test_what_a_paper_prints_can_be_read(td):
    """A reader of the Markdown sees every character that the paper prints, and a formula is not touched where nothing can start."""
    if not can_run(shutil.which("pandoc"), "how finished files read", "pandoc is not installed"):
        return
    same = lambda t: re.sub(r"[\s*]", "", t)          # single stars make italic text, and pandoc joins spaces
    signs = [p for p in PIECES if p.strip() and not re.search(r"[$~_-]|1\.|example", p)] + [" ", "\n", "\\\\", "&lt;", "**", "]:", "[^1]", ":boat:"]
    r = random.Random(5)
    strings = ["x " + "".join(r.choice(signs) for _ in range(r.randint(1, 25))) + " x" for _ in range(3000)]
    parts = [[]]
    for b in judge.tree("\n\n# next\n\n".join(safetext.settle(safetext.esc(t, start=True)) for t in strings)):
        parts.append([]) if b["t"] == "Header" else parts[-1].append(b)
    assert len(parts) == len(strings)
    for t, p in zip(strings, parts):
        assert same(judge._said(p)) == same(t), (t, safetext.settle(safetext.esc(t, start=True)), judge._said(p))
    for t in ("0<f_C<1", "i<I_j are", "a < b", "x_{i}^{*} = [0, 1)", "mAP@[.5, .95]: 21.2", "(<90% error)", "SXS:BBH:0305", "f(x) = {y | y > 0}", "C:\\boats", "$100", "(***q < 0.001)", "[12, 14]", "R^2 & 5 % # 3", "3 <= n"):
        assert safetext.settle(safetext.esc(t)) == t, (t, safetext.settle(safetext.esc(t)))
    assert safetext.report("- mAP@.5 and mAP@[.5, .95] and me@e.example") == "- mAP@.5 and mAP@[.5, .95] and me&#64;e.example"
    for t, md in (("<EOS>", "\\<EOS>"), ("a\\<b>", "a\\\\\\<b>"), ("[a](b)", "[a\\](b)"), ("&lt;", "\\&lt;"), ("# 3 boats", "\\# 3 boats"), ("> a", "\\> a"), ("https://e.example/<b>", "https://e.example/&lt;b>")):
        assert safetext.settle(safetext.esc(t, start=True)) == md, (t, safetext.settle(safetext.esc(t, start=True)))
    assert safetext.clean("a\u202eb\x00c\r\nd\u2028e\x1b[31m\U000e0041") == "abc\nd\ne[31m"


def test_a_file_ends_what_it_begins(td):
    """Fences, tables, notes and links of the whole document: a fence that the paper leaves open is closed, one inside a list is text, a listing with a fence in it keeps it, and of the links only
    those to an address on the list work, also next to a picture sign or a note."""
    s = lambda t, *links: safetext.settle(t, set(links))
    assert s("a\n\n```text\nx <b>") == "a\n\n```text\nx <b>\n```" and s("```\nx\n```\n") == "```\nx\n```\n"
    assert s("- a\n  ```\n  <b>\n  ```") == "- a\n  \\`\\`\\`\n  \\<b>\n  \\`\\`\\`"
    assert s(safetext.fence("a\n```\n<b>")) == "````text\na\n```\n<b>\n````"
    assert s("a `x | <b>`\n---|---") == "a `x | <b>`\n\\---|---" and s("| `a | <b>` |") == "| \\`a | \\<b>\\` |" and s("| `a \\| <b>` |") == "| `a \\| <b>` |"
    u = "https://e.example/a"
    assert s(f"[boats]({u}) and [boats]({u}b)", u) == f"[boats]({u}) and [boats\\]({u}b)" and s(f"![boats]({u})", u) == f"\\![boats]({u})" and s(f"[^1]({u})", u) == f"[^1\\]({u})"
    assert s("[10.1000/7](https://doi.org/10.1000/7) [10.1000/7](https://doi.org/10.1000/8) []()") == "[10.1000/7](https://doi.org/10.1000/7) [10.1000/7\\](https://doi.org/10.1000/8) [\\]()"
    assert s("[a\nb]: https://e.example\n\n[a b]") == "[a\nb\\]: https://e.example\n\n[a b]"
    assert safetext.link("a](b", "https://e.example/x(1)") == "[a\\](b](https://e.example/x%281%29)" and "](" not in safetext.link("a", "javascript:x").replace("\\](", "")


def test_quotation_marks_of_tex(td):
    """A word between ` and ' in a caption is a word in quotation marks, and no beginning of code."""
    assert texmath.cell_to_text(r"the verb `making', and ``both'' \texttt{a}") == "the verb 'making', and \"both\" `a`"


def test_quote_without_the_backslashes(td):
    """`extract` finds a quotation of the paper also when the model leaves out the backslash that protects a character in paper.md."""
    (td / "out").mkdir()
    (td / "out/paper.md").write_text("# Boats\n\nThe end is marked by \\<EOS> after 12 boats.\n")
    for quote in ("marked by <EOS> after 12 boats", "marked by \\<EOS> after 12 boats"):
        assert extract_table.verify_quote(td / "out", quote, "paper.md", "12")["verified"], quote


_EMPTY_TREE = """print('{"blocks": []}')"""
_SLOW_TREE = "import time; time.sleep(1)\n" + _EMPTY_TREE


@contextlib.contextmanager
def _pandoc(program, children=None):
    """Stand in for just the executable. Keep the real streams, process group and wait."""
    import psutil
    popen, started = subprocess.Popen, []

    def launch(cmd, **options):
        assert cmd == ["pandoc", "--sandbox", "-f", "gfm", "-t", "json"] and not options.get("shell")
        p = popen([PY, "-I", "-c", program], **options)
        started.append(p)
        if children is not None:
            # Start the timer only once the helper has actually forked.
            root = psutil.Process(p.pid)
            for _ in range(300):
                children[:] = root.children()
                if children:
                    break
                time.sleep(0.01)
        return p

    try:
        with mock.patch.object(shutil, "which", return_value="pandoc"), mock.patch.object(subprocess, "Popen", launch):
            yield started
    finally:
        for child in children or ():
            with contextlib.suppress(psutil.NoSuchProcess):
                child.kill()
        for p in started:
            if p.returncode is None:
                p.kill()
                p.wait()


def test_pandoc_process_io(td):
    """Two large outputs before a large input, a quick exit, no executable, and launch and reader errors."""
    program = """import json, sys
sys.stdout.write(" " * 200000)
sys.stderr.write("x" * 200000)
print(json.dumps({"blocks": [{"t": "Str", "c": sys.stdin.buffer.read().decode()}]}))
"""
    text = "boats é\n" * 30000
    with _pandoc(program):
        assert judge._said(judge.tree(text)) == text
    with _pandoc(_EMPTY_TREE):
        assert judge.works("boats") == []

    # macOS can refuse the group signal while the exited leader is still a zombie.
    def denied(pgid, sig):
        p = started[0]
        assert pgid == p.pid
        if sig == signal.SIGKILL:
            assert p.returncode is None
            raise PermissionError(errno.EPERM, "unreaped leader")
        assert sig == 0 and p.returncode == 0
        if probe is not None:
            raise probe

    for probe in (ProcessLookupError(errno.ESRCH, "gone"), None, PermissionError(errno.EPERM, "unknown")):
        with _pandoc(_EMPTY_TREE) as started, mock.patch.object(os, "killpg", side_effect=denied) as group:
            found = judge.works("boats")
            assert group.call_count == 2 and started[0].returncode == 0
            if isinstance(probe, ProcessLookupError):
                assert found == [], found
            else:
                assert "could not stop the process group" in found[0][1], found

    with mock.patch.object(shutil, "which", return_value=None):
        assert judge.works("boats") is None
    with mock.patch.object(shutil, "which", return_value="pandoc"), mock.patch.object(subprocess, "Popen", side_effect=FileNotFoundError):
        assert "could not be started" in judge.works("boats")[0][1]
    for program in ("raise SystemExit(1)", "print('bad JSON')", "print('{}')"):
        with _pandoc(program):
            assert judge.works("boats")[0][0] == "a file that pandoc cannot judge"


def test_pandoc_process_stop(td):
    """Fail closed on memory, missing or broken monitoring, and reap on cancellation. The next check still works."""
    import psutil
    import tomllib
    with _pandoc(_SLOW_TREE) as started, mock.patch.object(judge, "MAX_RSS_BYTES", 1, create=True):
        found = judge.works("boats")
        assert found and "memory limit" in found[0][1] and started[0].returncode == -signal.SIGKILL, found
    with _pandoc(_EMPTY_TREE) as started, mock.patch.dict(sys.modules, {"psutil": None}):
        assert "monitor could not start" in judge.works("boats")[0][1] and not started
    with _pandoc(_EMPTY_TREE) as started, mock.patch.object(signal, "getsignal", return_value=signal.SIG_IGN):
        assert "cannot track" in judge.works("boats")[0][1] and not started
    for target, method, error in ((psutil, "Process", psutil.AccessDenied()), (psutil.Process, "memory_info", psutil.AccessDenied()),
                                  (psutil.Process, "memory_info", KeyboardInterrupt())):
        with _pandoc(_SLOW_TREE) as started, mock.patch.object(target, method, side_effect=error):
            try:
                found = judge.works("boats")
                assert isinstance(error, psutil.AccessDenied) and "monitor" in found[0][1]
            except KeyboardInterrupt:
                assert isinstance(error, KeyboardInterrupt)
            assert started[0].returncode == -signal.SIGKILL
    for error in (PermissionError, ProcessLookupError, PermissionError(errno.EPERM, "live leader")):
        with (_pandoc(_SLOW_TREE) as started, mock.patch.object(judge, "MAX_RSS_BYTES", 1, create=True),
              mock.patch.object(os, "killpg", side_effect=error) as group):
            assert "monitor" in judge.works("boats")[0][1] and started[0].returncode == -signal.SIGKILL
            group.assert_called_once_with(started[0].pid, signal.SIGKILL)

    # An empty group only resolves the cleanup error. Keep a failure on the last sample.
    watch = judge._watch

    def stop_at_exit(*args):
        with contextlib.suppress(psutil.NoSuchProcess):
            watch(*args)
        raise problem

    for problem, why in ((judge._Stopped("memory limit"), "memory limit"), (subprocess.TimeoutExpired("pandoc", 1), "seconds"),
                         (psutil.AccessDenied(), "monitor failed")):
        with (_pandoc(_EMPTY_TREE) as started, mock.patch.object(judge, "_watch", stop_at_exit),
              mock.patch.object(os, "killpg", side_effect=[PermissionError(errno.EPERM, "zombie"), ProcessLookupError(errno.ESRCH, "gone")])):
            found = judge.works("boats")
            assert why in found[0][1] and started[0].returncode == 0, found

    # Darwin can report a zombie or NoSuchProcess before a wait can collect the child.
    def launch(cmd, **streams):
        blocks = [] if vanished else [{"t": "Image", "c": [[], [], ["boat.png", ""]]}]
        streams["stdout"].write(json.dumps({"blocks": blocks}).encode())
        return child

    def collect(timeout=None):
        assert timeout is not None and 0 < timeout <= 1
        if code is None:          # even the direct kill was refused
            raise subprocess.TimeoutExpired("pandoc", timeout)
        child.returncode = code
        return code

    for vanished, code in ((False, 0), (True, 0), (True, 1), (True, None)):
        root = mock.Mock()
        root.status.side_effect = [psutil.NoSuchProcess(123) if vanished else psutil.STATUS_ZOMBIE]
        child = mock.Mock(pid=mock.sentinel.pandoc, returncode=None)
        child.poll.return_value = None
        child.wait.side_effect = collect
        child.kill.side_effect = PermissionError(errno.EPERM, "direct kill refused")
        with (mock.patch.object(shutil, "which", return_value="pandoc"), mock.patch.object(subprocess, "Popen", side_effect=launch),
              mock.patch.object(psutil, "Process", return_value=root), mock.patch.object(guard, "kill_descendants") as descendants,
              mock.patch.object(os, "killpg", side_effect=[PermissionError(errno.EPERM, "unreaped"), ProcessLookupError(errno.ESRCH, "gone")]) as group):
            found = judge.works("boats")
            child.poll.assert_called_once_with()
            if code is None:
                assert "could not confirm" in found[0][1] and child.wait.call_count == 2, found
                group.assert_called_once_with(child.pid, signal.SIGKILL)
                descendants.assert_called_once_with(child)
                child.kill.assert_called_once_with()
            else:
                assert group.call_args_list == [mock.call(child.pid, signal.SIGKILL), mock.call(child.pid, 0)]
                child.wait.assert_called_once()
                descendants.assert_not_called()
                child.kill.assert_not_called()
                if code:
                    assert "monitor failed" in found[0][1], found
                elif vanished:
                    assert found == [], found
                else:
                    assert found == [("a picture", "boat.png")], found
    with _pandoc(_EMPTY_TREE):
        assert judge.works("boats") == []
    deps = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    assert any(re.match(r"psutil\b", d) for d in deps)


def test_pandoc_process_guard_cancellation(td):
    """The outer guard lets the validator unwind its own child cleanup and always waits for it."""
    for force in (False, True):
        validator = mock.Mock(stderr=[])
        validator.wait.side_effect = [KeyboardInterrupt(), subprocess.TimeoutExpired("validate", 1), -signal.SIGKILL] if force else [KeyboardInterrupt(), -signal.SIGINT]
        with mock.patch.object(subprocess, "Popen", return_value=validator):
            try:
                guard.run("validate.py", td)
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("lost the cancellation")
        validator.send_signal.assert_called_once_with(signal.SIGINT)
        assert validator.kill.called == force and validator.wait.call_count == 2 + force


_SLEEPING_FAMILY = """import subprocess, sys, time
subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(5)"])
time.sleep(5)
"""


def _assert_stopped(child):
    import psutil
    with contextlib.suppress(psutil.NoSuchProcess):
        for _ in range(100):
            if not child.is_running() or child.status() == psutil.STATUS_ZOMBIE:
                break
            time.sleep(0.01)
        else:
            raise AssertionError("Pandoc's child survived the stop")


def test_pandoc_process_children(td):
    """Neither process alone reaches the limit. Both are stopped on their combined size and on timeout."""
    import psutil
    for limit, seconds, why in ((11, 2, "memory limit"), (20, 0.1, "seconds"), (11, 2, "process group")):
        children = []
        denied = mock.patch.object(os, "killpg", side_effect=PermissionError) if why == "process group" else contextlib.nullcontext()
        with (_pandoc(_SLEEPING_FAMILY, children) as started, denied,
              mock.patch.object(psutil.Process, "memory_info", return_value=SimpleNamespace(rss=6)),
              mock.patch.object(judge, "MAX_RSS_BYTES", limit, create=True), mock.patch.object(judge, "SECONDS", seconds)):
            found = judge.works("boats")
            assert why in found[0][1] and started[0].returncode == -signal.SIGKILL, found
            assert len(children) == 1
            _assert_stopped(children[0])


def test_pandoc_process_sigterm(td):
    """Terminate an isolated guard job. Both helpers in the separate session must stop, even if the validator hangs."""
    import psutil
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise AssertionError("cannot reserve the test job PID until wait")
    for inherited in (signal.SIG_IGN, lambda *_: None):
        with mock.patch.object(signal, "getsignal", return_value=inherited), mock.patch.object(signal, "signal") as change:
            with guard.defer_termination() as pending:
                assert not pending()
            change.assert_not_called()

    script = td / "validator.py"
    for sig, force in ((signal.SIGTERM, False), (signal.SIGTERM, True), (signal.SIGHUP, False)):
        script.write_text(f"""import signal, sys
sys.path.insert(0, {str(HARNESS)!r})
import guard, judge, psutil
signal.signal({int(sig)}, signal.SIG_DFL)
if guard.INSIDE not in sys.argv:
    sys.exit(guard.run(__file__, sys.argv[1]))
if {force}:
    signal.signal({int(sig)}, signal.SIG_IGN)
judge._run([sys.executable, "-I", "-c", {_SLEEPING_FAMILY!r}], psutil)
""")
        owned = []
        job = subprocess.Popen([PY, "-I", "-B", str(script), str(td)], start_new_session=True)
        try:
            root = psutil.Process(job.pid)
            for _ in range(300):
                owned = root.children(recursive=True)
                if len(owned) == 3:
                    break
                time.sleep(0.01)
            else:
                raise AssertionError("the validator and both helpers did not start")
            # The unreaped session leader must still own this group, separate from the test runner.
            if not root.is_running() or job.pid <= 1 or job.pid == os.getpgrp() or os.getsid(job.pid) != job.pid or os.getpgid(job.pid) != job.pid:
                raise AssertionError("refusing to signal an unverified test group")
            assert sum(os.getpgid(child.pid) != job.pid for child in owned) == 2
            os.killpg(job.pid, sig)
            assert job.wait(timeout=3) == -sig
            for child in owned:
                _assert_stopped(child)
        finally:
            for child in reversed(owned):
                with contextlib.suppress(psutil.NoSuchProcess):
                    child.kill()
            if job.returncode is None:
                job.kill()
                job.wait()


def _markdown_sample(td):
    body = "The boats leave the harbour in the morning.\n"
    P = small_paper(td, body)
    (P / "raw/metadata.json").unlink()          # a single sentence without a title block
    files = {"paper.md": {"tokens": 8}, "paper.slim.md": {"tokens": 8}}
    for name in files:
        (P / "out" / name).write_text(body)
    (P / "out/source_comments.md").write_text("Comments\n")
    (P / "out/index.json").write_text(json.dumps(dict(files=files, sections=[], objects=[], tokenizer="test")))
    manifest = P / "work/manifest.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "latex_error": "<b>omit-this-warning</b>"}))
    return P


def _judge_run(P, stop=None, link=None, monitor=False, picture=None):
    """Run validate.py in the current interpreter so only the specified read hits a low limit or missing monitor."""
    reads, tree, output = [], judge.tree, io.StringIO()

    def read(md):
        reads.append(md)
        if len(reads) == stop:
            problem = mock.patch.dict(sys.modules, {"psutil": None}) if monitor else mock.patch.object(judge, "MAX_RSS_BYTES", 1, create=True)
            with _pandoc(_SLOW_TREE), problem:
                return tree(md)
        if len(reads) == link:
            return [{"t": "Link", "c": [["", [], []], [{"t": "Str", "c": "boats"}], ["https://e.example", ""]]}]
        if len(reads) == picture:
            return [{"t": "Image", "c": [["", [], []], [], ["https://e.example/image", ""]]}]
        return []

    script = str(HARNESS / "validate.py")
    with mock.patch.object(judge, "tree", read), mock.patch.object(sys, "argv", [script, str(P)]), contextlib.redirect_stdout(output):
        try:
            runpy.run_path(script)
        except SystemExit as ex:
            return ex.code, reads, output.getvalue(), (P / "out/validation_report.md").read_text()
    raise AssertionError("validate.py did not return a verdict")


def _read_json(P, view):
    with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.suppress(SystemExit):
        cli_mod.main(["read", str(P), view, "--json"])
    return json.loads(output.getvalue())


def test_pandoc_validation_files(td):
    """Stop at each of the four reads, suppress later reads, keep the counts and never publish a stale PASS."""
    P = _markdown_sample(td)
    for n, name in enumerate(("paper.md", "paper.slim.md", "source_comments.md", "validation_report.md"), 1):
        (P / "out/validation_report.md").write_text("**Verdict: PASS**")
        rc, reads, said, report = _judge_run(P, stop=n, monitor=n == 2)
        assert rc == guard.STOPPED and len(reads) == n, (rc, len(reads), said)
        if n == 4:
            assert "**Verdict: PASS**" in reads[-1] and "omit-this-warning" in reads[-1], reads[-1]
        parsed = cli_mod._parse_report(P)
        assert parsed["verdict"] == "FAIL" and len(parsed["failures"]) == 1, parsed
        assert (parsed["pdf_words"], parsed["exact"], parsed["accounted"]) == (8, 100, 100), parsed
        for text in (said, report, parsed["failures"][0], cli_mod.plain_words.from_report(report)):
            assert f"Markdown check incomplete for {name}" in text and ("monitor" if n == 2 else "memory limit") in text, text
            assert not any(t in text for t in ("HTML or links", "PASS", "You can use", "omit-this-warning")), text
    for view in ("--status", "--index"):
        for flags in ([], ["--json"]):
            with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.suppress(SystemExit):
                cli_mod.main(["read", str(P), view, *flags])
            assert "FAIL" in output.getvalue() and "Markdown check incomplete for validation_report.md" in output.getvalue()
            if flags:
                data = json.loads(output.getvalue())
                assert data["verdict"] == "FAIL" and data["failures"] == parsed["failures"] and data["markdown_findings"] == 0, data
    rc, reads, said, report = _judge_run(P)
    assert rc == 0 and len(reads) == 4 and "**Verdict: PASS**" in report and "incomplete" not in said, said
    for view in ("--status", "--index"):
        data = _read_json(P, view)
        assert "failures" not in data and "markdown_findings" not in data and "incomplete" not in str(data), data
        if view == "--status":
            assert data["verdict"] == "PASS"
    rc, reads, said, report = _judge_run(_markdown_sample(td / "next"))
    assert rc == 0 and len(reads) == 4 and "**Verdict: PASS**" in said and "incomplete" not in report, said


def test_pandoc_validation_findings(td):
    """A report link overturns a passing draft. A real earlier link and a separate failure survive an incomplete check."""
    P = _markdown_sample(td)
    rc, reads, said, report = _judge_run(P, link=4)
    assert rc == 1 and "**Verdict: PASS**" in reads[-1]
    assert "HTML or links in the report" in report and "incomplete" not in report
    assert "PASS" not in report + said and "You can use" not in cli_mod.plain_words.from_report(report), said
    (P / "out/paper.slim.md").write_text("Different text\n")
    import meaning
    with mock.patch.object(meaning, "run", return_value=([], ["figure 1, ) <b>x</b> [a](https://e.example) text"])):
        rc, reads, said, report = _judge_run(P, link=1, stop=3)
    failures = cli_mod._parse_report(P)["failures"]
    assert rc == guard.STOPPED and len(reads) == 3 and "HTML or links from the paper" in failures and "slim view expansion" in failures, failures
    assert "source_comments.md" in failures[-1] and "Findings in the finished files: 1" in report, report
    assert not any(marker in report + said for marker in ("<b>", "https://", "[a]")), (report, said)


def test_pandoc_validation_kinds(td):
    """A hidden character on the stopped read or a picture on an earlier read has its own name and count."""
    P = _markdown_sample(td)
    for comments, picture, kind in (("boat\u202egnp.exe", None, "a character that nobody sees in source_comments.md"),
                                    ("Comments", 2, "a picture in paper.slim.md")):
        (P / "out/source_comments.md").write_text(comments + "\n")
        rc, reads, said, report = _judge_run(P, stop=3, monitor=True, picture=picture)
        parsed = cli_mod._parse_report(P)
        assert rc == guard.STOPPED and len(reads) == 3 and parsed["markdown_findings"] == 1, parsed
        assert len(parsed["failures"]) == 2 and kind in parsed["failures"], parsed
        assert "Markdown check incomplete for source_comments.md" in parsed["failures"][-1] and "monitor" in parsed["failures"][-1]
        assert "Findings in the finished files: 1" in report and "HTML or links" not in said + report
        assert not any(t in said + report for t in ("\u202e", "https://", "omit-this-warning", "PASS"))
        for view in ("--status", "--index"):
            data = _read_json(P, view)
            assert data["failures"] == parsed["failures"] and data["markdown_findings"] == 1, data


def test_pandoc_validation_file_errors(td):
    """Keep a stop through an unreadable slim part, another check breaking, or a finished file that cannot be read."""
    import meaning
    P = _markdown_sample(td)
    slim = P / "out/paper.slim.md"
    original = slim.read_text()
    slim.write_text("> **Slim view:** Detail → `parts/missing.md`\n")
    rc, reads, said, report = _judge_run(P, stop=1)
    parsed = cli_mod._parse_report(P)
    assert rc == guard.STOPPED and len(reads) == 1 and parsed["verdict"] == "FAIL", parsed
    assert (parsed["pdf_words"], parsed["exact"], parsed["accounted"]) == (8, 100, 100), parsed
    assert "slim view expansion" in parsed["failures"] and "missing slim view part" in parsed["failures"]
    for text in (said, report, parsed["failures"][-1]):
        assert "Markdown check incomplete for paper.md" in text and "memory limit" in text and "parts/missing" not in text, text
    slim.write_text(original)
    with mock.patch.object(meaning, "run", side_effect=RuntimeError("<b>later error</b>")):
        try:
            _judge_run(P, link=1, stop=2, monitor=True)
        except RuntimeError as ex:
            assert str(ex) == "<b>later error</b>"
        else:
            raise AssertionError("expected the later check to break")
    parsed = cli_mod._parse_report(P)
    assert parsed["markdown_findings"] == 1 and "a link in paper.md" in parsed["failures"] and guard.CHECKS_PENDING in parsed["failures"]
    assert "paper.slim.md" in parsed["failures"][-1] and "monitor" in parsed["failures"][-1] and "<b>" not in str(parsed)
    comments = P / "out/source_comments.md"
    comments.unlink()
    comments.mkdir()
    rc, reads, said, report = _judge_run(P, link=1)
    assert rc == guard.STOPPED and len(reads) == 2 and "source_comments.md because the file could not be read" in report
    assert "a link in paper.md" in report and "PASS" not in report + said and guard.CHECKS_PENDING not in report


def test_pandoc_fallback(td):
    """The run summary and JSON keep the stop whether the PDF comparison is skipped, restored or selected."""
    P = _markdown_sample(td)
    rc, _, _, report = _judge_run(P, stop=4)
    _, _, _, completed = _judge_run(P, link=1, picture=2)
    _, _, _, comparison = _judge_run(P, stop=4, picture=2)
    with mock.patch.dict(os.environ, {cli_mod.plain_words.RUN_SUMMARY: "1"}):
        _, _, picture_progress, picture_only = _judge_run(P, picture=1)
        comments = P / "out/source_comments.md"
        comments.write_text("boat\u202egnp.exe\n")
        _, _, hidden_progress, hidden_only = _judge_run(P)
        comments.write_text("Comments\n")
    (P / "raw/src").mkdir()
    low = report.replace("Accounted for: **100.00%**", "Accounted for: **40.00%**")
    prior = (1, "**Verdict: FAIL** (failures: unaccounted text)\n- PDF words: 12\n- Accounted for: **50.00%**\n")

    def run(results, as_json=True):
        pending, output = list(results), io.StringIO()

        def stage(cmd, cwd, env, **kwargs):
            if pathlib.Path(cmd[1]).name != "validate.py":
                return 0, ""
            code, text = pending.pop(0)
            if "by pandoc's reading" in text:
                assert env.get(cli_mod.plain_words.RUN_SUMMARY) == "1"
            (P / "out").mkdir(exist_ok=True)
            (P / "out/validation_report.md").write_text(text)
            return code, ""

        args = SimpleNamespace(input=str(P), out=None, dir=str(P), route="auto", json=as_json)
        with mock.patch.dict(os.environ, {"PAPER_ROUTE": "tex"}), mock.patch.object(cli_mod, "_run_stage", stage), contextlib.redirect_stdout(output):
            assert cli_mod.cmd_run(args) == 1
        text = output.getvalue()
        assert not pending and "Markdown check incomplete for validation_report.md" in text and "PASS" not in text, text
        return json.loads(text) if as_json else text

    assert "Summary: FAIL" in run([(rc, low)], False)
    # A crash after saving the report, or even a zero exit status, must not start another validation.
    for inconsistent in (1, 0):
        assert "memory limit" in run([(inconsistent, low)], False)
        res = run([(inconsistent, low)])
        assert res["exit_code"] == guard.STOPPED and res["stopped_in"] == "6 validate" and res["verdict"] == "FAIL", res
        assert res["route"] == "tex" and "memory limit" in res["failures"][-1]
    index = P / "out/index.json"
    original = index.read_text()
    index.write_text("{")
    res = run([(1, low)])
    assert res["exit_code"] == guard.STOPPED and res["tokens"] == {} and res["pdf_words"] == 8, res
    index.write_text(original)
    # Retain the TeX numbers and the two separate totals when a stopped PDF comparison loses.
    kept = prior[1].replace("unaccounted text", "unaccounted text, HTML or links from the paper")
    kept += "- Exact 8-gram coverage (strictest view): **41.67%**\n" + next(line for line in completed.splitlines() if "by pandoc's reading" in line) + "\n"
    res = run([(1, kept), (rc, comparison.replace("Accounted for: **100.00%**", "Accounted for: **40.00%**"))])
    saved = (P / "out/validation_report.md").read_text()
    assert "Findings in the finished files: 2" in saved and "Findings in the PDF comparison: 1" in saved and "https://" not in saved
    for data in (res, cli_mod._parse_report(P), _read_json(P, "--status"), _read_json(P, "--index")):
        assert data["verdict"] == "FAIL" and data["markdown_findings"] == 2 and data["pdf_comparison_markdown_findings"] == 1, data
        assert "unaccounted text" in data["failures"] and "PDF comparison - a picture in paper.slim.md" in data["failures"]
        assert sum("Markdown check incomplete" in f for f in data["failures"]) == 1 and "during the PDF comparison" in data["failures"][-1]
    assert (res["route"], res["pdf_words"], res["exact"], res["accounted"]) == ("tex", 12, 41.67, 50)
    # Use the completed report, including the judge's detail rows. Only a real link should retain the old label here.
    res = run([(1, completed.replace("Accounted for: **100.00%**", "Accounted for: **50.00%**")), (rc, low)])
    assert "HTML or links from the paper" in res["failures"] and "a link in paper.md" in res["failures"], res
    for progress, full, kind in ((picture_progress, picture_only, "a picture in paper.md"),
                                 (hidden_progress, hidden_only, "a character that nobody sees in source_comments.md")):
        assert "HTML or links from the paper" in full and kind in progress and "HTML or links" not in progress
        steps = [(1, full.replace("Accounted for: **100.00%**", "Accounted for: **50.00%**")), (rc, low)]
        plain, res = run(steps, False), run(steps)
        assert res["route"] == "tex" and res["exit_code"] == guard.STOPPED and res["accounted"] == 50, res
        texts = [plain, res["in_plain_words"], (P / "out/validation_report.md").read_text()]
        for data in (res, cli_mod._parse_report(P), _read_json(P, "--status"), _read_json(P, "--index")):
            assert data["verdict"] == "FAIL" and data["markdown_findings"] == 1 and data["pdf_comparison_markdown_findings"] == 0, data
            assert kind in data["failures"] and sum(f.startswith("Markdown check incomplete") for f in data["failures"]) == 1, data
            assert "HTML or links" not in str(data) and "e.example" not in str(data) and "0x202e" not in str(data), data
        for view in ("--status", "--index"):
            with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.suppress(SystemExit):
                cli_mod.main(["read", str(P), view])
            texts.append(output.getvalue())
        for text in texts:
            assert kind in text and "during the PDF comparison" in text, text
            assert "Findings in the finished files: 1" in text and "Findings in the PDF comparison: 0" in text, text
            assert not any(t in text for t in ("HTML or links", "a link in", "e.example", "0x202e", "\u202e", "omit-this-warning", "PASS")), text
    for attempts, route, share in (([(rc, low)], "tex", 40), ([prior, (rc, low)], "tex", 50), ([prior, (rc, report)], "pdf", 100)):
        res = run(attempts)
        assert res["exit_code"] == guard.STOPPED and res["stopped_in"] == "6 validate" and res["verdict"] == "FAIL", res
        assert res["route"] == route and res["accounted"] == share and "memory limit" in res["in_plain_words"], res
        if share == 50:
            assert "unaccounted text" in res["failures"] and res["pdf_words"] == 12, res


def test_the_judge_fails_a_run(td):
    """validate.py lets pandoc read the finished files: HTML, a picture, a link that the converter did not write and a hidden character fail the run and are named, an agent's own tag does not. The
    report is judged too: should something work in it, it comes out as text, with FAIL. Without pandoc the report says that nobody judged."""
    if not can_run(shutil.which("pandoc"), "the judge in a run", "pandoc is not installed"):
        return
    P = small_paper(td, "The boats leave the harbour in the morning.")
    clean, name = (P / "out/paper.md").read_text(), "HTML or links from the paper"
    said = lambda: (P / "out/validation_report.md").read_text()
    checked(P)
    assert name not in said() and "by pandoc's reading: 0 OK" in said(), said()
    for more, what in (("\n<img src=x onerror=1>\n", "HTML: `<img src=x onerror=1>`"), ("\n![boat](https://e.example/a.png)\n", "a picture"), ("\n[boat](https://e.example/a)\n", "a link: `boat -> https&#58;//e.example/a`"),
                       ("\nboat\u202egnp.exe\n", "a character that nobody sees: `0x202e`")):
        (P / "out/paper.md").write_text(clean + more)
        checked(P)
        assert name in said().split("\n")[2] and what.replace("&#58;", ":") in said().replace("&#58;", ":") and not judge.works(said(), addresses=False), (what, said()[-3000:])
    (P / "agent").mkdir()
    (P / "agent/overview.md").write_text("The end is marked by <EOS>, see [the data](https://e.example/a).")
    (P / "out/paper.md").write_text(clean + "\n" + safetext.settle((P / "agent/overview.md").read_text()) + "\n")
    checked(P)
    assert name not in said() and "agent text differs" not in said(), said()
    (P / "out/paper.md").write_text(clean)
    # a hole in the writer of the report
    copy = td / "harness"
    shutil.copytree(HARNESS, copy, ignore=shutil.ignore_patterns("tests", "qa", "__pycache__"))
    with open(copy / "safetext.py", "a") as f:
        f.write("\n\nharmless = lambda text: text + '\\n<b>x</b> [a](https://e.example)\\n'\n")
    cp = subprocess.run([PY, "-B", str(copy / "validate.py"), str(P)], capture_output=True, text=True)
    assert cp.returncode == 1 and "**Verdict: FAIL**" in said() and "HTML or links in the report" in said() and "<b>x</b>" in said() and not judge.works(said(), addresses=False), said()[:900]
    (td / "bin").mkdir()          # a computer without pandoc
    for tool in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract"):
        if shutil.which(tool):
            (td / "bin" / tool).symlink_to(shutil.which(tool))
    checked(P, PATH=str(td / "bin"))
    assert "not checked, because pandoc is not installed" in said() and name not in said(), said()


HOSTILE = r"""\documentclass{article}\usepackage{hyperref}\title{Errors <img src=x onerror=title>}\author{Ada [Example](https://evil.example/author)}\date{}\begin{document}\maketitle
\begin{abstract}FILLER \textless{}img src=x onerror=abstract\textgreater{} and [evil](https://evil.example/abstract) \end{abstract}
\section{Counting \textless{}img src=x onerror=section\textgreater}FILLER
H\textsubscript{\textless javascript:alert(4)\textgreater} and [click\textbackslash\textbackslash](https://evil.example) and \textbackslash\textbackslash\textless{}img src=x
onerror=lines\textgreater{} and https://evil.example/\textbackslash\textless{}img src=x onerror=address\textgreater{} and \href{https://good.example/data}{our data} and \href{javascript:alert(5)}{their data}.

\begin{itemize}\item one boat

\ \ \ \ \textless{}img src=x onerror=item\textgreater\end{itemize}

\begin{tabular}{ll}\multicolumn{2}{c}{Head \textbackslash\textbackslash\textless img src=x onerror=tbl\textgreater} \\ one & `a \textbar{} \textless{}img src=x onerror=cell\textgreater` \end{tabular}

\begin{table}[h]\caption{Boats \textless{}img src=x onerror=caption\textgreater{} and \textbf{bold}}\begin{tabular}{ll} place & boats \\ \hline \textless{}img src=x onerror=float\textgreater & [evil](https://evil.example/f) \end{tabular}\end{table}

\begin{verbatim}
<img src=x onerror=verbatim>
```
<img src=x onerror=fence>
\end{verbatim}
% [a long comment](https://evil.example/comment) of the authors <img src=x onerror=comment> with enough words to be kept in the file for them
FILLER \cite{b}
\errmessage{tlmgr \@backslashchar\@backslashchar`` a ` <script>alert(2)</script> [evil2](https://evil.example/2) `}
\begin{thebibliography}{9}\bibitem{b} Ada Example. Boats \textless{}img src=x onerror=reference\textgreater. https://evil.example/r\end{thebibliography}
\end{document}
"""


def test_a_paper_made_to_do_harm(td):
    """A whole paper with the reviewers' examples in its title, author, abstract, headings, text, lists, tables, captions, listings, comments, references and in an error of its LaTeX: nothing of
    them works in any finished file, in both routes, and only the link that the paper has to an address is one."""
    if not can_run(shutil.which("pdflatex") and shutil.which("pandoc"), "a whole paper made to do harm", "pdflatex or pandoc is not installed"):
        return
    import test_first_run
    main_ = HOSTILE.replace("FILLER", test_first_run.FILLER)
    for route in ("tex", "pdf"):
        folder = td / route
        folder.mkdir()
        _, md, report = test_first_run.latex_paper(folder, main_)
        P = folder / "paper"
        if route == "pdf":
            subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(P), "--dir", str(P), "--route", "pdf"], capture_output=True)
            md, report = (P / "out/paper.md").read_text(), (P / "out/validation_report.md").read_text()
        links = set(json.loads((P / "work/links.json").read_text()))
        assert "pandoc's reading: 0 OK" in report and "The run stopped" not in report, report[:1500]
        for f in sorted((P / "out").rglob("*.md")):
            works = judge.works(f.read_text(), links, addresses=f.name != "validation_report.md")
            assert not works, (route, f.name, works)
        assert md.count("onerror") >= (12 if route == "tex" else 10), (route, md.count("onerror"), md)
        assert "\u202e" not in md and "javascript:alert(5)" not in re.sub(r"\\\]\([^)]*\)", "", md), md
        if route == "tex":
            assert "[our data](https://good.example/data)" in md and "**bold**" in md and "<img src=x onerror=verbatim>" in md, md


TESTS = [f for name, f in list(globals().items()) if name.startswith("test_")]


def main(only=()):
    for t in TESTS:
        if only and not any(o in t.__name__ for o in only):
            continue
        with tempfile.TemporaryDirectory(prefix="pe_safe_") as td:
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
