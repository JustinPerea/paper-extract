"""Each sentence, short line, caption and heading of paper.md as one piece, against the PDF's letters and digits in one row. In real papers nearly every sentence stands there without a break,
so what does not is worth a look: text that is not printed, text that paper.md has more often, words joined or cut, a sign that is gone. The other checks need eight words in a row, or
neighbours on both sides, and see nothing in a paper of one line or in a line of three words."""
import re
import unicodedata
from collections import Counter

import signs

_FORMULA = re.compile(r"[\^_{}\\=<>≤≥+±∓×≈≡∼√∞·∑∫∏|$\u0300-\u036f\u0370-\u03ff\u2100-\u2bff\U0001d400-\U0001d7ff]")
LABEL = re.compile(r"^>?\s*\*\*[^*]{2,90}(?:\(as printed\)|\(from the [^)]*\)|\(taken from the PDF\)|\(differs from the printed title\)|Title-block footnotes|Title as printed):?\*\*:?:?")
CAPTION = re.compile(r"\*\*(Figure|Table) ([\w.]+?)(, part [^*]+)?\.\*\*\s*(.*)")


class Page:
    """The PDF's words in one row (words), as pieces and as letters without spaces."""

    def __init__(self, words, texts=()):
        self.words, self.joined, self.starts = words, "".join(words), set()
        at = 0
        for w in words:
            self.starts.add(at)
            at += len(w)
        self.others = [t.replace(" ", "") for t in texts]          # the same pages in another reading order

    def count(self, joined):
        return max([len(re.findall(f"(?={re.escape(joined)})", t)) for t in (self.joined, *self.others)])

    def places(self, joined, most=40):
        out, at = [], self.joined.find(joined)
        while at >= 0 and len(out) < most:
            out.append(at)
            at = self.joined.find(joined, at + 1)
        return out


def pieces(lines, norm):
    """[(line, text, words)] of the sentences and short lines in these [(line, text)]. A label that this program writes in front of a line is no part of it."""
    out = []
    for n, l in lines:
        t = LABEL.sub("", re.sub(r"\[\^[^\]]*\]:?|\[footnote:", " ", l))
        t = re.sub(r"^\s*(?:- \*\*\[[^\]]*\]\*\*|[-*>])\s+", "", t)
        t = re.sub(r"(?<=\])\((?:https?:|mailto:|#)[^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)", "", t)          # where a link leads
        parts = r"(?<=[a-z\d)][.!?])\s+(?=[A-Z])"
        if m := CAPTION.match(t):          # "(a) The old harbour" stands under its part of the figure
            t, parts = m.group(4), parts + r"|\s+(?=\([a-z]\)\s)"
        for c in re.split(parts, t):
            # Atlas*today* has no space between the two words, whatever the marks look like
            if w := norm(re.sub(r"(?<=[^\W\d_])\*{1,3}(?=[^\W\d_])", "", c)):
                out.append((n, c.strip(), w))
    return out




def has_formula(t):
    return bool(_FORMULA.search(t))


def not_printed(found, page, longest=7):
    """Short pieces whose letters and digits do not stand in the PDF in one row. A formula can be printed in another order, and has checks of its own."""
    return [(n, c) for n, c, w in found if len(w) <= longest and not _FORMULA.search(c) and not page.count("".join(w))]


def repeated(found, page, front=(), cells=()):
    """Pieces that stand in paper.md more often than in the PDF, also as a part of another piece ("Figure 1: Gain" among the authors and "Gain" as the caption): (line of the last copy, text,
    times here, times printed). front: the lines of the title block; there the cells of tables count as well."""
    rows = ["".join(w) for _, _, w in found]
    ours, table = "|".join(rows), "|".join(["", *cells, ""])
    out, seen = [], {}
    for (n, c, w), j in zip(found, rows):
        if len(j) > 2 and (len(w) > 1 or len(j) > 4 or n in front) and (n in front or not re.search(r"[_^=]", c)):
            seen[j] = (n, c, n in front or j in seen and seen[j][2])
    count = Counter(rows)
    for j, (n, c, at_front) in seen.items():
        k = count[j] if len(j) < 6 and not at_front else ours.count(j)
        k += table.count(f"|{j}|") if at_front else 0
        if k > 1 and 0 < (p := page.count(j)) < k:
            # one of the printed copies can be cut by the end of a page or by a figure; its first or its last half stands in one row all the same
            p = max(p, page.count(j[:(len(j) + 1) // 2]), page.count(j[len(j) // 2:])) if len(j) > 40 else p
            if p < k:
                out.append((n, c, k, p))
    return sorted(out)


def reordered(lines, page, norm, longest=20):
    """Lines whose words the PDF prints side by side in another order: "Kite. Results. 2018" for "Kite. 2018. Results": (line, as printed)."""
    out = []
    for n, l in lines:
        t = re.sub(r"^\s*(?:- \*\*\[[^\]]*\]\*\*|[-*>])\s+", "", LABEL.sub("", re.sub(r"\[\^[^\]]*\]:?", " ", l)))
        w = norm(t)
        if not 3 <= len(w) <= longest or _FORMULA.search(t) or page.count("".join(w)):
            continue
        words = [x for x in w if len(x) > 1]
        need = Counter(w)
        for k in range(len(page.words) - len(w) + 1):
            if page.words[k] in need and Counter(page.words[k:k + len(w)]) == need and [x for x in page.words[k:k + len(w)] if len(x) > 1] != words:
                out.append((n, " ".join(page.words[k:k + len(w)])))
                break
    return out


def interrupted(lines, floats, page, norm):
    """Sentences that a figure or a table cuts in two in paper.md, while the PDF prints them in one go: (line, words on both sides). LaTeX lets the author write a table into the middle of a
    paragraph; nothing is wrong with the words."""
    out = []
    for (a, x), (b, y) in zip(lines, lines[1:]):
        if not any(a < f < b for f in floats) or re.search(r"[.!?:;][)\"”’\]*]*\s*$", re.sub(r"\[\^[^\]]*\]", "", x)):
            continue
        left, right = norm(x)[-4:], norm(y)[:4]
        if left and right and page.count("".join(left + right)):
            out.append((a, f"{' '.join(left)} | {' '.join(right)}"))
    return out


def whole(printed, ours):
    """Whether two short texts are the same words in the same order, however they are cut: enough for a paper of a few words, where nothing else can be compared."""
    return bool(printed) and "".join(printed) == "".join(ours)


def unprinted_words(found, page):
    """Words of four letters or more that stand beside a formula and are nowhere in the PDF: (line, word)."""
    known = set(page.words)
    return [(n, u) for n, c, w in found if _FORMULA.search(c) for u in w if len(u) > 5 and u.isalpha() and u not in known and not page.count(u)]


def surplus(found, page, pages):
    """For a paper of a few lines: pieces with a formula that have a letter or a digit more often than the whole PDF has it: (line, text). A formula can be printed in another order, not with
    characters of its own."""
    flat = lambda t: [x for x in unicodedata.normalize("NFKC", signs._plain(t)).lower() if x.isalnum()]
    printed, ours = Counter(flat("".join(pages))), Counter(x for _, c, _ in found for x in flat(signs.markdown(c)))
    more = {x for x, k in (ours - printed).items()}
    return [(n, c) for n, c, w in found if has_formula(c) and not page.count("".join(w)) and more & set(flat(signs.markdown(c)))]
