# Chart values, fourth round (26 December 2026)

The file of the day before, `random_charts_2026-12-25.md`, stays as it was written: its counts belong to the code they name. This one has the corrections of an independent reading of `20c04ab` (chart code
`9884a5e`), a second and stricter count, and the numbers of the code `453d2f4`. Charts of papers are not in it; their accounting is in the private corpus, `chart_accounting/`.

**Reading it:** a drawing of known data shows what the tool does with such drawings. It does not show how often a value of a real paper is wrong. No rate here should be quoted as one.

## What was wrong

| Fault | What a reader saw | Now |
|---|---|---|
| two y axes | every value on the left scale, with a general warning | the order of the drawing shows which marks belong to which axis; each half has its own scale (`y_axis`). Where it does not show it, or the right axis has no readable numbers, the plot gives no value and says why |
| a line that leaves the plot and comes back | two rows that look joined | `segment`, and a note at both ends of the gap; a note also at the last point before a line leaves for good |
| two different readings of a model | their middle, which can lie between two curves | no value, both readings in `readings` |
| values far smaller than the axis is long (`m01077`, `m01740`) | 0.0079 for 0.0010 | the note gives the step that one hundredth of a point stands for |
| one error bar, two marks up to 0.3 pt apart | the same bar at both, **without a note** | it goes to the mark it stands on, else both say that it is open |
| two marks at the place of a legend symbol | both gone without a word | both stay, with a note |
| a right axis without a label | the label of the plot beside it, **without a note** | none, and the CSV says that none was found |
| tick marks hidden by error bars, or numbers printed unevenly beside them | a scale fitted to the middle of the numbers, with a note | the tick marks |
| a plot without any value beside others | only the JSON named it | the CSV names it at the first row of every other plot |
| numbers drawn as shapes | "no scale is printed at it" | the true reason |
| 0.1, 0.5, 0.9 at even distances | linear, without a word | a note, unless marks between them settle it |

## The second count

The first count of `random_charts.py` had faults that made results look better: a word about one plot could excuse another, any note could excuse a wrong row, error bars were not checked when one end was missing, one row
could stand for two points at one place, and the labels of a right axis were compared with those of the left. It is unchanged, so that old and new numbers can be compared. Beside it stands `occurrences.py`:

- one row for one drawn observation, in the same colour, plot and axis;
- both ends of every error bar that is drawn, also when its point is lost;
- a lost observation counts as named only by a sentence about the same plot that names this kind of object, or by the reason why this plot has no values. A bare count ("3 short level strokes") has a class of its own;
- a wrong row counts as warned only when its note is about the place of the value.

`test_the_second_count_of_random_charts` has a control for each of these.

### 1,220 charts, seeds 331000 to 334000, code `453d2f4`

`random_charts.py --first 33x000 --count 170 --other 45`, four times. These seeds were used while faults were repaired, so they are no unseen test.

| First count | `6bddcbd` | `453d2f4` |
|---|---:|---:|
| right, no note | 121,054 | 130,389 |
| right, with a note | 47,636 | 39,267 |
| wrong, with a note | 3,037 | 599 |
| wrong, no note | 0 | 0 |
| marks drawn | 213,732 | 213,732 |
| missing, and said for this plot and kind | 41,401 | 40,468 |
| missing, and not said | 2,149 | 2,467 |
| error bars drawn at measured points | 15,822 | 16,554 |
| without both ends, and said | 545 | 583 |

