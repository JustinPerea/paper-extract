#!/usr/bin/env python3
"""Stage 4: recover data from vector (PDF) charts — no OCR, no pixel guessing.

For each figure PDF: "panels" holds every plot area with its scales and the data drawn in it (plot_areas.py, which says how), and that is what
chart_values.py publishes. The fields beside it describe the whole file without a claim: one scale fitted to the longest row and column of numbers, every
marker shape and every curve or arrow with its end points. Solid straight segments and filled boxes are
listed with colour, effective opacity (including alpha set outside Form XObjects) and the nearest word,
for figures that encode values that way (attention maps). Also dumps all text blocks so an agent can
label diagrams with exact strings.

usage: chart_points.py <figure.pdf> [--out file.json]
       chart_points.py --paper <paper_dir>   (every PDF figure in work/manifest.json -> work/charts/<stem>.json)
Output is evidence for an agent to interpret; semantic labels (which marker is which series)
are assigned by nearest text and must be checked against the rendered image.
"""
import collections, itertools, json, math, os, re, shutil, subprocess, sys, tempfile
from collections import Counter
import numpy as np
import pymupdf
import plot_areas
from figsource import chart_stem, figure_source, mark_stale
from pdftext import script_words


def parse_num(s):
    m = re.fullmatch(r"([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([kKmM%]?)", s.strip())
    if not m:
        return None
    v = float(m.group(1).replace("−", "-").replace(",", ""))
    return v * {"k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(m.group(2), 1)


class PowerLabel(float):
    """The value of a tick label printed as a power (10^{6}, 3 × 10^{6}, 2^{10}). Such an axis is logarithmic, which
    two labels alone cannot show from their spacing."""


def tick_numbers(words, swords):
    """[(value, word)] for every word that can be a tick label, and {id(word): ids of the stored words it covers}.
    The text layer stores 10^6 as "106", and 10^{−6} as "10" and "6" when the minus is drawn, so labels printed as
    powers are read from script_words and take the place of the stored words they cover."""
    nums, covers, taken = [], {}, set()

    def before(b):
        """The word printed just left of box b on the same line."""
        h = b[3] - b[1]
        c = [w for w in words if -1 <= b[0] - w[2] <= 0.5 * h and min(w[3], b[3]) - max(w[1], b[1]) > 0.5 * min(h, w[3] - w[1])]
        return max(c, key=lambda w: w[2], default=None)
    for m in swords:
        t = re.fullmatch(r"([+-])?(10|2)\^\{([+-]?\d+)\}", m[4].replace("−", "-").replace("–", "-"))
        # a label of the other axis can overlap this box at the corner of the plot: it is not part of this label
        parts = [w for w in words if id(w) not in taken and w[4].replace("-", "−") in re.sub(r"[\^{}]", "", m[4]).replace("-", "−")
                 and w[0] >= m[0] - 0.6 and w[2] <= m[2] + 0.6 and w[1] >= m[1] - 0.6 and w[3] <= m[3] + 0.6] if t else []
        if not parts or abs(int(t.group(3))) > 300:
            continue
        v, x0 = float(t.group(2)) ** int(t.group(3)), m[0]
        times = before(m)
        mant = before(times) if times and times[4] in ("×", "·", "x") else None
        if mant and parse_num(mant[4]) is not None:
            v, x0, parts = v * parse_num(mant[4]), mant[0], parts + [times, mant]
        rep = (x0, m[1], m[2], m[3], m[4])
        taken |= {id(w) for w in parts}
        covers[id(rep)] = {id(w) for w in parts}
        nums.append((PowerLabel(-v if t.group(1) == "-" else v), rep))
    for w in words:
        if id(w) not in taken and (v := parse_num(w[4])) is not None:
            nums.append((v, w))
    return nums, covers


def lines(page):
    H, V = [], []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] in ("re", "qu") and d["type"] in ("s", "fs"):     # a stroked frame: its sides are spines
                q = it[1].quad if it[0] == "re" else it[1]
                rr = q.rect
                axis_aligned = all(min(abs(p.x - rr.x0), abs(p.x - rr.x1)) < 0.1 and min(abs(p.y - rr.y0), abs(p.y - rr.y1)) < 0.1
                                   for p in (q.ul, q.ur, q.ll, q.lr))      # is_rectangular is False for a flipped quad
                if axis_aligned and rr.width > 20 and rr.height > 20:
                    H += [(rr.y0, rr.x0, rr.x1), (rr.y1, rr.x0, rr.x1)]
                    V += [(rr.x0, rr.y0, rr.y1), (rr.x1, rr.y0, rr.y1)]
            if it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 1:
                    H.append((a.y, min(a.x, b.x), max(a.x, b.x)))
                if abs(a.x - b.x) < 0.01 and abs(a.y - b.y) > 1:
                    V.append((a.x, min(a.y, b.y), max(a.y, b.y)))
    return H, V


def drawn_with_opacity(page):
    """Drawings with their effective opacity. Alpha set in a graphics state outside a Form XObject reaches
    get_drawings() only as a transparency group (extended mode), so multiply the opacities of the groups
    that enclose each drawing."""
    out, stack = [], []          # stack of (level, opacity) for open groups
    for e in page.get_drawings(extended=True):
        lvl = e.get("level", 0)
        while stack and stack[-1][0] >= lvl:
            stack.pop()
        if e["type"] == "group":
            stack.append((lvl, e.get("opacity", 1.0)))
            continue
        if e["type"] == "clip":
            continue
        own = e.get("stroke_opacity") if e["type"] == "s" else e.get("fill_opacity")
        eff = float(np.prod([o for _, o in stack])) * (own if own is not None else 1.0)
        out.append((e, eff))
    return out


def _dist_to_rect(x, y, b):
    dx = max(b[0] - x, 0, x - b[2]); dy = max(b[1] - y, 0, y - b[3])
    return (dx * dx + dy * dy) ** 0.5


def segments_and_boxes(page, words, is_marker, plot_areas=()):
    """Solid straight-line segments and filled boxes, with colour, effective opacity and the nearest word.
    Figures such as attention maps encode their data this way (line or box opacity = weight)."""
    def near(x, y):
        """Nearest word and its 1-based position in its row (words whose vertical extents overlap it by
        more than half, ordered left to right), so repeated words such as "the" stay distinguishable."""
        if not words:
            return None, None
        w = min(words, key=lambda w: _dist_to_rect(x, y, w[:4]))
        ov = lambda v: min(w[3], v[3]) - max(w[1], v[1]) > 0.5 * min(w[3] - w[1], v[3] - v[1])
        row = sorted((v for v in words if ov(v)), key=lambda v: (v[0] + v[2]) / 2)
        return w[4], next(i for i, v in enumerate(row, 1) if v is w)
    rnd = lambda c: [round(v, 3) for v in c] if c else None
    segs, boxes = [], []
    for d, op in drawn_with_opacity(page):
        kinds = "".join(it[0] for it in d["items"])
        if d["type"] == "s" and kinds and set(kinds) == {"l"} and d.get("dashes") in (None, "[] 0"):
            its, closed, run = d["items"], set(), []
            near_ = lambda p, q: abs(p.x - q.x) < 0.05 and abs(p.y - q.y) < 0.05
            for k in range(len(its) + 1):        # item indices of each connected run; a closed run is an outline
                if k < len(its) and run and near_(its[run[-1]][2], its[k][1]):
                    run.append(k)
                    continue
                if len(run) >= 3 and near_(its[run[0]][1], its[run[-1]][2]):
                    closed.update(run)
                run = [k]
            for k, it in enumerate(its):
                a, b = it[1], it[2]
                if abs(a.x - b.x) < 0.01 or abs(a.y - b.y) < 0.01:
                    # axis, tick and grid lines (handled by the axis fit) and box outlines; a lone vertical or
                    # horizontal stroke outside every plot area is kept (an arrow, a line to the word below)
                    mid = pymupdf.Point((a.x + b.x) / 2, (a.y + b.y) / 2)
                    if any(r.contains(mid) for r in plot_areas) or k in closed:
                        continue
                (st, sp), (et, ep) = near(a.x, a.y), near(b.x, b.y)
                segs.append({"start_pt": [round(a.x, 1), round(a.y, 1)], "end_pt": [round(b.x, 1), round(b.y, 1)],
                             "stroke": rnd(d.get("color")), "width": round(d.get("width") or 0, 2),
                             "opacity": round(op, 4), "start_text": st, "start_pos": sp, "end_text": et, "end_pos": ep})
        elif d["type"] == "f" and kinds == "re" and not is_marker(d) and op > 0.001:
            r = d["rect"]
            boxes.append({"bbox_pt": [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)],
                          "fill": rnd(d.get("fill")), "opacity": round(op, 4),
                          "nearest_text": near((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)[0]})
    return segs, boxes

