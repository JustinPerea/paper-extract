"""Is a label on the same page of the published PDF as in our own build?

Two PDFs of one paper can have as many pages and still break them at other places: the fonts, the date or a style file differ. So a
page number from our build holds for the published PDF only when that page of it prints the same text at the label.

What counts is the text at the place where LaTeX put the label (build_tex.py records it), not the label's number: the number can stand
elsewhere on the page too, as a citation, a list item, a page number, in a running header, or in the heading of the section that a label
in running text belongs to. Text that is printed twice proves nothing either."""
import functools
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

import pymupdf

RUN = 5               # so many equal words in a row count as the same text; fewer are often equal by chance
NEAR = 40             # points between a label and the text that can speak for it: a heading, a caption, a line of a formula
BESIDE = 30           # points between two pieces of one line; the columns of a page can be closer, but then more text must be the same
SP = 65781.76         # TeX's unit of length in one point of a PDF


def _lines(page):
    """The lines of a page in reading order: [(their box, their words)]"""
    lines = {}
    for w in page.get_text("words"):
        lines.setdefault((w[5], w[6]), []).append(w)
    return [((min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws)),
             [unicodedata.normalize("NFKC", w[4]) for w in ws]) for ws in lines.values()]


def _letters(words):
    """Letters and digits alone: two builds put different spaces, capitals and symbols into the text of one line."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", "".join(words)).casefold())


def _found(a, b):
    """For each word of our page, the run of at least RUN equal words around it that the published page has too, as (start, end), or None."""
    same, runs = [None] * len(a), []
    for op, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal" or op == "replace" and _letters(a[i:j]) and _letters(a[i:j]) == _letters(b[k:l]):
            if runs and runs[-1][1:] == (i, k):        # both pages go on without a word between
                runs[-1] = (runs[-1][0], j, l)
            else:
                runs.append((i, j, l))
    for i, j, _ in runs:
        if j - i >= RUN:
            same[i:j] = [(i, j)] * (j - i)
    return same


def _running(lines):
    """The headers, footers and page numbers of each page: lines at one of its two highest or two lowest heights that another page has at the
    same height, apart from the digits. They are on every page, so they prove nothing."""
    key = lambda line: (round(line[0][1] / 3), re.sub(r"\d", "", "".join(line[1])))
    count = Counter(k for page in lines for k in {key(line) for line in page})
    out = []
    for page in lines:
        heights = sorted({round(box[1] / 3) for box, _ in page})
        edge = {*heights[:2], *heights[-2:]}
        out.append({k for k, line in enumerate(page) if key(line)[0] in edge and count[key(line)] > 1})
    return out


def _at_label(lines, running, x, y):
    """The numbers of the lines at the point (x, y) of a page: the nearest one and what stands beside it, such as the title beside the number
    of a heading. Empty when only headers or nothing is near. A line further right counts as near, because the label of a centred caption
    stands at the left edge of the column; a line that ends left of the label belongs to another column."""
    def far(box):
        return max(box[1] - y, 0, y - box[3]) + max(box[0] - x, 0) / 10 + max(x - box[2], 0) * 5

    near = min(((far(box), k) for k, (box, _) in enumerate(lines) if k not in running), default=(NEAR + 1, None))
    if near[0] > NEAR:
        return []
    group = [near[1]]
    for k in group:       # grows while it runs
        a = lines[k][0]
        for m, (b, _) in enumerate(lines):
            beside = min(a[3], b[3]) - max(a[1], b[1]) > (b[3] - b[1]) / 2 and max(a[0], b[0]) - min(a[2], b[2]) <= BESIDE
            if beside and m not in group and m not in running:
                group.append(m)
    return group


def labels_not_there(ours, theirs, labels):
    """The labels whose page in our PDF is not proven to be their page in the published one.

    `labels`: {name: {"page": its page in our PDF, "at": (x, y) in TeX's units from the lower left corner, or None}}. A label is proven when
    both pages print the same letters and digits, or when the published page has every word of the line at the label, in runs of words that
    each PDF prints only once. The same table row or formula on two pages could otherwise speak for the wrong one."""
    ours, theirs = pymupdf.open(ours), pymupdf.open(theirs)
    lines = [_lines(page) for page in ours]
    running = _running(lines)
    published = [_lines(page) for page in theirs]
    texts = [[_letters([w for _, words in page for w in words]) for page in pdf] for pdf in (lines, published)]
    once = functools.lru_cache(None)(lambda run: all(sum(page.count(run) for page in pdf) == 1 for pdf in texts))
    pages, missing = {}, []
    for name, lab in labels.items():
        n = int(lab["page"]) - 1
        if n not in range(min(len(ours), len(theirs))):
            missing.append(name)
            continue
        if n not in pages:
            a, b = ([w for _, words in page for w in words] for page in (lines[n], published[n]))
            own = _letters([w for k, (_, words) in enumerate(lines[n]) if k not in running[n] for w in words])     # more than a page number
            pages[n] = bool(own) and texts[0][n] == texts[1][n], _found(a, b), a
        whole, found, words = pages[n]
        if whole:
            continue
        line = []
        for k in _at_label(lines[n], running[n], lab["at"][0] / SP, ours[n].rect.height - lab["at"][1] / SP) if lab.get("at") else ():
            first = sum(len(words) for _, words in lines[n][:k])
            line += found[first:first + len(lines[n][k][1])]
        if not line or not all(line) or not all(once(_letters(words[i:j])) for i, j in set(line)):
            missing.append(name)
    return missing


def labels_said(record):
    """The warning about labels without a page. `record` is `labels_without_page` of the manifest. It names every label."""
    unconfirmed = len(record.get("not_confirmed", ()))
    return (f"the page in the PDF is not known for {len(record['labels'])} of {record['of']} labels" + (f", because {record['why']}" if record.get("why") else "")
            + (f"; the text at {unconfirmed} of them could not be confirmed on the same page of the published PDF" if unconfirmed else "")
            + f". None was guessed: {', '.join(record['labels'])}")
