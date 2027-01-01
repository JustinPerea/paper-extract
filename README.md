<div align="center">

# paper-extract

**Turns a research paper into Markdown, CSV and JSON for your agent,<br>then checks the result against the PDF and flags what’s uncertain.**

[Agent prompt](#give-it-to-your-agent) · [What an agent reads](#what-an-agent-reads) · [Results](#how-close-it-gets) · [How it works](#how-it-works) · [Limits](#limits) · [Roadmap](#roadmap)

</div>

<p>
<picture>
  <source media="(max-width: 900px) and (prefers-color-scheme: dark)" srcset="docs/assets/hero-phone-dark.svg">
  <source media="(max-width: 900px)" srcset="docs/assets/hero-phone-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <img src="docs/assets/hero-light.svg" alt="Left, part of a paper with a sentence, a line chart and a table. Right, what the agent reads instead: the sentence in paper.md, the chart’s 21 values in charts/fig1.csv and the table in tables/table01.csv. Below, the verdict PASS: every word and number the PDF prints was found in paper.md.">
</picture>
</p>

<sub>An [example page](docs/example/README.md) we made up, and what the tool wrote from it. The chart values were measured from the drawing and are rounded here.</sub>

Research papers are written for people. Give an agent the plain text of a PDF and it may read thousands of words to find one number. A
chart can turn into a list of labels with no way to tell which line is which.

I built paper-extract so an agent can find an answer with fewer tokens and show me where to check it on the page.

## Give it to your agent

Copy this into Claude Code, Codex, Cursor or another coding agent, and fill in the paper and your question. You need macOS or Linux. The
agent checks which programs are missing and asks before it installs one.

```text
Set up paper-extract and use it to answer my question about a paper.

Paper: <a PDF file, an arXiv link or a DOI>
Question: <what you want to know>

1. Clone https://github.com/JustinPerea/paper-extract into a new folder.
   Read docs/agent-guide.md there and follow it.
2. Install it in its own .venv and run `paper-extract doctor`.
3. Convert the paper with `paper-extract run`. Keep the optional chart
   readers off and don't run `decompose` or `extract`. Those call AI
   models and can cost money.
4. Read out/validation_report.md. Tell me the verdict and what failed.
5. Answer from the converted files. Read their index first, then only
   the section, figure or table you need. Compare each number with the PDF
   page, and tell me the page.
6. Tell me what is uncertain.

Ask me before you install system packages, use sudo or do anything that
costs money. If a step fails, stop and show me the error. A FAIL verdict
on the paper is a result: tell me about it and go on.
```

Prefer to do it yourself? [Install it](docs/install.md), then [convert a paper](docs/use.md).

## What an agent reads

<p>
<picture>
  <source media="(max-width: 900px) and (prefers-color-scheme: dark)" srcset="docs/assets/reading-phone-dark.svg">
  <source media="(max-width: 900px)" srcset="docs/assets/reading-phone-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/reading-dark.svg">
  <img src="docs/assets/reading-light.svg" alt="To find how warm the tea in the steel cup is after 60 minutes, the agent reads the index, then the Results section, then the values of Figure 1. Below, two bars from the reading test: the plain text of the PDF took about 66,000 input tokens per question at the median, with 82 of 120 answers correct. The paper-extract files took about 8,000, with 118 of 120 correct.">
</picture>
</p>

In a test of an earlier version, Claude Haiku 5.5 answered the same 120 questions about four papers, once from the plain text and once from the
paper-extract files. On chart questions it got 30 of 32 right from the files and 7 of 32 from the plain text. The files included tables
and notes an agent wrote. `decompose` adds those with an AI model and can cost money. The prompt above leaves it out, so your results can
differ.
[How we ran the reading test](docs/results.md#reading-test)

## How close it gets

<p>
<picture>
  <source media="(max-width: 900px) and (prefers-color-scheme: dark)" srcset="docs/assets/results-phone-dark.svg">
  <source media="(max-width: 900px)" srcset="docs/assets/results-phone-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/results-dark.svg">
  <img src="docs/assets/results-light.svg" alt="Of 30 previously unseen papers, 3 passed every required check, all 30 reached 99% word coverage and 19 reached 99.9%. Of 85 papers used during development, 15 passed. Among the 84 with scores, 78 reached 99% and 54 reached 99.9%.">
</picture>
</p>

**3 of 30 previously unseen papers passed every required check.** The other 27 failed validation. The tool accounted for an average of
99.82% of the PDF words per paper. Six papers failed even with every word accounted for.

**15 of 85 papers we used while building the tool passed every required check.** Of the rest, 69 failed validation and one conversion
stopped with an error. Word coverage averaged 99.66% across the 84 papers with a score.

We later checked every page of 13 of these papers, and only the math in the other two. We found errors the reports missed in 14 of the 15.
Of the eight converted from PDFs, two had scrambled math, two others had table errors, and the remaining four had caption, heading or
reference errors. In the seven papers with LaTeX source, we found no incorrect numerical values, mathematical signs, equations or table
entries. Six of them had smaller errors, such as a title cut in half. Four of the 15 also contain symbols the tool could not read, marked
with `⍰`.
[What we found in the papers that passed](docs/results.md#papers-that-passed)

A word counts if the tool found it or a rule left it out, as with repeated page headers. A number can still land in the wrong column.
The report lists what failed. The two tests used different papers, systems and versions.
[How we measured the conversions](docs/results.md#conversion-test)

## How it works

<p>
<picture>
  <source media="(max-width: 900px) and (prefers-color-scheme: dark)" srcset="docs/assets/pipeline-phone-dark.svg">
  <source media="(max-width: 900px)" srcset="docs/assets/pipeline-phone-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/pipeline-dark.svg">
  <img src="docs/assets/pipeline-light.svg" alt="A paper is read from its LaTeX source when it has one, and from the PDF when the source is missing or fails. Both give Markdown, CSV and JSON. A check compares them with the original PDF and ends in one of three verdicts: PASS, SCAN or FAIL.">
</picture>
</p>

`run` needs no subscription when the optional chart readers are off. Those readers, `decompose` and `extract` can send a paper to a model
provider and cost money. [What runs where, and what it costs](docs/safety.md)

## Limits

- **A `PASS` can still hide a wrong number.** Compare the numbers you use with the page, including the column and the unit.
- **A `PASS` can hide scrambled math** when the PDF stores its characters in the wrong order, because the checks compare with that stored
  text, or when the tool misplaces parts of a fraction. We have not looked for this in the 3 unseen papers that passed.
- **A `PASS` can hide a wrong exponent in a sentence.** A raised number or letter can turn into a footnote mark or drop to the line, and the check does not notice.
- **Subscripts from a PDF are often written flat.** `f0` can mean f with a subscript 0, and the check does not say so.
- **Tables** the reader doesn’t recognize can stay as text.
- **Charts.** A line can be assigned to the wrong axis or series.
- **Equations** from a PDF can lose their layout, or show `⍰` for a missing symbol.
- **Scans and notes.** OCR can misread a digit, and a note written by an agent can describe the wrong figure.
- **Code in papers.** Building a paper’s LaTeX source runs code that came with it, and Linux has no sandbox by default. Convert papers you
  trust, or use `--route pdf`, which skips the LaTeX.

[All known limits](docs/limits.md)

## Roadmap

My goal is a shared, searchable library of openly licensed papers that people can convert and check once. Readers could contribute papers
to it. When an agent looks up a paper, paper-extract would check the library first. That library is still a plan.

<p>
<picture>
  <source media="(max-width: 900px) and (prefers-color-scheme: dark)" srcset="docs/assets/roadmap-phone-dark.svg">
  <source media="(max-width: 900px)" srcset="docs/assets/roadmap-phone-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/roadmap-dark.svg">
  <img src="docs/assets/roadmap-light.svg" alt="Works today: give it a paper, convert and check, your agent reads it. Planned: search by question, with Exa as one of several options; look in a shared library before converting; repair small errors when the printed page supports it; share a conversion after it passes review.">
</picture>
</p>

I plan a tutorial video that shows a full conversion and how to review its report.

## More

- [Install](docs/install.md), also without TeX
- [Use](docs/use.md): convert, read the files, interpret the report, other inputs
- [Agent guide](docs/agent-guide.md): what the prompt above asks your agent to follow
- [Results](docs/results.md): every number, and how we measured it
- [Limits](docs/limits.md), [isolation and cost](docs/safety.md)
- [How each stage works](harness/README.md). [AGENTS.md](AGENTS.md): how to change the code

## License

[GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`).
