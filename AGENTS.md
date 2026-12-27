# paper-extract: notes for agents

paper-extract converts research papers into Markdown, CSV and JSON and checks the result against the PDF. Read `README.md` for what
it does and `harness/README.md` before changing a
stage or an agent file.

## Setup

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

The 20 test papers live in a second repository, outside this checkout (set
`PAPER_EXTRACT_CORPUS`). A fresh clone of it lacks the papers' own PDFs and LaTeX; its README has the one command that downloads
them again. A `papers/` folder in this repository that is not empty is used instead of the one beside it, and `run` makes one, so
set `PAPER_EXTRACT_CORPUS` before a full test run if you have converted papers here.

Run Python as `.venv/bin/python`. The system `python3` has no numpy.

## Tests

```bash
.venv/bin/python harness/tests/run_all.py --fast           # over 15 minutes on a busy Mac; not timed on an idle one
.venv/bin/python harness/tests/run_all.py                  # about 10 minutes on Linux with 4 processors
.venv/bin/python -m unittest discover -s harness/qa -p 'test_*.py'   # reading-test runners and grader, no model calls
```

- `--fast` runs the unit, command-line, local-PDF and planted-error tests. The full run adds two parts over all 20 papers: validate
  each one, and convert each one again from `raw/` and `agent/` and require the same `paper.md`. Without any converted papers the
  full run fails; `--fast` leaves these two parts out.
- A test that cannot run is skipped and named with its reason, and the run ends with `EVERY TEST THAT RAN PASSED, N SKIPPED`: a paper's
  sources are missing, or the computer lacks something. After a failure the other sections still run; the end then says `N FAILED`, lists
  each one, and the exit code is 1.
- `ALL TESTS PASSED` needs a disk that tells `A` from `a`, and an ordinary Mac disk does not. **On a Mac a full result is
  `EVERY TEST THAT RAN PASSED, 1 SKIPPED`,** with all programs installed and working (`claude` and `codex` too), and the one skipped is "two figure files that differ only in case". That test runs on Linux.
  It is 2 skipped when biber is installed but does not start, as with TeX Live 2024 on macOS 27; `doctor` says so. (To run the first one on a Mac,
  point `TMPDIR` at a case-sensitive volume; nobody has tried this.) On Linux the three sandbox tests are always skipped, because they need macOS.
  So a change is fully tested only when both systems have run it.
- Regression tests for the checks and the converter go in `harness/tests/test_source_checks.py`, which `run_all.py` runs too; those for papers written to do harm go in `test_safety.py`.
- **A new comparison of texts needs a line in `REPEATED` of `test_safety.py`,** which runs it on 20, 40 and 80 KB that say the same again and again. New text in a Markdown file goes through `safetext.esc()`.
- `harness/tests/plant_errors.py` measures which single errors a passing run hides, and `planted_table.py` makes one table of the saved
  counts. The result files quote the papers: keep them in the corpus, never here. One paper took 31 minutes on a busy Mac and 2 to 15 minutes on Linux with 4 processors. Run it after changing a check.

## Layout

| Path | What it is |
|---|---|
| `harness/cli.py` | The `paper-extract` command: `run`, `worklist`, `decompose`, `read`, `extract`, `doctor` |
| `harness/fetch.py`, `build_tex.py`, `prepare_tex.py`, `latex_tables.py`, `texmath.py`, `assemble.py` | The route for papers with LaTeX source |
| `harness/assemble_pdf.py`, `pdftext.py`, `glyphs.py`, `eqlayout.py`, `ocr_pdf.py`, `scan.py` | The route for PDFs and scans |
| `harness/chart_points.py`, `raster_chart.py`, `crop_read.py` | Charts: from the drawing, from pixels, from two models |
| `harness/chart_values.py` | Collects what those three measured into `out/charts/`, one CSV and one JSON per figure |
| `harness/validate.py`, `meaning.py`, `tablecheck.py`, `agentnums.py`, `numtrace.py` | The checks and the report |
| `harness/guard.py` | Runs `validate.py` with a time limit, and writes the report when it breaks |
| `harness/safetext.py`, `judge.py` | Text of a paper as Markdown in which nothing works; pandoc's judgement of the finished files |
| `harness/extract_table.py` | `extract`: a table of facts across papers, with quotes |
| `harness/sandbox.py` | Runs LaTeX, model readers and agents without access to the rest of the computer |
| `harness/run.sh` | The same steps as a shell script |
| `harness/qa/` | Reading tests: runners, grader and results |
| `papers/` | Your own conversions. Git ignores it |

## Rules that matter

1. **`out/` is generated. Never edit it.** Fix the converter, or a file in the paper's `agent/` folder, and convert again.
2. **The paper's own text is the source.** Models propose; a proposal is used only when it matches what the page prints.
3. **Do not loosen a check to get a `PASS`.** When a check fails, look at the page first. It is usually right.
4. **`PASS` is not proof.** Agent notes, letters that look alike and scans are only partly checked. Compare a correction with the
   page or the chart data before you accept it, also when the paper still passes.
5. **After changing the converter,** convert the affected papers again, read every changed line with `git diff` in the corpus, run the
   full tests, and commit both repositories together. Also convert a copy without its `agent/` folder: that is the state a new
   paper starts in. Neither command below calls a model or downloads anything:

   ```bash
   P=$(.venv/bin/python -c 'from harness.corpus import papers_root; print(papers_root())'); .venv/bin/paper-extract run $P/1706.03762 --dir $P/1706.03762   # again, in place
   mkdir -p /tmp/new; cp -R $P/1706.03762 /tmp/new/; rm -r /tmp/new/1706.03762/agent                 # as a new paper
   .venv/bin/paper-extract run /tmp/new/1706.03762 --dir /tmp/new/1706.03762
   ```
6. **Do not edit `harness/` or a paper's files while a run is using them.** Three audits were lost that way.
7. **To test on a copy of a paper, copy `raw/` too.** A symlinked `raw/` stops with "path escapes the paper directory".
8. **Every fix gets a regression test** that fails without the fix.
9. **Ask before anything that costs money.** These call paid models: `paper-extract extract`, `harness/qa/run_track_d.py`,
   `harness/qa/run_single_query.py`. `decompose`, its `--audit` and the chart readers use the subscription of an installed agent.
   `harness/qa/run_track_b.py` and `harness/qa/run_crop_baseline.py` run the installed `claude`.
