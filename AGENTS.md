# paper-extract: notes for agents

paper-extract converts research papers into Markdown, CSV and JSON and checks the result against the PDF. Read `README.md` for what
it does and `harness/README.md` before changing a
stage or an agent file.

This file is for changing the code. To set the tool up and convert a paper for someone, follow [docs/agent-guide.md](docs/agent-guide.md).

## Setup

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

Run Python as `.venv/bin/python`. The original test corpus is private. You can start without it.
To test your own saved conversions, set `PAPER_EXTRACT_CORPUS` to the folder that contains the paper folders.
The tools use its `papers/` subfolder if present. This setting also changes the default destination for new papers.
Without it, tests look in a nonempty `papers/` in this checkout before looking for a sibling corpus.

## Tests

From a fresh checkout, start with the fast suite and the reading-test unit tests.

```bash
.venv/bin/python harness/tests/run_all.py --fast
.venv/bin/python -m unittest discover -s harness/qa -p 'test_*.py'   # reading-test runners and grader, no model calls
```

- `--fast` runs unit, command-line, local PDF and mutation tests. It omits the corpus validation and rebuild sweeps.
  Some tests still require specific papers.
  The restore command named in a skip message is unavailable in this checkout.
- With copies of your own passing conversions, run `.venv/bin/python harness/tests/run_all.py` for both sweeps.
  The full suite fails without a paper folder containing `out/paper.md`. Keep `raw/paper.pdf` and `work/manifest.json`.
  The rebuild compares `out/paper.md` line by line and also needs `build/` for papers with `raw/src/` or
  `work/docling/` for PDF-only papers.
- Report the platform, command, failures and skips. `EVERY TEST THAT RAN PASSED, N SKIPPED` is a partial result.
  `ALL TESTS PASSED` applies only to the selected suite. Check the failure list even if later sections passed.
  Some tests depend on a case-sensitive filesystem, a working Biber installation or a macOS sandbox.
- Regression tests for the checks and the converter go in `harness/tests/test_source_checks.py`, which `run_all.py` runs too; those for papers written to do harm go in `test_safety.py`.
- **A new comparison of texts needs a line in `REPEATED` of `test_safety.py`,** which runs it on 20, 40 and 80 KB that say the same again and again. New text in a Markdown file goes through `safetext.esc()`.
- The planted-error scripts in `harness/tests/` are experimental diagnostics under review. Keep detailed reports
  private because they can quote papers. Compare completed checks of an unchanged copy and an edited copy.
  Require a new finding tied to the specific edit. An exit code alone is insufficient.

## Layout

| Path | What it is |
|---|---|
| `harness/cli.py` | The `paper-extract` command: `run`, `worklist`, `decompose`, `read`, `extract`, `doctor` |
| `harness/fetch.py`, `build_tex.py`, `prepare_tex.py`, `latex_tables.py`, `texmath.py`, `assemble.py` | The route for papers with LaTeX source |
| `harness/assemble_pdf.py`, `pdftext.py`, `glyphs.py`, `eqlayout.py`, `ocr_pdf.py`, `scan.py` | The route for PDFs and scans |
| `harness/chart_points.py`, `raster_chart.py`, `crop_read.py` | Charts: from drawings, pixels and optional model readers |
| `harness/chart_values.py` | Writes CSV and JSON in `out/charts/` for figures with measured values |
| `harness/validate.py`, `meaning.py`, `tablecheck.py`, `agentnums.py`, `numtrace.py` | The checks and the report |
| `harness/guard.py` | Runs `validate.py` with a time limit, and writes the report when it breaks |
| `harness/safetext.py`, `judge.py` | Text of a paper as Markdown in which nothing works; pandoc's judgement of the finished files |
| `harness/extract_table.py` | `extract`: a table of facts across papers, with quotes |
| `harness/sandbox.py` | Limits process access when a sandbox is enabled. Linux has no sandbox by default. |
| `harness/run.sh` | The same steps as a shell script |
| `harness/qa/` | Reading tests, grader and summaries of earlier results |
| `docs/` | Install, use, limits, results and the guide for a person's agent. `docs/example/` is a made-up page with its output, and `docs/assets/draw.py` draws the README's pictures from it |
| `papers/` | Your own conversions. Git ignores it |

## Rules that matter

1. **`out/` is generated. Never edit it.** Fix the converter, or a file in the paper's `agent/` folder, and convert again.
2. **The paper's own text is the source.** Models propose; a proposal is used only when it matches what the page prints.
3. **Do not loosen a check to get a `PASS`.** When a check fails, look at the page first. It is usually right.
4. **`PASS` is not proof.** Agent notes, letters that look alike and scans are only partly checked. Compare a correction with the
   page or the chart data before you accept it, also when the paper still passes.
5. **After changing the converter,** rerun affected papers on copies you can use. Compare the new `out/paper.md`
   with the saved text line by line and check changes against the PDF. Also try a fresh folder containing only a copy
   of `raw/`, without saved `agent/` notes. For each copy, pass its folder to `.venv/bin/paper-extract run <paper_dir>`.
   The command reuses a folder containing `raw/paper.pdf` in place. Check configured chart readers first. They can
   send paper content to a provider and use credit. Run the applicable tests above and report any missing coverage.
6. **Do not edit `harness/` or a paper's files while a run is using them.** Three audits were lost that way.
7. **To test on a copy of a paper, copy `raw/` too.** A symlinked `raw/` stops with "path escapes the paper directory".
8. **Every fix gets a regression test** that fails without the fix.
9. **Ask before anything that costs money.** These call paid models: `paper-extract extract`, `harness/qa/run_track_d.py`,
   `harness/qa/run_single_query.py`. The `decompose` command, its optional audit and configured chart readers can
   send paper content to a provider and use a subscription or API credit.
   `harness/qa/run_track_b.py` and `harness/qa/run_crop_baseline.py` run the installed `claude`.
