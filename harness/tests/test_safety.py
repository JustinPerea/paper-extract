"""Tests against papers that somebody wrote to do harm, or that are only strange: what may leave the computer, how long a check may take, and what a finished file may hold.
Every document here is our own; none holds text of a paper.

Run by run_all.py; on its own: .venv/bin/python harness/tests/test_safety.py [part of a test's name ...]
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parent.parent
REPO = HARNESS.parent
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests")]
import build_tex  # noqa: E402
import cli as cli_mod  # noqa: E402
import sandbox  # noqa: E402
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
