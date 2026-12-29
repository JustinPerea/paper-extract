# Known limits

A `PASS` covers the checks the tool can make. These are the places where a wrong value can still get through.

- **Tables.** The PDF reader saves recognized grids as CSV. Other tables may remain as text. Tables extracted from LaTeX come in CSV and
  JSON. The row check needs numbers in at least two cells per row. Inspect rows that could not be aligned and verify their column
  headings, signs and units.
  The checker can mark a row with swapped numbers as a match if two or more other rows show the same numbers in that order.
  Compare each of those rows with the PDF, including its label.
  The checker can mistake numbers in the label column for data and miss a swap.
  If two tables on one page share headings and row labels, it can miss values swapped between them.
- **Charts.** Check chart values even when the text passes. The tool can measure some horizontal and stacked bars in vector drawings. For
  a bar measured from pixels, the chart table requires a matching printed value. Look for CSV and JSON files and check the legend and both
  scales. A line can be assigned to the wrong axis or series. A rotated drawing can swap x and y. Inspect `y_axis` (the left or the right
  scale), `note` (what stays doubtful) and `panel_left_out` in `out/charts/`. If a table is marked **unverified**, check panel labels and repeated x values against the drawing.
- **Equations.** PDFs can lose inline formula layout or show `⍰` for a missing symbol. Check signs, subscripts, exponents and
  similar-looking letters in `out/equations.json` against the page or crops in `out/equations/`.
- **Scans and notes.** OCR can misread a digit. A saved note, which an agent wrote about a figure or table, can describe the wrong figure
  even if the figure it names exists. Check both against the page.
- **Words.** Even complete word coverage can hide a number in the wrong column or a wrong unit.
  [Interpret the report](use.md#interpret-the-report) explains the two coverage numbers.
- **Interrupted checks.** If the checker exits with an error just after saving a `PASS` report, `run` can still return success when it
  chooses the PDF over LaTeX. Even with the PDF alone, `decompose --skip-agent` can return success while its JSON shows a nonzero
  `exit_code`. Repeat an interrupted check before relying on the report.
- **Memory.** The Markdown check stops at about 1 GiB, and the paper then can't pass. Other stages can use more.
- **Isolation.** Linux has no sandbox by default. See [isolation and cost](safety.md).