def _log_spaced(pos, vals):
    """Whether three or more plain labels (2, 3, 4, 5, 6, 7) are spaced by their logarithm: the straight line misses
    them, log10 does not. A straight axis measured to half a point misses its own line by less than 0.5% of its span."""
    if len(vals) < 3 or min(vals) <= 0 or max(vals) == min(vals):
        return False
    def miss(v):
        m, c = np.polyfit(pos, v, 1)
        return float(np.abs(m * pos + c - v).max() / (v.max() - v.min()))
    pos, vals = np.asarray(pos, float), np.asarray(vals, float)
    lin, log = miss(vals), miss(np.log10(vals))
    return lin > 0.005 and log <= 0.02 and log < 0.25 * lin


def _resnap(pts, near):
    """A curve can pass closer to a tick label than the tick does. When all the other ticks lie on one axis, linear or
    logarithmic, and a drawn line stands where that axis puts this label, that line is its tick."""
    if len(pts) < 4:
        return pts
    v, pos = np.array([p[0] for p in pts], float), np.array([p[1] for p in pts])
    scales = [v] + ([np.log10(v)] if v.min() > 0 else [])
    # labels over a narrow range (76 to 84) lie nearly on a logarithmic axis too, so test for a finished fit first
    if any(np.abs(np.polyval(np.polyfit(t, pos, 1), t) - pos).max() < 0.1 for t in scales if len(set(t)) > 1):
        return pts
    for t in scales:
        for k in range(len(pts)):
            rest = np.arange(len(pts)) != k
            if len(set(t[rest])) < 3:
                continue
            m, c = np.polyfit(t[rest], pos[rest], 1)
            at = m * t[k] + c
            if np.abs(m * t[rest] + c - pos[rest]).max() < 0.3 and abs(pos[k] - at) > 0.5:
                line = min(near[k], key=lambda q: abs(q - at), default=None)
                if line is not None and abs(line - at) <= 0.5:
                    return pts[:k] + [(pts[k][0], line, True)] + pts[k + 1:]
    return pts


def fit_axis(labels, line_pos, along):
    """labels: [(value, center_pos)]; snap each to nearest tick/grid line within 8pt. Labels printed as powers make
    the axis logarithmic; plain labels do when they fit log10 and not a straight line."""
    pts, near = [], []
    for v, c in labels:
        near.append([p for p in line_pos if abs(p - c) < 8])
        pos = min(near[-1], key=lambda p: abs(p - c)) if near[-1] else c
        pts.append((v, pos, bool(near[-1])))
    pts = _resnap(pts, near)
    if len(pts) < 2 or len({p[0] for p in pts}) < 2:     # equal "ticks" are subscripts in a diagram, not an axis
        return None
    powers = any(isinstance(p[0], PowerLabel) for p in pts)
    if powers and min(p[0] for p in pts) <= 0:            # a symmetric log axis: neither fit below describes it
        return None
    x = np.array([p[1] for p in pts]); v = np.array([p[0] for p in pts])
    m, c = np.polyfit(x, v, 1)
    resid = float(np.abs(m * x + c - v).max())
    if powers or _log_spaced(x, v):
        lv = np.log10(v)
        lm, lc = np.polyfit(x, lv, 1)
        lresid = float(np.abs(lm * x + lc - lv).max())
        lspan = float(lv.max() - lv.min())
        if lspan > 0 and lresid <= (max(0.1, 0.02 * lspan) if powers else 0.02 * lspan):
            return {"axis": along, "scale": "log10", "slope": float(lm), "intercept": float(lc),
                    "max_residual": lresid, "snapped_to_lines": sum(p[2] for p in pts), "n_ticks": len(pts),
                    "ticks": [{"value": p[0], "pos": round(p[1], 2)} for p in pts]}
    if powers:
        return None
    return {"axis": along, "slope": float(m), "intercept": float(c), "max_residual": resid,
            "snapped_to_lines": sum(p[2] for p in pts), "n_ticks": len(pts),
            "ticks": [{"value": p[0], "pos": round(p[1], 2)} for p in pts]}


def _clusters(items, key, tol):
    """Groups of items whose key values lie within tol of a neighbour."""
    out = []
    for it in sorted(items, key=key):
        if out and key(it) - key(out[-1][-1]) <= tol:
            out[-1].append(it)
        else:
            out.append([it])
    return out


def _subpaths(items):
    """The points of each connected run of line items (a path can hold several pieces, e.g. all grid lines)."""
    out = []
    for it in items:
        a, b = it[1], it[2]
        if out and abs(out[-1][-1].x - a.x) < 0.01 and abs(out[-1][-1].y - a.y) < 0.01:
            out[-1].append(b)
        else:
            out.append([a, b])
    return out


VERTICAL = []     # (bbox, direction) of the text lines of the page being analysed that are not set left to right


def _vertical(page):
    VERTICAL.clear()
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            if abs(l["dir"][0]) < 0.5:
                VERTICAL.append((pymupdf.Rect(l["bbox"]), l["dir"]))


def _dir(w):
    c = pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
    return next((d for r, d in VERTICAL if r.contains(c)), None)


def _numbers_apart(page, words):
    """The words with tick labels that nearly touch each other taken apart: "9900995010000" is 9900 9950 10000. Only where the digits of each number touch, there is a
    gap between the numbers, and these go up or down in even steps."""
    long = [k for k, w in enumerate(words) if re.fullmatch(r"\d{6,}", w[4])]
    if not long:
        return words
    shown = None
    out, lines = list(words), [l for b in page.get_text("rawdict")["blocks"] for l in b.get("lines", [])]
    for k in long:
        w = pymupdf.Rect(words[k][:4]) + (-0.5, -0.5, 0.5, 0.5)
        for l in lines:
            chars = [(c, s["size"]) for s in l["spans"] for c in s["chars"] if not c["c"].isspace() and w.contains(pymupdf.Rect(c["bbox"]))]
            if "".join(c["c"] for c, _ in chars) != words[k][4]:
                continue
            dx, dy = l["dir"]
            side = 0 if abs(dx) > 0.99 else 1 if abs(dy) > 0.99 else None
            if side is None:
                break
            up = (dx if side == 0 else dy) > 0
            gap = lambda a, b: ((b["bbox"][side] - a["bbox"][side + 2]) if up else (a["bbox"][side] - b["bbox"][side + 2]))
            gaps = [gap(a, b) / size for (a, size), (b, _) in zip(chars, chars[1:])]
            cut = [j + 1 for j, g in enumerate(gaps) if g > 0.05]
            parts = [words[k][4][i:j] for i, j in zip([0, *cut], [*cut, None])]
            even = lambda parts: len(parts) >= 3 and len(steps := {int(b) - int(a) for a, b in zip(parts, parts[1:])}) == 1 and steps != {0}
            if even(parts) and all(abs(g) < 0.02 for g in gaps if g <= 0.05):
                out[k] = (*words[k][:4], " ".join(parts), *words[k][5:])
                break
            # no gap to see: but the file writes each number with a command of its own
            shown = shown if shown is not None else [("".join(chr(c[0]) for c in s["chars"]).strip(), s["bbox"]) for s in page.get_texttrace()]
            pieces = [(t, b) for t, b in shown if t.isdigit() and w.contains(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))]
            pieces = [t for t, b in sorted(pieces, key=lambda q: q[1][side] if up else -q[1][side])]
            if "".join(pieces) == words[k][4] and even(pieces):
                out[k] = (*words[k][:4], " ".join(pieces), *words[k][5:])
            break
    return out


def _text_blocks(page):
    """Text blocks with the words of each horizontal line in left-to-right order (a text layer can store them out of
    order, e.g. token rows in a diagram); vertical lines keep their stored order. "text" is the text layer as stored
    (10^8 reads "108"); where scripts occur, "text_marked" has them marked (10^{8}, 10^{−8} with a drawn minus)."""
    def rows_of(words):
        lines_ = {}
        for w in words:
            lines_.setdefault((w[5], w[6]), []).append(w)
        rows = {}
        for (bn, ln), ws in sorted(lines_.items()):
            flat = max(w[3] for w in ws) - min(w[1] for w in ws) < 2 * max(w[3] - w[1] for w in ws) and all(_upright(w) for w in ws)
            rows.setdefault(bn, []).append(" ".join(w[4] for w in (sorted(ws, key=lambda w: w[0]) if flat else ws)))
        return rows
    words = page.get_text("words", sort=False)
    plain = rows_of(_numbers_apart(page, words))
    # script_words reads rawdict, whose image blocks split the text blocks differently: each marked word takes the
    # block and line of the stored word it overlaps most
    def home(m):
        r = pymupdf.Rect(m[:4])
        best = max(words, key=lambda w: (r & pymupdf.Rect(w[:4])).get_area(), default=None)
        return (best[5], best[6]) if best and (r & pymupdf.Rect(best[:4])).get_area() > 0 else (-1, 0)
    marked = rows_of([(*m[:5], *home(m), m[7]) for m in script_words(page)])
    out = []
    for b in page.get_text("blocks"):
        if b[6] != 0:
            continue
        text = "\n".join(plain[b[5]]) if b[5] in plain else b[4].strip()
        blk = {"bbox": [round(b[0]), round(b[1]), round(b[2]), round(b[3])], "text": text.strip()}
        if re.search(r"(?<!\d)\d{11,}(?!\d)", text):          # longer than any number of an axis: nothing in the file shows where one ends
            blk["digits_in_a_row"] = True
        m = "\n".join(marked.get(b[5], [])).strip()
        if m and m != blk["text"] and re.search(r"[_^]\{", m):
            blk["text_marked"] = m
        out.append(blk)
    return out


