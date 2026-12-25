"""Percent signs, minus signs and relations between the words of the text: does paper.md print the same ones as the PDF?

The text accounting of validate.py compares words of letters and digits, so "+ 3" as "- 3", "a = b" as "a != b" or "5" for "5 %" pass there. Here each place between two words is compared
that the PDF and paper.md both have with the same two or three words on each side. A place is left alone when its words are cut in another way, which is common in formulas, or when the
PDF has a character there that is no known sign (fonts without a proper encoding). So this finds changed signs in running text, captions and tables; it proves nothing for the rest,
and says how many places it compared."""
import bisect
import re
import unicodedata
from collections import Counter, defaultdict

SIGNS = "%‰=≠<>≤≥+±∓×≈≡∼°"
_HARMLESS = re.compile(r"[\s.,;:!?()\[\]{}'\"“”‘’/|*_`^$\\&§†‡•·…-]|[‐-―−]")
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
        dash = 2 if "−" in gap or re.search(r"(?:^|[\s(\[|])[-–]$", gap) and toks[k + 1][0][0].isdigit() else 1 if re.search("[-‐-―]", gap) else 0
        # a sign alone in a script, m_d^+, prints on the other side of the lower one, and of two scripts on one letter either can come first
        clean = all(known[k - 2:k + 2]) and not re.search(r"[\^_]\{?[-+−±∓*]\}?(?!\d)|_\{[^{}]*\}\^|\^\{[^{}]*\}_", text[max(0, toks[k - 2][1] - 8):toks[k + 2][2] + 8])
        around = text[toks[k - 2][1]:toks[k + 2][2]]
        # the signs of the whole stretch: m_d^+ prints as "m+ d", with the sign on the other side of a word
        every = (tuple(sorted(c for c in around if c in SIGNS)), len(re.findall(r"[-‐-―−]", around)))
        out[tuple(t for t, _, _ in toks[k - 2:k + 3])].append((signs, dash, clean, where(toks[k][1]), " ".join(around.split()), every))
    return out


def markdown(line):
    """A line of paper.md without its marks and escapes."""
    line = re.sub(r"<((?:https?://|mailto:)[^<>\s]*)>", r"\1", line)
    line = re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", line.replace("&nbsp;", " ")))
    return re.sub(r"\\([^\w\s])", r"\1", re.sub(r"^(?:\s*(?:[-*]|\d+\.|>)(?:\s+|$))+", "", re.sub(r"</?(?:sub|sup|br|b|i|em)\s*/?>", "", line)))


def compare(pages, md_lines):
    """(differences, places compared that have a sign on either side). pages: the PDF's text by page; md_lines: [(line number, text)] of the paper's own text."""
    printed, ours = defaultdict(list), defaultdict(list)
    ends, text = [], ""
    for p, t in enumerate(pages, 1):
        text += _plain(t) + "\n"
        ends.append((len(text), p))
    for key, got in _places(text, lambda at: ends[bisect.bisect_right([e for e, _ in ends], at)][1]).items():
        printed[key] += got
    starts, md = [], ""
    for n, t in md_lines:
        starts.append((len(md), n))
        md += _plain(markdown(t)) + "\n"
    at_line = [s for s, _ in starts]
    for key, got in _places(md, lambda at: starts[bisect.bisect_right(at_line, at) - 1][1]).items():
        ours[key] += got
    differ, compared = [], 0
    for key, a in printed.items():
        b = ours.get(key)
        if not b or len(a) != len(b) or not all(x[2] for x in a + b):
            continue
        if not any(x[0] or x[1] == 2 for x in a + b):
            continue
        compared += len(a)
        if Counter(x[5] for x in a) == Counter(x[5] for x in b):
            continue
        left, right = Counter(x[0] for x in a), Counter(x[0] for x in b)
        if left != right:
            x = next(x for x in a if left[x[0]] > right[x[0]])
            y = next(y for y in b if right[y[0]] > left[y[0]])
            differ.append((x[3], y[3], x[4], y[4]))
        elif sum(x[1] == 2 for x in a) and not all(y[1] for y in b) and all(x[1] for x in a) or sum(y[1] == 2 for y in b) and not all(x[1] for x in a) and all(y[1] for y in b):
            x, y = next((x for x in a if not x[1]), a[0]), next((y for y in b if not y[1]), b[0])
            differ.append((x[3], y[3], x[4], y[4]))
    return differ, compared
