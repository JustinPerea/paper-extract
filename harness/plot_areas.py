#!/usr/bin/env python3
"""The plot areas of a vector chart and the data drawn in them (used by chart_points.py).

One rule stands behind everything here: a value is given only when the drawing explains it. In this order:

  1. every plot area: a clip rectangle, a drawn frame, or an axis line on the left that meets one at the bottom, with tick labels printed at its edge;
  2. its scale: the labels must stand at tick marks or grid lines, and all of them must fit one straight or logarithmic scale to half a point. A factor printed
     at the end of the axis (1e6, ×10^3) is applied. What stays doubtful is a note on every value of the panel;
  3. every drawn object of the area is one of: frame, grid, tick, legend, error bar, bar, mark, line, band. What is none of them is counted under
     "not_measured", so that nothing disappears without a word;
  4. a series gets a name only when exactly one entry of a legend has its look: colour, dashes, width and mark.

panels(page, words) returns them in reading order. random_charts.py measures this against charts whose data is known."""
import collections
import copy
import math
import re
import unicodedata
import numpy as np
import pymupdf

SMALL = 45                  # a mark is at most this wide, in points
ON = 0.35                   # two places that are meant to be the same differ by less, in points


# ---------- what is drawn ----------
class Shape:
    """One drawing with its colour, its pieces (lists of points) and the clip rectangles it is drawn in. home: the plot area it is cut to, set by find_areas."""
    __slots__ = ("kind", "ink", "fill", "width", "dash", "subs", "curved", "closed", "rects", "box", "clips", "home", "n", "alpha", "round", "flat", "parts", "away", "forms", "hatch")

    def __init__(self, d, clips, n):
        self.n, self.clips, self.home, self.kind = n, clips, None, d["type"]
        self.ink = _colour(d.get("color")) if "s" in d["type"] else None
        self.fill = _colour(d.get("fill")) if "f" in d["type"] else None
        self.width, self.dash = round(d.get("width") or 0, 2), d.get("dashes")
        self.alpha = tuple(round(v, 2) if v is not None else 1.0 for v in (d.get("stroke_opacity") if self.ink else None, d.get("fill_opacity") if self.fill else None))
        self.subs, self.curved, self.closed, self.rects = [], [], [], []
        self.flat, self.parts, self.away, self.forms, self.hatch = False, 1, False, [], None
        self.round = all(it[0] == "c" for it in d["items"])
        for it in d["items"]:
            if it[0] in ("re", "qu"):
                q = it[1].quad if it[0] == "re" else it[1]
                pts = [(p.x, p.y) for p in (q.ul, q.ur, q.lr, q.ll)]
                self._add(pts, False, True)
                self.subs.append(None)
                continue
            pts = [(p.x, p.y) for p in (it[1], it[-1])]
            if self.subs and self.subs[-1] and math.dist(self.subs[-1][-1], pts[0]) < 0.011:
                self.subs[-1].append(pts[1])
                self.curved[-1] = self.curved[-1] or it[0] == "c"
            else:
                self._add(pts, it[0] == "c", False)
        keep = [k for k, s in enumerate(self.subs) if s]
        index = [k - sum(1 for s in self.subs[:k] if s is None) for k in keep]
        self.subs = [self.subs[k] for k in keep]
        self.curved, self.closed = [self.curved[k] for k in index], [self.closed[k] for k in index]
        for k, s in enumerate(self.subs):
            shut = len(s) > 2 and math.dist(s[0], s[-1]) < 0.02
            self.closed[k] = self.closed[k] or shut or self.kind != "s" or bool(d.get("closePath"))
            if shut:
                s.pop()
            if self.closed[k] and not self.curved[k] and (r := _rect(s)):
                self.rects.append(r)
        if self.kind != "s" and self.ink is not None and self.subs and all(len(s) == 2 for s in self.subs) and not any(self.curved):          # gnuplot's circle is two arcs
            self.kind, self.fill, self.closed = "s", None, [False] * len(self.subs)             # a cross "filled" between its strokes
        xs, ys = [p[0] for s in self.subs for p in s], [p[1] for s in self.subs for p in s]
        self.box = (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)
        if self.kind != "s" and not self.round and (self.box[2] - self.box[0] < 0.02 or self.box[3] - self.box[1] < 0.02) and self.ink is not None:
            # a tick mark drawn as a shape without an area; a rectangle without one, such as an empty bar, is nothing
            self.kind, self.fill, self.flat = "s", None, True
            if self.rects or any(len(s) > 3 for s in self.subs):
                self.subs, self.curved, self.closed, self.rects = [], [], [], []
            self.closed = [False] * len(self.subs)

    def _add(self, pts, curved, closed):
        self.subs.append(pts)
        self.curved.append(curved)
        self.closed.append(closed)

    # what a filling looks like beside its colour: its opacity, and the strokes of its hatching
    paint = property(lambda self: (self.alpha[1], self.hatch) if self.hatch else self.alpha[1])
    w = property(lambda self: self.box[2] - self.box[0])
    h = property(lambda self: self.box[3] - self.box[1])
    x = property(lambda self: (self.box[0] + self.box[2]) / 2)
    y = property(lambda self: (self.box[1] + self.box[3]) / 2)


def _colour(c):
    if c is None:
        return None
    c = tuple(c) * 3 if len(c) == 1 else tuple(c)
    return tuple(round(v, 3) for v in c)


def _rect(s):
    """The rectangle a closed piece draws, or None."""
    pts = [p for k, p in enumerate(s) if math.dist(p, s[k - 1]) > 0.02] or s
    if len(pts) != 4:
        return None
    x0, x1, y0, y1 = min(p[0] for p in pts), max(p[0] for p in pts), min(p[1] for p in pts), max(p[1] for p in pts)
    if all(min(abs(p[0] - x0), abs(p[0] - x1)) < 0.05 and min(abs(p[1] - y0), abs(p[1] - y1)) < 0.05 for p in pts) and len({(abs(p[0] - x0) < 0.05, abs(p[1] - y0) < 0.05) for p in pts}) == 4:
        return x0, y0, x1, y1
    return None


def shapes(page):
    """The visible drawings of a page in drawing order. A clip rectangle belongs to every drawing inside its level."""
    out, clips = [], []
    whole = page.rect.get_area()
    for d in page.get_drawings(extended=True):
        lvl = d.get("level", 0)
        while clips and clips[-1][0] >= lvl:
            clips.pop()
        if d["type"] == "clip":
            r = pymupdf.Rect(d["scissor"]) if d.get("scissor") else None
            if r is not None and not r.is_empty:
                clips.append((lvl, r))
            continue
        if d["type"] == "group" or not d.get("items"):
            continue
        if d["type"] != "s" and (d.get("fill_opacity") == 0 and (d["type"] == "f" or d.get("stroke_opacity") == 0)):
            continue
        s = Shape(d, [tuple(c) for _, c in clips if c.get_area() < 0.95 * whole], len(out))
        s.forms = list(s.clips)
        if s.w <= SMALL and s.h <= SMALL:               # the box of a mark that is stored once and drawn many times
            s.clips = [c for c in s.clips if not (c[2] - c[0] <= SMALL and c[3] - c[1] <= SMALL and _inside(s.box, c, 0.5))]
            s.clips = [c for c in s.clips if c[2] - c[0] > s.w + 12 or c[3] - c[1] > s.h + 12 or c[2] - c[0] > SMALL + 12]
        if s.subs:
            out.append(s)
    pattern = tiled(page)
    out = _untiled(_untiled(out, pattern), pattern)          # Ghostscript cuts the form of a bar into the cells of the pattern
    holds = collections.Counter(c for s in out for c in s.forms)
    for s in out:                                            # a rectangle painted through a form of its own is as large as what can be seen of it
        for c in s.forms if s.fill is not None and len(s.rects) == len(s.subs) == 1 else ():
            r = s.rects[0]
            if abs(r[2] - r[0] - r[3] + r[1]) < 0.1 and r[2] - r[0] <= SMALL:
                break                                        # a square is a mark: its middle is the value, also where the edge of the plot cuts it
            for k in (0, 1):
                j = 1 - k
                own = abs(c[k] - r[k]) < 0.5 and abs(c[k + 2] - r[k + 2]) < 0.5 or holds[c] <= 3 and c[k] <= r[k] + 0.1 and c[k + 2] >= r[k + 2] - 0.1 and c[k + 2] - c[k] < 3 * (r[k + 2] - r[k])
                if own and (c[j] > r[j] + 0.3 or c[j + 2] < r[j + 2] - 0.3) and min(c[j + 2], r[j + 2]) - max(c[j], r[j]) > 0.05:
                    r = (max(r[0], c[0]), max(r[1], c[1]), min(r[2], c[2]), min(r[3], c[3]))
                    s.subs, s.rects, s.box = [[(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]], [r], r
    return [s for s in out if s.box[2] >= -2 and s.box[3] >= -2 and s.box[0] <= page.rect.width + 2 and s.box[1] <= page.rect.height + 2]


def tiled(page):
    """Whether the file fills shapes with a pattern."""
    doc = page.parent

    def pattern(x):
        try:
            return "/PatternType 1" in doc.xref_object(x, compressed=True)
        except RuntimeError:                         # a hole in the table of objects: such files open and print
            return False
    return any(pattern(x) for x in range(1, min(doc.xref_length(), 4000)))


def _untiled(ss, pattern):
    """A shape filled with a pattern (a hatched bar) comes as a clip in its form and the tiles of the pattern in it. In their place: the shape, with the colour
    of the ground of the tile."""
    out, k = [], 0
    used = collections.Counter(c for s in ss for c in s.clips)
    while k < len(ss):
        s, c = ss[k], ss[k].clips[-1] if ss[k].clips else None
        run = [s]
        while c and len(run) < 60 and k + len(run) < len(ss) and c in ss[k + len(run)].clips:
            run.append(ss[k + len(run)])
        area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
        parts = [o for o in run if len(o.rects) == 1 and o.fill is not None and o.fill == s.fill] if c and len(run) >= 2 and len(s.rects) == 1 else []
        whole = len(parts) >= 2 and all(area(o.rects[0]) < 0.99 * area(c) and _inside(o.box, c, 0.1) for o in parts) and abs(sum(area(o.rects[0]) for o in parts) / area(c) - 1) < 0.02
        over = lambda o: sum((o.box[0] < c[0] - 1, o.box[1] < c[1] - 1, o.box[2] > c[2] + 1, o.box[3] > c[3] + 1))
        # one tile of a pattern in a corner of the form: the others were not given
        corner = pattern and c and len(s.rects) == 1 and s.fill is not None and not white(s.fill) and used[c] <= 6 and max(abs(p - q) for p, q in zip(s.box, c)) > 1.05 and _inside(s.box, c, 0.1) \
            and min(abs(s.box[0] - c[0]), abs(s.box[2] - c[2])) < 0.1 and min(abs(s.box[1] - c[1]), abs(s.box[3] - c[3])) < 0.1
        # the clip of a hatched form holds its tiles and nothing else: that of a plot holds more, and a mark out of sight looks like a tile
        own = pattern and c and used[c] == len(run) and all(c == o.clips[-1] for o in run)
        if own:
            meet = lambda o: max(0, min(o.box[2], c[2]) - max(o.box[0], c[0])) * max(0, min(o.box[3], c[3]) - max(o.box[1], c[1]))
            tiles = [o for o in run if len(o.rects) == 1 and o.fill == s.fill and abs(o.w - s.w) < 0.05 and abs(o.h - s.h) < 0.05]
            # all tiles that cover the form, or one that stands for all, at the origin of the page
            own = sum(map(meet, tiles)) > 0.98 * area(c) or len(tiles) == 1 and (not any(map(meet, run)) or abs(s.box[0]) < 0.1 and abs(s.box[3]) < 0.1)
        if whole or corner or own and len(s.rects) == 1 and s.fill is not None and len(run) >= 2 and (over(s) >= 2 or not (s.box[0] < c[2] and s.box[2] > c[0] and s.box[1] < c[3] and s.box[3] > c[1])) \
                and abs(s.w - s.h) < 0.02 * s.w:
            corners = [(c[0], c[1]), (c[2], c[1]), (c[2], c[3]), (c[0], c[3])]
            lines = {(len(o.subs), tuple(sorted({round(math.degrees(math.atan2(q[-1][1] - q[0][1], q[-1][0] - q[0][0]))) % 180 for q in o.subs})), o.ink, o.width, len(o.subs[0]))
                     for o in run if o.kind == "s" and o.subs}
            s.hatch = tuple(sorted(lines, key=str)) or s.hatch
            s.subs, s.curved, s.closed, s.rects, s.box, s.clips = [corners], [False], [True], [tuple(c)], tuple(c), s.clips[:-1]
            k += len(run) - 1
        out.append(s)
        k += 1
    return out


# the codes of the old Computer Modern fonts, which some programs embed without saying what they mean
CM_GREEK = dict(zip("¡¢£¤¥¦§¨©ª\u00ad®¯°±²³´µ¶·¸¹º»¼½¾¿ÀÁÂÃÄ", "ΓΔΘΛΞΠΣΥΦΨΩαβγδϵζηθικλμνξπρστυφχψω"))
LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl"}


def drawn_dashes(ss):
    """{rounded middle: [(x0, x1, y, colour)]} of the short thin level bars on a page: older versions of matplotlib draw the minus of 10^−3 as one."""
    out = collections.defaultdict(list)
    for s in ss:
        if 1.5 <= s.w <= 14 and s.h < 1.6 and (s.fill or s.ink) and s.w > 3 * s.h:
            out[round(s.y)].append((s.box[0], s.box[2], s.y, s.fill or s.ink))
    return out


KERNED = re.compile(r"[AR][TVWYvwyCGOQU]|D[AVWY]|[FP][Aaeo]|[TVWY][AOacdegimnopqrsuvwyz]|L[TVWYy]|[KXO][ACGOTVWXYaeouwy]|[vwyrk][aceo]|[a-z][vwyT]|[BS][AVWYw]|[a-z][VWY]")


def text_runs(page, ss=()):
    """The pieces of text as they were written, one after the other: [(x0, y0, x1, y1, text, number, upward, marked, open)]. The words of the text layer are
    sorted by place, so labels that touch or lie over each other come out mixed; what one drawing program wrote in one go does not. upward: 0 for level text,
    1 for text that runs up (or down) the page, 2 for slanted text. "marked" has raised characters as 10^{-3}. An "open" piece may be only a part of its text:
    the rest was written on its own, or a character in it has no readable form. A minus drawn as a bar is read as one."""
    out, dashes = [], drawn_dashes(ss)

    def minus(b, size):
        """A drawn bar in the colour of the text that ends just before a digit, at the height of a minus."""
        lo, hi = b[1] + 0.35 * (b[3] - b[1]), b[1] + 0.8 * (b[3] - b[1])
        return next((d for y in range(math.floor(lo), math.ceil(hi) + 1) for d in dashes.get(y, ()) if lo <= d[2] <= hi and -0.05 * size <= b[0] - d[1] <= 0.22 * size
                     and 0.3 * size <= d[1] - d[0] <= 1.0 * size and (ink is None or max(abs(q - r) for q, r in zip(ink, d[3])) < 0.02)), None)
    p = None
    for sp in page.get_texttrace():
        if sp.get("type") == 3:
            continue
        dx, dy = sp["dir"]
        ink = tuple(sp["color"] or ())
        ink = ink * 3 if len(ink) == 1 else ink if len(ink) == 3 else None
        old = re.match(r"(?:[A-Z]{6}\+)?Cm(mi|sy|ex|r|bx|b|ti|ss|tt|mib)", sp["font"])             # in this spelling, as matplotlib writes them
        up, size, seq = 0 if abs(dx) > 0.99 else 1 if abs(dy) > 0.99 else 2, sp["size"], sp["seqno"]
        for ch in sp["chars"]:
            c, base, b = LIGATURES.get(chr(ch[0]), chr(ch[0])), ch[2], ch[3]
            wrong = False
            if old and len(c) == 1 and "\u00a0" < c <= "\u00ff":
                sign = old.group(1) in ("sy", "ex")
                c, wrong = ("−", False) if sign and c == "\u00a1" else ("·", False) if sign and c == "¢" else ("×", False) if sign and c == "£" else (c, True) if sign else (CM_GREEK.get(c, c), c not in CM_GREEK)
            elif old and old.group(1) in ("mi", "sy", "ex") and c.isascii():                     # the place in the font, not the character
                c, wrong = ({"=": "/", ":": ".", ";": ","}.get(c, c), False) if old.group(1) == "mi" else (c, True)
            c = "−" if c == "\u00a1" else c                       # the minus of Computer Modern, stored without its meaning
            c = "●" if re.search(r"dingbat|wingding|webding|marvosym", sp["font"], re.I) else c         # a letter of such a font is a sign
            if not c.strip():
                if p is not None and not p["text"].endswith(" "):
                    p["text"] += " "
                    p["marks"].append((" ", p["marks"][-1][1]))
                continue
            if p is not None and seq == p["seq"] and up == p["up"] and math.dist(base, p["at"]) < 0.02:      # the second letter of a ligature
                p["text"] += c
                p["marks"].append((c, p["marks"][-1][1]))
                p["last"] = tuple(b) if b[2] - b[0] > p["last"][2] - p["last"][0] else p["last"]
                continue
            strange = wrong or c == "\ufffd" or "\ue000" <= c <= "\uf8ff" or ord(c[0]) < 32
            # where the character stands on the line of the piece before it: along the writing direction, and above its base line
            if p is not None and p["up"] == up and up < 2:
                sign = (dx > 0) - (dx < 0) if not up else (dy > 0) - (dy < 0)
                along = ((b[0] - p["last"][2]) if sign > 0 else (p["last"][0] - b[2])) if not up else ((p["last"][1] - b[3]) if sign < 0 else (b[1] - p["last"][3]))
                high = (p["base"][1] - base[1]) * (1 if sign > 0 else -1) if not up else (p["base"][0] - base[0]) * (1 if sign < 0 else -1)
                bar = minus(b, size) if dashes and not up and c.isdigit() and along > 0.3 * size else None
                if bar and bar[0] > p["last"][2] - 0.1 * size:
                    c, b, along = "−" + c, (bar[0], *b[1:]), bar[0] - p["last"][2]
                whole = p["size"]
                script = size < 0.95 * whole and abs(high) > 0.08 * size and abs(high) < 0.8 * whole
                level = abs(high) <= 0.08 * whole
                near = -0.35 * whole < along < 0.9 * whole
                pair = p["text"][-1:] + c
                kerned = abs(high) < 0.005 * size and seq == p["seq"] + 1 and abs(size - whole) < 0.001 and sp["font"] == p["font"] and ink == p["ink"] and pair.isalpha() and (
                    abs(along) < 0.03 * size or -0.16 * size < along < 0 and KERNED.fullmatch(pair) is not None)          # some programs place a word anew after a kerned pair
                if near and (level and seq == p["seq"] or kerned or script and 0 <= seq - p["seq"] <= 3):              # a drawn minus can stand between a 10 and its exponent
                    raised = script and high > 0
                    if along > 0.17 * size and not p["text"].endswith(" "):
                        p["text"] += " "
                        p["marks"].append((" ", p["marks"][-1][1] and raised))
                    p["open"] = p["open"] or strange or along > 0.55 * size and not p["text"].endswith(" ") or along > 0.62 * whole
                    p["text"] += c
                    p["marks"].append((c, raised))
                    q = p["b"]
                    if script and not up:
                        p["b"] = (min(q[0], b[0]), q[1], max(q[2], b[2]), q[3])
                    elif script:
                        p["b"] = (q[0], min(q[1], b[1]), q[2], max(q[3], b[3]))
                    else:
                        p["b"] = (min(q[0], b[0]), min(q[1], b[1]), max(q[2], b[2]), max(q[3], b[3]))
                    p["last"], p["seq"], p["at"] = b, seq, base
                    continue
                # the text goes on in another piece
                goes_on = level and abs(size - whole) < 0.02 and (-0.15 * size < along < 0.45 * size and seq != p["seq"] and not NUMBER.fullmatch(p["text"].strip()) and c not in "0123456789<>≤≥"
                                                                  or seq == p["seq"] and 0.9 * whole <= along < 1.6 * whole)
                p["open"] = p["open"] or goes_on
                strange = strange or goes_on
            elif not up and dashes and c.isdigit() and (bar := minus(b, size)):
                c, b = "−" + c, (bar[0], *b[1:])
            if not up and p is not None and c.isdigit() and dashes and (bar := minus(b, size)):
                c, b = "−" + c, (bar[0], *b[1:])
            high = (base[0] - p["base"][0]) * dy - (base[1] - p["base"][1]) * dx if up == 2 and p is not None and p["up"] == 2 else 0      # above the writing line
            script = size < 0.95 * p["size"] and 0.08 * size < abs(high) < 0.8 * p["size"] if p is not None else False
            if up == 2 and p is not None and p["up"] == 2 and (seq == p["seq"] or script and 0 <= seq - p["seq"] <= 3) and math.dist(base, p["at"]) < 2.2 * p["size"]:
                q = p["b"]
                gap = math.dist(base, p["at"])
                p["text"] += (" " if gap > 1.25 * size and not p["text"].endswith(" ") else "") + c
                p["marks"].append((c, script and high > 0))
                p["seq"] = seq
                p["b"], p["at"] = (min(q[0], b[0]), min(q[1], b[1]), max(q[2], b[2]), max(q[3], b[3])), base
                p["open"] = p["open"] or strange
                continue
            p = {"text": c, "marks": [(c, False)], "b": b, "last": b, "size": size, "up": up, "base": base, "at": base, "seq": seq, "open": strange, "font": sp["font"], "ink": ink}
            out.append(p)
    # a character can be drawn as a shape, such as a bracket that its font lacks: it touches the text on the same line
    glyphs = [s.box for s in ss if s.kind == "f" and len(s.subs) == 1 and s.w < 10 and 4 < s.h < 30 and s.h > 1.5 * s.w]
    lying = [s.box for s in ss if s.kind == "f" and len(s.subs) == 1 and s.h < 10 and 4 < s.w < 30 and s.w > 1.5 * s.h]
    for p in out if len(glyphs) + len(lying) < 3000 else ():
        x0, y0, x1, y1 = p["b"]
        if p["up"] == 1 and any(0.5 * p["size"] < g[2] - g[0] < 1.6 * p["size"] and g[0] > x0 - 0.3 * p["size"] and g[2] < x1 + 0.3 * p["size"] and
                                (-0.1 * p["size"] < y0 - g[3] < 0.12 * p["size"] or -0.1 * p["size"] < g[1] - y1 < 0.12 * p["size"] or y0 < g[1] and g[3] < y1) for g in lying):
            p["open"] = True
        if not p["up"] and any(0.5 * p["size"] < g[3] - g[1] < 1.6 * p["size"] and g[1] > y0 - 0.3 * p["size"] and g[3] < y1 + 0.3 * p["size"] and
                               (-0.1 * p["size"] < x0 - g[2] < 0.12 * p["size"] or -0.1 * p["size"] < g[0] - x1 < 0.12 * p["size"] or x0 < g[0] and g[2] < x1) for g in glyphs):
            p["open"] = True
    # an accent that is written on its own belongs to the letter under it
    accents = [p["b"] for p in out if len(p["text"].strip()) == 1 and unicodedata.category(p["text"].strip()) in ("Mn", "Sk", "Lm")]
    for p in out if accents else ():
        r, x0, y0, x1, y1 = 0.5 * p["size"], *p["b"]
        if len(p["text"].strip()) > 1 or unicodedata.category(p["text"].strip()) not in ("Mn", "Sk", "Lm"):
            p["open"] = p["open"] or any(x0 - 0.3 * r <= (a[0] + a[2]) / 2 <= x1 + 0.3 * r and y0 - r <= (a[1] + a[3]) / 2 <= y1 + r for a in accents)
    runs = []
    for k, p in enumerate(out):
        marked, raised = "", False
        for text, high in p["marks"]:
            marked += ("^{" if high and not raised else "}" if raised and not high else "") + text
            raised = high
        text = " ".join(p["text"].split())
        # a text that begins or ends with an operator, or with a bracket too few, has lost a part
        cut = bool(re.search(r"\^\{[^}]* [^}]*\}", " ".join((marked + "}" * raised).replace(" }", "} ").split()))) or bool(re.match(r"[/=·×^_,;)\]⟩]", text) or re.search(r"[/=·×^_,;(\[⟨]$", text)) or any(text.count(x) != text.count(y) for x, y in ("()", "[]", "⟨⟩"))
        runs.append((*p["b"], text, k, p["up"], " ".join((marked + "}" * raised).replace(" }", "} ").split()), p["open"] or cut and len(text) > 1, p["font"]))
    return runs


NUMBER = re.compile(r"[<>≤≥~]?\s?[-−–+]?\s?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?\s?[%kKM]?")
POWER = re.compile(r"([-−–+]?)\s?(?:(\d+(?:\.\d+)?)\s?[×x·⋅*]\s?)?(10|2|e)\^\{\s?([-−–+]?)\s?(\d+)\}")


def products(runs):
    """The runs with 4, × and 10^{0} that were written one by one as one text: a factor before a power of ten."""
    out, gone = [], set()
    signs = [w for w in runs if w[7] in ("×", "·") and not w[6]]
    for w in runs if signs else ():
        if w[6] or not re.fullmatch(r"10\^\{[^}]*\}", w[7]):
            continue
        h = w[3] - w[1]
        left = lambda a, b: -0.1 * h <= b[0] - a[2] < 0.45 * h and abs(a[3] - b[3]) < 0.1 * h
        for s in signs:
            m = next((m for m in runs if left(s, w) and left(m, s) and not m[6] and re.fullmatch(r"[-−–+]?\d(?:[.,]\d+)?", m[7])), None)
            if m:
                out.append((m[0], min(m[1], w[1]), w[2], max(m[3], w[3]), f"{m[4]} {s[4]} {w[4]}", *w[5:7], f"{m[7]} {s[7]} {w[7]}", *w[8:]))
                gone |= {id(m), id(s), id(w)}
                break
    return [w for w in runs if id(w) not in gone] + out


def once(runs):
    """The pieces of text without those that are written a second time at the same place."""
    seen, out = set(), []
    for w in runs:
        key = (w[4], round(w[0]), round(w[1]))
        if key not in seen:
            seen.add(key)
            out.append(w)
    return out


def labels_of(runs):
    """[(value, run)] of the pieces of text that are a number on their own; the value is a PowerLabel when it is printed as a power."""
    from chart_points import PowerLabel, parse_num
    out = []

    def part(w):
        """Whether a text of another size, or on another line, touches this one: then the number is a piece of something, such as the exponent of a 10."""
        h = w[3] - w[1]
        return any(o is not w and not o[6] and -0.2 * h <= max(o[0] - w[2], w[0] - o[2]) < 0.25 * h and min(o[3], w[3]) - max(o[1], w[1]) > 0.2 * min(h, o[3] - o[1])
                   and abs(o[3] - w[3]) > 0.12 * h
                   and not (abs(o[3] - o[1] - h) < 0.03 * h and (w[1] - o[1]) * (1 if w[0] > o[0] else -1) > 0.25 * h and re.fullmatch(r"[-−–+]?[\d.,]+", o[7]))
                   for o in runs)                    # the first numbers of two axes that meet: the right one stands lower, where an exponent stands higher
    # 0,250 cannot be thousands: then the commas of this page are decimal points
    comma = any(re.fullmatch(r"[-−–+]?(?:0,\d+|\d+,(?:\d{1,2}|\d{4,}))", w[7]) for w in runs)
    for w in runs:
        text = w[7]
        if comma and re.fullmatch(r"[-−–+]?\d+,\d+", text):
            out.append((float(re.sub("[−–]", "-", text).replace(",", ".")), w))
            continue
        if not w[6] and re.fullmatch(r"[-−–+]?\d{1,3}", text) and part(w):
            continue
        if m := POWER.fullmatch(text):
            v = (float(m.group(2)) if m.group(2) else 1.0) * (math.e if m.group(3) == "e" else float(m.group(3))) ** min(300, int(m.group(5)) * (-1 if m.group(4) in ("-", "−", "–") and m.group(4) else 1))
            out.append((PowerLabel(-v if m.group(1) and m.group(1) in "-−–" else v), w))
        elif E_LABEL.fullmatch(text):
            out.append((float(text.replace("−", "-")), w))
        elif (v := parse_num(text.replace("–", "-").replace(" ", ""))) is not None:
            out.append((v, w))
    return out


def white(c):
    return c is not None and min(c) > 0.97


def segments(ss):
    """The level and the upright straight strokes: [(y, x0, x1, shape)], [(x, y0, y1, shape)]."""
    H, V = [], []
    for s in ss:
        for pts, closed, curved in zip(s.subs, s.closed, s.curved):
            if curved or s.ink is None or len(pts) > 8:
                continue
            for a, b in zip(pts, pts[1:] + pts[:1] if closed else pts[1:]):
                if abs(a[1] - b[1]) < 0.02 and abs(a[0] - b[0]) > 0.5:
                    H.append((a[1], min(a[0], b[0]), max(a[0], b[0]), s))
                elif abs(a[0] - b[0]) < 0.02 and abs(a[1] - b[1]) > 0.5:
                    V.append((a[0], min(a[1], b[1]), max(a[1], b[1]), s))
        if s.kind == "f":                        # a stroke stored as a thin rectangle
            for x0, y0, x1, y1 in s.rects:
                if y1 - y0 < 1.3 < x1 - x0 and not white(s.fill):
                    H.append(((y0 + y1) / 2, x0, x1, s))
                elif x1 - x0 < 1.3 < y1 - y0 and not white(s.fill):
                    V.append(((x0 + x1) / 2, y0, y1, s))
    return H, V


# ---------- plot areas ----------
def _same(a, b, tol=2.0):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def _inside(a, b, tol=2.0):
    """Whether rectangle a lies in b."""
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def plot_boxes(ss, H, V, page):
    """Rectangles that can be a plot area: [(x0, y0, x1, y1)], the most trustworthy form of each first."""
    big = lambda r: r[2] - r[0] >= 12 and r[3] - r[1] >= 12 and (r[2] - r[0]) * (r[3] - r[1]) < 0.93 * page.rect.get_area() and r[0] > 0.5
    holds = collections.Counter(c for s in ss for c in s.clips)
    clip = [c for s in ss for k, c in enumerate(s.clips) if big(c) and (k == 0 or holds[c] > 1)]
    pale = lambda s: s.fill is None or min(s.fill) > 0.8                    # a coloured rectangle is a bar
    drawn = [(r, s) for s in ss for r in s.rects if big(r) and pale(s) and (not s.clips or s.ink is not None)]
    # large open squares are marks: many of one size and look, and small
    form = lambda r, s: (round(r[2] - r[0], 1), round(r[3] - r[1], 1), s.ink, s.width)
    many = collections.Counter(form(r, s) for r, s in drawn)
    drawn = [r for r, s in drawn if many[form(r, s)] < 4 or r[2] - r[0] > SMALL or r[3] - r[1] > SMALL]
    corner = []
    LH, LV = sorted({(round(y, 1), round(a, 1), round(b, 1)) for y, a, b, _ in H if b - a >= 20}), sorted({(round(x, 1), round(a, 1), round(b, 1)) for x, a, b, _ in V if b - a >= 15})
    for x, y0, y1 in LV[:400]:
        for y, x0, x1 in LH[:400]:
            if abs(x - x0) <= 2 and abs(y - y1) <= 2:
                corner.append((x, y0, x1, y))
    # bars on an axis without a base line: the area reaches as far as the bars that stand on the end of the axis
    bars = [r for s in ss if s.fill is not None and not pale(s) for r in s.rects if r[3] - r[1] > 1]
    axes = [(x, y0, y1) for x, y0, y1 in LV[:400] if bars and sum(1 for y, a, c, s in H if not s.rects and 1 < c - a <= 16 and (abs(a - x) < 0.5 or abs(c - x) < 0.5) and y0 - 0.5 <= y <= y1 + 0.5) >= 2]
    for x, y0, y1 in axes:
        stop = min((v for v, a, c in axes if v > x + 25 and a < y1 and c > y0), default=1e9)
        on = [r for r in bars if x < r[0] and r[2] < stop and abs(r[3] - y1) < 0.6]
        if len(on) >= 2:
            corner.append((x, min(y0, *(r[1] for r in on)), max(r[2] for r in on) + 2, y1))
    out = []
    for r in [*clip, *drawn, *corner]:
        if big(r) and not any(_same(r, o, 1.5) for o in out):
            out.append(tuple(r))
    # an axis drawn from its first to its last tick makes a corner inside the real area
    n = len(clip) + len(drawn)
    sure = {tuple(r) for r in [*clip, *drawn][:n]}
    size = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    out = [r for r in out if r in sure or not any(o in sure and abs(r[0] - o[0]) <= 4 and abs(r[3] - o[3]) <= 2 and abs(r[1] - o[1]) <= 4 for o in out)]
    return [r for r in out if r in sure or not any(size(o) > size(r) and _inside(r, o) and abs(r[0] - o[0]) <= 2 and abs(r[3] - o[3]) <= 2 for o in out)]


E_LABEL = re.compile(r"[-−+]?\d(?:\.\d+)?e[-−+]?\d+")


def _real(group):
    """The labels of one row or column; 1e+05 is a label only next to others of its kind, alone it is the factor of the axis."""
    e = [E_LABEL.fullmatch(w[4]) is not None for _, w in group]
    if sum(e) == 1 and len(group) >= 3:              # 1, 100, 10000, 1e+06: the next number of the row
        far = lambda q: (q[1][1] + q[1][3]) if max(abs(o[1][1] - group[0][1][1]) for o in group) > 6 else (q[1][0] + q[1][2])
        row = [v for v, _ in sorted(group, key=far)]
        k = next(i for i, q in enumerate(sorted(group, key=far)) if E_LABEL.fullmatch(q[1][4]))
        row = row[::-1] if k == 0 else row
        if k in (0, len(row) - 1):
            a, b, last = row[-3:]
            if a and b and (abs(last - b - (b - a)) < 1e-3 * abs(last) or a * b > 0 and abs(last / b / (b / a) - 1) < 1e-3):
                return group
    return group if sum(e) != 1 else [q for q, k in zip(group, e) if not k]


def _column(nums, b, boxes, side):
    """The numbers printed at the left (or right) edge of plot area b, one per line: those nearest to the edge that share an edge of their own."""
    near = []
    for v, w in nums:
        cy, gap = (w[1] + w[3]) / 2, (b[0] - w[2] if side == "left" else w[0] - b[2])
        if -1 <= gap <= 32 and b[1] - 4 <= cy <= b[3] + 4:
            near.append((gap, v, w))
    if not near:
        return []
    edge = lambda w: w[2] if side == "left" else w[0]
    groups = []
    for g, v, w in sorted(near, key=lambda t: t[0]):
        for q in groups:
            if abs(edge(q[0][1]) - edge(w)) <= 2.6:
                q.append((v, w))
                break
        else:
            groups.append([(v, w)])
    groups = [q for q in map(_real, groups) if len(q) >= 2]
    if not groups:
        return []
    got = groups[0]
    # another plot area between the labels and this edge: they are its labels
    lo, hi = min(edge(w) for _, w in got), max(edge(w) for _, w in got)
    for o in boxes:
        if o is not b and o[1] < b[3] - 3 and o[3] > b[1] + 3 and not _inside(o, b):
            for x in (o[0], o[2]):
                if side == "left" and hi - 0.5 < x < b[0] - 2 or side == "right" and b[2] + 2 < x < lo + 0.5:
                    return []
    return got


def _row(nums, b, boxes, side):
    """The numbers printed under (or over) plot area b on one line."""
    near = []
    for v, w in nums:
        cx, gap = (w[0] + w[2]) / 2, (w[1] - b[3] if side == "below" else b[1] - w[3])
        if (-2 if side == "below" else -6) <= gap <= 25 and (b[0] - 4 <= cx <= b[2] + 4 or w[6] == 2 and b[0] - 4 <= w[2] and w[0] <= b[2] + 4):
            near.append((gap, v, w))
    rows = []
    for g, v, w in sorted(near, key=lambda t: t[0]):
        for q in rows:
            if abs(q[0][1][3] - w[3]) <= 1.6 or w[6] == q[0][1][6] == 2 and abs(q[0][1][1] - w[1]) <= 1.6:           # slanted ones hang from one line
                q.append((v, w))
                break
        else:
            rows.append([(v, w)])
    rows = [q for q in map(_real, rows) if len(q) >= 2]
    if not rows:
        return []
    got = rows[0]
    y = min(w[1] for _, w in got) if side == "below" else max(w[3] for _, w in got)
    for o in boxes:
        if o is not b and o[0] < b[2] - 3 and o[2] > b[0] + 3 and not _inside(o, b):
            for e in (o[1], o[3]):
                if side == "below" and b[3] + 2 < e < y + 2 or side == "above" and y - 2 < e < b[1] - 2:
                    return []
    return got


# ---------- the scale ----------
def units(labels):
    """([(value, run)], doubt) of tick labels that end in k, K, m, M: thousands and millions, or kelvin, metres, minutes, molar. Two endings on one axis, or numbers
    without one beside them, show that they count."""
    if len(labels) > 1 and all(re.fullmatch(r"[-−–+]?\d{1,3}\.000|0", w[4]) for _, w in labels) and any(v for v, _ in labels):
        return labels, "the numbers end in .000, and in some languages the point separates thousands"
    end = [m[1] if (m := re.search(r"\d\s?([kKmM])$", w[4])) else "" for _, w in labels]
    kinds = {e for e, (v, _) in zip(end, labels) if v}
    if not any(end) or len(kinds) > 1 or kinds == {"k"} or kinds == {"K"} and "" in end or kinds == {"M"} and "" in end:
        return labels, None
    one = next(iter(kinds), "")
    if one == "m":                                   # hardly ever a million
        labels = [(type(v)(v / 1e6), w) for v, w in labels]
        return labels, "the numbers end in m, which can stand for a unit, a thousandth or a million: they are given as printed"
    return labels, f"the numbers end in {one}, which was read as {'thousand' if one == 'K' else 'million'} and can also be a unit"


def _match_ticks(centres, ticks, reach=6):
    """Each label's tick mark: all labels stand at the same distance from theirs, at most reach. (positions, offset) or None."""
    best = None
    for c in centres:
        for t in ticks:
            o = c - t
            if abs(o) > reach:
                continue
            pos = []
            for q in centres:
                n = min(ticks, key=lambda t: abs(t - q + o))
                pos.append(n if abs(n - q + o) <= 0.9 else None)
            hit = sum(p is not None for p in pos)
            even = max(abs(p - q + o) for p, q in zip(pos, centres) if p is not None) <= 0.3          # all labels at one distance
            key = (hit, even, -round(abs(o), 1), -sum(abs(p - q + o) for p, q in zip(pos, centres) if p is not None))
            if len({p for p in pos if p is not None}) == hit and (best is None or key > best[0]):
                best = (key, pos, o)
    if not best or best[0][0] < 2:
        return None
    pos, o = best[1], best[2]
    # another stroke (the cap of an error bar) can end nearer to a label than its tick: the other labels say where that is
    for k, p in enumerate(pos):
        near = [t for t in ticks if abs(t - centres[k] + o) <= 1.6]
        rest = [(c, q) for j, (c, q) in enumerate(zip(centres, pos)) if j != k and q is not None]
        if p is not None and len(near) > 1 and len(rest) >= 2:
            shift = float(np.median([c - q for c, q in rest]))
            pos[k] = min(near, key=lambda t: abs(t - centres[k] + shift))
    return pos, o


def _one_to_one(centres, ticks):
    """The tick marks of labels that do not stand on theirs (slanted ones, or numbers over their grid line): only when there is exactly one mark for each label
    and none between, because minor ticks fit just as well after a shift. (positions, offset) or None."""
    gaps = np.diff(sorted(centres))
    got = _match_ticks(centres, ticks, 0.45 * gaps.min()) if len(gaps) and gaps.min() > 4 else None
    if not got or None in got[0]:
        return None
    lo, hi = min(got[0]) - 0.5, max(got[0]) + 0.5
    return got if sum(lo <= t <= hi for t in ticks) == len(centres) else None


def scale(labels, ticks, along, extra_ticks=(), reach=1.5, texts=(), ends=()):
    """(fit, doubts) from tick labels [(value, centre, printed as a power)] and the places of tick marks; fit is None when they do not agree with each other.
    reach: how far the middle of a label can be from its mark. 0: the labels are slanted: one end of each stands at its mark, ends = [(left, right)]."""
    order = sorted(range(len(labels)), key=lambda k: labels[k][1])
    labels = sorted(labels, key=lambda l: l[1])
    printed = f"{'from left to right' if along == 'x' else 'from top to bottom'}: {', '.join(f'{l[0]:g}' for l in labels[:12])}{', …' * (len(labels) > 12)}"
    if len(labels) < 2 or len({l[0] for l in labels}) < len(labels):
        return None, [f"numbers of its {along} axis repeat ({printed})"] if len(labels) >= 2 else []
    doubts, got = [], None
    levels = ticks.major() if isinstance(ticks, Ticks) else [sorted(ticks)]
    if not reach:                                    # as many marks as labels: then no shift is possible
        spots = [[l[1] for l in labels], *([ends[k][j] for k in order] for j in (0, 1) if ends)]
        got = next((o for some in levels if len(some) == len(labels) for c in spots if (o := _one_to_one(c, some))), None)
        if not got:
            return None, [f"the numbers of its {along} axis are slanted, and which tick mark belongs to which is not certain"]
        levels = []
    for some in levels:
        now = _match_ticks([l[1] for l in labels], some, reach) if reach else None
        if (now is None or None in now[0]) and len(some) < len(ticks) and (one := _one_to_one([l[1] for l in labels], some)):
            now = one                                # the long marks fit one to one: the short ones between them would fit after any shift
        if now and (got is None or sum(p is not None for p in now[0]) > sum(p is not None for p in got[0])):
            got = now
        if got and None not in got[0]:
            break
    if got is None or None in got[0]:
        got = _one_to_one([l[1] for l in labels], sorted(ticks)) or next((o for some in (ticks.major() if isinstance(ticks, Ticks) else []) if (o := _one_to_one([l[1] for l in labels], some))), None) or got
    if reach and (got is None or None in got[0]) and len(labels) >= 3:
        # labels at uneven distances (gnuplot leaves a space before a positive number): each has one mark of its own, and the marks alone are an even scale
        c = [l[1] for l in labels]
        for some in levels:
            near = [min(some, key=lambda t: abs(t - q)) for q in c] if some else []
            if near and len(set(near)) == len(c) == sum(min(near) - 0.5 <= t <= max(near) + 0.5 for t in some) and max(abs(t - q) for t, q in zip(near, c)) <= 1.5:
                u = np.array([l[0] for l in labels], float)
                if any(np.abs(np.polyval(np.polyfit(w, near, 1), w) - near).max() <= 0.1 for w in ([u, np.log10(u)] if np.all(u > 0) else [u])):
                    got = (near, 0.0)
                    break
    if got and sum(p is not None for p in got[0]) == len(labels):
        pos, snapped = got[0], len(labels)
    elif got and sum(p is not None for p in got[0]) >= max(3, len(labels) - 1):         # one label without a mark
        keep = [k for k, p in enumerate(got[0]) if p is not None]
        labels, pos, snapped = [labels[k] for k in keep], [got[0][k] for k in keep], len(keep)
    else:
        pos, snapped = [l[1] for l in labels], 0
        doubts.append(f"no tick marks were found at the labels of the {along} axis, so its scale is fitted to the middle of the labels and can be off by a point or two")
    if snapped and all(min((abs(t - p) for t in {round(t, 2) for t in ticks} if abs(t - p) > 0.05), default=9) < 1.2 for p in pos):
        doubts.append(f"the tick marks of the {along} axis stand closer together than its numbers can tell, so the scale can be off by a point or two")
    v, p = np.array([l[0] for l in labels], float), np.array(pos, float)
    if not (np.all(np.diff(v) > 0) or np.all(np.diff(v) < 0)) or np.ptp(p) < 8:
        return None, [f"the numbers of its {along} axis contradict each other ({printed}): they neither rise nor fall all the way, so one of them can be misprinted, or two plots were taken for one"]
    limit = 0.3 if snapped else 1.0
    powers = sum(l[2] for l in labels)

    def fit(u):
        a, b = np.polyfit(u, p, 1)
        return float(np.abs(a * u + b - p).max())
    log_ok = bool(np.all(v > 0)) and fit(np.log10(v)) <= limit
    lin_ok = fit(v) <= limit
    if len(v) == 2:                           # two labels fit both: the other tick marks decide
        lin_ok, log_ok = _two_labels(v, p, powers, log_ok, extra_ticks or ticks, doubts, along)
    kilo = [t for t in texts if re.search(r"\d\s?[kKM]$", t)]
    if kilo and all(float(re.sub(r"[^\d.]", "", t) or 3) in {2.0 ** k for k in range(0, 14)} for t in texts):
        doubts.append(f"K or M on the {along} axis can stand for 1024 as well as for 1000")
    if lin_ok and len(v) >= 3 and np.all((v > 0) & (v < 1)) and fit(np.log(v / (1 - v))) <= limit:
        # 0.1, 0.5, 0.9 at even distances: a logit scale prints them so too. The marks between them say which it is
        inner = sorted(t for t in {round(t, 2) for t in [*ticks, *extra_ticks]} if p.min() + 1 < t < p.max() - 1 and min(abs(t - q) for q in p) > 1)
        steps = np.diff(sorted([*inner, *p]))
        middle, L = (np.sort(p)[1:] + np.sort(p)[:-1]) / 2, np.log(v / (1 - v))
        apart = np.abs(np.polyval(np.polyfit(p, v, 1), middle) - 1 / (1 + np.exp(-np.polyval(np.polyfit(p, L, 1), middle)))).max()          # near 0.5 both scales give the same numbers
        if apart > 0.005 * np.ptp(v) and (len(inner) < 2 or np.ptp(steps) > 0.3):
            doubts.append(f"{', '.join(f'{q:g}' for q in sorted(v))} at even distances on the {along} axis fit a logit scale as well as this linear one")
    if log_ok and (not lin_ok or powers >= 2):
        kind, u = "log10", np.log10(v)
        moved = _log_marks(v, p, sorted(ticks) if len(ticks) else sorted(extra_ticks))
        if moved is None:
            return None, [f"the tick marks between the numbers of its {along} axis do not stand where a logarithmic scale has them"]
        p = p + moved
    elif lin_ok and not powers:
        kind, u = None, v
    elif lin_ok and powers:
        kind, u = None, v                      # 0, 1 × 10^4, 2 × 10^4
    else:
        return None, [f"the tick labels of its {along} axis fit neither a straight nor a logarithmic scale (a break in the axis, or a label of another kind)"]
    m, c = np.polyfit(p, u, 1)
    out = {"axis": along, **({"scale": kind} if kind else {}), "slope": float(m), "intercept": float(c), "max_residual": float(np.abs(m * p + c - u).max()),
           "snapped_to_lines": snapped, "n_ticks": len(v), "ticks": [{"value": float(a), "pos": round(float(b), 2)} for a, b in zip(v, p)]}
    if along == "y":
        out["ticks"].sort(key=lambda t: t["pos"])
    return out, doubts


def _log_marks(v, p, ticks):
    """How far the places p of the numbers v must be moved so that the marks between them stand at 2, 3 ... 9 of each decade; None when that is not certain.
    Numbers written beside their mark fit the marks of 8 or 9 just as well."""
    k = np.polyfit(np.log10(v), p, 1)
    if abs(k[0]) < 12:
        return 0.0
    lo, hi = sorted((p.min(), p.max()))
    e0, e1 = math.floor(math.log10(v.min())) - 1, math.ceil(math.log10(v.max())) + 1
    want = np.array([k[0] * math.log10(m * 10.0 ** e) + k[1] for e in range(e0, e1) for m in range(1, 10)])

    def off(s):
        inner = [t for t in ticks if lo + s - 0.5 < t < hi + s + 0.5 and min(abs(p + s - t)) > 0.3]           # the marks at the numbers say nothing
        return [float(np.abs(want + s - t).min()) for t in inner]
    now = off(0.0)
    if len(now) < 4 * max(1, round(math.log10(v.max() / v.min()))) or sum(d > 0.5 for d in now) <= 0.3 * len(now):
        return 0.0
    fits = [s for t in ticks if abs(s := t - p[0]) <= 9 and (o := off(s)) and all(d <= 0.4 for d in o) and all(min(abs(t2 - q - s) for t2 in ticks) < 0.4 for q in p)]
    return float(fits[0]) if len(fits) == 1 else None


def symlog(labels, ticks, along):
    """(fit, doubts) of a scale that is straight around 0 and logarithmic beyond a threshold, or (None, []). The threshold is not printed: it follows from
    where the numbers stand, for the scale that matplotlib draws, whose straight part is 10/9 of a decade wide on each side."""
    labels = sorted(labels, key=lambda l: l[1])
    zero = [k for k, l in enumerate(labels) if l[0] == 0]
    if len(zero) != 1 or len(labels) < 4 or sum(l[2] for l in labels) < 2:
        return None, []
    got = next((g for some in (ticks.major() if isinstance(ticks, Ticks) else [ticks]) if (g := _match_ticks([l[1] for l in labels], some, 1.5)) and None not in g[0]), None)
    if not got:
        return None, []
    zp, a = got[0][zero[0]], 10 / 9
    rest = [(l[0], p - zp) for l, p in zip(labels, got[0]) if l[0]]
    sign = 1 if sum(math.copysign(1, v) * d for v, d in rest) > 0 else -1
    v, dist = np.array([abs(v) for v, _ in rest]), np.array([sign * math.copysign(1, v) * d for v, d in rest])
    if dist.min() <= 0:
        return None, []
    lo, hi = math.log10(v.min()) - 2, math.log10(v.max())
    ls = 10 ** np.arange(lo, hi, 0.0005)[:, None]
    g = np.where(v <= ls, a * v / ls, a + np.log10(np.maximum(v / ls, 1e-300)))
    d = (g * dist).sum(1) / (g * g).sum(1)
    miss = np.abs(g * d[:, None] - dist).max(1)
    if miss.min() > 0.3:
        return None, []
    good = ls[miss <= miss.min() + 0.1, 0]
    k = int(miss.argmin())
    if good.max() / good.min() > 1.05 or not (v >= 1.5 * good.max()).any():
        return None, [f"the {along} axis is straight around 0 and logarithmic beyond, and its numbers do not show where the one ends and the other begins"]
    limit = float(ls[k, 0])
    round_ = 10 ** round(math.log10(limit))
    limit = round_ if abs(limit / round_ - 1) < 0.02 else limit
    fit = {"axis": along, "scale": "symlog", "linthresh": limit, "zero_pos": float(zp), "decade_pt": sign * float(d[k]), "straight_decades": a, "max_residual": float(miss[k] / d[k]),
           "snapped_to_lines": len(labels), "n_ticks": len(labels), "ticks": [{"value": float(l[0]), "pos": round(float(p), 2)} for l, p in zip(labels, got[0])]}
    if along == "y":
        fit["ticks"].sort(key=lambda t: t["pos"])
    # without a number inside the straight part, how wide that is drawn is the usual width and no more
    return fit, [] if (v <= 1.02 * limit).any() else [f"the {along} axis is straight around 0, and no number shows its scale there"]


def _two_labels(v, p, powers, log_ok, ticks, doubts, along):
    def crooked():
        """Whether the marks between the two numbers stand unevenly, the long ones as well (weeks under quarters do, and time is even)."""
        found = [sorted({round(t, 1) for t in some if min(p) + 0.6 < t < max(p) - 0.6}) for some in (ticks.major() if isinstance(ticks, Ticks) else [ticks])]
        found = [np.diff([min(p), *q, max(p)]) for q in found if len(q) >= 3]
        return bool(found) and all(np.ptp(s) > 0.3 * s.max() for s in found)
    if not log_ok:
        inner, uneven = [t for t in ticks if min(p) + 0.6 < t < max(p) - 0.6], crooked()
        if min(v) == 0 or max(v) == 0:
            doubts.append(f"the {along} axis has only two printed numbers, and nothing shows that its scale is even") if not inner else None
        return not uneven, False
    if powers == 2:
        return False, True
    a, b = sorted(p)
    between = sorted({round(t, 1) for t in ticks if a + 0.6 < t < b - 0.6})
    steps = np.diff([a, *between, b])
    if between and np.ptp(steps) < 0.6:               # even marks: on a straight scale their steps are round numbers, on a logarithmic one their ratios are 10
        step, ratio = (max(v) - min(v)) / len(steps), (max(v) / min(v)) ** (1 / len(steps))
        digits = round(step / 10 ** math.floor(math.log10(step) + 1e-9), 6)
        straight, decades = digits in (1, 2, 2.5, 4, 5), abs(ratio - 10) < 1e-6 or abs(ratio - 100) < 1e-4
        if straight != decades:
            return straight, decades
    if between and len(between) >= 4 and np.ptp(steps) > 0.3 * steps.max():
        lo, hi = sorted(v)
        want = [m * 10.0 ** e for e in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1) for m in range(1, 10) if lo < m * 10.0 ** e < hi]
        k = np.polyfit(np.log10(v), p, 1)
        if want and all(min(abs(np.polyval(k, math.log10(w)) - t) for t in between) < 0.6 for w in want):
            return False, True
    if crooked():
        return False, False                          # neither straight nor logarithmic
    if max(v) / min(v) < 5:
        doubts.append(f"the {along} axis has only two printed numbers, and nothing shows that its scale is even")
        return True, False
    doubts.append(f"the {along} axis has only two printed numbers, and nothing shows whether its scale is even or logarithmic")
    return True, False


