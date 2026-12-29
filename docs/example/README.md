# Example page

[`paper.pdf`](paper.pdf) is one page we made up for the README, with its [LaTeX](paper.tex). Its chart and table show how fast tea cools in
three cups. The measurements are invented. The command below gets only the PDF.

[`out/`](out/) holds what this command wrote, unedited except that the report's folder path is shortened to `papers/example`:

```sh
env -u PAPER_EXTRACT_READER -u PAPER_EXTRACT_READER_2 -u PAPER_EXTRACT_READER_3 \
  PAPER_EXTRACT_DOCLING=off \
  .venv/bin/paper-extract run docs/example/paper.pdf --dir papers/example
```

The settings in front of the command turn off two optional parts: chart readers, which call an AI model, and Docling, a formula reader.

- [`paper.md`](out/paper.md), the whole page as Markdown
- [`index.json`](out/index.json), the list of sections, figures, tables and equations that an agent reads first
- [`charts/fig1.csv`](out/charts/fig1.csv), the values measured in the chart. We drew the steel cup at 68 °C after 60 minutes, and the file has 67.999978.
- [`tables/table01.csv`](out/tables/table01.csv), the table
- [`validation_report.md`](out/validation_report.md), the checks. The verdict is `PASS`.

The pictures in the README are drawn from these files by [`draw.py`](../assets/draw.py).
