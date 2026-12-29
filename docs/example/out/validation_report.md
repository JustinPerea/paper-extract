# Validation report

**Verdict: PASS** (every check below that can fail the run passed)

## In plain words

Every word and number that the PDF prints was found in paper.md, and paper.md has no other ones in its running text. You can use it. The checks do not see a wrong letter or sign inside a formula, a wrong bracket or punctuation mark, text or a table that was moved past a figure, or a wrong description of a figure. Compare a formula with the PDF before you calculate with it.

**Next step:** 1 figure has no description yet, only the words printed in it. `paper-extract decompose papers/example` lets an AI agent write what they show. Leave it out if you only need the text and the tables.

**Warnings** (do not fail the run):

- agent files not written yet: ['equations/eq1.md', 'figures/fig1.md', 'header.md', 'overview.md'] (the run can pass without them, but the extraction is not finished; see the README's agent-file table)

Route: PDF text layer (no TeX source). Equation LaTeX engine: disabled (PAPER_EXTRACT_DOCLING=off).

## 1. Text accounting

- PDF words: 210 (of which 0 excluded by rule); paper.md words used as evidence: 401 (overview, figure transcriptions, extraction explanations and extraction notes not counted)
- Footnote/affiliation marks dropped from the PDF text before matching: 0 (raised digits/symbols in the text font, note numbers that start footnote lines, and raised note letters); paper.md's `[^N]` marks are dropped too
- Words hyphenated across a column, page or footnote break, joined: 0
- Passages the PDF prints more often than paper.md holds them: 0 copies not lined up with their neighbouring words, checked like any other run
- Exact 8-gram coverage (strictest view): **94.29%**
- Accounted for: **100.00%**

| Status | Words | Share |
|---|---:|---:|
| exact 8-gram match | 198 | 94.29% |
| same words, reordered in place | 0 | 0.00% |
| same words, split at a page, column or footnote break | 0 | 0.00% |
| \underbrace/\overbrace pieces, which extract as "z" | 0 | 0.00% |
| symbols that TeX's fonts extract as letters (∫ as "Z", ↦ as "7") | 0 | 0.00% |
| figure text → transcription / figure JSON | 1 | 0.48% |
| table text → Markdown table | 0 | 0.00% |
| equation glyphs → equation block | 0 | 0.00% |
| title block → header | 11 | 5.24% |
| unaccounted | 0 | 0.00% |

Numbers alone in the page margin excluded (1; page numbers and line numbers): 1 (p1)

Unaccounted runs (0):


- Body-prose exact 8-gram precision (output -> PDF): **100.00%** (115/115 prose tokens); runs with words the PDF does not print there (body, captions, notes, references): 0

- Title block: 10 of its 10 lines stand in paper.md as the program writes them. The lines # and **Authors:** come from the data of the PDF file, not from the page; that data names no author

- Sentence by sentence: 154 of the 154 words of the paper in paper.md, its front matter included, stand in the PDF as whole sentences or lines; 9 short ones were compared with their signs too

- Numbers by their place: 18 times a number of a sentence stands between the same words in the PDF and in paper.md; 0 times it is another one

- Signs: at 8 places the PDF or paper.md has one of %‰=≠<>≤≥+±∓×≈≡∼°√∞/·≃≅≲≳≪≫∝ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡ΢ΣΤΥΦΧΨΩΪΫάέήίΰαβγδεζηθικλμνξοπρςστυφχψω or a minus sign between words that both have; they differ at 0. Signs in formulas that are cut into words in another way are not compared

- Raised and lowered characters: 1 compared at the same word; 0 are other ones

- Numbers that the PDF prints nowhere beside the same letters, also inside formulas: 0

- Words in a row: at 0 places paper.md and the PDF have other words between the same neighbours, or cut them in another way; 0 of them are differences. 0 more places were not compared (formulas, page breaks, floats)

- Paragraphs that the PDF prints right behind each other: 0; 0 of them have another one behind them in paper.md

- Sentences: for 8 the PDF shows which one follows; 0 have another one behind them in paper.md

- The title is printed in the PDF or stands in raw/metadata.json

- Captions, headings, notes and references that stand at the wrong place: 0

- Passages of eight words or more that paper.md has more often than the PDF: 0

## 2. Numbers

- distinct numeric tokens in PDF: 18; missing from output: 0; signed negatives: 0 (missing sign: 0)
- table CSV/Markdown number multiplicity: OK
- table cells, CSV against Markdown: OK
- table rows found on the page with their numbers in the published order: 3/3

## 3. Structure

- figures: 1/1 OK
- tables: 1/1 OK
- numbered equations: 1/1 OK
- unnumbered equations: 0/0 OK
- prompts: 0/0 OK
- references: 0/0 OK
- agent-written files published word for word in paper.md: 0/0 OK
- leftover placeholders: 0 []
- leftover latex commands: 0 []
- leftover unresolved refs: 0 []
- leftover html comments: 0 []
- leftover symbol names as superscripts: 0 []
- HTML, pictures and links in the finished files that the converter did not write, by pandoc's reading: 0 OK
- bibliography entries cited in text: 0/0

## 3b. Slim view and index

- expanding every pointer in paper.slim.md reproduces paper.md exactly: OK
- index.json: 4 sections, 3 objects; ranges that do not start at their heading/object: 0
- tokens (o200k_base): paper.md 757, paper.slim.md 660

## 4. Claim re-computation

- none (no `agent/claims.json`)

## 4b. Numbers the agent wrote

- none

## 5. Meaning checks (agent-written content vs source)

### Equations (Unicode block vs LaTeX)

- eq1: automatic rendering (no agent block) — skipped

### Chart data (JSON ↔ vector markers ↔ transcription)

- none

### Figure text (every printed line appears verbatim in the transcription)

- Figure 1: skipped (no agent transcription)

### Figure-note peak/extremum audit (calibrated vector charts)

- no peak/extremum prose claims on calibrated vector charts


## 5b. Values measured in charts

1 of 1 figures have measured values in `out/charts/`. They are measurements, not text of the paper.
- Figure 1: `charts/fig1.csv` and `.json`; 1 panel; 42 values (42 from the drawing); 21 points have two rows, as a vertex of a line and as a mark (same_point)
