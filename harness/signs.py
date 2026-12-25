"""Percent signs, minus signs and relations between the words of the text: does paper.md print the same ones as the PDF?

The text accounting of validate.py compares words of letters and digits, so "+ 3" as "- 3", "a = b" as "a != b" or "5" for "5 %" pass there. Here each place between two words is compared
that the PDF and paper.md both have with the same two or three words on each side. A place is left alone when its words are cut in another way, which is common in formulas, or when the
PDF has a character there that is no known sign (fonts without a proper encoding). So this finds changed signs in running text, captions and tables; it proves nothing for the rest,
and says how many places it compared."""
import bisect
import re
import unicodedata
from collections import Counter, defaultdict

SIGNS = "%‰=≠<>≤≥+±∓×≈≡∼°√∞/·" + "".join(map(chr, range(0x391, 0x3ca)))
# paper.md writes a stacked fraction with / and separates entries with ·, and a root can stand on the other side of a word: these count only when the PDF has one and paper.md has none near
_ONE_WAY = "/√·∞"
_HARMLESS = re.compile(r"[\s.,;:!?()\[\]{}'\"“”‘’|*_`^$∗\ue011\\&§†‡•·…@#-]|[‐-―−]")
_LIKE = {"⩽": "≤", "⩾": "≥", "≦": "≤", "≧": "≥", "~": "∼", "＝": "=", "﹣": "−", "％": "%", "˚": "°"}


def _plain(text):
    text = unicodedata.normalize("NFKC", text.replace("≠", "\ue000")).replace("\ue000", "≠")
    return "".join(_LIKE.get(c, c) for c in re.sub(r"=\u0338|\u0338\s?=", "≠", text))


