# How right are the chart values? 25 and 26 December 2026

> `random_charts_2026-12-26.md` corrects this file where it was wrong (plots with two axes, `shared_y`, the first count of lost marks) and has the numbers of the later code. The text below stays as it was.

Charts of known random data were drawn, measured with the code of this repository and compared with the data, row by row. A value is right when it lies within
0.35 points of the place where the drawing has it, and when its category, base line, error bar, series name and axis labels are right too. **What counts is a
wrong value without a note.** A value with a note, and a mark that the JSON names as left out, are allowed. Linux, matplotlib 3.11.2, TeX Live (pgfplots), gnuplot,
R, seaborn 0.13.2 and ReportLab 5.2.0.

## Drawings, before and after

The same 1,200 charts (seeds 200000 and up: 900 matplotlib, 100 each of pgfplots, gnuplot and R; 255,025 marks), with the code of `732b512` and with that of `2570972`. In this table any note at
the row, and any word in the JSON about the figure, counts as "with a note" and "with a word"; the section after it is stricter.

| | `732b512` | `2570972` |
|---|---:|---:|
| right, no note | 71,510 | 129,884 |
| right, with a note | 6,656 | 64,023 |
| wrong, with a note | 4,698 | 2,771 |
| **wrong, no note** | **130,348** | **0** |
| wrong series name | 3,895 | 0 |
| wrong axis label | 109 | 0 |
| marks missing, and the JSON has no word about the figure | 85,320 | 2 (both found and repaired, see "Lost marks") |

These charts showed faults that were then repaired (5 values and 7 names in two charts, after the fourth review). The honest number is that of seeds nobody had used:

| Charts | Seeds | Charts | Values without a note | Wrong without a note |
|---|---|---:|---:|---|
| matplotlib, pgfplots, gnuplot, R | 300000 | 1,300 | 133,813 | 0 values, 6 rows with a wrong name in one chart (repaired since) |
| the same | 331000 to 334000 | 1,220 | 119,194 | 0 |
| the same | 341000 to 343000 | 885 | 87,639 | 0 |
| all of these and the 26 families, code of `2570972` | 351000 | 350 | 21,666 | 0 |
| 26 families, matplotlib, seaborn, ReportLab | 500000 | 520 | 9,428 | 22 values in three charts: bars of one colour in groups (repaired since) |
| the same | 510000, 520000, 531000, 532000 | 2,496 | 44,802 | 0 |

### Does the CSV speak of what is missing? (26 December 2026, code of `6bddcbd`)

`random_charts.py` now asks two more questions. For each missing mark: does what a reader of the CSV sees about **the same plot** speak of **the same kind of mark**, or give the reason why the whole plot has no
values? And for each error bar that is drawn: does its point have both ends, or a word about it? The 1,220 charts of seeds 331000 to 334000. They were used while the faults below were repaired, so they are no
test with new charts:

| | |
|---|---:|
| marks drawn | 213,732 |
| missing, and the CSV or the report says so for this plot and kind | 41,404 |
| missing, and not said | 2,150 |
| error bars drawn at measured points | 15,822 |
| without both ends, and said | 545 |
| without both ends, and not said | 0 |
| rows without a note that are wrong | 0 |
| rows with a note that are wrong | 3,037 |

The 2,150: 1,208 belong to seven figures whose text is drawn as shapes. They have no values at all, with that reason, and the output does not say how many plots the figure has. 781 stand in two figures
whose plots are 2 and 10 points wide; no plot, or a wrong one, was found there. 112 are corners of the outline of histograms that are given as bars. The last 49 are single marks, 1 to 7 in a chart. Seven charts were looked at: gnuplot had left out marks at the upper edge
and drawn only their error bars, which the CSV names; in `r332011` two crosses are drawn and lost without a word. The others were not looked at.

This question found faults that the weaker one had hidden, all repaired with a test each: filled circles of two arcs (gnuplot), squares with error bars whose caps are as wide as they are, open marks with a
text printed over a few of them, and a bar as high as the plot. On these 1,220 charts about 2,200 more rows are right without a note.

Whether the note on a wrong row names the actual fault was not measured.

### Lost marks

The two marks of the table above that were missing without a word stood in one chart, `m200000`: the point of "Pike" at x = 2,324,782.322, y = 6.016, and the point of "lambda 0.1" at x = 2,322,389.333, y =
5.0018. The white rectangle under the whole figure was taken for the frame of a legend, and these two points for its symbols. A rectangle that holds a plot is no such frame any more, and none of the 1,463 marks of the chart
is missing.

