# What a smaller TeX gives, 24 December 2026

The 20 test papers were converted as a new user would convert them: only the PDF and the LaTeX source, no `agent/` files, no Docling. Ubuntu 24.04 with
pandoc 3.7.0.2, poppler 25.08.0, Tesseract 5.5.1, Python packages from `constraints.txt`. Twelve papers have LaTeX source; the other eight never use TeX.

| | (a) No TeX | (b) TeX Live's basic scheme and 84 packages | Full TeX Live or MacTeX |
|---|---:|---:|---:|
| Download | 0 | 41 MB (247 MB with documentation and sources) | 1.5 GB (4.8 GB with documentation and sources); MacTeX 6.9 GB |
| On disk | 0 | 220 MB | not measured |
| Papers with LaTeX source that build | 0 of 12, all read from the PDF | 12 of 12 | 12 of 12 |
| `PASS` among those 12 | 4 | 12 | 12 (measured with their `agent/` files) |
| Numbers in table cells that reach the right table file | 71% (4,240 of 5,958) | the reference | |
| Tables with the same number of rows and columns | 25 of 85 | the reference | |
| Displayed equations with LaTeX | 0 of 295 | 295 | |
| Equation numbers found | 156 of 266 | 266 | |
| Figures and subfigures found | 85 of 132 | 132 | |
| Labels in the LaTeX with a page in the PDF | none are read | 634 of 637 | 634 of 637 |
| Entries in the reference list file | 512 of 690 | 690 | |
| The eight papers without LaTeX source | 6 `PASS`, 2 `FAIL` | the same | the same |

- **How sizes were counted.** The two TeX Live columns are the sums of the compressed packages for Linux in the final 2024 repository. MacTeX is `mactex-20260324.pkg`.
  Its small sister, `BasicTeX.pkg`, is 140 MB and was not tried.
- **The text survives without TeX.** In the eight papers that fail, 5 to 31 words of 10,000 to 25,000 are unaccounted for. What gets lost is structure: table columns, equation
  numbers, subfigures and single references.
- **A `PASS` without TeX can still lack tables.** 1512.03385 passes with 89 of its 586 table numbers in the table files. Its report warns that nine tables have no CSV and names them. Nothing
  warns when a table has other rows or columns than the LaTeX gives it.
- **Characters.** The small set-up has no `cm-super`, so our build borrows shapes for some fonts, which changes no text and no page.
- **Without TeX:** `PASS` for 1512.03385, 1706.03762, 2611.34624 and 2612.04545. `FAIL` for 1810.04805, 2001.08361, 2305.18290, 2611.31334, 2611.34234, 2611.34722, 2611.34867 and
  2612.07908.
- **The two failures among the other eight** have nothing to do with TeX. 1602.03837 loses three words until its agent files are there. `hubble-1929` needs `--ocr force`; with it the
  verdict is `SCAN`.
- **A missing BibTeX style** does not stop the build. Without `econ-bst`, 2611.34234 builds, loses its reference list and fails with 94% of its words. When this was measured only
  `build/b.log` said why; since then the report names the style, and how to find its package.
- **The list fits these 12 papers.** It was found by building them, reading which file was missing, and adding its package until nothing was missing. Another paper can need another
  package, and then it is read from its PDF, with a warning. XeLaTeX and biber are not in it, because none of the 12 needs them.

The set-up of column (b), after installing TeX Live with `scheme-basic`:

```bash
tlmgr install adjustbox algorithm2e appendix booktabs boxhandler cancel caption changepage cleveref cmap courier csquotes datetime \
  dirtytalk econ-bst enumitem environ eurosym extsizes float fmtcount fontaxes footmisc fvextra helvetic ifmtarg \
  ifoddpage lastpage lineno lipsum listings listingsutf8 makecell mathpazo mathtools mdframed mhchem microtype moresize \
  multirow needspace newfloat newtx palatino pbox pdfcol pdflscape pgf pgfplots placeins preprint ragged2e relsize \
  revtex setspace shipunov soul stackengine sttools subfiles tablefootnote tabulary tcolorbox textcase threeparttable \
  tikz-qtree tikzfill times titlesec titling txfonts units upquote wrapfig xcharter xcolor xfrac xifthen xkeyval xpatch \
  xstring xurl zlmtt zref
```
