"""Trace every number an extraction agent wrote to the paper, a measurement or a calculation.

overview.md, header.md, figure transcriptions, equation and table notes are written by an agent. For each number in them
this looks for support, best first:

  label       printed in the figure, caption, equation or table the note describes, or listed by OCR of its image
  reference   a figure, table, equation, section or citation number the paper has
  passage     printed in the paper near words or numbers the agent's sentence also uses
  measured    a value of the figure's own chart data; `paired` when a neighbouring number fits the same point or series
  calculated  a result in claims.json, or a sum, difference, ratio or percent change of two supported numbers beside it
  counted     the length of a list the note itself spells out
  elsewhere   the value occurs in the paper or the chart data, but nothing around it matches
  suspect     one digit away from a number printed in a passage (or stored for a data point) that fits much better
  untraced    found nowhere

The report lists `suspect` and `untraced`. `elsewhere` is weak support, because a mistyped number often lands on a value
printed somewhere else: its count is reported, and work/agent_numbers.json lists those numbers too.
"""
import ast
import bisect
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import pymupdf

from figsource import chart_stem, figure_source
from numtrace import Num, Pool, normalize, parse, value_match

LEVELS = ("label", "reference", "passage", "measured", "calculated", "counted", "elsewhere", "suspect", "untraced")
WINDOW = 220            # characters on each side that count as "near"
NEAR_MISS = 8.0         # how much better the passage of a number one digit away must match to make a number suspect
SHARED_WORDS = 7.0      # summed rarity (natural log of inverse frequency) of shared words that makes a passage match

_STOP = set("the and for with that this from are was were has have had not its their than then which when where while "
            "into over under between each both all any one two three four five six seven eight nine ten can may also "
            "more most less only same other but per via using used use value values figure table section panel left "
            "right top bottom text paper printed read see row rows column columns line lines number numbers".split())
_WORD = re.compile(r"[^\W\d_][^\W_]*")
_REF = re.compile(
    r"\b(?P<kind>figures?|figs?\.?|tables?|tabs?\.?|equations?|eqs?\.?|eqns?\.?|sections?|secs?\.?|§+|appendix|appendices|"
    r"refs?\.?|references?|citations?|pages?|pp?\.|step|steps|part|stage|phase|round|chapter|footnotes?|algorithms?|"
    r"theorems?|lemmas?|definitions?|propositions?|panels?)\s*\(?\s*(?P<nums>[A-Z]?\d+(?:\.\d+)*[a-z]?\)?"
    r"(?:\s*(?:,|-|and|to|through|&|or)+\s*\(?[A-Z]?\d+(?:\.\d+)*[a-z]?\)?)*)", re.I)
_SKIP = re.compile(r"https?://\S+|`[^`\n]*(?:/|\.\w{2,4}\b|_\w|\w_|\[\d)[^`\n]*`|\barXiv:\S+|\bdoi:?\s*\S+|\b10\.\d{4,}/\S+|#[0-9a-fA-F]{6}\b|\b\d{4}\.\d{4,5}(?:v\d+)?\b"
                   r"|\b[\w-]+\.(?:pdf|png|json|md|csv|py|tex|jpg)\b", re.I)


def _blank(m):
    return " " * len(m.group(0))


def words_of(text):
    return {w for w in (m.group(0).lower() for m in _WORD.finditer(text)) if len(w) > 2 and w not in _STOP}


def _key(n):
    return round(n.value * n.scale, 10)


