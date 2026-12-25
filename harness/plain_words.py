"""What a report means for somebody who only wants to use the paper: what is missing, where, how much that is, and what to do next.

validate.py puts these lines at the top of out/validation_report.md, and `paper-extract run` prints them at its end. They change no verdict."""
import html
import re

from safetext import code

HEADING = "## In plain words"
_ADDRESS = re.compile(r"https?|www|doi|(?:[a-z0-9]+ )+(?:com|org|net|io|edu|gov|ai|co)\b")
# failures that make the text or the numbers wrong, not only incomplete
_WRONG = {"table rows differ from the page": "Some table rows do not match the page. Take the numbers of these rows from the PDF:",
          "table cells differ between CSV and Markdown": "Some table cells differ between the CSV file and paper.md. Take the numbers of these tables from the PDF:",
          "table number multiplicity": "Some tables lost a number on the way to paper.md. Take the numbers of these tables from the PDF:"}
_OTHER = {"figures missing from the build": "A figure is missing, because LaTeX could not place it", "figure files": "A figure file could not be used",
          "no reference entries parsed": "The reference list was not found", "references": "Entries of the reference list are missing",
          "unresolved refs": "A reference in the text points to nothing (??)", "figures": "A figure is missing in paper.md", "tables": "A table is missing in paper.md",
          "numbered equations": "The number of an equation is missing", "unnumbered equations": "A displayed equation is missing",
          "chart stage stopped": "The charts could not be measured, because a stage of paper-extract stopped with an error", "glyph labels": "A label for an unknown symbol does not fit",
          "fonts not checked": "The fonts of the PDF could not be read, so single letters and symbols can be wrong without a notice",
          "claims": "A calculation in agent/claims.json does not hold", "placeholders": "A place holder was left where an object should be"}


def as_printed(words, text):
    """The words as the page prints them, with their signs and capitals, or the words themselves when they cannot be found again."""
    m = re.search(r"[\W_]*?".join(map(re.escape, words)), text, re.I) if 0 < len(words) <= 60 else None
    return " ".join((m.group(0) if m else " ".join(words)).split())


def _short(t, n=110):
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0] + " …"


def _kind(words):
    t = " ".join(words)
    if _ADDRESS.search(t) and len(words) <= 12:
        return "a web address"
    if all(w.isdigit() for w in words):
        return "a number" if len(words) == 1 else "numbers"
    if all(len(w) == 1 or w.isdigit() for w in words):
        return "symbols of a formula"
    return "a word" if len(words) == 1 else f"{len(words)} words"


def _said(t, n=110):
    """A piece of the paper's text in quotation marks, as code: none of its characters does anything in Markdown."""
    return code(f'"{_short(t, n)}"')