def _upright(w):
    """Rotated words (category labels set vertically) are taller than wide, or sit on a line with a vertical direction."""
    if _dir(w):
        return False
    return (w[3] - w[1]) <= 1.5 * (w[2] - w[0]) or len(w[4]) < 3


def _parse_pow10(s):
    """Parse '0' or '[+-]?10^{exp}' from script_words; returns ('zero', 0) or ('pow10', sign, exp) or None."""
    t = s.replace("−", "-").replace("–", "-").strip()
    if t in ("0", "0.0"):
        return ("zero", 0)
    m = re.fullmatch(r"([+-])?10\^\{([+-]?\d+)\}", t)
    if m:
        return ("pow10", -1 if m.group(1) == "-" else 1, int(m.group(2)))
    return None


def _fit_script_log_x(swords, region, V):
    """Fit a log10 or symmetric-log (symlog) x-axis from script_words below region when linear tick_runs found none."""
    xl, right, bot = region.x0, region.x1 - 2, region.y1 - 2
    cand = [w for w in swords if bot - 6 <= w[1] <= bot + 25 and xl - 20 <= (w[0] + w[2]) / 2 <= right + 20
            and _parse_pow10(w[4]) is not None]
    if len(cand) < 3:
        return None
    rows = _clusters(cand, lambda w: w[3], 3.0)
    row = max(rows, key=len)
    row = sorted(row, key=lambda w: (w[0] + w[2]) / 2)
    vpos = [l[0] for l in V if l[1] <= bot + 6 and l[2] >= bot - 6]
    def snap(w):
        c = (w[0] + w[2]) / 2
        near = [p for p in vpos if abs(p - c) < 8]
        return (min(near, key=lambda p: abs(p - c)) if near else c), bool(near)
    parsed = [(_parse_pow10(w[4]), *snap(w)) for w in row]
    zeros = [i for i, (p, _, _) in enumerate(parsed) if p[0] == "zero"]
    # Case 1: symlog — a single 0 flanked by decreasing powers of 10 on the left and increasing powers on the right
    if len(zeros) == 1:
        zi = zeros[0]
        left = [(p[2], pos, sn) for p, pos, sn in parsed[:zi] if p[0] == "pow10"]
        right_ = [(p[2], pos, sn) for p, pos, sn in parsed[zi + 1:] if p[0] == "pow10"]
        zpos, zsn = parsed[zi][1], parsed[zi][2]
        if len(left) >= 2 and len(right_) >= 2 \
                and all(a[0] > b[0] for a, b in zip(left, left[1:])) \
                and all(a[0] < b[0] for a, b in zip(right_, right_[1:])):
            e_lin = min(left[-1][0], right_[0][0])
            # Fit log10(|v|) = m * pos + c on strictly logarithmic outer ticks (>= e_lin + 1 if available, else all)
            l_outer = [t for t in left if t[0] > e_lin] if sum(t[0] > e_lin for t in left) >= 2 else left
            r_outer = [t for t in right_ if t[0] > e_lin] if sum(t[0] > e_lin for t in right_) >= 2 else right_
            ml, cl = np.polyfit([t[1] for t in l_outer], [t[0] for t in l_outer], 1)
            mr, cr = np.polyfit([t[1] for t in r_outer], [t[0] for t in r_outer], 1)
            res_l = float(max(abs(ml * t[1] + cl - t[0]) for t in l_outer))
            res_r = float(max(abs(mr * t[1] + cr - t[0]) for t in r_outer))
            if max(res_l, res_r) <= 0.05 and ml < 0 and mr > 0:
                linthresh = 10.0 ** e_lin
                neg_thresh = 10.0 ** left[-1][0]
                pos_thresh = 10.0 ** right_[0][0]
                pos_neg = left[-1][1]
                pos_pos = right_[0][1]
                ticks = ([{"value": -(10.0 ** e), "pos": round(p, 2)} for e, p, _ in left]
                         + [{"value": 0.0, "pos": round(zpos, 2)}]
                         + [{"value": 10.0 ** e, "pos": round(p, 2)} for e, p, _ in right_])
                return {
                    "axis": "x", "scale": "symlog", "linthresh": linthresh,
                    "neg_thresh": neg_thresh, "pos_thresh": pos_thresh,
                    "zero_pos": round(zpos, 2), "neg_thresh_pos": round(pos_neg, 2), "pos_thresh_pos": round(pos_pos, 2),
                    "neg_slope": float(ml), "neg_intercept": float(cl),
                    "pos_slope": float(mr), "pos_intercept": float(cr),
                    "max_residual": max(res_l, res_r),
                    "snapped_to_lines": sum(t[2] for t in left) + int(zsn) + sum(t[2] for t in right_),
                    "n_ticks": len(ticks), "ticks": ticks,
                }
    # Case 2: pure log10 — 3+ monotonic powers of 10 with no zero
    if not zeros and all(p[0] == "pow10" and p[1] == 1 for p, _, _ in parsed):
        exps = [p[2] for p, _, _ in parsed]
        poss = [pos for _, pos, _ in parsed]
        if len(exps) >= 3 and (all(a < b for a, b in zip(exps, exps[1:])) or all(a > b for a, b in zip(exps, exps[1:]))):
            m, c = np.polyfit(poss, exps, 1)
            resid = float(max(abs(m * p + c - e) for p, e in zip(poss, exps)))
            if resid <= 0.05:
                return {
                    "axis": "x", "scale": "log10", "slope": float(m), "intercept": float(c),
                    "max_residual": resid, "snapped_to_lines": sum(sn for _, _, sn in parsed),
                    "n_ticks": len(exps),
                    "ticks": [{"value": 10.0 ** e, "pos": round(p, 2)} for e, p in zip(exps, poss)],
                }
    return None


def _map_x(fit, px):
    if fit is None:
        return None
    sc = fit.get("scale", "linear")
    if sc == "symlog":
        lt = fit["linthresh"]
        nt = fit.get("neg_thresh", lt)
        pt = fit.get("pos_thresh", lt)
        zp, pn, pp = fit["zero_pos"], fit["neg_thresh_pos"], fit["pos_thresh_pos"]
        if px >= pp:
            val = 10.0 ** (fit["pos_slope"] * px + fit["pos_intercept"])
        elif px <= pn:
            val = -(10.0 ** (fit["neg_slope"] * px + fit["neg_intercept"]))
        elif px >= zp:
            val = pt * (px - zp) / max(pp - zp, 1e-9)
        else:
            val = -nt * (zp - px) / max(zp - pn, 1e-9)
        return float(f"{val:.6g}") if abs(val) >= 1e5 or (0 < abs(val) < 1e-3) else round(val, 6)
    if sc == "log10":
        val = 10.0 ** (fit["slope"] * px + fit["intercept"])
        return float(f"{val:.6g}")
    return round(fit["slope"] * px + fit["intercept"], 6)

def _tesseract():
    exe = os.environ.get("PAPER_EXTRACT_TESSERACT") or shutil.which("tesseract") or "/opt/homebrew/bin/tesseract"
    return exe if os.path.exists(exe) else None


def _dark(c):
    return c is not None and max(c) < 0.55


def _dark_hv(page):
    """Dark horizontal and vertical segments from both stroked paths and thin filled rectangles (outlined strokes)."""
    H, V = [], []
    W, Hh = page.rect.width, page.rect.height
    for d in page.get_drawings():
        r = d["rect"]
        if r.x1 < -2 or r.x0 > W + 2 or r.y1 < -2 or r.y0 > Hh + 2:
            continue
        t = d["type"]
        if t in ("f", "fs") and _dark(d.get("fill")):
            if r.height <= 2.0 and r.width > 0.8:
                H.append(((r.y0 + r.y1) / 2, max(0.0, r.x0), min(W, r.x1)))
            elif r.width <= 2.0 and r.height > 0.8:
                V.append(((r.x0 + r.x1) / 2, max(0.0, r.y0), min(Hh, r.y1)))
        if t in ("s", "fs") and _dark(d.get("color")):
            for it in d["items"]:
                if it[0] in ("re", "qu"):
                    rr = it[1].rect if it[0] == "qu" else it[1]
                    if rr.width > 10 and rr.height > 10:
                        H += [(rr.y0, rr.x0, rr.x1), (rr.y1, rr.x0, rr.x1)]
                        V += [(rr.x0, rr.y0, rr.y1), (rr.x1, rr.y0, rr.y1)]
                elif it[0] == "l":
                    a, b = it[1], it[2]
                    if abs(a.y - b.y) < 0.1 and abs(a.x - b.x) > 0.8:
                        H.append((a.y, min(a.x, b.x), max(a.x, b.x)))
                    elif abs(a.x - b.x) < 0.1 and abs(a.y - b.y) > 0.8:
                        V.append((a.x, min(a.y, b.y), max(a.y, b.y)))
    return H, V


