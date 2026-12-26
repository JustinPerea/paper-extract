"""Many kinds of small errors for compare_checks.py, each planted in several ways and in every kind of text: the body, captions, notes, the abstract, references and tables.

plant_errors.py plants each kind in one way (one digit changed, a "not" behind "is"), and rules that hid swapped digits or a "not" beside a figure passed that test for weeks. Here a
place is chosen first, then what goes wrong there. spots(P, kind) lists every place of a kind as (line of paper.md, start, end, new text); plant(P, jobs) puts many errors into one
copy, at most one in a line and with lines between them, and says for each which words stand around it, so that compare_checks.py can tell from the report which ones were named."""
import csv
import io
import re
import unicodedata

import pymupdf

from plant_errors import published

NUMBER = r"(?<![\w.,^_{\[/-])\d[\d,]*(?:\.\d+)?(?![\w\]}/]|\.\d)"
AUX = r"\b(?:is|are|was|were|can|does|do|did|will|has|have|must|should|would|could|may|might)\b"
NEGATION = r"\b(?:not|no|never|without|nor|cannot|none|neither)\b"


def _digit(rng, d, but=""):
    return rng.choice([c for c in "123456789" if c != d and c not in but])


def _swapped(rng, t):
    at = [k for k in range(len(t) - 1) if t[k].isdigit() and t[k + 1].isdigit() and t[k] != t[k + 1]]
    if not at:
        return None
    k = rng.choice(at)
    return t[:k] + t[k + 1] + t[k] + t[k + 2:]


def _dropped(rng, t):
    at = [k for k, c in enumerate(t) if c.isdigit()]
    if len(at) < 2:
        return None
    k = rng.choice(at)
    return t[:k] + t[k + 1:]


def _doubled(rng, t):
    k = rng.choice([k for k, c in enumerate(t) if c.isdigit()])
    return t[:k] + t[k] + t[k:]


def _changed(rng, t):
    k = rng.choice([k for k, c in enumerate(t) if c.isdigit()])
    return t[:k] + _digit(rng, t[k]) + t[k + 1:]


def _point(rng, t):
    if "." not in t:
        return None
    a, b = t.split(".", 1)
    ways = [a + b] + ([a[:-1] + "." + a[-1] + b] if len(a) > 1 else []) + ([a + b[0] + "." + b[1:]] if len(b) > 1 else [])
    return rng.choice(ways)


def _thousands(rng, t):
    if not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):
        return None
    k = t.index(",")
    return rng.choice([t[:k - 1] + "," + t[k - 1] + t[k + 1:] if k > 1 else t[:k] + t[k + 1] + "," + t[k + 2:], t[:k] + "." + t[k + 1:]])


def _year(rng, t):
    return t[:-1] + _digit(rng, t[-1]) if rng.random() < .5 else str(int(t) + rng.choice([-10, 10, -1, 1, 100]))