def _places(text, where):
    """key (three words before, two after) -> [(signs, dash, clean, place)] for each gap between two words."""
    toks = [(m.group().lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9]+", text)]
    known = [not _HARMLESS.sub("", "".join(c for c in text[a[2]:b[1]] if c not in SIGNS)) for a, b in zip(toks, toks[1:])]
    out = defaultdict(list)
    for k in range(2, len(toks) - 2):
        gap = text[toks[k][2]:toks[k + 1][1]]
        if len(gap) > 40:
            continue
        signs = "".join(sorted(c for c in gap if c in SIGNS))
        # the point or comma inside a number (1.270 is not 1,270), and the end of a sentence between two words; None: something else stands there, and nothing is said
        a, b, bare = toks[k][0], toks[k + 1][0], gap.strip()
        if a.isdigit() and b.isdigit():
            stop = {".": ".", ",": ",", ", ": ",", " ": " "}.get(gap)
        elif a.isalpha() and b.isalpha() and len(a) > 2 and not re.fullmatch("[ivxlc]+", a):
            stop = None if "\ue011" in gap else bare if len(bare) == 1 and bare in ".!?;:" and gap[0] == bare else "" if not bare or bare == "," else None
        else:
            stop = None
        dash = 2 if "−" in gap or re.search(r"(?:^|[\s(\[|^{])[-–]$", gap) and toks[k + 1][0][0].isdigit() else 1 if re.search("[-‐-―]", gap) else 0
        # a sign alone in a script, m_d^+, prints on the other side of the lower one, and of two scripts on one letter either can come first
        clean = all(known[k - 2:k + 2]) and not re.search(r"[\^_]\{?[-+−±∓*]\}?(?!\d)|_(?:\{[^{}]*\}|\w)\^|\^(?:\{[^{}]*\}|\w)_|\'\'\'|```", text[max(0, toks[k - 2][1] - 8):toks[k + 2][2] + 8])
        around = text[toks[k - 2][1]:toks[k + 2][2]]
        # the signs of the whole stretch: m_d^+ prints as "m+ d", with the sign on the other side of a word
        every = (tuple(sorted(c for c in around if c in SIGNS)), len(re.findall(r"[-‐-―−]", around)))
        out[tuple(t for t, _, _ in toks[k - 2:k + 3])].append((signs, dash, clean, where(toks[k][1]), " ".join(around.split()), every, text[max(0, toks[k][2] - 40):toks[k + 1][1] + 40], stop))
    return out


def markdown(line):
    """A line of paper.md without its marks and escapes."""
    line = re.sub(r"<((?:https?://|mailto:)[^<>\s]*)>", r"\1", line)
    line = re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", line.replace("&nbsp;", " ")))
    return re.sub(r"\\([^\w\s])", r"\1", re.sub(r"^(?:\s*(?:[-*]|\d+\.|>)(?:\s+|$))+", "", re.sub(r"</?(?:sub|sup|br|b|i|em)\s*/?>", "", line)))


def _each_once(items, what):
    """The first of the items that are the same in this respect: a text that says the same again and again is compared once."""
    out = {}
    for x in items:
        out.setdefault(what(x), x)
    return list(out.values())


def compare(pages, md_lines):
    """(differences, places compared that have a sign on either side). pages: the PDF's text by page; md_lines: [(line number, text)] of the paper's own text."""
    printed, ours = defaultdict(list), defaultdict(list)
    ends, text = [], ""
    for p, t in enumerate(pages, 1):
        text += _plain(t) + "\n"
        ends.append((len(text), p))
    at_end = [e for e, _ in ends]
    for key, got in _places(text, lambda at: ends[bisect.bisect_right(at_end, at)][1]).items():
        printed[key] += got
    starts, md = [], ""
    for n, t in md_lines:
        starts.append((len(md), n))
        md += _plain(re.sub(r"\*\*|(?<!\w)\*|\*(?!\w)", "", markdown(t))) + "\ue011\n"          # the end of a line of paper.md: a paragraph or a heading
    at_line = [s for s, _ in starts]
    for key, got in _places(md, lambda at: starts[bisect.bisect_right(at_line, at) - 1][1]).items():
        ours[key] += got
    differ, compared = [], 0
    for key, a in printed.items():
        b = ours.get(key)
        if not b or len(a) != len(b) or not all(x[2] for x in a + b):
            continue
        if None not in (stops := [x[7] for x in a + b]) and any(c.strip() for c in stops):
            compared += len(a)
            there, here = Counter(x[7] for x in a), Counter(y[7] for y in b)
            x = next((x for x in a if there[x[7]] > here[x[7]]), None)
            if x:
                differ.append((x[3], (y := next(y for y in b if y[7] != x[7]))[3], x[4], y[4]))
                continue
        if not any(x[0] or x[1] == 2 for x in a + b):
            continue
        compared += len(a)
        if Counter(x[5] for x in a) == Counter(x[5] for x in b):
            continue
        left, right = Counter(x[0] for x in a), Counter(x[0] for x in b)
        plain = lambda t: "".join(c for c in t if c not in _ONE_WAY)
        near = _each_once(b, lambda y: y[6])
        lost = next(((x, y) for x in _each_once(a, lambda x: x[0]) for y in near if right[x[0]] < left[x[0]] and any(c in x[0] and c not in y[6] for c in _ONE_WAY)), None)
        if lost:
            x, y = lost
            differ.append((x[3], y[3], x[4], y[4]))
        elif Counter(plain(x[0]) for x in a) != Counter(plain(x[0]) for x in b):
            x = next(x for x in a if left[x[0]] > right[x[0]])
            y = next(y for y in b if right[y[0]] > left[y[0]])
            differ.append((x[3], y[3], x[4], y[4]))
        elif sum(x[1] == 2 for x in a) > sum(y[1] > 0 for y in b) or sum(y[1] == 2 for y in b) > sum(x[1] > 0 for x in a):
            lost = sum(x[1] > 0 for x in a) > sum(y[1] > 0 for y in b)
            x = next((x for x in a if (x[1] > 0) == lost), a[0])
            y = next((y for y in b if (y[1] > 0) != lost), b[0])
            differ.append((x[3], y[3], x[4], y[4]))
    return differ, compared


_NUMBER = re.compile(r"(?P<n>\d+(?:,\d{3})*(?:\.\d+)?)(?![\d.]*\d)|(?P<w>[^\W\d_]+)|(?P<x>[\^_\\]|\[\^)")
_LABELS = {"fig": "figure", "figs": "figures", "tab": "table", "sec": "section", "eq": "equation", "eqs": "equations", "ref": "reference"}


def _one_sentence(before, behind):
    """Whether the number stands in the middle of a sentence, or right at its end: not the number of a page or a list, nor one that begins or ends another part of the text."""
    return not (re.search(r"(?<!\bfig)(?<!\bfigs)(?<!\beq)(?<!\beqs)(?<!\btab)(?<!\bsec)(?<!\bno)[.;:!?)\]\"”|#]\W*\s|[|#\]\[(]|\n\s*\n", before, re.I) or not re.fullmatch(r"[^=<>≤≥±×·|/#*]*", before)
                or not re.match(r"\s?%?[,)\]]?(?:\s|[.;:]\s|$)", behind) or re.search(r"[.;:!?\])|#]\W*\s+\S|\n\s*\n|[=<>≤≥±×·|/#]", behind))


_LINE_BEFORE, _LINE_BEHIND = re.compile(r"\n *\Z"), re.compile(r" *\n")


def _numbers(text, where):
    """key -> [(number, place, text)]: each number of the text by the words around it, two on each side, or four before or behind it. Only words of letters, one of them with four or
    more; a number beside another number, a letter or a script belongs to a formula and is left out."""
    toks = []
    for m in _NUMBER.finditer(text):
        kind = m.lastgroup
        t = m.group()
        if kind == "n":
            before, behind = text[m.start() - 1:m.start()], text[m.end():m.end() + 1]
            # alone on its line; the text itself is not cut for this, or every number would copy all of it
            if _LINE_BEFORE.search(text, max(0, m.start() - 200), m.start()) and _LINE_BEHIND.match(text, m.end()) or before and (before.isalnum() or before in "^_{\\.-–−/") or behind and (behind.isalnum() or behind in "^_}/-–−") \
                    or re.match(r"\.?\s*\n?\s*\.?\d|\.\s+[a-z]", text[m.end():m.end() + 6]) or re.search(r"\d\.?\s*\n?\s*\.?$", text[max(0, m.start() - 6):m.start()]):
                kind = "x"          # x2, 10^4, a range, a date, a number that a line's end cuts in two
        elif kind == "w":
            t = "".join(c for c in unicodedata.normalize("NFKD", t).lower() if not unicodedata.combining(c))
            t = _LABELS.get(t, t)
        toks.append((kind, t, m.start(), m.end()))
    out = defaultdict(list)
    for k, (kind, t, s, e) in enumerate(toks):
        if kind != "n":
            continue
        for lo, hi in ((2, 2), (4, 0), (1, 3), (0, 4)):
            around = toks[max(0, k - lo):k] + toks[k + 1:k + 1 + hi]
            if len(around) == lo + hi and all(a[0] == "w" for a in around) and any(len(a[1]) > 3 for a in around):
                a, b = (around[0][2] if lo else s), (around[-1][3] if hi else e)
                if b - a < 150 and _one_sentence(text[a:s], text[e:b] if hi else text[e:e + 3]) and not (lo > 1 and re.search(r"\n\W*(?:figs?|figure|tab|table)\W*$", text[a:s], re.I)):
                    out[(lo, *(x[1] for x in around))].append((t.replace(",", ""), where(s), " ".join(text[a:b].split())))
    return out


def compare_numbers(pages, md_lines):
    """(differences, numbers compared): numbers that stand between the same words in the PDF and in paper.md and are not the same. The text accounting looks at words in a window, where
    99.9 has the same pieces as 9.99."""
    text, ends, md, starts = "", [], "", []
    for p, t in enumerate(pages, 1):
        text += re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", _plain(t)) + "\n"
        ends.append((len(text), p))
    for n, t in md_lines:
        starts.append((len(md), n))
        md += _plain(re.sub(r"\*\*|(?<!\w)\*|\*(?!\w)", "", markdown(t))) + "\n"
    at_end, at_line = [e for e, _ in ends], [s for s, _ in starts]
    printed = _numbers(text, lambda at: ends[bisect.bisect_right(at_end, at)][1])
    ours = _numbers(md, lambda at: starts[bisect.bisect_right(at_line, at) - 1][1])
    differ, compared = {}, 0
    for key, a in printed.items():
        b = ours.get(key, ())
        if len(a) != len(b):
            continue
        compared += len(a)
        left, right = Counter(x[0] for x in a), Counter(x[0] for x in b)
        if left != right:
            x = next(x for x in a if left[x[0]] > right[x[0]])
            y = next(y for y in b if right[y[0]] > left[y[0]])
            differ.setdefault((x[0], x[1], y[0], y[1]), (x[1], y[1], x[2], y[2]))
    return list(differ.values()), compared