class Passages:
    """Numbers printed in the paper, each with the words and numbers around it."""

    def __init__(self, text):
        self.items = []          # (Num, block text, start, end)
        self.pool = Pool()
        self.by_id = {}
        blocks, header, caption = [], "", ""
        for block in re.split(r"\n\s*\n", text):
            lines = block.strip("\n").split("\n")
            rows = [l for l in lines if l.lstrip().startswith("|")]
            if len(rows) >= 2 and len(rows) >= len(lines) - 1:
                header = rows[0]
                for r in rows:
                    if not re.fullmatch(r"[\s|:-]+", r):
                        blocks.append((normalize(r), normalize(header + " " + caption)))
                continue
            caption = block if re.match(r"\s*\*\*(?:Table|Figure)", block) else caption
            blocks.append((normalize(block), ""))
        df = Counter()
        for b, extra in blocks:
            nums = _with_parts(parse(b, words=True, normalized=True))
            for w in words_of(b):
                df[w] += 1
            for n in nums:
                self.by_id[id(n)] = len(self.items)
                self.items.append((n, b, extra))
            self.pool.add(nums)
        total = max(1, len(blocks))
        self.idf = defaultdict(lambda: math.log(total + 1), {w: math.log((total + 1) / (c + 0.5)) for w, c in df.items()})
        self._ctx = {}
        self.one_off = defaultdict(list)
        for i, (n, _, _) in enumerate(self.items):
            for k in _one_off(_digits(n)) if n.sig >= 2 and n.prefix != "§" else ():
                self.one_off[k].append(i)

    def score(self, i, words, nums, n):
        """How well the text around printed number i fits a sentence with these words and telling numbers."""
        cw, cn = self.context(i)
        s = self.items[i][0]
        shared = (cn & nums) - {_key(n), _key(s)}
        return sum(self.idf[w] for w in cw & words) + 4.0 * len(shared) - (2.0 if s.negative != n.negative else 0.0)

    def near_miss(self, n, words, nums, present):
        """(score, number, passage) of the best-fitting printed number one digit away from n, unless the sentence has it."""
        best, d = (-1.0, None, ""), _digits(n)
        for k in _one_off(d) if n.sig >= 2 and n.prefix == "" else ():
            for i in self.one_off.get(k, ()):
                s, block, _ = self.items[i]
                if s.prefix or _digits(s) == d or _digits(s) in present or _unit(s) != _unit(n):
                    continue
                sc = self.score(i, words, nums, n)
                if sc > best[0]:
                    best = (sc, s, block[max(0, s.start - 60):s.end + 40].strip())
        return best

    def context(self, i):
        if i not in self._ctx:
            n, b, extra = self.items[i]
            lo, hi = max(0, n.start - WINDOW), n.end + WINDOW
            near = b if extra else b[lo:hi]
            self._ctx[i] = (words_of(near) | words_of(extra),
                            {_key(m) for m in parse(near + " " + extra, normalized=True) if m.prefix != "§" and _telling(m)})
        return self._ctx[i]


def _digits(n):
    return re.sub(r"[^\d.]", "", re.split(r"[×x·*eE]|\s", n.text)[0])


def _unit(n):
    """Percent sign, K/million suffix and power of ten: what is left of a number when its digits are taken away."""
    return n.percent, n.scale, re.sub(r"\s", "", n.text[len(re.match(r"[\d.,]*", n.text).group()):]).lower()


def _one_off(d):
    """Keys two numbers share exactly when their digits differ in one place."""
    return {d[:i] + "*" + d[i + 1:] for i, c in enumerate(d) if c.isdigit()}


def _with_parts(nums):
    """Each number, plus the power of ten of 2.8 (+0.7 −0.3) × 10^14, which reads as part of the error before it."""
    out = list(nums)
    for n in nums:
        m = re.search(r"(?:×|x|·|∙|\*)\s?10\s?\^\s?\(?([+-]?\d+)", n.text)
        if m:
            e = 10.0 ** max(-300, min(300, int(m.group(1))))
            out += [replace(n, value=e, step=0.0, sig=1, negative=False), replace(n, value=n.value / e, step=n.step / e)]
    return out


def _telling(n):
    """A number specific enough that sharing it says something: not a small whole number."""
    return n.step < 1 or n.scale != 1 or n.value >= 20


def _all_matches(passages, n, limit=400):
    """Every number of the paper supporting n (sign ignored)."""
    pool = passages.pool
    if pool._keys is None:
        pool.items.sort(key=lambda kv: kv[0])
        pool._keys = [k for k, _ in pool.items]
    out, seen = [], set()
    for center, width in ((n.value * n.scale, n.step * n.scale), (n.value, n.step), (n.value / 100, n.step / 100),
                          (n.value * 100, n.step * 100)):
        pad = 0.51 * width + 1e-9 * max(1.0, abs(center))
        i = bisect.bisect_left(pool._keys, center - pad)
        while i < len(pool._keys) and pool._keys[i] <= center + pad and len(out) < limit:
            s = pool.items[i][1]
            if id(s) not in seen:
                seen.add(id(s))
                _, block, extra = passages.items[passages.by_id[id(s)]]
                if value_match(replace(n, prefix=""), replace(s, prefix=""),
                               extra + " " + block[max(0, s.start - 60):s.end + 60] if n.scale != 1 else ""):
                    out.append(s)
            i += 1
    return out


# ---------- measured values ----------
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _nums(v, n):
    return isinstance(v, (list, tuple)) and len(v) >= n and all(map(_num, v[:n]))


def _dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _axis_value(ax, pt):
    v = ax["slope"] * pt + ax["intercept"]
    return 10.0 ** min(v, 300) if ax.get("scale") == "log10" else v