def _merge_1d(segs, tol_pos=0.8, tol_gap=1.5):
    if not segs:
        return []
    groups = []
    for p, a, b in sorted(segs):
        if groups and abs(p - groups[-1][0]) <= tol_pos:
            groups[-1][1].append((a, b))
        else:
            groups.append([p, [(a, b)]])
    out = []
    for p, spans in groups:
        spans.sort()
        ca, cb = spans[0]
        for a, b in spans[1:]:
            if a <= cb + tol_gap:
                cb = max(cb, b)
            else:
                out.append((p, ca, cb))
                ca, cb = a, b
        out.append((p, ca, cb))
    return out


def _span_coverage(segs, pos, a, b, tol=1.5):
    iv = sorted((max(a, s[1]), min(b, s[2])) for s in segs if abs(s[0] - pos) <= tol and s[2] > a and s[1] < b)
    if not iv:
        return 0.0
    tot, ca, cb = 0.0, iv[0][0], iv[0][1]
    for x0, x1 in iv[1:]:
        if x0 <= cb:
            cb = max(cb, x1)
        else:
            tot += cb - ca
            ca, cb = x0, x1
    tot += cb - ca
    return tot / max(1e-6, b - a)


def _major_ticks(tks, tol=1.0):
    """Deduplicate ticks and keep major ticks (longest tick length appearing >= 3 times when > 12 ticks)."""
    out = []
    for p, ln in sorted(tks):
        if not out or p - out[-1][0] > tol:
            out.append([p, ln])
        else:
            out[-1] = [(out[-1][0] + p) / 2, max(out[-1][1], ln)]
    if len(out) > 12:
        counts = collections.Counter(round(ln, 1) for _, ln in out)
        cand = [l for l, c in counts.items() if c >= 3]
        if cand:
            maj_len = max(cand)
            maj = [t for t in out if abs(t[1] - maj_len) <= 0.35]
            if len(maj) >= 3:
                out = maj
    return [round(p, 2) for p, _ in out]


def _find_plot_frames(page):
    """Dark rectangular plot frames with tick marks, handling both stroked frames and outlined-stroke fills."""
    H, V = _dark_hv(page)
    W, Hh = page.rect.width, page.rect.height
    longH = [s for s in _merge_1d([s for s in H if s[2] - s[1] > 10]) if s[2] - s[1] >= 40]
    longV = [s for s in _merge_1d([s for s in V if s[2] - s[1] > 10]) if s[2] - s[1] >= 25]
    boxes = []
    for x0, vy0, vy1 in longV:
        hs = sorted({round(y, 2) for y, hx0, hx1 in longH
                     if hx0 <= x0 + 2.0 and hx1 >= x0 + 40 and vy0 - 2.0 <= y <= vy1 + 2.0})
        uhs = []
        for v in hs:
            if not uhs or v - uhs[-1] > 1.5:
                uhs.append(v)
        for i, y0 in enumerate(uhs):
            for y1 in uhs[i + 1:]:
                if y1 - y0 < 25:
                    continue
                cand_x1 = [hx1 for y, hx0, hx1 in longH
                           if (abs(y - y0) <= 1.5 or abs(y - y1) <= 1.5) and abs(hx0 - x0) <= 2.5 and hx1 - x0 >= 40]
                if not cand_x1:
                    continue
                x1 = max(cand_x1)
                cov_l = _span_coverage(V, x0, y0, y1)
                cov_r = 1.0 if W - x1 <= 2.0 else _span_coverage(V, x1, y0, y1)
                cov_t = _span_coverage(H, y0, x0, x1)
                cov_b = _span_coverage(H, y1, x0, x1)
                if cov_l < 0.85 or cov_r < 0.85 or cov_t < 0.80 or cov_b < 0.70:
                    continue
                if any(y0 + 4 < y < y1 - 4 and _span_coverage(H, y, x0, x1) > 0.85 for y in uhs):
                    continue
                xt = _major_ticks([(x, ty1 - ty0) for x, ty0, ty1 in V if 0.8 <= ty1 - ty0 <= 8.5
                                   and x0 - 1 <= x <= x1 + 1 and (abs(ty0 - y1) <= 2.0 or abs(ty1 - y1) <= 2.0)])
                yt = _major_ticks([(y, tx1 - tx0) for y, tx0, tx1 in H if 0.8 <= tx1 - tx0 <= 8.5
                                   and y0 - 1 <= y <= y1 + 1 and (abs(tx0 - x0) <= 2.0 or abs(tx1 - x0) <= 2.0)])
                y2t = _major_ticks([(y, tx1 - tx0) for y, tx0, tx1 in H if 0.8 <= tx1 - tx0 <= 8.5
                                    and y0 - 1 <= y <= y1 + 1 and (abs(tx0 - x1) <= 2.0 or abs(tx1 - x1) <= 2.0)])
                if len(xt) >= 2 or len(yt) >= 2:
                    boxes.append({"rect": (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)),
                                  "xt": xt, "yt": yt, "y2t": y2t})
    uniq = []
    for b in boxes:
        r = pymupdf.Rect(b["rect"])
        if any(abs(r.x0 - o["rect"][0]) < 2 and abs(r.y0 - o["rect"][1]) < 2
               and abs(r.x1 - o["rect"][2]) < 2 and abs(r.y1 - o["rect"][3]) < 2 for o in uniq):
            continue
        uniq.append(b)
    keep = []
    for b in uniq:
        r = pymupdf.Rect(b["rect"])
        if not any(o is not b and (r & pymupdf.Rect(o["rect"])).get_area() > 0.9 * r.get_area()
                   and pymupdf.Rect(o["rect"]).get_area() > 1.2 * r.get_area() for o in uniq):
            keep.append(b)
    keep.sort(key=lambda b: (round(b["rect"][1] / 20), b["rect"][0]))
    return keep


def _tess_line(exe, crop, wl="0123456789.-+"):
    h, w = crop.shape[:2]
    if h < 4 or w < 4:
        return ""
    pad = 16
    img = np.full((h + 2 * pad, w + 2 * pad, 3), 255, np.uint8)
    img[pad:-pad, pad:-pad] = crop
    pix = pymupdf.Pixmap(pymupdf.csRGB, img.shape[1], img.shape[0], np.ascontiguousarray(img).tobytes(), 0)
    with tempfile.TemporaryDirectory() as d:
        f = os.path.realpath(f"{d}/c.png")
        pix.save(f)
        args = [exe, f, "stdout", "--psm", "7"]
        if wl:
            args += ["-c", f"tessedit_char_whitelist={wl}"]
        return subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


def _read_tick_crop(exe, arr, scale, x0, y0, x1, y1, side="left"):
    """Read one tick label next to a spine via Tesseract; splits raised 10^{exp} superscripts."""
    H, W = arr.shape[:2]
    ix0, iy0 = max(0, int(round(x0 * scale))), max(0, int(round(y0 * scale)))
    ix1, iy1 = min(W, int(round(x1 * scale))), min(H, int(round(y1 * scale)))
    if ix1 - ix0 < 4 or iy1 - iy0 < 4:
        return None
    sub = arr[iy0:iy1, ix0:ix1]
    ink = sub.min(2) < 180
    if ink.sum() < 8:
        return None
    cols = np.nonzero(ink.any(0))[0]
    if not len(cols):
        return None
    gap_px = max(8, int(round(3.8 * scale)))
    groups = np.split(cols, np.where(np.diff(cols) > gap_px)[0] + 1)
    sh = sub.shape[0]
    valid = []
    for g in groups:
        sub_g = ink[:, g[0]:g[-1] + 1]
        rs = np.nonzero(sub_g.any(1))[0]
        if rs[0] == 0 and rs[-1] == sh - 1:
            continue
        if side in ("left", "right") and (rs[0] == 0 or rs[-1] == sh - 1) and (rs[-1] - rs[0] + 1) > 0.78 * sh:
            continue
        valid.append((g, rs[0], rs[-1] + 1))
    if not valid:
        return None
    if side == "left":
        valid.sort(key=lambda t: t[0][-1], reverse=True)
    elif side == "right":
        valid.sort(key=lambda t: t[0][0])
    else:
        mid = sub.shape[1] / 2
        valid.sort(key=lambda t: abs((t[0][0] + t[0][-1]) / 2 - mid))
    g0, ry0, ry1 = valid[0]
    if side == "left" and (sub.shape[1] - g0[-1]) > 10 * scale:
        return None
    if side == "right" and g0[0] > 10 * scale:
        return None
    crop = sub[ry0:ry1, g0[0]:g0[-1] + 1]
    ink_c = crop.min(2) < 180
    ch, cw = crop.shape[:2]
    col_bot = np.array([np.nonzero(ink_c[:, c])[0][-1] if ink_c[:, c].any() else -1 for c in range(cw)])
    base_bot = np.percentile(col_bot[col_bot >= 0], 90)
    base_cols = np.nonzero(col_bot >= base_bot - 0.22 * ch)[0]
    if len(base_cols):
        last_base = base_cols[-1]
        if last_base < cw - max(4, int(0.16 * cw)):
            rb = col_bot[last_base + 1:]
            rb = rb[rb >= 0]
            if len(rb) >= 3 and np.max(rb) < base_bot - 0.22 * ch:
                base_txt = _tess_line(exe, crop[:, :last_base + 1], "0123456789.-")
                sup_txt = _tess_line(exe, crop[:, last_base + 1:], "0123456789-+")
                if base_txt == "10" and re.fullmatch(r"[-+]?\d{1,2}", sup_txt):
                    return 10.0 ** int(sup_txt)
    txt = _tess_line(exe, crop, "0123456789.-+")
    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", txt):
        return float(txt)
    return None


