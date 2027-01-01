# paper-extract harness

Turns an arXiv paper into an agent-ready bundle: one Markdown file with no LaTeX and no required images, plus
CSV/JSON sidecars for tables, figure data, equations and references. Papers with TeX source take the **TeX
route**; papers that arXiv only has as a PDF take the **PDF route** (below), including scans.

## Requirements

- `pandoc`, TeX Live (`pdflatex`, `xelatex`/`lualatex`, `bibtex`/`biber`), poppler (`pdftotext`, `pdftoppm`, `pdfinfo`)
- Python 3.12+ via `pyproject.toml`: `.venv/bin/pip install -e . -c constraints.txt` (or
  `uv pip install -e . -c constraints.txt --python .venv/bin/python`), which installs the `paper-extract` console script and
  runtime dependencies (`pymupdf`, `pymupdf4llm`, `numpy`, `psutil`, `bibtexparser`, `pylatexenc`, `tiktoken`, `fonttools`,
  `pyyaml`, `requests`, `tabulate`). `constraints.txt` pins the versions the test results were made with.
  A newer PyMuPDF can split or order PDF text differently, which changes `paper.md`.
- PDF route only, optional: [Docling](https://github.com/docling-project/docling) (proposes LaTeX for display
  equations; found on `PATH`, at `~/miniconda3/bin/docling`, or via `PAPER_EXTRACT_DOCLING=<path>`;
  `PAPER_EXTRACT_DOCLING=off` disables it). Without it, equations are printed as the PDF's glyphs plus a crop.
  Proposals are cached in `work/docling/formulas.json`. The private corpus kept `docling_formulas.json` for its
  eight PDF-only papers. Those caches are not part of this checkout.
- Optional: `tesseract` (`brew install tesseract`) enables three features: (1) automatic OCR pre-pass on scanned
  image-only PDFs (`ocr_pdf.py` via PyMuPDF + Tesseract, writing `work/ocr.pdf` while leaving `raw/paper.pdf` untouched),
  (2) OCR verification of raster/outlined figure text in `meaning.py`, and (3) tick-label OCR in `raster_chart.py`
  and `chart_points.py`.
- **Optional chart readers** (`crop_read.py`, stage 4c). `run` can use configured readers. `decompose` can also
  start agents and select available readers (`claude_reader.py` for Claude Code and `codex_reader.py` for Codex).
  These tools can send paper content to a provider and use subscription or API credit. `--no-auto-readers` skips
  the extra automatic passes. Configured readers can still run during the initial conversion.
  Set `PAPER_EXTRACT_READER`, `PAPER_EXTRACT_READER_2` and `PAPER_EXTRACT_READER_3` to choose the readers.
  `crop_read.py --tiebreak` can reuse a reader if no third command is set.

## Run

Both `run` and `decompose` accept a DOI with the `doi:` prefix or as a link, for example `doi:10.1234/example`
or `https://doi.org/10.1234/example`. A bare identifier is not parsed as a DOI. A link may lead to a page with
no accessible PDF. If fetching fails, pass a local PDF instead.

For a new paper, choose a fresh, writable folder with `--dir`. Examples are
`.venv/bin/paper-extract run ./paper.pdf --dir papers/first` and
`.venv/bin/paper-extract decompose ./paper.pdf --dir papers/second`. The second command can start agents.
`--dir` takes precedence over `--out`, which sets the parent for automatically named folders. The default parent
is `papers/` in an editable checkout or under `site-packages` for a wheel. `PAPER_EXTRACT_CORPUS` overrides
that default with the folder it names or its `papers/` subfolder if present.

An input folder containing `raw/paper.pdf` is reused in place by default.
Passing a different `--dir` selects that folder without copying the input files. To start elsewhere, pass the PDF itself.

```bash
# From the root of a fresh Git checkout
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt

# Environment & sandbox self-check
.venv/bin/paper-extract doctor [--json]

# Inputs include arXiv IDs and links, prefixed DOIs and DOI links, landing pages, PDF URLs, local PDFs and paper folders
.venv/bin/paper-extract run <input> [--dir paper_dir] [--out papers_dir] [--route auto|pdf|tex] [--json]
.venv/bin/paper-extract worklist <paper_dir> [--json]
.venv/bin/paper-extract decompose <input> [--dir paper_dir] [--out papers_dir] [--route auto|pdf|tex] [--max-rounds 3] [--agent auto|droid|claude|codex] [--agent-cmd CMD] [--model MODEL] [--sandbox auto|seatbelt|docker|none] [--no-auto-readers] [--audit] [--audit-focus figures,tables,claims] [--audit-agent NAME] [--audit-model MODEL]
.venv/bin/paper-extract read <paper_dir> [--status | --index | --slim | --part ID | --section QUERY | --figure ID | --table ID | --equation ID | --search PATTERN]
.venv/bin/paper-extract extract <paper_dir> [...] (--schema FILE | --cols "Label:Description") [--out-dir DIR] [--model MODEL] [--bundle slim|full] [--strict] [--json]

# The shell wrapper takes an arXiv ID, prefixed DOI, URL or local PDF and a positional parent folder
harness/run.sh <input> [papers_root]
PAPER_ROUTE=pdf harness/run.sh <input>   # force the PDF route on a paper that has TeX source
PAPER_ROUTE=tex harness/run.sh <input>   # strict TeX mode (fail instead of falling back to PDF route)

# Start here in a fresh checkout
.venv/bin/python harness/tests/run_all.py --fast

# With suitable saved conversions only
.venv/bin/python harness/tests/run_all.py                      # adds validation and rebuild sweeps
.venv/bin/python harness/tests/measure_extract.py              # check numbers in saved text without model calls
```

`--fast` includes unit, CLI, local PDF and mutation tests but omits both corpus sweeps. Some tests still need
specific papers with `raw/paper.pdf` and `work/manifest.json`. Check the summary for failures and skips. A run
with skips is partial.
The restore command named in a skip message is unavailable in this checkout.

The full suite needs at least one paper folder with `out/paper.md`. Use copies of your own passing conversions
with `raw/` and `work/` intact.

**Experimental diagnostics.** The planted-error scripts in `harness/tests/` (`plant_errors.py`, `compare_checks.py`
and `planted_table.py`) are under review. We are withholding the comparison numbers while we check the method.
Keep detailed results private because they can quote papers.

Compare completed checks of an unchanged copy and an edited copy under the same settings. Require a new finding
that identifies the specific value or passage you changed. An exit code alone, an interruption or an unrelated
failure cannot show that the check identified the edit.

### First runs and later checks of saved conversions

In six rounds on December 24–25, 2026, `harness/tests/first_run/sample_papers.py` drew 30 papers per round
from arXiv by seed. Each list was fixed before conversion. Each available paper had one plain `run` without
agent files. Use new papers for a new first-run measurement. The draw and the code both varied between rounds.

To inspect the saved counts without fetching or converting anything, run this from the checkout root.
Append each remaining list followed by its matching result for a combined row. `PASS_when_measured` counts
original passes. `PASS` counts passes in the saved verdicts.

```bash
d=harness/tests/first_run
.venv/bin/python "$d/measure.py" --show "$d/round1.json" "$d/round1_result.json"
```

For a new round, use the scripts in `harness/tests/first_run/`.
`sample_papers.py --seed N --out list.json --exclude earlier.json` excludes a previous list.
`measure.py list.json <papers_folder> --out result.json` needs the source files in each paper's `raw/` folder.
Use fresh folders without `agent/` and a new result file.
Existing result rows are skipped by default. Review diagnostics for private text before sharing results.

The source column records whether the draw listed LaTeX. A separate table counts attempts and passes by the route that ran.
A forced PDF counts as a direct PDF. A run that tried LaTeX and fell back to the PDF counts only under PDF after LaTeX.
A missing or contradictory route goes under Unknown. `measure.py --show` includes those four counts and their pass counts for each
round and for the full set. It reads the older `latex_not_used` marker when a record predates `fallback_from_tex`.

| Round (seed) | PASS after rechecking | With LaTeX source | Without | Words found, median |
|---|---:|---:|---:|---:|
| 1 | 1 of 29 | 0 of 20 | 1 of 9 | 99.875% |
| 2 | 2 of 30 | 1 of 20 | 1 of 10 | 99.95% |
| 3 | 7 of 28 | 3 of 20 | 4 of 8 | 100.00% |
| 4 | 2 of 28 | 0 of 20 | 2 of 8 | 99.91% |
| 5 | 2 of 29 | 1 of 20 | 1 of 9 | 99.97% |
| 6 | 3 of 28 | 1 of 20 | 2 of 8 | 99.845% |

Of 180 papers drawn, 120 had LaTeX source and 60 did not. arXiv returned HTTP 404 for eight without
LaTeX, leaving 172 attempts. Of those, 169 had a word score. One run in each of rounds 1 and 2 stopped early,
and another exceeded 30 minutes in round 4 (2402.11657). Rounds 4–6 had 90 draws, 85 attempts and 84 scores.
No run ended in `SCAN`, which would not count as `PASS`. The median excludes missing scores. It uses the middle
recorded value or the exact mean of the middle two. Word coverage says nothing about order or placement.

The original pass counts were 2, 5, 13, 3, 5 and 5. The result files use `verdict_when_measured` and
`words_found_when_measured` for original values where the checks changed a result. The pass column above
reflects the December 25–26, 2026 rechecks of saved conversions.

Seven of the 33 original passes had missing or misplaced text, formulas, labels or numbers, leaving 26.
On December 26, four papers failed for repeated lines and one for paragraph order, leaving 21.
Three papers with body text in the author block and one with text from the next column in a drawing's list
brought the rechecked total to **17 of 172**.

The root README describes a separate Linux run on December 28, 2026, before the Markdown memory limit.
It started from source without saved notes or repairs. **15 of 85** development papers passed and
69 failed validation. One conversion error had no word score. Mean word coverage was **99.66% across 84 scored papers**.

### Corpus layout (`harness/corpus.py`)

The 20-paper collection used for benchmarks, extraction and reading tests is private. Point
`PAPER_EXTRACT_CORPUS` at your own collection of converted paper folders. The tools use its `papers/` subfolder
if present, or the folder itself. With no setting, tests and reading tools look first in the checkout's nonempty
`papers/`, then for a sibling corpus. The default output for new papers does not follow that sibling lookup.

Under `--route auto` (default), if a stage of the LaTeX route fails, the pipeline
automatically falls back to the PDF route, writes `work/tex_fallback.json` with the stage's last error line, and
shows that line as a warning in `out/validation_report.md`. Read it: an error in our own code looks the same as a
missing package (two papers fell back this way from 2026-12-06 to 2026-12-22).

**Check `out/validation_report.md` after a run.** If fetching stops before a report is written, read the terminal error.
When a conversion stage stops the run, the report names it (`stage 2 PDF route stopped`), keeps the
last lines of the error in `work/stage_error.log`, and says what the user can do. A crash in a chart stage does not cost the text: the run
goes on, and the check that needs the stage fails. `validate.py` leaves a report too when it is started alone and breaks, or takes too long (`guard.py`): it may use 180 seconds
of computing time, 10 more for each page, and 1800 at most, or `PAPER_EXTRACT_CHECK_SECONDS`. When the LaTeX route completes validation with FAIL and finds less than 98% of the printed words, and the
paper has no agent files, the PDF's own text is converted too, and the better of the two results stays (`_pdf_is_better` in `cli.py`).

Under `--agent auto` (default), `paper-extract decompose` tries installed headless CLIs
(`droid`, `claude`, `codex`) in order, falling through automatically if a CLI fails authentication without writing to
`agent/`, and embeds exact validation diagnostics into round 2+ prompts. Passing `--audit` (or `--audit-focus figures,tables,claims`)
runs focused, independent reviewer passes in fresh contexts after PASS under the same SHA-256 protected-file guards
(with optional `--audit-agent` / `--audit-model` for cross-model auditing), re-validating automatically whenever a reviewer edits `agent/`
(for dense PDFs with >15 pages or >10 figures, pass one focus at a time via `--audit-focus figures` / `tables` / `claims`).
A pass is `clean` only when the reviewer changed nothing and ended with `AUDIT_OK`; without that line it is `unconfirmed`,
and one that stopped with an error after editing is `interrupted`. Neither counts as a finished audit.
Every `decompose` run records per-round, audit-pass, and total wall-clock, token, and cost telemetry to `work/decompose_telemetry.json`.
`paper-extract extract` (`harness/extract_table.py`) runs multi-paper structured schema extraction over verified `slim`/`full`
bundles with deterministic verbatim-quote verification and emits JSON, CSV, and an interactive self-contained HTML evidence matrix.
An extracted number counts as supported only when its quote (or the lines around it) prints the same number with the
same sign, unit scale and at least its precision (`numtrace.py`). Each quote is marked `paper_verbatim` (the paper's text
and tables, appendices included), `chart_measurement` (values measured in a figure; a row of `charts/*.csv` says how) or `agent_note` (written during
extraction, by comparing its lines with the files in `agent/`).
`--budget-usd` (default 2.0) holds for all workers together: before each call the most it can cost, at the highest price OpenRouter lists for the model, is set
aside, and a call that does not fit is not made. What cannot be excluded: a call that OpenRouter answers with an error may be charged without our seeing the amount.
A paper that stops, at the limit or with an error, stops no other. The finished rows are written after every paper, the missing ones are named in all three
files, the exit code is 1, and the same command with `--resume` asks only for them.
When a publisher URL hits HTTP 403/429 or a browser challenge, `fetch.py` may query OpenAlex, Crossref and the arXiv title API
for an open-access or arXiv mirror (with DNS-pinned public-IP connections to block DNS-rebinding SSRF).
TeX builds (`build_tex.py`), raster chart readers (`claude_reader.py`, `codex_reader.py`), and `decompose` / `--audit`
agent workers run inside an OS sandbox (`harness/sandbox.py`): macOS Seatbelt by default on Darwin. **On Linux there is none by default.** With docker and
the image of the repo-root `Dockerfile`, `PAPER_EXTRACT_SANDBOX=docker PAPER_EXTRACT_DOCKER_IMAGE=<image>` runs the TeX tools and Ghostscript in a
container without network that sees only the build folder and a temporary one. This was tried with all three engines and two papers. A tool that reaches its time limit takes its container with it. The image has no
`claude` or `codex`, so chart readers and agent workers cannot run in it. `pandoc` runs with `--sandbox`.