# kind -> (the text it changes, what becomes of it); a function gets the random numbers and the text
TEXT = {
    "digits swapped": (NUMBER, _swapped), "digit dropped": (NUMBER, _dropped), "digit doubled": (NUMBER, _doubled), "digit changed": (NUMBER, _changed),
    "decimal point moved": (NUMBER, _point), "thousands separator moved": (NUMBER, _thousands),
    "sign lost": (r"(?<=[ (=])[−-](?=\d)", lambda r, t: ""), "sign added": (r"(?<=[a-z=] )(?=\d+(?:\.\d+)?(?: |%))", lambda r, t: "−"),
    "percent sign lost": (r"(?<=\d)\s?%", lambda r, t: ""), "percent sign added": (r"(?<= )\d+(?:\.\d+)?(?= [a-z])", lambda r, t: t + "%"),
    "other year": (r"(?<![\w.,-])(?:19|20)\d\d(?![\w,]|\.\d)", _year), "year letter": (r"(?<=\b(?:19|20)\d\d)[a-e]\b", lambda r, t: r.choice([c for c in "abcde" if c != t])),
    "citation number": (r"(?<=[\[,; ])\d{1,3}(?=(?:[,;] ?\d{1,3})*\])", lambda r, t: _swapped(r, t) or _changed(r, t)),
    "figure number": (r"(?<=\bFigure )\d+|(?<=\bFig\. )\d+|(?<=\bFigures )\d+", lambda r, t: str(max(1, int(t) + r.choice([-1, 1, 2])) if t != "1" else 2)),
    "table number": (r"(?<=\bTable )\d+|(?<=\bTables )\d+", lambda r, t: str(max(1, int(t) + r.choice([-1, 1, 2])) if t != "1" else 2)),
    "equation number": (r"(?<=\bEq\. \()\d+|(?<=\bEquation )\(?\d+|(?<=\bEq\. )\(?\d+|(?<=\bEqs\. \()\d+", _changed),
    "section number": (r"(?<=\bSection )\d+(?:\.\d+)*|(?<=\bSec\. )\d+(?:\.\d+)*", _changed),
    "operator changed": (r"(?<= )[=+−<>≤≥](?= )", lambda r, t: {"=": "≠", "+": "−", "−": "+", "<": ">", ">": "<", "≤": "≥", "≥": "≤"}[t]),
    "not put in after a verb": (AUX + r"(?! not)", lambda r, t: t + " not"),
    "negation put in anywhere": (r"(?<=[a-z,] )(?=[a-z]{2,} )", lambda r, t: r.choice(["not ", "no ", "never ", "without ", "nor "])),
    "negation at the start": (r"(?<=[.!?] )[A-Z][a-z]+(?= [a-z])|^[A-Z][a-z]+(?= [a-z])", lambda r, t: "Not " + t[0].lower() + t[1:]),
    "negation taken out": (NEGATION, lambda r, t: "can" if t == "cannot" else ""),
    "word lost": (r"(?<=[a-z,] )[a-z]{4,} (?=[a-z])", lambda r, t: ""), "short word lost": (r"(?<=[a-z,] )(?:is|in|of|to|by|or|if|at|on|as|we|an|the|all|two|one) (?=[a-z])", lambda r, t: ""),
    "short word changed": (r"(?<=[a-z,] )(?:in|to|by|or|and|at|on|all|two|one|from|up)(?= [a-z])",
                           lambda r, t: {"in": "on", "to": "by", "by": "to", "or": "and", "and": "or", "at": "in", "on": "in", "all": "no", "two": "one", "one": "two", "from": "to", "up": "down"}[t]),
    "word replaced": (r"(?<=[a-z,] )[a-z]{4,}(?= [a-z])", None), "words swapped": (r"(?<=[a-z,] )[a-z]{3,} [a-z]{3,}(?= [a-z])", lambda r, t: " ".join(t.split()[::-1])),
    "word put in": (r"(?<=[a-z] )(?=[a-z]{3,} )", None),
    "sentence lost": (r"(?<=[.!?] )[A-Z][^.!?|]{30,300}[.!?] (?=[A-Z])", lambda r, t: ""),
}
TABLE = ("cells swapped in a row", "digit changed in a cell", "digits swapped in a cell", "sign lost in a cell", "percent sign lost in a cell", "cell emptied")
PAGE = ("words lost at a page break", "sentence lost at a page break")
BESIDE = ("negation put in beside a float", "number changed beside a float")
KINDS = (*TEXT, *TABLE, *PAGE, *BESIDE)


def lines_of(P):
    """(line number, text, sort) of the lines of paper.md that hold the paper's own words."""
    agent = {l.strip() for f in (P / "agent").rglob("*.md") for l in f.read_text().splitlines()} if (P / "agent").is_dir() else set()
    out, code, sect = [], False, None
    for n, l in enumerate((P / "out/paper.md").read_text().split("\n")):
        if l.startswith("```"):
            code = not code
            continue
        if l.startswith("## "):
            sect = "references" if re.match(r"## (?:\S+ )?(?:References|Bibliography)", l, re.I) else "about" if "About this file" in l else "text"
        if code or sect in (None, "about") or l.strip() in agent or len(l) < 25 or re.match(r"(?:\*?(?:Images?|Data|Printed|Merged|Crop|Code|Source)\b|!\[|> \*\*|#|\*Extracted|Text printed inside|- `|Panel )", l):
            continue
        if l.startswith("|"):
            continue
        out.append((n, l, "references" if sect == "references" else "caption" if re.match(r"\*\*(?:Figure|Table) ", l) else "note" if re.match(r"\[\^", l) else "text"))
    return out


def _tables(P, kind, rng):
    for f in sorted((P / "out/tables").glob("*.csv")):
        part = P / "out/parts" / f"{f.stem}.md"
        if not part.exists():
            continue
        rows = [l for l in part.read_text().split("\n") if l.startswith("|") and not re.fullmatch(r"[|\s:-]+", l)]
        for l in rows[1:]:
            cells = l.split("|")
            num = [k for k, c in enumerate(cells) if re.fullmatch(r"\s*\**[-+−]?\d[\d,]*(?:\.\d+)?%?\**\s*", c)]
            if kind == "cells swapped in a row":
                for a, b in zip(num, num[1:]):
                    if b == a + 1 and cells[a].strip() != cells[b].strip():
                        new = cells[:a] + [cells[b], cells[a]] + cells[b + 1:]
                        yield f, l, "|".join(new), a - 1
                continue
            for k in num:
                t = cells[k]
                if kind == "sign lost in a cell":
                    new = re.sub(r"[-−]", "", t, count=1)
                elif kind == "percent sign lost in a cell":
                    new = t.replace("%", "")
                elif kind == "cell emptied":
                    new = " "
                else:
                    core = re.search(r"\d[\d,]*(?:\.\d+)?", t)
                    x = (_changed if kind.startswith("digit changed") else _swapped)(rng, core.group())
                    new = t[:core.start()] + x + t[core.end():] if x else t
                if new != t:
                    yield f, l, "|".join(cells[:k] + [new] + cells[k + 1:]), k - 1


