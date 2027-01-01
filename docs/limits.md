# Known limits

A `PASS` covers only the checks the tool can make. Whatever the verdict, compare the quotes and values you use with the page image.

- **Tables.** The PDF reader saves recognized grids as CSV. Other tables may remain as text. Tables extracted from LaTeX come in CSV and
  JSON. The row check needs numbers in at least two cells per row. Inspect rows that could not be aligned and verify their column
  headings, signs and units.
  Section 3 of the validation report compares the number of table headings in `paper.md` with the number of tables in the
  conversion manifest. That count can say `OK` in a `FAIL` report. `read --table` can succeed yet show another table’s rows
  or no rows. Compare the requested table’s caption and rows with the PDF.
  Check numbers near the page edge against the PDF. In a one-page table with one number per row, the checker can
  mistake a value for a page or line number and give a wrong value a `PASS`.
  Compare each row’s label and numbers with the PDF, even if the row matched. The checker can miss a swap when a table footer,
  a nearby figure legend or at least two other rows show the numbers in that order. It can mistake digits in a label for data
  or accept `2A` for `A2`. It can also miss a word moved from the first value cell into the row label.
  When two rows share a label, a swap can get a `PASS` if the other row shows the numbers in that order, even when the
  blank cells are in different columns.
  The checker does not compare the label or the columns of a row with a merged cell. If two such rows have their values
  swapped, the paper can still get a `PASS`.
  If two tables on one page share headings and row labels, it can miss values swapped between them. This can also happen
  when the first table continues from the previous page.
  The row check can accept a number from a nearby note in place of a blank cell.
- **Charts.** Check chart values even when the text passes. The tool can measure some horizontal and stacked bars in vector drawings. For
  a bar measured from pixels, the chart table requires a matching printed value. Look for CSV and JSON files and check the legend and both
  scales. A line can be assigned to the wrong axis or series. A rotated drawing can swap x and y. Inspect `y_axis` (the left or the right
  scale), `note` (what stays doubtful) and `panel_left_out` in `out/charts/`. If a table is marked **unverified**, check panel labels and repeated x values against the drawing.
  If the vector chart reader stops with an error while `run` compares the PDF with LaTeX, the PDF can still get a `PASS`
  without the report mentioning that error.
- **Equations.** PDFs can lose inline formula layout or show `⍰` for a missing symbol. Check signs, subscripts, exponents and
  similar-looking letters in `out/equations.json` against the page or crops in `out/equations/`.
  A `PASS` can hide scrambled math inside sentences when the PDF itself stores the characters in the wrong order, because the
  checks compare with that stored text, or when the tool misplaces parts of a fraction. We found
  [20 such places in two papers that passed](results.md#papers-that-passed). We have not looked for this in the 3 unseen papers that passed.
  A paper with `⍰` in its text can also get a `PASS`. Look each one up on the page. The number of symbols under **Next step** in the
  report is too high, because it also counts the `⍰` signs in the tool's own notes at the top of `paper.md`.
- **Pandoc 3.15.** If the heading of a main section has a line break in the LaTeX source, `paper.md` shows it without
  `##`, and the section is missing from `index.json`. Its text is still in `paper.md`, but the report can say `PASS`.
  Compare the section list with the paper. The heading comes out right with Pandoc 3.7.0.2. We have not tested the
  versions in between.
- **Scans and notes.** OCR can misread a digit. A saved note, which an agent wrote about a figure or table, can describe the wrong figure
  even if the figure it names exists. Check both against the page.
- **Words.** Even complete word coverage can hide a number in the wrong column or a wrong unit.
  The PDF’s text layer can contain a period where the page shows `>`. A raised digit can become a footnote reference.
  Margin numbers can appear inside a quote, and a line-break hyphen can remain inside a word.
  Check the page even when a `FAIL` report says it found everything else.
  If a number appears in several rows, the report can show complete word coverage and `PASS` even when one copy changed.
  Check each row the report says it could not verify.
  [Interpret the report](use.md#interpret-the-report) explains the two coverage numbers.
- **Interrupted checks.** If the checker exits with an error just after saving a `PASS` report, `run` can still return success when it
  chooses the PDF over LaTeX. Even with the PDF alone, `decompose --skip-agent` can return success while its JSON shows a nonzero
  `exit_code`. Repeat an interrupted check before relying on the report.
- **Memory.** The Markdown check stops at about 1 GiB, and the paper then can't pass. Other stages can use more.
- **Isolation and cost.** Linux has no sandbox by default. If a report suggests `decompose`, running it can send
  paper content to a provider and use subscription or API credit. An agent should ask you first.
  See [isolation and cost](safety.md).
