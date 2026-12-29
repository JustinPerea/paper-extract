# Install from source

Use Python 3.12 or newer. `doctor` requires Pandoc with `--sandbox` support, Poppler and TeX Live with `pdflatex` and `bibtex` on your
`PATH`. `doctor` is the command that checks the setup. On macOS with Homebrew, run

```sh
brew install python@3.12 pandoc poppler
brew install --cask mactex-no-gui
```

The [Dockerfile](../Dockerfile) lists the Debian packages and the Pandoc release we use on Linux. Debian's own Pandoc package is too old.

On macOS or Linux, clone the repository and install from source.

```sh
git clone https://github.com/JustinPerea/paper-extract
cd paper-extract
python3.12 -m venv .venv
.venv/bin/pip install -e . -c constraints.txt
.venv/bin/paper-extract doctor
```

Look for `Doctor: PASS` and read the warnings. Keep the version pins in `constraints.txt` because updates can change reading order. The
base install includes `pymupdf4llm` for PDF layout and `psutil`, which measures the memory of the Markdown check. `doctor` checks both.
The optional `pdf-layout` extra adds Docling, a formula reader, and nothing else.

Install Tesseract for scans and image labels or Ghostscript for EPS figures. On macOS, use `brew install tesseract` or
`brew install ghostscript`. Resolve Ghostscript warnings before converting EPS files.

## Without TeX

TeX is the largest download. If you only want to convert PDF files, you can start without it. `doctor` then ends with `Doctor: FAIL` and
names `pdflatex` and `bibtex`. We converted the [example page](example/README.md) that way and it passed. Papers with LaTeX source
are read from their PDF instead, and fewer of them pass. `doctor` prints how many in our test.

Next: [convert a paper](use.md).
