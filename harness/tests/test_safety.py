"""Tests against papers that somebody wrote to do harm, or that are only strange: what may leave the computer, how long a check may take, and what a finished file may hold.
Every document here is our own; none holds text of a paper.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_safety.py [part of a test's name ...]
"""
import concurrent.futures
import functools
import json
import os
import pathlib
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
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
