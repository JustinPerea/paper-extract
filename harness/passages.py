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


def boundaries(found, page, text=""):
    """Words that paper.md joins (Atlastoday) or cuts (North west) and the PDF does not: (line, as printed, as in paper.md). text: the PDF's text, which shows where a hyphen or the end of a
    line stands between two words, and whether it has the two words apart in another place."""
    out, text = [], unicodedata.normalize("NFKC", text).lower()

    def real(x, joined, marks, j, c):
        a, b = max(m for m in marks if m < x), min(m for m in marks if m > x)
        left, right = re.escape(j[a:x]), re.escape(j[x:b])
        if joined:
            return not re.search(rf"{left}[-‐–/]\s*{right}", text)
        plain = unicodedata.normalize("NFKC", re.sub(r"[*`~]", "", c)).lower()
        return bool(re.search(rf"{left} {right}", plain)) and not re.search(rf"{left}\s+{right}", text)
    for n, c, w in found:
        j = "".join(w)
        if len(j) < 6 or _FORMULA.search(c) or re.search(r"https?:|www\.|\bdoi\b|\.(?:org|com|net|edu)\b", c) or not (at := page.places(j)):
            continue
        cuts, k = set(), 0
        for u in w:
            cuts.add(k)
            k += len(u)
        wrong = None
        for a in at:
            printed = {x - a for x in range(a + 1, a + len(j)) if x in page.starts}
            here = [(x, x in printed) for x in sorted(printed ^ (cuts - {0}))]
            here = [(x, p) for x, p in here if _two_words(j, x, marks := printed | cuts | {0, len(j)}, c, p) and real(x, p, marks, j, c)]
            if not here:
                wrong = None
                break
            wrong = wrong or (here[0], printed)
        if wrong:
            (x, joined), printed = wrong
            show = lambda marks: _shown(j, x, marks)
            out.append((n, show(printed), show(cuts)))
    return out


def _shown(j, x, marks):
    return "".join((" " if k in marks and k else "") + j[k] for k in range(max(0, x - 14), min(len(j), x + 14))).strip()


def _two_words(j, x, marks, text, joined):
    """Whether j[:x] ends and j[x:] begins with a word of letters: a letter of a formula or a raised number is often printed right against its neighbour."""
    a, b = max(m for m in marks if m < x), min(m for m in marks if m > x)
    left, right = j[a:x], j[x:b]
    if not joined and left.endswith(("ff", "fi", "fl", "tm")):          # a ligature takes up the space behind it in many text layers
        return False
    return left.isalpha() and right.isalpha() and len(left) > 2 and len(right) > (1 if joined else 2)


def captions(lines, page, norm):
    """Captions whose words the PDF prints behind another number, or with another word in front (Figure 1. Gain for "Figure 1: No Gain"): (line, what is printed)."""
    out = []
    for n, l in lines:
        m = CAPTION.match(l.strip())
        w = norm(re.split(r"\[\^", m.group(4))[0]) if m and not m.group(3) else []
        if not w or not (number := norm(m.group(2))):
            continue
        number, kind = number[-1], ("fig", "tab")[m.group(1) == "Table"]
        heads = [k for k in range(len(page.words) - 1) if page.words[k].startswith(kind) and page.words[k + 1] == number]
        text = "".join(w)
        if not heads or any("".join(page.words[k + 2:k + 2 + len(w) + 6]).startswith(text[:60]) for k in heads):
            continue
        # the whole caption stands behind another label, or a word or two behind its own
        for k in range(len(page.words) - 2):
            if page.words[k].startswith(kind) and page.words[k + 1] != number and re.fullmatch(r"[a-z]?\d+[a-z]?|[ivxl]+", page.words[k + 1]) and "".join(page.words[k + 2:k + 2 + len(w) + 6]).startswith(text):
                out.append((n, " ".join(page.words[k:k + 8])))
                break
        else:
            for k in heads:
                if len(w) < 9 and any("".join(page.words[k + 2 + s:k + 2 + s + len(w)]) == text for s in (1, 2)):
                    out.append((n, " ".join(page.words[k:k + 8])))
                    break
    return out


