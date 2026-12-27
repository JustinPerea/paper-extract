"""Read numbers out of paper text and decide whether one written number is supported by another.

Shared by extract_table.py (is an extracted value in its quote?) and validate.py (can an agent-written number be
traced to the paper?). A number is compared whole, with its sign, its unit scale (K, million, ×10^6) and its written
precision, so "42" is not found inside "142" and "8900" is not a rounding of "0.31".
"""
import bisect
import re
import unicodedata
from dataclasses import dataclass

_SUPERSCRIPT = {c: d for c, d in zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")}
_SUBSCRIPT = {c: d for c, d in zip("₀₁₂₃₄₅₆₇₈₉", "0123456789")}
_SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}
_SCALE_CUE = {
    1e3: re.compile(r"\bthousands?\b|\(k\)|\bk\b|10\^3\b", re.I),
    1e6: re.compile(r"\bmillions?\b|\(m\)|\bM\b|10\^6\b"),
    1e9: re.compile(r"\bbillions?\b|\(b\)|\bB\b|10\^9\b"),
    1e12: re.compile(r"\btrillions?\b|\(t\)|\bT\b|10\^12\b"),
}
_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_WORD_RE = re.compile(
    r"\b(?:(" + "|".join(_TENS) + r")(?:-(one|two|three|four|five|six|seven|eight|nine))?|(" + "|".join(_WORDS) + r"))\b", re.I)

_MANT = r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|(?<![\w.])\.\d+"
_NUM_RE = re.compile(
    rf"(?P<dotted>(?<![\w.])\d+(?:\.\d+){{2,}})"
    rf"|(?P<mant>{_MANT})"
    r"(?:(?P<sci>\s?(?:×|x|·|∙|\*)\s?10\s?\^\s?\(?(?P<exp>[+-]?\d+)\)?)|[eE](?P<eexp>[+-]?\d+)(?![\w.]))?"
    r"(?:\s?(?P<pct>%|percent\b|per cent\b)|(?P<suf>[KkMBT])(?![A-Za-z0-9])|\s(?P<word>thousand|million|billion|trillion)\b)?"
)


@dataclass(frozen=True)
class Num:
    text: str            # as written, after typography is normalized
    start: int           # offsets into normalize(text)
    end: int
    value: float         # without sign, before unit scale
    scale: float         # 1, 1e3, 1e6, …
    step: float          # one unit in the last written place, before unit scale
    sig: int             # significant digits as written
    negative: bool
    percent: bool
    prefix: str          # letters the digits are attached to: "resnet" for ResNet-50, "" for a free-standing number


def normalize(text):
    """Typography that changes how a number reads: minus signs, superscripts, subscripts, TeX products."""
    out, prev_sup = [], False
    for c in str(text):
        if c in _SUPERSCRIPT:
            out.append(("" if prev_sup else "^") + _SUPERSCRIPT[c]); prev_sup = True
            continue
        prev_sup = False
        out.append("_" + _SUBSCRIPT[c] if c in _SUBSCRIPT else c)
    t = unicodedata.normalize("NFKC", "".join(out))
    t = re.sub(r"−\s*(?=[\d.])", "-", t).replace("−", "-").replace("–", "-").replace("—", " - ")
    t = re.sub(r"\\(?:times|cdot)\b", "×", t).replace("\\%", "%")
    t = re.sub(r"(?<=\d)(\s?)[xX](\s?)(?=\d)", r"\1×\2", t)
    t = t.replace("{,}", ",")
    t = re.sub(r"\^\{([^{}]*)\}", r"^\1", t)
    return re.sub(r"[*`$]", "", t)


