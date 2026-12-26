# Chart values, seventh round (26 December 2026)

The files before this one stay as they were written. This one covers the changes after `73a6ee4`; its numbers are those of `00829e7`. All of them concern values that come from images. The code for drawings (`plot_areas.py`) is
the same as in the round before. Charts of papers are not in it: their accounting is in the private corpus, `chart_accounting/`. **No rate here says how often a value of a real paper is wrong.**

| Fault | What a reader saw | Now | Commit |
|---|---|---|---|
| two readings of a model that differ, and a measurement in the pixels beside them | "pixel measurement 83.36 differs by 37.5%", for the readings 0 and 91.7: the distance from their middle, 45.85, which is given nowhere (129 rows of 14 figures) | the distance from each reading, 83.36 and 8.34, with the share of the axis; neither is chosen. Also when a work file of an older version is published again | `017854e` |
| whether that measurement is in the file | 35 rows denied it for a line measured in several pieces; 21 rows did not say that it is missing | tested by its value, for every such row | `017854e` |
| a line in an image, with samples missing at a bend | two points one after the other; joined, they give 56.6 where the line is at 50.9 | `segment`, and at both ends of the gap the reason: the line is elsewhere, something covers it, or no ink was found. The comparison of a reading with the pixels does not read across a gap either | `e4e2c27` |
| a small spot of overlapping pale points | left out as the blurred edge of a dark mark 4 pixels away | given, with a note that it can be several points | `00829e7` |

**How a gap is told from a dashed line.** Between two samples each column of the image is looked at. A bend leaves the straight connection little by little. Ink that is far away at once, in the gap of a dash, is another line of the
colour. A first form of the rule took such ink for a bend and cut two dashed lines into pieces (23 and 27 cuts); the test has that case.

**The pale edges of the round before, once more.** Its draft had taken 28 points of one real line and 26 of another, and both marks of the pale cloud. Its committed form (`79a24fe`) kept the lines and one of the two marks. Now both marks
are given. The other 45 stay out: 44 in one figure and one in another, strips one pixel high or fewer than 8 pixels.

## The controls

The frozen charts of drawings give the same result line by line as in the round before: 5,096 charts (4,207 correct, 366 warned, 174 silently omitted, 349 silently wrong for their first grader), two batches of 624 (1,018, 97, 38 and
95), the 24 named charts and 40 small drawings, 1,849 charts (174,982 rows, 290 that do not fit), 1,703 charts (412, 40 and 4), 1,220 charts in all three counts, and the 24 charts whose numbers are outlines (no value).

The 60 images: 2,248 values (2,247 before), 994 wrong, each with a note as before. The third count is stricter, because it joins only points of one segment: 88 observations lie on a published line without a row of their own (129
before). The other 41 lay on connections that the image does not show.

## What stays

- A line in an image is sampled at every 20th column or so. That the ink lies on the straight connection is tested to 4 pixels; a small bend within that is not seen.
- "Covered" and "blank" say that the line was not measured there. They do not say where it runs.
- Everything under "What stays" in the two files before.
- Three validation reports of the corpus differ between two runs on the same files, in the numbers in brackets only. The cause is `agentnums.py`, `near_miss()`: it goes through a set, and of two equally good numbers the first
  one wins, whose order depends on Python's hash seed. With `PYTHONHASHSEED=0` two runs are the same. `sorted()` around that set would settle it. The file belongs to the checks and is unchanged here.