_LAYOUT = {"bbox", "bbox_pt", "center_pt", "start_pt", "end_pt", "px", "stroke", "fill", "plot_box_px", "image", "pdf_bbox",
           "box_px", "x_center_pt", "pixels", "start_pos", "end_pos", "clipped_vertices", "page_size_pt", "dashes", "opacity"}


class Measured:
    """The figure's chart data as records: the numbers of one record (a point, a bar, a series summary) belong together."""

    def __init__(self, docs):
        self.records, self.curves = [], []
        for d in docs:
            self._walk(d, "")
            if isinstance(d, dict):
                self._segments(d)
        self.values, self.index = [], []
        for k, r in enumerate(self.records):
            for v in r:
                self.values.append((v, k))
        self.values.sort()
        self.keys = [v for v, _ in self.values]

    def _segments(self, d):
        """Straight strokes (error bars, reference lines) in axis units: ends, middle, length and half length. An agent's
        own data file may use these names for something else, so every value is checked before it is used."""
        for p in _dicts(d.get("panels")) or [d]:
            xa, ya = (p.get(k) if isinstance(p.get(k), dict) else {} for k in ("x_axis", "y_axis"))
            box = p.get("bbox_pt") if _nums(p.get("bbox_pt"), 4) else None
            if not all(_num(a.get("slope")) and _num(a.get("intercept")) for a in (xa, ya)):      # a symmetric log axis has no single slope
                continue
            tx, ty = (lambda q, a=a: _axis_value(a, q) for a in (xa, ya))
            for g in _dicts(d.get("segments")):
                a, b = g.get("start_pt"), g.get("end_pt")
                if not _nums(a, 2) or not _nums(b, 2) or (box and not all(box[0] - 2 <= q[0] <= box[2] + 2 and box[1] - 2 <= q[1] <= box[3] + 2 for q in (a, b))):
                    continue
                (x0, y0), (x1, y1) = ((tx(q[0]), ty(q[1])) for q in (a, b))
                self.records.append((x0, y0, x1, y1, (x0 + x1) / 2, (y0 + y1) / 2, abs(x1 - x0), abs(y1 - y0),
                                     abs(x1 - x0) / 2, abs(y1 - y0) / 2))
            for g in _dicts(d.get("filled_boxes")):       # drawn bars: position, both ends, height
                b = g.get("bbox_pt")
                if not _nums(b, 4) or (box and not (box[0] - 2 <= b[0] and b[2] <= box[2] + 2 and box[1] - 2 <= b[1] and b[3] <= box[3] + 2)):
                    continue
                x0, x1, y0, y1 = tx(b[0]), tx(b[2]), ty(b[1]), ty(b[3])
                self.records.append(((x0 + x1) / 2, y0, y1, y0 - y1, x0, x1))

    def _series(self, pts):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        lo, hi = min(range(len(ys)), key=ys.__getitem__), max(range(len(ys)), key=ys.__getitem__)
        self.records.append((len(pts), min(xs), max(xs), ys[lo], xs[lo], ys[hi], xs[hi], ys[0], ys[-1], ys[hi] - ys[lo],
                             (ys[hi] - ys[lo]) / 2))

    def _walk(self, o, key):
        if key in _LAYOUT:
            return
        if isinstance(o, dict):
            r = tuple(v for k, v in o.items() if _num(v) and k not in _LAYOUT)
            if r:
                self.records.append(r)
            for k, v in o.items():
                self._walk(v, k)
        elif isinstance(o, list) and o:
            if all(_num(v) for v in o):
                self.records.append(tuple(o) if len(o) <= 6 else (len(o), min(o), max(o)))
                if len(o) > 6:
                    self.records += [(v,) for v in o]
                return
            self.records.append((len(o),))
            pts = None
            if all(isinstance(p, list) and len(p) == 2 and all(map(_num, p)) for p in o):
                pts = [tuple(p) for p in o]
            elif all(isinstance(p, dict) for p in o) and any(_num(p.get("x")) and _num(p.get("y")) for p in o):
                groups = defaultdict(list)
                for p in o:
                    if _num(p.get("x")) and _num(p.get("y")):
                        groups[str(p.get("fill") or p.get("series") or "")].append((p["x"], p["y"]))
                for g in groups.values():
                    self._series(g)
                pts = [p for g in groups.values() for p in g]
            elif all(isinstance(p, dict) for p in o) and any(_num(p.get("value")) for p in o):
                vs = [p["value"] for p in o if _num(p.get("value"))]
                self.records.append((len(vs), min(vs), max(vs)))
            if pts and len(pts) >= 2:
                self._series(pts)
                self.curves.append(sorted(pts))
            for v in o:
                self._walk(v, key)

    def _near(self, n, rough):
        tol = max(0.5 * n.step * n.scale * (1 + 1e-6), 1e-9 * abs(n.value))
        if rough:
            tol = max(tol, 0.03 * abs(n.value * n.scale))
        elif n.sig < 2 and n.step >= 1:
            tol = 1e-9
        for v, t in ((n.value * n.scale, tol), (n.value, tol / n.scale), (n.value / 100, tol / 100), (n.value * 100, tol * 100)):
            for s in (v, -v):
                i = bisect.bisect_left(self.keys, s - t)
                while i < len(self.keys) and self.keys[i] <= s + t:
                    yield self.values[i][1]
                    i += 1

    def find(self, n, partners, rough=False):
        """(found, paired): does a record hold n, and does one of them also hold a partner?"""
        mine = set(self._near(n, rough))
        for p in partners:
            if p is not n and not _same_value(p, n) and mine & set(self._near(p, False)):
                return True, True
        for p in partners:
            if p is n:
                continue
            for c in self.curves:           # a value read along a drawn line at a stated x (or the x at a stated y)
                for a, b in ((p, n), (n, p)):
                    x, y = _signed(a), _signed(b)
                    if c[0][0] <= x <= c[-1][0]:
                        at = _interp(c, x)
                        if abs(at - y) <= max(0.6 * b.step * b.scale, 0.03 * abs(y) if rough else 0):
                            return True, True
        return bool(mine), False


    def near_miss(self, n, partners):
        """A stored value one digit away from n in a record that holds one of its partners."""
        if n.sig < 2 or n.prefix:
            return None
        d = _digits(n)
        dec, keys = len(d.split(".")[1]) if "." in d else 0, _one_off(d)
        for p in partners:
            if p is n or not _telling(p):
                continue
            for k in set(self._near(p, False)):
                for v in self.records[k] if len(self.records[k]) <= 8 else ():
                    t = f"{abs(v / n.scale):.{dec}f}"
                    if t != d and _one_off(t) & keys:
                        return t
        return None


