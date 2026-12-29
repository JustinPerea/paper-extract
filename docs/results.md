# How we measured the results

[Reading test](#reading-test) · [Conversion test](#conversion-test)

## Reading test

Claude Haiku 5.5 answered the same 120 questions twice, once with each version of the paper. Each question started a fresh text-only
session. The compact version included tables and notes an agent wrote.

| What the agent could read | Correct answers | Median input tokens per question | Chart questions correct |
| --- | ---: | ---: | ---: |
| PDF text from `pdftotext` | 82 of 120 | about 66,000 | 7 of 32 |
| Compact paper-extract files | 118 of 120 | about 8,000 | 30 of 32 |

This earlier test used 30 questions on each of four papers, [ResNet](https://arxiv.org/abs/1512.03385),
[DPO](https://arxiv.org/abs/2305.18290), [Behavioral Sink](https://arxiv.org/abs/2611.32084) and
[SCATTER](https://arxiv.org/abs/2611.34798).

We checked the saved results of the December 8, 2026 reading test (code version `e9d7e9ea4455`). Both conditions used Claude Haiku 5.5
at low reasoning effort with no page images. The agent could open the files it needed. In the compact version it had an index, sections,
tables and figure notes. In the other it had the text from `pdftotext`.

We summed the input tokens across every turn for each question. The medians were 66,370.5 for plain text and 8,149.5 for the compact
version. Some questions took much more reading. The means were 83,599 and 37,503. The scores include 12 questions where the right answer
was that the paper didn't give the information. We used saved review decisions for 22 plain-text answers and 29 answers from the compact
version. They resolved 50 answers the grader left open and changed one compact answer from wrong to correct.

## Conversion test

We used these 85 papers while building the converter. We ran them again on Linux with version `88dc20e8aa7a` on December 28, 2026,
starting from the source files without saved notes or repairs.

| Passed every required check | Average share of PDF words accounted for | Conversion errors |
| --- | --- | --- |
| **15 of 85 (17.65%)** | **99.66%** across 84 scored papers | **1** of 85 |

In all, 69 papers failed validation. A table can contain all the right words and still put a number in the wrong column. The conversion
error counts against the pass rate and has no word score.

The release adds a memory limit to the Markdown check. The run above predates that change. We plan to test 30 previously unseen papers
after release.

Five of 90 selected papers were unavailable. All 85 attempts count toward the pass rate. No attempt timed out. Each of the 84 papers with
a word score has equal weight, including those that failed. We divided the number of PDF words accounted for by the total PDF words in
each paper.

| Word coverage | Result |
| --- | --- |
| Mean | 99.6606% |
| Median | 99.9755% |
| At least 99% | 78 of 84 (92.86%) |
| At least 99.9% | 54 of 84 (64.29%) |

We applied both thresholds before rounding. The score credits rule exclusions such as repeated page headers. It cannot establish reading
order or numerical accuracy.

While up to three conversions ran at once, Linux ran out of memory and stopped processes. The PDF conversion and two Pandoc checks on a
different paper stopped around that time. Timing alone cannot establish the cause. That second paper failed four other checks. The final
12 attempts ran one at a time. Both later diagnostic attempts are excluded.

Version IDs appeared on the first page of 60 papers. The other 25 were inferred. Checksums matched across the rerun. Without a complete
set of checksums from the original downloads, earlier changes cannot be ruled out.
