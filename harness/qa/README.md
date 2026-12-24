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
| 1602.03837 (PDF only) | 49/50 → 50/50 | 50/50 | 45/50 | Full missed the radical extent in ηc (fixed, rerun). Baseline: 5 chart questions not found. |
| 2001.08361 | 50/50 | 50/50 | 50/50 | Vector charts keep their labels in the text layer. |
| 2611.31334 | 49/50 → 50/50 | 49/50 → 50/50 | 48/50 | Both missed the arXiv version (header fixed, rerun). Baseline: 2 diagram questions not found. |
| 2611.33634 (PDF only) | 50/50 | 50/50 | 47/50 | Baseline: 1 chart and 2 diagram questions not found. |
| 2611.34234 | 49/50 | 50/50 | 50/50 | Full's miss (q20) was a reader slip; the table row is correct. |
| 2611.34722 | 49/50 → 50/50 | 50/50 | 48/50 | Full followed an agent note that had a sign wrong (fixed, rerun). Baseline: 2 chart values wrong. |
| 2611.34867 | 50/50 | 50/50 | 49/50 | Baseline: 1 diagram question not found. |
| 1602.03837, `--set hard` (PDF only) | 32/40 → 40/40 | 32/40 → 40/40 | 21/40 | Initial run missed 8 unmeasured curve values in outlined-text vector figures (Figs 1–4); fixed by `chart_points.py` `ocr_vector` fallback (`qa/hard_rerun/`). Baseline: charts 0/10, diagrams 0/6. |
| 2001.08361, `--set hard` | 40/40 | 40/40 | 34/40 | Baseline: charts 5/11 (missing legends/curves in text layer). |
| 2611.31334, `--set hard` | 40/40 | 40/40 | 30/40 | Baseline: charts 3/10, diagrams 2/5. |
| 2611.33634, `--set hard` (PDF only) | 40/40 | 40/40 | 24/40 | Baseline: charts 2/10, diagrams 3/9, multihop 5/7. |
| 2611.34234, `--set hard` | 40/40 | 40/40 | 38/40 | Baseline re-solved model equations in Python for Fig 1, missing only 2 graphic labels in Fig 2. |
| 2611.34722, `--set hard` | 40/40 | 40/40 | 19/40 | Baseline: charts 1/16, multihop 2/8. |
| 2611.34867, `--set hard` | 39/40 → 40/40 | 39/40 → 40/40 | 30/40 | Initial run missed h2 (uncalibrated symlog x-axis in Fig 2); fixed by symlog/`10^k` log10 axis calibration (`qa/hard_rerun/`). Baseline: charts 3/10, diagrams 2/5. |

An arrow marks a condition rerun after a fix; the rerun answers and results are in `<paper>/qa/rerun/` or `<paper>/qa/hard_rerun/`.

### Eight-paper hard set: ablations and baselines (320 questions, Claude Opus 5.5)

Archived in `<paper>/qa/hard/`, `<paper>/qa/hard_rerun/`, `<paper>/qa/hard_ablation/`, and `<paper>/qa/hard_firecrawl/`:

| Condition | Chart (85) | Diagram (35) | Equation (51) | Table (46) | Multi-hop (55) | Caption (24) | Unanswerable (24) | Total (320) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| full (post-fix; initial 311/320) | 85 | 35 | 51 | 46 | 55 | 24 | 24 | **320 (100.0%)** |
| slim (post-fix; initial 310/320) | 85 | 35 | 51 | 45 | 55 | 24 | 24 | **319 (99.7%)** |
| multimodal (`pdftotext` + 150 dpi page PNGs) | 82 | 34 | 51 | 45 | 55 | 24 | 24 | **315 (98.4%)** |
| deterministic-only (no `agent/` notes) | 71 | 19 | 51 | 45 | 51 | 24 | 24 | **285 (89.1%)** |
| Firecrawl `/v2/parse` | 44 | 20 | 49 | 43 | 46 | 23 | 24 | **249 (77.8%)** |
| baseline (`pdftotext`) | 25 | 10 | 51 | 43 | 45 | 23 | 24 | **221 (69.1%)** |

### Four-paper frozen one-shot held-out set (120 questions, zero fixes or reruns)

Four previously untested papers (ResNet `1512.03385`, DPO `2305.18290`, Behavioral Sink `2611.32084`, SCATTER `2611.34798`), 30 hard questions each, run via `harness/qa/run_track_b.py` in isolated Claude Opus 5.5 sandboxes (`<paper>/qa/frozen_heldout/`):