def _signed(n):
    return (-1 if n.negative else 1) * n.value * n.scale


def _same_value(a, b):
    return _key(a) == _key(b)


def _interp(c, x):
    i = bisect.bisect_left(c, (x, -math.inf))
    if i == 0:
        return c[0][1]
    if i >= len(c):
        return c[-1][1]
    (x0, y0), (x1, y1) = c[i - 1], c[i]
    return y1 if x1 == x0 else y0 + (y1 - y0) * (x - x0) / (x1 - x0)


# ---------- the agent's own text ----------
_APPROX = re.compile(r"(?:≈|~|∼|about|around|roughly|approximately|near|nearly|almost|ca\.)\s*[-+]?$", re.I)
_TUPLE = re.compile(r"\([^()\n]*\d[^()\n]*\)")


def units(text):
    """Split agent text into sentences and table rows: (unit, start of the unit in the text, table header or None)."""
    out, pos, header = [], 0, None
    for line in text.split("\n"):
        if line.lstrip().startswith("|"):
            if header is None:
                header = line
            if not re.fullmatch(r"[\s|:-]+", line):
                out.append((line, pos, header if header is not line else None))
        else:
            header = None
            last = 0
            for m in re.finditer(r"(?<=[.;:!?])\s+(?=[^a-z\s\d])", line):
                out.append((line[last:m.start()], pos + last, None)); last = m.end()
            out.append((line[last:], pos + last, None))
        pos += len(line) + 1
    return [u for u in out if u[0].strip()]


def _cells(row):
    """[(start, end)] of the cells of a Markdown table row."""
    cuts = [i for i, c in enumerate(row) if c == "|" and (i == 0 or row[i - 1] != "\\")]
    return [(a + 1, b) for a, b in zip(cuts, cuts[1:])]


def _partners(unit, nums, n, header):
    """Numbers that should belong to the same data point as n: its bracketed pair, else its table cell with the row's
    first cell and the column's header, else the numbers beside it in the sentence."""
    for m in _TUPLE.finditer(unit):
        if m.start() <= n.start < m.end():
            inside = [k for k in nums if m.start() <= k.start < m.end() and k is not n]
            if inside:
                return inside
    cells = _cells(unit) if header is not None else []
    for i, (a, b) in enumerate(cells):
        if a <= n.start < b:
            same = [k for k in nums if a <= k.start < b and k is not n]
            first = [k for k in nums if cells[0][0] <= k.start < cells[0][1]] if i else []
            hc = _cells(header)
            head = parse(header[hc[i][0]:hc[i][1]], normalized=True) if i < len(hc) else []
            return same + first + head
    if cells:
        return []
    return sorted((k for k in nums if k is not n), key=lambda k: abs(k.start - n.start))[:6]