### By kind of chart (the 1,200 charts, code of `2570972`, the weak count)

| Kind | right | with a note | left out, named |
|---|---:|---:|---:|
| lines | 45,653 | 20,936 | 18,586 |
| scatter | 32,443 | 21,306 | 13,402 |
| several kinds in one plot | 16,803 | 11,898 | 7,501 |
| lines with bands | 10,528 | 4,277 | 2,550 |
| points and lines with error bars | 16,819 | 5,395 | 3,932 |
| steps | 2,084 | 1,226 | 1,228 |
| histograms | 726 | 233 | 613 |
| bars: single, grouped, stacked, lying, broken axis | 2,674 | 1,063 | 551 |
| arrows and stems | 1,818 | 355 | 165 |
| lines stored as outlines | 10 | 53 | 9,254 |
| heat maps | 326, of lines drawn over them | 52 | all cells, and 72 |
| matplotlib with its text drawn as shapes (51 charts) | none | none | all |

## Images

200 PNG charts (seeds 310000 and up): 113 give values, 7,058 of them, and 3,088 (44%) are wrong. In an earlier set of 230 it was 38%. **Every value from an image has a
note** that says so. Bars in images were wrong more often than right and are no longer published, only counted; images give no values where a heat map, a factor or raised digits
of a power make the scale doubtful. In 2 of the 200 charts a plot of the image was not found, and only the general remark in `exactness` says that this can happen.

## The independent trial (chart branch)

**Correction of 26 December 2026.** The first form of this section, for the code of `8f65c75`, reported 0 charts with something wrong or missing without a word. It counted any note at
the row and any word in the JSON as a warning. That was not justified. An independent reader compared 24 of the charts and all 40 small drawings with the outputs and found that a note about two
printed numbers, or a count of strokes, had stood in for lost error bars, box plots, line points and names. The table below keeps that count for comparison only. The numbers after it come from the unchanged first grader, issue by
issue, for the code of `6bddcbd`; run again with `9884a5e`, the last change of the chart code, they are the same.

### The charts, as its unchanged graders count them

5,096 charts (seeds 410000 to 1170000), generator and graders of the recorded chart revision (unmapped here):

| | `815cb1c` | `8f65c75` | `6bddcbd` | *`8f65c75`, any note counted as a warning (withdrawn)* |
|---|---:|---:|---:|---:|
| correct | 1,353 | 3,751 | 4,207 | *3,887* |
| omitted, warned | 392 | 366 | 366 | *1,013* |
| omitted, silent | 565 | 647 | 174 | *0* |
| wrong, warned | 15 | 0 | 0 | *196* |
| wrong, silent | 2,771 | 332 | 349 | *0* |

The 647 of `8f65c75` were 392 charts with lost level error bars, 174 box plots, 173 with missing names, 11 with bars without a place and 6 with lost line points (a chart is counted once). The 349 "wrong,
silent" are 196 twin plots with a warning in other words than the grader knows, 71 diamonds and 82 charts of grouped bars, all explained below; 17 of these charts were "omitted" before, because
their hatched bars had no names.

Both graders agree on all of them. Two more batches of 624 charts (seeds 1290000 and 1400000; seen before, so not new): 1,018 correct, 97 omitted and warned, 38 omitted "silent", 95 "wrong".

**2,771 and 2,793.** Our first table gave 2,793 for the old code and the author 2,771. The difference came from the font. This computer has a `matplotlibrc` that sets another font, so 23 of the
5,096 charts were placed differently: 21 logarithmic axes whose last number snapped to another mark, one chart of overlapping lines and one of grouped bars. Drawn again with matplotlib's
own settings, all 5,096 outcomes are the author's: 1,353, 392, 565, 15 and 2,771. `draw_charts_wide.py` now ignores such a file.

### The same charts issue by issue (`6bddcbd`)

The charts hold 63,382 points, 33,088 ends of error bars, 9,173 bars, 3,306 edges of bins, 828 box plots with five numbers each, 333 outliers and 5,897 cells of heat maps. What the first grader still reports, and
which output speaks of exactly that:

| Issue | Number | CSV | JSON | `read --figure` | report, 5b |
|---|---:|---:|---:|---:|---:|
| numbers of box plots (median, quartiles, whiskers) in charts with a CSV | 3,785 | 3,785 | 3,785 | 3,785 | 3,785 |
| numbers of box plots in charts without any value | 355 | no file | no file | 355 | 355 |
| cells of heat maps | 5,897 | no file | no file | 5,897 | 5,897 |
| points of charts without values (offsets such as `×10^{1}+10^{6}`, factors that fit two axes, slanted numbers) | 1,572 | no file | no file | 1,572 | 1,572 |
| points on an axis whose x could not be read | 147 | 147 | 147 | 147 | 0 |
| points of the right axis of twin plots, given on the left scale | 3,060 | 3,060 | 3,060 | 3,060 | 0 |
| diamonds called "diamond", where "diamond or square" is expected | 836 | - | - | - | - |
| bars whose x is the number printed under the group, where the middle of the bar is expected | 782 | not said | not said | not said | not said |

Reservations:

- **The twin plots are wrong values with a warning, not right ones.** Each row says that the plot has a second axis and that the drawing does not say which marks belong to it.
- **Box plots are not measured.** The CSV names the boxes with their places, once per plot, in the column `panel_left_out`, which this grader does not know. It therefore counts 174 charts as silent. A reader of
  a single row in the middle of the file sees only "yes" there.
- **The x of grouped bars** is described in `harness/README.md` and nowhere in the file itself. All 1,018 such rows (both graders, all batches) have the right height, base and name.
- **Not measured by this trial:** axis titles, units, panel names, the order of panels, images, and whether a chart's note is understood by a reader. No error bar end, no line point, no bin
  edge and no series name is reported as missing or wrong any more. This says only that these two graders find none in these drawings.

### The named examples

24 charts, each compared with its data:

| Charts | Now |
|---|---|
| `error_x-410029`, `error_xy-410030`, `-420342`, `-730082` | all 91 level error bars with both ends (`x_low`, `x_high`), all 75 upright ones, every series named |
| `missing-410090`, `-510012`, `-510064`, `-510376`, `-950168`, `-950428` | the 12 points before and after a gap are there |
| `histogram-410008`, `-410086` | right, as before |
| `grouped-410006`, `-420240`, `-620318`, `-730136`, `stacked-410023`, `-420023`, `-420075` | right values, fill, order and base; the hatched bars now have the names Train, Test and Holdout, and `-730136` its categories |
| `box-410001`, `-410079`, `-510261` | the outliers, and "2 boxes of a box plot (at 1, 2): the median, the quartiles and the whiskers are not measured" (6 at A to F; 5 at 1 to 5) in the CSV |
| `offset-410014`, `-510248` | no values; the reason quotes the text with its raised digits |

The grader calls 16 of them correct, 2 warned, 3 silent (the box plots) and 3 wrong (x of the hatched groups).

The 40 small drawings: 31 pass. The other 9, and why they do not:

- `additive_offset`, `rotated_label`, `shared_y`: no values, with the exact reason (for example "the numbers at its y axis are slanted (0.0, 2.0)").
- `fallback_dashed_grid`, `legend_square…`, `square_legend_symbol…`, `triangle_at_vertex`, `whisker_endpoints…`: the values are right, and each has the note that two printed numbers do not show
  whether a scale is even. The tests expect no note, or no mark: a lone square on an axis stays a mark, and a legend symbol without a frame stays with the note that it may be one.
- `twin_y`: the value on the left scale, with a warning.

`clipped_fill`, `inset`, `lower_panel_title`, `opposing_triangles…`, `shallow_segment…`, `short_bar…`, `unequal_bin_edges…`, `vertical_interval…` and `box_summary…` pass now.

### Its 33 kinds of silent errors

Every kind is right or left out with the reason, except for these: `twin` (wrong side, warned at each row), `box-summary` (not measured, named), `offset` and part of `fallback-tick`
(no values, reason given), `hatch-tile` (x of the group, see above) and `shared-y` with other tick marks than the plot beside it (no values, reason given).

### Earlier rows that stood out ("HARD" and the sweeps "SW")

Our notes of the fifth review listed rows that did not fit the data. Each was compared with its drawing again (code of `6bddcbd`):

