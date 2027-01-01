# Convert a paper and read the result

[Convert one PDF](#convert-one-pdf) · [Read the files](#read-the-files) · [Interpret the report](#interpret-the-report) ·
[Other inputs](#other-inputs)

## Convert one PDF

Use a trusted PDF with selectable text. Save it as `paper.pdf` in the repository's folder and run the command there. Choose a fresh folder
for each paper. This command turns off two optional parts for one run: configured chart readers, which call an AI model, and Docling, a
formula reader. It needs no subscription. The tokenizer, which counts tokens, may download data on first use. Before working offline, run
one conversion with network access so it can cache that data.

```sh
env -u PAPER_EXTRACT_READER -u PAPER_EXTRACT_READER_2 -u PAPER_EXTRACT_READER_3 \
  PAPER_EXTRACT_DOCLING=off \
  .venv/bin/paper-extract run ./paper.pdf --dir papers/first
```

To try it without a paper of your own, use the [example page](example/README.md) in this repository, `docs/example/paper.pdf`.

Open `papers/first/out/validation_report.md` even on failure. If the run stopped before writing it, check the terminal error.

## Read the files

When the run produces `papers/first/out/index.json`, pass the paper folder to `read`.

```sh
.venv/bin/paper-extract read papers/first --status
.venv/bin/paper-extract read papers/first --index
```

Pick a section from the index. Compare its lines in `papers/first/out/paper.md` with the PDF, including a number and its units. For a
shorter view, open `paper.slim.md` alongside it. It has a one-line pointer in place of each
figure, table, equation and the reference list. If the index lists `fig1`, try
`.venv/bin/paper-extract read papers/first --figure fig1`.

| Option | What it prints |
| --- | --- |
| `--status` | The verdict, word coverage and token counts |
| `--index` | Every section, figure, table and equation, with its size in tokens |
| `--section Results` | The first section whose heading matches |
| `--figure fig1` | The figure's text and the values measured in it |
| `--table 1` | The table as Markdown and CSV |
| `--equation 1` | One equation |
| `--search steel` | Lines that match, with their section |

The files are in `out/`. [The output bundle](../harness/README.md#output-bundle-papersidout) describes each one.

## Interpret the report

- **PASS** means all checks that can fail the run passed. Warnings can remain, and so can symbols the tool could not read, marked `⍰`.
  The report gives their number under **Next step**. It is too high, because it includes the tool's own notes.
- **SCAN** means those checks passed against text from optical character recognition (OCR). Verify the words and numbers against the
  page images.
- **FAIL** means a check failed or a stage stopped. Inspect the listed failures and affected pages before using the output.

The report gives two numbers for word coverage. `exact` measures matches in sequences of eight normalized words. `accounted` also credits local rearrangements and matches in tables,
figures and equations. Rule exclusions such as repeated page headers stay in the total and count as accounted for. Even complete
coverage can hide a number in the wrong column or a wrong unit. Other checks can still fail.

If you see **Markdown check incomplete**, use the PDF and check the named file. The tool stops the check when it sees Pandoc and its
child processes using at least 1 GiB of resident memory. It samples about every 50 milliseconds, so memory use can briefly exceed that
level. An incomplete check prevents a pass. Other stages can use more memory.

Read the [known limits](limits.md) before you rely on a number.

## Other inputs

`decompose` converts a paper like `run` does and then has an AI agent write notes, such as a description of each figure. It
[can cost money](safety.md#what-can-cost-money).

Both `run` and `decompose` accept arXiv IDs and links, DOIs prefixed with `doi:`, DOI links and PDF URLs. Use `--dir` to choose a
writable folder. If you pass an existing folder that contains `raw/paper.pdf`, the tool reuses it in place unless you specify `--dir`.

For a new paper, `--out` sets the parent folder. The default is `papers/` in the checkout for an editable install or under
`site-packages` for a wheel. If you set `PAPER_EXTRACT_CORPUS`, the default is that folder or its `papers/` subfolder if one exists.

The tool tries available LaTeX source first. It reads the PDF if the source is missing or its build fails. Check the report for
fallback warnings. Use `--route pdf` to skip TeX. Building LaTeX source runs code from the paper, so read
[isolation and cost](safety.md) first.