def _fit_lin_or_log(pairs, along):
    """Best consistent linear or log10 axis fit from [(value, pos), ...], dropping OCR outliers or axis-break ticks."""
    if len(pairs) < 3:
        return None
    want_sign = -1 if along == "y" else 1

    def try_fit(pts, log=False):
        xs = np.array([p[1] for p in pts], float)
        vs = np.array([p[0] for p in pts], float)
        if np.ptp(xs) < 1 or np.ptp(vs) == 0:
            return None
        if log:
            if not np.all(vs > 0):
                return None
            ys = np.log10(vs)
        else:
            ys = vs
        a, b = np.polyfit(xs, ys, 1)
        if want_sign * a <= 0:
            return None
        span = float(np.ptp(ys))
        res = float(np.max(np.abs(a * xs + b - ys)))
        if span > 0 and res <= 0.015 * span:
            return {"axis": along, "scale": "log10" if log else "linear", "slope": float(a), "intercept": float(b),
                    "max_residual": round(res, 6), "snapped_to_lines": len(pts), "n_ticks": len(pts),
                    "ticks": [{"value": v, "pos": round(p, 2)} for v, p in pts]}
        return None

    for log in (False, True):
        f = try_fit(pairs, log)
        if f:
            return f
    best = None
    for log in (False, True):
        valid = [p for p in pairs if not log or p[0] > 0]
        if len(valid) < 3:
            continue
        ys_all = [math.log10(v) if log else v for v, _ in valid]
        span = max(ys_all) - min(ys_all)
        if span == 0:
            continue
        for p1, p2 in itertools.combinations(valid, 2):
            if abs(p2[1] - p1[1]) < 1 or p1[0] == p2[0]:
                continue
            y1, y2 = (math.log10(p1[0]), math.log10(p2[0])) if log else (p1[0], p2[0])
            a = (y2 - y1) / (p2[1] - p1[1])
            if want_sign * a <= 0:
                continue
            b = y1 - a * p1[1]
            inl = [q for q in valid if abs(a * q[1] + b - (math.log10(q[0]) if log else q[0])) <= 0.015 * span]
            if len(inl) >= 3 and (best is None or len(inl) > len(best["ticks"])):
                f = try_fit(inl, log)
                if f:
                    best = f
    return best


def _axis_val(pos, ax):
    if ax is None:
        return None
    y = ax["slope"] * pos + ax["intercept"]
    v = 10.0 ** y if ax.get("scale") == "log10" else y
    if ax.get("scale") == "log10" or (v != 0 and abs(v) < 1e-3):
        return float(f"{v:.6g}")
    return round(v, 6)


def _sample_bezier(p0, p1, p2, p3, n=4):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1.0 - t
        x = u**3 * p0.x + 3 * u**2 * t * p1.x + 3 * u * t**2 * p2.x + t**3 * p3.x
        y = u**3 * p0.y + 3 * u**2 * t * p1.y + 3 * u * t**2 * p2.y + t**3 * p3.y
        pts.append(pymupdf.Point(x, y))
    return pts


def _outlined_curve_pts(items, region):
    """Extract midline samples and exact top/bottom extrema from an Illustrator-outlined stroke fill."""
    pts = []
    for it in items:
        if it[0] == "l":
            pts += [it[1], it[2]]
        elif it[0] == "c":
            pts += [it[1], it[4]]
    inside = [(p.x, p.y) for p in pts if region.x0 - 1 <= p.x <= region.x1 + 1 and region.y0 - 1 <= p.y <= region.y1 + 1]
    if len(inside) < 6:
        return [], None, None
    xs = np.array([p[0] for p in inside])
    ys = np.array([p[1] for p in inside])
    x0, x1 = float(xs.min()), float(xs.max())
    if x1 - x0 < 5:
        return [], None, None
    # Exact peak (min PDF y) and trough (max PDF y): average only apex vertices (within 0.25 pt x and 2.5 pt y)
    # so stroke half-width cancels without pulling in steep flanks of a sharp spike
    i_top = int(np.argmin(ys))
    near_top = ys[(np.abs(xs - xs[i_top]) <= 0.25) & (ys - ys[i_top] <= 2.5)]
    peak_top = (float(xs[i_top]), float(0.5 * (near_top.min() + near_top.max()))) if len(near_top) else (float(xs[i_top]), float(ys[i_top]))
    i_bot = int(np.argmax(ys))
    near_bot = ys[(np.abs(xs - xs[i_bot]) <= 0.25) & (ys[i_bot] - ys <= 2.5)]
    peak_bot = (float(xs[i_bot]), float(0.5 * (near_bot.min() + near_bot.max()))) if len(near_bot) else (float(xs[i_bot]), float(ys[i_bot]))
    nbins = min(160, max(40, int(round(x1 - x0))))
    edges = np.linspace(x0, x1, nbins + 1)
    mid = []
    for k in range(nbins):
        m = (xs >= edges[k]) & (xs <= edges[k + 1])
        if m.any():
            mid.append((float(0.5 * (edges[k] + edges[k + 1])), float(0.5 * (ys[m].min() + ys[m].max()))))
    return mid, peak_top, peak_bot