| Rows | Charts | Explanation |
|---|---|---|
| value, 10 rows | `r03058`, `r03093`, `r03125`, `r03203`, `r03207` | Histograms of R, two rows each. R counts a value on the edge of a bin into the bin on its left, and the truth file into the one on its right: 188 and 175 are drawn where the truth says 187 and 176. The CSV has the height that is drawn, and the sum over all bins is the same. |
| value, 30 rows (27 before) | `m01687-hist` | Two series side by side in each bin. The CSV gives the middle of the bin as x for both, the truth the middle of each bar. All heights are right. The 3 new rows are empty bins, value 0. |
| category, 412 rows | `m01043-forest`, `m01298-box`, `m01940-box` (392) | The truth names the categories 1, 2, 4, 8. They are printed as numbers, so the CSV gives the place as x (1.002 for a point jittered around 1). |
| | `r03022-bar`, `r03245-bar` (5) | R's PDF device could not write "≥" and prints "Age ... 65". The CSV has what is printed. |
| | `x02069-ybar`, `x02122-ybar` (15) | The picture has "Precision" under the bar of 0.854, and the truth file gives that name to another bar: the truth was sorted, the drawing was not. |
| double, 11 rows | `m01077`, `m01740` | Data from 0.001 to 0.1 on a shared axis that runs to 1,000 or 30,000: all points lie on the zero line. The CSV has 0.0079 where the data has 0.0010. That is below one step of the coordinates in the PDF. **The digits of such values mean nothing, and no note says so;** the JSON only says that positions are exact to the rounding in the PDF. |
| SW2, 80 charts of R with ticks beside legend symbols | | All 4,000 points right, none too many, and none named, because the legend has no frame and stands in the plot. Not a fault, but names are missing (said in the CSV). |
| SW6, 40 charts with a fitted line | | 1,600 points right; the 80 legend symbols stay, each with a note; the fitted line has no wrong name. |
| SW8, 64 charts with a legend in each corner | | 1,262 of the 1,280 points are in the CSV; the others lie outside the axis limits, as 19 of the 1,280 do (one of them is still visible at the edge). No line is named after the corner number "0". |
| SW10, 32 charts with "0" in the corner | | 192 points right, 960 line vertices, no wrong name. |
| `u200326`, 5 points | | The numbers of the x axis are printed sideways and stand beside tick marks and minor tick marks. The CSV gives x = 21.7, the data 16.7: **the value is wrong.** It has the note that the scale can be off by a tick mark. |
| numbers cut by the edge of the page | | All numbers cut at their feet: values right. Last number cut at the right edge ("80" left of "8000"): no values, with the reason. Nothing cut: values right. |

## Five reviews

Five subagents, each new and without the findings of the others, drew charts of their own, compared them, and looked at figures of the corpus:

| Review | Charts | What was wrong without a note |
|---|---:|---|
| 1 | 3,680 | 11 kinds of faults |
| 2 | 3,359 | 22 kinds |
| 3 | 3,723 | 557 of 196,875 rows in 24 ordinary figures, and about 2,700 of 38,038 in charts aimed at weak places |
| 4 | 2,828 | 851 of 200,013 rows (0.43%) in 28 of 1,849 ordinary figures: names, legend symbols, one factor |
| 5 | about 2,950 | about 170 of 244,777 rows (0.07%) in 3 of 1,703 ordinary figures; a black line called "0" after the number in the corner of the axes; legend symbols of R |

All were repaired, each with a test in `test_chart_drawings.py`. With the code of now the ordinary figures of reviews 4 and 5, and 1,849 new ones from the generator of review 4, have no wrong row left
that is not a fault of the comparison. The rows of the 20 papers were right in the figures that reviews 4 and 5 looked at.

## The other tests with the last code

`9884a5e` with the corpus at its recorded comparison revision outside this history, both cloned anew, on Linux, in four parts at the same time (606 seconds): every one of the 20 papers validates and gives the same text again.
The planted-error comparison is under review. Five tests fail and five are skipped (three need the macOS sandbox, one `codex`, one Docker). The five are `test_title_block_and_notes`, `test_changes_that_must_be_found`,
`test_definitions_of_other_files`, `test_arxiv_words_and_compounds` and `test_chart_values_are_published`. They came with the merge of `f565fe6`, fail there without the chart code too, and pass when the chart
code of `9884a5e` is put on `21fcd43`, the state before that merge. The 14 tests of the reading-test runners pass.

## What stays

- Axes with 0.1, 0.5 and 0.9 at even distances can be linear or logit; the values are given as linear.
- Categories 1, 2, 4, 8 at even distances are read as a logarithmic axis: the printed numbers are right.
- Box plots, heat maps, pies and violins are not measured. The boxes of a box plot are named with their places.
- Values far smaller than the axis is long (0.001 on an axis to 1,000) are below one step of the coordinates in the PDF. Their digits mean nothing, and no note says so.
- A plot that is not found is named only when at least one line of 8 points or 8 equal marks stand outside the plots that were found.
- On a figure whose text is drawn as shapes the output does not say how many plots there are.
- Many series have no name: a legend entry must have the whole look of the series, and stand where it belongs to one plot for certain. The JSON says so.