FACTOR = re.compile(r"[(\[]?\s?(?:[^\w\s(\[]\s?10\^\{\s?([-−–+]?\s?\d+)\}|x\s?10\^\{\s?([-−–+]?\s?\d+)\}|[×x·∙⋅*]?\s?1e([-−–+]?\d+))\s?[)\]]?")
OFFSET = re.compile(r"(?:.*\d)?\s?(?:10\^\{[^}]*\}|e[-−–+]?\d+)?\s?[-−–+]\s?\d[\d.]*\s?(?:e[-−–+]?\d+|[×x·⋅*]\s?10\^\{[^}]*\})?")


MANY = re.compile(r"[(\[]?\s?(?:[×x·∙⋅*]\s?(1[,.  ]?0{2,3}(?:[,.  ]?000)*)|(?:in )?(thousands|millions|billions))\s?[)\]]?")
SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


def factor_of(text):
    """The number that a factor such as 1e6, ×10^3, × 1,000 or (thousands) stands for, or None."""
    text = re.sub(r"[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^{" + m[0].translate(SUPER) + "}", text)
    text = re.sub(r"10\^\s?([-−–]?\d+)", r"10^{\1}", text)
    if m := re.fullmatch(r"[(\[]?\s?(10\^\{[^}]*\})\s?[×x·]\s?[)\]]?", text):          # 10^3 ×
        text = "×" + m[1]
    if m := FACTOR.fullmatch(text):
        return 10.0 ** _exponent(m)
    if m := MANY.fullmatch(text):
        return float(re.sub(r"\D", "", m[1])) if m[1] else {"thousands": 1e3, "millions": 1e6, "billions": 1e9}[m[2]]
    return None


def _exponent(m):
    return int(re.sub(r"\s", "", next(g for g in m.groups() if g)).replace("−", "-").replace("–", "-"))


def factor(runs, b, along, labels, others=()):
    """(what the tick labels are multiplied by, the text that says so, trouble): a factor such as 1e6 or ×10^3 stands at the end of the axis."""
    used = {id(w) for _, w in labels} | set(others)
    if along == "y":
        lo, hi = min(w[0] for _, w in labels) - 6, b[0] + 45
        near = [w for w in runs if (lo <= (w[0] + w[2]) / 2 <= hi or abs(w[0] - b[0]) < 4) and b[1] - 24 <= (w[1] + w[3]) / 2 <= b[1] + 1]
    else:
        under = max(w[3] for _, w in labels)
        near = [w for w in runs if b[2] - 60 <= (w[0] + w[2]) / 2 <= b[2] + 45 and under - 1 <= (w[1] + w[3]) / 2 <= under + 22]
    near = [w for w in near if id(w) not in used and not w[6]]
    got = [(w, m) for w in near if (m := factor_of(w[7]))]
    if len(got) == 1:
        return got[0][1], [got[0][0]], None
    odd = got or [w for w in near if re.fullmatch(r"10(\^\{[^}]*\}|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)", w[7]) and along == "y" and w[3] < b[1] + 1] or [w for w in near if re.search(r"[\d}]\s?[+−–-]\s?\d[\d.]*\s?(?:[×x·⋅*]\s?10|e)", w[7]) and not re.search(r"[A-Za-df-wyz]", w[7])] or [w for w in near if OFFSET.fullmatch(w[7]) and re.search(r"[-−–+]\s?\d", w[7]) and ("e" in w[7] or "10^" in w[7] or w[7][0] == "+")] \
        or [w for w in near if along == "y" and re.search(r"[×x·∙⋅*]\s?10(?:\^\{|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹])|\de[-−–+]?\d", w[7]) and not re.search(r"[A-Za-df-wyz]", w[7])]          # such as ×10^1+10^6
    if odd:
        text = " and ".join(w[7] for w in ([w for w, _ in got] or odd))
        return 1.0, [], f"its {along} axis carries a printed factor or offset that could not be read for certain ({text})"
    return 1.0, [], None


def unread_factor(areas, runs):
    """A factor printed near a plot area that no axis has taken: which numbers it multiplies is open, so the area gets no scale."""
    claims = collections.defaultdict(list)                 # one factor, two axes: it belongs to the one it is aligned with
    for a in areas:
        for along, (w, aligned) in a.claims.items():
            claims[id(w)].append((aligned, a, along, w))
    for cs in claims.values():
        right = [c for c in cs if c[0]]
        for c in cs if len(cs) > 1 else ():
            if len(right) != 1 or c is not right[0]:
                _, a, along, w = c
                if a.fit[along]:
                    if len(right) == 1:
                        a.fit[along] = times(a.fit[along], 1 / a.fit[along].get("factor", 1.0))
                        a.fit[along].pop("factor", None)
                    else:
                        a.fit[along], a.why[along] = None, f"a factor ({w[7]}) is printed near it, and which axis it belongs to is not certain"
    used = {id(w) for a in areas for w in a.used}
    for w in runs:
        if id(w) in used or w[6] or not factor_of(w[7]):
            continue
        x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        for a in areas:
            b = a.b
            dx, dy = max(b[0] - x, x - b[2], 0), max(b[1] - y, y - b[3], 0)
            if dx < 50 and dy < 30 and (dx > 0 or dy > 0):
                for along in "xy":
                    if a.fit[along] and a.fit[along].get("scale") is None and "factor" not in a.fit[along]:
                        a.fit[along], a.why[along] = None, f"a factor ({w[7]}) is printed near it, and which axis it belongs to is not certain"


def times(fit, f):
    if fit is None or f == 1.0:
        return fit
    if fit.get("scale") == "log10":
        fit = {**fit, "intercept": fit["intercept"] + math.log10(f)}
    else:
        fit = {**fit, "slope": fit["slope"] * f, "intercept": fit["intercept"] * f, "max_residual": fit["max_residual"] * f}
    return {**fit, "factor": f, "ticks": [{**t, "value": float(f"{t['value'] * f:.12g}")} for t in fit["ticks"]]}


def value(fit, p):
    """The value at place p of an axis, with the digits the drawing holds."""
    from chart_points import _map_x
    if fit is None:
        return None
    if "decade_pt" in fit:
        q = (p - fit["zero_pos"]) / fit["decade_pt"]
        a = fit["straight_decades"]
        return float(f"{q / a * fit['linthresh'] if abs(q) <= a else math.copysign(fit['linthresh'] * 10 ** min(300, abs(q) - a), q):.6g}") + 0.0
    if fit.get("scale") == "log10":
        return _map_x(fit, p)
    v = fit["slope"] * p + fit["intercept"]
    step = abs(fit["slope"]) * 1e-3 or 1e-12            # a thousandth of a point
    d = max(6, -math.floor(math.log10(step)))
    return round(v, d) + 0.0


