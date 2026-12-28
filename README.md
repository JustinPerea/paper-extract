# paper-extract

paper-extract turns a research paper into files an AI agent can read without looking at the PDF: one Markdown file with the
whole text, tables as CSV and JSON, equations as plain Unicode, and charts as data. It then checks its own output against the
PDF. The checks look for the paper's words and distinct numbers, excluding the arXiv stamp and recognized running headers and
footers. They also compare the order of sentences and check table rows with numbers in at least two cells. An isolated missing
row can fail the run when the rest of the table lines up with the page. A missing CSV or a layout the checker cannot match
gets a warning. See the report for details.

It takes an arXiv ID or link, a DOI (as `doi:10...` or `https://doi.org/10...`), a PDF link or a PDF on disk. By default, it tries
the paper's LaTeX source when available. If there is no source or the build fails, it reads the PDF. It uses OCR for scans.

By default, `run` uses no language model. If you have configured a chart reader with `PAPER_EXTRACT_READER`, it can call
that reader during conversion. On the PDF route, `pymupdf4llm` uses a local layout model to find the reading order.
If Docling is installed, its formula model can propose LaTeX for equations. Set `PAPER_EXTRACT_DOCLING=off` to skip it.

An agent can add notes about diagrams and symbols and write a one-page overview. The output labels these notes separately
from the paper's own text.

## Install

Tested on macOS with Python 3.12. You need pandoc, poppler, pdflatex and bibtex on your `PATH`.
Tesseract and Ghostscript are optional:

```bash
brew install pandoc poppler tesseract      # tesseract is only needed for scans and image charts
brew install --cask mactex-no-gui          # or any TeX Live with pdflatex and bibtex
brew install ghostscript                   # only needed for papers with EPS figures; 10.08.0 or newer, or a patched Debian or Ubuntu package; older ones have security flaws
```

Then:

