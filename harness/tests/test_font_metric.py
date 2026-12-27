#!/usr/bin/env python3
"""What a build says about a font whose compiled metric (.tfm) is missing, and how the first-run counts split by route. No test here starts TeX, kpsewhich or a container.

Run by run_all.py; on its own: .venv/bin/python -m unittest harness/tests/test_font_metric.py
"""
import contextlib
import copy
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests"), str(HARNESS / "tests/first_run")]
import build_tex  # noqa: E402
import measure  # noqa: E402
import plain_words  # noqa: E402
import sandbox  # noqa: E402
from test_first_run import REPORT, _run_stubs, _stub_pipeline  # noqa: E402

LOG = """(./main.tex
! Font T2A/cmr/m/n/10.95=%s at 10.95pt not loadable: Metric (TFM) file no
t found.
<to be read again>
                   relax
l.5 a word
!  ==> Fatal error occurred, no output PDF file produced!
"""
CONTROL = "/tex/tfm/cmr10.tfm\n"         # a font that every TeX has: without it, the lookup itself did not work
TODAY = ("missing from this computer's TeX: the font %s. Install the package that holds it: `tlmgr search --global --file /%s.tfm` names it; "
         "compile failed (engine=pdflatex, exit codes [1, 1, 1]); see ")


def said_by_kpsewhich(out="", code=0):
    return lambda cmd, **options: subprocess.CompletedProcess(cmd, code, out, "")


def raises(error):
    def lookup(cmd, **options):
        raise error
    return lookup