| Condition | Chart (32) | Diagram (16) | Equation (16) | Table (20) | Multi-hop (16) | Caption (8) | Unanswerable (12) | Total (120) | Wall s/paper | Turns/paper | List cost/paper |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| full | 32 | 16 | 16 | 20 | 16 | 8 | 12 | **120 (100.0%)** | 32.0 s | 9.5 | $0.66 |
| slim | 32 | 16 | 16 | 20 | 16 | 8 | 12 | **120 (100.0%)** | 39.5 s | 21.0 | $0.73 |
| multimodal (`pdftotext` + PNGs) | 32 | 16 | 16 | 20 | 16 | 8 | 12 | **120 (100.0%)** | 39.0 s | 13.0 | $0.68 |
| deterministic-only (no `agent/`) | 26 | 6 | 16 | 20 | 15 | 8 | 12 | **103 (85.8%)** | 77.8 s | 22.5 | $0.98 |
| baseline (`pdftotext`) | 7 | 5 | 15 | 20 | 15 | 8 | 12 | **82 (68.3%)** | 40.4 s | 6.0 | $0.49 |

### Track D follow-up: cross-family readers and open-source parsers (complete)

Uses the exact same 120 frozen questions (`papers/<id>/qa/frozen_heldout/questions.json`).
Question JSON identity, one-to-one answer coverage, and grade freshness were verified
by a separate analysis script with zero unresolved hand-review items. All 18 conditions
ran through the same directory-confined OpenRouter tool-calling loop at medium
reasoning effort (`read_image` enabled only in `multimodal`, zero figure PNGs in
text-only bundles).

| Reader | Input | Chart (32) | Diag. (16) | Eq. (16) | Table (20) | M-hop (16) | Capt. (8) | Unans. (12) | Total (120) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Claude Opus 5.5 | Full bundle | 30 | 16 | 16 | 20 | 16 | 8 | 12 | **118/120 (98.3%)** |
| Claude Opus 5.5 | Slim view | 31 | 16 | 16 | 20 | 16 | 8 | 12 | **119/120 (99.2%)** |
| Claude Opus 5.5 | Text + page PNGs | 32 | 16 | 15 | 20 | 16 | 8 | 12 | **119/120 (99.2%)** |
| Claude Opus 5.5 | Deterministic-only | 25 | 6 | 16 | 20 | 16 | 8 | 12 | **103/120 (85.8%)** |
| Claude Opus 5.5 | Plain `pdftotext` | 12 | 12 | 15 | 19 | 16 | 8 | 12 | **94/120 (78.3%)** |
| Claude Opus 5.5 | `pymupdf4llm` Markdown | 14 | 14 | 16 | 20 | 16 | 8 | 12 | **100/120 (83.3%)** |
| Claude Opus 5.5 | Marker (CPU) Markdown | 5 | 8 | 15 | 20 | 15 | 8 | 12 | **83/120 (69.2%)** |
| Claude Opus 5.5 | Docling 2.55.1 Markdown | 5 | 7 | 13 | 20 | 16 | 8 | 12 | **81/120 (67.5%)** |
| GPT-5.4 | Full bundle | 30 | 16 | 16 | 20 | 16 | 8 | 10 | **116/120 (96.7%)** |
| GPT-5.4 | Slim view | 30 | 16 | 16 | 20 | 16 | 8 | 11 | **117/120 (97.5%)** |
| GPT-5.4 | Text + page PNGs | 32 | 16 | 16 | 20 | 16 | 8 | 11 | **119/120 (99.2%)** |
| GPT-5.4 | Deterministic-only | 26 | 7 | 16 | 20 | 15 | 8 | 10 | **102/120 (85.0%)** |
| GPT-5.4 | Plain `pdftotext` | 8 | 7 | 15 | 20 | 16 | 8 | 10 | **84/120 (70.0%)** |
| Gemini 3.1 Pro | Full bundle | 31 | 16 | 16 | 20 | 16 | 8 | 12 | **119/120 (99.2%)** |
| Gemini 3.1 Pro | Slim view | 31 | 16 | 16 | 20 | 16 | 8 | 12 | **119/120 (99.2%)** |
| Gemini 3.1 Pro | Text + page PNGs | 17 | 15 | 16 | 20 | 16 | 8 | 12 | **104/120 (86.7%)** |
| Gemini 3.1 Pro | Deterministic-only | 20 | 5 | 16 | 20 | 15 | 8 | 12 | **96/120 (80.0%)** |
| Gemini 3.1 Pro | Plain `pdftotext` | 11 | 7 | 15 | 17 | 16 | 8 | 12 | **86/120 (71.7%)** |

Archives: `papers/<id>/qa/frozen_heldout_claude_or/`, `papers/<id>/qa/frozen_heldout_gpt/`,
and `papers/<id>/qa/frozen_heldout_gemini/`; parser Markdown is in
`qa/frozen_heldout/parsers/`. Local Docling version: 2.55.1. Marker initially segfaulted
on Apple Silicon MPS/multi-threaded CPU and succeeded on all four PDFs once pinned to
single-threaded CPU (`TORCH_DEVICE=cpu`, `OMP/MKL/OPENBLAS=1`, `--disable_multiprocessing`,
via `run_track_d.py parse-marker`).

