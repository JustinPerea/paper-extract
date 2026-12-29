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

We converted both sets from the original files without saved notes or repairs. The papers, operating systems and versions differ, so
the gap between the two results cannot tell us how much the converter changed.

| Outcome | Previously unseen papers | Papers used during development |
| --- | ---: | ---: |
| Attempted | 30 of 30 selected | 85 of 90 selected |
| Passed every required check | **3 of 30 (10%)** | **15 of 85 (17.65%)** |
| Failed validation | 27 | 69 |
| Conversion errors | 0 | 1 |
| Timed out | 0 | 0 |

**Previously unseen papers.** On December 29, 2026 (UTC), we ran the first public release, `92b6704ad828`, on macOS 27.4.
We fixed a random seed before sampling and excluded papers already known to the project, regardless of version. We drew six arXiv
papers each from biology, computer science, economics, mathematics and physics. Each field contributed four with LaTeX source and
two with only a PDF. This mix cannot tell us how often the tool will pass on arXiv as a whole.

We ran each paper once, one at a time, with a 30-minute limit. All 20 LaTeX papers stayed on the LaTeX route and failed validation.
Of the 10 PDF-only papers, three passed and seven failed validation. These were different papers, so this does not compare the two
routes on the same inputs.

**Papers used during development.** We ran them again on Linux with version `88dc20e8aa7a` on December 28, 2026, before the
release added a memory limit to the Markdown check. Five selected papers were unavailable. Every attempt counts toward the pass
rate, including the conversion error, which has no word score.

| Word coverage | Previously unseen papers | Papers used during development |
| --- | ---: | ---: |
| Papers with a score | 30 of 30 | 84 of 85 |
| Mean | 99.8224% | 99.6606% |
| Median | 99.9718% | 99.9755% |
| At least 99% | 30 of 30 (100%) | 78 of 84 (92.86%) |
| At least 99.9% | 19 of 30 (63.33%) | 54 of 84 (64.29%) |

For each scored paper we subtracted unaccounted words from the total PDF word count and divided by that total. Each paper has equal
weight, including those that failed validation. We applied both thresholds before rounding. Each mark in the README chart stands for
one attempted paper. The outline in each development coverage row marks the missing score.

The count includes words left out by a rule, such as repeated page headers. It cannot establish reading order or numerical accuracy.
Of the 27 unseen papers that failed validation, 21 had unaccounted words. The other six failed despite accounting for every word.

**Linux run details.** While up to three conversions ran at once, Linux ran out of memory and stopped processes. The PDF conversion and
two Pandoc checks on a different paper stopped around that time. Timing alone cannot establish the cause. That second paper failed
four other checks. The final 12 attempts ran one at a time. Both later diagnostic attempts are excluded.

In the development set, version IDs appeared on the first page of 60 papers. We inferred the other 25. Checksums matched across
the rerun. Without a complete set of checksums from the original downloads, earlier changes cannot be ruled out.