**The environment of an agent.** `decompose`, `--audit` and the chart readers do not pass on the shell's environment, because an agent reads a paper that anybody can
have written. An agent gets only (`agent_env()` in `sandbox.py`):
- what a program needs to start and to reach the network: `PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LANGUAGE`, `LC_*`, `TERM`, `TMPDIR`, `TZ`, the proxy variables
  (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, also in small letters) and those for certificates (`SSL_CERT_FILE`, `SSL_CERT_DIR`, `REQUESTS_CA_BUNDLE`,
  `CURL_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`);
- our own settings, `PAPER_EXTRACT_*`: put no secret into one;
- what the program that is started needs to sign in, and never another agent's: for `claude` `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
  `ANTHROPIC_PROFILE`, `ANTHROPIC_CONFIG_DIR`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CONFIG_DIR` and the switches `CLAUDE_CODE_USE_BEDROCK`, `_VERTEX`, `_FOUNDRY` and `_MANTLE`; for
  `codex` `CODEX_HOME`, `CODEX_API_KEY`, `CODEX_ACCESS_TOKEN` and `CODEX_CA_CERTIFICATE`; for `droid` `FACTORY_API_KEY`;
- with the Docker sandbox, `DOCKER_*` for the `docker` program itself. They do not enter the container.

`OPENROUTER_API_KEY` is not among them. **To pass on more names, list them in `PAPER_EXTRACT_AGENT_ENV`:** `PAPER_EXTRACT_AGENT_ENV="AWS_PROFILE,AWS_REGION"` for Claude on Bedrock, or
the key of an agent of your own. An agent that says it is not signed in, and was before, needs its variable here. The files in your home folder that an agent may read are the sandbox's
matter; without one it can read what you can.

**Paths in prompts** are relative to the folder where the agent starts: the paper's folder for `decompose` and `--audit`, `work/reading/<name>/` for a chart reader. A full path
often has the user's name in it, and a prompt goes to the agent's maker. Two full paths stay, because the relative one would not work: this README in the `decompose` prompt, which is outside the
paper's folder, and the folder and prompt file in the command line of `droid`, `codex` and your own `--agent-cmd` (`{paper_dir}`, `{prompt_file}`), which the program reads and not the
model. An agent can still tell its model by itself where it was started.

**What a paper prints is text.** It must not become HTML, a picture or a link in a file that somebody opens, so (`safetext.py`):
- text goes into our Markdown through one function (`esc()`, or `rich()` for text read from LaTeX), which puts a backslash before each character that would start something, whatever
  stands before it: `\<EOS>`, `[a\](b)`, `\&lt;`. Right behind a printed address it is `&lt;` instead, because an address takes a backslash into itself. Where nothing can start, nothing is changed: `i<I_j`, `[0, 1)`, `x_{i}^{*}`;
- the last step before every file writes the whole document again (`settle()`) and lets through only what we write: fences at the margin, code on one line, footnote marks, addresses in `<>`,
  and links whose address the paper has too, in the text or the links of its PDF, its LaTeX, or arXiv's facts about it (`work/links.json`). This holds for agent files as well: an agent
  can write `<EOS>`, and `paper.md` has `\<EOS>`. A new block needs no thought;
- characters that nobody sees are left out: controls of a terminal, and marks that turn the direction of the text around;
- pandoc judges the result (`judge.py`): `validate.py` lets it read `paper.md`, `paper.slim.md`, `source_comments.md` and the report as GitHub's Markdown, and anything in its syntax tree that
  works and that we did not write fails the run (`HTML or links from the paper`). Without pandoc the report says that this was not checked.

On macOS and Linux each of these reads has 120 seconds. The validator samples the combined resident memory of Pandoc and its
children about every 50 ms and stops the read at 1 GiB. Memory can exceed that threshold between samples. If Pandoc cannot
finish or the monitor fails, validation skips the remaining reads. The short `FAIL` report names the incomplete Markdown
check and the file, keeps earlier failures and word counts, and omits excerpts. A saved stop prevents a PDF retry even if
the validator exited with a different status. If a PDF comparison already started and LaTeX wins, the report and JSON
list the PDF findings separately from the findings in the retained files.

An address that the paper prints is still a link to itself in most readers of `paper.md`. In the report it is not.

A paper must not be able to start a program. Turning off LaTeX's shell escape is not enough for that, so `build_tex.py` also:
- converts EPS figures to PDF before LaTeX runs, by one fixed Ghostscript command on a copy with a fixed name in an empty folder;
- runs `xdvipdfmx` itself after XeLaTeX, with a configuration that has no command for figures and a `PATH` on which it finds no program. XeLaTeX
  would pass it the paper's file name through a shell, and it would start Ghostscript with the names of the figures, and once more to
  calculate PSTricks drawings. Those lose their lines, and their text can be in the wrong place; the report then warns;
- runs LuaLaTeX and biber only inside an OS sandbox, because both run code from the paper. Without a sandbox a paper that asks for LuaLaTeX
  is tried with XeLaTeX first and takes the PDF route if that fails, and one that needs biber uses the `.bbl` file it came with, or has no
  bibliography and a warning;
- switches off TeX's own scripts for missing fonts and formats (`mktexpk`, `mktextfm`, `mktexmf`, `mktexfmt` ...). They read font files from the
  paper's folder, and one of them can start Ghostscript without `-dSAFER`. A font that exists only as a bitmap, such as `bbm`, borrows
  the shapes of `cmr10` in our build; its widths, and so the pages, stay as they are;
- loads TeX formats only from TeX's own folders, and gives every engine a temporary folder for its caches;
- removes links that leave `build/` after every tool, also in folders without read permission, and reads no file there through such a link or
  with a second name (a hard link);
- refuses figure files with quotes or control characters in their names, and names them in the report.

Later stages have two rules of their own: they open a figure file only when it is inside the paper's folder (`figsource.py`), also when a link or the
manifest says otherwise; and Tesseract gets only images that we decoded and wrote (`meaning.py`), because it reads a file that is no image as a
list of image paths.

Two limits:
- **The EPS files themselves still go through Ghostscript,** and versions before 10.08.0 have flaws that a crafted file can use to run commands.
  `paper-extract doctor` warns about them.
- **Biber can still start programs inside the OS sandbox,** because it evaluates text of the paper as Perl. The sandbox limits what such a program can
  read and write; it does not stop it from starting. TeX's own file limits (`openin_any`, `openout_any`) do not apply to biber: only the
  sandbox confines it.

The build can also fail the run or warn:
- **A figure that is missing from the built PDF fails the run** (`figures missing from the build`), and the report names it: an EPS figure that could not be
  converted or was not placed, one placed with a PostScript command such as `\epsfbox`, or a drawing in PostScript code (`\special{" ...}`,
  `\special{ps: ...}`), when the engine leaves it out. Drawings in other old formats, such as the `tpic` commands of `epic` and `eepic`, are not noticed.
- **All EPS figures of a paper together get 300 seconds,** and one figure 60. What is left after that counts as missing.
- **The page of a label is given only when it is proven** (`labelpages.py`). The build marks in its own PDF, with marks that draw nothing, where each label is, where the paragraph after it starts and which float it is
  in. The object's own text (its caption, the first line of the item, theorem or paragraph, the row of the formula or table, the line with the label) and the text
  printed right before the label must each occur equally often in the whole of both PDFs, and in `raw/paper.pdf` only on the label's page. There the text has to go on the same, sign by sign, in font, size and height, until a page or column ends, and a heading right
  before the label has to be right before it there. Each line and drawing of a formula has to look the same. In a float, the line at the label and the picture beside it have to be on the page too, not only the caption. So a formula or a table
  row that is printed alike on two pages has no page, nor has a figure whose whole caption another figure has too, and neither has a formula whose number is alone on its line when that number is printed elsewhere. Texts that differ
  in numbers alone (of objects, lines or citations) must be the same in both PDFs, because one theorem more in the published PDF makes our Theorem 3 its Theorem 4. The label of a
  long table needs the caption on its page as well; **the object counts, not the place of the label, and not its name.** All that a reference to the label can lead to has to be on the page: the object that owns its number, the one that `hyperref` links it to (what was numbered
  last, which can be a figure far above), and a float right beside it. A label in running text, or in a formula without a number of its own, has the number of its section, so the heading has to be on the page; at the end of a theorem, an item or a footnote it is all of that, from its start on. Two kinds of names help: `text:` and `line:`
  mark a place in the text, when the paper refers to the label with nothing but `\pageref`, and a name such as `fig:` tells that a label right beside a float is that float's. A name that fits none of these objects (`thm:` in a proof, `eq:` behind a formula) takes the page away. After the last formula of a `subequations` group, or an object numbered in the middle of a
  paragraph, nobody knows where it began, so there is no page. An object without text, such as a figure without a caption,
  needs two PDFs that look the same, drawn at 150 dpi, up to the page after it. When pages look the same, the object must also be the only one that looks like it: two equal ones could have changed pages. Otherwise the label has no page, and the report warns and names every such label with its reason (`labels_without_page` in the
  manifest). So do the reader views: the line under a figure in `paper.md`, `index.json` (`label_pages`, `labels_without_page`) and `paper-extract read` with `--index`, `--figure`, `--table` and `--equation`. "Page not labelled in the source" means that the figure has no label. How many there are depends on the computer's TeX, which can set lines a little differently.
- **A tool that reaches the time limit** (120 seconds for each pass) ends in a log with `[TIMEOUT after 120s]`. In the last pass that stops the build; an earlier
  pass that is stopped does not, when the later ones finish.
- **A `build/` from another version of `build_tex.py` is made again** by `build_tex.py`; `prepare_tex.py` alone stops and says so.
- **A missing package, class or BibTeX style** appears in the report with a command to look up its package.
  LaTeX stops at the first missing package, so another can follow after it is installed. The paper is built again on the next run.
- **A missing font metric** can stop a build even when TeX has a possible source for the font. The build keeps font makers off.
  For a plain font name it asks `kpsewhich` about likely source files under the same restrictions as the build. A matching
  name gives a lead. Only a successful lookup with no match prompts a package search. If the lookup fails, the report says so.
- **A biber that is installed but does not start** is reported as that, by the build and by `doctor`.

**Paper folders.** A paper's folder is named after its arXiv id, DOI or file name. When that folder already holds a
different paper (two files both called `paper.pdf`), the second one gets `<name>-<8 hex digits>`; `fetch.py` refuses
to write a different paper into a folder given with `--dir`.

Every stage is idempotent: fetch and build skip work that is already done (`build_tex.py --force` rebuilds).
`fetch.py` records a paper without TeX source in `raw/no_tex_source`, and `run.sh` then takes the PDF route.
The run exits non-zero when the validator fails; the first lines it prints include the report's verdict and
the `failures: [...]` list.

## Workflow for a new paper