def headings(lines, page_words, norm):
    """Headings that lost their number: (line, the printed line). page_words: for each page its words with their place, as PyMuPDF gives them. "1" and "Results" are one printed line when
    they stand at the same height, whatever the text layer makes of them."""
    out = []
    for n, l in lines:
        w = norm(re.sub(r"\[\^[^\]]*\]", "", re.sub(r"^#+ ", "", l))) if l.startswith("#") else []
        if not w or w[0].isdigit() or re.fullmatch(r"#+ (?:[A-Z]|[IVX]+)[.\s].*", l):
            continue
        bare = numbered = None
        for words in page_words:
            for k, x in enumerate(words):
                if norm(x[4]) != w[:1]:
                    continue
                line = sorted((y for y in words if abs((y[1] + y[3]) - (x[1] + x[3])) < 0.6 * (x[3] - x[1])), key=lambda y: y[0])
                said = [t for y in line for t in norm(y[4])]
                before = [y for y in line if y[0] < x[0]]
                if said[-len(w):] != w or len(before) > 1:
                    continue
                if not before:
                    bare = True
                elif re.fullmatch(r"\d{1,2}(?:\.\d{1,2})*\.?|[IVX]+\.", before[0][4]) and x[0] - before[0][2] < 4 * (x[3] - x[1]) and abs((before[0][3] - before[0][1]) - (x[3] - x[1])) < 0.25 * (x[3] - x[1]):
                    numbered = " ".join(y[4] for y in line)
        if numbered and not bare:
            out.append((n, numbered))
    return out


_SEEN = "%‰=≠<>≤≥±≈≲≳≪≫"


