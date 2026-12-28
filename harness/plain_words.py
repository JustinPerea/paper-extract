"""What a report means for somebody who only wants to use the paper: what is missing, where, how much that is, and what to do next.

validate.py puts these lines at the top of out/validation_report.md, and `paper-extract run` prints them at its end. They change no verdict."""
import html
import json
import re
from collections import Counter

from safetext import code, esc, unescaped

HEADING = "## In plain words"
PANDOC_COUNT = "HTML, pictures and links in the finished files that the converter did not write, by pandoc's reading"
RUN_SUMMARY = "_PAPER_EXTRACT_RUN_SUMMARY"  # The command prints the explanation after the validation stage.
_AXES = "The x and y axes may be reversed in the measured values for "
CHECK_AXES = "Check both axes against the printed page before using the flagged chart values."
_ADDRESS = re.compile(r"https?|www|doi|(?:[a-z0-9]+ )+(?:com|org|net|io|edu|gov|ai|co)\b")
# failures that make the text or the numbers wrong, not only incomplete
_WRONG = {"table rows differ from the page": "Some table rows do not match the page. Take the numbers of these rows from the PDF:",
          "table cells differ between CSV and Markdown": "Some table cells differ between the CSV file and paper.md. Take the numbers of these tables from the PDF:",
          "table number multiplicity": "Some tables lost a number on the way to paper.md. Take the numbers of these tables from the PDF:"}
_OTHER = {"figures missing from the build": "A figure is missing, because LaTeX could not place it", "figure files": "A figure file could not be used",
          "saved note references": "A saved note names a destination that is missing, inconsistent or could not be verified (section 4c)",
          "no reference entries parsed": "The reference list was not found", "references": "Entries of the reference list are missing",
          "unresolved refs": "A reference in the text points to nothing (??)", "figures": "A figure is missing in paper.md", "tables": "A table is missing in paper.md",
          "other numbers": "A number is not the one that the PDF prints", "order of sentences": "Sentences stand in another order than in the PDF", "wrong place": "A caption, a section, a note or a reference stands at the wrong place",
          "raised characters": "A raised or lowered character is not the one that the PDF prints", "order of paragraphs": "Paragraphs stand in another order than in the PDF",
          "another title": "The title is not the paper's", "text not in the PDF": "paper.md has text that the PDF does not print", "words joined or cut": "Words are joined or cut in another way than in the PDF",
          "other captions or headings": "A caption or a heading is not as the PDF prints it", "code not in the PDF": "A piece of code has something that the PDF does not print",
          "symbols not in the PDF": "A symbol is not the one that the PDF prints", "internal characters": "Marks that paper-extract uses while it works were left in the text or in a table",
          "nothing compared": "The PDF has text, and none of it could be compared with paper.md", "drawing text": "The list of the words in a figure differs from the figure", "text among the authors": "Text of the paper stands in the block of the authors", "copied text": "paper.md has a passage more often than the PDF prints it", "signs": "A sign is not the one that the PDF prints", "word order": "Words stand in another order than in the PDF, or a heading has another number",
          "numbered equations": "The number of an equation is missing", "unnumbered equations": "A displayed equation is missing",
          "chart stage stopped": "The charts could not be measured, because a stage of paper-extract stopped with an error", "glyph labels": "A label for an unknown symbol does not fit",
          "fonts not checked": "The fonts of the PDF could not be read, so single letters and symbols can be wrong without a notice",
          "HTML or links from the paper": "Something in paper.md works as HTML or as a link that paper-extract did not write. Do not open it in a program that shows Markdown",
          "claims": "A calculation in agent/claims.json does not hold", "placeholders": "A place holder was left where an object should be"}


# nothing but words of the text is missing or left over: every other failure can make a number or a statement wrong
_ONLY_WORDS = {"unaccounted text", "LaTeX left in the text", "latex commands", "unresolved refs", "references", "no reference entries parsed", "index ranges", "slim view expansion"}
_TURNS = {"no", "not", "nor", "never", "without", "neither", "none", "cannot"}


def _turns(words):
    """Whether one of these words is a number or says "not": without it a sentence says something else."""
    return any(any(c.isdigit() for c in w) or w in _TURNS for w in words)


def as_printed(words, text):
    """The words as the page prints them, with their signs and capitals, or the words themselves when they cannot be found again."""
    m = re.search(r"[\W_]*?".join(map(re.escape, words)), text, re.I) if 0 < len(words) <= 60 else None
    return " ".join((m.group(0) if m else " ".join(words)).split())