def _header_strip_ocr(exe, arr, scale, x0, y0, x1, y1, xfit):
    """OCR labels in a header strip (e.g. significance scale bars) with their x positions in data units."""
    H, W = arr.shape[:2]
    ix0, iy0 = max(0, int(round(x0 * scale))), max(0, int(round(y0 * scale)))
    ix1, iy1 = min(W, int(round(x1 * scale))), min(H, int(round(y1 * scale)))
    if ix1 - ix0 < 10 or iy1 - iy0 < 6:
        return []
    sub = arr[iy0:iy1, ix0:ix1]
    pad = 12
    img = np.full((sub.shape[0] + 2 * pad, sub.shape[1] + 2 * pad, 3), 255, np.uint8)
    img[pad:-pad, pad:-pad] = sub
    pix = pymupdf.Pixmap(pymupdf.csRGB, img.shape[1], img.shape[0], np.ascontiguousarray(img).tobytes(), 0)
    with tempfile.TemporaryDirectory() as d:
        f = os.path.realpath(f"{d}/strip.png")
        pix.save(f)
        r = subprocess.run([exe, f, "stdout", "--psm", "6", "tsv"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    labels = []
    for line in r.stdout.splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        cx = (int(c[6]) + int(c[8]) / 2 - pad) / scale + x0
        labels.append({"text": c[11].strip(), "x": _axis_val(cx, xfit), "x_pt": round(cx, 1)})
    return labels


def _where_it_leaves(held, pts):
    """held: the numbers of the vertices of a line that lie in the plot. "breaks_after": those (counted among the held ones) behind which the line leaves the plot and comes back, so that the picture
    does not join the two; "goes_on_at": the first or the last one, when the line runs on from there."""
    apart = [k for k, (i, j) in enumerate(zip(held, held[1:])) if any(p != pts[i] and p != pts[j] for p in pts[i + 1:j])]
    ends = [k for k, away in ((0, held[0] > 0), (len(held) - 1, held[-1] < len(pts) - 1)) if away]
    return {**({"breaks_after": apart} if apart else {}), **({"goes_on_at": ends} if ends else {})}


def _outlined_panels(page):
    """Fallback panel/data recovery for vector figures whose text is drawn as outlines (no PDF text layer):
    detects dark vector plot frames and tick marks, reads tick labels via Tesseract on cropped renders, fits linear
    or log10 axes (including shared grid axes and secondary right y2 axes), and calibrates vector polylines, Bezier
    curves, outlined-stroke waveforms, markers and aligned header strips."""
    exe = _tesseract()
    if not exe:
        return []
    frames = _find_plot_frames(page)
    if not frames:
        return []
    dpi = min(400, int(4500 * 72 / max(page.rect.width, page.rect.height, 1)))
    dpi = max(200, dpi)
    pix = page.get_pixmap(dpi=dpi)
    sc = dpi / 72.0
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
    raw_fits = []
    for fr in frames:
        x0, y0, x1, y1 = fr["rect"]
        has_below = any(o is not fr and o["rect"][0] < x1 and o["rect"][2] > x0 and 0 <= o["rect"][1] - y1 < 15 for o in frames)
        has_left = any(o is not fr and o["rect"][1] < y1 and o["rect"][3] > y0 and 0 <= x0 - o["rect"][2] < 15 for o in frames)
        has_right = any(o is not fr and o["rect"][1] < y1 and o["rect"][3] > y0 and 0 <= o["rect"][0] - x1 < 15 for o in frames)
        y_cand = sorted(set(fr["yt"])) if not has_left else []
        y2_cand = sorted(set(fr["y2t"] + [y1])) if not has_right else []
        x_cand = sorted(set(fr["xt"])) if not has_below else []
        y_pairs = [(v, ty) for ty in y_cand if (v := _read_tick_crop(exe, arr, sc, max(0, x0 - 38), ty - 6, x0 - 1.5, ty + 6, "left")) is not None]
        y2_pairs = [(v, ty) for ty in y2_cand if (v := _read_tick_crop(exe, arr, sc, x1 + 1.5, ty - 6, min(page.rect.width, x1 + 24), ty + 6, "right")) is not None]
        x_pairs = [(v, tx) for tx in x_cand if (v := _read_tick_crop(exe, arr, sc, tx - 14, y1 + 1.5, tx + 14, min(page.rect.height, y1 + 13), "bottom")) is not None]
        raw_fits.append([fr, _fit_lin_or_log(x_pairs, "x"), _fit_lin_or_log(y_pairs, "y"), _fit_lin_or_log(y2_pairs, "y")])
    # Propagate shared x-axes down/up a column and shared y-axes across a row
    for entry in raw_fits:
        x0, y0, x1, y1 = entry[0]["rect"]
        if entry[1] is None:
            cands = [o[1] for o in raw_fits if o[1] and abs(o[0]["rect"][0] - x0) < 2 and abs(o[0]["rect"][2] - x1) < 2]
            if cands:
                entry[1] = dict(max(cands, key=lambda c: len(c["ticks"])), shared=True)
        if entry[2] is None:
            cands = [o[2] for o in raw_fits if o[2] and abs(o[0]["rect"][1] - y0) < 2 and abs(o[0]["rect"][3] - y1) < 2]
            if cands:
                entry[2] = dict(max(cands, key=lambda c: len(c["ticks"])), shared=True)
    if not any(e[1] or e[2] for e in raw_fits):
        return []
    drawings = page.get_drawings()
    images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    rnd = lambda c: [round(v, 3) for v in c] if c else None
    out = []
    for fr, xfit, yfit, y2fit in raw_fits:
        if not (xfit or yfit):
            continue
        region = pymupdf.Rect(fr["rect"])
        inner = region + (1.0, 1.0, -1.0, -1.0)
        tx = lambda px, xf=xfit: _axis_val(px, xf)
        ty = lambda py, yf=yfit: _axis_val(py, yf)
        ty2 = lambda py, yf=y2fit: _axis_val(py, yf)
        # Interior framed legend boxes (white fill inside plot area, smaller than plot)
        leg_boxes = []
        for d in drawings:
            r = d["rect"]
            if d["type"] in ("f", "fs") and d.get("fill") and min(d["fill"]) > 0.96 \
                    and region.contains(r) and 15 <= r.width < 0.75 * region.width and 10 <= r.height < 0.65 * region.height:
                leg_boxes.append(r)
        in_leg = lambda cx, cy: any(lb.contains(pymupdf.Point(cx, cy)) for lb in leg_boxes)
        markers, lines_ = [], []
        for d in drawings:
            r = d["rect"]
            if (r & region).get_area() <= 0:
                continue
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            kinds = "".join(it[0] for it in d["items"])
            # Markers (excluding legend swatches inside interior legend boxes)
            if 2 <= r.width < 15 and 2 <= r.height < 15 and abs(r.width - r.height) < 2.0 and not in_leg(cx, cy):
                if d["type"] in ("f", "fs") and (set(kinds) == {"c"} or kinds in ("re", "qu", "llll", "lll")):
                    if kinds == "lll":
                        cx = sum(it[1].x for it in d["items"]) / 3
                        cy = sum(it[1].y for it in d["items"]) / 3
                    shape = "circle" if set(kinds) == {"c"} else {"re": "square", "qu": "square",
                            "llll": "diamond_or_square", "lll": "triangle"}[kinds]
                    if region.contains(pymupdf.Point(cx, cy)):
                        markers.append({"shape": shape, "size_pt": round(max(r.width, r.height), 2),
                                        "x": tx(cx), "y": ty(cy), "center_pt": [round(cx, 1), round(cy, 1)],
                                        "fill": rnd(d.get("fill"))})
                    continue
                if d["type"] == "s" and set(kinds) == {"c"} and region.contains(pymupdf.Point(cx, cy)):
                    markers.append({"shape": "open_circle", "size_pt": round(r.width, 2), "x": tx(cx), "y": ty(cy),
                                    "center_pt": [round(cx, 1), round(cy, 1)], "stroke": rnd(d.get("color"))})
                    continue
            # Stroked polylines and Bezier curves
            if d["type"] == "s" and kinds and set(kinds) <= {"l", "c"}:
                if set(kinds) == {"l"}:
                    subs = _subpaths(d["items"])
                else:
                    pts = []
                    for it in d["items"]:
                        if it[0] == "l":
                            pts += [it[1], it[2]]
                        elif it[0] == "c":
                            pts += _sample_bezier(it[1], it[2], it[3], it[4], 4)
                    subs = [pts] if pts else []
                for pts in subs:
                    held = [k for k, p in enumerate(pts) if region.x0 - 1 <= p.x <= region.x1 + 1 and region.y0 - 1 <= p.y <= region.y1 + 1]
                    in_pts = [pts[k] for k in held]
                    if len(in_pts) < 2:
                        continue
                    if all(abs(p.x - in_pts[0].x) < 0.5 for p in in_pts) or all(abs(p.y - in_pts[0].y) < 0.5 for p in in_pts):
                        continue
                    if max(p.x for p in in_pts) - min(p.x for p in in_pts) < 3 and max(p.y for p in in_pts) - min(p.y for p in in_pts) < 3:
                        continue
                    if all(in_leg(p.x, p.y) for p in in_pts):
                        continue
                    data_pts = [[tx(p.x), ty(p.y)] for p in in_pts]
                    p_top = min(in_pts, key=lambda p: p.y)
                    p_bot = max(in_pts, key=lambda p: p.y)
                    ln = {"stroke": rnd(d.get("color")), "width": round(d.get("width") or 0, 2),
                          "dashes": d.get("dashes"), "kind": "bezier" if "c" in kinds else "polyline",
                          "start": data_pts[0], "end": data_pts[-1],
                          "y_max": [tx(p_top.x), ty(p_top.y)], "y_min": [tx(p_bot.x), ty(p_bot.y)],
                          "points": data_pts}
                    ln.update(_where_it_leaves(held, pts))
                    if y2fit:
                        data_y2 = [[tx(p.x), ty2(p.y)] for p in in_pts]
                        ln["start_y2"], ln["end_y2"] = data_y2[0], data_y2[-1]
                        ln["y2_max"] = [tx(p_top.x), ty2(p_top.y)]
                        ln["y2_min"] = [tx(p_bot.x), ty2(p_bot.y)]
                        ln["points_y2"] = data_y2
                    lines_.append(ln)
                continue
            # Outlined-stroke curves (Illustrator "Outline Stroke": filled ribbons spanning >= 12% of panel width)
            if d["type"] == "f" and d.get("fill") and len(d["items"]) >= 20 \
                    and r.width >= 0.12 * region.width and r.height >= 2.0 and not in_leg(cx, cy):
                fill = d["fill"]
                sat = max(fill) - min(fill)
                if min(fill) >= 0.85 or (sat < 0.12 and min(fill) > 0.30):
                    continue   # skip white backgrounds, light grey gridlines and light/medium grey shaded bands
                if sat < 0.12 and (r.height < 8.0 or r.width < 0.30 * region.width):
                    continue   # skip dark outlined text annotations (e.g. "GW150914")
                mid, p_top, p_bot = _outlined_curve_pts(d["items"], region)
                if len(mid) >= 5:
                    data_pts = [[tx(x), ty(y)] for x, y in mid]
                    ln = {"fill": rnd(fill), "kind": "outlined_stroke",
                          "start": data_pts[0], "end": data_pts[-1],
                          "y_max": [tx(p_top[0]), ty(p_top[1])], "y_min": [tx(p_bot[0]), ty(p_bot[1])],
                          "points": data_pts}
                    if y2fit:
                        data_y2 = [[tx(x), ty2(y)] for x, y in mid]
                        ln["start_y2"], ln["end_y2"] = data_y2[0], data_y2[-1]
                        ln["y2_max"] = [tx(p_top[0]), ty2(p_top[1])]
                        ln["y2_min"] = [tx(p_bot[0]), ty2(p_bot[1])]
                        ln["points_y2"] = data_y2
                    lines_.append(ln)
        # Aligned header strips directly above the panel (e.g. significance scale bars), outside any other panel
        header_bars = []
        if xfit:
            other_rects = [pymupdf.Rect(o[0]["rect"]) for o in raw_fits if o[0] is not fr]
            in_other = lambda r: any((r & o).get_area() > 0.1 * r.get_area() for o in other_rects)
            strip_rects = [d for d in drawings if d["type"] in ("f", "fs") and d.get("fill") and min(d["fill"]) < 0.97
                           and 4.0 <= d["rect"].height <= 20.0 and d["rect"].width >= 1.5
                           and d["rect"].x0 >= region.x0 - 1.5 and d["rect"].x1 <= region.x1 + 1.5
                           and max(0.0, region.y0 - 30.0) <= d["rect"].y0 and d["rect"].y1 <= region.y0 + 1.5
                           and max(d["fill"]) > 0.30 and not in_other(d["rect"])]
            rows = {}
            for d in strip_rects:
                r = d["rect"]
                key = (round(r.y0, 1), round(r.y1, 1))
                rows.setdefault(key, []).append(d)
            for (sy0, sy1), ds in sorted(rows.items()):
                ds.sort(key=lambda d: d["rect"].x0)
                segs = [{"x0": tx(d["rect"].x0), "x1": tx(d["rect"].x1), "fill": rnd(d["fill"])} for d in ds]
                labs = _header_strip_ocr(exe, arr, sc, region.x0, sy0, region.x1, sy1, xfit)
                header_bars.append({"y_pt": [sy0, sy1], "segments": segs, "labels": labs})
        under = [i for i in images if (i & region).get_area() > 0.25 * region.get_area()]
        p = {"bbox_pt": [round(v, 1) for v in region], "x_axis": xfit, "y_axis": yfit,
             "x_categorical": xfit is None, "title": None, "x_label": None, "y_label": None,
             "markers": markers, "bars": [], "lines": lines_}
        if y2fit:
            p["y2_axis"] = y2fit
        if header_bars:
            p["header_bars"] = header_bars
        if under and not (markers or lines_):
            p["image_only"] = "the data is an embedded image; measure positions in figure points and convert with the fits"
        out.append(p)
    return out

READS = ["two y axes", "the printed side of each line"]          # what this version looks for and older ones did not: chart_values.py says it of work files that do not name it


def analyse(path, caption=""):
    page = pymupdf.open(path)[0]
    _vertical(page)
    words = page.get_text("words")
    W, Hh = page.rect.width, page.rect.height
    nums, covers = tick_numbers(words, script_words(page))
    # x tick labels: numeric words sharing (approximately) the same baseline in the lower part
    rows = {}
    for v, w in nums:
        rows.setdefault(round(w[3]), []).append((v, w))
    xrow = max((r for r in rows.values() if r[0][1][3] > Hh * 0.6), key=len, default=[])
    cols = {}
    for v, w in nums:
        if (v, w) in xrow:
            continue
        cols.setdefault(round(w[2]), []).append((v, w))
    ycol = max((c for c in cols.values() if c[0][1][2] < W * 0.4), key=len, default=[])
    H, V = lines(page)
    xfit = fit_axis([(v, (w[0] + w[2]) / 2) for v, w in xrow], [l[0] for l in V], "x")
    yfit = fit_axis([(v, (w[1] + w[3]) / 2) for v, w in ycol], [l[0] for l in H], "y")
    def to_data(fit, p):
        if fit is None:
            return None
        v = fit["slope"] * p + fit["intercept"]
        return 10.0 ** min(v, 300) if fit.get("scale") == "log10" else v
    tx = lambda px: to_data(xfit, px)
    ty = lambda py: to_data(yfit, py)
    covered = set().union(*covers.values())
    label_words = [w for w in words if parse_num(w[4]) is None and id(w) not in covered]

    def nearest_text(cx, cy, k=2):
        ds = sorted(label_words, key=lambda w: (cx - (w[0] + w[2]) / 2) ** 2 + (cy - (w[1] + w[3]) / 2) ** 2)
        return [w[4] for w in ds[:k]]

    markers, paths = [], []
    for d in page.get_drawings():
        r = d["rect"]; kinds = "".join(it[0] for it in d["items"])
        square = 2 < r.width < 40 and abs(r.width - r.height) < 1.5
        if square and kinds in ("cccc", "llll", "re", "qu", "lll", "llll"):
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            shape = {"cccc": "circle", "llll": "diamond_or_square", "re": "square", "qu": "square", "lll": "triangle"}[kinds]
            markers.append({"shape": shape, "size_pt": round(r.width, 2), "center_pt": [round(cx, 2), round(cy, 2)],
                            "x": tx(cx), "y": ty(cy), "fill": d.get("fill"), "stroke": d.get("color"),
                            "nearest_text": nearest_text(cx, cy)})
        elif d.get("type") == "s" and "c" in kinds and not square:
            pts = [p for it in d["items"] if it[0] in "lc" for p in (it[1], it[-1])]
            paths.append({"kind": "curve", "start_pt": [round(pts[0].x, 1), round(pts[0].y, 1)],
                          "end_pt": [round(pts[-1].x, 1), round(pts[-1].y, 1)], "stroke": d.get("color"),
                          "dashes": d.get("dashes")})
        elif d.get("type") == "s" and kinds.startswith("l") and d.get("dashes") not in (None, "[] 0"):
            pts = [p for it in d["items"] if it[0] in "lc" for p in (it[1], it[-1])]
            paths.append({"kind": "dashed_polyline", "points_data": [[tx(p.x), ty(p.y)] for p in pts[::2] + [pts[-1]]],
                          "stroke": d.get("color"), "dashes": d.get("dashes")})
    marker_like = lambda d: 2 < d["rect"].width < 40 and abs(d["rect"].width - d["rect"].height) < 1.5
    pans = plot_areas.panels(page, words, caption)
    no_data = [q["center_pt"] for p in pans for q in p.get("legend_symbols", []) + p.get("arrowheads", [])]
    markers = [m for m in markers if not any(abs(m["center_pt"][0] - x) < 0.4 and abs(m["center_pt"][1] - y) < 0.4 for x, y in no_data)]
    axis_cal = None
    if not xfit and not yfit and not any(p["x_axis"] or p["y_axis"] for p in pans) and len(nums) < 4:
        if outlined := _outlined_panels(page):
            pans, axis_cal = outlined, "ocr_vector"
            glyphs = [d["rect"] for d in page.get_drawings() if d.get("type") == "f" and 0.5 < d["rect"].height < 14 and d["rect"].width < 40]
            for p in pans:                               # shapes over the y axis or behind the x axis, where a program prints 1e6
                b = p.get("bbox_pt")
                if not b:
                    continue
                over = [r for r in glyphs if b[0] - 32 <= r.x0 and r.x1 <= b[0] + 40 and b[1] - 16 <= r.y0 and r.y1 <= b[1] - 1]
                behind = [r for r in glyphs if b[2] - 32 <= r.x0 and r.x1 <= b[2] + 40 and b[3] + 13 <= r.y0 and r.y1 <= b[3] + 34]
                box = pymupdf.Rect(b)
                inner = lambda q: box.x0 + 2 < q.x < box.x1 - 2 and box.y0 + 2 < q.y < box.y1 - 2
                strokes = [(i[1], i[2]) for d in page.get_drawings() if d.get("type") == "s" for i in d["items"] if i[0] == "l" and inner(i[1]) and inner(i[2])]
                ups = [(a, q) for a, q in strokes if abs(a.x - q.x) < 0.05 and abs(a.y - q.y) > 0.12 * box.height]
                lines_ = [(a, q) for a, q in strokes if abs(a.y - q.y) < 0.05 and abs(a.x - q.x) > 0.12 * box.width]
                corners = [[min(a.x, q.x, u.x, v.x), min(a.y, q.y, u.y, v.y), max(a.x, q.x, u.x, v.x), max(a.y, q.y, u.y, v.y)] for a, q in ups for u, v in lines_          # two axis lines that meet
                           if min(abs(p1 - p2) for p1 in (a, q) for p2 in (u, v)) < 1]
                if frames := corners + [list(d["rect"]) for d in page.get_drawings() if len(d["items"]) <= 4 and box.contains(d["rect"]) and 0.015 * box.get_area() < d["rect"].get_area() < 0.6 * box.get_area() and
                       (d["items"][0][0] == "re" or len(d["items"]) == 4 and all(i[0] == "l" for i in d["items"]) or len(d["items"]) == 3 and d.get("closePath"))]:
                    p["frames_inside"] = [[round(v, 1) for v in r] for r in frames]          # an inset or a legend: its symbols and curves are not on this scale
                if ends := [n for n, rs in (("y", over), ("x", behind)) if rs]:
                    p["axis_ends"] = ends
    segments, boxes = segments_and_boxes(page, words, marker_like, [pymupdf.Rect(p["bbox_pt"]) for p in pans if p["x_axis"] or p["y_axis"]])
    res = {"file": path, "reads": READS, "page_size_pt": [W, Hh], "x_axis": xfit, "y_axis": yfit,
           "markers": markers, "paths": paths, "segments": segments, "filled_boxes": boxes,
           "panels": pans,
           "text_blocks": _text_blocks(page)}
    if axis_cal:
        res["axis_calibration"] = axis_cal
    return res


def drawn_region(page, number):
    """The area of a figure drawn in LaTeX (TikZ, pgfplots, a table of symbols), found from its caption: the drawings and figure-sized
    text lines above the "Figure N:" line, in the caption's column, up to the first line of body text or a gap; when there are none, those below it."""
    lines_ = [(l, b) for b in page.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]]
    txt = lambda l: "".join(s["text"] for s in l["spans"]).strip()
    hit = next(((l, b) for l, b in lines_ if re.match(rf"(?:Figure|FIGURE|Fig\.|FIG\.)\s*{re.escape(str(number))}\s*(?:[:.|]|$)", txt(l))), None)
    if hit is None:
        return None
    cap, block = pymupdf.Rect(hit[0]["bbox"]), pymupdf.Rect(hit[1]["bbox"])
    sizes = Counter()
    for l, _ in lines_:
        for s in l["spans"]:
            sizes[round(s["size"], 1)] += len(s["text"])
    body = sizes.most_common(1)[0][0]
    W = page.rect.width
    x0, x1 = (0, W) if block.width > 0.55 * W else (block.x0 - 15, block.x1 + 15)
    # a caption can be shorter than its figure: the text column it stands in is as wide as the lines of the text there
    mid = (block.x0 + block.x1) / 2
    column = sorted((r.width, r.x0, r.x1) for l, _ in lines_ if (r := pymupdf.Rect(l["bbox"])).x0 <= mid <= r.x1 and r.width > 0.3 * W and max(s["size"] for s in l["spans"]) >= body - 0.3)
    if column and x1 - x0 < W:
        x0, x1 = min(x0, column[len(column) // 2][1] - 5), max(x1, column[len(column) // 2][2] + 5)
    # above the caption, or below it: where something is drawn, and not the last short line of a paragraph
    drawn = [pymupdf.Rect(d["rect"]) for d in page.get_drawings()] + [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    sides = [r for above in (True, False) if (r := _drawn_beside(page, lines_, cap, block, x0, x1, body, above))]
    return max(sides, key=lambda r: (any(r.contains(pymupdf.Point((d.x0 + d.x1) / 2, (d.y0 + d.y1) / 2)) for d in drawn), r.get_area()), default=None)


def _drawn_beside(page, lines_, cap, block, x0, x1, body, above):
    """The drawings and small lines that follow each other from the caption upwards (or downwards)."""
    inside = lambda r: x0 <= (r.x0 + r.x1) / 2 <= x1 and (r.y1 <= cap.y0 + 1 if above else r.y0 >= block.y1 - 1)
    thick = lambda r: r + (-0.5, -0.5, 0.5, 0.5) if r.is_empty else r          # a straight line has no area, and a union would leave it out
    items = [(r, False) for r in [thick(pymupdf.Rect(d["rect"])) for d in page.get_drawings()] + [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()] if inside(r) and r.height < 0.8 * page.rect.height]
    rows = []               # wide word spaces cut a printed line into pieces
    for l, _ in sorted(lines_, key=lambda x: (round(x[0]["bbox"][3]), x[0]["bbox"][0])):
        r = pymupdf.Rect(l["bbox"])
        if inside(r) and r != cap:
            text, size = "".join(s["text"] for s in l["spans"]), max(s["size"] for s in l["spans"])
            if rows and abs(rows[-1][0].y1 - r.y1) < 2 and 0 <= r.x0 - rows[-1][0].x1 < 1.5 * size:          # labels of two panels stand further apart
                rows[-1] = (rows[-1][0] | r, f"{rows[-1][1]} {text}", max(rows[-1][2], size))
            else:
                rows.append((r, text, size))
    for r, text, size in rows:
        prose = len(re.findall(r"[A-Za-z]{2,}", text)) >= 8 and size >= 0.75 * body or size >= body - 0.3 and r.width > 0.5 * min(block.width, x1 - x0) and len(re.findall(r"[A-Za-z]{2,}", text)) >= 4
        items.append((r, prose and not text.lstrip().startswith("(")))
    region, edge = None, cap.y0 if above else block.y1
    for r, body_line in sorted(items, key=lambda it: -it[0].y1 if above else it[0].y0):
        gap = edge - r.y1 if above else r.y0 - edge
        if body_line or gap > (14 if above and region is not None else 24):     # LaTeX's skip above a caption is wider
            break
        region = pymupdf.Rect(r) if region is None else region | r
        edge = min(edge, r.y0) if above else max(edge, r.y1)
    return region


def crop_drawn(P, f, out_pdf):
    """Copy the printed area of a LaTeX-drawn figure out of raw/paper.pdf into its own one-page PDF (vector)."""
    src = pymupdf.open(P / "raw/paper.pdf")
    pg = int(f["page"]) if str(f.get("page") or "").isdigit() else 0
    order = ([pg - 1] if 1 <= pg <= len(src) else []) + list(range(len(src)))
    for pno in dict.fromkeys(order):
        reg = drawn_region(src[pno], f["number"])
        if reg is None or reg.is_empty:
            continue
        reg = (reg + (-4, -4, 4, 4)) & src[pno].rect
        doc = pymupdf.open()
        doc.new_page(width=reg.width, height=reg.height).show_pdf_page(pymupdf.Rect(0, 0, reg.width, reg.height), src, pno, clip=reg)
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out_pdf)
        return {"pdf": "raw/paper.pdf", "page": pno + 1, "bbox_pt": [round(v, 1) for v in reg]}
    return None


def not_measured(path, name, reason):
    """What is saved for a figure that this run could not measure. The file of an earlier run keeps its numbers, with the reason in it: chart_values.py does not publish them as if they were current."""
    if not mark_stale(path, reason):                 # with every field that another stage reads
        path.write_text(json.dumps({"file": name, "reads": READS, "stale": reason, "x_axis": None, "y_axis": None, "markers": [], "paths": [], "segments": [], "filled_boxes": [], "text_blocks": [], "panels": []}))


def paper_mode(paper):
    from pathlib import Path
    P = Path(paper)
    man = json.loads((P / "work/manifest.json").read_text())
    out_dir = P / "work/charts"
    out_dir.mkdir(parents=True, exist_ok=True)
    done = set()
    for f in man["figures"]:
        for s in f.get("sources") or []:
            if not s.lower().endswith(".pdf") or s in done:
                continue
            done.add(s)
            if not (source := figure_source(P, s, man.get("src_root", "raw/src"))):
                print(f"WARNING chart_points {s}: not there, or it leads out of the paper's folder")
                mark_stale(out_dir / f"{chart_stem(s)}.json", "its file is not in the paper's folder")          # nothing new is written for a name that can lead anywhere
                continue
            try:
                res = analyse(str(source), f.get("caption") or "")
            except Exception as e:  # one odd figure must not stop the run
                print(f"WARNING chart_points {s}: {e}")
                not_measured(out_dir / f"{chart_stem(s)}.json", s, f"its measurement stopped with an error ({type(e).__name__})")
                continue
            (out_dir / f"{chart_stem(s)}.json").write_text(json.dumps(
                res, indent=1, ensure_ascii=False, default=lambda o: list(o) if hasattr(o, "__iter__") else str(o)))
    # a figure drawn in the LaTeX itself (TikZ, pgfplots) has no figure file: its printed area is cropped from the PDF
    drawn = 0
    for f in man["figures"]:
        # assemble_pdf already lists its vector crops in sources. Recropping an image by its caption would create an empty drawing.
        if man.get("route") == "pdf" and not f.get("sources"):
            mark_stale(out_dir / f"{f['id']}.json", "no vector drawing was extracted for this figure in the PDF")
            continue
        if f.get("sources") and (not f.get("drawn_in_tex") or any(s.lower().endswith(".pdf") for s in f["sources"])) or not f.get("number") or f.get("parent"):
            continue            # the words of a part (a) are in the area of its figure
        crop = P / "work/figsrc" / f"{f['id']}.pdf"
        try:
            where = crop_drawn(P, f, crop)
            if where is None:
                print(f"WARNING chart_points {f['id']}: caption \"Figure {f['number']}:\" not found in raw/paper.pdf")
                mark_stale(out_dir / f"{f['id']}.json", "it is drawn in the LaTeX, and its caption was not found in the PDF")          # most of these are images: nothing new is written for them
                continue
            res = analyse(str(crop), f.get("caption") or "")
        except Exception as e:
            print(f"WARNING chart_points {f['id']}: {e}")
            not_measured(out_dir / f"{f['id']}.json", f["id"], f"its measurement stopped with an error ({type(e).__name__})")
            continue
        res["file"] = f"work/figsrc/{f['id']}.pdf"
        res["crop_of"] = where
        (out_dir / f"{f['id']}.json").write_text(json.dumps(
            res, indent=1, ensure_ascii=False, default=lambda o: list(o) if hasattr(o, "__iter__") else str(o)))
        drawn += 1
    print(f"chart_points: {len(done)} vector figures" + (f", {drawn} drawn in the LaTeX (cropped from raw/paper.pdf)" if drawn else ""))


if __name__ == "__main__":
    if sys.argv[1] == "--paper":
        paper_mode(sys.argv[2])
        sys.exit(0)
    res = analyse(sys.argv[1])
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    s = json.dumps(res, indent=1, ensure_ascii=False, default=lambda o: list(o) if hasattr(o, "__iter__") else str(o))
    if out:
        open(out, "w").write(s)
    else:
        print(s)
