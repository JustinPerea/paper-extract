# Chart values, fifth round (26 December 2026)

The two files before this one stay as they were written; their counts belong to the code they name. This one covers the changes after `6623b23`. Unless a line says otherwise, the numbers are those of the chart
code `656f17a`; three later commits (`3e29792`, `4ff7e3b`, `5de4768`) change sentences, and files with a hole in their table of objects are read; these charts have none. Charts of papers are not in it: their accounting is in the private corpus, `chart_accounting/`.

**Reading it:** a drawing of known data shows what the tool does with such drawings. No rate here says how often a value of a real paper is wrong, and none should be quoted as one. The seeds were used while faults were
repaired; nothing here is an unseen test.

## What was wrong

| Fault | What a reader saw | Now |
|---|---|---|
| two y axes, the side taken from the order of the drawing | the same picture, saved in another order, gave values ten times too large, **without a note** | the print decides: colours of the axis, words of the legend or caption. Where only the order says it, each value has a note with its reading on the other axis |
| a line of a right axis that has one number, or a single level line on it | the line was missing, or "no numbers are printed" | it is given, or the reason names the number |
| an axis with two numbers | the doubt stood at the other axis too, or was missing | it stands at the values of that axis |
| level error bars longer than 14 pt in the look of a line | ten points of that line, some **without a note** | an error bar when it has caps at both ends; where two lines cross at it, both points say that its owner is open |
| plots whose text is drawn as shapes | 44 wrong and 26 right values in 24 test charts, all with a note | no value in those 24 charts. The rule asks for more agreement; it still holds for the two real plots it was made for |
| two layers of a stack in one colour | one series | the column `layer`; the names stay open |
| an upright error bar that ends at a tick mark | none, **without a note** | read; and a point without an error bar among others that have one says so |
| readings of a model that differ | counted as values | counted as withheld |
| an axis printed in percent | the sign was gone | `y_unit` |
| a series whose name is open, in the only colour of a legend entry | the entry stood nowhere in its rows | the column `legend_text` |
| a PDF with a hole in its table of objects | its measurement stopped, and the file of an earlier run was published as if it were current | it is read; when a measurement stops, the old numbers go and the CSV says so |
| a work file of an older version, published again | values of a right axis on the left scale | each row and the plot say that a second axis was not looked for |

**Two faults of this round's own rule** for two axes were found by the 1,849 saved charts below and repaired: a solid and a dashed red line both went to the axis with the red title (36 rows), and marks of the next plot that are
printed as characters were taken for an axis title (17 rows). Both gave wrong values without a note. A third (38 rows, words of a legend taken for a title) was found by the 1,220 charts. That each was found by charts that
already existed says nothing about faults that no such chart has.

## The third count

An independent review showed that the second count (`occurrences.py`) can still look better than the output is: a point on the edge of the plot left the sum, one line could excuse the lost points of another one, exchanged
ends of an error bar, wrong bases and wrong names passed, and a note about one matter excused a fault in another. The first and the second count are unchanged. `observations.py` is a third one: each drawn observation and
each published row ends in exactly one class. `test_the_third_count_of_random_charts` has the reductions of the review. It is a tool for finding faults and no proof that there are none; `random_charts.py` still ends with
exit code 0 when only its first count is clean. In the case of the level error bars it did so while ten points were wrong.

### 1,220 charts, seeds 331000 to 334000

`random_charts.py --first 33x000 --count 170 --other 45`, four times. The same charts as in the file before.

| First count | `453d2f4` | `656f17a` |
|---|---:|---:|
| right, no note | 130,389 | 122,679 |
| right, with a note | 39,267 | 46,513 |
| wrong, with a note | 599 | 593 |
| wrong, no note | 0 | 0 |
| missing, and said for this plot and kind | 40,468 | 40,611 |
| missing, and not said | 2,467 | 2,740 |
| missing without any word | 0 | 12 |

About 7,700 values that are right have a note now, most of them because only the order of the drawing says which axis they belong to. The 12 are a black line in `m333160`: the CSV says that what is drawn in #000000 has no values,
a sentence that this count does not know.