def _page_ends(P):
    """For each page break inside a sentence, the last three words of the page and the first three of the next one, as paper.md has them."""
    doc = pymupdf.open(P / "raw/paper.pdf")
    words = [[w for w in unicodedata.normalize("NFKC", p.get_text()).split() if re.fullmatch(r"[A-Za-z]{2,}[,.;]?", w)] for p in doc]
    md = (P / "out/paper.md").read_text()
    for a, b in zip(words, words[1:]):
        for lo in range(len(a) - 3, max(0, len(a) - 60), -1):          # the end of the page can be a footnote or a page number
            tail = " ".join(a[lo:lo + 3])
            if md.count(tail) == 1:
                yield md[:md.index(tail)].count("\n"), tail
                break
        for lo in range(0, min(60, max(0, len(b) - 3))):
            head = " ".join(b[lo:lo + 3])
            if md.count(head) == 1:
                yield md[:md.index(head)].count("\n"), head
                break


def spots(P, kind, rng):
    """Every place in paper.md where this kind of error can be made: (old line, new line, line number, words around the place, what was done, the CSV file's change)."""
    out = []
    if kind in TABLE:
        md = (P / "out/paper.md").read_text().split("\n")
        at = {l: n for n, l in enumerate(md)}
        for f, l, new, col in _tables(P, kind, rng):
            if l in at and md.count(l) == 1:
                out.append((l, new, at[l], f.stem, f"{f.name}: {l[:60]} -> {new[:60]}", (f, l, new)))
        return out
    lines = lines_of(P)
    if kind in PAGE:
        text = {n: l for n, l, _ in lines}
        for n, tail in _page_ends(P):
            if n not in text:
                continue
            l = text[n]
            k = l.index(tail)
            if kind.startswith("words"):
                new = (l[:k] + l[k + len(tail):]).replace("  ", " ")
            else:
                s = max(l.rfind(". ", 0, k) + 2, 0) if ". " in l[:k] else 0
                e = l.find(". ", k)
                e = e + 2 if e >= 0 else len(l)
                new = l[:s] + l[e:]
            if new.strip():
                out.append((l, new, n, l[max(0, k - 60):k + 80], f"{kind}: {tail}", None))
        return out
    if kind in BESIDE:
        order = {n: s for n, _, s in lines}
        numbers = sorted(order)
        near = {m for a, b in zip(numbers, numbers[1:]) for m in (a, b) if (order[a] == "caption") != (order[b] == "caption")}
        lines = [x for x in lines if x[0] in near]
        rx, make = (NUMBER, lambda r, t: _swapped(r, t) or _changed(r, t)) if kind.startswith("number") else TEXT["negation put in anywhere"]
        matches = [(n, l, m) for n, l, s in lines for m in [m for m in re.finditer(rx, l)] if m.start() < 150 or m.end() > len(l) - 150]
    else:
        rx, make = TEXT[kind]
        matches = [(n, l, m) for n, l, s in lines for m in re.finditer(rx, l)]
    vocab = sorted({w for _, l, _ in lines for w in re.findall(r"(?<= )[a-z]{4,}(?= )", l)}) or ["other"]
    for n, l, m in matches:
        if re.search(r"https?://\S*$|10\.\d{4,}/\S*$|\]\([^)]*$|`[^`]*$", l[:m.start()]) and l[:m.start()].count("`") % 2 | bool(re.search(r"(?:https?://|10\.\d{4,}/|\]\()\S*$", l[:m.start()])):
            continue          # inside an address or code
        new = make(rng, m.group()) if make else rng.choice(vocab) + (" " if kind == "word put in" else "")
        if new is None or new == m.group():
            continue
        changed = re.sub(r"  +", " ", l[:m.start()] + new + l[m.end():]) if not new else l[:m.start()] + new + l[m.end():]
        out.append((l, changed, n, l[max(0, m.start() - 60):m.end() + 60], f"{l[max(0, m.start() - 25):m.start()]}[{m.group()} -> {new.strip()}]{l[m.end():m.end() + 25]}", None))
    return out


def plant(P, chosen):
    """Put these spots into the copy P."""
    for old, new, _, _, _, table in chosen:
        if table is None:
            for f, a, b in published(P, old, new):
                f.write_text(f.read_text().replace(a, b, 1))
            continue
        f, l, nl = table
        f = P / "out/tables" / f.name
        for g, a, b in published(P, l, nl):
            g.write_text(g.read_text().replace(a, b, 1))
        rows = list(csv.reader(open(f, newline="")))
        cells, ncells = [c.strip().strip("*") for c in l.split("|")[1:-1]], [c.strip().strip("*") for c in nl.split("|")[1:-1]]
        for r in rows:
            if len(r) == len(cells) and [c.strip().strip("*") for c in r] == cells:
                r[:] = [n if n != c else x for x, c, n in zip(r, cells, ncells)]
                break
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        f.write_text(buf.getvalue())