**Comparability limits:** Track B used the Claude CLI (and had the two-PNG staging leak on
`2611.34798`); all 18 Track D rows use one matched, strictly text-only OpenRouter tool loop.
No Firecrawl result exists on this held-out set. These four papers were already processed
by the extraction harness (held out from the earlier hard-QA set, not unseen ingestion tests),
and question authorship remains Claude-family.

**Failures exposed (frozen artifacts left untouched):**
1. *Track B PNG staging leak:* `run_track_b.py` copied `out/figures/` without
   filtering `*.png`, so Track B Claude Opus 5.5 opened `figures/fig3.png` and
   `figures/fig6.png` on `2611.34798` to read `h3` (0.0088) and `h4` (0.44) by
   eye (the other three papers had zero image reads and scored 30/30 text-only
   for Gemini). Fixed in `run_track_b.py` with a regression test in `test_track_d.py`.
2. *Bundle visual coverage gap:* SCATTER (`2611.34798`) figure-3 and figure-6
   transcriptions explicitly omit plotted values, leaving HIF1A (~0.44, `h4`)
   and the CD8 T-cell peak (~0.0088, `h3`) absent from text. GPT-5.4 abstained
   on both; Gemini missed `h4` (giving top y-tick `0.4`) and guessed the top
   y-tick `0.009` on `h3`.
3. *Abstention / provenance leakage:* On `2611.32084` unanswerable questions,
   GPT-5.4 computed an unreported R² itself (`h28`: ~0.90 across full, slim,
   and multimodal) and quoted an extraction-added slope (`h29`: `1.64` in full)
   despite the question asking for a paper-reported value.

**Telemetry limits:** Wall times include HTTP retry waits and are not clean
inference timings. Archived completed-session costs total $42.505 (Claude Opus 5.5 across all 8 rows: $2.709 full, $5.214 slim, $5.189 multimodal, $21.630 det_only, $2.634 pdftotext, $1.574 pymupdf4llm, $1.885 marker, $1.670 docling),
$9.688 (GPT-5.4 across 5 rows: $1.074 full, $1.263 slim, $2.050 multimodal), and $7.499 (Gemini 3.1 Pro across 5 rows: $0.260 full, $0.756 slim, $1.591 multimodal). Failed sessions
may have incurred unrecorded usage; these sums are not the complete experiment bill.

Offline runner checks:
`python -m unittest discover -s harness/qa -p test_track_d.py -v`.
They verify that failed batches do not exit successfully and that subset retries
retain all saved conditions in the grading output.

### Track E: single-query RAG and token-cost evaluation (840 isolated sessions)

Answers each of the exact same 120 frozen held-out questions in its own fresh, isolated
OpenRouter tool-calling session (`harness/qa/run_single_query.py`, `reasoning.effort = "low"`,
zero shared cross-question context, zero figure PNGs in text-only bundles, `read_images`
enabled only in `multimodal`), with 0 unresolved review items across all 840 sessions.
Full breakdown and per-paper metrics live in a separate QA record, and the
reproducible LaTeX table/macros are built by a separate script for the manuscript.

| Reader | Input | Correct (120) | Chart (32) | Mean in tok | Median in tok | Cost/q | Total cost | Turns/q | Wall/q | Imgs/q |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Claude Haiku 5.5 | Full bundle | **118/120 (98.3%)** | 30/32 | 70,522 | 59,062 | $0.00750 | $0.900 | 5.62 | 6.8s | 0.00 |
| Claude Haiku 5.5 | Slim view | **118/120 (98.3%)** | 30/32 | 37,503 | 8,150 | $0.00407 | $0.488 | 3.84 | 5.0s | 0.00 |
| Claude Haiku 5.5 | Text + page PNGs | **114/120 (95.0%)** | 28/32 | 82,876 | 64,416 | $0.00888 | $1.065 | 7.17 | 14.8s | 1.59 |
| Claude Haiku 5.5 | Plain `pdftotext` | **82/120 (68.3%)** | 7/32 | 83,599 | 66,370 | $0.00908 | $1.090 | 7.03 | 10.5s | 0.00 |
| Gemini 3.8 Flash | Full bundle | **119/120 (99.2%)** | 31/32 | 57,404 | 31,276 | $0.02259 | $2.710 | 6.91 | 18.8s | 0.00 |
| Gemini 3.8 Flash | Slim view | **118/120 (98.3%)** | 31/32 | 52,595 | 24,138 | $0.02112 | $2.534 | 6.36 | 18.8s | 0.00 |
| Gemini 3.8 Flash | Text + page PNGs | **108/120 (90.0%)** | 22/32 | 58,582 | 33,803 | $0.02556 | $3.068 | 8.60 | 28.9s | 2.79 |