def _calculated(n, others, supported):
    """n as a sum, difference, ratio or percent change of two supported numbers beside it."""
    near = sorted((k for k in others if k in supported and k is not n), key=lambda k: abs(k.start - n.start))[:6]
    vals = [_signed(k) for k in near]
    target, tol = n.value * n.scale, 0.51 * n.step * n.scale
    if n.sig < 2 and n.step >= 1 and n.scale == 1:
        tol = 1e-9
    for i, a in enumerate(vals):
        for b in vals[i + 1:]:
            tries = [abs(a - b), a + b]
            if a and b:
                tries += [a / b, b / a, abs(a - b) / abs(a), abs(a - b) / abs(b)]
                if n.percent:
                    tries += [100 * t for t in tries[-4:]]
            if any(abs(abs(t) - target) <= tol for t in tries):
                return f"from {a:g} and {b:g}"
    return None


def _arithmetic(u, n):
    """n follows "=" after a sum or product the note writes out: 2 × (3·3·64·64) = 73,728."""
    before = u[max(0, n.start - 200):n.start].rstrip()
    if not before.endswith(("=", "≈")):
        return False
    m = re.search(r"([\d.,\s()+\-×x·*/]*\d\)?)\s*[=≈]$", before)
    if not m or not re.search(r"\d\)?\s*[+\-×x·*/]\s*\(?\d", m.group(1)):
        return False
    expr = re.sub(r"(?<=\d),(?=\d{3})", "", m.group(1)).strip(" ,.").replace("×", "*").replace("x", "*").replace("·", "*")
    while expr.count(")") > expr.count("("):
        expr = expr[:expr.rindex(")")] + expr[expr.rindex(")") + 1:]
    try:
        v = _eval(ast.parse(expr, mode="eval").body)
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError, RecursionError):
        return False
    return abs(v - _signed(n)) <= max(0.51 * n.step * n.scale if n.step < 1 or n.scale > 1 else 0, 1e-9 * abs(v))


def _eval(e):
    if isinstance(e, ast.Constant) and _num(e.value):
        return float(e.value)
    if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.USub):
        return -_eval(e.operand)
    if isinstance(e, ast.BinOp):
        a, b = _eval(e.left), _eval(e.right)
        return a + b if isinstance(e.op, ast.Add) else a - b if isinstance(e.op, ast.Sub) else \
            a * b if isinstance(e.op, ast.Mult) else a / b if isinstance(e.op, ast.Div) else _bad()
    return _bad()


def _bad():
    raise ValueError("not plain arithmetic")


def _counted(unit, n):
    """n is the length of the quoted, bulleted or comma-separated list that follows it."""
    if n.step != 1 or n.value > 200 or n.value < 1:
        return False
    after = unit[n.end:]
    m = re.search(r"[:(]\s*", after[:80])
    if not m:
        return False
    tail = after[m.end():]
    quoted = re.findall(r'["“][^"”]+["”]', tail)
    parts = [p for p in re.split(r",|;|\band\b", tail.split(")")[0] if after[m.start()] == "(" else tail) if p.strip(" .")]
    return n.value in (len(quoted), len(parts))


class References:
    """Which figure, table, equation, section and citation numbers the paper has."""

    def __init__(self, man, text):
        up = lambda s: str(s or "").upper().rstrip(".")
        self.have = {"fig": {up(f.get("number")) for f in man.get("figures", [])},
                     "tab": {up(t.get("number")) for t in man.get("tables", [])},
                     "eq": {up(e.get("number") or e.get("n")) for e in man.get("equations", [])}}
        self.ids = {str(i.get("id") or "").lower() for k in ("figures", "tables", "equations") for i in man.get(k, [])} \
            | {f"eq{i.get('n')}" for i in man.get("equations", [])}
        self.sections = {up(m) for m in re.findall(r"(?m)^#+\s+(?:Appendix\s+)?([A-Z]?\d*(?:\.\d+)*)[.:\s]", text)}
        self.text = text

    def has(self, kind, num):
        k, num = kind.lower(), num.upper().strip("()")
        base = re.sub(r"[A-Z]$", "", num) if re.search(r"\d[A-Z]$", num) else num
        if k.startswith("eq") and re.search(rf"\({re.escape(num)}\)|\bEq(?:s|uation|uations|n)?\.?\s*\(?{re.escape(num)}\b", self.text, re.I):
            return True
        for tag in ("fig", "tab", "eq"):
            if k.startswith(tag) and "." in num and num in self.sections:       # "Table 1, 4.1": a table and a section
                return True
            if k.startswith(tag):
                return bool({num, base, "S" + num, "S" + base} & self.have[tag]) or bool(
                    re.search(rf"\b{tag}\w*\.?\s*{re.escape(num)}(?!\d|\.\d)", self.text, re.I))
        if k.startswith(("sec", "§", "app")):
            return bool({num, base} & self.sections) or bool(re.search(rf"(?<![\d.]){re.escape(num)}(?![\d.]*\d)", self.text, re.I))
        return None