def sign_row(found, pages, longest=12):
    """Signs of a short piece that differ from those between the same letters in the PDF: (line, as printed, as in paper.md); and how many pieces were compared. signs.py needs words on both
    sides, and "<5 days" as a point of a list has none in front."""
    text = "\n".join(re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", signs._plain(p)) for p in pages)
    at = [k for k, c in enumerate(text) if c.isalnum()]
    row = "".join(text[k].lower()[:1] for k in at)
    out, compared = [], 0
    for n, c, w in found:
        ours = signs._plain(signs.markdown(re.sub(r"\*\*|(?<!\w)\*|\*(?!\w)|~~|`", "", c)))
        j = "".join(x.lower()[:1] for x in ours if x.isalnum())
        if len(w) > longest or len(j) < 2 or (p := row.find(j)) < 0:
            continue
        first, last = next(k for k, x in enumerate(ours) if x.isalnum()), max(k for k, x in enumerate(ours) if x.isalnum())
        inner = lambda t: [x for x in t if x in _SEEN]
        said = (_lead(ours[:first] + ours[first]), inner(ours[first:last]), _trail(ours[last + 1:]))
        compared += 1
        best = None
        while p >= 0:
            a, b = at[p], at[p + len(j) - 1]
            printed = (_lead(text[max(0, a - 3):a + 1]), inner(text[a:b]), _trail(text[b + 1:b + 3]))
            if printed == said:
                best = None
                break
            best = best or (n, " ".join(text[max(0, a - 2):b + 3].split()), c)
            p = row.find(j, p + 1)
        if best:
            out.append(best)
    return out, compared


def _lead(t):
    """A sign right in front of a number: <5."""
    m = re.search(r"(?:^|[\s(\[\"“])([<>≤≥±≈≲≳])\s?\d$", t)
    return m.group(1) if m else ""


def _trail(t):
    m = re.match(r"\s?([%‰])", t)
    return m.group(1) if m else ""


def code_lines(lines, inline, page, pages, norm):
    """Lines of a listing, and code in the text, with a word that the PDF prints nowhere, or with a mark such as $ or | that it does not print there: (line, word or mark). LaTeX can carry out
    a command inside a listing, between two such marks."""
    known, out = set(page.words), []
    text = "\n".join(signs._plain(p) for p in pages)
    at = [k for k, c in enumerate(text) if c.isalnum()]
    row = "".join(text[k].lower()[:1] for k in at)
    for n, l in [*lines, *inline]:
        if odd := next((w for w in norm(l) if len(w) > 2 and re.search("[a-z]{2}", w) and w not in known and w not in page.joined), None):
            out.append((n, odd))
            continue
        if not (marks := set(re.sub(r"\\(?![A-Za-z])", "", l)) & set("$|\\!@")):
            continue
        j = "".join(x.lower()[:1] for x in signs._plain(l) if x.isalnum())
        p = row.find(j) if len(j) > 1 else -1
        missing = marks if p >= 0 else set()
        while p >= 0 and missing:
            missing = missing & (marks - set(text[max(0, at[p] - 6):at[p + len(j) - 1] + 7]))
            p = row.find(j, p + 1)
        if missing:
            out.append((n, " ".join(sorted(missing))))
    return out


_ALIKE = str.maketrans("∼⋆∗◦•′″−–—∣│❘⟨⟩〈〉", "~****'\"---|||<><>")


def symbols(found, text, pages):
    """Symbols of short pieces that stand in place of something else: (line, symbol, text). Only where the PDF's own characters at that place are readable, and none of them is this symbol; the
    text layer has many large symbols under other names."""
    whole = "\n".join(signs._plain(p) for p in pages).translate(_ALIKE)
    at = [k for k, c in enumerate(whole) if c.isalnum()]
    row, out = "".join(whole[k].lower()[:1] for k in at), []
    readable = lambda t: all(x.isspace() or 32 < ord(x) < 127 or unicodedata.category(x) in ("Sm", "So", "Pd", "Pi", "Pf", "Ps", "Pe", "Po") for x in t)
    for n, c, w in found:
        ours = signs._plain(signs.markdown(re.sub(r"\*\*|(?<!\w)\*|\*(?!\w)|~~|`", "", c))).translate(_ALIKE)
        j = "".join(x.lower()[:1] for x in ours if x.isalnum())
        if len(w) > 12 or len(j) < 2 or (p := row.find(j)) < 0:
            continue
        before = 0
        for x in ours:
            before += x.isalnum()
            if unicodedata.category(x) not in ("Sm", "So") or x in "+<>=|~^¬∎⍰□■◻" and not (x == "□" and "□" not in whole) or x in whole:
                continue
            gaps = [whole[(at[p + before - 1] + 1 if before else max(0, at[p] - 3)):(at[p + before] if p + before < len(at) else len(whole))]]
            if all(readable(g) for g in gaps):
                out.append((n, x, c))
                break
    return out


def private(text, printed):
    """Characters for private use that the PDF does not have: this program marks places with them while it works."""
    return sorted(set(re.findall("[\ue000-\uf8ff]", text)) - set(printed))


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


def merged_headings(lines, page_words, norm):
    """Printed headings with a number, "1 New Methods" in larger type, that paper.md has as the first words of a paragraph: (line, the printed line)."""
    printed = {}
    for words in page_words:
        rows = {}
        for x in words:
            rows.setdefault(round((x[1] + x[3]) / 4), []).append(x)
        heights = sorted(x[3] - x[1] for x in words)
        body = heights[len(heights) // 2] if heights else 0
        for row in rows.values():
            row.sort(key=lambda x: x[0])
            if 2 <= len(row) <= 9 and re.fullmatch(r"\d{1,2}(?:\.\d{1,2})*\.?", row[0][4]) and min(x[3] - x[1] for x in row) > 1.12 * body and row[1][4][:1].isupper():
                printed[tuple(norm(" ".join(x[4] for x in row[1:])))] = " ".join(x[4] for x in row)
    for _, l in lines:
        if l.startswith("#"):
            w = tuple(norm(l))
            for k in range(len(w)):
                printed.pop(w[k:], None)
    out = []
    for n, l in lines:
        w = tuple(norm(l)) if not l.startswith(("#", "*", ">", "- ", "[^", "    ")) else ()
        out += [(n, t) for p, t in printed.items() if p and len(w) > len(p) and w[:len(p)] == p]
    return out


def other_letters(found, pages, longest=12):
    """Short pieces that differ from the printed ones in one letter, also a Greek one that is no word: "The result is Z = 5" for "α = 5": (line, as printed, as in paper.md)."""
    text = "\n".join(re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", signs._plain(p)) for p in pages)
    at = [k for k, c in enumerate(text) if c.isalnum()]
    row, out = "".join(text[k].lower()[:1] for k in at), []
    for n, c, w in found:
        j = "".join(x.lower()[:1] for x in signs._plain(signs.markdown(re.sub(r"\*\*|`|~~", "", c))) if x.isalnum())
        if len(w) > longest or not 2 <= len(j) or j in row:
            continue
        half = max(6, len(j) // 2)
        for head in (True, False):
            part = j[:half] if head else j[-half:]
            p = row.find(part) if len(part) >= 6 and len(j) > len(part) else -1
            if p < 0 or row.find(part, p + 1) >= 0:
                continue
            a = p if head else p + len(part) - len(j)
            said = row[a:a + len(j)] if a >= 0 else ""
            differ = [(x, y) for x, y in zip(said, j) if x != y]
            # another Latin letter makes another word, which the accounting finds; it does not read Greek ones
            if len(said) == len(j) and len(differ) == 1 and all(x.isalpha() for x in differ[0]) and any("\u0370" <= x <= "\u03ff" for x in differ[0]):
                out.append((n, " ".join(text[at[a]:at[a + len(j) - 1] + 1].split()), c))
                break
    return out


def lost_symbols(found, text, pages):
    """Pictures of a character (✓, □) that the PDF prints inside or right behind a short piece, and that paper.md has nowhere: (line, symbol, text)."""
    known = set(unicodedata.normalize("NFKC", text))
    whole = "\n".join(signs._plain(p) for p in pages)
    at = [k for k, c in enumerate(whole) if c.isalnum()]
    row, out = "".join(whole[k].lower()[:1] for k in at), []
    for n, c, w in found:
        j = "".join(x.lower()[:1] for x in signs._plain(signs.markdown(re.sub(r"\*\*|`|~~", "", c))) if x.isalnum())
        if len(w) > 12 or len(j) < 4 or (p := row.find(j)) < 0 or row.find(j, p + 1) >= 0:
            continue
        end = at[p + len(j)] if p + len(j) < len(at) else len(whole)
        behind = whole[at[p + len(j) - 1] + 1:end].split("\n")[0]
        for x in whole[at[p]:at[p + len(j) - 1] + 1] + behind:
            if unicodedata.category(x) == "So" and x not in known and x not in "©®™°◦":
                out.append((n, x, c))
                break
    return out


def in_the_title_block(lines, front):
    """Captions among the authors: (line, text)."""
    return [(n, l.strip("> ").strip()) for n, l in lines if n in front and re.match(r"\s*>\s*(?:Fig(?:ure|\.)|Table)\s*\d+\s*[:.]", l)]


def unprinted_words(found, page):
    """Words of four letters or more that stand beside a formula and are nowhere in the PDF: (line, word)."""
    known = set(page.words)
    return [(n, u) for n, c, w in found if _FORMULA.search(c) for u in w if len(u) > 5 and u.isalpha() and u not in known and not page.count(u)]


def bare_labels(lines, page, norm):
    """Figures and tables that paper.md calls unnumbered while the PDF prints a caption with a number that paper.md has nowhere: (line, the printed label). lines: without the title block."""
    said = " ".join(" ".join(norm(l)) for _, l in lines)
    out = []
    for kind in ("Figure", "Table"):
        bare = [n for n, l in lines if l.startswith(f"**{kind} (unnumbered).**")]
        printed = {page.words[k + 1] for k in range(len(page.words) - 1) if page.words[k] in (kind.lower(), kind[:3].lower()) and re.fullmatch(r"\d{1,2}", page.words[k + 1])}
        lost = sorted((x for x in printed if not re.search(rf"\b(?:{kind.lower()}|{kind[:3].lower()})s? {x}\b", said)), key=int)
        out += [(n, f"{kind} {number}") for n, number in zip(bare, lost)]
    return out


def surplus(found, page, pages):
    """For a paper of a few lines: pieces with a formula that have a letter or a digit more often than the whole PDF has it: (line, text). A formula can be printed in another order, not with
    characters of its own."""
    flat = lambda t: [x for x in unicodedata.normalize("NFKC", signs._plain(t)).lower() if x.isalnum()]
    printed, ours = Counter(flat("".join(pages))), Counter(x for _, c, _ in found for x in flat(signs.markdown(c)))
    more = {x for x, k in (ours - printed).items()}
    return [(n, c) for n, c, w in found if has_formula(c) and not page.count("".join(w)) and more & set(flat(signs.markdown(c)))]


def quotes_in_words(lines, page):
    """A quotation mark inside a word that the PDF prints without it: M"unchen, an accent written in Babel's way: (line, word)."""
    known = set(page.words)
    return [(n, m.group()) for n, l in lines for m in re.finditer(r"[^\W\d_]+\"[^\W\d_]+", l) if re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", m.group().lower())) in known]
