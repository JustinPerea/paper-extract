"""Is the text around a label on the same page of the published PDF as in our own build?

Two PDFs of one paper can have as many pages and still break them at other places: the fonts, the date or a style file differ. So a
page number from our build holds for the published PDF only when that page of it prints the same text around the label."""
import re
import unicodedata
from difflib import SequenceMatcher

import pymupdf


def _words(page):
    """[(word, its place in the line)] of a page"""
    out, last, place = [], None, 0
    for w in page.get_text("words"):
        place = 0 if (w[5], w[6]) != last else place + 1
        last = (w[5], w[6])
        out.append((unicodedata.normalize("NFKC", w[4]), place))
    return out


def _letters(words):
    """Letters and digits alone: two builds put different spaces, capitals and symbols into the text of one line."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", "".join(words)).casefold())


def _found(ours, theirs):
    """For each word of our page, whether the published page has it in the same surroundings: in a run of at least three equal words."""
    a, b = [w for w, _ in ours], [w for w, _ in theirs]
    same = [False] * len(a)
    if _letters(a) == _letters(b):
        return [True] * len(a)
    for op, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal" or op == "replace" and _letters(a[i:j]) == _letters(b[k:l]):
            same[i:j] = [True] * (j - i)
    i = 0
    while i < len(a):
        j = i
        while j < len(a) and same[j]:
            j += 1
        if j - i < 3:
            same[i:j] = [False] * (j - i)
        i = j + 1
    return same


def _printed_at(words, number, kind):
    """Where a page prints the number of the labelled object itself: "(B20)" for an equation, "Figure 3:", "4.1 Data" at the start of a line."""
    parts = [re.sub(r"\\[A-Za-z]+\s*|[{}$~\s]", "", p) for p in number.split("\\,")]      # REVTeX: "III\,B" is printed as "B."
    number = "".join(parts)
    if not number:
        return []
    if kind == "equation":
        return [i for i, (w, _) in enumerate(words) if w == f"({number})"]
    if kind in ("subfigure", "subtable"):
        number = re.sub(r"\(?[a-z]\)?$", "", number)
    tag = [i for i, (w, _) in enumerate(words) if w == f"({number})"] if kind is None else []
    return tag + [i for i, (w, place) in enumerate(words) if place <= 1 and w.strip("().:,;—–") in (number, parts[-1])]


def labels_not_there(ours, theirs, labels):
    """The labels whose page in our PDF is not proven to be their page in the published one. `labels`: {name: {"page", "number", "kind"}}"""
    ours, theirs = pymupdf.open(ours), pymupdf.open(theirs)
    pages, missing = {}, []
    for name, lab in labels.items():
        n = int(lab["page"])
        if n > min(len(ours), len(theirs)):
            missing.append(name)
            continue
        if n not in pages:
            words = _words(ours[n - 1])
            pages[n] = words, _found(words, _words(theirs[n - 1]))
        words, found = pages[n]
        at = _printed_at(words, lab["number"], lab.get("kind"))
        if not all(found[i] for i in at) or not at and not all(found):
            missing.append(name)
    return missing
