# paper-extract

paper-extract turns a research paper into files an AI agent can read without looking at the PDF: one Markdown file with the
whole text, tables as CSV and JSON, equations as plain Unicode, and charts as data. It then checks its own output against the
PDF. Every word the PDF prints must be found in the output, every number must appear, and every table row must match the page.
If something is missing, or was added, the run fails and the report says where.

It takes an arXiv id or link, a DOI, a PDF link or a PDF on disk. When arXiv has the paper's LaTeX source it converts that.
Otherwise it reads the PDF's own text. Scanned papers are read with OCR.

The conversion uses no language model. (For a PDF without LaTeX source, a small layout model that runs on your computer finds
the reading order.) An agent can then add what a program cannot write: what a diagram shows, what each symbol means, and a
one-page overview. Those notes are labelled as notes, never as the paper's text.

## Install

Tested on macOS with Python 3.12. You need four tools on your `PATH`:

```bash
brew install pandoc poppler tesseract      # tesseract is only needed for scans and image charts
brew install --cask mactex-no-gui          # or any TeX Live with pdflatex and bibtex
brew install ghostscript                   # only needed for papers with EPS figures; 10.08.0 or newer, older ones have security flaws
```

Then:

```bash
git clone https://github.com/JustinPerea/paper-extract.git
cd paper-extract
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

`constraints.txt` holds the versions the results were made with. Leave it out and pip takes newer ones, which may read some
PDFs differently. `doctor` lists every tool it looks for and ends with `Doctor: PASS` when the required ones are there. A
missing optional tool is only a warning. On Linux, use the `Dockerfile`: its versions give the saved text for all 20 test papers.
There is no sandbox on Linux yet, so convert only papers you trust. Papers that need LuaLaTeX (XeLaTeX is tried instead) or biber are not fully built there.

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

**2. Read it.** Open `papers/1706.03762/out/paper.md`, or let an agent load only what it needs:

```bash
.venv/bin/paper-extract read papers/1706.03762 --index               # sections and objects, with token counts
.venv/bin/paper-extract read papers/1706.03762 --table 2             # one table, as Markdown and CSV
.venv/bin/paper-extract read papers/1706.03762 --equation 1
.venv/bin/paper-extract read papers/1706.03762 --figure 5            # figure text and any saved data
.venv/bin/paper-extract read papers/1706.03762 --search warmup_steps
```

**3. Let an agent write the notes (optional).** This starts an agent command-line tool you already have (`droid`, `claude` or
`codex`), gives it the list of missing files, and checks the paper again after each round. It uses your own subscription or
key.

```bash
.venv/bin/paper-extract decompose 1706.03762
```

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
scan, so they compared the output with OCR, not with the page. `FAIL`: the reasons follow.

## Known limits

- **Read the notes critically.** A saved note can fail validation if its file, figure, footnote or page reference no longer
  matches the conversion. Section 4c of the report tells you where to look. Other numbers without support get a warning.
  The checks can miss a wrong description or a reference expressed in unfamiliar words.
- **Some errors in the paper's text pass too.** A Greek letter in place of a Latin one, or a digit moved from a subscript to a
  superscript, is not noticed. `harness/README.md` ("What accounting cannot see") has the measured rates.
- **A scan is only as good as its OCR** until somebody corrects it from the page images.
- **Charts:** line, bar (also stacked and horizontal) and scatter charts, bands and histograms are measured. Pie charts, the boxes of box plots, violins, heat maps and surfaces are not.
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
- The separate manuscript source contains the measurements. The compiled manuscript is withheld.
- The full test suite needs a separate set of 20 converted papers.