# ---------- marks ----------
def symbol(s):
    """(shape, x, y, size, certain) of a drawing that is one mark, or None."""
    w, h = s.w, s.h
    if max(w, h) > SMALL or max(w, h) < (0.08 if s.round else 0.3):
        return None
    if s.round and s.subs:
        if len(s.subs) > 1 and s.kind != "s":
            return None                          # two rings are the letter O or a zero
        if all(s.closed) or all(math.dist(p[0], p[-1]) < 0.1 * w for p in s.subs):
            if abs(w - h) <= 0.12 * max(w, h) + 0.25 and sum(map(len, s.subs)) >= 3 or sum(map(len, s.subs)) == 2 and len(s.subs) == 1 and s.closed[0]:
                size = max(w, h)
                return ("circle" if s.fill else "open_circle"), s.x, s.y, size, True
        return None
    if any(s.curved):
        return None
    if s.kind == "s" and not any(s.closed):
        subs = [p for p in s.subs if len(p) == 2]
        if len(subs) == len(s.subs) and len(subs) in (2, 3, 4) and _crossing(subs):
            return "cross" if len(subs) == 2 else "star", s.x, s.y, max(w, h), True
        return None
    if len(s.subs) != 1 or not s.closed[0]:
        return None
    pts = [p for k, p in enumerate(s.subs[0]) if math.dist(p, s.subs[0][k - 1]) > 0.02]
    n, ratio = len(pts), min(w, h) / max(w, h)
    open_ = "" if s.fill and not white(s.fill) else "open_"
    mean = (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n) if n else (0, 0)
    if n == 3 and (ratio > 0.75 or ratio > 0.5 and max(w, h) < 5):
        flat = max(((pts[k], pts[k - 1]) for k in range(3)), key=lambda e: max(abs(e[0][0] - e[1][0]), abs(e[0][1] - e[1][1])) - 9 * min(abs(e[0][0] - e[1][0]), abs(e[0][1] - e[1][1])))
        level = abs(flat[0][1] - flat[1][1]) < 0.05
        upright = abs(flat[0][0] - flat[1][0]) < 0.05
        if not (level or upright):
            return open_ + "triangle", *mean, max(w, h), False
        tall = (h / w) if level else (w / h)
        if 0.82 <= tall <= 0.91:                 # equal sides: the mark stands on its centre of gravity
            return open_ + "triangle", *mean, max(w, h), True
        if 0.96 <= tall <= 1.04:                 # as wide as high: on the middle of its box
            return open_ + "triangle", s.x, s.y, max(w, h), True
        return open_ + "triangle", *mean, max(w, h), False
    if n == 4 and _rect(pts):
        return (open_ + "square", s.x, s.y, max(w, h), True) if ratio > 0.9 else None
    if n == 4 and ratio > 0.55 and all(min(abs(p[0] - s.x), abs(p[1] - s.y)) < 0.06 * max(w, h) for p in pts):
        return open_ + "diamond", s.x, s.y, max(w, h), True
    if n in (5, 10) and ratio > 0.9 and all(np.ptp([math.dist(p, mean) for p in pts[k::n // 5]]) < 0.12 * max(w, h) for k in range(n // 5)):
        return open_ + ("pentagon" if n == 5 else "star"), *mean, max(w, h), True
    if n in (6, 8, 12, 16) and ratio > 0.8 and all(math.dist(p, (2 * s.x - q[0], 2 * s.y - q[1])) < 0.12 * max(w, h) for p, q in zip(pts, pts[n // 2:])) and max(abs(mean[0] - s.x), abs(mean[1] - s.y)) < 0.05 * max(w, h):
        return open_ + {6: "hexagon", 8: "octagon", 12: "cross", 16: "star"}[n], s.x, s.y, max(w, h), True
    return None


def _crossing(subs):
    mid = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in subs]
    long = [math.dist(a, b) for a, b in subs]
    if min(long) < 0.05 or max(math.dist(mid[0], m) for m in mid) > 0.15 or min(long) < 0.6 * max(long) or max(long) > SMALL:
        return False
    d = [((b[0] - a[0]) / l, (b[1] - a[1]) / l) for (a, b), l in zip(subs, long)]
    return all(abs(p[0] * q[1] - p[1] * q[0]) > 0.5 for k, p in enumerate(d) for q in d[:k])


class Mark:
    __slots__ = ("shape", "x", "y", "size", "sure", "s", "look", "note", "series", "bar", "turn", "ground", "across")

    def __init__(self, shape, x, y, size, sure, s, look):
        self.shape, self.x, self.y, self.size, self.sure, self.s, self.look = shape, x, y, size, sure, s, look
        self.note, self.series, self.bar, self.turn, self.ground, self.across = [], None, None, None, None, None


def marks_of(ss):
    """(marks, the shapes that are no marks). Strokes that cross each other in their middle are one mark, and so is an outline over its own filling."""
    out, rest, k = [], [], 0
    middles = collections.defaultdict(list)          # of short level and upright strokes
    for s in ss:
        if s.kind == "s" and len(s.subs) == 1 and len(s.subs[0]) == 2 and (s.h < 0.05 < s.w or s.w < 0.05 < s.h):
            middles[round(s.x)].append((s.x, s.y, s.h > s.w))

    def error_cross(group):
        """Whether a level and an upright stroke that cross have caps at their ends: the error bars of a point in both directions, and no mark."""
        capped = 0
        for s in group:
            up = s.h > s.w
            for x, y in s.subs[0]:
                capped += any(o_up != up and abs(mx - x) < 0.3 and abs(my - y) < 0.3 for i in (-1, 0, 1) for mx, my, o_up in middles[round(x) + i])
        return len(group) == 2 and group[0].ink == group[1].ink and min(group[0].w, group[0].h) < 0.05 and min(group[1].w, group[1].h) < 0.05 and capped >= 3
    while k < len(ss):
        s = ss[k]
        got = symbol(s)
        if got is None and s.kind == "s" and len(s.subs) == 1 and len(s.subs[0]) == 2 and max(s.w, s.h) <= SMALL:
            group = [s]
            for o in ss[k + 1:k + 4]:
                if o.kind == "s" and len(o.subs) == 1 and len(o.subs[0]) == 2 and o.ink == s.ink and abs(o.x - s.x) < 0.15 and abs(o.y - s.y) < 0.15 \
                        and _crossing([q.subs[0] for q in [*group, o]]):
                    group.append(o)
                else:
                    break
            # the bars of a point without caps cross right under its mark
            over = next((g for o in ss[k + len(group):k + len(group) + 3] if (g := symbol(o)) and (o.fill or o.ink) == s.ink and abs(g[1] - s.x) < 0.25 and abs(g[2] - s.y) < 0.25), None) \
                if len(group) == 2 and min(s.w, s.h) < 0.05 else None
            if len(group) >= 2 and (over or error_cross(group)):
                rest += group
                k += len(group)
                continue
            if len(group) >= 2:
                m = Mark("cross" if len(group) == 2 else "star", s.x, s.y, max(max(o.w, o.h) for o in group), True, s, None)
                m.look = ("cross" if min(s.w, s.h) > 0.3 * max(s.w, s.h) else "plus", s.ink, None, _finish(s))
                out.append(m)
                k += len(group)
                continue
        if got is None:
            rest.append(s)
            k += 1
            continue
        shape, x, y, size, sure = got
        last = out[-1] if out and k and out[-1].s is ss[k - 1] else None
        if last and abs(last.x - x) < 0.2 and abs(last.y - y) < 0.2 and abs(last.size - size) < 0.25 * size + 0.3 and s.kind == "s" and last.s.kind == "f":
            filled = not white(last.s.fill)
            last.ground = last.s if filled else None
            last.look, last.s = (last.shape.replace("open_", ""), last.s.fill if filled else s.ink, None if filled else "hollow", (last.s.alpha[1] if filled else s.alpha[0], s.ink if filled and s.ink != last.s.fill else None)), s
            if white(last.look[1]):
                last.shape = "open_" + last.shape
        elif s.kind != "s" and white(s.fill) and (s.ink is None or white(s.ink)):
            pass                                 # a white patch under a mark
        else:
            hollow = s.kind == "s" and s.closed and any(s.closed) or s.kind == "fs" and white(s.fill)
            kind = shape.replace("open_", "")
            if shape == "cross" and s.kind == "s":
                kind = "cross" if min(abs(s.subs[0][0][0] - s.subs[0][1][0]), abs(s.subs[0][0][1] - s.subs[0][1][1])) > 0.3 * size else "plus"
            if kind == "triangle":
                kind += _pointing(s)
            colour = s.ink if hollow or s.fill is None else s.fill
            out.append(Mark(("open_" + shape if hollow and not shape.startswith("open_") and shape != "cross" else shape), x, y, size, sure, s, (kind, colour, "hollow" if hollow else None, _finish(s, hollow))))
        k += 1
    return out, rest


def _finish(s, hollow=False):
    """(opacity, colour of the outline when it is not that of the filling): two series can differ in these alone."""
    filled = s.fill is not None and not hollow
    return s.alpha[1] if filled else s.alpha[0], s.ink if filled and s.ink is not None and s.ink != s.fill else None


def _pointing(s):
    pts = s.subs[0]
    ys, xs = sorted(p[1] for p in pts[:3]), sorted(p[0] for p in pts[:3])
    if ys[2] - ys[1] < 0.05 * s.h + 0.02:
        return " up"
    if ys[1] - ys[0] < 0.05 * s.h + 0.02:
        return " down"
    if xs[2] - xs[1] < 0.05 * s.w + 0.02:
        return " left"
    if xs[1] - xs[0] < 0.05 * s.w + 0.02:
        return " right"
    return " turned"


# ---------- legends ----------
def _line_look(s):
    return ("line", s.ink, s.dash if s.dash not in (None, "[] 0") else None, s.width, s.alpha[0])


class Entry:
    __slots__ = ("x0", "x1", "y", "line", "mark", "patch", "label", "words", "sure", "h", "side", "home", "n")


def _beside(runs, x0, x1, y, far=2.2):
    """{"right": run, "left": run}: the piece of text on the line of a legend sample, at most two text heights away."""
    out = {}
    for side, reach in (("right", lambda w: w[0] - x1), ("left", lambda w: x0 - w[2])):
        near = [w for w in runs if not w[6] and w[1] - 0.15 * (w[3] - w[1]) <= y <= w[3] + 0.15 * (w[3] - w[1]) and -0.5 <= reach(w) <= far * (w[3] - w[1])]
        if near:
            first = min(near, key=reach)
            # two texts printed over each other: which one belongs to the sample is open
            alone = len(near) == 1 and not first[8] and not any(w is not first and w[0] < first[2] and w[2] > first[0] and w[1] < first[3] - 1 and w[3] > first[1] + 1 for w in runs if not w[6])
            out[side] = (first, alone)
    return out


def legend_entries(ss, marks, rest, words):
    """Every sample with a text beside it: a short level stroke (with a mark in its middle), a mark, or a small filled rectangle."""
    samples, taken = [], set()
    ends = collections.defaultdict(list)                   # a level stroke at the end of an upright one is the cap of an error bar
    for s in rest:
        if s.kind == "s" and s.w < 0.05 and s.h > 0.5:
            for y in (s.box[1], s.box[3]):
                ends[round(s.x)].append((s.x, y))
    solid = {(round(s.box[0]), round(s.box[2]), round(s.y)) for s in rest if s.fill is not None}          # the outline of a filled sample is no second one
    cap = lambda s: any(abs(x - s.x) < 0.3 and abs(y - s.y) < 0.3 for k in (-1, 0, 1) for x, y in ends[round(s.x) + k])
    for s in rest:
        if s.ink is not None and len(s.subs) == 1 and not s.curved[0] and s.h < 0.05 and 2.5 <= s.w <= 65 and s.kind == "s" and len(s.subs[0]) <= 4 and not cap(s):
            e = Entry()
            e.x0, e.x1, e.y, e.line, e.mark, e.patch, e.home, e.n = s.box[0], s.box[2], s.y, _line_look(s), None, None, s.home, s.n
            # the mark stands exactly in the middle; a point of the data can lie close to it
            on = [m for m in marks if abs(m.x - s.x) < 0.25 and abs(m.y - s.y) < (0.35 * m.size + 0.3 if m.look[0].startswith("triangle") else 0.25) and m.s.home == s.home]
            on.sort(key=lambda m: abs(m.x - s.x) + abs(m.y - s.y))
            if on:
                e.mark = on[0]
                taken.add(id(on[0]))
            samples.append(e)
        elif s.fill is not None and not white(s.fill) and len(s.rects) == 1 and 3 <= s.w <= 65 and 1 <= s.h <= 30 and s.w >= 0.8 * s.h:
            e = Entry()
            e.x0, e.x1, e.y, e.line, e.mark, e.patch, e.home, e.n = s.box[0], s.box[2], s.y, None, None, ("patch", s.fill, s.paint), s.home, s.n
            samples.append(e)
        elif (round(s.box[0]), round(s.box[2]), round(s.y)) not in solid and s.fill is None and s.ink is not None and len(s.rects) == 1 and len(s.subs) == 1 and 8 <= s.w <= 65 and 2.5 <= s.h <= 25 and s.w >= 1.5 * s.h:
            e = Entry()                                 # the outline that stands for a histogram drawn as a step line
            e.x0, e.x1, e.y, e.line, e.mark, e.patch, e.home, e.n = s.box[0], s.box[2], s.y, _line_look(s), None, None, s.home, s.n
            samples.append(e)
    for m in marks:
        if id(m) not in taken:
            e = Entry()
            e.x0, e.x1, e.y, e.line, e.mark, e.patch, e.home, e.n = m.x - m.size / 2, m.x + m.size / 2, m.y, None, m, None, m.s.home, m.s.n
            samples.append(e)
    # a square is a mark and a patch: as an entry it can stand for both
    for e in samples:
        if e.mark is not None and e.mark.look[0] == "square" and e.mark.s.fill is not None:
            e.patch = ("patch", e.mark.s.fill, e.mark.s.paint)
    # the pale ground that ggplot draws under each sample
    ground = lambda e: e.patch and min(e.patch[1]) > 0.8 and max(e.patch[1]) - min(e.patch[1]) < 0.05
    real = collections.defaultdict(list)
    for e in samples:
        if not ground(e):
            real[round(e.y)].append(e)
    samples = [e for e in samples if not (ground(e) and any(abs((o.x0 + o.x1 - e.x0 - e.x1) / 2) < 0.8 and abs(o.y - e.y) < 0.8 for k in (-1, 0, 1) for o in real[round(e.y) + k]))]
    seen = lambda e: not e.home or e.home[0] - 1 <= (e.x0 + e.x1) / 2 <= e.home[2] + 1 and e.home[1] - 1 <= e.y <= e.home[3] + 1
    samples = [e for e in samples if seen(e)]
    out, level = [], collections.defaultdict(list)             # the words by height: a page can hold tens of thousands of small shapes
    for w in words:
        for k in range(int(w[1] - 3) // 8, int(w[3] + 3) // 8 + 1):
            level[k].append(w)
    for e in samples:
        near = [w for w in level.get(int(e.y) // 8, ()) if w[1] - 3 <= e.y <= w[3] + 3 and w[0] - e.x1 < 200 and e.x0 - w[2] < 200]
        if not near:
            continue
        for side, (w, alone) in _beside(near, e.x0, e.x1, e.y, 4 if e.line and e.x1 - e.x0 >= 8 else 2.2).items():             # pgfplots centres the texts
            if side == "left" and e.x0 - w[2] > 2.2 * (w[3] - w[1]):
                continue
            c = Entry()
            for k in ("x0", "x1", "y", "line", "mark", "patch", "home", "n"):
                setattr(c, k, getattr(e, k))
            c.label, c.words, c.sure, c.h, c.side = w[7], [w], False, w[3] - w[1], side
            if re.search(r"\w", c.label):
                c.label = c.label if alone and not re.fullmatch(r"\(\w\)", c.label) else None
                out.append(c)
    return out


def legends(ss, marks, rest, words, boxes):
    """[[entries]]: groups of samples that are a legend for certain, and groups that may be one ([certain, entries, frame])."""
    entries = legend_entries(ss, marks, rest, words)
    frames = [(*r, s.n if s.fill else -1) for s in ss if s.fill is None or min(s.fill) > 0.8 for r in s.rects if 15 < r[2] - r[0] and 6 < r[3] - r[1] and not any(_same(r, b) for b in boxes)]
    frames += [(*s.box, s.n if s.fill else -1) for s in ss if any(s.curved) and len(s.subs) == 1 and s.w > 15 and s.h > 6 and len(s.subs[0]) >= 8 and s.closed[0] and s.kind != "f"
               and all(min(abs(p[0] - s.box[0]), abs(p[0] - s.box[2])) < 5 or min(abs(p[1] - s.box[1]), abs(p[1] - s.box[3])) < 5 for p in s.subs[0])]
    frames = [f for f in frames if not any(_inside(b, f[:4], 1.5) for b in boxes)]          # what holds a plot is the frame of a figure
    look = lambda e: (e.line, e.mark.look if e.mark else None, e.patch)
    out, used = [], set()
    text = lambda e: (min(w[0] for w in e.words), max(w[2] for w in e.words))

    def one_side(es):
        """The entries with the text on the side all of them have it."""
        sides = collections.Counter(e.side for e in es)
        spots = {(round(e.x0, 1), round(e.y, 1)) for e in es}
        full = [q for q in ("right", "left") if sides[q] == len(spots)]
        if len(full) == 2 and len(spots) > 1:         # columns: the text of one entry is on the left of the next
            full = ["right"]
        return [e for e in es if e.side == full[0]] if full else []

    corners = collections.defaultdict(list)                     # the points of the lines
    for s in rest:
        if s.kind == "s" and s.ink is not None and (s.w > 65 or s.h > 20):
            for p in (p for q in s.subs if len(q) >= 3 for p in q):
                corners[(round(p[0]), round(p[1]))].append((*p, s.ink))
    plotted = lambda e: e.mark and any(c == e.mark.look[1] and math.dist((x, y), (e.mark.x, e.mark.y)) < 0.4 for i in (-1, 0, 1) for j in (-1, 0, 1)
                                       for x, y, c in corners.get((round(e.mark.x) + i, round(e.mark.y) + j), ()))
    for f in sorted(frames, key=lambda f: (f[2] - f[0]) * (f[3] - f[1])):
        f, order = f[:4], f[4]
        inside = [e for e in entries if id(e) not in used and f[0] - 0.5 <= min(e.x0, text(e)[0]) and max(e.x1, text(e)[1]) <= f[2] + 0.5 and f[1] - 0.5 <= e.y <= f[3] + 0.5]
        inside = [e for e in inside if e.n > order] or inside          # what the filled box covers was drawn before it
        mid = lambda e: (e.x0 + e.x1) / 2
        cols = {round(mid(e)) for e in inside}
        # marks of the data behind the frame have a text beside them by chance: entries stand under each other
        if len(cols) > 1:
            count = collections.Counter(round(mid(e)) for e in inside)
            left = min(c for c in cols if count[c] == max(count.values()))
            inside = [e for e in inside if any(abs(mid(e) - mid(o)) < 0.8 and o is not e and abs(o.y - e.y) > 3 for o in inside) or abs(mid(e) - left) < 1.2 or len(count) == len(inside)]
        inside = one_side(inside) or [e for e in inside if e.side == "right"]
        if not inside:
            continue
        # two samples beside one text: the one that stands as the others do
        x_, y_ = np.median([mid(e) for e in inside]), np.median([e.y - (e.words[0][1] + e.words[0][3]) / 2 for e in inside])
        best = {}
        for e in sorted(inside, key=lambda e: min(abs(mid(e) - x_), 9) + abs(e.y - (e.words[0][1] + e.words[0][3]) / 2 - y_)):
            best.setdefault(id(e.words[0]), e)
        inside = list(best.values())
        rows = len({round(e.y) for e in inside})
        words_in = [w for w in words if f[0] <= (w[0] + w[2]) / 2 <= f[2] and f[1] <= (w[1] + w[3]) / 2 <= f[3]]
        said = {id(w) for e in inside for w in e.words}
        tight = f[3] - f[1] <= (rows + 1.6) * 2.4 * max(e.h for e in inside)
        if any(e.mark and not e.line and plotted(e) for e in inside):
            continue                                            # the last points of lines, with their names beside them
        # one colour can stand for two things in a large legend; names() then gives it neither name
        if tight and len({look(e) for e in inside}) >= max(min(3, len(inside)), 0.7 * len(inside)) and len(inside) == len({id(e.words[0]) for e in inside}) and sum(id(w) not in said for w in words_in) <= 0.34 * len(words_in):
            out.append([True, inside, f])
            used |= {id(e) for e in entries if any(e.x0 == o.x0 and e.y == o.y for o in inside)}
    within = lambda e, b: b[0] - 1 <= (e.x0 + e.x1) / 2 <= b[2] + 1 and b[1] - 1 <= e.y <= b[3] + 1
    house = {id(e): min((k for k, b in enumerate(boxes) if within(e, b)), key=lambda k: (boxes[k][2] - boxes[k][0]) * (boxes[k][3] - boxes[k][1]), default=None) for e in entries}
    # where samples are drawn free of the clip that cuts the data, what the clip cuts is data
    free = {house[id(e)] for e in entries if e.home is None and house[id(e)] is not None and any(s.home == boxes[house[id(e)]] for s in ss)}
    rest_ = [e for e in entries if id(e) not in used and not (e.home and house[id(e)] in free)]
    while rest_:
        a = rest_[0]
        col = [e for e in rest_ if e.side == a.side and house[id(e)] == house[id(a)] and abs(e.x0 + e.x1 - a.x0 - a.x1) < 1 and (e.mark and not e.line and a.mark and not a.line or abs(e.x0 - a.x0) < 1.2)
               and ((abs(text(e)[0] - text(a)[0]) < 1.5 if a.side == "right" else abs(text(e)[1] - text(a)[1]) < 1.5) or abs(sum(text(e)) - sum(text(a))) < 3)]
        col.sort(key=lambda e: e.y)
        rest_ = [e for e in rest_ if not any(e is o for o in col)]
        gaps = [q.y - p.y for p, q in zip(col, col[1:])]
        home = boxes[house[id(a)]] if house[id(a)] is not None else None
        even = bool(gaps) and max(gaps) - min(gaps) < 0.8 and max(gaps) < 2.6 * max(e.h for e in col) and min(gaps) > 0.6 * min(e.h for e in col)
        different = len({look(e) for e in col}) == len(col) == len({id(e.words[0]) for e in col})
        sure = len(col) >= 2 and even and different and (any(e.line or e.patch and not e.mark for e in col) or home is None)
        if home is not None and not sure:            # the data is cut at the edge of the plot area, and this is not: it is no data
            sure = different and any(s.home == home for s in ss) and all(e.home is None for e in col) \
                and (all(e.line and not e.mark for e in col) or any(m.s.home == home for m in marks))
        if home is None:
            sure = different and (len(col) == 1 or even)
        if home is not None and len(col) == 1 and a.mark and not a.line and sum(m.look == a.mark.look and m.s.home is None for m in marks) > 1:
            sure = False                                        # a series that is not cut to the plot, with a word beside one of its points
        out.append([sure and not any(e.mark and not e.line and plotted(e) for e in col), col, None])
    sides = collections.defaultdict(list)                       # a text on both sides of a sample: neither is its name for certain
    for g in out:
        for e in g[1]:
            sides[(round(e.x0, 1), round(e.y, 1))].append((g, e))
    # an entry of two lines: the second stands closer to the first than the next entry does
    size = lambda w: w[3] - w[1]
    taken = {id(w) for g in out if g[0] for e in g[1] for w in e.words}
    for g in out:
        for e in g[1] if g[0] else ():
            first = last = e.words[0]
            whole = len(g[1]) >= 2 or g[2]           # a single text in no frame can have any other text under it
            for _ in range(2):
                more = [w for w in words if id(w) not in taken and not w[6] and abs(w[0] - first[0]) < 0.3 and abs(size(w) - size(first)) < 0.03 * size(first) and 0.6 * size(first) < w[1] - last[1] < 1.35 * size(first)]
                step = min((o.words[0][1] - last[1] for o in g[1] if o is not e and o.words[0][1] > last[1] + 1 and abs(o.words[0][0] - first[0]) < 3), default=1e9)
                if len(more) != 1 or more[0][1] - last[1] > 0.95 * step:
                    break
                mid = (more[0][1] + more[0][3]) / 2
                if any(max(1.5, 0.3 * (e.x1 - e.x0)) > abs((q[0] + q[2] - e.x0 - e.x1) / 2) and abs((q[1] + q[3]) / 2 - mid) < 0.5 * size(first) and q[2] - q[0] < 1.6 * max(4, e.x1 - e.x0)
                       for q in [s.box for s in ss if s.h < 2 * size(first)] + [w[:4] for w in words if w is not more[0]]):
                    break                            # it has a sample of its own
                last = more[0]
                taken.add(id(last))
                over = any(w is not last and min(w[2], last[2]) - max(w[0], last[0]) > 1 and min(w[3], last[3]) - max(w[1], last[1]) > 0.2 * size(last) for w in words)
                if e.label:
                    e.label = None if last[8] or over or not whole or g[2] and last[3] > g[2][3] + 1 else f"{e.label} {last[7]}"
    # one text beside two samples names the one in the larger legend; and a legend has all its texts on one side of the samples
    users = collections.defaultdict(list)
    rows = collections.defaultdict(dict)                       # a legend in one row: every sample has a text on the one side, all but the outer one on the other too
    for g in out:
        for e in g[1]:
            rows[round(e.y), house[id(e)]].setdefault(round(e.x0, 1), {})[e.side] = e
    lost = set()
    for row in rows.values():
        full = [q for q in ("right", "left") if len(row) >= 2 and all(q in s for s in row.values())]
        if len(full) == 2:                           # a title stands at the start of the row: the texts are nearer to their own samples
            gap = {q: float(np.mean([(s[q].words[0][0] - s[q].x1) if q == "right" else (s[q].x0 - s[q].words[0][2]) for s in row.values()])) for q in full}
            full = [q for q in full if gap[q] < 0.8 * gap["left" if q == "right" else "right"]]
        if len(full) == 1:
            lost |= {id(e) for s in row.values() for q, e in s.items() if q != full[0]}
    for g in out:
        for e in g[1]:
            if id(e) in lost:
                e.label = None
        g[1] = [e for e in g[1] if id(e) not in lost]
    out = [g for g in out if g[1]]
    # samples of one size at one height in a plot, each with its text at the same distance: a legend in a row
    single = collections.defaultdict(list)
    for g in out:
        if not g[0] and len(g[1]) == 1 and not g[1][0].mark and (g[1][0].patch or g[1][0].line) and house[id(g[1][0])] is not None and g[1][0].side == "right":
            e = g[1][0]
            single[house[id(e)], round(e.y, 1), round(e.x1 - e.x0, 1), bool(e.patch)].append((e.words[0][0] - e.x1, g))
    for few in single.values():
        es = [g[1][0] for _, g in few]
        if len(few) >= 2 and max(q for q, _ in few) - min(q for q, _ in few) < 0.3 and all(boxes[house[id(e)]][3] - e.y > 1.5 * e.h for e in es) and len({id(e.words[0]) for e in es}) == len(es):
            out = [g for g in out if not any(g is q for _, q in few)] + [[True, es, None]]
    sides = {k: v for k, v in ((k, [(g, e) for g, e in v if id(e) not in lost]) for k, v in sides.items()) if v}
    for g in out:
        for e in g[1] if g[0] else ():
            users[id(e.words[0])].append((len(g[1]) + 9 * bool(g[2]), e))
    for us in users.values():
        if all(e.mark is not None and e.mark is us[0][1].mark and abs(e.x0 + e.x1 - us[0][1].x0 - us[0][1].x1) < 1 for _, e in us):
            continue                                 # the line and the error bar through one mark: one sample
        best = max(n for n, _ in us)
        for n, e in us:
            if len(us) > 1 and (n < best or sum(m == best for m, _ in us) > 1):
                e.label = None
    right = [e for g in out if g[0] for e in g[1] if e.side == "right"]
    for g in out:
        for e in g[1] if g[0] and g[1][0].side == "left" else ():
            if any(abs(o.y - e.y) < 1 and abs(o.x0 - e.x0) > 3 for o in right):
                e.label = None
    for es in sides.values():
        if len({e.side for _, e in es}) > 1:
            best = max(len(g[1]) for g, _ in es)
            top = [g for g, _ in es if len(g[1]) == best or g[2]]
            for g, e in es:
                if best < 2 and not g[2] or not any(g is q for q in top) or len(top) > 1 and not g[2]:
                    e.label = None
    return out


def names(groups):
    """{look: name} of legend groups: a look that two entries share, or that has two names, gives none."""
    got = collections.defaultdict(set)
    for sure, es, _ in groups:
        for e in es:
            label = e.label if sure else None              # what may be an entry makes its look uncertain, and names nothing
            if e.mark:
                got[("mark", e.mark.look)].add(label)
            if e.line:
                got[e.line].add(label)
            if e.patch:                      # a small square names marks, or bars when there are no such marks
                got[("square", *e.patch[1:]) if e.mark else e.patch].add(label)
            if e.line and e.mark:
                got[("both", e.line, e.mark.look)].add(label)
            if e.line and not e.mark:
                got[("bare", e.line)].add(label)
    return {k: next(iter(v)) for k, v in got.items() if len(v) == 1}, set(got)


# ---------- error bars, bars, bands ----------
def _unit(n, what, more="s"):
    return {"what": what if n == 1 else what + more, "count": n}


def bars_of(rects, b, xfit, yfit):
    """(upright or level bars, the rectangles that are none): rectangles that stand on one line, the zero of the axis or the edge of the plot area, and those
    stacked on them. rects: [(x0, y0, x1, y1, shape)]. Each bar: {"from", "to", "at", "rect", "s", "level"}."""
    def standing(level):
        fit = xfit if level else yfit
        if fit is None:
            return []
        lo, hi = (0, 2) if level else (1, 3)
        side = (1, 3) if level else (0, 2)
        edge = (b[0], b[2]) if level else (b[3], b[1])
        zero = -fit["intercept"] / fit["slope"] if fit.get("scale") is None else None
        best = []
        ends = collections.Counter(round(r[k] * 2) / 2 for r in rects for k in (lo, hi))
        common = [e for e, n in ends.most_common(6) if n >= 2]
        for base in [z for z in (zero, *edge) if z is not None] + [e for e in common if not edge[0] - 0.6 < e < edge[1] + 0.6 and not edge[1] - 0.6 < e < edge[0] + 0.6]:
            got, tops = [], []
            for r in sorted(rects, key=lambda r: min(abs(r[lo] - base), abs(r[hi] - base))):
                if r[hi] - r[lo] < 0.05:
                    continue
                for near, far in sorted(((lo, hi), (hi, lo)), key=lambda k: abs(r[k[0]] - base)):
                    foot = abs(r[near] - base) < 0.6
                    if not foot:                       # on top of another bar
                        foot = any(abs(q[0] - r[side[0]]) < 0.4 and abs(q[1] - r[side[1]]) < 0.4 and abs(q[2] - r[near]) < 0.25 and (r[far] - r[near]) * q[3] > 0 for q in tops)
                    if foot:
                        got.append({"from": r[near], "to": r[far], "rect": r[:4], "s": r[4], "level": level, "stands": abs(r[near] - base) < 0.6})
                        tops.append((r[side[0]], r[side[1]], r[far], r[far] - r[near]))
                        break
            known = base == zero or zero is not None and abs(base - zero) < 0.6
            if len(got) >= 2 and len(got) > len(best):
                best = [{**g, "base_known": known or not g["stands"]} for g in got]
        return best
    up, across = standing(False), standing(True)
    thick = lambda bs: np.ptp([q["rect"][3] - q["rect"][1] if q["level"] else q["rect"][2] - q["rect"][0] for q in bs]) if bs else 9e9
    if up and across:
        if len(up) != len(across) and min(len(up), len(across)) <= 0.6 * max(len(up), len(across)):
            got = max(up, across, key=len)
        elif (thick(up) < 0.6) != (thick(across) < 0.6):
            got = up if thick(up) < 0.6 else across
        else:
            return [], rects
    else:
        got = up or across
    if len(got) < 0.5 * len(rects):
        return [], rects
    used = {g["rect"] for g in got}
    return got, [r for r in rects if r[:4] not in used]


def heat_map(rects):
    """Whether filled rectangles tile an area in both directions with several colours, or lie edge to edge as the cells of a map with empty places."""
    if len(rects) < 6:
        return False
    w, h = (float(np.median([r[k + 2] - r[k] for r in rects])) for k in (0, 1))
    if w > 1.5 and h > 1.5 and max(w, h) < 4 * min(w, h) and all(abs(r[2] - r[0] - w) < 0.1 and abs(r[3] - r[1] - h) < 0.1 for r in rects):
        spots = {(round((r[0] - rects[0][0]) / w), round((r[1] - rects[0][1]) / h)) for r in rects}
        fits = all(abs((r[k] - rects[0][k]) / q - round((r[k] - rects[0][k]) / q)) < 0.06 for r in rects for k, q in ((0, w), (1, h)))
        if fits and len({x for x, _ in spots}) > 1 and len({y for _, y in spots}) > 1 and sum((x + 1, y) in spots or (x, y + 1) in spots for x, y in spots) >= (0.3 * len(spots) if len(spots) < 12 else 3):
            return True

    def edges(k):
        out = []
        for v in sorted(r[k] for r in rects):
            if not out or v - out[-1] > 0.7:
                out.append(v)
        return out
    xs, ys = edges(0), edges(1)
    # cells of one size in even rows and columns, whatever their colours
    even = lambda v: len(v) < 3 or np.ptp(np.diff(v)) < 0.06 * np.diff(v).mean() + 0.4
    wide, high = [r[2] - r[0] for r in rects], [r[3] - r[1] for r in rects]
    if len(xs) >= 3 and len(ys) >= 3 and even(xs) and even(ys) and len(rects) >= 0.6 * len(xs) * len(ys) and np.ptp(wide) < 0.7 and np.ptp(high) < 0.7:
        return True
    return len(xs) >= 2 and len(ys) >= 2 and len(rects) >= 0.8 * len(xs) * len(ys) and len({r[4].fill for r in rects}) >= min(5, 0.4 * len(rects)) and len(ys) * len(xs) >= 6 \
        and np.ptp([r[3] - r[1] for r in rects]) < 0.8


def band_of(s):
    """(points [(x, y of the lower edge, y of the upper edge)] of a filled band, None) or (None, why it is not read)."""
    pts = [p for k, p in enumerate(s.subs[0]) if math.dist(p, s.subs[0][k - 1]) > 1e-3]
    n = len(pts)
    if n < 4:
        return None, "filled shape"
    xs = [p[0] for p in pts]
    lo, hi = min(xs), max(xs)
    if hi - lo < 15:
        return None, "filled shape"
    start = max((k for k in range(n) if xs[k] - lo < 0.01 and xs[(k + 1) % n] - lo >= 0.01), default=None)
    if start is None:
        return None, "filled shape"
    ring = pts[start:] + pts[:start]
    a = [ring[0]]
    k = 1
    while k < n and hi - a[-1][0] > 0.01:
        a.append(ring[k])
        k += 1
    c = ring[k:]
    while c and hi - c[0][0] <= 0.01 and len(c) > 1 and hi - c[1][0] <= 0.01:
        c = c[1:]
    if not c or c[0][0] < hi - 0.01:
        c = [a[-1], *c]
    if c[-1][0] - lo > 0.01:
        c = [*c, a[0]]
    c = c[::-1]
    up = lambda q: all(y[0] > x[0] - 0.01 for x, y in zip(q, q[1:]))
    if not (up(a) and up(c)):
        return None, "filled shape"
    steep = lambda q: any(abs(y[0] - x[0]) < 0.02 and abs(y[1] - x[1]) > 0.05 for x, y in zip(q, q[1:]))
    if steep(a) or steep(c):
        return None, "filled area with steps"
    flat = lambda q: len(q) == 2 and abs(q[0][1] - q[1][1]) < 0.02
    if flat(a) or flat(c):                           # an area down to a level line
        whole = c if flat(a) else a
        level = (a if flat(a) else c)[0][1]
        out = [(x, max(y, level), min(y, level)) for x, y in whole]
    elif len(a) == len(c) and all(abs(p[0] - q[0]) < 0.05 for p, q in zip(a, c)):
        out = [(p[0], max(p[1], q[1]), min(p[1], q[1])) for p, q in zip(a, c)]
        if any((p[1] - q[1]) * (a[0][1] - c[0][1]) < -0.01 for p, q in zip(a, c)) and any(abs(p[1] - q[1]) > 0.05 for p, q in zip(a, c)):
            pass                                     # the edges cross: lower and upper stay lower and upper
        thick = [y0 - y1 for _, y0, y1 in out]
        if max(thick) <= 8 and max(thick) - min(thick) < 0.05 * max(thick):
            return None, "filled shape (a line stored as its outline, or a very narrow band)"
    else:
        return None, "filled shape (a line stored as its outline, or a band whose edges have different points)"
    return (out, None) if len(out) >= 3 else (None, "filled shape")


# ---------- one plot area ----------
class Area:
    """A plot area with its labels, its scales and what is drawn in it."""

    def __init__(self, b):
        self.b, self.doubts, self.why = b, [], {}
        self.fit, self.labels, self.ticks = {"x": None, "y": None}, {"x": [], "y": []}, {"x": [], "y": []}
        self.odd, self.holes, self.used, self.side = {"x": [], "y": []}, [], [], {"x": "below", "y": "left"}
        self.claims, self.silent = {}, False
        self.second_doubts = []
        self.second = None                               # a second y axis on the right: its scale, its labels and why it could not be read


def _edge_ticks(b, H, V, side):
    """(places of short tick strokes, places of grid lines) at one edge of plot area b. Tick marks share a look and have few lengths; the error bars of points
    that lie on the edge do not."""
    along, at, lo, hi = {"left": (H, b[0], b[1], b[3]), "right": (H, b[2], b[1], b[3]), "below": (V, b[3], b[0], b[2]), "above": (V, b[1], b[0], b[2])}[side]
    size = b[2] - b[0] if along is H else b[3] - b[1]
    short, grid = collections.defaultdict(list), []
    for p, a, c, s in along:
        if not lo - 0.8 <= p <= hi + 0.8 or not a - 1.3 <= at <= c + 1.3:
            continue
        if c - a <= 16 and c - a < 0.4 * size:
            short[(s.ink or s.fill, s.width, any(_same(k, b, 1.5) for k in s.clips))].append((round(p, 3), round(c - a, 1)))
        elif c - a >= 0.5 * size:
            grid.append(round(p, 3))
    few = {k: v for k, v in short.items() if len({n for _, n in v}) <= max(3, len(v) // 6)}
    for k, v in short.items():                       # error bars that cross the edge in the ink of the tick marks: these have one length and one step
        if k not in few:
            for n, times in collections.Counter(n for _, n in v).most_common(3):
                even = sorted(p for p, m in v if m == n)
                if times >= 4 and np.ptp(np.diff(even)) < 0.3 and np.diff(even).min() > 4:
                    few[k] = [(p, m) for p, m in v if m == n]
                    break
    best = max(few.values(), key=len, default=[])
    if len(few) > 1:                                 # major and minor ticks can have different widths
        best = [q for (c, _, cut), v in few.items() if not cut and (c is None or max(c) - min(c) < 0.1) for q in v] or best
    longest = {}
    for p, n in best:
        longest[p] = max(n, longest.get(p, 0))
    return Ticks(longest), sorted(set(grid))


def _without_neighbours(labels, b, along, got, boxes, mid):
    """The numbers of an axis without the one at its end that is the first number of the plot that touches it there (2611.31334 Figure 13: 1.0 of the lower plot under 0.2 of the upper one).
    Only when the numbers contradict each other with it, and are an even scale without it."""
    order = sorted(labels, key=lambda q: mid(q[1]))
    v = [float(q[0]) for q in order]
    runs_ = lambda v: len(v) >= 3 and (all(p < q for p, q in zip(v, v[1:])) or all(p > q for p, q in zip(v, v[1:])))
    if len(order) < 4 or runs_(v):
        return labels
    lo, hi = (1, 3) if along == "y" else (0, 2)
    for k in (-1, 0):
        w, edge = order[k][1], b[hi] if k else b[lo]
        rest = [q for q in order if q[1] is not w]
        near = [o for o in boxes if o is not b and abs((o[lo] if k else o[hi]) - edge) < 2 and min(o[2 if along == "y" else 3], b[2 if along == "y" else 3]) - max(o[0 if along == "y" else 1], b[0 if along == "y" else 1]) > 20
                and any(q[1] is w for some in got[id(o)] for q in some)]
        if near and abs(mid(w) - edge) < 6 and runs_([float(q[0]) for q in rest]):
            u, p = np.array([float(q[0]) for q in rest]), np.array([mid(q[1]) for q in rest])
            if any(np.abs(np.polyval(np.polyfit(z, p, 1), z) - p).max() < 0.6 for z in ([u, np.log10(u)] if np.all(u > 0) else [u])):
                return rest
    return labels


def _why_no_numbers(b, along, runs, ss):
    """Why the numbers that stand beside an axis were not found: they are drawn as shapes, or they are printed sideways or slanted. None when nothing like a number stands there."""
    near = (lambda q: b[0] - 40 <= q[0] and q[2] <= b[0] + 1 and b[1] - 6 <= (q[1] + q[3]) / 2 <= b[3] + 6) if along == "y" else (lambda q: b[3] - 1 <= q[1] and q[3] <= b[3] + 30 and b[0] - 12 <= (q[0] + q[2]) / 2 <= b[2] + 12)
    numbers = [w for w in runs if near(w) and re.search(r"\d", w[4])]
    if len(numbers) >= 2:
        return f"numbers stand beside its {along} axis ({', '.join(w[4] for w in numbers[:4])}), but they could not be matched with its tick marks"
    first = (lambda q: b[0] - q[2] < 16) if along == "y" else (lambda q: q[1] - b[3] < 9)
    if any(near(w) and first(w) for w in runs):
        return None                                  # what stands there is text
    glyphs = [s for s in ss if s.kind != "s" and s.fill is not None and not white(s.fill) and near(s.box) and 1 < s.h < 16 and 0.4 < s.w < 16]
    # some versions of PyMuPDF give the text of a Type 3 font, whose characters are small drawings, as text that cannot be seen: it is in the file, and not read
    return f"the numbers beside its {along} axis are drawn as shapes, or in a font whose characters are drawings (Type 3), so they were not read" if len(glyphs) >= 3 else None


class Ticks(list):
    """The places of tick marks in order; long is {place: length of the stroke}."""

    def __init__(self, longest):
        super().__init__(sorted(longest))
        self.long = longest

    def major(self):
        """The places from the longest strokes only down to all of them: the labels stand at the long ones."""
        sizes = sorted(set(self.long.values()), reverse=True)
        return [[p for p in self if self.long[p] >= n - 0.05] for n in sizes] or [[]]


def _other_marks_at_the_right(b, H, V):
    """Whether the tick marks at the right edge are even and stand at other heights than those at the left: they are of another scale."""
    L, R = _edge_ticks(b, H, V, "left")[0], _edge_ticks(b, H, V, "right")[0]
    left, right = L.major()[0], R.major()[0]
    if right and all(any(abs(t - u) < 0.4 and L.long[u] > R.long[t] - 0.3 for u in L) for t in right):
        return False                                 # each has its like at the left, where the strokes of a mark on the edge can be longer than all tick marks
    if not any(abs(n - R.long[t]) < 0.3 for n in L.long.values() for t in right):
        return False                                 # a program draws the tick marks of both axes at one length: these are the caps of error bars, or an arrow
    steps = np.diff(right)
    if len(right) < 2 or len(left) < 2 or np.ptp(steps) > 0.3 or steps.min() < (4 if len(right) > 2 else 15):
        return False
    return sum(any(abs(t - u) < 0.4 for u in left) for t in right) <= (0.5 * len(right) if len(right) > 2 else 0)


def _of_the_next_axis(b, labels, H, V):
    """Whether numbers right of plot area b are those of another plot: their tick marks stand behind them, at an upright line of their own, and none stands at the edge of b."""
    right, mids = max(w[2] for _, w in labels), [(w[1] + w[3]) / 2 for _, w in labels]
    own = _edge_ticks(b, H, V, "right")[0]
    if sum(any(abs(t - m) < 1.5 for t in own) for m in mids) > 0.5 * len(mids):          # one or two can be the caps of an error bar at the edge
        return False
    lines = [x for x, y0, y1, _ in V if right - 0.5 < x < right + 16 and y1 - y0 > 0.6 * (max(mids) - min(mids))]
    at = lambda m, x: any(abs(y - m) < 1.5 and abs(x1 - x) < 1 and 1 < x1 - x0 < 9 and x0 > right - 1 for y, x0, x1, _ in H)
    return any(sum(at(m, x) for m in mids) >= max(3, 0.7 * len(mids)) for x in lines)


def _written_at_the_right(b, runs, mine, boxes, H, V, ss):
    """Whether tick labels that are no plain numbers ("2 ms"), or a title along the edge, stand at tick marks on the right."""
    ticks = _edge_ticks(b, H, V, "right")[0]
    near = min((o[0] for o in boxes if o[0] > b[2] + 1 and o[1] < b[3] and o[3] > b[1] and not _inside(o, b)), default=1e9)
    beside = [w for w in runs if not any(w is m for m in mine) and w[0] >= b[2] - 1 and b[1] - 4 <= (w[1] + w[3]) / 2 <= b[3] + 4 and w[0] - b[2] < near - w[2]]
    at = [w for w in beside if not w[6] and w[0] - b[2] <= 32 and re.search(r"\d", w[4]) and any(abs((w[1] + w[3]) / 2 - t) < 0.6 + 0.22 * (w[3] - w[1]) for t in ticks)]
    strip = lambda w: any(s.fill is not None and not white(s.fill) and s.box[0] <= w[0] and s.box[2] >= w[2] and s.box[1] <= w[1] + 1 and s.box[3] >= w[3] - 1 for s in ss)
    if len(ticks) >= 2 and any(sum(abs(o[0] - w[0]) <= 2.6 for o in at) >= max(2, 0.6 * len(ticks.major()[0])) for w in at):
        return True
    if near - b[2] < 90:
        return False                                 # a title there is the one of the next plot
    return any(w[6] == 1 and w[0] - b[2] <= (40 if len(ticks) >= 2 else 14) and not strip(w) and abs((w[1] + w[3]) / 2 - (b[1] + b[3]) / 2) <= max(3, 0.05 * (b[3] - b[1])) for w in beside)


def find_areas(page, runs, swords, nums, ss, H, V):
    from chart_points import PowerLabel, _fit_script_log_x
    boxes = plot_boxes(ss, H, V, page)
    # the clip of a pasted picture runs a few points around (or across) the frame of the plot in it: the one with the tick marks or the grid is the plot
    drawn = {id(b): sum(len(t) >= 2 or len(g) >= 3 for t, g in (_edge_ticks(b, H, V, k) for k in ("left", "below"))) for b in boxes}
    size_ = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    boxes = [b for b in boxes if not any(drawn[id(o)] > drawn[id(b)] and all(abs(p - q) <= limit for p, q, limit in zip(o, b, (9, 9, 9, 20))) and size_(o) > 0.8 * size_(b)
                                                         and max(o[2], b[2]) - min(o[0], b[0]) < 1.1 * (b[2] - b[0]) for o in boxes if o is not b)]
    flat = [(v, w) for v, w in nums if not (w[6] and len(w[4]) > 1)]
    turned = [(v, w) for v, w in nums if w[6] == 1 or len(w[4]) == 1]                  # R prints the numbers of the y axis upwards

    def side(b, s):
        """The column next to the edge, of level or of turned numbers."""
        gap = lambda q: min(b[0] - w[2] if s == "left" else w[0] - b[2] for _, w in q)
        two = [q for q in (_column(flat, b, boxes, s), _column(turned, b, boxes, s)) if q]
        return min(two, key=lambda q: (round(gap(q) / 6), -len(q)), default=[])
    got = {id(b): (side(b, "left"), _row(nums, b, boxes, "below"), side(b, "right"), _row(nums, b, boxes, "above")) for b in boxes}
    # the ground of a page or the clip of a whole picture holds plots, and has no tick marks of its own: no number belongs to it
    mine = lambda b: {id(w) for q in got[id(b)] for _, w in q} - {id(w) for o in boxes if o is not b and _inside(o, b) for q in got[id(o)] for _, w in q}
    ground = lambda b: len(mine(b)) < 4 and any(o is not b and _inside(o, b) and not touches(o, b) and any(got[id(o)]) for o in boxes) and len(_edge_ticks(b, H, V, "left")[0]) < 2 and len(_edge_ticks(b, H, V, "below")[0]) < 2
    touches = lambda b, o: _inside(b, o, 1.0) and any(abs(b[k] - o[k]) <= 1.2 for k in range(4))
    boxes = [b for b in boxes if not ground(b)]
    got = {id(b): (side(b, "left"), _row(nums, b, boxes, "below"), side(b, "right"), _row(nums, b, boxes, "above")) for b in boxes}
    # numbers under one box and over the next, or between two boxes, belong to the first of each pair
    # ... unless only the second has tick marks there
    n_ticks = {(id(b), k): len(_edge_ticks(b, H, V, side)[0]) for b in boxes for k, side in enumerate(("left", "below", "right", "above")) if got[id(b)][k]}
    for k in (0, 1):
        for b in boxes:
            mine = {id(w) for _, w in got[id(b)][k]}
            rivals = [o for o in boxes if o is not b and mine & {id(w) for _, w in got[id(o)][k + 2]}]
            if rivals and n_ticks[(id(b), k)] < 2 and any(n_ticks[(id(o), k + 2)] >= 2 and not _inside(o, b) and not _inside(b, o) for o in rivals):
                got[id(b)] = tuple([] if j == k else q for j, q in enumerate(got[id(b)]))
    owned = {k: {id(w) for b in boxes for _, w in got[id(b)][k]} for k in (0, 1)}
    got = {k: (q[0], q[1], [] if {id(w) for _, w in q[2]} & owned[0] else q[2], [] if {id(w) for _, w in q[3]} & owned[1] else q[3]) for k, q in got.items()}
    labelled = [b for b in boxes if any(got[id(b)])]
    clips = {c for s in ss for c in s.clips}
    is_clip = lambda b: any(_same(c, b, 1.5) for c in clips)
    # a bar or a shaded part of a plot stands on the axis of the plot it is in
    boxes = [b for b in boxes if is_clip(b) or not any(o is not b and _inside(b, o) and (abs(b[3] - o[3]) <= 2 or abs(b[0] - o[0]) <= 2 or abs(b[1] - o[1]) <= 2 or abs(b[2] - o[2]) <= 2) for o in labelled)]
    # a clip around one line (MATLAB cuts each line on its own) lies in the plot area and shares an edge with it
    sides = lambda b: sum(len(q) >= 3 for q in got[id(b)][:2])
    boxes = [b for b in boxes if not any(o is not b and touches(b, o) and (o[2] - o[0]) * (o[3] - o[1]) > 1.01 * (b[2] - b[0]) * (b[3] - b[1]) and sides(o) > sides(b) for o in boxes)]
    boxes = [b for b in boxes if any(got[id(b)]) or is_clip(b) or not any(_inside(b, o) and o is not b for o in labelled) and len(_edge_ticks(b, H, V, "left")[0]) >= 2 and len(_edge_ticks(b, H, V, "below")[0]) >= 2]
    # an axis line of one plot and the base line of the next make a corner that is no plot
    cross = lambda a, b: min(a[2], b[2]) - max(a[0], b[0]) > 4 and min(a[3], b[3]) - max(a[1], b[1]) > 4 and not _inside(a, b) and not _inside(b, a)
    size = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    whole = [b for b in boxes if is_clip(b) or any(_same(b, q) for s in ss for q in s.rects)]
    boxes = [b for b in boxes if any(b is o for o in whole) or not any(o is not b and (cross(b, o) or _inside(o, b) and size(b) > 1.5 * size(o) and len(got[id(b)][0]) < 2) for o in whole)]
    # the clip of a legend: no numbers, no tick marks, and in line with no plot that has them
    numbered = [b for b in boxes if any(got[id(b)])]
    large = max(((b[2] - b[0]) * (b[3] - b[1]) for b in numbered), default=0)
    boxes = [b for b in boxes if any(got[id(b)]) or (b[2] - b[0]) * (b[3] - b[1]) > 0.25 * large or len(_edge_ticks(b, H, V, "left")[0]) >= 2 or len(_edge_ticks(b, H, V, "below")[0]) >= 2
             or any(abs(b[1] - o[1]) < 2 and abs(b[3] - o[3]) < 2 or abs(b[0] - o[0]) < 2 and abs(b[2] - o[2]) < 2 for o in numbered)]
    # the clip of a line that ends a few points before the edge of its plot has the numbers of the plot beside it: it is no plot of its own
    mine = {id(b): {id(w) for q in got[id(b)] for _, w in q} for b in boxes}
    boxes = [b for b in boxes if not (mine[id(b)] and any(o is not b and _inside(b, o, 1) and (o[2] - o[0]) * (o[3] - o[1]) > 1.02 * (b[2] - b[0]) * (b[3] - b[1]) and mine[id(b)] <= mine[id(o)] for o in boxes))]
    areas = []
    for b in boxes:
        a = Area(b)
        ly, lx, ry, tx = got[id(b)]
        if ly and lx and all(w[6] == 1 for _, w in ly + lx):
            a.doubts.append("the numbers of both axes are printed sideways, so the figure may lie on its side: x is measured across the page here, and y up the page")
        for along, main, other, sides in (("y", ly, ry, ("left", "right")), ("x", lx, tx, ("below", "above"))):
            found = []
            for labels, side in ((main, sides[0]), (other, sides[1])):
                if not labels:
                    continue
                mid = (lambda w: (w[1] + w[3]) / 2) if along == "y" else (lambda w: (w[0] + w[2]) / 2)
                cleaned = _without_neighbours(labels, b, along, got, boxes, mid)
                theirs = [w for _, w in labels if not any(w is o for _, o in cleaned)]          # the number of the plot it touches
                a.used, labels = a.used + theirs, cleaned
                short, grid = _edge_ticks(b, H, V, side)
                labels, unit = units(labels)
                ls = [(v, mid(w), isinstance(v, PowerLabel)) for v, w in labels]
                # 0.46 at the very edge of the page can only have lost a sign, and numbers without their minus would fall where an axis rises
                order = [v for _, v in sorted((-mid(w) if along == "y" else mid(w), float(v)) for v, w in labels)]
                rises = len(order) >= 3 and all(p < q for p, q in zip(order, order[1:])) and all(re.match(r"0?\.\d", w[4]) for _, w in labels if w[0] < 0.6)
                if any(re.match(r"[-−]?0\d", w[4]) or w[0] < (0 if w[4][:1] in "-−" or rises else 0.6) or w[2] > page.rect.width - 0.1 for _, w in labels):
                    found.append((None, ["a part of its tick labels is cut off"], labels, side, []))
                    continue
                high = max(w[3] - w[1] for _, w in labels) if not labels[0][1][6] else max(w[2] - w[0] for _, w in labels)
                reach = 0 if any(w[6] == 2 for _, w in labels) else 1.5 if along == "x" else 0.6 + 0.22 * high
                fit, doubts = scale(ls, short, along, reach=reach, texts=[w[4] for _, w in labels], ends=[(w[0], w[2]) for _, w in labels])
                # numbers can stand at grid lines whose tick marks are not drawn, between the marks of a finer step
                far = lambda f: np.median([abs(c - min((t["pos"] for t in f["ticks"]), key=lambda p: abs(p - c))) for _, c, _ in ls]) if f and f["snapped_to_lines"] else 99
                if fit is None or fit["snapped_to_lines"] == 0 or far(fit) > 1 and reach:
                    fit2, doubts2 = scale(ls, grid, along, short, reach=reach, texts=[w[4] for _, w in labels], ends=[(w[0], w[2]) for _, w in labels])
                    if fit2 and (fit is None or fit["snapped_to_lines"] == 0 and fit2["snapped_to_lines"] or far(fit2) < far(fit) - 0.5):
                        fit, doubts = fit2, doubts2
                # ... or over their grid lines, and by chance at the marks of a finer step
                over = _one_to_one([c for _, c, _ in sorted(ls, key=lambda l: l[1])], grid) if fit and fit["snapped_to_lines"] and len(ls) >= 3 else None
                if over and abs(over[1] - float(np.median([c - min((t["pos"] for t in fit["ticks"]), key=lambda p: abs(p - c)) for _, c, _ in ls]))) > 1:
                    fit, doubts = None, [f"the numbers of its {along} axis stand between its grid lines and its tick marks, and which of them they belong to is not certain"]
                # ... or at the gaps between the marks of a finer step, where their own marks are not drawn
                marks = np.array(sorted({round(t, 1) for t in short}))
                steps = np.diff(marks) if len(marks) > 6 else np.array([0.0])
                gap = steps > 1.8 * np.median(steps)
                if fit and fit["snapped_to_lines"] and gap.sum() >= max(2, len(ls) - 2) and np.all(np.abs(steps[gap] - 2 * np.median(steps)) < 0.3):
                    middle = marks[:-1][gap] + np.median(steps)
                    if min(abs(t["pos"] - m) for t in fit["ticks"] for m in middle) > 0.5:
                        fit, doubts = None, [f"the long tick marks of its {along} axis are not drawn, and the numbers stand beside the places where they would be"]
                if any(v == 0 for v, _, _ in ls) and sum(p for _, _, p in ls) >= 2 and (fit is None or fit.get("scale") is None):
                    s, more = symlog(ls, short, along)
                    if s or more and fit is None:
                        fit, doubts = s, more
                if unit and fit:
                    doubts = [*doubts, f"on the {along} axis {unit}"]
                f, said, trouble = factor(runs, b, along, labels, {id(w) for o in boxes if o is not b for q in got[id(o)] for _, w in q}) if side in ("left", "below") else (1.0, [], None)
                if trouble:
                    fit, doubts = None, [trouble]
                if said:
                    a.claims[along] = (said[0], abs(said[0][0] - b[0]) < 4 if along == "y" else abs(said[0][2] - b[2]) < 4)
                fit = times(fit, f)
                if fit and len(labels) >= 2 and all(str(w[4]).strip().endswith("%") for _, w in labels):
                    fit = {**fit, "printed_unit": "%"}                 # 10% is given as 10, in percent
                found.append((fit, doubts, labels, side, said))
            if not found:
                continue
            fit, doubts, labels, side, said = found[0]
            a.side[along], a.labels[along] = side, labels
            if fit is None:
                a.why[along] = doubts[0] if doubts else f"the scale of its {along} axis could not be read"
            else:
                a.fit[along] = fit
                a.doubts += doubts
            a.used += [w for _, w in labels] + said
            beside = []
            if len(found) == 1 and along == "y" and side == "left" and fit:
                # a number at a tick mark on the right that the left scale does not have there
                at_right = _edge_ticks(a.b, H, V, "right")[0]
                beside = [w for w in runs if not w[6] and 0 <= w[0] - b[2] <= 30 and NUMBER.fullmatch(w[4].strip()) and any(abs((w[1] + w[3]) / 2 - t) < 0.6 + 0.22 * (w[3] - w[1]) for t in at_right)
                          and not any(w is q for o in boxes if o is not b for side_ in got[id(o)] for _, q in side_)]
                far = lambda w: abs(value(fit, (w[1] + w[3]) / 2) - float(w[4].strip().replace("−", "-").replace(",", ""))) > 0.02 * abs(value(fit, b[1]) - value(fit, b[3]))
                try:
                    beside = [w for w in beside if far(w)]
                except (ValueError, TypeError):
                    beside = []
            if len(found) == 1 and along == "y" and side == "left" and (beside or _other_marks_at_the_right(a.b, H, V)):
                beside = beside or [w for w in runs if not w[6] and 0 <= w[0] - b[2] <= 30 and b[1] - 4 <= (w[1] + w[3]) / 2 <= b[3] + 4 and NUMBER.fullmatch(w[4].strip()) and not any(w is q for o in boxes if o is not b for side_ in got[id(o)] for _, q in side_)]
                # "1000 ms": printed, but no number for us
                other = [w[4].strip() for w in runs if not w[6] and 0 <= w[0] - b[2] <= 30 and re.search(r"\d", w[4]) and any(abs((w[1] + w[3]) / 2 - t) < 0.6 + 0.22 * (w[3] - w[1]) for t in _edge_ticks(a.b, H, V, "right")[0])
                         and not any(w is q for o in boxes if o is not b for side_ in got[id(o)] for _, q in side_)]
                a.second = (None, [], f"only one number ({beside[0][7]}) is printed at it, and a scale needs two" if len(beside) == 1 else
                            f'what is printed at it (such as "{other[0]}") could not be read as a scale' if other else "no numbers are printed at it")
                a.doubts.append("the tick marks at the right edge are those of a second y axis, and the drawing does not say which marks belong to it: this is the left scale")
            elif len(found) == 1 and along == "y" and side == "left" and _written_at_the_right(a.b, runs, [w for _, w in labels], boxes, H, V, ss):
                a.second = (None, [], "what is written along it could not be read as numbers")
                a.doubts.append("something is written along the right edge as on a second y axis, and the drawing does not say which marks belong to it: this is the left scale")
            if len(found) == 2 and along == "y" and side == "left":
                x0 = min(w[0] for _, w in found[1][2])      # the numbers of a colour bar, which has a frame of its own beside the plot, are no axis of the plot
                if any(b[2] + 1 < s.box[0] and s.box[2] < x0 + 1 and s.w > 2 and s.h > 0.4 * (b[3] - b[1]) and s.box[1] > b[1] - 3 and s.box[3] < b[3] + 3 for s in ss):
                    found = found[:1]
                if len(found) == 2 and _of_the_next_axis(b, found[1][2], H, V):
                    found = found[:1]
            if len(found) == 2:
                second = found[1]
                a.used += [w for _, w in second[2]]
                place = lambda f, p: value(f, p)
                p0, p1 = (b[1], b[3]) if along == "y" else (b[0], b[2])
                twin = second[0] and fit and all(abs(place(second[0], p) - place(fit, p)) <= 0.0015 * abs(place(fit, p0) - place(fit, p1)) for p in (p0, p1))
                if not twin and along == "y" and side == "left":
                    a.second_doubts = second[1]
                    a.second = (second[0], second[2], second[1][0] if second[1] else "its scale could not be read")
                if not twin:
                    a.doubts.append(f"the plot has a second {along} axis {'on the right' if along == 'y' else 'at the top'}, and the drawing does not say which marks belong to it: this is the "
                                    f"{'left' if along == 'y' else 'lower'} scale")
        # a label in the row of the tick labels that is no number of the scale, such as >32
        for along in "xy":
            if not a.fit[along] or a.side[along] not in ("left", "below"):
                continue
            used = {tuple(round(q, 1) for q in w[:4]) for w in a.used}
            ticks = a.fit[along]["ticks"]
            covered = [w for _, w in a.labels[along]]
            for v, w in a.labels[along] if a.fit[along]["n_ticks"] < len(a.labels[along]) else ():
                c = (w[1] + w[3]) / 2 if along == "y" else (w[0] + w[2]) / 2
                if min(abs(c - t["pos"]) for t in ticks) > 7:
                    a.odd[along].append((c, w[7]))
            for w in runs:
                if tuple(round(q, 1) for q in w[:4]) in used:
                    continue
                if along == "x" and any(abs(w[3] - o[3]) <= 1.2 and abs(w[1] - o[1]) <= 3 for o in covered) and b[0] - 2 <= (w[0] + w[2]) / 2 <= b[2] + 2:
                    a.odd["x"].append(((w[0] + w[2]) / 2, w[7]))
                if along == "y" and any(abs(w[2] - o[2]) <= 1.2 for o in covered) and b[1] - 2 <= (w[1] + w[3]) / 2 <= b[3] + 2 and not w[6]:
                    a.odd["y"].append(((w[1] + w[3]) / 2, w[7]))
        areas.append(a)
    for a in areas:
        a.ticks = {k: _edge_ticks(a.b, H, V, side) for k, side in (("x", "below"), ("y", "left"))}
    # the box of a whole figure, placed on a page, holds the plot areas and is none
    areas = [a for a in areas if a.labels["x"] or a.labels["y"] or not any(o is not a and _inside(o.b, a.b) and (o.labels["x"] or o.labels["y"]) for o in areas)]
    for s in ss:
        s.home = min((a.b for a in areas for c in s.clips if _same(c, a.b, 1.5)), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), default=None) \
            or min((a.b for a in areas for c in s.clips if touches(c, a.b)), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), default=None)
        s.away = s.home is None and any(not any(_inside(a.b, c, 1.5) for a in areas) for c in s.clips)          # cut to something that is no plot area here
    borrow(areas, runs, ss)
    unread_factor(areas, runs)
    keep = [a for a in areas if a.fit["x"] or a.fit["y"] or a.why or is_clip(a.b)]
    keep = [a for a in keep if a.fit["x"] or a.fit["y"] or not any(o is not a and _inside(o.b, a.b) and o.fit["x"] and o.fit["y"] for o in keep)]
    for a in keep:                      # a clip without numbers inside a plot is a picture or a sample in it: nothing in it is data of the plot
        a.silent = not (a.labels["x"] or a.labels["y"]) and (min(a.b[2] - a.b[0], a.b[3] - a.b[1]) < 30 or any(o is not a and _inside(a.b, o.b) and (o.fit["x"] or o.fit["y"]) for o in keep))
    for a in keep:
        a.holes = [o.b for o in keep if o is not a and _inside(o.b, a.b) and not _same(o.b, a.b)]
        a.inset = any(o is not a and _inside(a.b, o.b) and not _same(o.b, a.b) for o in keep)
    return keep


def borrow(areas, words, ss):
    """A plot area without numbers of its own takes the scale printed at the end of its row or column, when its own tick marks stand at the same places."""
    for along, (lo, hi), (e0, e1) in (("y", (1, 3), (0, 2)), ("x", (0, 2), (1, 3))):
        for a in areas:
            if a.fit[along] or a.labels[along] or a.why.get(along):
                continue
            b = a.b
            slanted = [w for w in words if w[6] == 2 and re.search(r"\d", w[4]) and (b[3] - 2 <= w[1] <= b[3] + 25 and b[0] - 25 <= (w[0] + w[2]) / 2 <= b[2] + 8 if along == "x" else
                                                                                     -2 <= b[0] - w[2] <= 25 and b[1] - 8 <= (w[1] + w[3]) / 2 <= b[3] + 15)]
            if len(slanted) >= 2:
                a.why[along] = f"the numbers at its {along} axis are slanted ({', '.join(w[7] for w in slanted[:6])}), and which tick mark each belongs to could not be read"
                continue
            at = [w for w in words if ((b[3] + 1 <= w[1] <= b[3] + 12 and b[0] - 5 <= (w[0] + w[2]) / 2 <= b[2] + 5) if along == "x" else (0 <= b[0] - w[2] <= 9 and b[1] - 3 <= (w[1] + w[3]) / 2 <= b[3] + 3))]
            # what is the number of another plot, or stands in it, is not printed at this one
            at = [w for w in at if not any(o is not a and (any(q is w for q in o.used) or o.b[0] <= (w[0] + w[2]) / 2 <= o.b[2] and o.b[1] <= (w[1] + w[3]) / 2 <= o.b[3]) for o in areas)]
            if at:
                one = [w for w in at if NUMBER.fullmatch(w[4].strip()) or POWER.fullmatch(w[7].strip())]
                a.why[along] = f"only one number ({one[0][7]}) is printed at its {along} axis, and a scale needs two" if len(one) == 1 == len(at) else f"what is printed at its {along} axis could not be read as a scale"
                continue
            own = a.ticks[along][0] or a.ticks[along][1]
            lenders = [o for o in areas if o is not a and o.fit[along] and o.labels[along] and abs(o.b[lo] - a.b[lo]) < 1.2 and abs(o.b[hi] - a.b[hi]) < 1.2]
            lenders.sort(key=lambda o: abs(o.b[e0] - a.b[e0]))
            for o in lenders:
                theirs = o.ticks[along][0] if a.ticks[along][0] else o.ticks[along][1]
                if len(own) >= 2 and len(own) == len(theirs) and max(abs(p - q) for p, q in zip(own, theirs)) <= 0.25:
                    a.fit[along] = {**o.fit[along], "borrowed": True}
                    where = ("left of" if o.b[0] < a.b[0] else "right of") if along == "y" else ("under" if o.b[1] > a.b[1] else "above")
                    a.doubts += [d for d in o.doubts if f" {along} axis" in d]
                    a.doubts.append(f"no numbers are printed at the {along} axis of this plot: the scale is that of the plot {where} it")
                    a.shared = getattr(a, "shared", []) + [f"the {along} scale is printed at the plot {where} this one"]
                    break
            else:
                a.why[along] = _why_no_numbers(a.b, along, words, ss) or f"no {along} scale is printed at it" + (", and its tick marks differ from those of the plot in its row or column" if lenders else "")


# ---------- everything drawn in a plot area ----------
def _joined(ss):
    """Strokes of one look that continue each other, drawn one after the other, as one shape."""
    out = []
    for s in ss:
        p = out[-1] if out else None
        if p and s.kind == p.kind == "s" and s.ink == p.ink and s.dash == p.dash and s.width == p.width and s.home == p.home and len(s.subs) == 1 and len(p.subs) == 1 \
                and not any(s.closed) and not any(p.closed) and math.dist(p.subs[0][-1], s.subs[0][0]) < 0.02 and not (len(p.subs[0]) == 2 and len(s.subs[0]) == 2 and _collinear_back(p.subs[0], s.subs[0])) \
                and not (s.h < 0.02 and len(s.subs[0]) == 2 and len(p.subs[0]) > 4 and p.parts == 1):       # a level stroke at the end of a curve leads to its name
            p.subs[0] = p.subs[0] + s.subs[0][1:]
            p.parts += 1
            p.curved[0] = p.curved[0] or s.curved[0]
            b, c = p.box, s.box
            p.box = (min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3]))
        else:
            out.append(s)
    return out


def _collinear_back(a, b):
    """Two strokes that are no line together: the second runs back over the first, or an upright and a level one make a corner (two axes)."""
    (x0, y0), (x1, y1), (x2, y2) = a[0], a[1], b[1]
    if min(abs(x1 - x0), abs(y1 - y0)) < 0.02 and min(abs(x2 - x1), abs(y2 - y1)) < 0.02 and (abs(x1 - x0) < 0.02) != (abs(x2 - x1) < 0.02):
        return True
    return (x1 - x0) * (x2 - x1) + (y1 - y0) * (y2 - y1) < 0


def one_sided(pts, hit, stems):
    """Whether the points of a series stand at the ends of their bars, and not in the middle. The stems of a lollipop chart do so too: they all start at one
    level, or all points stand on one."""
    at_end = [min(pts[i][1] - stems[k][1], stems[k][2] - pts[i][1]) < 0.3 for i, ks in hit.items() for k in ks]
    far = [stems[k][2] if pts[i][1] - stems[k][1] < 0.3 else stems[k][1] for i, ks in hit.items() for k in ks]
    foot = collections.Counter(round(y) for y in far).most_common(1)[0][1]
    return sum(at_end) >= 0.8 * len(at_end) and foot < max(2, 0.5 * len(far)) and np.ptp([pts[i][1] for i in hit]) > 1


class Contents:
    """The drawings of one plot area, sorted. The attributes marks, lines, bars, bands and levels hold what is data."""

    def __init__(self, area, marks, rest, groups, images, beside, runs=()):
        self.a, b = area, area.b
        self.marks, self.lines, self.bars, self.bands, self.levels, self.frames, self.heads, self.symbols = [], [], [], [], [], [], [], []
        self.left = collections.Counter()
        inside = lambda x, y: b[0] - ON <= x <= b[2] + ON and b[1] - ON <= y <= b[3] + ON and not any(h[0] < x < h[2] and h[1] < y < h[3] for h in area.holes)
        self.inside = inside

        frame = lambda x, y: b[0] - ON <= x <= b[2] + ON and b[1] - ON <= y <= b[3] + ON
        own = [s for s in rest if s.home == b or s.home is None and not s.away and (inside(s.x, s.y) or s.kind == "s" and any(inside(*p) for q in s.subs for p in q))]
        if getattr(area, "inset", False):              # a line of the plot around it runs on beyond an inset
            own = [s for s in own if s.home or _inside(s.box, b, 1.5)]
        def rim(s):
            """The axis lines and tick marks of an inset are no data of the plot around it."""
            return s.kind == "s" and s.home is None and min(s.w, s.h) < 0.05 and any(
                (abs(s.x - h[0]) < 1.2 or abs(s.x - h[2]) < 1.2) and h[1] - 1.2 <= s.box[1] and s.box[3] <= h[3] + 1.2 if s.h > s.w else
                (abs(s.y - h[1]) < 1.2 or abs(s.y - h[3]) < 1.2) and h[0] - 1.2 <= s.box[0] and s.box[2] <= h[2] + 1.2 for h in area.holes) or \
                s.kind == "s" and s.home is None and max(s.w, s.h) <= 8 and min(s.w, s.h) < 0.05 and any(
                    min(abs(x - e) for x in (s.box[0], s.box[2]) for e in (h[0], h[2])) < 0.3 and h[1] - 1 <= s.y <= h[3] + 1 if s.w > s.h else
                    min(abs(y - e) for y in (s.box[1], s.box[3]) for e in (h[1], h[3])) < 0.3 and h[0] - 1 <= s.x <= h[2] + 1 for h in area.holes)
        own = [s for s in own if not (area.holes and rim(s))]
        points = [m for m in marks if m.s.home == b and frame(m.x, m.y) or m.s.home is None and not m.s.away and inside(m.x, m.y)]
        self.cut = any(s.home for s in own if s.kind == "s")                                    # the lines of this plot are cut at its edge
        self.every = marks
        self.cut_marks = any(m.s.home or m.s.away for m in marks)
        here = [g for g in groups if any(inside((e.x0 + e.x1) / 2, e.y) for e in g[1])]
        if getattr(area, "inset", False):               # the legend of the plot around it can lie over an inset
            whole = lambda g: g[2] or (min(min(e.x0, e.words[0][0]) for e in g[1]), min(e.y for e in g[1]), max(max(e.x1, e.words[0][2]) for e in g[1]), max(e.y for e in g[1]))
            here = [g for g in here if _inside(whole(g), b, 3)]
        # a legend with more colours of an inset than of the plot around it is that of the inset
        def inner(g):
            want, inks = {(e.line or e.patch or e.mark.look)[1] for e in g[1]}, ({c for s in ss_ for c in (s.ink, s.fill)} for ss_ in (
                [s for s in own + [m.s for m in points]], [s for s in rest + [m.s for m in marks] if any(h[0] < s.x < h[2] and h[1] < s.y < h[3] for h in area.holes)]))
            around, within = (len(want & c) for c in inks)
            return within >= around and within >= 2
        dropped = [[False, g[1], None] for g in here if area.holes and inner(g)]
        here = [g for g in here if not (area.holes and inner(g))]
        # a sample that only may belong to the legend still says that its look has another name
        def maybe_of(mine, pool):
            column = [w for g in mine if g[0] for e in g[1] if e.side == "right" for w in e.words]
            return [[False, es, None] for g in pool if not g[0] if (es := [e for e in g[1] if e.side == "right" and any(abs(e.words[0][0] - w[0]) < 1 and abs(e.words[0][1] - w[1]) > 3 for w in column)])]
        unsure = maybe_of(here, here)
        # the row or the column of a legend can go on beyond the edge of the plot
        unsure += [[False, g[1], None] for g in groups if g[0] and not any(g is h for h in here) and any(abs(e.y - o.y) < 1 and abs(e.x0 - o.x0) < 0.8 * (b[2] - b[0]) or abs(e.x0 - o.x0) < 1 and abs(e.y - o.y) < 4 * o.h for e in g[1] for h in here if h[0] for o in h[1])
                   and not any(o[0] < e.x0 < o[2] and o[1] < e.y < o[3] for e in g[1] for o in area.others)]
        self.names, self.looks = names([g for g in here if g[0]] + unsure + dropped)
        if not self.looks:
            self.names, self.looks = names([*beside, *maybe_of(beside, groups)])
        # one legend for the colours and one for the dashes: a dashed black sample then stands for every colour
        drawn = {(s.ink, s.dash) for s in own if s.kind == "s" and s.ink is not None and s.dash not in (None, "[] 0") and max(s.w, s.h) > 30}
        for k in [k for k in self.names if k[0] == "line"]:
            if k[2] is not None and max(k[1]) - min(k[1]) < 0.1 and any(d == k[2] and ink != k[1] and ("line", ink, d) not in {q[:3] for q in self.looks if q[0] == "line"} for ink, d in drawn):
                self.names = {q: v for q, v in self.names.items() if q != k and k not in q}
        sure = self.samples = [e for g in groups if g[0] for e in g[1]]
        maybe = [e for g in groups if not g[0] for e in g[1]]
        hue = lambda e: e.mark.look[1] if e.mark else e.patch[1] if e.patch else e.line[1] if e.line else None
        inks = collections.defaultdict(set)              # the texts of the legend, each with the colour beside it when there is one only
        for g in [*here, *beside]:
            for e in g[1]:
                if re.search(r"[^\W\d_]", e.words[0][4]):
                    inks[e.words[0][7]].add(hue(e) and "#%02x%02x%02x" % tuple(round(255 * v) for v in hue(e)))
        self.legend_names = list(inks)
        each = collections.Counter(c for v in inks.values() for c in v)
        self.legend_inks = {k: next(iter(v)) for k, v in inks.items() if len(v) == 1 and None not in v and each[next(iter(v))] == 1}
        points, own = self._keys_in_shapes(points, own)
        points, own = self._boxes(points, own)
        self._marks(points, sure, own, groups)
        strokes, fills = [], []
        for s in own:
            if any(abs(e.x0 - s.box[0]) < 0.1 and abs(e.x1 - s.box[2]) < 0.1 and abs(e.y - s.y) < 0.1 for e in sure if e.line or e.patch):
                continue                                                                        # a sample of the legend
            if any(g[2] and _same(g[2], s.box, 0.6) for g in groups):
                continue                                                                        # its frame
            (strokes if s.fill is None else fills).append(s)
        patches = sum(len(s.subs) == 1 and len(s.subs[0]) == 4 and not s.rects for s in fills)
        if patches >= 20:                                # the surface of a 3D plot
            self.left["patch of a surface"] += len(fills)
            self.left["mark or line on a surface"] += len(self.marks) + len(strokes)
            self.marks, fills, strokes = [], [], []
        self._rects(fills, strokes)
        self._bands(fills)
        self._strokes(strokes, maybe)
        self._error_bars()
        self._without_a_bar()
        self._name()
        self._zero_lines()
        self._doubt_marks(maybe)
        # points printed as characters: one character over and over in the plot
        signs = collections.Counter(w[4] for w in runs if len(w[4]) == 1 and not w[6] and inside((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))
        for sign, n in signs.items():
            if n >= 4 and not re.fullmatch(r"[*†‡§]", sign):
                self.left["mark printed as a character"] += n
        dark = any(s.fill is not None and sum(s.fill) < 1.5 and s.alpha[1] > 0.5 and any(_inside(b, r, 1.5) for r in s.rects) for s in rest)
        dark = dark or any((i & pymupdf.Rect(b)).get_area() > 0.25 * pymupdf.Rect(b).get_area() for i in images)
        pale = sum(white(s.ink) and (s.w > 0.2 * (b[2] - b[0]) or s.h > 0.2 * (b[3] - b[1])) and any(len(q) >= 3 for q in s.subs) for s in own if s.kind == "s" and s.ink is not None) if dark else 0
        if pale:
            self.left["white line on a dark ground or an image"] += pale
        shown = [i for i in images if (i & pymupdf.Rect(b)).get_area() > 0.02 * pymupdf.Rect(b).get_area()]
        self.image = sum((i & pymupdf.Rect(b)).get_area() for i in shown) > 0.25 * pymupdf.Rect(b).get_area()
        if shown:
            self.left["image with data in it" if self.image else "small image"] += len(shown)

    def _keys_in_shapes(self, points, own):
        """(points, shapes) without the samples of a legend whose text is drawn as shapes: in a frame, a short level stroke, often with a mark on its middle, and right of it letters."""
        b = self.a.b
        # the dot of an i or a full stop among letters that are drawn as shapes: letters of its colour stand close at both sides, on one line
        glyphs = [s for s in own if s.kind == "f" and s.fill is not None and not white(s.fill) and 1.5 < s.h < 14 and 0.3 < s.w < 14]
        dots = []
        for m in points if len(glyphs) >= 3 else ():
            if m.size < 2.5 and m.s.fill is not None:
                line = [s for s in glyphs if s is not m.s and _close(s.fill, m.s.fill) and s.box[1] - 4 < m.y < s.box[3] + 1.5]
                if any(0 <= m.x - s.box[2] < 4 for s in line) and any(0 <= s.box[0] - m.x < 4 for s in line):
                    dots.append(m)
        if dots:
            self.left["dot of a letter that is drawn as a shape"] += len(dots)
            points = [m for m in points if not any(m is d for d in dots)]
        frames = [s for s in own if (s.rects or len(s.subs) == 1 and len(s.subs[0]) >= 5) and (s.fill is None or white(s.fill)) and _inside(s.box, b, 1) and s.h > 8 and s.w > 25 and s.w * s.h < 0.6 * (b[2] - b[0]) * (b[3] - b[1])]
        for f in frames:
            letters = [s for s in own if s.kind == "f" and s.fill is not None and not white(s.fill) and 1 < s.h < 14 and 0.4 < s.w < 14 and _inside(s.box, f.box)]
            keys = []
            for s in own:
                if s.kind == "s" and s.h < 0.05 and 6 <= s.w <= 45 and _inside(s.box, f.box):
                    text = [q for q in letters if abs(q.y - s.y) < 7 and q.box[0] > s.box[2]]
                    if len(text) >= 2 and 1 < min(q.box[0] for q in text) - s.box[2] < 16:
                        keys.append((s, [m for m in points if abs(m.x - (s.box[0] + s.box[2]) / 2) < 0.4 and abs(m.y - s.y) < 0.4]))
            if not keys:
                continue
            gone = {id(m) for _, ms in keys for m in ms}
            for _, ms in keys:
                for m in ms:
                    self.symbols.append({"label": None, "shape": m.shape, "colour": m.look[1], "center_pt": [round(m.x, 1), round(m.y, 1)]})
            drop = {id(s) for s, _ in keys} | {id(s) for s in letters} | {id(f)}
            points, own = [m for m in points if id(m) not in gone], [s for s in own if id(s) not in drop]
            self.left["legend whose text is drawn as shapes, so its names are not read"] += 1
        return points, own

    # ----- marks
    def _marks(self, points, sure, own, groups):
        ends = [(p, s.ink, q) for s in own if s.kind == "s" and s.ink is not None for q in s.subs if len(q) <= 6 for p in (q[0], q[-1])]

        def through(m, q):
            """Whether a straight stroke runs through the middle of a mark and on: an error bar, and no shaft that ends at it."""
            (ax, ay), (bx, by) = q[0], q[-1]
            n = math.dist(q[0], q[-1]) or 1
            x0, y0, x1, y1 = m.s.box
            if sum(x0 - 0.3 <= x <= x1 + 0.3 and y0 - 0.3 <= y <= y1 + 0.3 for x, y in (q[0], q[-1])) == 1 and n > 1.5 * m.size:
                return False                             # a shaft that runs up to the tip of its head
            t = ((m.x - ax) * (bx - ax) + (m.y - ay) * (by - ay)) / n
            return len(q) == 2 and abs((m.x - ax) * (by - ay) - (m.y - ay) * (bx - ax)) / n < 0.35 and 0.5 < t < n - 0.5
        count = collections.Counter(m.look for m in points)
        aside, clipped = 0, collections.Counter(m.look for m in points if m.s.home)
        clipped = {k: n >= 1 and count[k] - n > 3 for k, n in clipped.items()}                  # some programs cut only a few marks: then the others are data too
        corners = collections.defaultdict(list)
        samples = {(round(e.x0, 1), round(e.x1, 1), round(e.y, 1)) for g in groups for e in g[1] if e.line}
        for s in own:
            if s.kind == "s" and s.ink is not None and (s.home or not self.cut) and (round(s.box[0], 1), round(s.box[2], 1), round(s.y, 1)) not in samples and not (s.h < 0.05 and s.w <= 16):
                for q in s.subs:
                    if len(q) >= 3 or s.w > 3:
                        for p in q:
                            corners[(round(p[0]), round(p[1]))].append((*p, s.ink))
        on_line = lambda m: any(p[2] == m.look[1] and math.dist(p[:2], (m.x, m.y)) < 0.4 for i in (-1, 0, 1) for j in (-1, 0, 1) for p in corners.get((round(m.x) + i, round(m.y) + j), ()))
        strokes = [q for s in own if s.kind == "s" for q in s.subs if len(q) == 2]

        def boxed(m):
            """A box of a box plot that happens to be a square: a stroke crosses it from edge to edge."""
            x0, y0, x1, y1 = m.s.box
            cap = lambda p, q: any(math.dist(e, ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)) < 0.4 for s in strokes for e in s) \
                or math.dist((m.x, m.y), ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)) < 0.02          # the cap of an error bar as wide as the mark, or a stroke of the mark itself (gnuplot)
            return any(not cap(p, q) for p, q in strokes if abs(p[1] - q[1]) < 0.05 and y0 < p[1] < y1 and abs(min(p[0], q[0]) - x0) < 1 and abs(max(p[0], q[0]) - x1) < 1 or
                       abs(p[0] - q[0]) < 0.05 and x0 < p[0] < x1 and abs(min(p[1], q[1]) - y0) < 1 and abs(max(p[1], q[1]) - y1) < 1)
        # every box has its median; of the squares of a series only some are crossed, by the cap of another point's error bar
        squares_ = collections.defaultdict(list)
        for m in points:
            if m.look[0] == "square" and m.size > 5:
                squares_[m.look].append(m)
        boxes_ = {k for k, ms in squares_.items() if all(map(boxed, ms))}
        inner = {m.look for m in self.every if any(h[0] < m.x < h[2] and h[1] < m.y < h[3] for h in self.a.holes)}
        cut_here = any(s.home for s in own)
        total = collections.Counter(m.look for m in self.every)
        at_end = lambda m: any(c == m.look[1] and math.dist(p, (m.x, m.y)) < 0.9 * m.size and not through(m, q) for p, c, q in ends)
        # triangles that point in all directions, each at the end of a stroke in its colour, are heads of arrows, however many there are
        heads = {k for k in count if k[0].startswith("triangle") and k[0].endswith("turned") and all(at_end(m) for m in points if m.look == k)}
        for m in points:
            if m.look in boxes_:
                self.left["box of a box plot (its median, quartiles and whiskers)"] += 1
                continue
            e = next((e for e in sure if e.mark is m or e.mark and abs(e.mark.x - m.x) < 0.3 and abs(e.mark.y - m.y) < 0.3), None)
            # one entry has one symbol: of two marks a little apart at its place at least one is a point of the data, and which one is not certain
            two = False
            if e and (m.look != e.mark.look or any(o is not e.mark and o.look == e.mark.look and 0.02 < math.dist((o.x, o.y), (e.mark.x, e.mark.y)) < 0.45 for o in points)):
                m.note.append("this may be the symbol of a legend and not a point: two marks stand almost at one place beside its text")
                e, two = None, True
            if e:
                self.symbols.append({"label": e.label, "shape": m.shape, "colour": m.look[1], "center_pt": [round(m.x, 1), round(m.y, 1)]})
                continue
            if not two and m.s.home is None and any(g[0] and g[2] and any(e.x0 - 1 <= m.x <= e.x1 + 1 and abs(m.y - e.y) < 0.3 * e.h for e in g[1]) for g in groups):
                self.left["mark on a sample in the frame of a legend"] += 1
                continue
            near = next((g for g in groups if g[0] and self._beside_legend(m, g)), None)
            if near and near[2] and m.s.home is None and not two:
                self.left["mark in the column of symbols in a legend"] += 1
                self.symbols.append({"label": None, "shape": m.shape, "colour": m.look[1], "center_pt": [round(m.x, 1), round(m.y, 1)]})
                continue
            near = near or next((g for g in groups if not g[0] and len(g[1]) >= 2 and len({e.mark.look if e.mark else None for e in g[1]}) == len(g[1]) and self._beside_legend(m, g)), None)
            if near and not two and not on_line(m):
                m.note.append("this may be the symbol of a legend and not a point: it stands in one column with the symbols of a legend")
            if self.cut_marks and m.s.home is None and not on_line(m) and not clipped.get(m.look):
                m.note.append("this mark is not cut to the plot area as the others are, so it may belong to another plot or be an annotation")
            if m.look[0].startswith("triangle") and m.s.fill is not None and (count[m.look] <= 3 or m.look in heads) and at_end(m) \
                    and (m.look[0].endswith("turned") or not on_line(m)) and self._arrow(m, points, on_line):
                self.heads.append({"colour": m.look[1], "center_pt": [round(m.x, 1), round(m.y, 1)]})
                continue
            if m.s.home is None and m.look in inner and cut_here:
                m.note.append("this mark is not cut to the plot area as the rest is, and looks like those of the inset: it may belong to that")
            if m.s.home is None and count[m.look] <= 2 and total[m.look] >= 10 + count[m.look] and not on_line(m):
                m.note.append("the other marks of this look stand in another plot, so it may belong to that")
            m.turn = on_line(m)
            self.marks.append(m)
        if aside:
            self.left["mark drawn outside the clip of the data"] += aside
        looks = collections.Counter(m.look for m in self.marks)
        for look, n in looks.items():
            size = float(np.median([m.size for m in self.marks if m.look == look])) if n >= 5 and look[0] in ("plus", "cross", "star") else 0
            for m in self.marks if size else ():
                if m.look == look and abs(m.size - size) > 0.15 * size:
                    m.note.append("this mark has another size than the others of its kind, so it may be made of other strokes that cross here")
        for m in self.marks:
            if not m.sure:
                m.note.append("which point of this triangle marks the value is not certain")
            if looks[m.look] <= 2 and not on_line(m) and ("mark", m.look) not in self.looks and (len(looks) == 1 or looks[m.look] == 1):
                m.note.append("nothing else in the plot looks like this mark, so it may be an annotation")

    @staticmethod
    def _beside_legend(m, g):
        """Whether mark m stands exactly in the column of legend g's samples: in its frame, or as the next in the row of entries."""
        es = g[1]
        mids = [(e.mark.x if e.mark else (e.x0 + e.x1) / 2) for e in es]
        if min(abs(m.x - x) for x in mids) > 0.6:
            return False
        if g[2]:
            return g[2][0] < m.x < g[2][2] and g[2][1] < m.y < g[2][3] and (m.s.home is None and all(e.home is None for e in es) or all(abs(m.y - e.y) > 0.55 * e.h for e in es))
        ys = sorted(e.y for e in es)
        step = min((q - p for p, q in zip(ys, ys[1:])), default=1.4 * es[0].h)
        off = min(abs(m.y - y) for y in (ys[0] - step, ys[-1] + step, *(e.y for e in es if e.mark is None), *((p + q) / 2 for p, q in zip(ys, ys[1:]) if q - p > 1.6 * step)))
        return off < 0.8 + (0.4 * step if len(ys) == 1 else 0)

    def _arrow(self, m, points, on_line):
        same = [o for o in points if o.look[1] == m.look[1] and o.look[0].startswith("triangle")]
        return m.look[0].endswith("turned") or len({o.look[0] for o in same}) > 1 or len(same) == 1

    # ----- filled and open rectangles
    def _rects(self, fills, strokes):
        b, a = self.a.b, self.a
        W, H = b[2] - b[0], b[3] - b[1]
        rects, seen, covered = [], set(), []
        filled = collections.defaultdict(list)
        for s in fills:
            for r in s.rects:
                filled[round(r[0])].append(r)
        for s in [*fills, *(s for s in strokes if s.rects and len(s.rects) == len(s.subs))]:
            for r in s.rects:
                if r[2] - r[0] < 0.4 or white(s.fill) and s.ink is None or r[2] - r[0] < 1.3 and r[3] - r[1] > 0.97 * H or r[3] - r[1] < 0.05:
                    continue
                if r[2] < b[0] - 1 or r[0] > b[2] + 1 or r[3] < b[1] - 1 or r[1] > b[3] + 1:
                    continue
                if r[2] - r[0] > 0.97 * W and r[3] - r[1] > 0.97 * H:
                    continue                              # the ground of the plot
                key = tuple(round(v, 1) for v in r)
                if key in seen or s.fill is None and any(max(abs(u - v) for u, v in zip(r, q[:4])) < 0.15 for k in (-1, 0, 1) for q in filled[round(r[0]) + k]):
                    if key in seen and s.fill is not None and s.n not in {q[4].n for q in rects if tuple(round(v, 1) for v in q[:4]) == key}:
                        covered.append((*r, s))
                    continue                              # the outline of a bar that has its filling: one bar, in the colour of the filling
                seen.add(key)
                rects.append((*r, s))
        squares = [m for m in self.marks if m.look[0] == "square" and m.s.rects]
        shaded = [r for r in rects if r[2] - r[0] > 0.97 * W or r[3] - r[1] > 0.97 * H]
        # a bar as high as the plot stands among others of its colour and width, on the same line
        alike = lambda r, o, k: o[4].fill == r[4].fill and o[4].ink == r[4].ink and abs(o[k + 2] - o[k] - r[k + 2] + r[k]) < 0.1 and min(abs(o[1 - k] - r[1 - k]), abs(o[3 - k] - r[3 - k])) < 0.3
        shaded = [r for r in shaded if not any(sum(alike(r, o, k) for o in rects if o not in shaded) >= 2 for k in (0, 1))]
        rects = [r for r in rects if r not in shaded]
        if shaded:
            self.left["shaded stripe across the plot"] += len(shaded)
        self.rect_shapes = {id(r[4]) for r in rects + shaded}
        cells = rects + [(*m.s.rects[0], m.s) for m in squares]
        if heat_map(cells):
            self.left["cell of a heat map"] += len(cells)
            self.marks = [m for m in self.marks if not any(m is q for q in squares)]
            return
        if len(rects) + len(squares) >= 2:
            every = rects + [(*m.s.rects[0], m.s) for m in squares]
            got, _ = bars_of(every, b, a.fit["x"], a.fit["y"])
            level = got and got[0]["level"]
            # squares of one size are marks, also when some of them stand on the axis
            if got and not rects and np.ptp([q["rect"][2] - q["rect"][0] for q in got]) < 0.3 and np.ptp([q["rect"][3] - q["rect"][1] for q in got]) < 0.3:
                got = []
            if got:
                for q in got:
                    q["at"] = (q["rect"][1] + q["rect"][3]) / 2 if level else (q["rect"][0] + q["rect"][2]) / 2
                    q["note"], q["series"], q["err"], q["category"] = [], None, None, None
                used = {q["rect"] for q in got}
                for q in got:                        # a filling as wide as it is high was taken for a mark: the outline around it is not the bar's colour
                    if q["s"].fill is None:
                        q["s"] = next((m.ground for m in squares if m.s is q["s"] and m.ground), q["s"])
                self.bars = got
                self._whole_bars()
                self._layers(covered)
                # a bar of value 0 has no height: it lies on the axis of the bars, in the colour and the width of one of them
                i, seen = 0 if level else 1, set()
                for s in fills:
                    high = s.box[i + 2] - s.box[i]                     # a very small value has a height, and it is kept: only a rectangle without any is a zero
                    if s.fill is None or white(s.fill) or high >= 0.05:
                        continue
                    side, place = (s.box[1 - i], s.box[3 - i]), round(s.box[1 - i], 1)
                    like = next((q for q in got if q["stands"] and q["s"].fill == s.fill and q["s"].ink == s.ink and min(abs(q["from"] - s.box[i]), abs(q["from"] - s.box[i + 2])) < 0.06
                                 and abs(q["rect"][3 - i] - q["rect"][1 - i] - side[1] + side[0]) < 0.1), None)
                    if like and place not in seen and not any(min(q["rect"][3 - i], side[1]) - max(q["rect"][1 - i], side[0]) > 0.2 for q in got):
                        seen.add(place)
                        self.rect_shapes.add(id(s))
                        near, far = (s.box[i], s.box[i + 2]) if abs(like["from"] - s.box[i]) <= abs(like["from"] - s.box[i + 2]) else (s.box[i + 2], s.box[i])
                        self.bars.append({**like, "from": near, "to": far, "rect": tuple(s.box), "s": s, "at": sum(side) / 2, "note": [], "series": None, "err": None, "category": None})
                got = self.bars
                self.marks = [m for m in self.marks if not (m.look[0] == "square" and m.s.rects and m.s.rects[0] in used)]
                # a shadow: bars of one colour that are those of another colour, all moved by the same small step both ways
                by = collections.defaultdict(list)
                for q in got:
                    by[(q["s"].fill, q["s"].ink)].append(q)
                for one in by.values():
                    for two in by.values():
                        if one is not two and len(one) == len(two) >= 2 and all(q["s"].n < p["s"].n for q, p in zip(one, two)):
                            step = [tuple(u - v for u, v in zip(q["rect"], p["rect"])) for q, p in zip(sorted(one, key=lambda q: q["rect"]), sorted(two, key=lambda q: q["rect"]))]
                            dx, dy = step[0][2], step[0][1]
                            if 0.3 < abs(dx) < 8 and 0.3 < abs(dy) < 8 and all(abs(u[2] - dx) < 0.1 and abs(u[1] - dy) < 0.1 for u in step):
                                self.bars = [q for q in self.bars if not any(q is o for o in one)]
                                self.left["bar that is the shadow of another"] += len(one)
                rects = [r for r in rects if r[:4] not in used]
        if rects:
            self.left["rectangle standing on no axis"] += len(rects)

    def _layers(self, covered):
        """Bars of one colour that stand over each other in one column are parts of different series: 2611.34722 stacks 13 parts in ten colours. A path that draws a bar in many columns is one
        layer. Bars that are drawn one by one are told apart by the order in their column, when each column has as many. Nothing here says which layer has which name."""
        alike = collections.defaultdict(list)
        for q in self.bars:
            alike[q["s"].fill, q["s"].ink, q["level"]].append(q)
        shapes_ = {}
        for (fill, ink_, level), bars in alike.items():
            column = lambda q: round(q["rect"][1 if level else 0] * 2)
            columns, paths = collections.defaultdict(list), collections.defaultdict(list)
            for q in sorted(bars, key=lambda q: q["s"].n):
                columns[column(q)].append(q), paths[q["s"].n].append(q)
            for n, qs in paths.items():
                if len(qs) >= 3:
                    shapes_[n] = qs
            if max(map(len, columns.values())) < 2:
                continue
            whole = all(len(qs) >= 3 and len({column(q) for q in qs}) == len(qs) for qs in paths.values())
            if whole:
                groups, certain = [paths[n] for n in sorted(paths)], True
            elif len({len(qs) for qs in columns.values()}) == 1 and len(columns) >= 2:
                groups, certain = [list(qs) for qs in zip(*columns.values())], False
            else:
                for q in bars:
                    q["note"].append("bars of this colour stand over each other in some columns, and which of them belong together is not known")
                continue
            for k, qs in enumerate(groups):
                for q in qs:
                    q["layer"] = (k + 1, len(groups), certain)
        # the rectangles of such a path that are no bar here: without any height, or exactly under a bar of another path
        flat = sum(max(0, len(qs[0]["s"].subs) - len(qs) - sum(r[4].n == n for r in covered)) for n, qs in shapes_.items())
        if flat:
            self.left["bar without a height that can be seen (0, or nearly)"] += flat
        if covered:
            self.left["bar exactly under another one"] += len(covered)

    def _whole_bars(self):
        """An outline that is drawn on its own around a filling makes one bar with it."""
        place = lambda q: (round(q["at"]), round((q["rect"][3] - q["rect"][1]) if q["level"] else (q["rect"][2] - q["rect"][0])))
        near = lambda q, p: abs(q["at"] - p["at"]) < 0.3 and abs(place(q)[1] - place(p)[1]) <= 1
        out = list(self.bars)
        for q in out:                                # a clip in the form of the bar, of which the tiles that could be read fill only a part
            i = 0 if q["level"] else 1
            for c in q["s"].clips[-1:]:
                if abs(c[1 - i] - q["rect"][1 - i]) < 0.1 and abs(c[3 - i] - q["rect"][3 - i]) < 0.1 and max(abs(c[i] - q["rect"][i]), abs(c[i + 2] - q["rect"][i + 2])) > 1.05:
                    q["to"], q["rect"] = c[i] if abs(c[i + 2] - q["from"]) < abs(c[i] - q["from"]) else c[i + 2], tuple(c)
        for r in [q for q in out if q["s"].fill is None]:
            i = 0 if r["level"] else 1
            for q in out:
                if q["s"].fill is not None and near(q, r) and (abs(q["rect"][i] - r["rect"][i]) < 0.6 or abs(q["rect"][i + 2] - r["rect"][i + 2]) < 0.6):
                    if abs(q["rect"][i] - r["rect"][i]) > 0.6 or abs(q["rect"][i + 2] - r["rect"][i + 2]) > 0.6:
                        q["note"].append("the filling and the outline of this bar end at different places")
                        r["note"].append("the filling and the outline of this bar end at different places")
                    else:
                        out = [o for o in out if o is not r]
                    break
        self.bars = out

    # ----- filled areas
    def _bands(self, fills):
        for s in fills:
            if id(s) in self.rect_shapes or white(s.fill) or s.rects and len(s.rects) == len(s.subs):
                continue
            if s.w < 1.3 or s.h < 1.3:
                self.left["speck or thin filled shape"] += 1
                continue
            why = "filled shape"
            if len(s.subs) == 1 and not s.curved[0]:
                pts, why = band_of(s)
                if pts:
                    self.bands.append({"s": s, "pts": pts, "series": None})
                    continue
            self.left[why] += 1

    # ----- strokes
    def _strokes(self, strokes, maybe):
        a, b = self.a, self.a.b
        W, H = b[2] - b[0], b[3] - b[1]
        ticks = {k: [*a.ticks[k][0], *a.ticks[k][1], *((t["pos"] for t in a.fit[k]["ticks"]) if a.fit[k] else ())] for k in "xy"}
        at_tick = lambda p, k: any(abs(p - t) < 0.4 for t in ticks[k])
        pieces = []
        for s in _joined([s for s in strokes if not (s.flat and s.home)]):
            if len(s.subs) >= 4 and all(len(q) == 2 for q in s.subs) and not any(s.curved):
                turns = [math.degrees(math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0])) % 180 for q in s.subs]
                if min(abs(t - r) for t in turns for r in (0, 90, 180)) > 5 and len({round(t) for t in turns}) <= 2:
                    self.left["shape filled with a pattern"] += 1                 # the lines of a hatched form, on their own
                    continue
            if white(s.ink) or s.rects and len(s.rects) == len(s.subs) and id(s) in getattr(self, "rect_shapes", ()) or s.alpha[0] == 0:
                continue
            for pts, curved, closed in zip(s.subs, s.curved, s.closed):
                pts = [p for k, p in enumerate(pts) if k == 0 or math.dist(p, pts[k - 1]) > 1e-3]
                if len(pts) >= 2:
                    pieces.append((s, pts, curved, closed))
        level = lambda p: all(abs(q[1] - p[0][1]) < 0.02 for q in p)
        upright = lambda p: all(abs(q[0] - p[0][0]) < 0.02 for q in p)
        ext = lambda p, k: (min(q[k] for q in p), max(q[k] for q in p))
        look = lambda s: (s.ink, s.dash, s.width)
        # grid lines share one look; most of them stand at tick marks, or there are many of them
        across, ways = collections.defaultdict(list), collections.defaultdict(set)
        for s, p, c, z in pieces:
            if level(p) and len({round(q[0], 1) for q in p}) == 2 and ext(p, 0)[1] - ext(p, 0)[0] >= 0.9 * W:
                ways[look(s)].add(("level", round(p[0][1])))
                across[look(s)].append(at_tick(p[0][1], "y") or abs(p[0][1] - b[1]) < 1 or abs(p[0][1] - b[3]) < 1)
            if upright(p) and ext(p, 1)[1] - ext(p, 1)[0] >= 0.9 * H:
                ways[look(s)].add(("upright", round(p[0][0])))
                across[look(s)].append(at_tick(p[0][0], "x") or abs(p[0][0] - b[0]) < 1 or abs(p[0][0] - b[2]) < 1)
        named = {k[1:] for k in self.looks if k[0] == "line"}
        plain = lambda s: _line_look(s)[1:]
        for s, p, c, z in pieces:                        # the piece of a grid line that a legend leaves
            if look(s) in ways and len(p) == 2 and level(p) and ext(p, 0)[1] - ext(p, 0)[0] >= 0.25 * W and min(abs(ext(p, 0)[0] - b[0]), abs(ext(p, 0)[1] - b[2])) < 1:
                ways[look(s)].add(("level", round(p[0][1])))
            elif look(s) in ways and len(p) == 2 and upright(p) and ext(p, 1)[1] - ext(p, 1)[0] >= 0.25 * H and min(abs(ext(p, 1)[0] - b[1]), abs(ext(p, 1)[1] - b[3])) < 1:
                ways[look(s)].add(("upright", round(p[0][0])))

        def is_grid(k):
            """Lines of one look are a grid when they stand at (nearly) all numbers of an axis, or are many and even; two or three thresholds are not."""
            def share(along, way):
                mine = {p for w, p in ways[k] if w == way}
                sets = [[t["pos"] for t in a.fit[along]["ticks"]]] if a.fit[along] else []
                sets += [a.ticks[along][0].major()[0]] if isinstance(a.ticks[along][0], Ticks) else []              # a logarithmic axis can have one long mark
                return max((sum(any(abs(t - p) < 1 for p in mine) for t in q) / len(q) for q in sets if q), default=float(bool(mine)))

            def even(way):
                mine = sorted(p for w, p in ways[k] if w == way)
                return len(mine) >= 5 and np.ptp(np.diff(mine)) <= 0.1 * np.diff(mine).mean() + 1
            return max(share("x", "upright"), share("y", "level")) >= 0.6 or even("upright") or even("level")
        grid = {k for k in across if is_grid(k)}
        stems, caps, small, level_bars, self.shafts, flats = [], [], [], [], [], []
        ticks_len = float(np.median([n for k in "xy" if isinstance(a.ticks[k][0], Ticks) for n in a.ticks[k][0].long.values()] or [4]))
        samples = [e for e in maybe if e.line]
        tips = collections.defaultdict(list)                  # the ends of upright strokes
        for s, p, curved, closed in pieces:
            if len(p) == 2 and upright(p):
                for x, y in p:
                    for k in (-1, 0, 1):
                        tips[round(x) + k].append((x, y))
        def gapped(s):
            """Whether the pieces of one path follow each other from left to right with room between them: a line with missing points."""
            subs = [q for q in s.subs if len(q) >= 2]
            if len(subs) < 2 or any(s.closed) or any(s.curved) or s.parts > 1 or s.dash not in (None, "[] 0") and max(map(len, subs)) < 3:
                return False
            if any(v[0] < u[0] - 0.02 for q in subs for u, v in zip(q, q[1:])) or any(q[-1][0] - q[0][0] < 0.3 for q in subs):
                return False
            if len({round(y, 1) for q in subs for _, y in q}) < 2:           # one level: dashes, or a line that something interrupts
                return False
            return all(q[0][0] > p[-1][0] + 0.3 for p, q in zip(subs, subs[1:]))
        gaps = {id(s) for s in {id(s): s for s, *_ in pieces}.values() if gapped(s)}
        capping = collections.defaultdict(list)               # short upright strokes by the place of their middle
        for s, p, curved, closed in pieces:
            if len(p) == 2 and upright(p) and abs(p[0][1] - p[1][1]) <= 14:
                capping[round(p[0][0])].append((p[0][0], (p[0][1] + p[1][1]) / 2, abs(p[0][1] - p[1][1]), s.ink))
        ends_in_caps = lambda s, p: all(any(ink == s.ink and abs(x - e[0]) < 0.4 and abs(y - e[1]) < 0.4 for k in (-1, 0, 1) for x, y, _, ink in capping.get(round(e[0]) + k, ())) for e in (p[0], p[-1]))
        for s, p, curved, closed in pieces:
            aside = self.cut and s.home is None
            if id(s) in gaps and not aside and not (look(s) in grid):
                self._line(s, p)
                continue
            x0, x1 = ext(p, 0)
            y0, y1 = ext(p, 1)
            if curved:
                if closed or len(p) < 4 or max(x1 - x0, y1 - y0) < 14 or aside:
                    if len(p) <= 3 and not closed:
                        self.shafts.append((s, p))
                    self.left["curve" if max(x1 - x0, y1 - y0) >= 14 else "small curved stroke"] += 1
                    continue
            elif level(p) or upright(p):
                flat = level(p)
                n = len({round(q[0 if flat else 1], 1) for q in p})
                if flat and x1 - x0 <= max(16, 0.35 * W) and any(abs((x0 + x1) / 2 - x) < 0.3 and abs(p[0][1] - y) < 0.3 for x, y in tips.get(round((x0 + x1) / 2), ())):
                    caps.append((p[0][1], x0, x1, s))
                    flats.append((p[0][1], x0, x1, s, None))
                    continue
                if n == 2 and flat and not closed and not aside and x1 - x0 < 0.9 * W and ends_in_caps(s, p):
                    flats.append((p[0][1], x0, x1, s, "level error bar"))                      # a cap at each end: the interval of a point, however long, also in the look of a line that the legend names
                    level_bars.append((x0, x1, p[0][1]))
                    continue
                if n >= 3 and flat and s.parts > 1 and min(abs(p[0][1] - b[1]), abs(p[0][1] - b[3])) < 1.2:
                    self.left["straight stroke"] += 1                                           # empty bars side by side look like this
                    continue
                if n >= 3 and flat and x1 - x0 <= 65 and any(abs(e.y - p[0][1]) < 0.3 and abs(e.x0 - x0) < 0.3 for e in samples):
                    self.left["short line with a text beside it"] += 1
                    continue
                if n >= 3 and flat and not closed and not aside:
                    self._line(s, p)
                    continue
                if n >= 5 and not flat and not closed and not aside and y1 - y0 >= 0.3 * H and look(s) not in grid:
                    self._line(s, p)                                                            # a profile that is constant over its many points; a program draws a reference line with two
                    continue
                span, full, pos = (x1 - x0, W, p[0][1]) if flat else (y1 - y0, H, p[0][0])
                edges = (b[1], b[3]) if flat else (b[0], b[2])
                on_edge = min(abs(pos - e) for e in edges) < 1.2
                if look(s) in grid and (span >= 0.85 * full or at_tick(pos, "y" if flat else "x")):
                    continue
                if span >= 0.96 * full and min(s.ink) > 0.8:
                    continue                                                                    # the pale line at zero that Plotly draws under the data
                is_named = plain(s) in named
                grey = max(s.ink) - min(s.ink) < 0.1
                if (max(y0, y1) <= b[1] + 0.3 or min(y0, y1) >= b[3] - 0.3) if not flat else (x1 <= b[0] + 0.3 or x0 >= b[2] - 0.3):
                    continue                                                                    # a tick mark that points away from the plot
                if on_edge and not flat and span < 0.85 * full and not (grey and min(abs(y0 - b[1]), abs(y1 - b[3])) < 1.3) and not aside:
                    stems.append((pos, y0, y1, s))                                              # the error bar of a point on the edge
                    continue
                if on_edge and not (is_named and flat and span >= 0.3 * full and s.home):
                    continue                                                                    # an axis line
                ends = (x0, x1) if flat else (y0, y1)
                touch = min(abs(ends[0] - e) for e in ((b[0], b[2]) if flat else (b[1], b[3]))) < 1.3 or min(abs(ends[1] - e) for e in ((b[0], b[2]) if flat else (b[1], b[3]))) < 1.3
                if span <= 12 and touch and at_tick(pos, "y" if flat else "x") and s.home is None:
                    mine = [m for m in self.marks if m.look[1] == s.ink and abs((m.y if flat else m.x) - pos) < 0.3 and ends[0] - 0.1 <= (m.x if flat else m.y) <= ends[1] + 0.1]
                    if mine and not grey:                # in the colour of a mark that it runs through: its error bar, which ends on the axis at a tick mark by chance
                        (flats if flat else stems).append((pos, *ends, s, None) if flat else (pos, *ends, s))
                    elif mine and any(e[1] - e[0] > 1.5 * max(ticks_len, 0.1) for e in (ends,)):
                        for m in mine:
                            m.note.append("a stroke at a tick mark runs through this point, perhaps its error bar, and was not measured")
                    continue                                                                    # a tick mark
                if flat and any(abs(e.y - pos) < 0.3 and abs(e.x0 - x0) < 0.3 for e in samples):
                    self.left["short line with a text beside it"] += 1
                    continue
                if flat and span <= 16:
                    flats.append((pos, x0, x1, s, None))
                    caps.append((pos, x0, x1, s))
                    continue
                if span >= 0.96 * full:
                    if aside:
                        self.left["straight line across the plot"] += 1
                    elif flat and is_named:
                        self._line(s, p)
                    elif not flat and any(m.look[1] == s.ink and abs(m.x - pos) < 0.3 for m in self.marks):
                        stems.append((pos, y0, y1, s))                                          # the stem of a mark
                    else:
                        self.levels.append({"s": s, "level": flat, "pos": pos})
                    continue
                if not flat and not aside:
                    stems.append((pos, y0, y1, s))
                elif aside or len({round(q[0]) for q in p}) < 2:
                    self.left["straight stroke"] += 1
                elif flat and n == 2 and any(x0 + 0.5 < m.x < x1 - 0.5 and abs(m.y - pos) < 0.4 for m in self.marks):
                    flats.append((pos, x0, x1, s, "level error bar"))
                    level_bars.append((x0, x1, pos))
                elif flat and n == 2 and span < 0.6 * full and (span < 0.3 * full and not is_named or any(o.ink == s.ink and len(q) >= 3 and any(
                        min(u[0], v[0]) - 0.3 <= x <= max(u[0], v[0]) + 0.3 and u[0] != v[0] and abs(u[1] + (v[1] - u[1]) * (x - u[0]) / (v[0] - u[0]) - pos) < 0.3
                        for x in (x0, x1) for u, v in zip(q, q[1:])) for o, q, _, _ in pieces)):
                    flats.append((pos, x0, x1, s, "short level stroke"))                        # a line that leads to a label, a median, a bracket
                else:
                    self._line(s, p, None if is_named or n > 2 else "this is one straight stroke, and nothing shows whether it is data")
                continue
            elif max(x1 - x0, y1 - y0) < 14 and len(p) <= 4:
                if len(p) >= 3 and s.parts == 1 and not closed and any(len(q) >= 5 and math.dist(q[0], q[-1]) > 14 for q in s.subs):
                    self._line(s, p)                     # a contour is cut where its label stands: a short piece of it is no arrow
                    continue
                small.append((s, p))
                continue
            if closed and s.kind == "s":
                if self._frame(s, p + p[:1], pieces):
                    continue
                if not any(max(abs(u - v) for u, v in zip(q["rect"], s.box)) < 0.6 for q in self.bars):          # the outline of a bar that is measured is not missing
                    self.left["closed outline"] += 1
                continue
            turns = [(abs(q[0] - r[0]), abs(q[1] - r[1])) for q, r in zip(p, p[1:])]
            main = max(range(len(turns)), key=lambda k: max(turns[k])) if len(p) <= 4 else 0
            if 3 <= len(p) <= 4 and all(min(d) < 0.05 for d in turns) and all(max(d) <= 10 for k, d in enumerate(turns) if k != main) and (
                    turns[main][0] >= 0.85 * W and min(abs(p[main][1] - b[1]), abs(p[main][1] - b[3])) < 1.2 or turns[main][1] >= 0.85 * H and min(abs(p[main][0] - b[0]), abs(p[main][0] - b[2])) < 1.2):
                self.frames.append({"stroke": s.ink, "points_pt": [[round(q[0], 1), round(q[1], 1)] for q in p]})       # D3 draws an axis with its end ticks in one go
                continue
            if self._frame(s, p, pieces):
                self.frames.append({"stroke": s.ink, "points_pt": [[round(q[0], 1), round(q[1], 1)] for q in p]})
                continue
            if len(p) == 4 and abs(p[0][0] - p[1][0]) < 0.05 and abs(p[1][1] - p[2][1]) < 0.05 and abs(p[2][0] - p[3][0]) < 0.05 and (p[0][1] - p[1][1]) * (p[3][1] - p[2][1]) > 0 \
                    and max(abs(p[0][1] - p[1][1]), abs(p[3][1] - p[2][1])) <= max(12, 0.12 * H):
                self.left["bracket"] += 1
                continue
            if aside:
                if len(p) == 2:
                    self.shafts.append((s, p))
                self.left["stroke drawn outside the clip of the data"] += 1
                continue
            if len(p) == 2 and max(x1 - x0, y1 - y0) < 0.15 * max(W, H) and plain(s) not in named:
                same = [q for o, q, _, _ in pieces if o is not s and len(q) >= 3 and o.home == s.home and (o.dash, o.width) == (s.dash, s.width)]
                if s.home and len(same) >= 2 and math.dist(*p) > 12:
                    self._line(s, p, "a short straight stroke that is drawn as the lines of the plot are: a series of two points, or a line that leads to something")
                else:
                    self.left["short straight stroke"] += 1
                continue
            if len(p) == 2:
                if s.dash not in (None, "[] 0") and plain(s) in named or self.cut or plain(s) in named:
                    self._line(s, p, None)
                else:
                    self.shafts.append((s, p))
                    self._line(s, p, "this is one straight stroke, and nothing shows whether it is data")
                continue
            self._line(s, p)
        # the outline of bars, drawn on its own, has all its corners at corners of bars
        spots = {(round(x), round(y)) for q in self.bars for x in (q["rect"][0], q["rect"][2]) for y in (q["rect"][1], q["rect"][3])}
        near = lambda p: any((round(p[0]) + i, round(p[1]) + j) in spots for i in (-1, 0, 1) for j in (-1, 0, 1))
        if spots:
            feet, inks = [q["from"] for q in self.bars if q["stands"]], {c for q in self.bars for c in (q["s"].fill, q["s"].ink)}
            # what runs along the foot of the bars in their colour is the outline of empty ones
            self.lines = [l for l in self.lines if not (feet and l["s"].ink in inks and all(abs(q[1] - feet[0]) < 0.6 for q in l["pts"]))]
            self.lines = [l for l in self.lines if sum(map(near, l["pts"])) < (0.9 if len(l["pts"]) > 9 else 1) * len(l["pts"]) or len({round(q[1], 1) for q in l["pts"]}) < 2]
        # a wider line under another one with the same points is its rim
        for l in list(self.lines):
            if any(o is not l and o["s"].n > l["s"].n and o["s"].width < l["s"].width and len(o["pts"]) == len(l["pts"]) and all(math.dist(p, q) < 0.05 for p, q in zip(o["pts"], l["pts"])) for o in self.lines):
                self.lines = [o for o in self.lines if o is not l]
                self.left["line under another one with the same points"] += 1
        for l in self.lines:                         # two lines with the same points: only one can be seen
            if any(o is not l and len(o["pts"]) == len(l["pts"]) and all(math.dist(p, q) < 0.02 for p, q in zip(o["pts"], l["pts"])) for o in self.lines):
                l["note"].append("another line lies exactly over or under this one")
        # strokes from mark to mark that stop short of them
        by = collections.defaultdict(list)
        for l in self.lines:
            if len(l["pts"]) == 2:
                by[(l["s"].ink, l["s"].dash, l["s"].width)].append(l)
        for look_, ls in by.items():
            spots_ = [(m.x, m.y) for m in self.marks if m.look[1] == look_[0]]

            def between(l):
                a, b_ = l["pts"]
                n = math.dist(a, b_) or 1
                u = ((b_[0] - a[0]) / n, (b_[1] - a[1]) / n)

                def ahead(p, sign):
                    return any(0.8 < (q := ((x - p[0]) * u[0] + (y - p[1]) * u[1]) * sign) < 16 and abs((x - p[0]) * u[1] - (y - p[1]) * u[0]) < 0.6 for x, y in spots_)
                return ahead(b_, 1) and ahead(a, -1)
            chain = [abs(p["pts"][1][0] - q["pts"][0][0]) < 20 and abs(p["pts"][1][1] - q["pts"][0][1]) < 20 and math.dist(p["pts"][1], q["pts"][0]) > 0.8 for p, q in zip(ls, ls[1:])]
            if not (len(ls) >= 4 and sum(chain) >= 0.8 * len(chain)):
                ls = [l for l in ls if between(l)]
            if ls:
                self.lines = [l for l in self.lines if not any(l is o for o in ls)]
                self.left["stroke between two marks"] += len(ls)
        # a step line that leaves the plot and comes back is cut into upright pieces
        for q in [q for q in self.levels if not q["level"]]:
            if any(look(l["s"]) == look(q["s"]) and any(abs(u[0] - v[0]) < 0.02 and abs(u[1] - v[1]) > 1 for u, v in zip(l["pts"], l["pts"][1:])) for l in self.lines):
                self.levels = [o for o in self.levels if o is not q]
                self.left["upright piece of a line that leaves the plot"] += 1
        # a line over the full height that looks like the stems of other marks: its own mark lies out of sight
        for q in [q for q in self.levels if not q["level"]]:
            if sum(look(st[3]) == look(q["s"]) for st in stems) >= 3:
                self.levels = [o for o in self.levels if o is not q]
                stems.append((q["pos"], b[1], b[3], q["s"]))
        self._arrowheads(small)
        self.flats = flats
        self.caps = caps                                  # the caps of level error bars are upright
        self.stems = [st for st in stems if not any(min(abs(st[0] - x) for x in q[:2]) < 0.3 and abs((st[1] + st[2]) / 2 - q[2]) < 0.4 for q in level_bars)]

    def _arrowheads(self, small):
        """Small open angles are the heads of arrows; the stroke that ends in one is its shaft."""
        for s, p in small:
            tip = p[len(p) // 2]
            if len(p) == 3 and not s.closed[0]:
                self.heads.append({"colour": s.ink, "center_pt": [round(tip[0], 1), round(tip[1], 1)]})
            else:
                self.left["small stroke"] += 1
        gone = [h["center_pt"] for h in self.heads]
        keep = []
        for l in self.lines:
            if len(l["pts"]) == 2 and any(h["colour"] == l["s"].ink and min(math.dist(q, h["center_pt"]) for q in l["pts"]) < 7 for h in self.heads):
                continue
            keep.append(l)
        self.lines = keep
        return gone

    def _frame(self, s, p, pieces):
        """A stroke along the edges of the plot area that turns a corner is its frame, unless another stroke draws the axes."""
        b = self.a.b
        near = lambda v, e: abs(v - e) < 1.2
        legs = []
        for q, r in zip(p, p[1:]):
            if near(q[0], r[0]) and abs(q[0] - r[0]) < 0.05 and (near(q[0], b[0]) or near(q[0], b[2])):
                legs.append("v")
            elif abs(q[1] - r[1]) < 0.05 and (near(q[1], b[1]) or near(q[1], b[3])):
                legs.append("h")
            else:
                return False
        if set(legs) != {"v", "h"}:
            return False
        long = lambda q, r: abs(q[1] - r[1]) >= 0.9 * (b[3] - b[1]) or abs(q[0] - r[0]) >= 0.9 * (b[2] - b[0])
        if len(legs) <= 4 and not all(long(q, r) for q, r in zip(p, p[1:])):
            return False
        if self.frames:
            return False                                      # the frame is drawn already
        pale = lambda o: o.width < 0.9 * s.width and sum(o.ink) > sum(s.ink) + 0.3
        for o, q, _, _ in pieces:
            if o is s or pale(o):
                continue
            if all(near(r[0], b[0]) for r in q) and abs(q[0][1] - q[-1][1]) >= 0.9 * (b[3] - b[1]) or all(near(r[1], b[3]) for r in q) and abs(q[0][0] - q[-1][0]) >= 0.9 * (b[2] - b[0]):
                return False
        return True

    def _line(self, s, p, note=None):
        b = self.a.b
        keep = [q for q in p if (b[0] - ON <= q[0] <= b[2] + ON and b[1] - ON <= q[1] <= b[3] + ON if s.home else self.inside(*q))]
        if len(keep) < len(p) and len(keep) >= 2:             # its points inside are all there; the piece from the last one to the edge is not
            self.left["line that goes on outside the plot"] += 1
        if len(keep) < 2:
            if keep or min(q[0] for q in p) < b[2] and max(q[0] for q in p) > b[0] and min(q[1] for q in p) < b[3] and max(q[1] for q in p) > b[1]:
                self.left["line with less than two points in the plot"] += 1
            return
        flat = all(abs(q[1] - keep[0][1]) < 0.02 for q in keep)
        edge = lambda q: min(abs(q[0] - b[0]), abs(q[0] - b[2])) < 0.3 or min(abs(q[1] - b[1]), abs(q[1] - b[3])) < 0.3
        on = {(round(m.x, 1), round(m.y, 1)) for m in self.marks}
        cut = [] if flat else [k for k, q in enumerate(keep) if edge(q) and not any(abs(q[0] - x) <= 1.5 and abs(q[1] - y) <= 1.5 for x, y in on)]
        # where the line leaves the plot and comes back, the two points around the gap are not joined in the picture
        held = [i for i, q in enumerate(p) if (b[0] - ON <= q[0] <= b[2] + ON and b[1] - ON <= q[1] <= b[3] + ON if s.home else self.inside(*q))]
        breaks = [k for k, (i, j) in enumerate(zip(held, held[1:])) if j > i + 1]
        ends = [k for k, out in ((0, held and held[0] > 0), (len(keep) - 1, held and held[-1] < len(p) - 1)) if out and k not in cut] if len(held) == len(keep) else []
        self.lines.append({"s": s, "pts": keep, "breaks": breaks, "goes_on": ends, "note": [note] if note else [], "cut": cut, "series": None, "err": {}, "curved": bool(s.curved[0])})

    def _zero_lines(self):
        """A line of many points that all lie at 0, over the whole width and without a name, is the axis line of bars that go up and down: one line, not 177 values."""
        fit, b = self.a.fit["y"], self.a.b
        zero = -fit["intercept"] / fit["slope"] if fit and fit.get("slope") and fit.get("scale") is None else None
        for l in list(self.lines) if zero is not None and self.bars else ():
            if not l["series"] and all(abs(q[1] - zero) < 0.3 for q in l["pts"]) and l["pts"][-1][0] - l["pts"][0][0] > 0.8 * (b[2] - b[0]):
                self.lines = [o for o in self.lines if o is not l]
                self.levels.append({"s": l["s"], "level": True, "pos": l["pts"][0][1]})

    # ----- error bars
    def _without_a_bar(self):
        """In a series whose other points have an error bar, a point without one says so: it can be hidden by an axis line, or be so short that the mark covers it."""
        by = collections.defaultdict(list)
        for m in self.marks:
            by[m.look].append(m)
        for ms in by.values():
            for has, word in ((lambda m: m.bar, ""), (lambda m: m.across, "level ")):
                bare = [m for m in ms if not has(m)]
                if len(ms) >= 4 and 0 < len(bare) <= 0.4 * len(ms):
                    for m in bare:
                        if not any("error bar" in n and ("level" in n) == bool(word) for n in m.note):
                            m.note.append(f"most points of this look have {word or "an "}error bar{"s" if word else ""}, and none was found here")

    def _error_bars(self):
        """An error bar is a stroke of its own through a point of a series, and most points of the series have one."""
        self._level_error_bars()
        stems, b = self.stems, self.a.b
        merged = []                        # two halves of one bar that meet at the point
        for st in sorted(stems, key=lambda t: (str(t[3].ink), t[0], t[1])):
            q = merged[-1] if merged else None
            if q and q[3].ink == st[3].ink and abs(q[0] - st[0]) < 0.05 and abs(q[2] - st[1]) < 0.05:
                merged[-1] = (q[0], q[1], st[2], q[3])
            else:
                merged.append(st)
        # a stroke that ends in two marks joins them ("before" and "after"): it is no error bar
        spot = lambda x, y: any(abs(m.x - x) < 0.4 and abs(m.y - y) < 0.4 for m in self.marks)
        joins = [st for st in merged if spot(st[0], st[1]) and spot(st[0], st[2])]
        if joins:
            self.left["stroke between two marks"] += len(joins)
        stems, used = [st for st in merged if not any(st is j for j in joins)], set()
        capped = lambda k: sum(any(abs((c[1] + c[2]) / 2 - stems[k][0]) < 0.4 and abs(c[0] - y) < 0.4 for c in self.caps) for y in stems[k][1:3])
        unsure = []
        series = [([(q[0], q[1]) for q in l["pts"]], l["s"].ink, l, "line") for l in self.lines if len(l["pts"]) >= 2]
        by = collections.defaultdict(list)
        for m in self.marks:
            by[m.look].append(m)
        series += [([(m.x, m.y) for m in ms], look[1], ms, "marks") for look, ms in by.items()]
        groups = collections.defaultdict(list)
        for k, st in enumerate(stems):
            groups[st[3].ink].append(k)
        for ink, ks in groups.items():
            hits = []
            for pts, colour, obj, kind in series:
                at = collections.defaultdict(list)
                for i, q in enumerate(pts):
                    at[round(q[0])].append(i)
                hit = {}
                for k in ks:
                    x, y0, y1, _ = stems[k]
                    for i in {i for j in (-1, 0, 1) for i in at.get(round(x) + j, ()) if abs(pts[i][0] - x) < 0.25 and y0 - 0.12 <= pts[i][1] <= y1 + 0.12}:
                        hit.setdefault(i, []).append(k)
                share, reach = len(hit) / len(pts), len({k for v in hit.values() for k in v}) / len(ks)
                lone = kind == "marks" and len(pts) == 1 and len(hit) == 1 and colour == ink and all(
                    min(pts[0][1] - stems[k][1], stems[k][2] - pts[0][1]) > 0.5 * obj[0].size + 0.5 for k in hit[0])                  # one point, with one bar that reaches beyond it on both sides
                if share >= 0.6 and (len(hit) >= 2 or lone) and (colour == ink or share >= 0.9 and reach >= 0.9):
                    hits.append((colour == ink, pts, obj, kind, hit))
            if any(h[0] for h in hits):
                hits = [h for h in hits if h[0]]
            for own, pts, obj, kind, hit in hits:
                if self._ends_on_a_line(pts, hit, stems, obj):
                    continue
                for i, ks_ in hit.items():
                    # two points of the same colour on one bar, or two bars at one point: no telling
                    others = [q for _, p2, o2, _, h2 in hits if o2 is not obj for j, k2 in h2.items() for q in [p2[j]] if set(k2) & set(ks_) and math.dist(q, pts[i]) > 0.3]
                    twice = [j for j, k2 in hit.items() if j != i and set(k2) & set(ks_) and math.dist(pts[j], pts[i]) > 0.3]
                    if len(ks_) != 1 or others or twice:
                        # points close above each other, each with a whole bar: the one with caps at both ends and with this point, and no other, in its middle
                        middle = lambda k, q: abs((stems[k][1] + stems[k][2]) / 2 - q[1]) < 0.02 and abs(stems[k][0] - q[0]) < 0.05
                        rivals = [pts[j] for j in hit if j != i] + [p2[j] for _, p2, o2, _, h2 in hits if o2 is not obj for j in h2]
                        fit_ = [k for k in ks_ if middle(k, pts[i]) and capped(k) == 2 and not any(middle(k, q) and math.dist(q, pts[i]) > 0.02 for q in rivals)]
                        if len(fit_) != 1:
                            unsure.append((obj, i, kind))
                            continue
                        ks_ = fit_
                    # two marks almost at one place and only one of their bars found: it goes to the one it stands on, and to neither when that is not clear
                    away = abs(pts[i][0] - stems[ks_[0]][0])
                    close = [abs(p2[j][0] - stems[ks_[0]][0]) for _, p2, o2, k2_, h2 in hits if o2 is obj or k2_ == kind for j, k2 in h2.items() if ks_[0] in k2 and (o2 is not obj or j != i) and math.dist(p2[j], pts[i]) <= 0.3]
                    if close and not (away < 0.02 and min(close) > 2 * away + 0.02):
                        unsure.append((obj, i, kind))
                        continue
                    x, y0, y1, _ = stems[ks_[0]]
                    if min(pts[i][1] - y0, y1 - pts[i][1]) < 0.3 and y1 - y0 > 1.2 and not one_sided(pts, hit, stems):
                        continue                                                                # it only touches the bar of another point
                    used.add(ks_[0])
                    note = "the error bar ends at the edge of the plot and may be cut there" if min(abs(y0 - b[1]), abs(y1 - b[3])) < 0.35 or y0 < b[1] or y1 > b[3] else None
                    if min(abs(x - b[0]), abs(x - b[2])) < 0.4:
                        note = "the error bar lies on the edge of the plot, where an axis line can hide a part of it"
                    if kind == "line":
                        obj["err"][i] = (y1, y0, note)
                    else:
                        obj[i].bar = (y1, y0, note)
        for obj, i, kind in unsure:
            text = "upright strokes run through this point that can be error bars of it or of another point: they are not measured"
            if kind == "line":
                obj.setdefault("said", {}).setdefault(i, text)
            elif text not in obj[i].note:
                obj[i].note.append(text)
        # on bars: through the end of the bar, or from it outwards on most bars (a single one can belong to a bracket or a letter above the bar)
        on, outward = {}, 0
        for k, (x, y0, y1, s) in enumerate(stems):
            hit = [q for q in self.bars if not q["level"] and abs(q["at"] - x) < 0.3 and y0 - 0.1 <= q["to"] <= y1 + 0.1] if k not in used else []
            if len(hit) == 1:
                on.setdefault(id(hit[0]), (hit[0], []))[1].append(k)
                outward += min(hit[0]["to"] - y0, y1 - hit[0]["to"]) < 0.3
        if outward <= 0.2 * len(on) or outward == len(on) >= 0.6 * len(self.bars) and all(capped(ks[0]) for _, ks in on.values()):
            for q, ks in on.values():
                x, y0, y1, _ = stems[ks[0]]
                if len(ks) == 1 and (min(q["to"] - y0, y1 - q["to"]) >= 0.3 or outward == len(on)):
                    q["err"] = (y1, y0)
                    if y0 < b[1] + 0.35 or y1 > b[3] - 0.35 and abs(y1 - q["from"]) > 0.35:
                        q["note"].append("the error bar ends at the edge of the plot and may be cut there")
                    used.add(ks[0])
        free = [k for k in range(len(stems)) if k not in used]
        if free:
            self.left["upright stroke (perhaps an error bar) that no point explains"] += len(free)
        # upright strokes of one short length without caps are the marks "|" as well as they are error bars
        with_bar = [(q[3], k) for k, q in enumerate(stems) if k in used]
        for look in {(s.ink, s.width) for s, _ in with_bar}:
            mine = [stems[k] for s, k in with_bar if (s.ink, s.width) == look]
            size = [q[2] - q[1] for q in mine]
            if max(size) <= 16 and max(size) - min(size) < 0.05 and not any(abs((c[1] + c[2]) / 2 - q[0]) < 0.4 and min(abs(c[0] - q[1]), abs(c[0] - q[2])) < 0.4 for c in self.caps for q in mine):
                same = lambda e, x: e and any(abs(q[0] - x) < 0.3 and abs(e[0] - q[2]) < 0.2 and abs(e[1] - q[1]) < 0.2 for q in mine)
                gone = 0
                for l in self.lines:
                    drop = [i for i, e in l["err"].items() if same(e, l["pts"][i][0])]
                    gone += len(drop)
                    for i in drop:
                        del l["err"][i]
                for m in self.marks:
                    if same(m.bar, m.x):
                        m.bar = None
                        gone += 1
                if gone:
                    self.left["short upright stroke (a mark, or an error bar without caps)"] += len(mine)
        # what stays open is said at the point itself
        for k in free:
            x, y0, y1, _ = stems[k]
            for m in self.marks:
                if m.bar is None and abs(m.x - x) < 0.3 and min(m.y - y0, y1 - m.y) > 0.5 * m.size + 0.5:
                    m.note.append("an upright stroke runs through this point, perhaps its error bar, and was not measured")
        ends = [(x, y) for x, y0, y1, _ in stems for y in (y0, y1)]
        loose = [c for c in self.caps if not any(abs((c[1] + c[2]) / 2 - x) < 0.4 and abs(c[0] - y) < 0.4 for x, y in ends)]
        if loose:
            self.left["short level stroke"] += len(loose)

    def _level_error_bars(self):
        """A level error bar is a level stroke of its own through a point of a series, and most points of the series have one."""
        tips = [(st[0], y) for st in self.stems for y in (st[1], st[2])]
        cap = lambda f: any(abs((f[1] + f[2]) / 2 - x) < 0.3 and abs(f[0] - y) < 0.3 for x, y in tips)
        width = collections.Counter(round(f[2] - f[1], 1) for f in self.flats if cap(f)).most_common(1)
        flats = []                                       # two halves of one bar that meet at the point
        for f in sorted(self.flats, key=lambda f: (str(f[3].ink), round(f[0], 2), f[1])):
            q = flats[-1] if flats else None
            if q and q[3].ink == f[3].ink and abs(q[0] - f[0]) < 0.05 and abs(q[2] - f[1]) < 0.05:
                flats[-1] = (q[0], q[1], f[2], q[3], q[4] or f[4])
            else:
                flats.append(f)
        series = [([(q[0], q[1]) for q in l["pts"]], l["s"].ink, l, "line") for l in self.lines if len(l["pts"]) >= 2]
        by = collections.defaultdict(list)
        for m in self.marks:
            by[m.look].append(m)
        series += [([(m.x, m.y) for m in ms], look[1], ms, "marks") for look, ms in by.items()]
        used, groups, b = set(), collections.defaultdict(list), self.a.b
        for k, f in enumerate(flats):
            groups[f[3].ink].append(k)
        for ink, ks in groups.items():
            hits = []
            for pts, colour, obj, kind in series:
                hit = {}
                for i, (x, y) in enumerate(pts):
                    on = [k for k in ks if abs(flats[k][0] - y) < 0.25 and flats[k][1] - 0.12 <= x <= flats[k][2] + 0.12]
                    if len(on) > 1:                      # the cap of an upright bar that ends at the point is as wide as all caps
                        on = [k for k in on if not (width and abs(flats[k][2] - flats[k][1] - width[0][0]) < 0.11 and cap(flats[k]))] or on
                    if on:
                        hit[i] = on
                lone = kind == "marks" and len(pts) == 1 and hit and all(min(pts[0][0] - flats[k][1], flats[k][2] - pts[0][0]) > 0.5 * obj[0].size + 0.5 for k in hit[0])
                share, reach = len(hit) / len(pts), len({k for v in hit.values() for k in v}) / len(ks)
                if share >= 0.6 and (len(hit) >= 2 or lone) and (colour == ink or share >= 0.9 and reach >= 0.9):
                    hits.append((colour == ink, pts, obj, kind, hit))
            if any(h[0] for h in hits):
                hits = [h for h in hits if h[0]]
            for own, pts, obj, kind, hit in hits:
                size = [flats[k][2] - flats[k][1] for ks_ in hit.values() for k in ks_]
                closed = lambda f: f[4] == "level error bar" or any(min(abs(st[0] - f[1]), abs(st[0] - f[2])) < 0.3 and abs((st[1] + st[2]) / 2 - f[0]) < 0.4 for st in self.stems)
                if len(size) > 1 and max(size) <= 16 and max(size) - min(size) < 0.05 and not any(closed(flats[k]) for ks_ in hit.values() for k in ks_):
                    if kind == "marks":
                        for i in hit:                    # a short stroke of one length is a part of the mark as well as it is an error bar
                            obj[i].note.append("a level stroke runs through this point, a part of the mark or its error bar, and was not measured")
                    continue
                for i, ks_ in hit.items():
                    others = [q for _, p2, o2, _, h2 in hits if o2 is not obj for j, k2 in h2.items() for q in [p2[j]] if set(k2) & set(ks_) and math.dist(q, pts[i]) > 0.3]
                    twice = [j for j, k2 in hit.items() if j != i and set(k2) & set(ks_) and math.dist(pts[j], pts[i]) > 0.3]
                    if len(ks_) != 1 or others or twice:
                        open_ = "which of the level strokes through this point is its error bar could not be told, so it has none here"
                        if kind == "marks":
                            obj[i].note.append(open_)
                        else:
                            obj.setdefault("said", {}).setdefault(i, open_)
                        continue
                    away = abs(pts[i][1] - flats[ks_[0]][0])
                    close = [abs(p2[j][1] - flats[ks_[0]][0]) for _, p2, o2, k2_, h2 in hits if o2 is obj or k2_ == kind for j, k2 in h2.items() if ks_[0] in k2 and (o2 is not obj or j != i) and math.dist(p2[j], pts[i]) <= 0.3]
                    if close and not (away < 0.02 and min(close) > 2 * away + 0.02):          # as with the upright ones
                        open_ = "which of the level strokes through this point is its error bar could not be told, so it has none here"
                        if kind == "marks":
                            obj[i].note.append(open_)
                        else:
                            obj.setdefault("said", {}).setdefault(i, open_)
                        continue
                    y, x0, x1 = flats[ks_[0]][:3]
                    used.add(ks_[0])
                    note = "the level error bar ends at the edge of the plot and may be cut there" if min(abs(x0 - b[0]), abs(x1 - b[2])) < 0.35 or x0 < b[0] or x1 > b[2] else None
                    if kind == "line":
                        obj.setdefault("across", {})[i] = (x0, x1, note)
                    else:
                        obj[i].across = (x0, x1, note)
        bars = [flats[k][:3] for k in used]
        same = lambda f, g: abs(f[0] - g[0]) < 0.06 and f[1] >= g[1] - 0.06 and f[2] <= g[2] + 0.06
        rest = [f for f in self.flats if not any(same(f, g) for g in bars)]
        self.caps = [c for c in self.caps if not any(same(c, g) for g in bars)]
        self.stems = [st for st in self.stems if not any(min(abs(st[0] - g[1]), abs(st[0] - g[2])) < 0.3 and abs((st[1] + st[2]) / 2 - g[0]) < 0.4 for g in bars)]
        for f in rest:
            if f[4]:
                self.left[f[4]] += 1
            for m in self.marks if not cap(f) else ():
                if m.across is None and not any("level stroke" in n for n in m.note) and abs(m.y - f[0]) < 0.3 and min(m.x - f[1], f[2] - m.x) > 0.5 * m.size + 0.5:
                    m.note.append("a level stroke runs through this point, perhaps its error bar, and was not measured")

    def _boxes(self, points, own):
        """The boxes of a box plot: a rectangle that a level stroke crosses from edge to edge (the median), with a stroke from the middle of an edge outwards (a whisker), or
        the same lying on its side. They are not measured; their parts are no data of another kind. Returns the marks and shapes without them."""
        b, flat = self.a.b, []
        for s in own:
            if s.kind == "s" and s.ink is not None:
                flat += [(s, q) for q in s.subs if len(q) == 2]
        def form(s):
            if len(s.rects) == len(s.subs) == 1:
                return s.rects[0]
            if len(s.subs) != 1 or s.curved[0] or not 6 <= len(s.subs[0]) <= 13:
                return None
            for k in (0, 1):                             # a box with notches: two edges and the bottom of a notch in each; the polygon of a band has many places
                at = sorted({round(p[k], 1) for p in s.subs[0]})
                if 3 <= len(at) <= 4 and abs(at[0] + at[-1] - at[1] - at[-2]) < 0.4 and sum(min(abs(p[k] - at[0]), abs(p[k] - at[-1])) < 0.1 for p in s.subs[0]) >= 6:
                    return s.box
            return None
        rects = [(r, s) for s in [*own, *(m.s for m in points), *(m.ground for m in points if m.ground)] if (r := form(s)) and 2 < r[2] - r[0] and r[3] - r[1] > 0.4]
        size = lambda r: (round(r[2] - r[0], 1), round(r[3] - r[1], 1))
        alike = collections.Counter(size(r) for r in {tuple(round(v, 1) for v in r) for r, _ in rects})
        rects = [(r, s) for r, s in rects if not (abs(r[2] - r[0] - r[3] + r[1]) < 0.15 and alike[size(tuple(round(v, 1) for v in r))] >= 3)]          # three equal squares are the marks of a series
        self.box_places, gone = [], set()
        for level in (0, 1):                             # upright boxes, then lying ones
            u, v = (0, 1) if not level else (1, 0)       # u runs across the box, v along it
            along = [(q, s) for s, q in flat if abs(q[0][u] - q[1][u]) < 0.05 and abs(q[0][v] - q[1][v]) > 0.3]
            cross = [(q, s) for s, q in flat if abs(q[0][v] - q[1][v]) < 0.05 and abs(q[0][u] - q[1][u]) > 1]
            found = []
            along = [x for x in along if b[v] - 0.5 <= min(x[0][0][v], x[0][1][v]) and max(x[0][0][v], x[0][1][v]) <= b[v + 2] + 0.5]          # tick marks point away from the plot
            for r, s in rects:
                lo, hi, near, far = r[u], r[u + 2], r[v], r[v + 2]
                if hi - lo > 0.6 * (b[u + 2] - b[u]) or far - near > 0.97 * (b[v + 2] - b[v]):
                    continue                             # the ground of the plot, or a stripe across it
                mid = (lo + hi) / 2
                median = [x for x in cross if abs(min(x[0][0][u], x[0][1][u]) - lo) < 1 and abs(max(x[0][0][u], x[0][1][u]) - hi) < 1 and near - 0.3 <= x[0][0][v] <= far + 0.3]
                up = [x for x in along if abs(x[0][0][u] - mid) < 0.6 and abs(max(x[0][0][v], x[0][1][v]) - near) < 0.6]
                down = [x for x in along if abs(x[0][0][u] - mid) < 0.6 and abs(min(x[0][0][v], x[0][1][v]) - far) < 0.6]
                inks = lambda q: {o.ink for _, o in q}
                if median and (up or down) and (len(inks(up) | inks(down)) == 1 or inks(up) & inks(down)) or up and down and inks(up) & inks(down):
                    found.append((r, s, mid, median, up, down))
            for r, s, mid, median, up, down in found:
                if not any(abs(mid - m) < 0.6 and math.dist(r[:2], q[:2]) < 1.2 for m, l, q in self.box_places if l == level):
                    self.box_places.append((mid, level, r))
                tips = [min(q[0][v], q[1][v]) for q, _ in up] + [max(q[0][v], q[1][v]) for q, _ in down]
                caps = [x for x in cross if abs((x[0][0][u] + x[0][1][u]) / 2 - mid) < 0.6 and abs(x[0][0][u] - x[0][1][u]) <= r[u + 2] - r[u] + 1 and any(abs(x[0][0][v] - t) < 0.6 for t in tips)]
                gone |= {id(s)} | {id(o) for _, o in [*median, *up, *down, *caps]}
                gone |= {id(o) for q, o in rects if max(abs(x - y) for x, y in zip(q, r)) < 0.6}
        # a square mark with the bars of its neighbours around it can look like a box; those of a series do not all
        count, boxed = collections.Counter(m.look for m in points), collections.Counter(m.look for m in points if id(m.s) in gone)
        spared = [m for m in points if id(m.s) in gone and count[m.look] >= 3 and boxed[m.look] < 0.6 * count[m.look]]
        if spared:
            hit = lambda r: any(r[0] - 0.6 <= m.x <= r[2] + 0.6 and r[1] - 0.6 <= m.y <= r[3] + 0.6 for m in spared)
            again = [m for m in points if not any(m is q for q in spared)]
            rest = [(mid, l, r) for mid, l, r in self.box_places if not hit(r)]
            if not rest:
                self.box_places = []
                return points, own
            marks, own = self._boxes(again, own)
            return [m for m in points if any(m is q for q in marks) or any(m is q for q in spared)], own
        if self.box_places:
            self.left["box of a box plot (its median, quartiles and whiskers)"] = len(self.box_places)
        return [m for m in points if id(m.s) not in gone], [s for s in own if id(s) not in gone]

    def _ends_on_a_line(self, pts, hit, stems, obj):
        """Whether the strokes of a series run from its points to another line: they show how far the points are from a fit."""
        if sum(min(pts[i][1] - stems[k][1], stems[k][2] - pts[i][1]) < 0.3 for i, ks in hit.items() for k in ks) < 0.8 * sum(map(len, hit.values())):
            return False
        far = [(stems[k][0], stems[k][2] if pts[i][1] - stems[k][1] < 0.3 else stems[k][1]) for i, ks in hit.items() for k in ks]

        def on(l, x, y):
            return any(min(a[0], b[0]) - 0.3 <= x <= max(a[0], b[0]) + 0.3 and a[0] != b[0] and abs(a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]) - y) < 0.8 for a, b in zip(l["pts"], l["pts"][1:]))
        return any(l is not obj and sum(on(l, *p) for p in far) >= 0.7 * len(far) for l in self.lines)

    # ----- names
    def _name(self):
        plain = _line_look
        by = collections.defaultdict(list)
        for m in self.marks:
            by[m.look].append(m)
        spots = {k: {(round(m.x, 1), round(m.y, 1)) for m in v} for k, v in by.items()}
        got = {}
        for l in self.lines:
            n = plain(l["s"])
            pts = {(round(q[0], 1), round(q[1], 1)) for q in l["pts"]}
            on = [k for k, v in spots.items() if len(v & pts) >= 0.6 * len(pts) and len(pts) >= 2]
            l["with"] = on
            both = {self.names[("both", n, k)] for k in on if ("both", n, k) in self.names}
            if len(both) == 1:
                l["series"] = next(iter(both))
            elif not on and ("bare", n) in self.names and not any(k[0] == "both" and k[1] == n for k in self.looks):
                l["series"] = self.names[("bare", n)]
            elif n in self.names and not any(k[0] == "both" and k[1] == n for k in self.looks) and not on:
                l["series"] = self.names[n]
        # ggplot shows a band and its line as one filled sample
        inks = collections.defaultdict(set)
        for l in self.lines:
            inks[l["s"].ink].add(plain(l["s"]))
        for l in self.lines:
            named = {v for k, v in self.names.items() if k[0] == "patch" and k[1] == l["s"].ink}
            if not l["series"] and len(named) == 1 and len(inks[l["s"].ink]) == 1 and not any(k[0] == "line" and k[1] == l["s"].ink for k in self.looks) \
                    and len({k for k in self.looks if k[0] == "patch" and k[1] == l["s"].ink}) == 1:
                l["series"] = next(iter(named))
        # two lines of one look and one name are one series only when they do not run side by side: else the entry names a family of lines
        for l in self.lines:
            twins = [o for o in self.lines if o is not l and o["series"] and o["series"] == l["series"] and plain(o["s"]) == plain(l["s"])]
            r = lambda o: (min(q[0] for q in o["pts"]), max(q[0] for q in o["pts"]))
            if any(r(o)[0] < r(l)[1] - 1 and r(l)[0] < r(o)[1] - 1 for o in twins):
                whole = sorted([l, *twins], key=lambda o: o["s"].n)
                l["family"] = f"the legend names {len(whole)} lines of this look with one entry: this is number {next(k for k, o in enumerate(whole) if o is l) + 1} of them"
        lined = {}
        for l in self.lines:
            for k in l["with"]:
                lined.setdefault(k, []).append(l)
        for look, ms in by.items():
            name = self.names.get(("mark", look))
            lines = lined.get(look, [])
            legend_lines = {k[1] for k in self.looks if k[0] == "both" and k[2] == look}
            if name and (not legend_lines or lines or True):
                said = {l["series"] for l in lines if l["series"]}
                if not said or said == {name}:
                    got[look] = name
            elif not name and ("mark", look) not in self.looks and lines and all(l["series"] for l in lines) and len({l["series"] for l in lines}) == 1:
                pts = {(round(q[0], 1), round(q[1], 1)) for l in lines for q in l["pts"]}
                if spots[look] <= pts:
                    got[look] = lines[0]["series"]
        # a legend shows a mark in its own size: one more than twice as large or as small belongs to another series
        for look, name in got.items():
            sizes = [e.mark.size for e in self.samples if e.mark and e.mark.look == look]
            for m in by[look]:
                m.series = name if not sizes or any(0.45 * m.size <= v <= 2.2 * m.size for v in sizes) else None
        for q in self.bars:
            look = (q["s"].fill, q["s"].paint)
            q["series"] = self.names.get(("patch", *look)) if q["s"].fill else None
            if q["series"] is None and ("patch", *look) not in self.looks and not any(k[0] == "square" and k[1] == look[0] for k in by):
                q["series"] = self.names.get(("square", *look))
        for q in self.bands:
            s = q["s"]
            q["series"] = self.names.get(("patch", s.fill, s.paint))
            if q["series"] is None and ("patch", s.fill, s.paint) not in self.looks:
                x0, x1 = q["pts"][0][0], q["pts"][-1][0]
                within = []
                for l in self.lines:
                    if abs(l["pts"][0][0] - x0) < 0.4 and abs(l["pts"][-1][0] - x1) < 0.4 and l["s"].ink == s.fill:
                        px, py = [t[0] for t in l["pts"]], [t[1] for t in l["pts"]]
                        if px == sorted(px) and all(u - 0.3 <= np.interp(x, px, py) <= d + 0.3 for x, d, u in q["pts"]):
                            within.append(l)
                if len(within) == 1:
                    q["series"] = within[0]["series"]

    def _doubt_marks(self, maybe):
        for e in maybe:
            if e.mark is None:
                continue
            column = any(o is not e and o.mark is not None and o.side == e.side and abs(o.mark.x - e.mark.x) < 0.5 and o.mark.look != e.mark.look and 0.6 * e.h < abs(o.y - e.y) < 2.5 * e.h for o in maybe)
            column = column or any(o is not e and o.mark is not None and o.side == e.side and abs(o.mark.y - e.mark.y) < 0.3 and o.mark.look != e.mark.look and not o.line and abs(o.mark.x - e.mark.x) < 12 * e.h
                                   and abs((o.words[0][0] - o.x1 if o.side == "right" else o.x0 - o.words[0][2]) - (e.words[0][0] - e.x1 if e.side == "right" else e.x0 - e.words[0][2])) < 0.3 for o in maybe)
            if not column and not re.search(r"[^\W\d_].|[%=]", e.words[0][4]):          # a number beside a point can be its value
                continue
            for m in self.marks:
                wide = [l for l in self.lines if abs(l["pts"][-1][0] - l["pts"][0][0]) > 45 or len(l["pts"]) > 8]         # a mark on the sample of a legend is on a short line
                if m is e.mark and not (m.turn and any(math.dist(q, (m.x, m.y)) < 0.5 for l in wide for q in l["pts"])) and e.words and self.inside((e.words[0][0] + e.words[-1][2]) / 2, e.y):
                    text = f"this may be the symbol of a legend and not a point: \"{e.words[0][4]}\" stands {'to its right' if e.side == 'right' else 'to its left'}"
                    if text not in m.note and not any("symbol of a legend" in n for n in m.note):
                        m.note.append(text)


# ---------- words around a plot area ----------
def group_places(bars):
    """Bars of several series side by side belong to one place on the axis, the middle of their group; a group can lack a bar. Sets q["group"]; returns False when
    the groups cannot be told apart."""
    look = lambda q: (q["s"].fill, q["s"].paint, q["s"].ink if q["s"].fill is None else None)
    ats = sorted({q["at"] for q in bars})
    ats = [v for k, v in enumerate(ats) if k == 0 or v - ats[k - 1] > 0.3]
    looks = {look(q) for q in bars}
    own = collections.Counter((look(q), round(q["at"])) for q in bars)
    if len(looks) < 2 or len(ats) < 3 or len(ats) <= max(collections.Counter(l for l, _ in own).values()):
        return True                                  # one series, or bars on top of each other
    gaps = np.diff(ats)
    pitch = float(np.median([g for g in gaps if g <= 1.12 * gaps.min()]))
    if gaps.max() < 1.12 * pitch:
        return False                                 # no space between the groups
    groups = [[ats[0]]]
    for v, g in zip(ats[1:], gaps):
        if g <= 1.12 * pitch:
            groups[-1].append(v)
        else:
            groups.append([v])
    n = max(map(len, groups))
    at_place = lambda v: {look(q) for q in bars if abs(q["at"] - v) < 0.35}
    if n == 1:
        return True
    slots = [None] * n
    for g in groups:                                 # which series stands where in a full group
        if len(g) == n:
            for k, v in enumerate(g):
                slots[k] = at_place(v) if slots[k] is None else slots[k] if slots[k] == at_place(v) else set()
    if any(not s for s in slots) or any(a & b for k, a in enumerate(slots) for b in slots[:k]):
        return False
    for g in groups:
        middles = [v - (k - (n - 1) / 2) * pitch for v in g for k, s in enumerate(slots) if at_place(v) & s]
        if len(middles) != len(g) or max(middles) - min(middles) > 0.5:
            return False
        for q in bars:
            if any(abs(q["at"] - v) < 0.35 for v in g):
                q["group"] = float(np.mean(middles))
    return True


def categories(area, bars, runs):
    """Give each bar the text printed at it, when all bars and texts match one to one (or group by group)."""
    b, level = area.b, bars[0]["level"]
    if level:
        side = [w for w in runs if -1 <= b[0] - w[2] < 14 and b[1] - 3 <= (w[1] + w[3]) / 2 <= b[3] + 3 and not w[6]]
        if any(w[8] for w in side):
            return False
        lab = [((w[1] + w[3]) / 2, w[7]) for w in side]
    else:
        near = [w for w in runs if b[3] - 2 <= w[1] <= b[3] + 16 and b[0] - 30 <= (w[0] + w[2]) / 2 <= b[2] + 10]
        kinds = collections.Counter(w[6] for w in near)
        turned = max(kinds, key=kinds.get) if kinds else 0
        near = [w for w in near if w[6] == turned]
        if not near:
            return False
        top = min(w[1] for w in near)
        first = [w for w in near if turned or w[1] <= top + 4]
        if any(w[8] for w in first):
            return False
        lab = [((w[0] + w[2]) / 2, w[7]) for w in first]
        if turned == 2:                              # slanted text: the end that stands at the tick marks keeps one distance to them, the other one goes with the length of the word
            ticks = sorted({round(t, 1) for t in [*area.ticks["x"][0], *area.ticks["x"][1]] if b[0] + 1.5 < t < b[2] - 1.5})          # without the lines of the axes
            if len(ticks) != len(first) or len(first) < 3 or not all(a[0] < c[0] and a[2] < c[2] for a, c in zip(sorted(first), sorted(first)[1:])):
                return False
            gap, order, at = min(np.diff(ticks)), sorted(first), None
            for end in (lambda w: w[2], lambda w: w[0], lambda w: (w[0] + w[2]) / 2):
                off = [end(w) - t for w, t in zip(order, ticks)]
                if max(off) - min(off) < max(1, 0.12 * gap) and abs(off[0]) < 0.3 * gap:
                    at = off
                    break
            widths = [w[2] - w[0] for w in first]
            if at is None or max(widths) - min(widths) < 0.12 * gap and max(widths) > 0.6 * gap:
                return False                         # words of one length: both ends keep their distance
            lab = [(t, w[7]) for w, t in zip(order, ticks)]
        if not turned:                               # labels of two or three lines
            for _ in range(2):
                low = max(w[3] for w in first)
                under = [w for w in runs if not w[6] and low - 2 <= w[1] <= low + 0.9 * (first[0][3] - first[0][1]) and b[0] - 30 <= (w[0] + w[2]) / 2 <= b[2] + 10]
                pairs = [(k, w) for w in under for k, (x, _) in enumerate(lab) if abs(x - (w[0] + w[2]) / 2) < 3]
                if not pairs or len(under) == 1 and abs((under[0][0] + under[0][2] - b[0] - b[2]) / 2) < 3:
                    if under and not (len(under) == 1 and abs((under[0][0] + under[0][2] - b[0] - b[2]) / 2) < 3):
                        return False
                    break
                if len(pairs) != len(under) or len(pairs) != len(lab):          # a second line under some of them names a group
                    return False
                for k, w in pairs:
                    lab[k] = (lab[k][0], f"{lab[k][1]} {w[7]}")
                first = under
    lab.sort()
    if len(lab) < 2 or len({t for _, t in lab}) < len(lab):
        return False
    step = min(q[0] - p[0] for p, q in zip(lab, lab[1:]))
    if step < 4:
        return False
    home = collections.defaultdict(list)
    for q in bars:
        k = min(range(len(lab)), key=lambda k: abs(lab[k][0] - q["at"]))
        home[k].append(q)
    for k, qs in home.items():
        ats = sorted({round(q["at"], 1) for q in qs})
        if len({(q["s"].fill, q["s"].paint, q["s"].ink, round(q["at"], 1)) for q in qs}) > len({(q["s"].fill, q["s"].paint, q["s"].ink) for q in qs}):
            return False                             # several bars of one series: only some of the bars have a label
        if max(abs(x - lab[k][0]) for x in ats) > 0.47 * step or abs((ats[0] + ats[-1]) / 2 - lab[k][0]) > 0.13 * step:
            return False
    if len(home) < len(lab) and len({len(v) for v in home.values()}) > 1:
        return False
    for k, qs in home.items():
        for q in qs:
            q["category"] = lab[k][1]
    return True


def axis_words(area, runs, others, skip):
    """(title, x label, y label): a piece of text centred on the plot area just outside its tick labels; None when it is not certain."""
    b, gone = area.b, {id(w) for w in skip}
    free = [w for w in runs if id(w) not in gone and re.search(r"\w", w[4]) and not any(o.b[0] < (w[0] + w[2]) / 2 < o.b[2] and o.b[1] < (w[1] + w[3]) / 2 < o.b[3] for o in others)]
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    under = max([w[3] for _, w in area.labels["x"]], default=None)
    row = [w for w in runs if b[3] - 2 <= w[1] <= b[3] + 16 and b[0] - 8 <= (w[0] + w[2]) / 2 <= b[2] + 8] if under is None else []
    # a text on its own line, of one piece or of several that follow each other closely, is the label
    row = [w for w in row if any(o is not w and abs(o[1] - w[1]) < 2 for o in row) and not any(o is not w and abs(o[1] + o[3] - w[1] - w[3]) < 0.8 * (w[3] - w[1]) and max(o[0] - w[2], w[0] - o[2]) < 0.45 * (w[3] - w[1]) for o in runs)]
    if len(row) >= 2:                                # categories, of one line or two
        under = max(w[3] for w in row)
    lefts = [w for w in runs if not w[6] and -1 <= b[0] - w[2] < 14 and b[1] - 3 <= (w[1] + w[3]) / 2 <= b[3] + 3] if not area.labels["y"] else []
    slack = max(3, 0.04 * (b[2] - b[0]))
    row = [o.b for o in others if o is not area and o.b[0] < b[2] - 5 and o.b[2] > b[0] + 5]
    below, above = min((o[1] for o in row if o[1] > b[3] - 1), default=1e9), max((o.labels["x"][0][1][3] if o.labels["x"] else o.b[3] for o in others if o is not area and o.b[0] < b[2] - 5 and o.b[2] > b[0] + 5 and o.b[3] < b[1] + 1), default=-1e9)
    level = [w for w in free if not w[6] and abs((w[0] + w[2]) / 2 - cx) <= slack]

    height = lambda w: (w[2] - w[0]) if w[6] == 1 else (w[3] - w[1])

    def beside(w):
        """Whether more text stands on the line of w: a part of it that was written on its own, or the other categories or legend entries of a row."""
        turned = w[6] == 1
        lo, hi, a, z = (w[0], w[2], w[1], w[3]) if turned else (w[1], w[3], w[0], w[2])
        mid, em = (lo + hi) / 2, height(w)
        for r in runs:
            if r is w or not r[4].strip():
                continue
            l, h, p, q = (r[0], r[2], r[1], r[3]) if turned else (r[1], r[3], r[0], r[2])
            if min(h, hi) - max(l, lo) < 0.4 * min(h - l, hi - lo) or q > a + 1 and p < z - 1:
                continue
            gap = max(p - z, a - q)
            if r[6] == w[6] and gap < 0.45 * em:
                return True
            if r[6] == w[6] and abs((l + h) / 2 - mid) < 0.15 * em and (b[1] - 5 if turned else b[0] - 5) <= (p + q) / 2 <= (b[3] + 5 if turned else b[2] + 5) and not re.fullmatch(FACTOR, r[7]):
                return True
        return False

    def lines_of(w, ws, away):
        """The text w with the lines that go on from it, away from the plot, in reading order; None when it is the start of a paragraph."""
        got, last = [w], w
        while True:
            step = lambda r: (last[1] - r[1] if away == "up" else r[1] - last[1]) if w[6] == 0 else last[0] - r[0]
            free_of = lambda r: w[6] == 1 or (below - r[3] if away == "down" else r[1] - above) > 1.3 * height(w)              # not nearer to the next plot
            more = [r for r in ws if r is not last and free_of(r) and abs(((r[1] + r[3]) - (w[1] + w[3]) if w[6] == 1 else (r[0] + r[2]) - (w[0] + w[2])) / 2) < 3 and abs(height(r) - height(w)) < 0.12 * height(w) and r[9] == w[9] and 0.7 * height(w) < step(r) < 1.6 * height(w)]
            if len(more) != 1:
                break
            n = more[0]
            if w[6] == 1 and any(abs(q[0] - n[0]) < 1 and q[6] == 1 and q is not n and q[4] != n[4] and abs(q[1] + q[3] - n[1] - n[3]) > 20 for q in area.all_runs) \
                    and any(abs(q[0] - w[0]) < 1 and q[6] == 1 and q is not w and q[4] == w[4] for q in area.all_runs):
                break                                # each row of plots has another text there, and the same one here: headings, and one label
            if any(q is not n and q is not last and (0 < n[0] - q[2] < 1.2 * height(w) and q[1] < b[3] and q[3] > b[1] if w[6] == 1 else
                                                     0.4 * height(w) < (n[1] - q[1] if away == "up" else q[1] - n[1]) < 1.9 * height(w) and q[0] < b[2] and q[2] > b[0]) for q in area.all_runs):
                return None                          # something else follows closely: the second line may be its title, such as that of an axis at the top of the next plot
            last = n
            got.append(last)
            if len(got) > 3:
                return None
        if any(r[8] for r in got):
            return None
        return " ".join(r[7] for r in (got if away == "down" else got[::-1]))

    def nearest(ws, gap, other, away):
        """The text nearest to this plot area, unless it stands about as near to the next one."""
        ws = sorted(ws, key=gap)
        if ws and (beside(ws[0]) or len(ws[0][4]) > 90 or re.match(r"(?:fig(?:ure)?|table|source|notes?|panel)\b[\s.:]*(?:\d|[A-Z(])", ws[0][4], re.I)):
            return None                              # one of several texts in a row, or a caption
        if len(ws) > 1 and gap(ws[1]) - gap(ws[0]) <= 2:
            return None
        if any(w is not ws[0] and min(w[2], ws[0][2]) - max(w[0], ws[0][0]) > 1 and min(w[3], ws[0][3]) - max(w[1], ws[0][1]) > 0.35 * (w[3] - w[1]) for w in runs if w[6] == ws[0][6]) if ws else False:
            return None                              # two texts printed over each other
        # between two plots stand the label of one and the title of the next: a single text can be either
        return lines_of(ws[0], [w for w in free if w[6] == 1] if away == "left" else level, away) if ws and not ws[0][8] and gap(ws[0]) < (0.6 if other(ws[0]) > 40 or len(ws) == 2 else 0.3) * other(ws[0]) else None
    xl = None
    if under is not None and area.side["x"] == "below":
        xl = nearest([w for w in level if under - 1 <= w[1] <= under + 22], lambda w: max(0.5, w[1] - under + 2), lambda w: max(0.1, below - w[3]), "down")
        if xl and any(g[0] and any(0 < e.y - w[1] < (4 if g[2] and _inside(w[:4], g[2], 1) else 2) * height(w) for e in g[1]) and min(e.x0 for e in g[1]) - 30 < (w[0] + w[2]) / 2 < max(e.words[0][2] for e in g[1]) + 30 for g in area.groups for w in level if w[7] and xl.startswith(w[7])):
            xl = None                                # the title of a legend under the plot
    printed = lambda w: max([r[3] for r in runs if r is not w and above - 3 <= r[1] and r[3] <= w[1] + 1 and r[0] < b[2] and r[2] > b[0]
                                 and not (abs((r[0] + r[2] - w[0] - w[2]) / 2) < 3 and abs(height(r) - height(w)) < 0.12 * height(w) and w[1] - r[1] < 1.6 * height(w))], default=above)      # such as slanted categories
    title = nearest([w for w in level if b[1] - 24 <= w[3] <= b[1] + 1], lambda w: max(0.5, b[1] - w[3]), lambda w: max(0.1, w[1] - printed(w) + 2), "up")
    peers = sorted((o.b for o in others if abs(o.b[1] - b[1]) < 3), key=lambda q: q[0])
    if title and len(peers) >= 3 and len(peers) % 2 and peers[len(peers) // 2][0] == b[0]:
        # over the middle one of several plots: the title of the whole figure, unless the others have one at the same height
        high = [w for w in level if w[7] and w[7] in title]
        if high and not any(w is not high[0] and not w[6] and abs(w[3] - high[0][3]) < 2 and any(q[0] < (w[0] + w[2]) / 2 < q[2] for q in peers if q != b) for w in runs):
            title = None
    yl = None
    if area.side["y"] == "right" and hasattr(area, "left_labels"):          # the label of the second axis, printed upwards beside its numbers
        edge_ = max((w[2] for _, w in area.labels["y"]), default=b[2] + 4)
        ws = [w for w in free if w[6] == 1 and -2 <= w[0] - edge_ <= 30 and abs((w[1] + w[3]) / 2 - cy) <= max(3, 0.05 * (b[3] - b[1]))]
        # the label of the next plot stands there too: it is nearer to the numbers of that plot
        after = min((min([w[0] for _, w in o.labels["y"]] or [o.b[0]]) if o.side["y"] == "left" else o.b[0] for o in others if o is not area and o.b[0] > b[2] and o.b[1] < b[3] and o.b[3] > b[1]), default=1e9)
        ws = [w for w in ws if w[0] - edge_ < after - w[2] - 2]
        yl = ws[0][7] if len(ws) == 1 and not ws[0][8] else None
    elif area.labels["y"] and area.side["y"] == "left" or len(lefts) >= 2:
        left = min([w[0] for _, w in area.labels["y"]] or [w[0] for w in lefts])
        ws = [w for w in free if w[6] == 1 and left - 30 <= w[2] <= left + 2 and abs((w[1] + w[3]) / 2 - cy) <= max(3, 0.05 * (b[3] - b[1]))]
        near = [o.b[2] for o in others if o is not area and o.b[2] < b[0] and o.b[1] < b[3] and o.b[3] > b[1]]
        yl = nearest(ws, lambda w: max(0.5, left - w[2] + 1), lambda w: max(0.1, w[0] - max(near, default=-1e9)), "left")
        # level text in two to four lines, set against the axis at the middle of its height, with nothing else to the left
        flat = sorted((w for w in runs if not w[6] and w[4].strip() and left - 30 <= w[2] <= left + 2 and b[1] <= (w[1] + w[3]) / 2 <= b[3]), key=lambda w: w[1])
        if yl is None and not ws and not near and 2 <= len(flat) <= 4 and not any(w[8] for w in flat) and re.search(r"[^\W\d_]{2}", flat[0][4]):
            em = height(flat[0])
            if all(0.9 * em < q[1] - p[1] < 1.9 * em and abs(height(q) - em) < 0.12 * em for p, q in zip(flat, flat[1:])) and (np.ptp([w[2] for w in flat]) < 1.5 or np.ptp([w[0] + w[2] for w in flat]) < 3) \
                    and abs((flat[0][1] + flat[-1][3]) / 2 - cy) < 0.08 * (b[3] - b[1]) + 3 and not any(r[2] > flat[0][0] - 60 and r[0] < min(w[0] for w in flat) - 1 and r[3] > flat[0][1] and r[1] < flat[-1][3] and not any(r is w for w in flat) for r in runs):
                yl = " ".join(w[7] for w in flat)
    if xl and (re.fullmatch(FACTOR, xl.replace("−", "-")) or re.match(r"\(?\w\)|[a-zA-Z][.:]\s", xl)):
        xl = None                                    # a factor, or the letter of the panel
    if yl and re.match(r"\(?\w\)|[a-zA-Z][.:]\s", yl):
        yl = None
    return title, xl, yl


# ---------- the whole page ----------
def panels(page, words, caption=""):
    """The plot areas of a page with the data drawn in them, in the form work/charts/<figure>.json holds (see harness/README.md)."""
    from chart_points import script_words
    ss = shapes(page)
    swords, runs = script_words(page), once(products(text_runs(page, ss)))
    nums = labels_of(runs)
    H, V = segments(ss)
    areas = find_areas(page, runs, swords, nums, ss, H, V)
    if not areas:
        return []
    for a in areas:                                  # numbers printed sideways can stand beside their marks, and among many marks the next one is then as near
        ls = [w for _, w in a.labels["x"]]
        if a.fit["x"] and ls and all(w[6] == 1 and len(w[4]) > 1 for w in ls):
            at, marks_ = sorted((w[0] + w[2]) / 2 for w in ls), sorted({round(t, 1) for t in [*a.ticks["x"][0], *a.ticks["x"][1]]})
            off = [min(marks_, key=lambda t: abs(t - c)) - c for c in at] if marks_ else [0]
            if min(map(abs, off)) > 0.6 and sum(at[0] - 1 <= t <= at[-1] + 1 for t in marks_) > len(at):
                a.doubts.append("the numbers of the x axis are printed sideways and stand beside its tick marks, so its scale can be off by a tick mark")
    marks, rest = marks_of(ss)
    # an outline with a text or another mark inside is a frame
    within = lambda m, x, y: m.s.box[0] < x < m.s.box[2] and m.s.box[1] < y < m.s.box[3]
    held = lambda m: [w for w in runs if within(m, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2)]
    ring = lambda m: m.look[0] == "circle" and any(a.fit["x"] and a.fit["y"] and a.b[0] < m.x < a.b[2] and a.b[1] < m.y < a.b[3] for a in areas)
    rings = [(m, held(m)) for m in marks if m.look[2] and m.size > 6 and ring(m)]
    rings = [(m, ws) for m, ws in rings if ws and sum(len(w[4]) for w in ws) <= 4 and not any(w[6] for w in ws)]
    for m, ws in rings:                              # points with their names in them: three or more circles of one size, between two scales
        if sum(abs(o.size - m.size) < 0.1 for o, _ in rings) >= 3:
            runs = [w for w in runs if not any(w is o for o in ws)]              # no text beside another mark
            m.note.append(f"a circle with \"{' '.join(w[7] for w in ws)}\" in it: a point with its name, or a number that the text refers to")
    # among many marks of one look, a few with a text printed over them are data as the others are
    looks = collections.Counter(m.look for m in marks)
    over = collections.Counter(m.look for m in marks if m.look[2] and m.size > 6 and looks[m.look] >= 5 and held(m))
    data = {k for k, n in looks.items() if n >= 5 and over[k] <= 0.4 * n}
    for m in [m for m in marks if m.look[2] and m.size > 6 and not m.note and m.look not in data]:
        if any(within(m, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in runs) or sum(o.look == m.look for o in marks) == 1 and any(o is not m and o.size < 0.5 * m.size and within(m, o.x, o.y) for o in marks):
            marks = [o for o in marks if o is not m]
            rest.append(m.s)
    used, everything = {id(w) for a in areas for w in a.used}, runs
    runs = [w for w in runs if id(w) not in used]
    # a tick mark drawn into the plot, with a number or a name beside it by chance, is no sample of a legend
    tick = lambda s: s.kind == "s" and s.h < 0.05 and s.w < 14 and any(a.b[1] - 1 <= s.y <= a.b[3] + 1 and min(abs(x - e) for x in (s.box[0], s.box[2]) for e in (a.b[0], a.b[2])) < 0.6 for a in areas)
    groups = legends(ss, marks, [s for s in rest if not tick(s)], runs, [a.b for a in areas])
    images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    # entries of one look in a row that runs out of the plot: which of them stands for a line is not known
    row_of = lambda e, o: abs(e.y - o.y) < 1 and e.side == o.side and min(abs(e.x0 - o.words[0][2]), abs(o.x0 - e.words[0][2])) < 8 * e.h
    within_ = lambda g: next((a for a in areas if any(a.b[0] <= e.x0 <= a.b[2] and a.b[1] <= e.y <= a.b[3] for e in g[1])), None)
    both = [z for g in groups for o in groups if o[0] and within_(o) is None and within_(g) is not None for e in g[1] for q in o[1]
            for z in (e, q) if row_of(e, q) and (e.patch, e.line, e.mark and e.mark.look) == (q.patch, q.line, q.mark and q.mark.look)]
    # a legend that lies over two plots: whose it is, is not known
    for g in groups:
        for o in groups if g[0] else ():
            a, b = within_(g), within_(o)
            if o[0] and g is not o and a is not None and b is not None and a is not b:
                both += [z for e in g[1] for q in o[1] if row_of(e, q) and abs(e.x1 - e.x0 - q.x1 + q.x0) < 0.5 and bool(e.patch) == bool(q.patch) and bool(e.line) == bool(q.line) for z in (*g[1], *o[1])]
    for e in both:
        e.label = None
    outside = [g for g in groups if g[0] and not any(a.b[0] <= e.x0 <= a.b[2] and a.b[1] <= e.y <= a.b[3] for a in areas for e in g[1])]
    inner = [g for g in groups if g[0] and not any(g is q for q in outside)]
    rows = []                                       # the entries of a row are one legend
    for g in outside:
        mate = next((r for r in rows if any(abs(e.y - o.y) < 1 and e.side == o.side and min(abs(e.x0 - o.words[0][2]), abs(o.x0 - e.words[0][2])) < 8 * e.h for e in g[1] for o in r[1])), None)
        if mate and not g[2] and not mate[2]:
            mate[1] = mate[1] + g[1]
        else:
            rows.append([True, list(g[1]), g[2]])
    outside = rows
    home = {}                                       # a legend beside the plots belongs to the one it is much nearer to than to any other
    for g in outside:
        x0, x1 = min(min(e.x0, e.words[0][0]) for e in g[1]), max(max(e.x1, e.words[0][2]) for e in g[1])
        y0, y1 = min(e.y for e in g[1]), max(e.y for e in g[1])
        far = sorted((max(a.b[0] - x1, x0 - a.b[2], 0) + max(a.b[1] - y1, y0 - a.b[3], 0), k) for k, a in enumerate(areas))
        home[id(g)] = areas[far[0][1]] if far[0][0] < 40 and (len(far) < 2 or far[0][0] < 0.5 * far[1][0]) else None
        if home[id(g)] is None:                     # or to the only one near it that has all of its colours
            want = {(e.patch or e.line or e.mark.look)[1] for e in g[1]}
            has = [k for d, k in far if d < 40 and want <= {c for s in ss if areas[k].b[0] <= s.x <= areas[k].b[2] and areas[k].b[1] <= s.y <= areas[k].b[3] for c in (s.ink, s.fill)}]
            home[id(g)] = areas[has[0]] if len(has) == 1 and len(want) >= 2 else None
    def speaks_for(g, a):
        """The only legend of a figure with several plots speaks for each plot that has at least two of its colours."""
        want = {(e.patch or e.line or e.mark.look)[1] for e in g[1]}
        has = {c for s in ss if a.b[0] <= s.x <= a.b[2] and a.b[1] <= s.y <= a.b[3] for c in (s.ink, s.fill)}
        return len(outside) == 1 and not inner and len(want & has) >= 2
    def facet(g, a):
        """Whether plot a stands in line with the one that the only legend of the figure stands beside, shares its axis, and has all of the legend's colours."""
        o = home[id(g)]
        want = {(e.patch or e.line or e.mark.look)[1] for e in g[1]}
        has = {c for s in ss if a.b[0] <= s.x <= a.b[2] and a.b[1] <= s.y <= a.b[3] for c in (s.ink, s.fill)}
        return len(outside) == 1 and not inner and o is not None and len(want) >= 2 and want <= has and (getattr(a, "shared", None) or getattr(o, "shared", None)) \
            and (abs(a.b[1] - o.b[1]) < 1 and abs(a.b[3] - o.b[3]) < 1 or abs(a.b[0] - o.b[0]) < 1 and abs(a.b[2] - o.b[2]) < 1)
    skip = [w for g in groups if g[0] for e in g[1] for w in e.words]
    heights = sorted(a.b[3] - a.b[1] for a in areas)
    row = heights[len(heights) // 2] / 2
    tops = []
    for t in sorted(a.b[1] for a in areas):
        if not tops or t - tops[-1] > row:
            tops.append(t)
    areas.sort(key=lambda a: (max(k for k, t in enumerate(tops) if a.b[1] >= t - 0.01), a.b[0], a.b[1]))
    # the letter of a plot, (b) or b, stands over its upper left corner
    signs, letters = [w for w in everything if not w[6] and re.fullmatch(r"\([a-zA-Z]\)|[a-zA-Z]\)?", w[4])], {}
    for w in signs:
        near = sorted((max(0, a.b[1] - w[3]) + abs(w[0] - a.b[0]), k) for k, a in enumerate(areas) if -3 <= a.b[1] - w[3] <= 26 and a.b[0] - 45 <= w[0] <= a.b[0] + 25)
        if near:
            letters.setdefault(near[0][1], []).append(w[4])
    alone = sum(len(q) == 1 and not q[0].startswith("(") for q in letters.values()) < 2
    letters = {k: q[0] for k, q in letters.items() if len(q) == 1 and (q[0].startswith("(") or not alone)}
    out = []
    for k_, a in enumerate(areas):
        a.letter = letters.get(k_)
        a.all_runs = everything
        a.others, a.groups = [o.b for o in areas if o is not a], groups
        far_legends = [g for g in outside if len(areas) == 1 or home[id(g)] is a or home[id(g)] is None and speaks_for(g, a) or facet(g, a)]
        if a.second and not a.silent and a.fit["y"]:
            got = _two_axes(a, ss, marks, rest, groups, text_colours(page), caption)
            twin = lambda d: "second y axis" in d and "this is the left scale" in d
            if got:                                      # each half with its own scale: one plot, two measurements
                a.doubts, out_ = [d for d in a.doubts if not twin(d)], None
                right = copy.copy(a)
                right.fit, right.labels, right.why = {"x": a.fit["x"], "y": a.second[0]}, {"x": a.labels["x"], "y": a.second[1]}, {k: v for k, v in a.why.items() if k == "x"}
                right.doubts = [d for d in a.doubts if " y axis" not in d] + [d for d in a.second_doubts if not twin(d)]          # what is doubtful at the left scale is not at the right one
                right.side, right.odd, right.left_labels = {**a.side, "y": "right"}, {"x": a.odd["x"], "y": []}, a.labels["y"]
                if a.second[0] is None:
                    right.why["y"] = f"it belongs to the y axis on the right, and {a.second[2]}"
                for half, side in ((a, "left"), (right, "right")):
                    ms, rs = ([o for o in things if not got[side](o)] for things in (marks, rest))
                    q = _panel(half, Contents(half, ms, rs, groups, images, far_legends, everything), areas, runs, skip)
                    if q and side == "left":
                        out_ = {**q, "side": "left"}
                        out.append(out_)
                    elif q and out_ and any(q.get(k) for k in ("markers", "lines", "bars", "bands", "reference_lines", "point_cloud", "not_measured")):
                        out_["right"] = {**q, "side": "right"}
                if out_:
                    if got["by_order"]:
                        for q, fit in ((out_, a.second[0]), (out_.get("right"), a.fit["y"])):
                            if q:
                                _both_readings(q, got["by_order"], fit)
                    if got["open"]:                  # said at both halves: either of them can be the only one with values
                        for q in (out_, out_.get("right")):
                            if q:
                                q["sides_open"] = f"the plot has two y axes, and neither the print nor the drawing shows which of them what is drawn in {', '.join(got['open'])} belongs to: it has no values"
                    said = [t for t, n in (("the printed colours, legend, titles or caption", got["printed"]), ("the order of the drawing alone, which each value says", len(got["by_order"]))) if n]
                    out_["sides_from"] = f"the plot has two y axes: which lines and marks belong to which is taken from {' and from '.join(said)}"
                continue
            if a.second[1]:                              # two printed scales, and nothing shows which of them a line follows: a number from one of them would be a guess
                span = lambda ls: " to ".join(f(ls, key=lambda q: float(q[0]))[1][7] for f in (min, max))
                a.why["y"] = f"the plot has two y axes (left {span(a.labels['y'])}, right {span(a.second[1])}), and neither the print nor the drawing shows which of them its lines and marks belong to"
            else:
                a.why["y"] = f"it seems to have a second y axis on the right ({a.second[2]}), and neither the print nor the drawing shows which of the two its lines and marks belong to"
            a.fit["y"], a.doubts = None, [d for d in a.doubts if not twin(d)]
        c = Contents(a, marks, rest, groups, images, far_legends, everything)
        if not a.silent:
            out.append(_panel(a, c, areas, runs, skip))
    out = [p for p in out if p]
    if out and (more := _elsewhere(areas, rest, marks, groups)):
        next((p for p in out if any(p.get(k) for k in ("markers", "lines", "bars", "bands", "point_cloud"))), out[0])["elsewhere"] = more
    return out


HUES = {"black": lambda r, g, b: max(r, g, b) < 0.25, "red": lambda r, g, b: r > 0.55 and g < 0.45 and b < 0.45, "blue": lambda r, g, b: b > 0.45 and r < 0.45 and b - r > 0.2 and b >= g,
        "green": lambda r, g, b: g > 0.35 and g - r > 0.15 and g - b > 0.05, "orange": lambda r, g, b: r > 0.8 and 0.35 < g < 0.8 and b < 0.45, "purple": lambda r, g, b: r > 0.3 and b > 0.35 and g < min(r, b) - 0.1,
        "grey": lambda r, g, b: max(r, g, b) - min(r, g, b) < 0.08 and 0.25 <= r < 0.9}
HUES["gray"], HUES["violet"] = HUES["grey"], HUES["purple"]


def text_colours(page):
    """[(box, colour, text)] of every piece of text of the page."""
    return [(s["bbox"], tuple(s["color"]), "".join(chr(c[0]) for c in s["chars"]).strip()) for s in page.get_texttrace() if len(s["color"]) == 3]


def _close(p, q):
    return p is not None and q is not None and all(abs(u - v) < 0.03 for u, v in zip(p, q))


def _printed_sides(a, ss, groups, texts, caption):
    """What the print says about the sides of two y axes: {"left": [ink], "right": [ink], "entries": [(ink, look or None, sides, only by the unit)], "says": function}. left and right are the colours of an axis: of its numbers,
    its title or its tick marks; a colour that both axes have counts for neither. An entry is a legend text or a colour named in the caption that says "left" or "right", has the words of one title, or
    prints the unit of one of them, "Pump A (W)". Sides that contradict each other are both listed."""
    b, axis, titles = a.b, {"left": [], "right": []}, {"left": "", "right": ""}
    numbers = {"left": [w for _, w in a.labels["y"]], "right": [w for _, w in a.second[1]]}
    lefts, rights = min([w[0] for w in numbers["left"]], default=b[0]), max([w[2] for w in numbers["right"]], default=b[2] + 4)
    # the numbers of the next plot at either side bound the room for a title
    before = max([o[2] for o in a.others if o[2] < b[0] and o[1] < b[3] and o[3] > b[1]], default=-1e9)
    after = min([o[0] for o in a.others if o[0] > b[2] and o[1] < b[3] and o[3] > b[1]], default=1e9)
    coloured = lambda c: max(c) - min(c) > 0.15

    def level_title(box, side):
        """Whether a text printed level behind the numbers is a title: at the middle of the axis, and with no sample of a legend before or behind it."""
        y, h = (box[1] + box[3]) / 2, box[3] - box[1]
        return abs(y - (b[1] + b[3]) / 2) < 0.25 * (b[3] - b[1]) and not any(
            s.h < 14 and 2 < s.w < 60 and abs(s.y - y) < 0.6 * h and max(s.box[0] - box[2], box[0] - s.box[2]) < 70 and not (s.box[0] >= b[0] - 1 and s.box[2] <= b[2] + 1)
            and not (s.h < 0.05 and s.w <= 9 and min(abs(s.box[2] - b[0]), abs(s.box[0] - b[2])) < 1.3) for s in ss)
    for box, colour, text in texts:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        if not text or not b[1] - 4 <= y <= b[3] + 4 or b[0] <= x <= b[2]:
            continue
        side = "left" if x < b[0] else "right"
        # a number of the axis, or what stands behind its numbers and is written along the axis; the text of a legend that reaches out of the plot is neither
        number = any(w[0] - 1 <= x <= w[2] + 1 and w[1] - 1 <= y <= w[3] + 1 for w in numbers[side])
        behind = box[2] <= lefts + 1 if side == "left" else box[0] >= rights - 1
        along = box[3] - box[1] > (box[2] - box[0]) * (1.0 if len(text) > 2 else 0)
        room = 34 if along or number else 34 + box[2] - box[0]
        if side == "left" and (box[0] < lefts - room or x - before < 0.55 * (b[0] - before) and before > -1e8) or side == "right" and (box[2] > rights + room or x - b[2] > 0.45 * (after - b[2])):
            continue
        behind = behind and (along or level_title(box, side))
        if behind and not number and len(re.findall(r"[^\W\d_]", text)) < 2:
            continue                                 # one sign: a mark of the next plot that is printed as a character ("l" of a symbol font is a dot)
        if any(w[0] - 1 <= x <= w[2] + 1 and w[1] - 1 <= y <= w[3] + 1 for g in groups for e in g[1] for w in e.words) or not (number or behind):
            continue
        if coloured(colour):
            axis[side].append(colour)
        if behind and not number:
            titles[side] += " " + text
    # tick marks in a colour of their own, at two or more numbers of the axis: the cap of an error bar can stand at the edge too
    for side, x, fit in (("left", b[0], a.fit["y"]), ("right", b[2], a.second[0])):
        at = collections.defaultdict(set)
        for s in ss:
            if s.kind == "s" and s.h < 0.05 and 0.5 < s.w <= 9 and s.ink is not None and coloured(s.ink) and (abs(s.box[2] - x) < 1.3 if side == "left" else abs(s.box[0] - x) < 1.3):
                at[tuple(round(v, 3) for v in s.ink)] |= {t["pos"] for t in (fit or {}).get("ticks") or [] if abs(t["pos"] - s.y) < 0.6}
        axis[side] += [c for c, places in at.items() if len(places) >= 2]
    inks = {side: [c for c in axis[side] if not any(_close(c, d) for d in axis["right" if side == "left" else "left"])] for side in axis}          # both from the lists as they were read
    stems = lambda text: {w.lower()[:4] for w in re.findall(r"[^\W\d_]{4,}", text)}
    units = lambda text: {u.strip() for q in re.findall(r"[(\[]([^()\[\]]+)[)\]]", text) for u in q.split(",") if u.strip()}
    of_axis = {side: units(text) | ({text.strip()} if 0 < len(text.strip()) <= 3 else set()) for side, text in titles.items()}          # a title can be the unit alone
    own = {"left": stems(titles["left"]) - stems(titles["right"]), "right": stems(titles["right"]) - stems(titles["left"])}
    own_unit = {"left": of_axis["left"] - of_axis["right"], "right": of_axis["right"] - of_axis["left"]}

    def says(text, by_unit=True):
        """The sides that a text names: by the word, by the words of a title that only this axis has, or by its unit in brackets or behind a number."""
        named = {k for k in ("left", "right") if re.search(rf"\b{k}\b", text, re.I)}
        here, unit = stems(text), units(text) | set(re.findall(r"\d\s?([^\W\d_]{1,3}|%)(?!\w)", text))
        return named | {k for k in own if own[k] and len(own[k] & here) >= max(1, 0.6 * len(own[k]))} | {k for k in own_unit if by_unit and own_unit[k] & unit}
    entries = []
    for g in groups:
        for e in g[1]:
            look = e.line or (("mark", *e.mark.look) if e.mark else None)
            ink = e.line[1] if e.line else e.mark.look[1] if e.mark else e.patch[1] if e.patch else None
            if ink is not None and b[0] - 60 <= e.x0 <= b[2] + 60 and (sides := says(text := " ".join(w[4] for w in e.words))):
                entries.append((ink, look, sides, not says(text, by_unit=False)))
    words = collections.defaultdict(set)
    for text, name in re.findall(r"([^.;,()]{3,80})\(\s*(" + "|".join(HUES) + r")(?:\s+(?:solid|dashed|dotted|line|lines|curve|curves|symbols|bars))?\s*\)", caption or "", re.I):
        words[name.lower()] |= says(text)
    for ink in {tuple(s.ink) for s in ss if s.ink is not None and s.box[0] >= b[0] - 2 and s.box[2] <= b[2] + 2 and s.box[1] >= b[1] - 2 and s.box[3] <= b[3] + 2}:
        entries += [(ink, None, sides, False) for name, sides in words.items() if sides and HUES[name](*ink)]
    return {**inks, "entries": entries, "says": says}


def _two_axes(a, ss, marks, rest, groups, texts=(), caption=""):
    """Which of two y axes the marks and lines of a plot belong to: {"left": test, "right": test} (whether an object is NOT given on that axis), "by_order": (colour, kind of line) for which only the
    order of the drawing says it, "open": those for which nothing does, in words. Only what is printed about a line (_printed_sides) decides without a note; that an axis is left over is no evidence
    about the line that is left over. The order in which the file draws things is no evidence that a reader of the figure has: two files with the same picture can differ in it."""
    b = a.b
    n_of = lambda o: (o.s if isinstance(o, Mark) else o)
    inside = lambda s: b[0] - 1 <= s.x <= b[2] + 1 and b[1] - 1 <= s.y <= b[3] + 1
    own = [s for s in ss if b[0] - 18 <= s.x <= b[2] + 18 and b[1] - 18 <= s.y <= b[3] + 18 or _same(s.box, b, 1.5)]
    level = [s for s in own if s.kind == "s" and s.h < 0.05 and 0.5 < s.w <= 16]
    at = lambda s, x: min(abs(s.box[0] - x), abs(s.box[2] - x)) < 1.3 or s.w <= 16 and s.box[0] < x < s.box[2]          # inside, outside or across the frame
    edge = lambda s: s.kind == "s" and (s.w < 0.05 and s.h > 0.9 * (b[3] - b[1]) and (abs(s.x - b[0]) < 1.3 or abs(s.x - b[2]) < 1.3) or s.h < 0.05 and s.w > 0.9 * (b[2] - b[0]) and (abs(s.y - b[1]) < 1.3 or abs(s.y - b[3]) < 1.3)
                                        or _same(s.box, b, 1.3) and (s.rects or len(s.subs) == 1 and len(s.subs[0]) <= 5))
    grid = lambda s: s.kind == "s" and (s.w < 0.05 and s.box[1] < b[1] + 1.3 and s.box[3] > b[3] - 1.3 or s.h < 0.05 and s.box[0] < b[0] + 1.3 and s.box[2] > b[2] - 1.3)
    keys = {id(e.mark.s) for g in groups for e in g[1] if e.mark} | {e.n for g in groups for e in g[1]}
    ticks = lambda s: s.kind == "s" and max(s.w, s.h) <= 16 and (at(s, b[0]) or at(s, b[2]) or min(abs(s.box[1] - b[3]), abs(s.box[3] - b[3]), abs(s.box[1] - b[1]), abs(s.box[3] - b[1])) < 1.3) and min(s.w, s.h) < 0.05
    ground = lambda s: s.fill is not None and any(_same(r, b, 2) for r in s.rects)
    ink = lambda s: s.fill if s.fill is not None and not white(s.fill) else s.ink if s.ink is not None else s.fill
    pale = lambda c: c is None or max(c) - min(c) < 0.06 and min(c) > 0.45
    kept = lambda s: not inside(s) or edge(s) or ticks(s) or ground(s)
    is_data = lambda s: inside(s) and not (edge(s) or grid(s) or ticks(s) or ground(s) or s.n in keys or id(s) in keys or white(ink(s))) and max(s.w, s.h) > 3
    data = [o.s for o in marks if inside(o.s) and id(o.s) not in keys and o.s.n not in keys] + [s for s in rest if is_data(s)]
    if not data:
        return None
    # ----- the order: a plotting program draws one axis after the other, each as one block: matplotlib its tick marks, lines and then the frame, pgfplots tick marks, frame and then the lines
    left = [t["pos"] for t in a.fit["y"]["ticks"]]
    right = [t["pos"] for t in a.second[0]["ticks"]] if a.second[0] else [s.y for s in level if at(s, b[2]) and not any(abs(s.y - t) < 0.6 for t in left)]
    near = lambda s, ts: any(abs(s.y - t) < 0.6 for t in ts)
    one, two = [s.n for s in level if at(s, b[0]) and near(s, left)], [s.n for s in level if at(s, b[2]) and near(s, right) and not (near(s, left) and any(at(o, b[0]) and abs(o.y - s.y) < 0.1 and abs(o.n - s.n) < 3 for o in level))]
    order, bound, ns = None, None, [s.n for s in data]
    if len(one) >= 2 and len(two) >= 2:
        first, second, order = (one, two, ("left", "right")) if max(one) < min(two) else (two, one, ("right", "left")) if max(two) < min(one) else (one, two, None)
        frames = [s.n for s in own if edge(s)]
        between = [n for n in frames if max(first) < n < min(second)] if order else []
        if between and max(frames) > max(second) and max(ns) < max(frames):
            bound = None if any(n < min(first) and any(f < min(first) for f in frames) for n in ns) else max(between)
        elif order and min(ns) > max(first) and any(n < min(second) for n in ns) and any(n > max(second) for n in ns) and not any(min(second) < n < max(second) for n in ns):
            bound = max(n for n in ns if n < min(second))
    drawn = lambda s: None if bound is None else order[0] if s.n <= bound else order[1]
    # ----- the print, for each colour and kind of line: a series, a reference line and another series can have one colour
    printed = _printed_sides(a, ss, groups, texts, caption)
    across = lambda s: grid(s) and not edge(s)
    things = [*data, *(s for s in rest if inside(s) and across(s) and not pale(ink(s)) and s.n not in keys)]
    things = [s for s in things if not white(ink(s))]
    a_line = lambda s: s.kind == "s" and max(s.w, s.h) > 0.25 * (b[2] - b[0])
    line_look = lambda s: ("across" if across(s) else "line", str(s.dash), round(s.width or 0, 1))
    points = collections.defaultdict(list)           # the vertices of the lines, to see which marks stand on a line
    for s in things:
        if a_line(s) and not across(s):
            points[line_look(s)] += [(p, ink(s)) for sub in s.subs if sub for p in sub]
    signs = {id(o.s): o for o in marks}

    def kind(s):
        """The look that tells series of one colour apart, or None for what goes with them: error bars, caps, bands."""
        if across(s) or a_line(s):
            return line_look(s)
        if o := signs.get(id(s)):
            on = {k for k, ps in points.items() if any(_close(c, ink(s)) and math.hypot(o.x - p[0], o.y - p[1]) < 1 for p, c in ps)}
            return next(iter(on)) if len(on) == 1 else ("mark", str(o.look[0]))
        return ("bar",) if s.rects else None
    colours = []
    for s in things:
        if not any(_close(c, ink(s)) for c in colours):
            colours.append(ink(s))
    of = lambda c: [s for s in things if _close(c, ink(s))]

    def label_of(s):
        """What is written at a line across the plot, near to it and to no other one."""
        near = lambda w: min(abs(w[3] - s.y), abs(w[1] - s.y)) if w[1] >= s.y - 1 or w[3] <= s.y + 1 else 99
        lines = [o for o in things if across(o) and o.h < 0.05 and o is not s]
        return " ".join(w[4] for w in a.all_runs if not w[6] and b[0] - 2 <= w[0] and w[2] <= b[2] + 2 and near(w) < 9 and not any(min(abs(w[3] - o.y), abs(w[1] - o.y)) < near(w) for o in lines))
    side_for, by_order, open_, notes = {}, [], [], 0
    for c in colours:
        kinds = {}
        for s in of(c):
            kinds.setdefault(kind(s), []).append(s)
        main = [k for k in kinds if k is not None] or [None]
        axis = {side for side in ("left", "right") if any(_close(c, d) for d in printed[side])}
        both_coloured = printed["left"] and printed["right"]
        for k in main:
            lines = [_line_look(s) for s in kinds[k] if s.kind == "s"]
            said, weak = set(), True
            for e_ink, look, sides, unit_only in printed["entries"]:
                if _close(e_ink, c) and (look is None or len(main) == 1 or look in lines or look[0] == "mark" and any(("mark", *signs[id(s)].look) == look for s in kinds[k] if id(s) in signs)):
                    said, weak = said | sides, weak and unit_only
            if k and k[0] == "across":
                texts_ = [printed["says"](label_of(s)) for s in kinds[k] if s.h < 0.05]
                said = set().union(*texts_) if any(texts_) else said
            # the colour of one axis alone does not decide between two kinds of lines in it: the other axis can have a red line too. And a legend that names the side goes before the colour of an axis;
            # when only its unit speaks for the other side, the two contradict each other
            if axis and (both_coloured or len(main) == 1) and (not said or weak and not (k and k[0] == "across")):
                said = said | axis
            side_for[c, k] = next(iter(said)) if len(said) == 1 else "contradiction" if said else None
    trusted = bound is not None and all(drawn(s) == side_for[c, kind(s)] for c in colours for s in of(c) if side_for.get((c, kind(s))) in ("left", "right"))
    known = {key for key, side in side_for.items() if side in ("left", "right")}
    for (c, k), side in list(side_for.items()):
        if (c, k) in known:
            continue
        got = {drawn(s) for s in of(c) if kind(s) == k}
        # a line in the colour of one axis goes by the order only when that agrees with the colour for some line of it
        axis = {side_ for side_ in ("left", "right") if any(_close(c, d) for d in printed[side_])}
        fits = not axis or axis <= {drawn(s) for s in of(c)} | {side_for[key] for key in known if key[0] is c}
        if side is None and trusted and len(got) == 1 and None not in got and fits:
            side_for[c, k] = next(iter(got))
            by_order.append((c, k))
        else:
            side_for[c, k] = None
            open_.append((c, k))
    if len(open_) == len(side_for):
        return None

    def side_of(s):
        c = next((c for c in colours if _close(c, ink(s))), None)
        if c is None:
            return drawn(s) or "left"
        if (c, k := kind(s)) in side_for:
            return side_for[c, k]
        there = {side for (d, k), side in side_for.items() if d is c and (not k or k[0] != "across")} or {side for (d, _), side in side_for.items() if d is c}
        return next(iter(there)) if len(there) == 1 else drawn(s)          # an error bar or a band goes with the line of its colour
    sure = [(c, {side for (d, _), side in side_for.items() if d is c}) for c in colours if max(c) - min(c) > 0.15]
    # the cap of an error bar at the edge looks like a tick mark; in the colour of a series of one axis it is nothing of the other
    apart = lambda s, side: ticks(s) and not edge(s) and ink(s) is not None and any(_close(c, ink(s)) and side not in there for c, there in sure)
    other = lambda side: lambda o: (not kept(n_of(o)) or apart(n_of(o), side)) and side_of(n_of(o)) != side
    mixed = lambda c: sum(d is c for d, _ in side_for) > 1

    def words(c, k):
        """A colour for a sentence; with the kind of line where the colour alone does not say which one is meant."""
        look = "" if not mixed(c) or not k else " (a level line)" if k[0] == "across" else f" ({'solid' if k[1] in ('[] 0', 'None', '') else 'dashed'} line)" if k[0] == "line" else f" ({k[0]}s)"
        return "#%02x%02x%02x" % tuple(round(255 * v) for v in c) + look
    return {"left": other("left"), "right": other("right"), "by_order": [(c, k if mixed(c) else None) for c, k in by_order], "open": [words(c, k) for c, k in open_], "printed": len(known),
            "used": {side for side in side_for.values() if side}}


def _both_readings(q, colours, other):
    """The note and the value on the other axis at every point of these colours: only the order of the drawing says which axis they belong to."""
    of = lambda d: d.get("fill") if d.get("fill") and not white(d["fill"]) else d.get("stroke") or d.get("fill")
    fit, back = q["y_axis"], None
    if fit:
        back = lambda v: ((math.log10(v) if v > 0 else float("nan")) if fit.get("scale") == "log10" else v) / fit["slope"] - fit["intercept"] / fit["slope"]
    names = ("left", "right") if q["side"] == "left" else ("right", "left")

    def text(v):
        there = value(other, back(v)) if other and back and isinstance(v, (int, float)) and "decade_pt" not in fit else None
        return SIDE_BY_ORDER.format(*names) + (f": there it reads {there:.6g}" if there is not None and there == there else "")
    for kind in ("markers", "bars", "lines", "bands", "reference_lines"):
        for d in q.get(kind) or []:
            looks = [k for c, k in colours if of(d) is not None and _close(c, of(d))]
            if not looks or kind in ("lines", "reference_lines") and None not in looks and not any(k[0] == ("line" if kind == "lines" else "across") and k[1] == str(d.get("dashes")) for k in looks):
                continue
            if kind == "lines":
                notes = d.setdefault("point_notes", {})
                for k, (_, y) in enumerate(d["points"]):
                    notes[k] = "; ".join(t for t in (text(y), notes.get(k) or notes.get(str(k))) if t)
            else:
                d["note"] = "; ".join(t for t in (text(d.get("y", d.get("value"))), d.get("note")) if t)


SIDE_BY_ORDER = "only the order in which the file draws things says that this belongs to the {} y axis, and it could belong to the {} one"


def _elsewhere(areas, rest, marks, groups):
    """What looks like the data of a plot and stands in none of the plots that were found, in words."""
    out = lambda s: not any(a.b[0] - 3 <= s.x <= a.b[2] + 3 and a.b[1] - 3 <= s.y <= a.b[3] + 3 for a in areas)
    samples = {id(e.mark) for g in groups for e in g[1] if e.mark}
    curve = lambda q: len(q) >= 8 and len({round(p[0], 1) for p in q}) >= 8 and max(p[0] for p in q) - min(p[0] for p in q) > 30 and sum(b[0] >= a[0] for a, b in zip(q, q[1:])) in (0, len(q) - 1)
    lines = sum(s.kind == "s" and s.ink is not None and not white(s.ink) and any(c is False and curve(q) for c, q in zip(s.closed, s.subs)) and out(s) for s in rest)
    many = collections.Counter(m.look for m in marks if id(m) not in samples and out(m))
    dots = sum(n for n in many.values() if n >= 8)
    what = [f"{n} {w}{'s' * (n > 1)}" for n, w in ((lines, "line"), (dots, "mark")) if n]
    return f"{' and '.join(what)} stand outside the plots that were found: a plot of this figure can be missing here" if what else None


def _panel(a, c, areas, runs, skip):
    b, fx, fy = a.b, a.fit["x"], a.fit["y"]
    X, Y = (lambda p: value(fx, p)), (lambda p: value(fy, p))
    if c.bars and not (fy if not c.bars[0]["level"] else fx):
        c.bars = []
    named = bool(c.bars) and not (fy if c.bars[0]["level"] else fx) and categories(a, c.bars, runs)
    apart = True
    if c.bars and not named and (fy if c.bars[0]["level"] else fx):
        apart = group_places(c.bars)
    title, xl, yl = axis_words(a, runs, areas, skip)
    far = []                                        # beyond the last number of the scale stands a label such as >32
    for along, k in (("x", 0), ("y", 1)):
        ticks = [t["pos"] for t in a.fit[along]["ticks"]] if a.fit[along] else []
        for p, text in a.odd[along]:
            lo, hi = max([t for t in ticks if t < p], default=None), min([t for t in ticks if t > p], default=None)
            far.append((k, lo, hi, f"the {along} axis prints \"{text}\" here, which its scale does not explain"))

    def notes(x, y, more=()):
        out = [*more]
        for k, lo, hi, text in far:
            p = (x, y)[k]
            if p is not None and (lo is None or p > lo + 0.5) and (hi is None or p < hi - 0.5):
                out.append(text)
        for p, along, fit in ((x, "x", fx), (y, "y", fy)):       # 0.001 on an axis to 1000: the mark lies on the 0 line, and what differs from 0 is less than the drawing can hold
            if p is not None and fit and not fit.get("scale") and fit.get("slope"):
                v, step = abs((X if along == "x" else Y)(p)), 0.01 * abs(fit["slope"])
                if 0.03 * step < v < step:
                    out.append(f"{along} cannot be told from 0 here: one hundredth of a point on the page is {step:.2g}, and the digits mean nothing")
        return out
    low = lambda p, q: sorted((Y(p), Y(q))) if fy else (None, None)                       # the axis can run downwards
    join = lambda ns: "; ".join(dict.fromkeys([*ns, *a.doubts])) or None
    put = lambda d, ns: {**d, **({"note": n} if (n := join(ns)) else {})}
    markers, cloud, lines, bars, bands, levels, given = [], [], [], [], [], [], []
    for m in c.marks:
        ns = notes(m.x, m.y, m.note)
        if m.size < 2 and not ns and not m.series and m.bar is None and m.across is None and not a.doubts:
            cloud.append((m.x, m.y))
            continue
        d = {"shape": m.shape, "size_pt": round(m.size, 2), "x": X(m.x), "y": Y(m.y), "center_pt": [round(m.x, 1), round(m.y, 1)], ("stroke" if m.look[2] or m.s.fill is None else "fill"): m.look[1]}
        if m.series:
            d["series"] = m.series
        if m.bar:
            d["lo"], d["hi"] = low(*m.bar[:2])
            ns += [m.bar[2]] if m.bar[2] else []
        if m.across:
            if fx:
                d["across"] = sorted((X(m.across[0]), X(m.across[1])))
            ns += [t for t in (m.across[2], None if fx else "its level error bar has no value, because the x axis has no scale") if t]
        markers.append(put(d, ns))
        given.append(m)
    # a vertex of a line and the mark drawn on it are one point
    at_ = collections.defaultdict(list)
    for li, l in enumerate(c.lines):
        for vi, (x, y) in enumerate(l["pts"]):
            at_[round(x), round(y)].append((x, y, l["s"].ink, li, vi))
    for d, m in zip(markers, given):
        on = [(li, vi) for i in (-1, 0, 1) for j in (-1, 0, 1) for x, y, ink, li, vi in at_.get((round(m.x) + i, round(m.y) + j), ()) if ink == m.look[1] and math.dist((x, y), (m.x, m.y)) < 0.05]
        if len(on) == 1:
            d["vertex_of"] = list(on[0])
    for l in c.lines:
        s = l["s"]
        d = {"stroke": s.ink, "width": s.width, "dashes": s.dash, "series": l["series"], "points": [[X(x), Y(y)] for x, y in l["pts"]]}
        per = {}
        for k, (x, y) in enumerate(l["pts"]):
            if n := notes(x, y, [l["family"]] if l.get("family") else []):
                per[k] = "; ".join(n)
        for k, n in (l.get("said") or {}).items():
            per[k] = "; ".join(q for q in (per.get(k), n) if q)
        if per:
            d["point_notes"] = per
        if l["cut"]:
            d["clipped_vertices"] = l["cut"]
        if l.get("breaks"):
            d["breaks_after"] = l["breaks"]
        if l.get("goes_on"):
            d["goes_on_at"] = l["goes_on"]           # the first or the last vertex, from which the line runs out of the plot
        if l["err"]:
            d["error_bars"] = [{"at": k, "x": X(l["pts"][k][0]), "y": Y(l["pts"][k][1]), **dict(zip(("lo", "hi"), low(*v[:2]))), **({"note": v[2]} if v[2] else {})} for k, v in sorted(l["err"].items())]
        if l.get("across") and fx:
            d["level_bars"] = [{"at": k, **dict(zip(("lo", "hi"), sorted((X(v[0]), X(v[1]))))), **({"note": v[2]} if v[2] else {})} for k, v in sorted(l["across"].items())]
        if l["curved"]:
            d["kind"] = "smooth curve: the points are the nodes it is drawn through"
        lines.append(put(d, l["note"]))
    # the bars of a histogram touch each other: the edges of each are the bounds of its bin
    looks, bins, beside = collections.defaultdict(list), set(), set()
    for q in c.bars:
        if not q["level"] and not named and fx and "group" not in q and apart:
            looks[q["s"].fill or q["s"].ink, q["s"].hatch].append(q)
    for few in looks.values():
        xs = [(q["rect"][0], q["rect"][2]) for q in few]
        touch = [any(o is not s and min(abs(o[0] - s[1]), abs(o[1] - s[0])) < 0.3 for o in xs) for s in xs]
        runs_of, last = [], None                     # groups of so many bars each, with a gap after each group, are no bins
        for lo, hi in sorted(xs):
            if last is not None and abs(lo - last) < 0.3:
                runs_of[-1] += 1
            else:
                runs_of.append(1)
            last = hi
        grouped = len(runs_of) >= 2 and 2 <= max(runs_of) <= 8 and sum(n == max(runs_of) for n in runs_of) >= 0.7 * len(runs_of)
        if grouped:
            beside |= {id(q) for q in few}
        elif len(few) >= 3 and sum(touch) >= 0.6 * len(few) or len(few) == 2 and all(touch):
            bins |= {id(q) for q in few}
    for q in sorted(c.bars, key=lambda q: q["at"]):
        level = q["level"]
        val, axis = (X, fx) if level else (Y, fy)
        ns = [*q["note"]]
        r = q["rect"]
        end, lim = q["to"], (b[0], b[2]) if level else (b[1], b[3])
        if end < lim[0] - 0.3 or end > lim[1] + 0.3 or min(abs(end - v) for v in lim) < 0.3 and abs(q["to"] - q["from"]) > 1:
            ns.append("the bar reaches the edge of the plot and may be cut there")
        at = q["at"]
        other = fy if level else fx
        side, thick = ((r[1], r[3]), (b[1], b[3])) if level else ((r[0], r[2]), (b[0], b[2])), float(np.median([(o["rect"][3] - o["rect"][1]) if level else (o["rect"][2] - o["rect"][0]) for o in c.bars]))
        if other and not named and side[0][1] - side[0][0] < thick - 0.3 and (side[0][0] <= side[1][0] + 0.3 or side[0][1] >= side[1][1] - 0.3):
            ns.append("this bar is cut at the edge of the plot, so its middle is not its place")
        d = {"x_center_pt": round((r[0] + r[2]) / 2, 1), "width_pt": round((r[3] - r[1]) if level else (r[2] - r[0]), 2), "value": val(q["to"]), "baseline_value": val(q["from"]) if q["base_known"] else None,
             "fill": list(q["s"].fill or q["s"].ink), "category_word": q["category"], "series": q["series"], **({"layer": q["layer"][0], "layers": q["layer"][1], "layer_from": "path" if q["layer"][2] else "order"} if q.get("layer") else {}), **({"level": True} if level else {})}
        if other and "group" in q:
            at = q["group"]
        elif other and (not apart or id(q) in beside):
            ns.append("bars of several series stand side by side: this is the place of the bar, not of its group")
        if other and not named:
            d["at"] = (Y if level else X)(at)
            if id(q) in bins:
                d["edges"] = sorted(X(v) for v in side[0])
        elif not named:
            ns.append("which category this bar belongs to could not be read; the bars are listed " + ("from top to bottom" if level else "from left to right"))
        if q["err"]:
            d["lo"], d["hi"] = sorted((val(q["err"][0]), val(q["err"][1])))
        bars.append(put(d, notes(None if level or named else at, at if level and not named else None, ns)))
    for q in c.bands:
        s, pts = q["s"], []
        for x, lo, hi in q["pts"]:
            if b[0] - ON <= x <= b[2] + ON and b[1] - ON <= hi and lo <= b[3] + ON:
                pts.append({"x": X(x), **dict(zip(("lo", "hi"), low(lo, hi))), **({"note": "; ".join(n)} if (n := notes(x, None)) else {})})
        if len(pts) >= 3:
            bands.append(put({"fill": list(s.fill), "fill_opacity": s.alpha[1], "points": pts, "series": q["series"]}, []))
        else:
            c.left["filled shape"] += 1
    line_looks = {k for k in c.looks if k[0] == "line"}
    alike = collections.Counter(_line_look(q["s"]) for q in c.levels if not q["level"])
    line_looks |= {k for k, n in alike.items() if n >= 2 and k[2] is None and max(k[1]) - min(k[1]) > 0.15}
    for q in c.levels:
        more = ["this can be a piece of a line that is out of sight elsewhere"] if not q["level"] and _line_look(q["s"]) in line_looks else []
        levels.append(put({"stroke": q["s"].ink, "dashes": q["s"].dash, ("y" if q["level"] else "x"): (Y if q["level"] else X)(q["pos"])}, notes(None if q["level"] else q["pos"], q["pos"] if q["level"] else None, more)))
    got = markers or cloud or lines or bars or bands or levels
    if not (got or c.left or a.fit["x"] and a.fit["y"]):
        return None
    if not (fx or fy) and not a.why:
        return None
    p = {"bbox_pt": [round(v, 1) for v in b], "x_axis": fx, "y_axis": fy, "x_categorical": fx is None, "title": title, "x_label": xl, "y_label": yl, "markers": markers, "bars": bars, "lines": lines}
    # Use the labels selected for these scales, including those above or on the right. One sideways row alone is common.
    if all(a.labels[k] and all(w[6] == 1 for _, w in a.labels[k]) for k in "xy"):
        p["sideways_ticks"] = True
    nameless = {(str(d.get("stroke") or d.get("fill")), str(d.get("dashes")), d.get("shape")) for d in [*markers, *lines, *bars, *bands] if not d.get("series")}
    # a label that is printed and could not be read for certain
    under, words_ = max([w[3] for _, w in a.labels["x"]], default=b[3]), [w for w in a.all_runs if re.search(r"[^\W\d_]{2}", w[4])]
    aside = min([w[0] for _, w in a.labels["y"]], default=b[0])
    unread = [k for k, got, near in (("x", xl, [w for w in words_ if not w[6] and under - 1 <= w[1] <= under + 24 and b[0] <= (w[0] + w[2]) / 2 <= b[2] and w[7] not in {q["category"] for q in c.bars}]),
                                     ("y", yl, [w for w in words_ if w[6] == 1 and aside - 30 <= w[2] <= aside + 2 and b[1] <= (w[1] + w[3]) / 2 <= b[3]])) if not got and near]
    if a.letter and a.letter not in (title or ""):
        p["letter"] = a.letter
    if unread:
        p["labels_unread"] = f"the label of the {' and the '.join(unread)} axis could not be read for certain"
    empty = [k for k, got_ in (("x", xl), ("y", yl)) if not got_ and k not in unread and a.labels[k] and not (k == "x" and named)]
    if empty:
        p["labels_absent"] = f"no label was found at the {' and the '.join(empty)} axis"
    # a colour that one entry of the legend has, and that has one entry: what is drawn in it belongs to that entry, also when its dash, its width or a lost part of the text leave its own name open
    broken = lambda t: t.count("(") != t.count(")") or re.search(r"[/=+*·−-]$", t.strip())
    of_colour = {ink: text + (" … (a part of this text was not read)" if broken(text) else "") for text, ink in c.legend_inks.items() if not re.fullmatch(r"[\d.,\s%kKM±×^{}−-]+", text)}
    for d in [*markers, *lines, *bars, *bands]:
        ink = d.get("fill") if d.get("fill") and not white(d["fill"]) else d.get("stroke") or d.get("fill")
        if not d.get("series") and ink and max(ink) - min(ink) > 0.05 and (text := of_colour.get("#%02x%02x%02x" % tuple(round(255 * v) for v in ink))):
            d["legend_text"] = text
    told = any(d.get("series") for d in [*markers, *lines, *bars, *bands])
    read_ = len({id(e.words[0]) for g in a.groups for e in g[1] if re.search(r"[^\W\d_]", e.words[0][4])}) >= 2
    if c.box_places:
        def place(mid, level):
            fit = fy if level else fx
            if fit and not a.why.get("y" if level else "x"):
                return f"{(Y if level else X)(mid):.4g}"
            near = [w for w in a.all_runs if re.search(r"\w", w[4]) and (abs((w[1] + w[3]) / 2 - mid) < 5 and -1 <= b[0] - w[2] < 14 if level else abs((w[0] + w[2]) / 2 - mid) < 3 and -2 <= w[1] - b[3] < 16)]
            return near[0][7] if len(near) == 1 else None
        spots = [place(m, l) for m, l, _ in sorted(c.box_places, key=lambda q: (q[1], q[0]))]
        n = len(spots)
        where = f" (at {', '.join(spots)})" if all(spots) and n <= 40 else ""
        p["boxes_unread"] = f"{n} box{'es' * (n > 1)} of a box plot{where}: the median, the quartiles and the whiskers are not measured"
    stacks = {}
    for q in c.bars:
        if q.get("layer"):
            stacks.setdefault((q["s"].fill or q["s"].ink), q["layer"][1])
    if stacks:
        def called(fill):
            texts = list(dict.fromkeys(e.words[0][7] for g in a.groups for e in g[1] if e.patch and _close(e.patch[1], fill) and re.search(r"[^\W\d_]", e.words[0][4])))
            return f" (the legend has {' and '.join(chr(34) + t + chr(34) for t in texts[:4])} in this colour)" if texts else ""
        p["layers_open"] = "several layers of bars have one colour, and nothing shows which name belongs to which; the column layer keeps them apart: " + ", ".join(
            f"{n} layers in {'#%02x%02x%02x' % tuple(round(255 * v) for v in fill)}{called(fill)}" for fill, n in stacks.items())
    if len(nameless) >= 2 or nameless and (told or read_):
        legend = f" (the legend has: {', '.join(n + (f' beside {c.legend_inks[n]}' if n in c.legend_inks else '') for n in c.legend_names[:12])}{', …' * (len(c.legend_names) > 12)})" if c.legend_names else ""
        p["names_unread"] = ("some series have no name: no entry of the legend has their look and theirs alone" + legend if told else
                             "no series has a name: there may be a legend, but which entry belongs to which series could not be read for certain" + legend if read_ else
                             f"no series has a name: \"{c.legend_names[0]}\" stands beside a mark or a line as in a legend, and nothing shows for certain that it is one" if len(c.legend_names) == 1 else
                             "no series has a name: no legend was found")
    for name, what in (("bands", bands), ("reference_lines", levels), ("legend_symbols", c.symbols), ("axis_frames", c.frames), ("arrowheads", c.heads), ("doubts", a.doubts), ("scale_from", getattr(a, "shared", [])),
                       ("why", a.why)):
        if what:
            p[name] = what
    if c.left:
        p["not_measured"] = [{"what": k, "count": n} for k, n in sorted(c.left.items())]
    if cloud:
        xs, ys = [q[0] for q in cloud], [q[1] for q in cloud]
        p["point_cloud"] = {"n": len(cloud), "x_range": [X(min(xs)), X(max(xs))] if fx else None, "y_range": [Y(max(ys)), Y(min(ys))], "points": [[X(x), Y(y)] for x, y in cloud]}
    if c.image and not (markers or bars or lines or cloud or bands):
        p["image_only"] = "the data is an embedded image; measure positions in figure points and convert with the fits"
    return p
