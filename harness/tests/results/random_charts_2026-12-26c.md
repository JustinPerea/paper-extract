# Chart values, sixth round (26 December 2026)

The three files before this one stay as they were written. This one covers the changes after `87ecb73`; its numbers are those of the chart code `cd5b6be`; `8d33db4` after it changes one sentence for images, and `25258b3` and `68ca1b5` which work files are written when nothing was measured. Charts of papers are not in it: their accounting is in the
private corpus, `chart_accounting/`. **No rate here says how often a value of a real paper is wrong.** All charts below were used for repairs before; nothing here is an unseen test.

## What was wrong

| Fault | What a reader saw | Now | Commit |
|---|---|---|---|
| two y axes, one of them in colour | a line in another colour was given to the axis that was left over: 800 for 80, **without a note** | that an axis is left over is no evidence. A line that no print speaks for goes by the order, with a note, or has no value | `aeec080` |
| both axes in one colour | the line in that colour went to the right axis, **without a note** | the colour counts for neither | `aeec080` |
| a series and a reference line in one colour | one side for both | each kind of line by itself; a line across the plot by its own label | `aeec080` |
| "Pump A (W)" beside axes in W and ms | the unit was not used | it counts; against the colour of an axis the two contradict each other, and there is no value | `aeec080` |
| titles printed level behind the numbers | no value at all | they are titles | `aeec080` |
| only the right axis kept a line | "no marks were found" for the others | their colours are named, at either axis | `aeec080` |
| readings of an image on two scales, both series with one name or none | five correct readings lost their axis and got a **false warning** | the series are told apart by themselves, not by name | `794c022` |
| the first plot of an image lost its values | with it went the words about unread parts of the image | they stand at the first plot that has values | `794c022` |
| a source file that is gone, a caption that is not found, an image that is skipped or fails | the numbers of an earlier run, **as if they were current** | the work file stays, with the reason, and is not published | `a3b00bf` |
| a work file of a version that took sides from the order | no word | each row and the plot say that the side can be wrong | `a3b00bf` |
| the pale edge of a line in an image | a series of its own: 45 marks in two real figures | left out and counted | `79a24fe` |
| numbers in a Type 3 font, with an older PyMuPDF | "not as text", which is not true | "drawn as shapes, or in a font whose characters are drawings" | `11530d8` |
| the numbers of the next plot close to this one | "the plot has two y axes", and no value | they belong to the axis line where their tick marks stand | `cd5b6be` |

The message of `aeec080` names only the last of its six causes; it holds all six, with their tests.

**Two faults of this round's own repair:** `a3b00bf` wrote a work file for every image of the PDF route, without a field that the validator reads, and two of the 20 papers stopped in the last stage. No small test had shown it; the
conversion of all papers did. `25258b3` repairs it, with a test that runs the PDF route on an image. And it wrote an empty work file for a figure file that a link leads out of the paper's folder; the full suite showed that, on `0511659`.
`68ca1b5` repairs it: nothing new is written for a figure that was not measured, except when its measurement stops with an error.

## Old work files

Files made by the old code itself (`58d415f` and `61a9866`), four small charts of the review, published again with this code: 8 and 4 wrong values are still in them, and every row says so, in the CSV, the JSON and `read`. Measured
again: none is wrong. The ordinary command measures again; the exceptions were the three of the table. Republishing `work/charts/` by hand with `chart_values.py` alone still trusts a file of the present version, whatever
became of its source since.

## The saved charts

| Trial | Charts | `656f17a` | `cd5b6be` |
|---|---:|---|---|
| Chart branch at the recorded chart revision (unmapped here), first grader | 5,096 | 4,207 correct, 366 warned, 174 silently omitted, 349 silently wrong | the same |
| two later batches | 624 and 624 | 1,018, 97, 38 and 95 | the same |
| its 24 named charts and 40 small drawings | 64 | | the same verdicts; `twin_y` gives its right-hand point (15.03 for 15, with a note) |
| fourth review, its own comparison | 1,849 | 174,964 rows, 290 that do not fit | 174,982 rows, the same 290 |
| fifth review, "HARD" rows | 1,703 | 412 categories, 40 values, 4 double rows | the same |
| charts whose numbers are outlines | 24 | no value | no value |

**The 1,849 charts, every change of the row count.** `453d2f4` gave 175,950 rows, of which 302 did not fit; interim versions 175,076 and 355 (`e965c48`) and 174,984 and 307 (`8cccbcc`); `656f17a` 174,964 and 290; now 174,982 and 290. The two charts that were wrong in between were
measured again as single files with names of their own (`standalone-embed-7096.pdf`, `standalone-mpl-7575.pdf`), so that no other file could stand in for them:

- `embed_7096` (17 wrong rows in between): the plot was then withheld for a second axis that it does not have. Now it has its 21 points in three named series, all as in its data.
- `g_mpl_7575` (36 wrong rows in between): 200 rows. The four solid series are on the left axis and the dashed line on the right one. Only the order of the drawing says so, and each of these rows has that note.

## 1,220 charts, seeds 331000 to 334000

| First count | `656f17a` | `cd5b6be` |
|---|---:|---:|
| right, no note | 122,679 | 122,679 |
| right, with a note | 46,513 | 46,940 |
| wrong, with a note | 593 | 596 |
| wrong, no note | 0 | 0 |
| missing, and said for this plot and kind | 40,611 | 40,516 |
| missing, and not said | 2,740 | 2,457 |
| missing without any word | 12 | 0 |

| Third count | inside | on the edge |
|---|---:|---:|
| right | 150,377 | 7,073 |
| on a published line of its series, without a row | 18,940 | 44 |
| its series is given as one level line | 465 | 18 |
| right y, and the row says that x could not be read | 6,604 | 220 |
| x or y wrong, with a note about that axis | 211 | 6 |
| x or y wrong, with another note | 3 | 1 |
| y wrong, without a note (two triangles 0.02 pt apart, paired crosswise by the count) | 1 | 0 |
| missing: the plot has no values, and the reason is given | 19,750 | 1,264 |
| missing: this kind of object is named for the plot | 1,047 | 148 |
| missing: only a count of shapes that nothing explains | 4,613 | 1,587 |
| missing: the figure has no file, and the report says only that no plot was found | 384 | 22 |
| **missing: not named** | 768 | 864 |

389 rows more lie where nothing is drawn, all with a note: 351 say that they may be no data, 38 say something else. Error bars: 16,745 right, 212 with a wrong end and a note, 1,711 not given and named, 28 not given and not named, 837 lost with their
point, 110 of these not named. Bases of bars: all 2,520 right. Names: 83,522 right, none wrong, 29,233 not given. Whose axis a value is on is checked only where the data of a chart says it.

## Images

The 60 PNG charts, code `8d33db4`: 2,247 values, 994 wrong (44%), each with a note, as before; one value less. The rule for pale edges removes no right value there: it was made for two figures of papers and tried on these charts and on all 32 measured images of the
corpus, where it takes 46 marks: 45 along the edges of stronger lines and dots, and one dot of a cloud. A first form of the rule also took two real lines; it was changed before it was committed, and the test has such a line.

While this was written, the sentence about pale edges had the words "line or mark", and the second and the third count took it for a word about 365 lost marks. It is worded otherwise now (`8d33db4`), and a test holds that it credits nothing.

## What stays

- Everything under "What stays" in the file before, except the two charts above.
- A line in a colour that no print explains, beside two axes, has no value or a note. That is so by intent, and it costs values that were right.
- The numbers in brackets in section "numbers not traced" of a validation report ("the best match") can differ between two runs on the same files. The verdict and the counts do not.