def parse(text, words=False, normalized=False):
    """Every number in the text. words=True also reads spelled-out integers up to ninety-nine."""
    t = text if normalized else normalize(text)
    out, done = [], 0
    for m in _NUM_RE.finditer(t):
        s = m.start()
        if s < done:                     # the exponent of a bare power of ten already read
            continue
        if m.group("dotted"):
            out.append(Num(m.group(), s, m.end(), 0.0, 1.0, 0.0, 0, False, False, "§"))
            continue
        before = t[max(0, s - 40):s]
        neg = False
        sm = re.search(r"(?:^|[^\w)\]%.])([-+])$", before) or re.fullmatch(r"([-+])", before)
        if sm:
            neg = sm.group(1) == "-"
            before = before[:-1]
        pm = None if sm else re.search(r"([A-Za-z][A-Za-z0-9.]*)[-_^]?$|([_^(])$", before)
        prefix = ""
        if pm:
            prefix = (pm.group(1) or "").lower() if pm.group(1) else ("^" if pm.group(2) in "_^" else "")
        mant = m.group("mant").replace(",", "")
        value = float(mant)
        dec = len(mant.split(".")[1]) if "." in mant else 0
        step = 10.0 ** -dec
        sig = len(mant.replace(".", "").lstrip("0")) or 1
        exp = m.group("exp") or m.group("eexp")
        if exp is None and mant == "10":
            pw = re.match(r"\s?\^\s?\(?([+-]?\d+)", t[m.end("mant"):])
            if pw:
                done = m.end("mant") + pw.end()
                out.append(Num(t[s:done], s, done, 10.0 ** max(-300, min(300, int(pw.group(1)))), 1.0, 0.0, 1, neg, False, prefix))
                continue
        if exp is not None:
            f = 10.0 ** max(-300, min(300, int(exp)))
            value, step = value * f, step * f
        suf = (m.group("suf") or m.group("word") or "").lower()
        out.append(Num(t[s:m.end()], s, m.end(), value, _SCALES.get(suf, 1.0), step, sig, neg,
                       bool(m.group("pct")), prefix))
    if words:
        for m in _WORD_RE.finditer(t):
            v = _TENS[m.group(1).lower()] + _WORDS.get((m.group(2) or "zero").lower(), 0) if m.group(1) else _WORDS[m.group(3).lower()]
            out.append(Num(m.group(), m.start(), m.end(), float(v), 1.0, 1.0, len(str(v)), False, False, ""))
    return out


def _same(claimed, step, sig, source, source_step):
    """Equal, or the claimed number is the source rounded to the precision the claim is written with."""
    if abs(claimed - source) <= 1e-12 * max(abs(claimed), abs(source)):          # the rounding of a product such as 0.07 × 100, and no more: 3e-10 is not 5e-10
        return True
    return sig >= 2 and source_step < step and abs(claimed - source) <= 0.5 * step * (1 + 1e-6)


def value_match(c, s, cue=""):
    """Does source number s support claimed number c, ignoring sign? cue: nearby text that may name a unit scale."""
    if c.prefix == "§" or s.prefix == "§":
        return c.prefix == s.prefix and c.text == s.text
    if (c.prefix or s.prefix) and c.prefix != s.prefix:
        return False
    if _same(c.value * c.scale, c.step * c.scale, c.sig, s.value * s.scale, s.step * s.scale):
        return True
    if c.scale != s.scale and _same(c.value, c.step, c.sig, s.value, s.step):
        if c.scale == 1.0:
            return True
        if s.scale == 1.0 and _SCALE_CUE[c.scale].search(cue):
            return True
    if c.percent and not s.percent and s.value <= 1.0:
        return _same(c.value, c.step, c.sig, s.value * 100, s.step * 100)
    if s.percent and not c.percent and c.value <= 1.0:
        return _same(c.value, c.step, c.sig, s.value / 100, s.step / 100)
    return False


class Pool:
    """Source numbers indexed by magnitude, so a claim is compared with the few that could support it."""

    def __init__(self, nums=()):
        self.items = []
        self._keys = None
        self.dotted = set()
        self.add(nums)

    def add(self, nums):
        for n in nums:
            if n.prefix == "§":
                self.dotted.add(n.text)
                continue
            self.items.append((n.value * n.scale, n))
            if n.scale != 1.0:
                self.items.append((n.value, n))
        self._keys = None

    def find(self, c, cue="", ignore_prefix=False):
        """A source number that supports c (sign ignored), or None."""
        if c.prefix == "§":
            return c if c.text in self.dotted else None
        if self._keys is None:
            self.items.sort(key=lambda kv: kv[0])
            self._keys = [k for k, _ in self.items]
        if ignore_prefix and c.prefix:
            c = Num(c.text, c.start, c.end, c.value, c.scale, c.step, c.sig, c.negative, c.percent, "")
        best = None
        for center, width in ((c.value * c.scale, c.step * c.scale), (c.value, c.step),
                              (c.value / 100, c.step / 100), (c.value * 100, c.step * 100)):
            pad = 0.51 * width + 1e-9 * max(1.0, abs(center))
            i = bisect.bisect_left(self._keys, center - pad)
            while i < len(self._keys) and self._keys[i] <= center + pad:
                s = self.items[i][1]
                if ignore_prefix and s.prefix:
                    s = Num(s.text, s.start, s.end, s.value, s.scale, s.step, s.sig, s.negative, s.percent, "")
                if value_match(c, s, cue):
                    if s.negative == c.negative:
                        return s
                    best = best or s
                i += 1
        return best