def trace_file(text, passages, refs, labels, measured, claims, by_figure=None):
    """[{n, level, evidence, context}] for every number in one agent file. labels and measured: the printed text and
    chart data of the figure the file describes. by_figure: {figure number: Measured}, for sentences that name one."""
    clean = _SKIP.sub(_blank, text)
    found = []
    for unit, _start, header in units(clean):
        u = normalize(unit)
        head = normalize(header) if header else None
        ref_spans = []
        for m in _REF.finditer(u):
            for k in re.finditer(r"[A-Za-z]?\d+(?:\.\d+)*[a-z]?", m.group("nums")):
                ref_spans.append((m.start("nums") + k.start(), m.start("nums") + k.end(), refs.has(m.group("kind"), k.group()), m.group(0)))
        for m in re.finditer(r"\[\d+(?:\s*[,-]\s*\d+)*\]", u):
            ok = all(f"[{k}" in refs.text or re.search(rf"(?m)^\s*(?:[-*]\s*)?\[?{k}[\].]", refs.text) for k in re.findall(r"\d+", m.group()))
            if ok:                      # else it may be an interval, [256, 480]
                ref_spans.append((m.start(), m.end(), ok, m.group()))
        nums = parse(u, normalized=True)
        uwords = words_of(u) | (words_of(head) if head else set())
        unums = {_key(m) for m in nums if m.prefix != "§" and _telling(m)} | (
            {_key(m) for m in parse(head, normalized=True) if m.prefix != "§" and _telling(m)} if head else set())
        named = [by_figure[k.upper()] for m in _REF.finditer(u) if m.group("kind").lower().startswith("fig")
                 for k in re.findall(r"[A-Za-z]?\d+", m.group("nums")) if k.upper() in by_figure] if by_figure else []
        present = {_digits(n) for n in nums}
        rows = []
        for n in nums:
            if n.prefix in ("eq", "fig", "tab", "table", "unnumbered", "figs", "tables") and (n.prefix + n.text) in refs.ids:
                rows.append([n, "reference", "the bundle's own name for an item"])
                continue
            ref = next((r for r in ref_spans if r[0] <= n.start < r[1]), None)
            if ref and ref[2] is not None:
                rows.append([n, "reference" if ref[2] else "untraced", ref[3]])
                continue
            if n.prefix == "" and re.fullmatch(r"\d+\.\d+", n.text) and n.text in refs.sections and (
                    (head and re.search(r"\bsections?\b|\bwhere\b|\bsource\b|\blocation\b|§", head, re.I) and u.rstrip(" |").rfind("|") < n.start)
                    or (re.search(r"(?:^|[(·,;:-])\s*$", u[:n.start]) and re.match(r"\s*(?:[),;]|$)|\s+[A-Za-z]{3}", u[n.end:]))):
                rows.append([n, "reference", "a section number"])
                continue
            if n.prefix == "§":
                rows.append([n, "reference" if n.text in refs.sections or n.text in refs.text else "untraced", n.text])
                continue
            if labels is not None and labels.find(n, ignore_prefix=True):
                rows.append([n, "label", "the item's own printed text"])
                continue
            best, best_score, where = None, -1.0, ""
            for s in _all_matches(passages, n) if n.prefix != "§" else ():
                i = passages.by_id[id(s)]
                score = passages.score(i, uwords, unums, n)
                if score > best_score:
                    best, best_score = s, score
                    src = passages.items[i]
                    where = src[1][max(0, s.start - 60):s.end + 40].strip()
            miss = passages.near_miss(n, uwords, unums, present)
            fit = SHARED_WORDS + 3 if measured is None else 2 * SHARED_WORDS      # chart values rarely stand in the text
            miss = miss if miss[0] >= fit and miss[0] - best_score > NEAR_MISS else None
            if best is not None and best_score >= SHARED_WORDS and not miss:
                rows.append([n, "passage", where])
                continue
            m_found = m_paired = False
            partners = _partners(u, nums, n, head)
            for source in [measured] if measured is not None else named:
                rough = bool(_APPROX.search(u[:n.start]))
                hit, m_paired = source.find(n, partners, rough)
                m_found |= hit
                if m_paired:
                    break
            if m_found or m_paired:
                if m_paired:
                    rows.append([n, "measured", "paired with a neighbouring number in the chart data"])
                    continue
            if claims.find(replace(n, prefix=""), u):
                rows.append([n, "calculated", "agent/claims.json"])
                continue
            if miss:
                rows.append([n, "suspect", f"{miss[1].text}: “{miss[2]}”"])
                continue
            if m_found or best is not None:
                rows.append([n, "elsewhere", "a value in the chart data" if m_found else where])
                continue
            stored = measured.near_miss(n, partners) if measured is not None else None
            rows.append([n, "untraced", f"the chart data has {stored} at that point" if stored else ""])
        weak = [r[0] for r in rows if r[1] not in ("untraced", "suspect")]
        for r in rows:
            if r[1] in ("untraced", "suspect") and r[0].prefix != "§":
                calc = _calculated(r[0], nums, weak)
                if _arithmetic(u, r[0]):
                    r[1:] = ["calculated", "the sum or product written before it"]
                elif calc:
                    r[1:] = ["calculated", calc]
                elif _counted(u, r[0]):
                    r[1:] = ["counted", "a list in the same sentence"]
        for n, lev, ev in rows:
            found.append({"number": n.text if "(" in n.text else n.text.rstrip(")"), "level": lev, "evidence": ev,
                          "context": u[max(0, n.start - 70):n.end + 50].strip()})
    return found


