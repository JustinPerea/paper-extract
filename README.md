# paper-extract

Research papers are written for people. Give an agent the plain text of a
PDF and it may read thousands of words to find one number. A chart can
turn into a list of labels with no way to tell which line is which.

I built paper-extract so an agent can find an answer with fewer tokens
and show me where to check it on the page. It turns a paper into Markdown, CSV
and JSON, then checks the result against the PDF and flags what’s uncertain.

[Install](#install-from-source) · [Convert a PDF](#convert-one-pdf) · [Read the report](#interpret-the-report) · [Known limits](#known-limits)

## How well could an agent answer questions?

Claude Haiku 5.5 answered the same 120 questions twice, once with each
version of the paper. Each question started a fresh text-only session.
The compact version included tables and notes an agent wrote.

| What the agent could read | Correct answers | Median input tokens per question | Chart questions correct |
| --- | ---: | ---: | ---: |
| PDF text from `pdftotext` | 82 of 120 | about 66,000 | 7 of 32 |
| Compact paper-extract files | 118 of 120 | about 8,000 | 30 of 32 |

This earlier test used 30 questions on each of four papers,
[ResNet](https://arxiv.org/abs/1512.03385), [DPO](https://arxiv.org/abs/2305.18290),
[Behavioral Sink](https://arxiv.org/abs/2611.32084) and
[SCATTER](https://arxiv.org/abs/2611.34798).
[How we counted tokens](#reading-test)

My goal is a shared library of openly licensed papers that people can
convert and check once. When an agent looks up a paper, paper-extract
would check the library first. That library is still a plan.

## How often did a conversion pass?

We used these 85 papers while building the converter. We ran them again on Linux
with version `88dc20e8aa7a` on December 28, 2026, starting from the source files
without saved notes or repairs.

| Passed every required check | Average share of PDF words accounted for | Conversion errors |
| --- | --- | --- |
| **15 of 85 (17.65%)** | **99.66%** across 84 scored papers | **1** of 85 |

Of the 84 scored papers, **78 reached at least 99% word coverage** and
**54 reached at least 99.9%**.

In all, 69 papers failed validation. A table can contain all the right words
and still put a number in the wrong column. The conversion error counts against
the pass rate and has no word score.

The release adds a memory limit to the Markdown check. The run above predates
that change. We plan to test 30 previously unseen papers after release.
[How we measured the results](#how-we-measured-the-results)

## Install from source

Use Python 3.12 or newer. `doctor` requires Pandoc with `--sandbox` support,
Poppler and TeX Live with `pdflatex` and `bibtex` on your `PATH`.
On macOS with Homebrew, run

```sh
brew install pandoc poppler
brew install --cask mactex-no-gui
```

On macOS or Linux, clone the repository and install from source.

```sh
git clone https://github.com/JustinPerea/paper-extract
cd paper-extract
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

Look for `Doctor: PASS` and read the warnings. The base install includes
`pymupdf4llm` for PDF layout and `psutil` for the Markdown memory check.
`doctor` checks both. Keep the version pins because updates can change
reading order.
The `pdf-layout` extra adds only Docling, an optional formula reader.

Install Tesseract for scans and image labels or Ghostscript for EPS figures.
On macOS, use `brew install tesseract` or `brew install ghostscript`.
Resolve Ghostscript warnings before converting EPS files.

## Convert one PDF

Use a trusted PDF with selectable text. Save it as `paper.pdf` in the current
directory. Choose a fresh folder for each paper. This command turns off
configured chart readers and Docling for one run. It needs no subscription.
The tokenizer may download data on first use. Before working offline, run
one conversion with network access so it can cache that data.

```sh
env -u PAPER_EXTRACT_READER -u PAPER_EXTRACT_READER_2 -u PAPER_EXTRACT_READER_3 \
  PAPER_EXTRACT_DOCLING=off \
  .venv/bin/paper-extract run ./paper.pdf --dir papers/first
```

Open `papers/first/out/validation_report.md` even on failure. If the run
stopped before writing it, check the terminal error. When the run produces
`papers/first/out/index.json`, pass the paper folder to `read`.

```sh
.venv/bin/paper-extract read papers/first --status
.venv/bin/paper-extract read papers/first --index
```

Pick a section from the index. Compare its lines in `papers/first/out/paper.md`
with the PDF, including a number and its units. For a shorter view, open
`paper.slim.md` alongside it. If the index lists `fig1`, try
`.venv/bin/paper-extract read papers/first --figure fig1`.

## Interpret the report

- **PASS** means all checks that can fail the run passed. Warnings can remain.
- **SCAN** means those checks passed against text from optical
  character recognition (OCR). Verify the words and
  numbers against the page images.
- **FAIL** means a check failed or a stage stopped. Inspect the listed
  failures and affected pages before using the output.

`exact` measures matches in sequences of eight normalized words. `accounted`
also credits local rearrangements and matches in tables, figures and equations.
Rule exclusions such as repeated page headers stay in the total and count as
accounted for. Even complete coverage can hide a number in the wrong column
or a wrong unit. Other checks can still fail.

If you see **Markdown check incomplete**, use the PDF and check the named
file. The tool stops the check when it sees Pandoc and its child processes
using at least 1 GiB of resident memory. It samples about every 50 milliseconds,
so memory use can briefly exceed that level. An incomplete check prevents a
pass. Other stages can use more memory.

## Known limits

- **Tables.** The PDF reader saves recognized grids as CSV. Other tables may
  remain as text. Tables extracted from LaTeX come in CSV and JSON. The row
  check needs numbers in at least two cells per row. Inspect rows that could
  not be aligned and verify their column headings, signs and units.
- **Charts.** Check chart values even when the text passes. The tool can
  measure some horizontal and stacked bars in vector drawings. For a bar
  measured from pixels, the chart table requires a matching printed value.
  Look for CSV and JSON files and check the legend and both scales. A line
  can be assigned to the wrong axis or series. A rotated drawing can swap x
  and y. Inspect `y_axis`, `note` and `panel_left_out` in `out/charts/`. If a
  table is marked **unverified**, check panel labels and repeated x values
  against the drawing.
- **Equations.** PDFs can lose inline formula layout or show `⍰` for a missing
  symbol. Check signs, subscripts, exponents and similar-looking letters in
  `out/equations.json` against the page or crops in `out/equations/`.
- **Scans and notes.** OCR can misread a digit.
  A saved note can describe the wrong figure even if the reference exists.
  Check both against the page.

## Other inputs and isolation

Both `run` and `decompose` accept arXiv IDs and links, DOIs prefixed with
`doi:`, DOI links and PDF URLs. Use `--dir` to choose a writable folder.
If you pass an existing folder that contains `raw/paper.pdf`, the tool
reuses it in place unless you specify `--dir`.

For a new paper, `--out` sets the parent folder. The default is `papers/`
in the checkout for an editable install or under `site-packages` for a
wheel. If you set `PAPER_EXTRACT_CORPUS`, the default is that folder or
its `papers/` subfolder if one exists.

The tool tries available LaTeX source first. It reads the PDF if the source
is missing or its build fails. Check the report for fallback warnings. Use `--route pdf`
to skip TeX.

On macOS, TeX tools and agent workers use Seatbelt when available. Linux has
no sandbox by default. Without one, LuaLaTeX and Biber are skipped and agents
can read local files. `doctor` can pass without a sandbox.

For Docker isolation, build the image with `docker build -t paper-extract .`.
Set `PAPER_EXTRACT_SANDBOX=docker` and `PAPER_EXTRACT_DOCKER_IMAGE=paper-extract`
for the host command. This runs TeX tools and Ghostscript in a container
without network access. The main process stays on the host. The image lacks
the Claude and Codex CLIs. To run the whole CLI in Docker, mount a writable
folder and pass its container path to `--dir`.

`run` can call configured chart readers. The optional `decompose` command can
start agents and select readers automatically. These tools can send paper
content to a provider and use your subscription or API credit. `extract`
calls a paid model through OpenRouter.

## How we measured the results

### Reading test

We checked the saved results of the December 8, 2026 reading test
(code version `e9d7e9ea4455`). Both conditions
used Claude Haiku 5.5 at low reasoning effort with no page images. The
agent could open the files it needed. In the compact version it had an index,
sections, tables and figure notes. In the other it had the text from
`pdftotext`.

We summed the input tokens across every turn for each question. The medians
were 66,370.5 for plain text and 8,149.5 for the compact version. Some
questions took much more reading. The means were 83,599 and 37,503.
The scores include 12 questions where the right answer was that the paper
didn't give the information. We used saved review decisions for 22 plain-text
answers and 29 answers from the compact version. They resolved 50 answers
the grader left open and changed one compact answer from wrong to correct.

### Conversion test

Five of 90 selected papers were unavailable. All 85 attempts count toward the
pass rate. No attempt timed out. Each of the 84 papers with a word score has
equal weight, including those that failed. We divided the number of PDF words
accounted for by the total PDF words in each paper.

| Word coverage | Result |
| --- | --- |
| Mean | 99.6606% |
| Median | 99.9755% |
| At least 99% | 78 of 84 (92.86%) |
| At least 99.9% | 54 of 84 (64.29%) |

We applied both thresholds before rounding. The score credits rule exclusions
such as repeated page headers. It cannot establish reading order or numerical
accuracy.

While up to three conversions ran at once, Linux ran out of memory and
stopped processes. The PDF conversion and two Pandoc checks on a different
paper stopped around that time. Timing alone cannot establish the cause.
That second paper failed four other checks. The final 12 attempts ran one at
a time. Both later diagnostic attempts are excluded.

Version IDs appeared on the first page of 60 papers. The other 25 were
inferred. Checksums matched across the rerun. Without a complete set of
checksums from the original downloads, earlier changes cannot be ruled out.

## Planned after release

- Test 30 papers the converter has never seen.
- Repair small errors when the printed page supports the correction.
- Find papers by question, with Exa as one of several search options.
- Check a shared, searchable library for an existing conversion before
  converting a paper again. Readers could contribute openly licensed papers.
  Each conversion would need to pass review before it joined the library.
- Show a full conversion and report review in a tutorial video.

## License

[GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`).