1. Run `run.sh` once. It fetches, compiles, parses, and assembles a first `out/paper.md`. Any missing
   agent files are listed (`missing agent files: [...]`, and as a warning under the report's verdict).
   Missing figure transcriptions show a placeholder note in the paper, and missing equation files fall back
   to the automatic Unicode rendering. Missing notes produce a warning. Check the verdict separately.
   A saved note with a broken reference can fail the run even when all the PDF text is accounted for.
2. An agent writes the files in `papers/<id>/agent/` (below; create the directories), using as evidence:
   - TeX route: `work/manifest.json`, `work/charts/<stem>.json` (one per vector figure file, named after the
     file in `raw/src`; the manifest's `source_file`/`sources` say which figure it belongs to),
     `out/figures/*.png` and `build/<main>.pdf` (named after the main `.tex`, e.g.
     `build/study.pdf`). A figure drawn in LaTeX (TikZ, pgfplots) has no figure file:
     `chart_points.py --paper` finds it on its page of `raw/paper.pdf` from its "Figure N:" caption line (the
     drawings and figure-size text above it, in the caption's column, up to the first body-text line), copies
     that area to `work/figsrc/<id>.pdf` (vector) and writes `work/charts/<id>.json`, with `crop_of` giving the
     page and box. `out/figures/<id>.png` is a render of the crop. A figure stored as a PNG/JPEG is measured by
     `raster_chart.py` when its axes can be read: `work/charts/<id>_raster.json` and the overlay `<id>_raster.png`,
     and optionally read by a model (stage 4c) in `work/charts/<id>_reading.json`.
   - For both routes, **check `out/charts/<figure id>.csv`** or use `paper-extract read <paper> --figure <id>`.
     `how_obtained` distinguishes published measurements from model readings. Some detected marks are omitted. The files
     in `work/charts/` are what the stages work with: use them for the printed labels (`text_blocks`), the overlays and the
     `clipped_vertices`;
   - PDF route: `raw/paper.pdf`, `work/figures_hires/figN.png` (each figure at 300 dpi; `out/figures` is
     150 dpi), `work/figsrc/figN.pdf` and `work/charts/figN.json` (vector figures only),
     `work/charts/figN_raster.json` and `figN_raster.png` (raster charts whose axes could be read),
     `work/charts/figN_reading.json` (a model's reading of those charts, stage 4c), `out/equations/eqN.png`
     and the `glyphs` of each display in `out/equations.json`, and `work/glyphs/` when the paper has unknown
     glyphs. There is no `build/`.
   Put scratch files (page renders, measuring scripts) in `papers/<id>/scratch/`; the harness never reads it.
3. Run `run.sh` again and read `out/validation_report.md`. Fix anything that is not a known
   formatting difference, then repeat.

## Stages

| # | Script | Reads | Writes |
|---|---|---|---|
| 1 | `fetch.py <spec> <paper_dir>` | arXiv ID or URL, `doi:` identifier, DOI link, PDF or landing page URL, or local PDF | `raw/` |
| 1b | `build_tex.py <paper_dir>` | `raw/src` (auto-detects `pdflatex`/`xelatex`/`lualatex` and `bibtex`/`biber`) | `build/` (.aux, .bbl, .pdf) |
| 1c | `ocr_pdf.py <paper_dir>` | `raw/paper.pdf` (PDF route; no-op on born-digital PDFs; Tesseract OCR pre-pass on scans) | searchable `work/ocr.pdf`, `work/ocr_prepass.json` (`raw/paper.pdf` untouched) |
| 2 | `prepare_tex.py <paper_dir>` (`units.py` writes out siunitx, `acronyms.py` acronyms) | `raw/src`, `build/` | `work/body.tex`, `work/manifest.json` |
| 3 | `latex_tables.py <paper_dir>` | manifest, `agent/table_overrides.json` | `out/tables/` (rebuilt from scratch) |
| 4 | `chart_points.py --paper <paper_dir>` (or `<fig.pdf> --out f.json`) | vector figure PDFs listed in the manifest | `work/charts/`: axis fit, markers, paths, text blocks (`text` as stored; `text_marked` with scripts marked, `10^{−8}` for a stored "108" and a drawn minus), `panels` (one plot area each, `plot_areas.py`) |
| 4b | `raster_chart.py --paper <paper_dir>` (or `<paper_dir> <fig id> [--color '#rrggbb']`) | raster figures (PNG/JPEG sources, or the image on the PDF page) | `work/charts/<id>_raster.json` + overlay `<id>_raster.png`, only for figures whose axes it read |
| 4c | `crop_read.py --paper <paper_dir>` (or `<paper_dir> <name>`; `--compare` from saved answers) | each `work/charts/<name>_raster.json` and its image | `work/reading/<name>/` (figure and panel crops, prompts, answers), `work/charts/<name>_reading.json` |
| 5 | `assemble.py <paper_dir>` | `work/`, `agent/`, `out/tables` | `out/paper.md`, `paper.slim.md`, `parts/`, `index.json` + sidecars |
| 5b | `chart_values.py <paper_dir>` (both routes, last step before the checks) | `work/charts/`, `work/reading/`, `work/manifest.json` | `out/charts/<figure id>.csv` and `.json` (rebuilt from scratch), their names in `index.json`, and the link under each figure in `paper.md`, `paper.slim.md` and `parts/` |
| 6 | `validate.py <paper_dir>` (calls `meaning.py`, `tablecheck.py`, `agentnums.py`, `noterefs.py` and, on scans, `scan.py`) | `raw/paper.pdf` (via PyMuPDF), `raw/src`, `work/`, `out/`, `agent/` | `out/validation_report.md`, `work/overlays/`, `work/agent_numbers.json` |

`assemble.py`, `assemble_pdf.py` and `validate.py` delete `out/validation_report.md` when they start, so a run that
crashes leaves no report rather than the last run's verdict.

PDF route: `fetch.py` → `assemble_pdf.py <paper_dir>` (replaces stages 1b–3 and 5; calls `glyphs.py` to repair
the text layer into `work/text.pdf`; writes `work/manifest.json`, `work/figsrc/` and the same `out/` files, plus
`out/equations/eqN.png` crops) → `chart_points.py --paper` → `raster_chart.py --paper` → `crop_read.py --paper` → `chart_values.py` → `validate.py`. `pdftext.py` holds the footnote-mark
detection both routes share.

`texmath.py` is a shared module (`tex_to_text`, `cell_to_text`, `find_group`, `find_main`) for converting
LaTeX into Unicode. `meaning.py` holds the meaning checks (below), `tablecheck.py` the table row check,
`agentnums.py` the trace of every number an agent wrote, `noterefs.py` the destinations in saved notes,
`numtrace.py` the number reading shared with `extract`,
and `scan.py` what is special about scans. `qa/` holds the agent reading test.

For eligible saved conversions, section 7b of `harness/tests/run_all.py` copies each paper folder, reruns the
assembly stages and compares `out/paper.md` line by line with the saved text. A difference fails the test.
The rebuild also needs `build/` for a paper with `raw/src/` or `work/docling/` for a PDF-only paper.
`out/figures/` and `out/tables/` are cleared and rebuilt on every run.

## What the automated stages handle

Tested on five papers with different authoring styles, then on five
more TeX papers (revtex, A&A, econ and ML styles):

**The published PDF decides.** Papers that nobody here had seen showed that LaTeX has too many classes and packages for one rule each. Where a
rule is not certain, `prepare_tex.py` now looks at what the page prints: the title block, notes at the foot of page 1, the numbers of sections,
theorems and equations, the brackets of `\cite`, whether three numbers in a row are a range, keywords and their label, and the argument of a
command that it does not know. Nothing that the page does not print is added this way.

- **LaTeX with errors, and classes that are not installed:** the build goes on after an error, as arXiv's does, when it still makes 70% of the
  pages. A missing class or package gets a stand-in (`STAND_IN` in `build_tex.py`), so that numbers, labels and citations come out. The report
  names the error and what to install.
- **Finding the main file:** `00README` toplevel entry, else the `.tex` file with `\documentclass` and `\begin{document}`.
- **Bibliography:** runs bibtex when the `.bib` files ship; otherwise uses the shipped `.bbl` with the most
  `\bibitem`s. Numeric or author-year citations follow the natbib options; `\citep/t/author/year/alp` with notes.
  Also `\harvarditem` lists (econ.bst), alpha labels with braces (`RWC{$^{+}$}19` → RWC+19), backref page
  lists, and journal-abbreviation macros (`\apj`). A paper that cites but yields no reference entries fails.
- **Front matter** includes the printed title, `\date`, revtex `\author`/`\affiliation` pairs, A&A `\institute`,
  `\abstract{…}{…}` with run-in labels and `\keywords`. For a title page typed directly before an abstract,
  the automatic header can take the first centered group as the heading when it matches the title read
  from the PDF. Report lines above it stay above it. A separate subtitle, names and affiliations stay in
  source order before the abstract. A printing ligature such as `ﬁ` and its letters `fi` compare equal.
  For a matched centered title, both views and the section index use the separate letters for search.
  The title block in `work/manifest.json` keeps the spelling read from the PDF.
  `\tableofcontents`, `\listoffigures` and `\listoftables` print their entries from the `.toc`/`.lof`/`.lot`.
- **Numbers as printed:** sections (revtex I, II, A from the `.aux`), equations (`\numberwithin`, per-appendix
  A1 or A.1, `\tag` names, otherwise the `.aux` number), list labels set by `\renewcommand{\labelenumi}` or
  `\item[x]`, and object ids/numbers such as S2, 2a, B.1, IV in `index.json`.
- **Source layout:** recursive `\input`/`\include`; macros from `\newcommand`/`\renewcommand`/
  `\providecommand` (with optional-argument defaults), `\def`, `\DeclareMathOperator`, new non-`@` macros
  in shipped `.sty` files; zero-argument `\newenvironment` wrappers, including amsthm's
  `\renewcommand{\proofname}{…}\proof … \endproof` form. CVPR/ICCV `\onedot` (the period of `\eg`, `\vs`,
  `\etal`) becomes a period unless one follows. Title-block `\thanks` and `\footnotemark[N]` print the
  symbols LaTeX uses (∗ † ‡ § ¶ ‖), `\textsuperscript{1}` prints ¹, and `\href` prints its text.
- **Floats:** numbered and unnumbered figures and tables, several images or tabulars per float, multirow
  and multicolumn cells, nested tabulars, footnotes in cells, pgfplots coordinates typed in the TeX,
  and figures drawn in TeX (cropped from the PDF page, see above). Subfigure environments give one
  figure per subfigure with its own caption and number (2a); `\caption[short]{long}` prints the long form;
  notes and source lines printed in a float besides its caption are kept, as is a caption's `\footnotemark`
  whose `\footnotetext` follows the float. `\includegraphics[page=N, trim=…, clip]` uses that page of the PDF,
  trimmed (cut out to `work/pages/`), and a tabular typed inside a figure float counts as the figure's printed
  text.
- **Typed pgfplots coordinates.** The generated `out/figures/figN.json` keeps the pairs in source order in
  `series[].points`. An agent's `data/figN.json` replaces only that file. In that case check the LaTeX for the full lists.
  A table follows the transcription unless it already contains each visible row with the same strings.
  The table uses one set of axis labels and shows only the first y for each x in each series. Multiple axes or
  repeated x values within a series trigger a warning in the table, its slim pointer and the validation report.
  Check the printed panel for each series. The generated JSON puts `table_status` (`unverified`) and `table_warning`
  before the axes. The reader also flags older tables when their typed JSON is available. Reading leaves the
  files unchanged. Measurements in `out/charts/` have their own warnings.
- **Tables:** `\multicolumn` in a header is repeated across its columns; in a data row the value stays in
  its first column, and a "Merged cells" note under the table (and `spans` in the table JSON) says which
  columns it covers. `\specialrule` is a rule; `\boldmath` makes the rest of the cell bold. The first rule
  between rows ends the header (none when rules sit only above and below the rows); all-blank strut rows are
  dropped; `\tabularnewline` is a row break, and an optional `[0.5ex]` after a row break is spacing, not text.
  A `longtable` prints its head and its "continued" line again on every page. They are published once; the manifest
  holds their words (`printed_again`), and the validator leaves out the later copies, counts their words in the report and
  keeps the first.
- **Math:** equation, align, multline, gather, eqnarray, flalign and `\[ \]`, with one number per row and `\tag`;
  mhchem `\ce{}` as printed (H₂O, OH⁺, H₂⁺ for `\ce{H2+}`);
  theorem and proof environments. A macro redefined in the document body has its new meaning from there to the end of its
  group. `{\cal S}` is 𝒮, like `\mathcal{S}`. An arrow with text above it, `\xrightarrow{b}`, is `→^b`. `\underbrace{A}_{B}` is written `(A) [braced below: B]` (`above` for
  `\overbrace`). `\cancel{X}` is `cancel(X)`, `\stackrel{a}{b}` is `b^{a}`, `\mathfrak{R}` is ℜ, `\substack` rows
  are separated by "; ", and `\log\frac{a}{b}` is `log(a/b)`. A command `texmath.py` does not know is written as
  its name followed by a space (never glued to the next token) and listed in `texmath.UNKNOWN_COMMANDS`; the validator
  then fails the run, because the PDF does not print that name ("LaTeX left in the text", below). `\mathord` and the
  other spacing classes print their argument, `\binom{n}{k}` is `C(n, k)`, and settings such as `\baselineskip=11pt`
  are dropped. A fraction after an operator name or its scripts is its whole argument: `\log_2\!\frac{a}{b}` is
  `log_2(a/b)`.
- **Vector charts** (`chart_points.py`): tick labels and grid lines (linear or log axis fit, residual reported),
  circle/square/diamond markers, curve paths and dashed polylines, and every text block. `segments` lists
  solid straight lines that are not axis, tick or grid lines: diagonal ones anywhere, and exactly vertical or
  horizontal ones outside every plot area unless they belong to a closed outline (a box). In the attention
  maps these vertical lines are a word attending to itself. `filled_boxes` lists filled rectangles. Each
  carries its colour, effective opacity (fill/stroke alpha times any soft mask) and the nearest word at
  each end, with that word's position in its row (so repeated words such as "the" stay distinct). This is
  how the attention maps in 1706.03762 (Figures 3–5) are published as data: one row per line, with weight =
  opacity.
- **Chart panels** (`panels` in the same JSON, made by `plot_areas.py`). One rule: a value is given only when the drawing explains it.
  1. *Plot areas* come first: a clip rectangle, a drawn frame, or an axis line on the left that meets one at the bottom, with numbers at its edge. Every plot
     has its own numbers: a row that belongs to the plot beside it is not used. A plot without numbers takes the scale printed at the end of its row or
     column only when its own tick marks stand at the same places; `scale_from` and a note at every value say whose it is.
  2. *The scale* is fitted to the tick marks at the numbers, straight or logarithmic, and must meet every one of them within 0.3 points. Labels printed as
     powers (`10^{6}`, `3 × 10^{6}`, also with a drawn minus) make the axis `log10`; powers around a 0 are `symlog`, whose threshold follows from the
     places of the numbers. Numbers that stand beside their mark (slanted ones, or ones over a grid line) are used only when there is one mark for each: after a
     shift the marks of a finer step fit as well. A factor at the end of the axis (`1e6`, `×10^3`, `×1,000`, `(thousands)`) is applied; one inside the axis label
     stays there, and the values are in the units printed. Labels that fit no scale (a break, a misprint), an offset such as `+1.2e3` or `×10^1+10^6`, and a factor that could
     belong to two axes give no scale, and `why` says so. Endings that can be a unit as well (`77K`, `30m`) give a note.
  3. *Every drawn object* is a frame, a grid line, a tick, a legend, an error bar, a bar, a mark, a line or a band. What is none of them is counted in
     `not_measured`: a heat map, a line stored as its outline, an area with steps, an image, a letter drawn as a shape, points printed as characters of a font,
     arrows, stems, brackets, the boxes of a box plot, and so on. Pieces of one path with gaps between them are a line with missing points.
  4. *Names*: a series gets one only when exactly one entry of a legend has its whole look (colour, dashes, width, opacity, mark with its outline and size). The label is the
     text as it was written in one go, so that a text printed over it does not mix with it. The same holds for axis labels and titles: one that lost a part (a
     letter with an accent of its own, a symbol drawn as a shape), a caption, or one of several texts in a row is left out.
     When series stay without a name, `names_unread` says whether a legend was found (`remarks` in `out/charts/`).

  In the JSON: `markers` (with `lo` and `hi` when they have an error bar), `lines` (every vertex; `error_bars` with `at`, the number of the vertex), `bars`
  (`value`, `baseline_value`, `category_word`, `at` on an axis with numbers: the middle of the group when bars stand side by side, `level` when they lie), `bands`, `reference_lines`, `point_cloud` (dots under
  2 pt), and what is no data: `legend_symbols`, `axis_frames`, `arrowheads`. An error bar is an upright or level stroke of its own through a point, and most points of its series
  have one (`lo` and `hi`, `across`; a line has `error_bars` and `level_bars`). A stroke through a point that stays open is named in the note of that point; the stem of a mark, a line to a fit and the mark `|` are none. A line that is cut at the edge of the plot lists those vertices as `clipped_vertices`: the axis limit, not data. A plot with two y axes is given as two measurements (`right` holds the second), see `y_axis` below. `reads` names what this version looks for: `chart_values.py` says of a work file of an older version, published again
  without `chart_points.py`, that a second y axis was not looked for, or that a line may stand on the wrong one of two. `stale` is the reason why the last run could not measure the figure (its file or its image is gone,
  its caption was not found, or the measurement stopped): the numbers of the earlier run stay in the work file, and are not published. What stays doubtful has a `note`: only two numbers on an axis, no tick marks at the numbers, numbers printed sideways beside many tick marks, a line exactly under another, a single straight stroke, a mark that may belong to a legend, a place beyond a label such as
  `>32` that the scale does not explain, a bar or an error bar that ends at the edge. A panel whose data is an embedded image says `image_only`.
  Not read: pies, boxes of box plots (median, quartiles and whiskers), violins, contour maps (their lines are given as lines), surfaces, curves with fewer than four nodes, and figures
  whose text is drawn as shapes. Bars get a slanted label as category only when one end of every word stands at its tick mark; with a label under some of the bars only they get none. For figures with drawn text the scales in
  `work/charts/` are read with OCR. They are published, each value with a note, only where three or more numbers stand at tick marks of their own on both axes, nothing at the end of an axis can be a factor such as 1e6,
  and the scale is not that of the plot beside it; what stands in a frame in such a plot, curves stored as outlines and single marks are left out.
- **How right the values are** is measured with charts whose data is known: `tests/random_charts.py` draws hundreds of random charts with matplotlib, pgfplots, gnuplot
  and R (`draw_charts.py`, `draw_charts_other.py`; the tool itself needs none of them) and compares every row of the CSV with the data. It counts three times: `compare()` row by row, `occurrences.py` observation by observation, and `observations.py` once more after faults that a
  review found in the second count: every drawn observation and every published row ends in one class there. The older two stay so that earlier results can be compared; none of the three proves anything about
  charts of papers. Run it after a change to
  `plot_areas.py`, `chart_points.py`, `raster_chart.py` or `chart_values.py`, with seeds that were never used:

  ```bash
  .venv/bin/python harness/tests/random_charts.py --plotter <a Python with matplotlib> --first 50000 --count 400 --other 100     # drawings
  .venv/bin/python harness/tests/random_charts.py --plotter <a Python with matplotlib> --first 50000 --count 150 --other 0 --form png     # images
  .venv/bin/python harness/tests/random_charts.py --plotter <... seaborn and reportlab too> --first 50000 --count 0 --other 0 --wide 520     # 26 families of an independent trial
  ```

  The saved trials in `harness/tests/results/` are `random_charts_2026-12-25.md`, `random_charts_2026-12-26.md`,
  `random_charts_2026-12-26b.md`, `random_charts_2026-12-26c.md` and `random_charts_2026-12-26d.md`.
  `harness/tests/chart_panels/check.py` checks one saved figure without any of these plotting programs.
- **Header:** built from the metadata (including the licence), the author block as printed, title-block
  footnotes and the venue lines at the foot of page 1 when `agent/header.md` is absent. The page 1
  notes come only from that page. After the references, the reader looks on the final two pages for
  printed lines that match complete `\address`, `\curraddr`, `\email` or `\urladdr` fields. It gives
  those later addresses with their PDF page numbers after the references in both views.

- **Raster charts** (`raster_chart.py`): a chart stored as an image is measured in its own pixels. Tick labels
  are read with Tesseract (numbers sharing a right edge or a centre line, with a round common step, kept only if
  they lie on one line value = a·pixel + b within 1% of the range; ticks the first pass missed are read again
  where that line predicts them and kept only if they read exactly the predicted value). Each y axis makes a
  panel, with the x axis under it, an x axis shared by a stack of panels, or none (categories: bar names are
  read under the plot). Per saturated colour: `bars` (top value, category), `markers` (compact cores left after
  erosion; one with a word beside it is a `legend_swatches` entry; many small evenly spaced cores are
  `dotted_line_dots`), `curves` and reference lines. `curves` are continuous tracks: the colour's pixels left once
  markers, reference lines and words OCR reads are removed, sampled column by column, with the runs in each column
  linked to the track they continue (gaps of dashes and crossings allowed) and fragments shorter than a tenth of the
  sampled columns dropped (`curve_fragments_dropped`). Taking one middle per column instead mixed a dotted line with
  the labels printed beside it (2611.32084 Figure 7, errors up to 72%). Every value is a
  measurement with the image's precision (`units_per_pixel` per axis), not data the paper states: say so in
  the transcription, and check the overlay (plot boxes blue, markers and bars green) before using a value.
  Checked on 2611.32326 Figure 5 (30 points against Table 5 and its group means: max error 0.25, mean 0.08, on
  a 0.38-unit pixel) and Figure 7 (20 bars against the values printed on them: within their rounding, max
  0.31 for integers, 0.07 for one decimal), and 2611.32084 Figure 7 (a JPEG). Black and grey inks are measured too, one series per lightness band (marked `"neutral"`),
  without printed words, the anti-aliased edges of other inks, short strokes (hatching, frames) and flat ones
  (dashed gridlines): on 2611.31536 Figure 3b the measurements of a gray line agree with
  the model reading (now `confirmed`). Several crossing lines of one
  grey are one ink, so a track could switch lines at a crossing (2611.32326 Figure 5, panel 6). Tracks of one ink are now cut where they meet (`crossings_x`):
  the crossing columns get no value, and `crop_read.py` assigns the pieces to series by value, so that point
  has no pixel value instead of a wrong one. Tick labels: a second OCR pass at 4x, a leading "+", and axes found
  from a drawn spine's tick marks when OCR misses the labels (2611.31536 Figure 3c); unlabelled plots in a grid take the
  axes of the panels they line up with (`axes_shared_with`). Panel letters are read glyph by glyph; a lettered
  part with no measured panel is listed in `unread_regions` and still gets a reading packet. The drawn axes (`axis_frames`) and the line samples and symbols of a legend
  (`legend_lines`, `legend_swatches`) are no data; a legend needs a second row whose text and symbol line up. What only may be one of these is listed under `unsure` or has a
  `note`.

  Pixel measurements use linear axes. The bar detector looks for solid upright rectangles touching the baseline.
  It can find the segment of a stack that touches the baseline, but it cannot measure the full stack, horizontal
  bars, logarithmic scales or pie slices. A `from pixels` bar row requires a match between the measured endpoint
  and a number read as printed for that bar, within 1.2% of the span of the y-axis tick labels. OCR looks above
  the bar. Alternatively, a reader can mark an entire matching series as printed. The CSV gives the
  estimate in `y` and the printed number in `note`. Check both against the image.

  Images too large for Tesseract are read at a smaller scale (at most 8000 px a side, 40 Mpx). An x-label
  row that runs under two side-by-side panels is split where another panel's y axis stands between two of its
  labels and no spine runs across the gap; where every label has one tick mark on the panel's spine, the axis is
  fitted on the tick marks rather than on the labels' ink (2611.33634 Figure S2: a 4% scale error removed).
- **Chart readings** (`crop_read.py`, stage 4c): pixel measurement is precise where it finds the right feature,
  but it loses lines hidden under others or crossing lines of one ink, and cannot say which legend entry a track is. A
  multimodal model given a crop and the caption reads every series, with estimates (median error
  0.03–0.6% of the value on four raster figures with printed ground truth). Neither is trusted alone. For each
  chart with a `_raster.json`, the stage writes `work/reading/<name>/`: `figure.png` (long side at least
  2000 px), `panelK.png` per panel when there are several, or when the one panel covers less than half the
  image (tick labels and title included), and `panelK.prompt.txt`, which names the images without a folder (start the reader there) and asks for one JSON object of series and
  points. The prompt fixes how series are split: a curve with a few marked points (ROC operating points) is the
  curve plus a `"<name> marker"` series; a histogram or stacked bars gives one series per colour with a point at
  every bin centre, 0 where it has no bar, and each segment's own height; a shaded band is two series only when
  the legend or caption names it; a categorical point is `[category, value]` also when the categories run down
  the side (forest plots, horizontal bars: compared on the value axis, with no pixel check); a heatmap gives one
  series per row and its `colour_bar` ticks. Each entry of `unread_regions` gets `region_<letter>.png` and
  `region_<letter>.prompt.txt` (the prompt names the panel); its points can reach `runs agree` at most. On
  2611.32084 Figure S4(b) (a heatmap no panel was found in) both readers matched the 168 cells measured from the
  colour bar (Opus within 0.2 pp, Codex exactly). With `PAPER_EXTRACT_READER` set, each
  prompt runs twice (answers cached by prompt and command, not by where the paper directory is, so a copied
  paper keeps them; `--runs N`, `--force`; even runs use
  `PAPER_EXTRACT_READER_2` when set); otherwise give each prompt to a subagent, save its answer as
  `panelK.runN.txt` and run `crop_read.py --compare <paper_dir>`. A run that gave an axis in raw units where
  the tick labels are scaled (for example 256000 for 0.256) is divided by that power of ten and listed under `"rescaled"`.
  An answer saved for an older prompt is still
  compared but listed under `problems` ("answer to an older prompt"): rerun the reader. The comparison
  matches the runs' series by name (else by values, else by shared words or a unique name contained in the other), fills a run's value at an x it skipped from the line it drew
  through its neighbours, and pairs each series with the measured track it follows (one series per track; a
  second only if it lies on it just as closely). Each point in `<name>_reading.json` is `confirmed` (runs and
  pixels agree within 0.5% of the y span and 2 pixels), `runs agree` (no pixel value there), `one run` (only one
  run gave the point, usually because the runs split the series differently, and the pixels do not disagree) or
  `check` (runs or pixels disagree; with the reasons). Only `confirmed` and `runs agree` count as agreement
  for the validator. Nothing is copied into `paper.md`; the values are in `out/charts/<figure id>.csv`. Use them in the transcription or a data JSON, say they
  were read off the image, and look at every `check` point. Two runs of one model share its mistakes: on
  2611.32326 Figure 5 both runs put an overlapping grey line 0.5 units off (1.25% of the span), and two Sonnet
  runs agreed on two 2611.32084 Figure 6 values 1.3% and 2.9% off. Opus paired with Sonnet left no value more than
  1% off the printed truth unflagged in two trials. On the same 197 values Codex alone was at
  most 0.50% off (Sonnet up to 3.05%; Opus 4 and 13 values over 1% in its two runs), and Opus+Codex and Sonnet+Codex left
  none more than 1% off unflagged. The `"readers"` list in the reading names
  the commands used.

**Check the chart against the page.** In vector drawings, the tool can fit some logarithmic axes and measure
horizontal bars and aligned stacks when it can identify the rectangles and fit the value axis. A bar row gives
the endpoint in `x` for a horizontal bar or `y` for an upright bar. For a stacked bar, the endpoint alone
does not give the segment size. Check `baseline` and never assume a missing baseline is zero. Check the
legend, both scales, `y_axis`, `note` and `panel_left_out` in `out/charts/`.

For pie slices, unreadable axes or missing values, inspect the PDF or `work/figsrc/figN.pdf` when available.
An `image_only` panel can have fitted scales without measured points. A model reading can lack a pixel check.
If you measure by hand, say how in the transcription and label estimates as such. Leave uncertain values out.

The PDF route does not preserve inline math layout. Scripts and fractions follow the PDF's text-layer order
as described below. It can also put parts of a fraction in the wrong place, take an exponent for a footnote mark, and leave a caption split.

## PDF route (no TeX source)

The PDF's text layer is the backbone: every word in `paper.md` is a word the PDF prints, so accounting is
exact. PyMuPDF's layout model (`pymupdf4llm`) only supplies reading order and box classes (heading, text,
caption, table, picture, formula, page header/footer), and engines only *propose*:

The layout model sometimes reads two columns line by line across the page, or puts a paragraph under the heading of the other column. `columns.py` orders the boxes of a page column by column, and takes that order only when the
order in which the PDF itself stores its text agrees with it much better than with the model's.

- **Scans with an older text:** pages that show a picture and carry invisible text under it are read again with Tesseract by a plain run, and so
  are pages whose fonts have no characters. The verdict is then SCAN.
- **Known outlines** (`known_glyphs.json`): symbols of common mathematics fonts are recognised by the exact shape of their outline, without a
  copy of the font on the computer. The file holds hashes of outlines and the characters they draw, no font data.
- **Repaired text layer** (`glyphs.py`): some producers (Microsoft Word with Cambria Math, matplotlib's
  DejaVu fonts embedded as Type0) leave glyphs out of a font's character map, and extraction then returns
  the raw glyph code: stray `$`, `4`, `#` or wrong letters where the page shows a subscript `s`, `k` or a
  big bracket. The harness measures which glyphs have no usable character, then identifies each one:
  - by an exact outline match against a full copy of the font installed locally (system fonts, matplotlib's
    fonts, Microsoft Office's `DFonts` on a Mac, `C:/Windows/Fonts`, or directories in
    `PAPER_EXTRACT_FONT_DIRS`). An exact match is kept on later runs where that font is missing, for the same
    glyph in the same places. Cambria Math is not on this machine, and the subsets Word embeds have no glyph
    names and arbitrary codes, so Word papers fall through to the next step (2611.34798 needs 57 labels) unless
    a copy is in one of those directories;
  - otherwise from `agent/glyphs.json`, labels an agent reads off the glyph sheet `work/glyphs/sheetN.png`
    (each cell shows the glyph, its key and font size, 60 to a sheet). `work/glyphs/unmapped.json` gives each
    key's printed lines (`contexts`, the glyph marked «»), and a shape-based suggestion that is right about
    80% of the time (it is often wrong for accents and big delimiters), so check each one against the page.
    Once every glyph is labelled, the sheets show all of them, including the ones matched exactly.
    A second suggestion comes from the equation proposals: each proposal that still passes the glyph check
    with the unknown glyphs hidden is aligned with the display's glyphs, and the character it has at each
    unknown glyph's spot is a reading (`work/glyphs/engine_labels.json`: votes per glyph, and the label if
    one exists). On 2611.34798 this reads 45 of the 57 glyphs, all agreeing with the agent's labels.
    Readings are never applied automatically. The report warns when a checked proposal and a label disagree.
    Proposals do not distinguish italic from upright letters.
    A third reading needs no engine: Tesseract reads each glyph alone (`--psm 10`, 1200 dpi, up to three of its
    occurrences, the most common answer, none on a tie). Where that reading and the shape suggestion agree
    (letter case and dash variants aside), `unmapped.json` gives the glyph an `ocr_shape` reading. On
    2611.34798 all 42 such agreements matched the label (OCR alone matched 51 of 106; it reads letters and
    digits well, symbols and accents poorly), and they cover 7 of the 12 glyphs that proposals do not read.
    A label that disagrees with an `ocr_shape` reading gives a warning.
    The report and the **Repaired text layer** note count the agent labels that agree with a reading made
    without the agent (a checked proposal, or OCR and shape together). Accents, big delimiters and symbols
    such as ⊤ still rest on the agent's label alone.
  The PDF is copied to `work/text.pdf` with those characters added to its text layer, and every later step
  reads that copy. Glyphs still unknown are written `⍰` (U+2370), never guessed. `paper.md` opens with a
  **Repaired text layer** note (counts and sources) and, while unknown glyphs remain, an **Unknown glyphs**
  note with examples. A label that is not a single character, or a key the PDF does not have, fails the run;
  a label that disagrees with the shape suggestion is a warning to look at again.
- **Text:** taken from the PDF's own spans (in `work/text.pdf`) with their spacing, so ligatures,
  hyphenation and glyphs that the layout model cannot map (U+FFFD) come out as printed. A word hyphenated at a
  line end is joined when the line goes on in lower case or in capitals (HAR-BOR → HARBOR). Raised, smaller spans
  become `^x`; raised pieces set one after another are one script (`10^{−22}`), a smaller piece set under a
  raised one is its lower bound (`520^{+130}_{−170}`), and a smaller piece after and below a raised one is the
  script's own subscript (`e^{γ_{g}}`). Where a span stores a run of words with no space characters, only wider
  gaps (for example, "surveyandrepair…"), a gap of 7% of the font size or more is a word space; the
  validator reads the same spaces (`pdftext.text_dict`). A raised number is a footnote mark `[^N]` only when a
  footnote starting with that number is printed; otherwise (citations, affiliation marks) it is `^{N}` or
  `^{1,2}`. A page with eight or more lines starting with a small raised number (and the page after it, with
  three or more) is a numbered affiliation list: each line starts `^{N}`, not `[^N]:`. A footnote is placed after the
  paragraph it interrupts, not inside it. TeX's `cmex` glyphs are mapped (Σ, Π, ∫ and big delimiters), and
  control codes and private-use glyphs are removed.
- **Captions and objects:** `Figure N`/`Table N`, and `Supplementary Figure/Table N` (numbered `S N`; ids
  `figS1`, `table_S1`), also with a letter (`Table S2a`, id `table_S2a`). A heading printed above a table is a
  table's lead line only when it lies over the table's columns. A caption is a caption only if it starts a block and does not continue a sentence
  ("Table 5 lists the tide gauges" is prose). A caption takes the pictures or tables on its own side (figures above,
  tables below), and split captions are merged, including a caption continued at the top of the next page.
  A caption the layout model classes as a heading ("Supplementary Table 7. Harbor depths") is still a caption when a
  picture or table is on its page.
- **Tables:** cells are rebuilt from the PDF's words on the layout model's cell grid, so a word spanning two
  cells merges them. The words carry their scripts (`pdftext.script_words`): `28^{+3}_{−2}m_{dry}`, `Ca^{2+}`. A table continued on the next pages is one table (manifest `pages`), and the repeated
  header row is given once. The validator excludes the repeated copies and lists each one in the report.
  A table printed first on a page continues the previous page's table, or takes a caption printed at the foot
  of the previous page. A table printed between a picture and its figure caption is part of the figure (a
  legend table, shown under the transcription). Wrapped text is rejoined: a column holding only the ends of
  the column to its left is merged into it, and a row that only continues text cells of the row above (that
  row holding two or more numbers this one leaves empty, or ending inside an open parenthesis) joins it. Rows
  the layout model read as paragraphs between two parts of a table are rebuilt from word positions on the
  table's columns. `agent/table_overrides.json` can fix the structure (below); it never edits a cell.
- **Figures:** cropped to `out/figures/figN.png`. Vector figures are also cut out as PDFs for
  `chart_points.py`, and their printed text is listed until a transcription exists. A picture box at most 6 pt
  tall, at least 8 times as wide, with no text is a rule (under a running head), not a figure. Lines printed in a font
  with no character map are counted and the note says to read the image.
- **Equations:** each display gets `out/equations/eqN.png` (crop), its glyphs as printed (`glyphs` in
  `equations.json`), and, with Docling installed, a LaTeX proposal. The **glyph check** (`meaning.glyph_check`)
  compares the letters, digits and operators of the proposal (as Unicode) with the PDF's glyphs, and checks
  that every word of three or more letters in it is printed as a run of letters (counting alone would pass
  `\text{spare}` for a printed "spear"). Layout (brackets, fraction bars, scripts) is not compared.
  Before the check, spacing the engine adds is removed (`W _ { h a r b }`, `L 2 norm`; text groups keep
  their spaces), and a tag the engine copied from the page is dropped. When the proposal fails, a few
  narrow corrections taken from the glyphs are tried, and kept only if the corrected proposal then passes:
  confusable characters (`*` for a printed `⋆`, `l` for `I`, `\rightarrow` for `>`, `\nu` for a calligraphic
  V, written `\mathcal{V}` when the display's other V's are), a printed underscore read as a subscript
  minus (`dock_{-} num` for `dock_num`), a printed name with an underscore read as a subscript, its first part
  possibly spelled with letters swapped (`\text{spare}_{-} ct` for `spear_ct`, `\cos_{S} spot` for
  `cos_spot`), an empty slot after a comma in a subscript where the print has `·`, text the engine put after
  a tag it copied when every character of it is extra (ResNet: a made-up `matrix` after `(1)`), and a word
  cut short or missing letters where the printed run of letters supplies exactly the missing ones
  (`W_{harb}` → `W_{harbor}`, `Muti` → `Multi`). The note lists
  each correction, and `equations.json` keeps the engine's original LaTeX. The result is one of:
  - `match`: the proposal's Unicode is printed, with a note naming the engine and any corrections;
  - `partial`: the same, but the display has unknown glyphs (`⍰`), which were left out of the check (the
    note says how many characters went unchecked). Labelling the glyphs turns these into `match` or `mismatch`;
  - `mismatch`: the display is printed from its own glyphs (below), the note lists what differed, and the crop
    is the reference;
  - `unverifiable`: the display has unknown glyphs (`⍰`) and the proposal fails only by as many characters.
    The glyphs are printed and the engine's LaTeX follows, labelled unverified. Labelling the glyphs in
    `agent/glyphs.json` turns these into `match` or `mismatch`.

  A display printed from its own glyphs (no proposal, `mismatch`, `unverifiable`, or Docling off) is rebuilt
  from where the PDF draws each glyph (`eqlayout.py`): scripts, limits under ∑ or `mean`, fractions as
  `(num)/(den)`, radicals, cases blocks and stretched brackets, using every glyph once and adding only layout
  marks (`_ ^ / { } ( ) ;` and spaces). It is used only when its characters pass the same glyph check, else
  the glyphs are printed in text-layer order; `rendering` in `equations.json` says which (`proposal`,
  `layout`, `glyph order`). On 89 displays of the test papers every layout passes the check, and it agrees with
  63 of 65 passing engine proposals (59 exactly, 4 in notation only; the other 2 are an engine error).

  On the six test papers with displays, 47 of 54 proposals pass; the other 7 are engine
  errors the glyphs cannot settle (a wrong symbol, a dropped `·`, a hallucinated fragment). Every display is
  listed as a missing agent file, because the agent file adds the explanation; for a `mismatch` it also
  restores the layout. The agent's block goes through the same glyph check, and the crop pointer is added
  under it automatically.
- **Scans:** a PDF with no text layer is OCRed into `work/ocr.pdf` first. A PDF whose text is invisible, or lies under
  a page-size image, on at least half of its pages is a scan as well: its text layer is somebody else's OCR. On a scan
  the text checks compare `paper.md` with OCR output, not with the printed page, so the verdict is **SCAN**, never
  PASS. The OCR text is kept in `work/paper_ocr.md`. An agent reads the page images and records its corrections in
  `agent/ocr_fixes.json`, `agent/tables/<id>.md`, `agent/equations/<id>.md` and `agent/layout_overrides.json` (below).
  Fixes apply to body text, footnotes, references and captions. Every replacement is listed with its place and the OCR
  text it replaced in `out/ocr_repairs.json`, and the validator rebuilds `paper.md` from the two: a change that no
  repair lists fails the run. A PDF that mixes printed and scanned pages gets
  a warning.
- **Title block:** page-1 text above the Abstract heading (title, authors, affiliations), whatever box class the
  layout model gives it. It is left out of the body; `header.md` replaces it and is checked word for word
  against it (every word printed there, including "and" between authors, must be in the header).
- **References:** the list stays under its own heading where the paper prints it (`references.json` has one
  entry per printed item). In a numbered list, an entry without a number continues the one before (the
  layout model splits items at a line break); in an unnumbered list, only an entry starting in lower case or
  with a URL or DOI does. An entry holding the next label ("[77] … [78] …") is split there, and a numbered list
  whose columns were read out of order ([25]–[33] before [1]) is put in label order; a numbered list printed with
  no heading (revtex letters) is ordered the same way.
- **Debugging:** `work/layout_items.json` lists every layout box after pairing: page, class, first line,
  caption number, the objects a caption owns, and whether a box was taken by an object.
- **Furniture:** running heads and feet, page numbers and the arXiv margin stamp are left out of `paper.md`, and the validator
  leaves out the same texts (`running_heads()` and `Margins` in `pdftext.py`). No check sees what both sides leave out, so a line goes only
  when other pages print it in the same place, with the same numbers or numbers that count with the pages. "Table 3", "Figure S2" or
  "Appendix A" alone on a line is never a head. What the layout model alone calls a header is not enough: it takes first lines of text, captions
  and formulas for one. Such a line stays in the text, or in the notes on page 1. The report lists every line and number that was left out.

In an early PDF-route trial, the five PDF-only papers and three TeX papers forced through that route each
reached 100% word accounting. The synthetic scan in that trial checked only whether OCR text survived.
It could not establish OCR accuracy. Later trials included two more PDF-only papers, an APS letter (1602.03837) and a
biology paper with a supplement (2611.33634).

## Ids for agent files

The `missing agent files` line printed by `assemble.py` gives the exact names to write. Figures are
`figN` by printed number, and unnumbered figures are `figU1`, `figU2`, … in source order. Tables are
`tableNN` (`table03`), with `a`/`b` suffixes when a float holds several tabulars and `tableU1`, … when
unnumbered. `table_overrides.json` accepts either the table id or its number as the key. On the PDF route,
supplementary objects are `figS1` and `table_S1`.

Equations are `eq1`, `eq2`, … in **source order, counting every display**, numbered or not, so `eqN` is
not the printed number when unnumbered displays come first (in 1706.03762, printed Eq. (2) is `eq3`).
`equations.json` and the `index.json` equation objects give each id with its printed number (`number`,
null when unnumbered). Every display gets an id, including displays that use `align` only for layout and
hold no math (BERT's `eq1` is two typeset input examples). Inline math has no agent file; explain important
inline formulas in `overview.md` (Notation).

In `paper.md` (the *output* form) numbered equations are headed `**Eq. (N).**`, displays holding several
printed numbers `**Eq. (13) to (14).**`, and unnumbered displays `**Unnumbered equation (eqN).**`. Agent
files add a title after a colon (next section). The validator finds an unnumbered display by its heading,
so agent files must keep it. Section 3 of the report counts both kinds.

## Agent-authored files (`papers/<id>/agent/`)

The private test runs include examples for both TeX and PDF inputs. These examples are outside this history.
For a new conversion, put the files below in your paper's `agent/` directory.

| File | Content | Rules |
|---|---|---|
| `header.md` | Title, authors, affiliations, contact emails as printed, arXiv/DOI/code/licence lines | From metadata and the title page only; include everything the title page prints, word for word (the validator checks it). If the page prints no affiliation or e-mail, say so. Code or funding lines printed elsewhere may be added if labelled with where they are printed. The licence is in `raw/metadata.json` (`license`, from arXiv's OAI-PMH record) |
| `overview.md` | "About this file", map of the paper, one-paragraph summary, key numbers with locations, setup, notation, abbreviations, paper inconsistencies | Every number must come from the paper, with its location |
| `figures/figN.md` | Figure type, axes and ticks, legend, data table or structured diagram (exact PDF strings), short reading | No heading line: the assembler prints `**Figure N.** caption` above it. Plotted values come from `out/charts/figN.csv` (raster charts: say the values are measured or read from the image, with the axis precision, and look at every row whose `agreement` is `check`) or your own measurement of the drawing (state the method and precision), never from eyeballing. Label inferences as such. When the figure has no text layer (a raster image, or a vector figure whose text is drawn as outlines), the file must say the labels were "read off the image" (the run fails otherwise) |
| `equations/eqN.md` | Heading, a `text` block with Unicode math and the number, then `*Explanation added during extraction (not paper text):*` and bullets | PDF route: the block must hold the characters the page prints for the display (`glyphs` in `out/equations.json`, crop in `out/equations/eqN.png`), letter for letter, with words in printed order; layout is yours to restore. Heading is `**Eq. (N): title**`, `**Eq. (13) to (14): title**` for a display with several numbers (tag each row `(13)`, `(14)`), or `**Unnumbered equation (eqN): title**` with **no** `(N)` tag in the block. Explain every symbol; give parameter values the paper uses. Explanation bullets are scanned for leftover LaTeX too, so write symbols, not commands |
| `glyphs.json` (PDF route) | `{"<font xref>:<hex code>": "<character>"}` for glyphs listed in `work/glyphs/unmapped.json` | One character per key, read off `work/glyphs/sheetN.png` and the page around it (a stretched bracket is `(`, a summation sign `∑`, a hat accent `ˆ`). Only needed when `paper.md` has an **Unknown glyphs** note |
| `table_overrides.json` | `{"N": {"header_rows": k, "columns": [...], "notes": "> **Extraction note:** ..."}}`; PDF route also `"merge_columns": [[a, b]]` and `"merge_rows": [[a, b]]` (0-based, inclusive, indices of the CSV written without overrides) | Use only when automatic headers or structure are wrong or need context. `header_rows` is how many tabular rows form the header (joined per column with " / "). `columns` on the TeX route replaces the whole header with one name per tabular column, empty spacer columns included (they are then kept); on the PDF route it renames the first `len(columns)` columns of the header row. Merges join cell text with spaces; cells cannot be edited; a wrong cell is a converter bug |
| `tables/<id>.md` (PDF route) | One Markdown table read from the page image (`work/tables_hires/<id>.png`), with the printed title above it and notes below | Only for a table on a scan, or one the PDF gives no cells for (`needs_agent` in the manifest); elsewhere the file is not used and the report says so. On a digital PDF it must hold exactly the words the page prints there |
| `ocr_fixes.json` (scans) | `[{"page", "ocr", "printed", "why", "count"}]` | Each entry replaces the OCR text `ocr` with what the page prints. It must match as many times as `count` says (once by default), or the run fails. An empty list means the pages were read and nothing needed fixing |
| `layout_overrides.json` (PDF route, optional) | `[{"page", "starts", "class"}]` | The class of a block the layout model got wrong (a running head read as a heading, a display equation read as a paragraph). It changes how the block is laid out, never its words |
| `ocr_misreads.json` (optional) | `{"figN": ["word", ...]}` | Only for a word the report says OCR reads in the image but the transcription lacks, after you have looked at the image and found that the word is not printed there (OCR misread). The report lists each excused word |
| `measure_disputes.json` (optional) | `{"figN": ["<bar category, point id or series name>", ...]}` | Only after you have looked at the image and found that `raster_chart.py` measured that bar or marker wrongly (a label over the bar, a merged marker), or that the model reading of that series is wrong. The excused item is left out of the raster check and listed in the report; say in the transcription how you read it instead |
| `claims.json` (optional) | `[{"claim", "where", "expr", "stated", "tol", "op", "expect"}]` | See "Claims" below |
| `data/figN.json`, `data/figN_<name>.json` (optional) | Curated figure data (copied to `out/figures/` and linked from the figure). Checked shapes, see "Figure data JSON" below: `points` (markers), `panels[].series` or top-level `series` (lines), `panels[].segments` (word-link figures) | Record the method and the axis-fit residual. Values are published as the drawing places them (x where the vertex is drawn, even if a label says otherwise); a value at a `clipped_vertices` vertex is the axis limit, so say so and name `clipped_vertices` in the transcription (otherwise a warning lists those values). A file of none of these shapes fails, unless the figure has no chart JSON (a raster image), when it is listed as not checked |
| `code/*.py` (optional) | Executable versions of algorithms (copied to `out/code/`) | Mark every gap in the paper with `ASSUMPTION`; include a self-test |

Skeletons (copy the examples for full layouts):

```text
header.md       # Title / **Authors:** … / **Affiliations:** … / **arXiv:** id · dates · categories · pages / **Code:** … · **License:** …
overview.md     ## About this file (added during extraction, not part of the paper) / **Map of the paper** / **Paper in one
                paragraph.** / **Key numbers** (| Quantity | Value | Where |) / **Setup at a glance.** / **Notation** (| Symbol |
                Meaning |) / **Abbreviations.** / **Extraction notes** (inconsistencies in the paper itself). Only the first
                line is a heading: each extra ## heading becomes a section in index.json
figures/figN.md Type: … / Axes and ticks / Legend / | data table | or nested list of boxes and arrows / Reading (no heading line)
equations/eqN.md **Eq. (N): title** / ```text <Unicode math> (N)``` / *Explanation added during extraction (not paper text):* / - `sym`: meaning
                (unnumbered: **Unnumbered equation (eqN): title** / ```text <Unicode math>``` / …)
```

**Figure data JSON.** Extra keys (`source`, `method`, `axis_fit`, `colour`, `notes`) are kept and not read.

```text
points  {"points": [{"id": "A", "<x key>": 12.3, "<y key>": 0.456}, ...], "x_key": "...", "y_key": "...",
         "panel": 0}             # x_key defaults to the first key other than id/label/score/pareto_frontier,
                                 # y_key to "score" or the next key; "panel" uses that panel's
                                 # markers and fits (default: the figure's top-level fit, or panel 0 when the
                                 # figure has no top-level markers). Each id needs a transcription row
                                 # starting with the id that prints both values.
lines   {"source_file": "harbor.pdf", "panels": [{"panel": 0, "series": [{"name": "South",
         "points": [[x, y], ...], "error_bars": [{"x", "y", "lo", "hi"}, ...]}]}]}
                                 # "panel" indexes panels[] of work/charts/<stem>.json (default: list order);
                                 # a single-panel figure may give "series" at the top level instead of "panels";
                                 # each name ("name", "label" or "legend") must occur in the transcription,
                                 # compared on letters and digits only; error_bars are not checked. A figure
                                 # drawn in LaTeX needs no source_file: its crop work/figsrc/<id>.pdf is used.
                                 # A raster figure: "panel" indexes panels[] of work/charts/<id>_raster.json
                                 # (list order), and the values are checked against the reading (below).
segments {"panels": [{"source_file": "...", "segments": [{"from", "from_pos", "to", "to_pos", "stroke",
         "weight", "head"}]}]}  # word-link figures such as attention maps (1706.03762)
```

`chart_points.py` already gives a line its `series` name (when one legend entry has its look) and its `error_bars` (strokes of their own
through a vertex, with `lo`/`hi` in data units).

**Claims.** `expr` is a Python expression over numbers copied from the paper; it may use `abs`, `min`, `max`,
`round`, `sum`, `sqrt`, `log` and `exp`, and nothing else. `op` is `==` (default: within `tol`, default
0.005) or one of `<`, `>`, `<=`, `>=` against `stated`. A claim that states several values (for example, two increases) gives `stated` as a list, paired with a list of expressions (or one expression returning a
list); `op` and `tol` are one value or one per stated value, and the claim holds only if every pair holds.
The report marks each claim `OK`, `DIFF`, `PAPER`,
`STALE` or `ERROR`. A `DIFF` (recomputed value disagrees) or `ERROR` (expression fails) fails the run. When
the paper itself is inconsistent, write it up in `overview.md` and set `"expect": "mismatch"`: the claim is
then reported as `PAPER` and does not fail, and it fails as `STALE` if it ever matches.
## Output bundle (`papers/<id>/out/`)

- `paper.md`: the full paper, in reading order, with labeled extraction notes
- `paper.slim.md`: the same paper with each figure, table, equation block and the reference list replaced
  by a one-line pointer to `parts/<id>.md` (33–41% fewer tokens on the five test papers). Expanding every pointer gives
  `paper.md` exactly (checked on every run).
- `index.json`: every section and object with its line range in `paper.md`, token count, page and sidecar
  files (equations also carry their `eqN` id), so an agent can load only what a question needs
- `charts/<figure id>.csv|json`: the values measured in a figure, one CSV and one JSON per figure, however many panels or source files
  it has. The CSV has one row per value: `panel`, `panel_name`, `series`, `legend_text`, `colour`, `dash`, `line_width` (points), `mark`, `layer`, `segment`, `same_point`, `category`, `x`, `y`, `y_low`, `y_high`,
  `x_low` and `x_high` (the edges of a bin of a histogram, or the ends of a level error bar), `baseline`, `y_axis`, `how_obtained` (`from the drawing`, `from pixels` or `read by a model`), `agreement` (model readings only:
  `confirmed`, `runs agree`, `one run` or `check`), `readings`, `note`, `panel_left_out`, `x_label`, `x_unit`, `y_label` and `y_unit`. The JSON has the same values by panel and series, with each axis's label,
  unit, scale and printed tick labels, whether it could be calibrated, and how exact the values are. The numbers are the ones in
  `work/charts/`, with ten digits, so that a Mac and Linux write the same files. A cell with words of the paper that a spreadsheet would run as a formula (`=`, `+`, `-`, `@` at its start) has an apostrophe before it. One panel can have the same line twice, once from pixels and once read by a model: do not add them up.
  `legend_text` gives a possible label by color when a series has no name. Several lines can share that color and differ in their dashes.
  For drawn markers, the text may be a plot annotation. Check the printed key before using it as a label. `layer`: "1 of 2" keeps
  the bars of a stack apart that have one colour; which name belongs to which layer is not known. `x_unit`, `y_unit`: from the axis title, or % where the numbers have the sign (10 is 10%).
  `segment`: only points of a line with the same number are joined, and between two numbers there is a gap (the line leaves the plot, or it is another line of the same look). In an image it is also a place where the
  line was not measured: it bends between two samples, or something covers it; both points say which. Even within a segment, samples from an image can switch curves or miss a bend.
  Check the image before interpolating.
  `same_point`: a point that is drawn as a vertex of a line and as a mark has two rows with the same number here; it is one observation. `y_axis`: `left` or `right` in a plot with two scales. The print decides
  it: the colour of the axis, its title or tick marks, the words or the unit in the legend, the label of a line across the plot, or a colour that the caption names. A colour that both axes have
  says nothing, and neither does it that an axis is left over: a line that no print speaks for goes by the order, or has no value. Where only the order in which the file draws
  things says it, each value has a note with its reading on the other axis; two files with the same picture can differ in that order. Where nothing says it, there is no value.
  `readings`: what the runs of a model read where they differ too much for a value (a measurement in the pixels is then compared with each of them in the note, and the note says whether that measurement is in the file); `y` (or `x`, for a level chart) is empty then, and the
  counts call such a row withheld and not a value. A bar of a group has the number (or word) under its group as `x` or `category`, not
  the place of the bar itself: the colour and the series tell the bars of a group apart. **Read the
  `note`:** it says why a value is doubtful. A value without a note is one where no problem was detected. That is no proof: before you rely on a value, compare it with the printed axis, the
  panel and the series in the figure. Every value from pixels has a note. For a bar ending at its printed number, the note gives that number.
  Each JSON series collects its rows' warnings in `warnings`. An empty list says only that none of these risks was flagged. The CSV carries the warnings in `note`.
  A vector drawing can lie sideways in its file. When `\includegraphics` specifies a quarter turn or both axes have sideways tick labels,
  check the printed page for a swap of x and y. A single explicit quarter turn in degrees turns the vector preview.
  The measurements keep the drawing's stored coordinates. Sideways labels alone never turn a preview.
  For a turned vector without a LaTeX label, the page can come from its full numbered caption in the original PDF.
  The number and caption must identify just one figure. If the match is uncertain, the page stays unknown.
  In the chart JSON a scale can be `calibrated` and still have `orientation` set to `unverified`. Read its `warning` before using it.
  The figure's `orientation_warning` also appears in `index.json`. For a turned image without measurements, the warning covers only the preview.
  Rerun older conversions to pick up the source angle and tick directions.
  `read --figure` prints them beside the ranges even when it samples only a few rows. It also flags older exports without changing the files. Where an old percentage compared
  a pixel value with the midpoint of two conflicting readings, the preview gives the distance to each reading if the original numbers are present. Rerun the conversion
  to replace old exports. If a chart stage stopped, a surviving measurement may come from an earlier run.
  Other bars in an image are only counted. **Read `panel_left_out` too:** it says what is missing from the panel, in full at the first row of each series and
  as `yes` at the others: something that looks like a plot and was not found, series without a name (with the names the legend has and the colour beside each), an axis label that was not found or could not be read, other plots of the figure that have no values and why, the boxes of a box plot with their places, and what else was drawn and not measured. The
  JSON has it under `gaps` and `drawn_but_not_measured`, and `read --figure` prints it above the values. A panel whose value axis
  could not be read has no values. Where only the x axis could not be read, bars and markers are kept with an empty `x`, and lines and dots are left out. The JSON and the report
  name both cases. A figure in which plots were found and none of them gave a value has no files: the line under it in `paper.md`, `read --figure` and section 5b of the report say why. The folder is
  made again on every run, and the run fails when it differs from what `work/charts/` holds
- `tables/tableNN.csv|json` (JSON adds bold cells and merged-cell spans), `figures/figN.png|json`,
  `equations.json` (LaTeX + plain text; PDF route: glyphs, engine proposal and its check), `equations/eqN.png`
  (PDF route: a crop of each display),
  `references.json`, `code/`, `source_comments.md` (unpublished `%` comments, behind a warning),
  `validation_report.md`

## Reading the validation report

- The report opens with **Verdict: PASS**, **Verdict: SCAN** or **Verdict: FAIL (failures: …)**; the same list ends the
  run's output. SCAN means that every check that can fail the run passed, but the text they compare with is OCR.
- **In plain words** (`plain_words.py`) stands below the verdict and at the end of the run: what is missing, on which page, what share of the
  paper that is, whether the rest can be used, and the next step. It explains the verdict and never changes it.
- Structure counts must match exactly, and leftover placeholders, LaTeX commands, unresolved refs, HTML
  comments (pandoc's `<!-- -->`) and symbol names written as superscripts (`^{dag}`) must be 0; each fails
  the run. Agent notes count too, so quote converter debris in code spans only if it must be quoted at all.
  Each leftover LaTeX command is listed with its `paper.md` line and the heading or object it sits under
  (explanation bullets included).
- Missing numeric tokens must be 0 (the run fails otherwise). Superscript digits count as digits.
- **Figure OCR:** a figure whose text has no text layer (a raster image, or text drawn as outlines in a vector
  figure) is read with Tesseract. A word of 4+ letters that the paper prints elsewhere, read at confidence 80
  or more, must be in the transcription, or the run fails (`figure N OCR words`); at confidence 60–80 it is a
  warning. On 37 such figures with finished transcriptions, all 679 words read at 80+ were in them, and the
  only missing words were read below 60. Words the paper prints nowhere else are not checked (on the same
  figures, every one missing at 80+ was an OCR fragment). An excused misread goes in
  `agent/ocr_misreads.json`. OCR results are cached in `work/ocr_cache/` by image hash. A Tesseract run
  that fails (exit code not 0) is a warning naming the image and the error, is not cached, and leaves that
  figure's OCR check unrun rather than passing it on an empty reading. Images are passed by resolved path: run
  from Python, Tesseract's image library could not open files under the `/tmp` symlink on macOS.
  Numbers are not checked this way: of 666 numbers read at 80+ in these figures, 64 were missing from the
  transcriptions, and those inspected were ticks the transcription gives as a range or a step or fragments of a tick label, not omissions.
- **Added words** (section 1b). Accounting starts from the PDF, so it cannot see text that only `paper.md` has. Every run
  of words with no exact 8-word match is therefore also compared with the PDF text between the nearest exact matches on
  each side: in the body, appendices, captions, table notes, footnotes and the reference list. A word the PDF does not
  print there fails the run (`inserted/ungrounded text`). The harness's own labels, author names repeated in a citation
  and link addresses are allowed.
- **Signs, numbers and raised characters** (section 1b, `signs.py`). The accounting compares words of letters and digits, so it cannot see "+3" as "−3", "5 %" as "5", or 99.9
  as 9.99, which has the same pieces. Where the PDF and `paper.md` have the same words around a place, its signs (`%`, `=`, `<`, `+`, a minus sign and others) must be the same (`signs`), and so must a
  number between them (`other numbers`). The report says how many places were compared. Formulas whose words are cut in another way are not, and a scan is not compared at all.
  Raised and lowered characters are read from the PDF by their size and height and compared at the same word (`raised characters`): 10^{-22} as 10^{22}, 10^{13} as 1013, another isotope, affiliation or
  citation number, a citation that is gone. A number that `paper.md` has beside other letters than the PDF, also inside a formula, fails as `numbers not in the PDF`.
- **The text place by place** (section 1b, `inplace.py`). The accounting asks whether each printed word is somewhere in the right window. It cannot say that two words changed places, or that a "no" is gone
  beside another "no". Every three words that follow each other in a line of `paper.md` have to follow each other in the PDF; where they do not, the words between the nearest that do are compared with what
  the PDF prints there (`other words in place`). This covers captions, notes and references too. A passage of eight words that `paper.md` has more often than the PDF fails as `copied text`, two paragraphs that
  changed places as `order of paragraphs`, and a heading that is not printed as it stands as `word order`. Each paragraph is also compared
  as a whole with the place where the PDF prints it, so a word of another caption that is nearly the same is found.
- **What stands where** (section 1b, `structure.py`, `inplace.py`). The PDF shows which sentence follows each sentence (`order of sentences`) and in which order the paragraphs stand (`order of paragraphs`). `wrong place`
  covers captions and tables that belong to each other, the file under a caption, the order of figures, tables, sections, notes and references, the word that carries the mark of a note, a reference that is there
  twice or made of two, and a key such as [Pier, 2003] that does not fit its entry. The title has to be the printed one (`another title`).
- **Text where no other check reads** (section 1b, `structure.py`). A sentence in a block of code, in a quotation or before the first heading has to be in the PDF, in the metadata, in a file of `agent/`, or among the
  sentences that the program itself writes, which are read from its code.
- **Every sentence and short line as one piece** (section 1b, `passages.py`), from the title block on, also in a paper of one line. In 53 real papers nearly every sentence stands in the PDF's text without a break,
  so what does not fails: `text not in the PDF`; `copied text` for a line that `paper.md` has more often than the PDF, for example the first paragraph among the authors; `words joined or cut`; `other captions or
  headings` (a word or a number is gone, a caption stands among the authors); `signs` and `symbols not in the PDF` in lines that are too short for `signs.py`; `code not in the PDF`; and `internal characters`, the
  marks this program uses while it works. The report says how many words of the paper were compared like this, and none is a failure (`nothing compared`). A figure or a table in the middle of a sentence is no
  failure: the paper's source has it there, and the report says so.
- **The title block, word for word** (section 1b, `passages.header`). When no agent wrote `agent/header.md`, the first lines of `paper.md` have to be exactly those that `views.auto_header()` writes for this paper, each once and in
  order (`title block`). `**Authors:**` comes from arXiv or PDF metadata. The report identifies a centered title matched to the page
  and gives the count of family names found in print. The other lines of the block are
  the page's words and are looked up there, and so is what stands behind any label of ours (`Data:`, `**Extraction note:**`). The printed title among the authors fails as `another title`.
- **The words drawn in a figure** (section 1b, `drawing text`, `drawn.py`). Every line of the machine-made list has to be, once and in order, a text that the program read from that one drawing, and that text has to stand in the
  drawing, which is opened again for this. Nothing else excuses a line: no other figure, no caption, no sentence of the page. A line that is missing from the list, stands there twice or was changed is named with its figure.
  "(a) North", printed inside a part and under it, stands in both places; printed once, it stands in the caption only. A label that is no longer in the drawing's file cannot be compared: the report then says so in a warning. This check covers
  words that the PDF holds as text. Words that are outlines or pixels, and the description that an agent wrote of a figure, are not compared here.
  For labels set around panels in LaTeX, the check looks for words of three or more letters across the PDF. This does
  not establish the location of each word. For PDF crops it checks the area using the repaired text layer when available.
- **A word in a line of its own** (section 1b, `passages.lone_words`). A paragraph or a point of a list of up to three words has to be a printed line, or the beginning or end of one; that the word stands in a sentence somewhere is not enough.
- **Text among the authors** (section 1b, `text among the authors`). Running text in the block "as printed" is named. The PDF route now ends that block at the first paragraph of text, also when the paper has no heading.
- **Captions by their own words** (section 1b, `other captions or headings`). The number is the one that the page prints in front of the caption's words, also over two lines, in another type or across the end of a page. A caption without a printed number
  has none, whatever a sentence says about "Table 2".
- **Notes** (section 1b, `note numbers`). A mark with another number than on the page fails. When every number is lower by the same amount because the first notes belong to the title, the report only says so.
- **Automatic equations.** Section 3 compares each LaTeX display with the shared rendering, including row tags.
  Section 1b checks words in a matching display individually because a PDF can store a fraction in a different order.
  On the PDF route that rule requires a glyph match. Validation reads the page glyphs again and replays each
  accepted proposal and any corrections. When a proposal fails on fully mapped glyphs and the converter uses
  a checked layout instead, validation also rebuilds that layout from the page and reproduces the rejection
  note. The equation record, rendering method, indexed display and note must match. Only then does the validator
  set aside the attribution line when checking paper words and numbers. The formula stays in the text being
  checked. Section 5 reports the result. A partly checked formula still carries its warning about unmapped
  glyphs. Keep `work/docling/formulas.json` with the work files for this check.
  In an agent's block the checks count letters with their scripts and primes, numbers, operators and integral signs.
  A change of order can pass.
- **What these do not see:** wrong letters and signs in many formulas (inside sentences, on the PDF route, the order in an agent's block), a wrong bracket, quotation mark or other punctuation mark, a space beside a sign, a heading that is written as text,
  text or a table that was moved past a figure, and a wrong description of a figure.
  The sentence for `PASS` at the top of the report says so.
  They also miss symbols that the PDF itself stores in the wrong order, because they compare with that stored text, and parts of a
  fraction that the tool puts in the wrong place. The sentence does not say this yet.
- **LaTeX left in the text** (section 1b). A command name of the paper's source that stands in `paper.md` as a word the PDF
  never prints ("binom 3nj^n"), or is glued to what follows it ("partialB_q"), fails the run.
- **Table rows** (section 2). Counting numbers cannot see two swapped cells. Each row's numbers must be printed on the
  table's page in the same order, beside the row's label and under their columns, and every cell of the CSV must equal
  its Markdown cell. If the report warns that rows could not be aligned, check the labels and values against the
  printed table even if the run passed.
- **Figure files** (section 1b). A figure's file is found whatever the case of its letters, as LaTeX does. When only files that differ in
  case fit and there is more than one, none is used and the run fails (`figure files`). The run also fails when a file in
  `work/charts/` is about a figure this conversion does not have, for example after a fallback to the PDF (`chart files without a
  figure`).
- **Agent text.** Check that passages from agent notes match the text in `paper.md`. Correct the source note
  and regenerate the bundle. Do not edit `paper.md` directly.
- **Agent-written numbers** (section 4b). Each number in an overview, header, figure note or equation note is traced to
  the paper (a passage with the same words nearby, a label,
  a reference), to the figure's chart data, or to a calculation; `agentnums.py` lists the levels. The ones with no
  support, or one digit away from a much better match, are listed in the report and as a warning. All of them are in
  `work/agent_numbers.json`. This never fails the run, and it misses a wrong number that also occurs in a passage about
  the same thing.
- **References in saved notes** (section 4c). A missing, inconsistent or unverifiable local destination fails the run.
  Start at the saved file and line in the report. Check the source, fix the note and convert again. The check reads
  Markdown including inline code, JSON fields including claim locations and table notes, and text in saved code files.
  It expands lists and ranges, including figure lists with descriptions between the labels. A numbered figure needs
  its own label, images, caption evidence and slim view. A scan can have a printed label beside an unnumbered crop.
  The report distinguishes a missing index entry from a missing figure. For a left or right panel, the ledger lists
  the figure's images and locates the panel description in both readings. It cannot verify the pixels. If the note
  says a caption continues before or after a transcription, the check compares their positions in both readings.

  Footnotes need a definition, a call, the printed page and a data address or distinguishing words. When the printed
  and extracted numbers differ, identify which you mean. Write both when a reader needs to follow the reference
  in both versions, for example `PDF footnote 4 (extracted footnote 1)`. The numbers must lead to the same note.
  PDF page numbers and journal folios can also differ.

  Match filename case and include the folder when two files have the same name. Promise a link below a note only
  if both the full figure and its separate part contain that link. A quoted TeX graphics argument can use its proven
  source mapping. A measurement path can explain a method. A wildcard must match the current figure's recorded
  inputs. An explicit comparison can cite an individual file from the other figure. Temporary files cannot serve
  as reader links. The check never fetches URLs or runs code in a paper. It cannot verify general prose or recognize
  every phrasing of a reference.

  To review saved bundles with physical `raw/`, `agent/` and `out/` folders, run
  `.venv/bin/python harness/noterefs.py path/to/papers/* > note-references.json` from the repository root.
  Keep this file private. The command writes a ledger and exits normally when it completes. Look for `status` equal
  to `FAIL`. Ordinary validation additionally has the current manifest and propagates failures to the verdict.
  Each paper lists all saved files with reference counts, including zero. Each occurrence records a line, column
  (within decoded text for JSON strings), field, reference, expanded target, disposition and evidence. Entries can
  identify a source file, an agent input, a method, an input to OCR repair, an external citation or a quotation.
  Generated vector paths are recorded separately. They never establish that a saved destination exists.
- **Warnings** (under the verdict) do not fail the run: agent files not written yet, OCR words read at
  confidence 60–80 that a transcription lacks, OCR runs that failed, glyph labels that disagree with the
  shape suggestion, with checked equation proposals, or with an OCR + shape reading.
  When a chart export flags a possible swap of x and y, the report names the affected figures here.
  The run summary, `read --status` and `read --index` also give the warning, including in JSON.
  A text `PASS` leaves those measurements unverified. Check both axes on the printed page before using the values.
- **Text accounting must be 100%.** Every PDF word is either:
  - in an exact 8-word run shared with `paper.md`;
  - reordered between two such runs (the inline math there may be tokenized as the PDF prints it: scripts
    joined, split or glued, e.g. `ℝ^{w_{span}}` as "rwspan", `Σ_{m=1}^{h_n}` as "Phn", `B_nH_n^{Q_n}` as
    "BnH Qn n", `\Big[ \Big]` as "h" and "i"; a PDF word may also be found inside the math written as one run
    of letters, `B^x H_t` holding "xht", each occurrence once and only if the run's other words have not used
    it). When the 8-gram right next to a run is not in `paper.md` (dense math), the nearest one within 8 words
    bounds the window. Words between
    the two runs that an exact match already used for PDF text elsewhere do not count, so a caption placed
    between two paragraphs cannot stand in for words deleted beside it; the break rule below uses the same words.
    When the two runs occur more than once in `paper.md`, each stretch between them answers for one passage of the PDF;
  - split at a page, column or footnote break: the words continue the output right after the PDF text before
    them, or lead up to the output of the PDF text after them (footnotes sit at the end of `paper.md`). This
    applies only when those two contexts are *not* next to each other in `paper.md`, which would mean text
    is missing;
  - inside a figure, table, equation or the title block, belonging to that object in the source *and* present
    in that object's output (a figure's word needs to be present once, since transcriptions give labels repeated
    across panels once; a display's word may be split or joined differently, e.g. `arg max` for printed `argmax`).
    An object's source is a budget: each word is credited at most as often as the object prints it, summed
    over all runs on its page. A run (one word or more) found, with the 3 words before or after it, in a body paragraph of the
    PDF (a block of 2+ lines, mostly in the body font size, at least 30% of the page wide) gets no figure,
    table or equation credit: it is prose, and a float or display printing the same words cannot stand in
    for it. On the PDF route the reference list is an object too; its output is only the words of the list in
    `paper.md` that no exact 8-gram already covers, and each credit uses them up;
  - a brace piece: each `\underbrace`/`\overbrace` prints one stray "z", allowed once per brace on its page;
  - a piece of a formula that the PDF cuts in another place ("a2k" for `a 2k`). No bag of letters and digits excuses anything: every printed piece has to stand in the same place of `paper.md`,
    in the printed order, on characters that no other word uses, and its digits must be a whole number of one word there. A word of four letters or more must be there in pieces, and "not" never counts;
  - or removed by a named rule in `EXCLUDE` (only the arXiv margin stamp). On the PDF route, page
    headers/footers and repeated table header rows are excluded too and listed one by one.

  A passage the PDF prints more often than `paper.md` holds it would otherwise match every copy against the
  same text. So where the PDF has more copies of an 8-gram than `paper.md`, a copy is exact only if its four
  neighbouring words on each side also line up in `paper.md`; the other copies go through the rules above (and
  get no reference-list credit), and the report counts them.

  On the PDF route the source is the PDF's text layer (`work/ocr.pdf` for a scan; the report says so). A
  scan's accounting therefore shows that nothing OCR read was lost, not that OCR read the page correctly.

  The overview, figure transcriptions, the labelled explanations and `> **Extraction note:**` blockquotes
  (agent table notes and assembler notes) do not count as evidence, so a note that quotes a footnote cannot
  stand in for the footnote. A label may be bold or italic, with or without a colon. It covers the rest of its
  line; alone on its line, it covers the paragraph or bullet list below; in a quote box, the whole box. Words
  printed inside a figure are credited only through that figure. Each unaccounted run is listed
  with context, what is missing, whether an in-place window was found and which objects are on the page,
  and fails the run. Fix the output; add an `EXCLUDE` rule only for text that is not paper content. Exact
  8-gram coverage is also reported (97.76% for 2611.34624). It cannot reach 100%, because figures, tables
  and equations are restructured on purpose.
- **Limits of word matching.** Repeated wording can hide a missing passage. Verify footnotes, references and
  nearby equations in their original locations. The word comparison uses the letters a to z and digits. Check
  Greek letters, subscripts and superscripts against the page.
- **Check numbers in context.** A number can appear in the wrong cell or support a different claim.
  Compare table values with their row and column headings. Trace numbers in notes to the supporting passage,
  figure or calculation, including signs and units.
- Claims: see "Claims" above. Section 4 lists every claim; `PAPER` lines are known inconsistencies.
- **Views:** expanding `paper.slim.md` must reproduce `paper.md` exactly, and every `index.json` range must
  start at its heading or object.
- **Meaning checks** (section 5, `meaning.py`). Presence of words does not prove an equation or chart is
  right, so three checks compare meaning:
  - every symbol, operator and number in the LaTeX of an equation with an agent file must appear in its
    Unicode block (TeX route). The block is split into *atoms*: a base symbol with all its scripts, whitespace
    removed (`𝔼_{x~𝒟}` is one atom), numbers, operators, function names and words. Write scripts the way the
    automatic rendering does (`Σ_jρ_base` is one atom; `Σ_j ρ_base` is read the same way). `∼` counts as `~`
    and `−` as `-`. Words must appear at least as often as in the LaTeX. Brackets and `#` are not checked.
    Extra atoms are listed for review and do not fail. On the PDF route the block goes through the glyph
    check instead (above). There is no per-equation override: if a faithful block fails because `texmath.py`
    renders a command wrongly, fix `texmath.py` rather than degrading the block;
  - every point in a figure's data JSON must lie on a vector marker of that colour in the PDF, after the axis
    fit. Overlays are drawn to `work/overlays/` for a visual check;
  - raster figures (`work/charts/<id>_raster.json` from `raster_chart.py`): each measured bar with a category
    label is compared with the numbers the transcription's tables give for that category (its column, by
    header, or its row, by first cell); the nearest must be within 3% of the y-axis span. A panel with a
    letter uses only the tables of its own part of the transcription (a bold heading `**c ...**`, `**c: ...`
    or `**Panel C: ...`) when there is one, since one category often appears in several panels on different
    scales (2611.31536 Figure 5, panels a and c). A raster figure
    with a `points` data JSON and no vector chart has each point matched to the nearest measured marker of
    the panel named by `"panel"` (both axes read), within 2% of each axis span, and each point's id row in
    the transcription must print both values. Measured markers no point claims are counted, not failed
    (legend swatches and annotation dots are measured too). On the test papers, categorized bars agree with
    the printed values within 0.6% of the span (18 bars of 2611.32326 Figure 7). Bars without a category,
    stacked or grey bars, and markers named only in prose are not compared. A raster figure with a lines data
    JSON (`series`) has each value compared with the model reading of the same series (`crop_read.py`, names
    matched on letters and digits) at that x, where the reading's runs agree: more than 2% of the y span apart
    fails. A value with no such reading is accepted if it lies within 2% of a measured curve, marker or dot of
    the panel; values with neither are a warning. Each reading also gets a report line (confirmed, runs agree,
    one run only, runs or pixels disagree), which never fails the run. Without a reading, a value is also checked against the colours of
    its own series, using the measured inks whose tracks it follows (median within 1% of the span). The check
    looks for a value on another track that lies off all the tracks of its own series. Tracks can bridge gaps
    of 15% of the x span where lines cross. If a color has no track at that x, a branch of a shared line may
    be missing from the measurements. A value off every measured line may produce only a warning. Check the
    image and record any verified measurement dispute in `agent/measure_disputes.json`.
  - every series in a line-data JSON must lie on one drawn polyline of its panel: each vertex within half a
    unit of its last printed decimal (at least 0.5 pt), after that panel's fits, and its name must occur in the
    transcription. Drawn polylines of 3 or more vertices that no series claims are counted, not failed (a
    diagonal or reference curve may be left out on purpose);
  - for a pgfplots figure with a crop, the line check compares the typed coordinates with its polylines.
    It skips stacked plots and figures with multiple axes. The table warning is separate from this check.
  - every printed line of figure text (from the chart JSON of every source file of the figure, or of its crop
    when it is drawn in LaTeX) must appear in the transcription: verbatim with spaces ignored, or as the same
    words in the same order (case, punctuation and markup ignored; a script in TeX notation such as
    `BERT_{BASE}` also matches the printed `BERTBASE`). A vector figure is also rendered at 300 dpi and read
    with Tesseract: words it reads (4+ letters, also printed elsewhere in the paper) that are in neither the
    figure's text layer nor the transcription are a warning, since they are usually text drawn as outlines
    (BERT Figure 4's panel captions). One-word lines only show that the
    word occurs somewhere in it, and their count is reported. Figures that cannot be checked are listed as
    skipped with the reason (no transcription, no image). A figure with no text layer is checked instead for the
    "read off the image" note, and the words Tesseract reads in a 300 dpi render (those also printed elsewhere in
    the paper, which drops misread plot marks) are compared with the transcription; misses are warnings;
  - a peak or minimum a figure note gives as a number ("peaks near 55") must match an end of a measured line, marker or
    bar in one of the figure's panels (4% of the axis span, or 0.12 decades on a log axis). When a panel of the figure
    has an axis that could not be measured, a value that matches nothing is a warning, since it may be read from there;
  - word-link figures (data JSON with `panels[].segments`): every published line must be a vector segment with the
    same end words and row positions, colour and opacity; every drawn segment must be published; and the
    transcription must have a row for each.
- **Raised marks:** footnote and affiliation marks glued to words in the PDF are dropped before matching,
  and their count is reported.

## Reading test

`qa/README.md` describes an agent reading test: questions written from the PDF alone, answered by
separate agents from the full bundle, the slim bundle and the PDF text layer, graded by `qa/grade.py`.