# ---------- one paper ----------
def _load(path):
    """A chart data file, or {} when it is not valid JSON: the chart checks report that file themselves."""
    try:
        return json.loads(path.read_text())
    except ValueError:
        return {}


def _figure_evidence(P, f, doc):
    """(Pool of the text printed in the figure, chart data documents) for one figure of the manifest."""
    fid = f.get("id") or f"fig{f['number']}"
    printed, docs, charts = [f.get("caption") or "", f.get("source_text") or ""], [], P / "work/charts"
    sources = [s for s in (f.get("sources") or [f.get("source_file")]) if s]
    for stem in dict.fromkeys([chart_stem(s) for s in sources] + [fid]):
        cj = charts / f"{stem}.json"
        if cj.exists():
            docs.append(d := _load(cj))
            for b in d.get("text_blocks") or []:
                printed += [b["text"], b.get("text_marked") or ""]
    same = lambda g: [x for x in sorted(g) if re.fullmatch(rf"{re.escape(fid)}(?:_.*)?", x.stem)]
    docs += [_load(x) for x in same(charts.glob(f"{fid}*_raster.json")) + same(charts.glob(f"{fid}*_reading.json"))]
    docs += [_load(x) for x in same((P / "agent/data").glob(f"{fid}*.json"))]
    if f.get("pgfplots"):
        docs.append(f["pgfplots"])
        printed.append(json.dumps(f["pgfplots"], ensure_ascii=False))
    if f.get("bbox") and f.get("page"):
        printed.append(doc[int(f["page"]) - 1].get_text(clip=pymupdf.Rect(f["bbox"])))
    for im in [P / "out/figures" / f"{fid}.png"] + [
            source for s in sources if s.lower().endswith((".png", ".jpg", ".jpeg")) and (source := figure_source(P, s))]:
        if im.is_file():
            try:
                px = pymupdf.Pixmap(str(im))
            except Exception:       # no image; the report names it (meaning.py)
                continue
            printed.append(f"{px.width} {px.height}")
    return Pool(_with_parts(parse("\n".join(printed), words=True))), docs


