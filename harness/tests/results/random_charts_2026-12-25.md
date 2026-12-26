# How right are the chart values? 25 and 26 December 2026

Charts of known random data were drawn, measured with the code of this repository and compared with the data, row by row. A value is right when it lies within
0.35 points of the place where the drawing has it, and when its category, base line, error bar, series name and axis labels are right too. **What counts is a
wrong value without a note.** A value with a note, and a mark that the JSON names as left out, are allowed. Linux, matplotlib 3.11.2, TeX Live (pgfplots), gnuplot,
R, seaborn 0.13.2 and ReportLab 5.2.0.

## Drawings, before and after

The same 1,200 charts (seeds 200000 and up: 900 matplotlib, 100 each of pgfplots, gnuplot and R; 255,025 marks), with the code of `732b512` and with that of now:

| | before | now |
|---|---:|---:|
| right, no note | 71,510 | 129,884 |
| right, with a note | 6,656 | 64,023 |
| wrong, with a note | 4,698 | 2,771 |
| **wrong, no note** | **130,348** | **0** |
| wrong series name | 3,895 | 0 |
| wrong axis label | 109 | 0 |
| marks missing without a word | 85,320 | 2 |

These charts showed faults that were then repaired (5 values and 7 names in two charts, after the fourth review). The honest number is that of seeds nobody had used:

| Charts | Seeds | Charts | Values without a note | Wrong without a note |
|---|---|---:|---:|---|
| matplotlib, pgfplots, gnuplot, R | 300000 | 1,300 | 133,813 | 0 values, 6 rows with a wrong name in one chart (repaired since) |
| the same | 331000 to 334000 | 1,220 | 119,194 | 0 |
| the same | 341000 to 343000 | 885 | 87,639 | 0 |
| all of these and the 26 families, code of `2570972` | 351000 | 350 | 21,666 | 0 |
| 26 families, matplotlib, seaborn, ReportLab | 500000 | 520 | 9,428 | 22 values in three charts: bars of one colour in groups (repaired since) |
| the same | 510000, 520000, 531000, 532000 | 2,496 | 44,802 | 0 |

### By kind of chart (the 1,200 charts, now)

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

Another agent wrote a generator (26 families) and two graders before it had read our code. Its 5,096 charts, with its own comparison, and any note at the row or word in the JSON
taken as a warning:

| | code of `815cb1c` | now |
|---|---:|---:|
| charts with a wrong value or name and no note | 2,793 | **0** |
| charts with something left out and no word | 564 | **0** |
| right | 1,332 | 3,887 |
| left out with a word | 392 | 1,013 |
| wrong with a note (twin axes) | 15 | 196 |

(On the Mac of its author the old code had 2,771 and 565.) Two new rounds of 624 charts (seeds 1290000 and 1400000): 0 and 0, 949 right, 251 left out with a word, 48 twin axes with a note.

Its 33 kinds of silent errors, the charts that had each one, and what these charts give now:

| Kind | Charts | right | left out with a word | with a note |
|---|---:|---:|---:|---:|
| `triangle` | 1,184 | 907 | 230 | 47 |
| `bar-title` | 621 | 609 | 12 | |
| `square-bar` | 413 | 295 | 78 | 40 |
| `horizontal-interval` | 392 | | 392 | |
| `legend-name` | 373 | 214 | 159 | |
| `marker-interval` | 247 | 130 | 117 | |
| `shared-y` | 223 | 223 | | |
| `bin-edges` | 196 | 196 | | |
| `break-slash` | 196 | 196 | | |
| `inset` | 196 | 196 | | |
| `twin` | 196 | | | 196 |
| `box-summary` | 174 | | 174 | |
| `stack-upper` | 155 | 155 | | |
| `bar-legend-name` | 104 | 94 | 10 | |
| `multiplier` | 100 | 100 | | |
| `offset` | 96 | | 96 | |
| `hatch-tile` | 75 | | 75 | |
| `fallback-grid` | 62 | 55 | 7 | |
| `fallback-circle` | 24 | 22 | 2 | |
| `hatch-band` | 22 | | 22 | |
| `fallback-tick` | 8 | 1 | 7 | |
| `legend-square`, `legend-bar` | 8 | 8 | | |
| `whisker-line` | 7 | | 7 | |
| `spine-tick` | 7 | 5 | 2 | |
| `false-legend` | 5 | | 5 | |
| `short-bar` | 3 | | 3 | |
| `arrowhead` | 2 | | 2 | |
| `box-midpoint` | 2 | | 2 | |
| `flat-gap` | 2 | 2 | | |
| `merged-panels` | 2 | 2 | | |
| `square-legend-drop` | 2 | | 2 | |
| `joined-categories` | 1 | | 1 | |

"Left out with a word" is mostly one part of a chart: level error bars (`horizontal-interval`; the points themselves are right), the boxes of box plots, the series names of hatched bars
of one colour (their values are right), and whole axes with an offset such as `×10¹+10⁶`. A chart can be counted here for another part than the one its kind names.

**Where its graders and we differ.** They call these wrong or silent, and we do not:

- 71 charts of `repeated`: a diamond is named `marker (diamond)`; they expect the old `diamond or square`.
- 65 charts of `grouped`: over the number 0 on the axis stand two bars, drawn at -0.225 and 0.225. The CSV gives x = 0 for both, the number printed under them; they expect -0.225.
- 196 charts of `twin`: each value has the note that the plot has a second axis and that the drawing does not say which marks belong to it. Their list of notes does not know this one.
- What `drawn_but_not_measured` and `remarks` say in the JSON does not count as a word for them.

Of its 40 reduced examples 23 pass. The other 17 are drawn with two numbers on an axis and expect clean values. We give every value of such an axis a note, because two numbers do not show whether a
scale is even; none of the 17 has a wrong value without one. They are therefore not taken over; the generator is (`chart_families/`, `random_charts.py --wide`).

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

## What stays

- Axes with 0.1, 0.5 and 0.9 at even distances can be linear or logit; the values are given as linear.
- Categories 1, 2, 4, 8 at even distances are read as a logarithmic axis: the printed numbers are right.
- Two marks of 255,025 were missing without a word.
- Many series have no name: a legend entry must have the whole look of the series, and stand where it belongs to one plot for certain. The JSON says so.