class Build(unittest.TestCase):
    """The build of a paper whose LaTeX stops, with stand-ins for every program it starts."""

    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="pe_font_test_")
        self.addCleanup(td.cleanup)
        self.td = pathlib.Path(td.name).resolve()

    def build(self, log, lookup, backend="none", folder="paper"):
        """What build_tex.py writes to error.txt. The lookups it started are in self.asked: (command, options, what lay in the folder it ran in)."""
        P, self.asked = self.td / folder, []
        (P / "raw/src").mkdir(parents=True)
        (P / "raw/src/main.tex").write_text("\\documentclass{article}\\begin{document}A word.\\end{document}")
        (P / "raw/src/lacodes.mf").write_text("the paper's own file")

        def run(cmd, **options):
            if "kpsewhich" in cmd:
                self.asked.append((cmd, options, os.listdir(options["cwd"])))
                return lookup(cmd, **options)
            return subprocess.CompletedProcess(cmd, 1, log, "")
        with mock.patch.object(sandbox, "run", run), mock.patch.object(sandbox.shutil, "which", lambda name, **k: f"/bin/{name}"), \
                mock.patch.dict(os.environ, {"PAPER_EXTRACT_SANDBOX": backend}), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            build_tex.main(P)
        return (P / "build/error.txt").read_text().strip()

    def report(self, error, route="pdf"):
        """The next step in the report, with the arguments that validate.py gives for this error."""
        if route == "pdf":
            how = {"install": error if "tlmgr" in error or "install" in error.lower() else None, "fell_back": error}
        else:
            how = {"install": error}
        return next(l for l in plain_words.explain("PASS", [], 100, [], [], [], [], [], "papers/x", route=route, **how) if l.startswith("**Next step:**"))

    def names_no_package(self, error, route="pdf"):
        for text in (error.split("; see /")[0], self.report(error, route)):
            self.assertNotRegex(text.lower(), "install|tlmgr|run the same command")

    def test_source_is_there(self):
        """A source that fits the name: no package to install and nothing to run again. The message names the file and does not say that the font can be made."""
        for font, file in (("larm1095", "lacodes.mf"), ("rxbx1200", "rxcodes.mf"), ("ecrm1095", "ecrm.mf"), ("boats10", "boats10.mf")):
            with self.subTest(font):
                error = self.build(LOG % font, said_by_kpsewhich(f"{CONTROL}/tex/source/{file}\n", 2), folder=font)
                self.names_no_package(error)
                self.assertIn(f"the compiled metric {font}.tfm", error)
                self.assertIn(f"({file})", error)
                self.assertIn(f"TeX found a possible source ({file})", error)
                self.assertIn("The build keeps font makers off", self.report(error))

    def test_folder_called_install(self):
        """The path of the log in the message can hold the word "install"; that is no advice."""
        error = self.build(LOG % "larm1095", said_by_kpsewhich(CONTROL + "/tex/lacodes.mf\n", 2), folder="my installs/paper")
        self.names_no_package(error)

    def test_latex_went_on_without_the_font(self):
        """When LaTeX makes the PDF all the same, the message comes from the build record, and the report does not ask for another run either."""
        with mock.patch.object(sandbox, "run", said_by_kpsewhich(CONTROL + "/tex/lacodes.mf\n", 2)):
            self.names_no_package(build_tex.missing_said(["the font larm1095"], "none"), route="tex")
        self.assertIn("Then run the same command again.", self.report(TODAY % ("x", "x"), route="tex"))

    def test_nothing_is_there(self):
        """An incomplete search can suggest a package lookup, but it cannot prove a package is missing."""
        error = self.build(LOG % "larm1095", said_by_kpsewhich(CONTROL, 3))
        self.assertIn("the compiled metric larm1095.tfm", error)
        self.assertIn("A package may be missing", error)
        self.assertIn("tlmgr search --global --file /larm1095.tfm", self.report(error))
        self.assertNotIn("Install the package that holds it", error)
        self.assertNotIn("Then run the same command again.", self.report(error))
        self.assertEqual(len(self.asked), 1)

    def test_lookup_setup_did_not_work(self):
        with mock.patch.object(sandbox, "wrap_command", side_effect=RuntimeError("backend unavailable")):
            message = build_tex.missing_said(["the font larm1095"], "docker")
        self.assertIn("could not be checked", message)
        self.names_no_package(message)

        with mock.patch.object(tempfile, "TemporaryDirectory", side_effect=OSError("cannot create lookup folder")):
            message = build_tex.missing_said(["the font larm1095"], "none")
        self.assertIn("could not be checked", message)
        self.names_no_package(message)
        with mock.patch.object(tempfile, "TemporaryDirectory") as directory, mock.patch.object(sandbox, "run", said_by_kpsewhich(CONTROL, 3)):
            directory.return_value.__enter__.return_value = str(self.td)
            directory.return_value.__exit__.side_effect = OSError("cannot close lookup folder")
            message = build_tex.missing_said(["the font larm1095"], "none")
        self.assertIn("could not be checked", message)
        self.names_no_package(message)

    def test_lookup_uses_a_whole_font_name(self):
        for i, name in enumerate(("sub/larm1095", "larm1095.other")):
            error = self.build(LOG % name, said_by_kpsewhich(CONTROL, 1), folder=str(i))
            self.assertEqual(self.asked, [])
            self.assertNotIn("compiled metric", error)

    def test_file_and_font_names_are_not_installation_advice(self):
        for text in ("TeX is installed but does not start", "the compiled metric install10.tfm", "the compiled metric tlmgr.tfm"):
            self.assertNotIn("Then run the same command again", self.report(text))

    def test_lookup_did_not_work(self):
        """No program, no answer in time, a sandbox or container that does not start, a program that was stopped, a TeX that finds nothing at all: the message claims neither."""
        cases = {"no program": raises(FileNotFoundError("kpsewhich")), "too slow": raises(subprocess.TimeoutExpired("kpsewhich", 30)), "sandbox": said_by_kpsewhich("", 71),
                 "container": said_by_kpsewhich("", 125), "stopped": said_by_kpsewhich(CONTROL, -9), "no settings": said_by_kpsewhich("", 4)}
        for name, lookup in cases.items():
            with self.subTest(name):
                error = self.build(LOG % "larm1095", lookup, folder=name)
                self.names_no_package(error)
                self.assertIn("the compiled metric larm1095.tfm", error)
                self.assertIn("could not be checked", error)
                self.assertNotIn(".mf", error)

    def test_hostile_names(self):
        """The name is the paper's. One that is no plain name reaches no program, and the message gives no command with it."""
        error = self.build(LOG % "-progname", said_by_kpsewhich(CONTROL + "/tex/lacodes.mf\n", 2))
        self.assertEqual(self.asked, [])
        self.names_no_package(error)
        self.assertIn("could not be checked", error)
        with mock.patch.object(sandbox, "run") as run:
            for bad in ("-output-directory=x", "--", "", "../larm1095", "a/b", "a b", "a;id", "$(id)", "`id`", "a\nb", "larm1095\n", "é10", "a.b", "x" * 200):
                self.assertEqual(build_tex.font_sources([bad], "none"), {bad: None}, bad)
            run.assert_not_called()

    def test_lookup_has_the_safeguards_of_the_build(self):
        """The lookup gets the environment, the sandbox or container, no network, a time limit and an empty folder; each name is one argument behind "--"."""
        backends = ["none", "docker"] + (["seatbelt"] if sys.platform == "darwin" else [])
        for backend in backends:
            with self.subTest(backend):
                self.build(LOG % "larm1095", said_by_kpsewhich(CONTROL, 3), backend, folder=backend)
                (cmd, options, files), = self.asked
                self.assertEqual(cmd[-5:], ["--", "cmr10.tfm", "larm1095.mf", "lacodes.mf", "larm.mf"])
                self.assertEqual(files, [])
                self.assertFalse(options.get("shell"))
                self.assertLessEqual(options["timeout"], build_tex.TEX_TIMEOUT)
                self.assertEqual(options["env"], build_tex._tex_env(tmp_dir=options["cwd"]))
                self.assertLessEqual(build_tex.NO_FONT_TOOLS.items(), options["env"].items())
                self.assertEqual(options["stdin"], subprocess.DEVNULL)
                if backend == "docker":
                    self.assertTrue({"--network=none", "--cap-drop=ALL", "MKTEXTFM=0", "MKTEXMF=0", "shell_escape=f"} <= set(cmd), cmd)
                if backend == "seatbelt":
                    self.assertEqual(cmd[0], "/usr/bin/sandbox-exec")
                    self.assertIn("(deny network*)", cmd[2])

    def test_no_family_from_a_name_that_only_looks_alike(self):
        """lasy13 begins like the Cyrillic fonts of lacodes.mf and is none of them; a file with other letters in its name is another file."""
        with mock.patch.object(sandbox, "run", said_by_kpsewhich(CONTROL + "/tex/lacodes.mf\n/tex/LASY.mf\n", 2)) as run:
            self.assertEqual(build_tex.font_sources(["lasy13", "larm1095"], "none"), {"lasy13": "", "larm1095": "lacodes.mf"})

    def test_a_package_and_fonts(self):
        """Each thing that is missing gets its own advice, and without a font nothing is looked up."""
        with mock.patch.object(sandbox, "run", said_by_kpsewhich(CONTROL + "/tex/lacodes.mf\n", 5)):
            text = build_tex.missing_said(["the font larm1095", "the package own.sty", "the font none10", "the font larm1000", "the font -x"], "none")
        package, absent, source, unknown = text.split("; missing from this computer's TeX: ")
        self.assertEqual(package, "missing from this computer's TeX: the package own.sty. Install the package that holds it: "
                                  "`tlmgr search --global --file /own.sty` names it, often it is `tlmgr install own`")
        self.assertIn("the compiled metric none10.tfm", absent)
        self.assertIn("/none10.tfm", absent)
        self.assertTrue(source.startswith("the compiled metrics larm1095.tfm, larm1000.tfm. ") and "(lacodes.mf)" in source, source)
        self.assertTrue(unknown.startswith("the compiled metric -x.tfm. ") and "could not be checked" in unknown, unknown)
        with mock.patch.object(sandbox, "run") as run:
            self.assertEqual(build_tex.missing_said([], "none"), "")
            self.assertIn("the package own.sty", build_tex.missing_said(["the package own.sty"], "none"))
            run.assert_not_called()