```bash
git clone https://github.com/JustinPerea/paper-extract.git
cd paper-extract
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

`constraints.txt` pins the versions used for the test results. Without it, pip can install newer versions or keep older ones
already in the environment. Those versions may read some PDFs differently. `doctor` checks the required tools, including the
PDF layout reader, and ends with `Doctor: PASS` if they are available. Missing optional tools produce warnings.

On Linux, the versions in the `Dockerfile` reproduced the saved text for all 20 test papers. In the container, give `run` a
mounted, writable `--out` folder. The default is inside the installed package.

On Linux there is no sandbox by default, so convert only papers you trust. Without one, papers that need LuaLaTeX (XeLaTeX is
tried instead) or biber are not fully built. With Docker on the computer, `PAPER_EXTRACT_SANDBOX=docker` and
`PAPER_EXTRACT_DOCKER_IMAGE=<image>` (built from the `Dockerfile`) run the LaTeX tools and Ghostscript in a container.
`harness/README.md` has the details.

## Example: "Attention Is All You Need"

**1. Convert it.** This downloads the paper from arXiv on the first run.

```bash
.venv/bin/paper-extract run 1706.03762
```

The command ends with a summary in this format, followed by an explanation and the path to the report.

```text
Summary: <verdict> | accounted=<percent>% exact=<percent>% | route=<route> | missing_agent_files=<count> | bundle=<path>
```

Check the verdict first. `PASS` means every check that can fail the run passed. A run can account for every word and
still fail another check. For example, a saved note might point to the wrong footnote. Section 4c lists the note and
the destination to check.

`missing_agent_files` counts optional notes. On the LaTeX route, five figures and five displays without notes,
plus a missing header and overview, give a count of 12.

**2. Read it.** Open `papers/1706.03762/out/paper.md`, or let an agent load only what it needs. `papers/` is in the cloned
repository, whatever folder you start from; `PAPER_EXTRACT_CORPUS` names another place.

```bash
.venv/bin/paper-extract read papers/1706.03762 --index               # sections and objects, with token counts
.venv/bin/paper-extract read papers/1706.03762 --table 2             # one table, as Markdown and CSV
.venv/bin/paper-extract read papers/1706.03762 --equation 1
.venv/bin/paper-extract read papers/1706.03762 --figure 5            # figure text and any saved data
.venv/bin/paper-extract read papers/1706.03762 --search warmup_steps
```

**3. Let an agent write the notes (optional).** This starts an agent command-line tool you already have (`droid`, `claude` or
`codex`), gives it the list of missing files, and checks the paper again after each round, for at most 3 rounds (`--max-rounds`).
`--agent` picks the tool. Before it writes notes, `decompose` can use installed `claude` and `codex` tools to read chart images.
`--no-auto-readers` skips automatic selection. Readers you have set with `PAPER_EXTRACT_READER`, `PAPER_EXTRACT_READER_2`
or `PAPER_EXTRACT_READER_3` can still run. Agents and model readers use your own subscription or key. Without a sandbox,
the agent can read the files on your computer.

```bash
.venv/bin/paper-extract decompose 1706.03762
```

**Other commands and options**

- `worklist <paper folder>` lists the missing notes and the problems the checks found.
- `extract <paper folder> ... --cols "Label:Description"` makes a table of facts across converted papers, with quotes. It calls a
  paid model and needs an OpenRouter key in `OPENROUTER_API_KEY`.
- `run --out <folder>` sets the folder that holds the papers, and `--dir <folder>` the folder of this one paper.
- `run --route pdf` reads the PDF directly. `run --route tex` tries LaTeX if the source is present and uses the PDF if it is absent.
- `run --ocr force` forces the initial OCR pass on the PDF route. `run --ocr off` skips that pass. The converter can still use
  OCR if the PDF has too little text.

## What you get

Everything is in `papers/<id>/out/`:

| File | What it is |
|---|---|
| `paper.md` | The whole paper in reading order |
| `paper.slim.md` | A shorter version: figures, tables, equation notes and references are one-line pointers to `parts/` |
| `parts/` | The pieces those pointers lead to, one Markdown file each |
| `index.json` | Where each section and object starts and its token count; the PDF page of each label of a paper with LaTeX source, and the labels whose page is not certain, with the reason |
| `tables/` | Each table as CSV and JSON |
| `figures/` | Each figure as an image, with data an agent curated as JSON |
| `charts/` | The values measured in each chart, as CSV and JSON. Each value says how it was obtained: from the drawing, from pixels, or read by a model |
| `equations.json`, `references.json` | Every display equation and reference |
| `validation_report.md` | The checks: what passed, what did not, and which numbers in the notes could not be traced to the paper |

The report starts with one of three verdicts. `PASS`: the text matches the PDF. `SCAN`: the checks passed, but the paper is a
scan, so they compared the output with OCR, not with the page. `FAIL`: the reasons follow. The commands print `MISSING` when
there is no report, and `UNKNOWN` when they find no verdict in it.

If you see **Markdown check incomplete**, use the PDF. The short report names the file Pandoc could not finish checking
and explains why. A memory stop can occur even when the word count matches the PDF.

## Known limits

- **Read the notes critically.** A saved note can fail validation if its file, figure, footnote or page reference no longer
  matches the conversion. Section 4c of the report tells you where to look. Other numbers without support get a warning.
  The checks can miss a wrong description or a reference expressed in unfamiliar words.
- **Some errors in the paper's text pass too.** A Greek letter in place of a Latin one, or a digit moved from a subscript to a
  superscript, is not noticed. `harness/README.md` ("What accounting cannot see") has the measured rates.
- **A scan is only as good as its OCR** until somebody corrects it from the page images.
- **Charts:** in vector drawings, line, bar (also stacked and horizontal) and scatter charts, bands and histograms are measured. Pie charts, the boxes of box plots, violins, heat maps and surfaces are not.
  In charts stored as images, only lines and markers are measured, and upright bars whose printed value agrees; bands, horizontal bars and logarithmic axes are not.
  Check the `note` beside each value and the warnings beside each range in `read --figure`. Two points can lie on different curves, and a line can follow the other y axis.
  A sideways drawing can give accurate tick readings with x and y reversed. When you see **Unverified axes and values**,
  compare the image and both axes with the printed page. The export keeps the coordinates of the stored drawing.
  A text `PASS` does not verify any chart value. Check the printed axis and series before relying on a number, even one without a warning.
  A pgfplots table marked **unverified** can combine several axes or show only the first y at a repeated x.
  Check the panel labels and use the generated `figures/figN.json` for the typed pairs in source order.
- **PDFs without LaTeX source** lose the layout of formulas inside sentences. Some fonts hide their characters; those are
  printed as `⍰` until an agent labels them.
- **Results depend on versions.** Another version of PyMuPDF or Tesseract may split words or lines differently.
- **There is no license yet,** so this code is not open for reuse.

## Where to go next

- `harness/README.md`: how each stage works, the agent files, and how to read the validation report.
- `AGENTS.md`: rules and commands for an agent working on this code.
- The manuscript and its measurements are separate from this checkout.
- The full test suite needs a separate collection of 20 converted papers.