The 318 more that are "missing, not said" stand in 21 charts whose right axis has no readable numbers. Their values used to stand on the left scale; now they are withheld, and the CSV says so ("it belongs to the y axis on the
right, and no numbers are printed at it"), which this count does not know.

| Second count | |
|---|---:|
| observations drawn | 190,831 |
| **right** | 157,491 |
| right y, and the row says that x could not be read | 6,604 |
| missing | 26,736 |
| - this plot has no values, and the reason is given | 20,044 |
| - this kind of object is named for this plot | 3,440 |
| - only a count of shapes that nothing explains | 2,056 |
| - the figure has no file, and the report says only that no plot was found in it | 384 |
| - **not named** | 812 |
| rows that no drawn observation explains, each with a note about its place | 831 |
| the same, with another note or none | 0 |
| upright error bars drawn | 19,382 |
| - both ends right | 15,860 |
| - none given, at a point that is there | 1,700 |
| - lost with its point | 1,819 |
| - an end wrong, with a note | 3 |
| axis labels right | 2,314 |
| axis labels wrong | 0 |

The 812 that nothing names stand in 15 charts: 704 in three whose plots, or one of them, are 1 to 19 points wide (`m332000`, `m334056`, `m334083`), 34 in one whose text is drawn as shapes (`m333032`), 30 in `g334031`, where a
black line lies under another one, and 44 in eleven more. Of the 1,700 error bars that are missing at a point, the note of the point or the CSV names 1,655; for 45 there is only a count of strokes. The three with a wrong end: two end at the edge of the plot, one stands on
an axis whose two numbers can be linear or logarithmic, and the notes say so.

### The two groups of 305 charts that were named before

"268 of 57,100" and "547 of 51,726" in the last report were the first count (missing, not said) of the charts of seeds 331000 and 333000 (305 each, 610 together) with the code of `9884a5e`. With the present code
they are 329 and 665; the difference is the right axes described above. They are part of the 1,220, not further charts.

### The single marks

46 of the marks that no output mentions stand alone (1 to 7 in a chart, 20 charts). For each, the PDF was asked whether a mark of that colour stands there:

- **43 are not drawn.** gnuplot and pgfplots leave out marks near the upper or right edge; often only their error bar is there, and the CSV counts it.
- **3 were drawn and lost:** two circles in `r332011` and a triangle in `m332013`, each beside a legend symbol of the same look. Repaired.

## The frozen charts of the independent trial

Chart branch at the recorded chart revision (unmapped here), tools unchanged, all 5,096 charts:

| First grader | `815cb1c` | `8f65c75` | `9884a5e` | `61d8ef7` |
|---|---:|---:|---:|---:|
| correct | 1,353 | 3,751 | 4,207 | 4,207 |
| omitted, warned | 392 | 366 | 366 | 366 |
| omitted, silent | 565 | 647 | 174 | 174 |
| wrong, warned | 15 | 0 | 0 | 0 |
| wrong, silent | 2,771 | 332 | 349 | 349 |

Charts are counted here, not values. Its second grader reads only the CSV and the report. It gives 4,403 correct, 366 warned, 174 silent and **153** wrong: the 196 charts with two axes are right for it. The first grader calls
them wrong because it places every value on the left scale. Both results are given as they are.

**From `8f65c75` to now**, chart by chart: 392 with level error bars, 41 stacked, 17 grouped and 6 with points beside a gap went from "omitted, silent" to correct; 17 grouped went from "omitted, silent" to "wrong, silent". No
chart went from correct to anything else. The 17 had lost the names of their hatched bars. The names are there now, and what this grader then objects to is the place of a bar: it wants the middle of the bar, and the CSV gives the
number under the group.

**The 153 that both graders call wrong** were checked again without either of them, by series, group, value, base line and panel, one row for one bar or point:

- 82 charts of grouped bars: all 983 bars right, no row too many;
- 71 charts with diamonds: all 1,672 points right, no row too many. The CSV says "diamond", the grader expects "diamond or square".

**The 174 "omitted, silent"** are box plots. The CSV of each says how many boxes there are and where, and that the median, the quartiles and the whiskers are not measured. The grader does not read that column.

**Two more batches of 624** (seeds 1290000 and 1400000): 1,018 correct, 97 warned, 38 silent and 95 wrong for the first grader; 1,066, 97, 38 and 47 for the second. The 47 are 23 charts of grouped bars (298 bars) and 24
with diamonds (570 points), all right in the same check.

The named examples (24 charts, 40 small drawings) are as in the file of 25 December, with two changes: `twin_y` gives no value any more (its right axis was on the left scale before), and for `shared_y` the words "no values" were wrong:
the left plot has its value, and only the right plot, whose tick marks differ, has none. The CSV names that plot.

## Saved trials of our own reviews

| Trial | Charts | Code | Result |
|---|---:|---|---|
| fourth review, its own comparison | 1,849 | `453d2f4` | 65 values in 14 charts do not fit its data, as before. 6 of them (`g_mpl_7130`, `g_mpl_7227`) were compared with the picture: they are the outliers of box plots, which its data leaves out, and right. The others are bars of value 0. It also names 243 rows with another y label than before (6): 237 of them carry the label of the right axis, which its data does not know |
| fifth review, "HARD" rows | 1,703 | `453d2f4` | 412 categories in 7 charts, 40 values in 6, 4 double rows in 1 (11 before). Explained one by one in the file of 25 December; the double rows are values far smaller than the axis is long, and now have a note |

## Images

60 PNG charts (seeds 310000 to 310059, `453d2f4`): 32 give values, 2,248 of them, and 994 (44%) are wrong. **Every one has a note that says so in general terms**, except bars whose top ends where the figure prints
their number, which have a note with that number. That exception was not tested by these charts: none of them has a saved reading.

Images give much less than drawings, and say less about it. Of 14,000 observations 13,471 have no row of their own (the marks are measured, the vertices of lines only as samples along the line). For 4,650 of them nothing in
the CSV names the kind of object, and for 3,684 the report says only that no plot was found in the figure. New in the CSV: that error bars, bands and bars without a printed value are not measured in an image.

## What stays

- Box plots, heat maps, pies, violins and surfaces are not measured.
- Many series have no name. The CSV lists the texts of the legend with the colour beside each.
- `u200326` (numbers printed sideways beside many small tick marks) can be off by one mark; every row says that the scale can be off.
- A figure whose text is drawn as shapes gives values only under narrow conditions, and always with a note. In such a figure the output does not say how many plots there are.
- A plot of a few points in width, or a black line exactly under another one, can be missing without a word.
- The count of what is missing says what kind of object, not which value.