def _short(t, n=110):
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0] + " …"


def _said(t, n=110):
    """A piece of the paper's text in quotation marks, as code: none of its characters does anything in Markdown."""
    return code(f'"{_short(t, n)}"')


def _kind(words):
    t = " ".join(words)
    if _ADDRESS.search(t) and len(words) <= 12:
        return "a web address"
    if all(w.isdigit() for w in words):
        return "a number" if len(words) == 1 else "numbers"
    if all(len(w) == 1 or w.isdigit() for w in words):
        return "symbols of a formula"
    return "a word" if len(words) == 1 else f"{len(words)} words"


def chart_warning(out, objects):
    """Only the measured chart's own orientation warning concerns its values. An image can have a separate warning."""
    figures = [o for o in objects if o.get("kind") == "figure"]
    numbers = Counter(o.get("number") for o in figures)
    flagged = {}
    for o in figures:
        fid = o.get("id")
        if not o.get("orientation_warning") or not fid or f"charts/{fid}.json" not in (o.get("sidecars") or []):
            continue
        chart = out / "charts" / f"{fid}.json"
        try:
            if chart.parent != out / "charts" or chart.parent.is_symlink() or chart.is_symlink() or not chart.is_file():
                continue
            data = json.loads(chart.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("figure") == fid and data.get("orientation_warning") and data.get("values"):
            number = o.get("number")
            flagged[fid] = esc(number if number and numbers[number] == 1 else fid)
    names = list(flagged.values())
    if not names:
        return ""
    which = "Figure " + names[0] if len(names) == 1 else "Figures " + ", ".join(names[:-1]) + " and " + names[-1]
    return _AXES + which + "."


def warning_lines(warnings):
    return ["**Warnings** (do not fail the run):", ""] + [f"- {w}" for w in warnings] + [""] if warnings else []


def failure_label(text):
    """A figure or equation label must not introduce a link, a line break or a verdict delimiter."""
    return esc(re.sub(r"(?i)www\.|[^a-z0-9 ./_-]", "?", text))


def markdown_names(failures, kinds, total=None):
    """Use the judge's file and finding names. A completed report lists only the first ten findings per file."""
    names, counts = dict.fromkeys(failures), Counter(kinds)
    if counts and not any(what in ("HTML", "a link") for _, what in counts):
        names.pop("HTML or links from the paper", None)
    complete = total is None or counts.total() == total
    for (name, what), count in counts.items():
        names[f"{what} in {name}" + (f" - {count} times" if complete and count > 1 else "")] = None
    return names


def markdown_notice(failures, reason, findings, comparison_findings):
    """The same safe explanation for the short report, run summary and reader."""
    lines = [failure_label(reason) + ".", "Use the PDF until the Markdown passes validation."]
    if findings is not None or comparison_findings is not None:
        lines += [""] + [f"- {failure_label(f)}" for f in failures if f != reason]
    if findings is not None:
        lines.append(f"- Findings in the finished files: {findings}")
    if comparison_findings is not None:
        lines.append(f"- Findings in the PDF comparison: {comparison_findings}")
    return lines


def markdown_failure(failures, reason, words, exact, accounted, *, findings=None, comparison_findings=None):
    """A report that needs no further Markdown check. Omit all excerpts and warnings."""
    names = ", ".join(map(failure_label, failures))
    lines = ["# Validation report", "", f"**Verdict: FAIL** (failures: {names})", "", HEADING, "",
             *markdown_notice(failures, reason, findings, comparison_findings), "", "## 1. Text accounting", ""]
    if words is not None:
        lines.append(f"- PDF words: {words}")
    if exact is not None:
        lines.append(f"- Exact 8-gram coverage (strictest view): **{exact:.2f}%**")
    if accounted is not None:
        lines.append(f"- Accounted for: **{accounted:.2f}%**")
    return "\n".join(lines) + "\n"


def explain(verdict, failures, total, missing, added, left, numbers, tables, folder, no_figure_notes=0, install=None, fell_back=None, route="tex", unknown=0, signs=(), order=(), other=(), misplaced=(), halves=0,
            chart_warning="", warnings=()):
    """Lines of Markdown. missing: [(page, missing words in order, the text as printed, the words before it)]; added: [(line, words)] of paper.md that the PDF
    does not print; signs, order and other (numbers): [(page, line, the text as printed, paper.md's text)]; left: [(line, LaTeX command)]; numbers: [(number, page)] that are nowhere in paper.md; tables: messages about table rows."""
    out, decompose = [HEADING, ""], f"`paper-extract decompose {folder}`"
    notes = (f"{no_figure_notes} figure{'s have' if no_figure_notes != 1 else ' has'} no description yet, only the words printed in {'them' if no_figure_notes != 1 else 'it'}. "
             f"{decompose} lets an AI agent write what they show. Leave it out if you only need the text and the tables.") if no_figure_notes else ""
    if verdict == "SCAN":
        out += ["The paper is a scan, so its text was read from pictures of the pages. Nothing was lost between that reading and paper.md, but letters and digits that were read "
                "wrongly are not noticed. Compare every number you need with the page.", ""]
    elif verdict == "PASS":
        use = "You can use the text." if chart_warning else "You can use it."
        out += [f"Every word and number that the PDF prints was found in paper.md, and paper.md has no other ones in its running text. {use} The checks do not see a wrong letter or sign "
                "inside a formula, a wrong bracket or punctuation mark, text or a table that was moved past a figure, or a wrong description of a figure. "
                "Compare a formula with the PDF before you calculate with it.", ""]
    n = sum(len(m[1]) for m in missing)
    share = n / max(1, total)
    if verdict == "FAIL":
        # a lost number or "not" first
        missing, added = sorted(missing, key=lambda m: not _turns(m[1])), sorted(added, key=lambda a: not _turns(a[1]))
        if n:
            out.append(f"{n:,} of the {total:,} words that the PDF prints ({share:.2%}) {'is' if n == 1 else 'are'} missing in paper.md or not where {'it' if n == 1 else 'they'} should be:")
            out += [""] + [f"- page {p}: {_kind(w)}, {_said(text)}" + (f", after {_said(before, 60)}" if before else "") for p, w, text, before in missing[:8]]
            if len(missing) > 8:
                pages = sorted({m[0] for m in missing[8:]})
                out.append(f"- and {len(missing) - 8} more places, on page{'s' * (len(pages) != 1)} {', '.join(map(str, pages[:20]))}{' …' if len(pages) > 20 else ''} (section 1)")
        else:
            out += ["Every word that the PDF prints was found in paper.md, but another check failed:", ""]
        if added:
            out.append("- paper.md has words that the PDF does not print there: " + "; ".join(f"line {k}, {_said(' '.join(w), 60)}" for k, w in added[:4])
                       + (f"; and {len(added) - 4} more (section 1)" if len(added) > 4 else ""))
        if left:
            names = list(dict.fromkeys(c for _, c in left))
            out.append(f"- names of LaTeX commands were left in the text: {', '.join(map(code, names[:6]))} (first in line {left[0][0]}). They are no words of the paper")
        for said, places in (("paper.md has another number than the PDF", other), ("paper.md has another sign than the PDF", signs), ("paper.md has other words in this place, or the same in another order", order)):
            out += [f"- {said}: {f'page {p}, ' if p else ''}line {k}: the PDF prints {_said(a, 80)}, paper.md has {_said(b, 80)}" for p, k, a, b in places[:4]]
            if len(places) > 4:
                out.append(f"- and {len(places) - 4} more such places (section 1)")
        if misplaced:
            out += [f"- something stands at the wrong place in paper.md: line {k}: {_said(t, 140)}" for k, t in misplaced[:4]] + ([f"- and {len(misplaced) - 4} more such places (section 1)"] if len(misplaced) > 4 else [])
        if numbers and not n:
            out.append("- numbers that are nowhere in paper.md: " + ", ".join(f"{x} (page {p})" if p else x for x, p in numbers[:8]))
        for f, text in _WRONG.items():
            if f in failures:
                out += [f"- {text}"] + [f"  - {t}" for t in tables[:4]] + ([f"  - and {len(tables) - 4} more (section 2)"] if len(tables) > 4 else [])
        known = {*(["signs"] if signs else []), *(["other numbers"] if other else []), *(["order of sentences", "wrong place", "copied text", "drawing text", "text among the authors", "other captions or headings"] if misplaced else []), *(["raised characters", "symbols not in the PDF"] if signs else []), *(["word order", "other words in place", "words joined or cut"] if order else []), *(["text not in the PDF"] if added else []), "unaccounted text", "inserted/ungrounded text", "LaTeX left in the text", "latex commands", "missing numbers", "missing signed numbers", *_WRONG}
        out += [f"- {_OTHER.get(f, 'The check named ' + chr(34) + f + chr(34) + ' failed; the report below has the details')}" for f in dict.fromkeys(failures) if f not in known]
        out = out if out[-1] == "" else out + [""]
        lost = [w for m in missing for w in m[1]] + [w for _, ws in added for w in ws]
        wrong = [t for t, on in (("a number", numbers or other or any(c.isdigit() for w in lost for c in w) or any("number" in f for f in failures)), ('a "not"', any(w in _TURNS for w in lost)),
                                 ("a sign", signs or "signs" in failures or "missing signed numbers" in failures), ("some words or their order", order), ("a word that was put in", added),
                                 ("what stands where", misplaced or any(f in failures for f in ("order of paragraphs", "order of sentences", "wrong place", "copied text", "text among the authors", "drawing text"))),
                                 ("a table", any("table" in f for f in failures)), ("a figure", any("figure" in f or "chart" in f for f in failures)), ("a formula", any("equation" in f for f in failures)),
                                 ("a reference in a saved note", "saved note references" in failures),
                                 ("a symbol", unknown or any("glyph" in f or "font" in f for f in failures))) if on]
        wrong = wrong or (["something that is not text"] if any(f not in _ONLY_WORDS and f != "inserted/ungrounded text" for f in failures) else [])
        if share >= 0.02:
            out += [f"**Can you use it?** Not as it is: {share:.0%} of the words is too much. Read the pages above in the PDF.", ""]
        elif wrong:
            out += [f"**Can you use it?** Yes, with care: the places above can be wrong or incomplete ({', '.join(wrong)}). Take them from the PDF before you quote or calculate with them. "
                    "Everything else was found.", ""]
        elif share >= 0.002:
            out += ["**Can you use it?** Yes, with care: everything not named here was found. Check the places above in the PDF before you quote them.", ""]
        else:
            out += ["**Can you use it?** Yes. Only words of the text are missing, no number and no \"not\", and everything not named here was found; look up the places above in the PDF.", ""]
    step = []
    # Paths, font names and "installed" can all contain "install" without asking the reader to take action.
    advice = (install or "").partition("; see /")[0]
    if re.search(r"\b(?:install\s+(?:the|a)\b|tlmgr\s+install\b)", advice, re.I):
        step.append(f"{install} Then run the same command again.")
    elif "tlmgr search " in advice:
        step.append(advice.partition("; compile failed")[0] + ".")
    elif fell_back:
        step.append(f"The paper's LaTeX could not be used ({code(_short(fell_back, 160))}), so the text comes from the PDF. Tables and formulas are better when the LaTeX works.")
    elif install:
        step.append(f"{install}.")
    if "saved note references" in failures:
        step.append("Check the destinations listed in section 4c against the source, correct the saved notes and run the conversion again.")
    if verdict == "FAIL" and set(failures) != {"saved note references"}:
        step.append(f"{decompose} lets an AI agent repair the title block, tables, formulas and figure texts. It cannot add a sentence that the conversion lost: that is a "
                    "gap in paper-extract, and nothing is wrong on your side."
                    + (" Reading the PDF instead of the LaTeX can help: add `--route pdf`." if route == "tex" and share >= 0.02 else ""))
    elif verdict != "FAIL" and notes:
        step.append(notes)
    if unknown:
        step.insert(0, f"{unknown} symbol{'s' * (unknown != 1)} could not be read and {'are' if unknown != 1 else 'is'} shown as ⍰; look {'them' if unknown != 1 else 'it'} up in the PDF.")
    if halves:
        out += [f"{'A figure or a table stands' if halves == 1 else f'Figures or tables stand in {halves} places'} in the middle of a sentence in paper.md, as in the paper's source. The sentence goes on behind it.", ""]
    if chart_warning:
        step.insert(0, CHECK_AXES)
        warnings = [chart_warning, *(w for w in warnings if w != chart_warning)]
    out += ["**Next step:** " + (" ".join(step) if step else "none; nothing is left to do."), ""]
    return out + warning_lines(warnings)


def from_report(text):
    """The lines of this section in a report, without Markdown's signs, for the terminal."""
    m = re.search(re.escape(HEADING) + r"\n+(.*?)(?=\n## |\n\*\*Warnings|\Z)", text, re.S)
    if not m:
        return ""
    said = m.group(1)
    # The command normally leaves the warning list in the report. Keep the reason for checking the axes with the next step.
    warning = re.compile(r"\n\*\*Warnings\*\*[^\n]*\n\n- (" + re.escape(_AXES) + r"[^\n]+)").match(text, m.end())
    if warning:
        said = said.replace("**Next step:**", warning[1] + "\n\n**Next step:**", 1)
    return html.unescape(unescaped(re.sub(r"\*\*|(?<!\\)`", "", said))).strip()
