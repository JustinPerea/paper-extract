# Reading test (agent QA)

Text checks prove that words and numbers are present. This test checks whether an agent reading the
bundle actually answers correctly, compared with an agent reading the PDF's plain text layer.

## Steps

1. **Write questions from the PDF only.** Run a separate agent with prompt A below. It must not see
   `out/`, `agent/`, `work/` or the TeX source. It writes `<paper>/qa/questions.json`.
2. **Build isolated bundles,** each in its own directory with a copy of the questions minus the answers
   (`id`, `question`, `answer_type`):
   - `full/`: a copy of `out/` without `paper.slim.md`, `parts/`, `validation_report.md` or any PNG files;
   - `slim/`: a copy of `out/` without `paper.md`, `validation_report.md` or any PNG files;
   - `baseline/`: `pdftotext raw/paper.pdf paper.txt` only.
3. **Answer.** Run one agent per bundle with prompt B, and in parallel. Each writes `answers.json`
   with entries `{id, answer, where, confidence}`.
4. **Grade.** Copy the answers to `<paper>/qa/answers/<condition>.json`, then run:
   `python harness/qa/grade.py <paper> full=… slim=… baseline=…`. With `--set <name>`, the questions,
   answers, `review.json` and results are read from and written to `<paper>/qa/<name>/` instead, so several
   question sets can live side by side.
   Numbers and lists are graded automatically (list items also match with parenthetical remarks removed, and a
   gold "NOT FOUND" is graded like any other answer). A text answer that is not an exact or accepted match is
   marked `review`. Record a hand verdict with a reason in `<paper>/qa/review.json`, then grade again.
   The results go to `qa/results.md` and `qa/results.json`.
5. **Act on it.** Every wrong or not-found answer in `full` or `slim` is an extraction bug: fix the
   output, then rerun that condition. Wrong answers that only appear in the baseline show what the
   extraction adds.

The grader passes a self-test: the gold answers score 50/50, the first accepted alternative of each
answer scores 50/50, and all-"NOT FOUND" scores 0/50.

## Prompt A (question writer)

> Write a question/answer test set for an arXiv paper, grounded only in the published PDF at <pdf>.
> Read only the PDF; you may use `pdftotext -layout` or render pages to PNG to look at figures. Do not
> open the extraction outputs or the TeX source. Write 50 questions: 10 prose, 10 table cells (multi-level
> headers, appendix tables), 4 chart questions that can be checked from printed labels or unambiguous
> visuals, 4 diagram questions, 6 equation questions, 6 appendix questions, 5 multi-hop questions (show
> the arithmetic), and 5 front-matter/reference questions. Each item has `id, category, question, answer,
> answer_type (number|text|list), tolerance, accept[], page, evidence, notes`. Re-verify every answer
> against its page before finishing, and report any questions you are unsure about.

## Prompt B (answerer)

> You are taking a reading test about a research paper. Answer the questions in <dir>/questions.json
> using only the files in <dir>/ (start at <entry file>). Do not read any file outside <dir>/, do not
> search the web, and do not look for the PDF. Give short answers, with list items separated by "; ".
> Answer "NOT FOUND" rather than guessing. Write <dir>/answers.json as `[{id, answer, where,
> confidence}]`, and report which files you read and any low-confidence answers.

## Results so far

| Paper | full | slim | baseline (pdftotext) | Notes |
|---|---:|---:|---:|---|
| 2611.34624 | 50/50 | 50/50 | 49/50 | The baseline guessed 6 of its 8 figure questions (low/medium confidence) and got one wrong. Full and slim were high confidence on every answer. |
| 2611.34624, `--set hard` | 40/40 | 39/40 | 25/40 | Questions aimed at charts, diagrams, tables and equations. Baseline: charts 3/8, diagrams 1/8, tables 3/6. Slim's miss (h25) left out a bold "Total" that its part file shows. |