def trace_paper(P, man, evidence, claim_values, doc):
    """{agent file: [rows of trace_file]} for every agent-written file of a paper. evidence: paper.md without the
    agent's text. claim_values: numbers claims.json recomputed or states."""
    passages = Passages(evidence + "\n\n" + "\n\n".join(p.get_text() for p in doc))
    refs = References(man, evidence)
    claims = Pool([Num(f"{v:g}", 0, 0, abs(v), 1.0, 0.0, 12, v < 0, False, "") for v in claim_values])
    printed, measured, by_number = {}, {}, {}
    for f in man.get("figures", []):
        fid = f.get("id") or f"fig{f['number']}"
        printed[fid], docs = _figure_evidence(P, f, doc)
        measured[fid] = Measured(docs)
        if f.get("number"):
            by_number[str(f["number"]).upper()] = measured[fid]
    eqs = {str(e.get("id") or f"eq{e.get('n')}"): Pool(_with_parts(parse(
        " ".join(str(e.get(k) or "") for k in ("number", "latex", "glyphs", "latex_proposal")), words=True))) for e in man.get("equations", [])}
    A, out = P / "agent", {}
    for name in ("overview.md", "header.md"):
        if (A / name).is_file():
            out[name] = trace_file((A / name).read_text(), passages, refs, None, None, claims, by_number)
    for sub in ("figures", "equations", "tables"):
        for tf in sorted((A / sub).glob("*.md")):
            own = printed if sub == "figures" else eqs if sub == "equations" else {}
            data = measured.get(tf.stem) if sub == "figures" else None
            out[f"{sub}/{tf.name}"] = trace_file(tf.read_text(), passages, refs, own.get(tf.stem), data, claims,
                                                 None if data is not None else by_number)
    return out


def _natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def run(P, man, evidence, claim_values, doc):
    """(report lines, warnings). Writes work/agent_numbers.json."""
    found = trace_paper(P, man, evidence, claim_values, doc)
    rows = ["", "## 4b. Numbers the agent wrote", ""]
    if not any(found.values()):
        return rows + ["- none"], []
    rows += ["Each number in the agent's files, by the best support found for it. *Printed* means in the item itself or in a "
             "paper passage that shares words or numbers with the agent's sentence. *Value only* means the value occurs in "
             "the paper or the chart data with nothing around it matching, which a mistyped number can also do.", "",
             "| Agent files | Numbers | Printed | Cross-reference | Measured | Calculated or counted | Value only | One digit off | Not traced |",
             "|---|---|---|---|---|---|---|---|---|"]
    groups = defaultdict(Counter)
    for f, rs in found.items():
        for r in rs:
            groups[f.split("/")[0] if "/" in f else f][r["level"]] += 1
    for g, c in groups.items():
        rows.append(f"| {g if g.endswith('.md') else g + '/'} | {sum(c.values())} | {c['label'] + c['passage']} | {c['reference']} | {c['measured']} | "
                    f"{c['calculated'] + c['counted']} | {c['elsewhere']} | {c['suspect']} | {c['untraced']} |")
    flagged = {f: [r for r in rs if r["level"] in ("suspect", "untraced")] for f, rs in found.items()}
    flagged = {f: rs for f, rs in sorted(flagged.items(), key=lambda kv: (kv[0].count("/"), _natural(kv[0]))) if rs}
    warn = []
    n = sum(map(len, flagged.values()))
    if n:
        rows += ["", f"{n} numbers not traced to the paper, a measurement or a calculation. Check each against the source. To have one "
                     f"traced, put a calculation in `agent/claims.json` or a measurement in `agent/data/`. A number in brackets is "
                     f"printed in the best-matching passage and differs in one digit.", ""]
        for f, rs in flagged.items():
            seen = list(dict.fromkeys(r["number"] + (f" [{r['evidence'].split(': “')[0]}]" if r["level"] == "suspect" else "")
                                      for r in sorted(rs, key=lambda r: r["level"])))
            rows.append(f"- `agent/{f}`: {', '.join(seen[:25])}" + (f", and {len(seen) - 25} more" if len(seen) > 25 else ""))
        top = [f"`agent/{f}` ({len(rs)})" for f, rs in sorted(flagged.items(), key=lambda kv: (kv[0].count("/"), -len(kv[1])))]
        warn.append(f"{n} of {sum(map(len, found.values()))} numbers the agent wrote are not traced to the paper, a measurement or a "
                    f"calculation: {', '.join(top[:6])}" + (f" and {len(top) - 6} more files" if len(top) > 6 else "")
                    + " (section 4b lists them)")
    listed = {k: {f: hits for f, rs in found.items() if (hits := [{"number": r["number"], "context": r["context"], "evidence": r["evidence"]}
                                                               for r in rs if r["level"] == k])} for k in ("suspect", "untraced", "elsewhere")}
    (P / "work/agent_numbers.json").write_text(json.dumps(
        {"counts": {f: dict(Counter(r["level"] for r in rs)) for f, rs in found.items()}, "one_digit_off": listed["suspect"],
         "untraced": listed["untraced"], "value_only": listed["elsewhere"]}, indent=1, ensure_ascii=False) + "\n")
    return rows, warn