| Third count | inside | on the edge |
|---|---:|---:|
| right | 149,987 | 7,071 |
| on a published line of its series, without a row | 18,940 | 44 |
| its series is given as one level line | 465 | 18 |
| right y, and the row says that x could not be read | 6,604 | 220 |
| x or y wrong, with a note about that axis | 211 | 6 |
| x or y wrong, with another note | 3 | 1 |
| y wrong, without a note | 1 | 0 |
| missing: the plot has no values, and the reason is given | 19,925 | 1,266 |
| missing: this kind of object is named for the plot | 1,241 | 148 |
| missing: only a count of shapes that nothing explains | 4,610 | 1,587 |
| missing: the figure has no file, and the report says only that no plot was found | 384 | 22 |
| **missing: not named** | 792 | 864 |

- The one wrong y without a note is a fault of the count: in `g332000` two triangles stand 0.02 pt apart, and it pairs them crosswise.
- Of the 1,656 (792 and 864) that nothing names, 1,474 stand in three charts with plots 1 to 19 points wide (`m332000`, `m334056`, `m334083`).
- Besides the 163,882 rows that are the partner of an observation, 388 rows lie where nothing is drawn: 349 have a note that they may be no data, 39 another note. 2 lie on a level line whose colour the data does not give.
- Error bars: 16,525 right, 210 with a wrong end and a note, 1,711 not given and named, 28 not given and not named (`g333022`: up to 3 pt high and covered by their marks), 1,059 lost with their point, 218 of these not named.
- Bases of bars: 2,520 of 2,520 right. Names: 83,191 right, none wrong, 29,177 not given.

These sums come from drawings by three programs with one generator. `m332000` gives other sums with other versions of matplotlib, so they must not be added to those of another computer.

## The saved trials

| Trial | Charts | Result with `656f17a` |
|---|---:|---|
| Chart branch at the recorded chart revision (unmapped here), tools unchanged | 5,096 | first grader: 4,207 correct, 366 omitted with a warning, 174 omitted silently, 349 wrong silently. The same as `453d2f4`, chart by chart; all values are equal and 26 of the CSV files of this and the next row have other notes |
| the same, two later batches | 624 and 624 | 1,018, 97, 38 and 95, as before. The explanations of the file before still hold for both rows |
| its 24 named charts and 40 small drawings | 64 | the same verdicts as before |
| fourth review, its own comparison | 1,849 | 1,846 CSV files, 174,964 rows, 290 that do not fit its data, in 21 charts (302 in 22 with `453d2f4`) |
| fifth review, "HARD" rows | 1,703 | 412 categories in 7 charts, 40 values in 6, 4 double rows in 1, as before |

**The 290 rows, one by one:** 225 have another y label. In all eight plots it is "Learning rate", which is printed as the title of the right axis; the data of that trial knows only the left title. 59 are bars of value 0, which its
data leaves out. 6 (`g_mpl_7130`, `g_mpl_7227`) are the outliers of box plots, which it leaves out too; they count as another value and another label at once. So 302 was 65 values and 243 labels with these 6 in both, which the
file before did not say. The difference to 290 is one plot (`g_mpl_7575`) whose 12 rows have a note now.

These batches overlap in kind and were all used for repairs. Their numbers must not be added up.

## Images

60 PNG charts (seeds 310000 to 310059, code `5de4768`): 32 give values, 2,248 of them, and **994 (44%) are wrong**, as with `453d2f4`. Every one has a note that says so in general terms; that is a warning and no measure of a
single value. In the third count, 529 rows are the partner of an observation, 539 lie on a line between two points, 469 have a wrong coordinate with a note about that axis, and 711 lie where nothing is drawn, with a note
that they may be no data.

Most of what an image shows is not given: of 14,995 observations 264 are right, 265 more in y only, and 129 lie on a line that is given. For 4,705 the CSV does not name the kind of object. New is a sentence in the CSV of every
image: marks that touch, lie under something or are pale, and parts of lines, can be missing without being counted. The counts above do not credit it.

`m310028` and `m310041` have no CSV: the report says that no plot with axes was found in them. The first count calls their 155 marks "missing without a word", because it does not read that sentence. None of them is measured,
and nothing says how many there are.

## What stays

- Box plots, heat maps, pies, violins and surfaces are not measured.
- Many series have no name. `legend_text` helps only where one entry has the colour.
- Two axes in black, without a legend that names them: the side is known from the order of the drawing alone, or not at all.
- Numbers with a unit at each ("1000 ms") are not read.
- A plot a few points wide, or a line exactly under another one, can be missing without a word.
- `u200326` (numbers printed sideways beside many small tick marks) can be off by one mark; every row says that the scale can be off.
- The count of what is missing says what kind of object, not which value.