ROUTES = ("latex_direct", "pdf_direct", "pdf_after_latex", "route_unknown")
OLD_COUNTS = ("drawn", "not_loaded", "attempts", "without_verdict", "words_measured", "words_median", "PASS", "SCAN", "FAIL", "PASS_when_measured")


class Routes(unittest.TestCase):
    """measure.py: attempts and passes by the route that gave the text."""

    def adds_up(self, c):
        self.assertEqual(sum(c[r] for r in ROUTES), c["attempts"], c)
        self.assertEqual(sum(c[f"PASS_{r}"] for r in ROUTES), c["PASS"], c)

    def measured(self, folder, scripts=(), tex=True, env=None, before=None, route="auto"):
        """The row that measure.py writes for a run of the real cli.py, whose stages are stand-ins."""
        with tempfile.TemporaryDirectory(prefix="pe_routes_") as td:
            P, H = _stub_pipeline(pathlib.Path(td).resolve() / folder, {"validate": REPORT, **dict(scripts)}, tex=tex)
            if before:
                (P / "work").mkdir(exist_ok=True)
                (P / "work/tex_fallback.json").write_text(json.dumps(before))
            with mock.patch.dict(os.environ, env or {}):
                res, _ = _run_stubs(P, H, route=route)
            with mock.patch.object(measure.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(res), "")):
                return res, measure.one({"id": P.name, "latex_source": tex}, P.parent, HARNESS)

    def test_what_cli_reports(self):
        """LaTeX, no LaTeX, LaTeX that failed, and a PDF route that the person forced: only the third is a fallback, also when an older run left its fallback file."""
        old = {"stage": "1b build TeX", "error": "from an older run"}
        crash = {"build_tex": "import sys; sys.exit('compile failed')\n"}
        cases = {"latex": (self.measured("a"), "latex_direct"), "no latex": (self.measured("b", tex=False), "pdf_direct"), "failed": (self.measured("c", crash), "pdf_after_latex"),
                 "forced": (self.measured("d", crash, route="pdf", before=old), "pdf_direct"),
                 "forced by the variable": (self.measured("e", crash, env={"PAPER_ROUTE": "pdf"}, before=old), "pdf_direct")}
        for name, ((res, row), want) in cases.items():
            with self.subTest(name):
                self.assertEqual((res["route"], res["fallback_from_tex"]), ("tex" if want == "latex_direct" else "pdf", want == "pdf_after_latex"))
                self.assertEqual("latex_not_used" in row, want == "pdf_after_latex")
                self.assertIs(row["fallback_from_tex"], res["fallback_from_tex"])
                self.assertEqual(measure.route_group(row), want)
        rows = [row for (_, row), _ in cases.values()]
        c = measure.counts(rows, rows)
        self.assertEqual([c[r] for r in ROUTES], [1, 3, 1, 0])
        first = [{**r, "year": 2026, "field": "test", "verdict": "PASS"} for r in rows]
        output = measure.table(first)
        self.assertIn("| Direct LaTeX | 1 | 1 |", output)
        self.assertIn("| Direct PDF | 3 | 3 |", output)
        self.assertIn("| PDF after LaTeX | 1 | 1 |", output)
        self.assertIn("| Unknown | 0 | 0 |", output)
        self.adds_up(c)

    def test_no_route_is_guessed(self):
        """A run without a summary, a record without a route and one that contradicts itself are unknown."""
        for error in (subprocess.TimeoutExpired("cli.py", 1800), None):
            with mock.patch.object(measure.subprocess, "run", side_effect=error, return_value=subprocess.CompletedProcess([], 1, "", "a crash")):
                self.assertEqual(measure.route_group(measure.one({"id": "x", "latex_source": True}, pathlib.Path("/nowhere"), HARNESS)), "route_unknown")
        for row in ({}, {"latex_source": True}, {"latex_source": False}, {"route": None}, {"route": "scan"}, {"route": "tex", "fallback_from_tex": True}, {"latex_not_used": "x"}):
            self.assertEqual(measure.route_group(row), "route_unknown", row)

    def test_conflicting_or_invalid_fallback_fields(self):
        for fields in ({"fallback_from_tex": False, "latex_not_used": "error"}, {"fallback_from_tex": 0}, {"fallback_from_tex": ["true"]}, {"route": []}):
            with self.subTest(fields):
                self.assertEqual(measure.route_group({"route": "pdf", **fields}), "route_unknown")

    def test_old_rounds(self):
        """The six result files stay readable as they are: every old column has its old value and place, and the new ones add up, in each round and in their sum."""
        files = [str(HARNESS / f"tests/first_run/round{n}{end}.json") for n in range(1, 7) for end in ("", "_result")]
        lines = [[cell.strip() for cell in line.split("|")[1:-1]] for line in measure.show(files).splitlines()]
        self.assertEqual(lines[0][1:11], list(OLD_COUNTS))
        self.assertEqual(lines[-1][:11], ["all", "180", "8", "172", "1", "169", "99.95", "17", "0", "154", "33"])
        self.assertEqual(len(lines), 9)
        for line in lines[2:]:
            self.adds_up({k: int(v) for k, v in zip(lines[0][1:], line[1:]) if k != "words_median"})
        self.assertEqual(dict(zip(lines[0], lines[-1]))["route_unknown"], "1")          # 2402.11657v2 took more than 30 minutes
        totals = dict(zip(lines[0], lines[-1]))
        self.assertEqual([int(totals[r]) for r in ROUTES], [97, 50, 24, 1])
        self.assertEqual([int(totals["PASS_" + r]) for r in ROUTES], [6, 11, 0, 0])

    def test_counting_changes_no_record(self):
        rows = json.loads((HARNESS / "tests/first_run/round4_result.json").read_text())["results"]
        was = copy.deepcopy(rows)
        measure.counts(rows, rows), measure.table(rows)
        self.assertEqual(rows, was)


if __name__ == "__main__":
    unittest.main()