Archives: `papers/<id>/qa/single_query_haiku55/` and `papers/<id>/qa/single_query_gemini38f/`.
Offline checks: `.venv/bin/python -m unittest discover -s harness/qa -p test_single_query.py -v`.

### These scores describe earlier bundles

Every reading-test score on this page was measured before Round 40 (22 and 23 December 2026) rebuilt all 20 papers. Nothing was rerun, because
the runs cost money. The 120-question tests used private bundles from the time of code revision `e9d7e9e`.
The bundles are outside this history. Later conversions are separate.

What changed in the four papers of the 120-question set (Tracks B, D and E):

| Paper | `full` view | `slim` view, files changed | `paper.md` lines removed / added | Questions about a figure whose note changed |
|---|---|---:|---:|---|
| 1512.03385 | `paper.md` | 6 of 56 | 9 / 11 | h4-h9, h12, h22 |
| 2305.18290 | `paper.md` | 4 of 41 | 34 / 67 | h1-h4, h8 |
| 2611.32084 | `paper.md` | 10 of 32 | 32 / 55 | h4-h6, h8, h11, h22, h27, h29 |
| 2611.34798 | `paper.md` | 12 of 31 | 86 / 168 | h1-h12, h24, h26, h27 |

- **Can change:** the *Full*, *Slim* and *Deterministic-only* rows of Tracks B, D and E, and the `slim` row of the 48-question
  crop test (Track 4.3). 36 of the 120 questions concern a changed figure note. The two values most text-only readers missed
  (2611.34798 h3, 0.0088, and h4, 0.442) are now in the notes, so those rows could rise. No table or figure data file of
  these papers changed.
- **Cannot change:** the *Text + page PNGs*, `pdftotext`, `pymupdf4llm`, Marker and Docling rows. They never read our bundle.
- The 50-question sets and the eight-paper hard set also used bundles from before Round 40. All of those papers were
  rebuilt since, so their *full*, *slim* and *deterministic-only* rows have the same caveat.

The saved QA data and the two analysis scripts are separate from this checkout.
The commands need the environment variable
`OPENROUTER_API_KEY`, set to an OpenRouter API key. The costs are what the same rows cost last time, without failed attempts:

```bash
# Track D, 3 readers x 3 rows: about $40 (Claude $29.55, GPT $5.83, Gemini $4.97)
# without det_only, the expensive row: about $11
python harness/qa/run_track_d.py xfamily-eval --tag claude_r40 --model anthropic/claude-opus-5.5 --effort medium --conds full slim det_only
python harness/qa/run_track_d.py xfamily-eval --tag gpt_r40    --model openai/gpt-5.4 --effort medium --conds full slim det_only
python harness/qa/run_track_d.py xfamily-eval --tag gemini_r40 --model google/gemini-3.1-pro-preview --effort medium --conds full slim det_only

# Track E, 2 readers x 2 rows: about $7 (Haiku $1.39, Gemini $5.24)
python harness/qa/run_single_query.py run --tag haiku55_r40  --model anthropic/claude-haiku-5.5 --effort low --conds full slim --budget-usd 8
python harness/qa/run_single_query.py run --tag gemini38f_r40 --model google/gemini-3.8-flash --effort low --conds full slim --budget-usd 8
```

Building the bundles for these runs is free and was checked on 23 December for all four papers.

### Track 4: metered `decompose`, cross-model `--audit`, and visual crop QA

- **4.1 Metered `decompose` (`claude-sonnet-5-5`, Seatbelt):** `hubble-1929` PASS ($0.175, 163.6s), `1602.03837` PASS ($0.366, 239.7s), `1810.04805` PASS ($0.439, 96.8s); breaks even against Track E Haiku 5.5 `multimodal` after 37–91 single-shot queries.
- **4.2 Cross-model `--audit` (`codex` on existing `PASS` bundles):** 9/9 focus passes (`figures`, `tables`, `claims` × 3 routes: `1512.03385` TeX, `1602.03837` PDF, `hubble-1929` scanned PDF+OCR) returned `updated_pass` with concrete factual/attribution fixes and 0 rollbacks. These corrections were made on copies and never reached the corpus. Round 40 repeated the audit on all 20 papers, checked each correction against the source, and copied the accepted ones.
- **4.3 Visual QA (`harness/qa/run_crop_baseline.py`, 48 frozen chart+diagram questions × 3 = 144 `claude-haiku-5-5` sessions):** `slim` **45/48 (93.8%, 6.25s, $0.00385/q)** vs. `multimodal` 150 dpi **48/48 (100.0%, 8.46s, $0.00266/q)** vs. `multimodal_crop` 150 dpi + 350-DPI `crop_region.py` **48/48 (100.0%, 12.26s, $0.00409/q, 1.02 crops/q)**.