def explain(verdict, failures, total, missing, added, left, numbers, tables, folder, no_figure_notes=0, install=None, fell_back=None, route="tex", unknown=0):
    """Lines of Markdown. missing: [(page, missing words in order, the text as printed, the words before it)]; added: [(line, words)] of paper.md that the PDF
    does not print; left: [(line, LaTeX command)]; numbers: [(number, page)] that are nowhere in paper.md; tables: messages about table rows."""
    out, decompose = [HEADING, ""], f"`paper-extract decompose {folder}`"
    notes = (f"{no_figure_notes} figure{'s have' if no_figure_notes != 1 else ' has'} no description yet, only the words printed in {'them' if no_figure_notes != 1 else 'it'}. "
             f"{decompose} lets an AI agent write what they show. Leave it out if you only need the text and the tables.") if no_figure_notes else ""
    if verdict == "SCAN":
        out += ["The paper is a scan, so its text was read from pictures of the pages. Nothing was lost between that reading and paper.md, but letters and digits that were read "
                "wrongly are not noticed. Compare every number you need with the page.", ""]
    elif verdict == "PASS":
        out += ["Every word and number that the PDF prints was found in paper.md. You can use it.", ""]
    n = sum(len(m[1]) for m in missing)
    share = n / max(1, total)
    if verdict == "FAIL":
        if n:
            out.append(f"{n:,} of the {total:,} words that the PDF prints ({share:.2%}) {'is' if n == 1 else 'are'} missing in paper.md or not where {'it' if n == 1 else 'they'} should be:")
            out += [""] + [f"- page {p}: {_kind(w)}, {_said(text)}" + (f", after {_said(before, 60)}" if before else "") for p, w, text, before in missing[:8]]
            if len(missing) > 8:
                pages = sorted({m[0] for m in missing[8:]})
                out.append(f"- and {len(missing) - 8} more places, on page{'s' * (len(pages) != 1)} {', '.join(map(str, pages[:20]))}{' …' if len(pages) > 20 else ''} (section 1)")
        else:
            out += ["Every word that the PDF prints was found in paper.md, but another check failed:", ""]
        if added:
            out.append("- paper.md has words that the PDF does not print there: " + "; ".join(f"line {k}, \"{_short(' '.join(w), 60)}\"" for k, w in added[:4])
                       + (f"; and {len(added) - 4} more (section 1)" if len(added) > 4 else ""))
        if left:
            names = list(dict.fromkeys(c for _, c in left))
            out.append(f"- names of LaTeX commands were left in the text: {', '.join(map(code, names[:6]))} (first in line {left[0][0]}). They are no words of the paper")
        if numbers and not n:
            out.append("- numbers that are nowhere in paper.md: " + ", ".join(f"{x} (page {p})" if p else x for x, p in numbers[:8]))
        for f, text in _WRONG.items():
            if f in failures:
                out += [f"- {text}"] + [f"  - {t}" for t in tables[:4]] + ([f"  - and {len(tables) - 4} more (section 2)"] if len(tables) > 4 else [])
        known = {"unaccounted text", "inserted/ungrounded text", "LaTeX left in the text", "latex commands", "missing numbers", "missing signed numbers", *_WRONG}
        out += [f"- {_OTHER.get(f, 'The check named ' + chr(34) + f + chr(34) + ' failed; the report below has the details')}" for f in dict.fromkeys(failures) if f not in known]
        out = out if out[-1] == "" else out + [""]
        wrong = [f for f in failures if f in _WRONG]
        if share >= 0.02:
            out += [f"**Can you use it?** Not as it is: {share:.0%} of the words is too much. Read the pages above in the PDF.", ""]
        elif share >= 0.002 or wrong:
            out += ["**Can you use it?** Yes, with care: everything not named here was found. Check the places above in the PDF before you quote or calculate with them.", ""]
        else:
            out += ["**Can you use it?** Yes. Everything not named here was found; look up the places above in the PDF.", ""]
    step = []
    if install:
        step.append(f"{install} Then run the same command again.")
    elif fell_back:
        step.append(f"The paper's LaTeX could not be used ({code(_short(fell_back, 160))}), so the text comes from the PDF. Tables and formulas are better when the LaTeX works.")
    if verdict == "FAIL":
        step.append(f"{decompose} lets an AI agent repair the title block, tables, formulas and figure texts. It cannot add a sentence that the conversion lost: that is a "
                    "gap in paper-extract, and nothing is wrong on your side."
                    + (" Reading the PDF instead of the LaTeX can help: add `--route pdf`." if route == "tex" and share >= 0.02 else ""))
    elif notes:
        step.append(notes)
    if unknown:
        step.insert(0, f"{unknown} symbol{'s' * (unknown != 1)} could not be read and {'are' if unknown != 1 else 'is'} shown as ⍰; look {'them' if unknown != 1 else 'it'} up in the PDF.")
    out += ["**Next step:** " + (" ".join(step) if step else "none; nothing is left to do."), ""]
    return out


def from_report(text):
    """The lines of this section in a report, without Markdown's signs, for the terminal."""
    m = re.search(re.escape(HEADING) + r"\n+(.*?)(?=\n## |\n\*\*Warnings|\Z)", text, re.S)
    return html.unescape(re.sub(r"\*\*|`", "", m.group(1))).strip() if m else ""
