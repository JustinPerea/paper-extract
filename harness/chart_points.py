#!/usr/bin/env python3
"""Stage 4: recover data from vector (PDF) charts — no OCR, no pixel guessing.

For each figure PDF: read tick labels + tick/grid line positions, fit a linear axis map
(residual reported), then convert every marker shape (circle/diamond/square paths) and
every curve/arrow path endpoint into data coordinates. Solid straight segments and filled boxes are
listed with colour, effective opacity (including alpha set outside Form XObjects) and the nearest word,
for figures that encode values that way (attention maps). Also dumps all text blocks so an agent can
label diagrams with exact strings.

usage: chart_points.py <figure.pdf> [--out file.json]
       chart_points.py --paper <paper_dir>   (every PDF figure in work/manifest.json -> work/charts/<stem>.json)
Output is evidence for an agent to interpret; semantic labels (which marker is which series)
are assigned by nearest text and must be checked against the rendered image.
"""
import json, re, sys
from collections import Counter
import numpy as np
import pymupdf
from pdftext import script_words


def parse_num(s):
    m = re.fullmatch(r"([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([kKmM%]?)", s.strip())
    if not m:
        return None
    v = float(m.group(1).replace("−", "-").replace(",", ""))
    return v * {"k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}.get(m.group(2), 1)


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

def fit_axis(labels, line_pos, along):
    """labels: [(value, center_pos)]; snap each to nearest tick/grid line within 8pt."""
    pts = []
    for v, c in labels:
        near = [p for p in line_pos if abs(p - c) < 8]
        pos = min(near, key=lambda p: abs(p - c)) if near else c
        pts.append((v, pos, bool(near)))
    if len(pts) < 2 or len({p[0] for p in pts}) < 2:     # equal "ticks" are subscripts in a diagram, not an axis
        return None
    x = np.array([p[1] for p in pts]); v = np.array([p[0] for p in pts])
    m, c = np.polyfit(x, v, 1)
    resid = float(np.abs(m * x + c - v).max())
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


def tick_runs(nums, axis, H, V):
    """Runs of numeric tick labels: one column (shared right edge, values falling down the page) for a y axis, one
    row (shared baseline, values rising to the right) for an x axis. A column or row is split where the values turn
    back (the next panel starts), and a run whose labels are not evenly spaced for their values is split at its
    widest gap until each part is (a linear axis; 0, 5, 10, 20 with 20 twice as far is one run). A run must be
    drawn as an axis: a spine along it, or tick marks lined up with at least two of its labels (labels of different
    panels can share an edge or a baseline by chance)."""
    if axis == "y":
        groups, pos = _clusters(nums, lambda n: n[1][2], 2.5), lambda n: (n[1][1] + n[1][3]) / 2
    else:
        groups, pos = _clusters(nums, lambda n: n[1][3], 2.0), lambda n: (n[1][0] + n[1][2]) / 2
    sign = -1 if axis == "y" else 1
    runs = []
    for g in groups:
        g = sorted(g, key=pos)
        cur = g[:1]
        for a, b in zip(g, g[1:]):
            if sign * (b[0] - a[0]) <= 0 or pos(b) - pos(a) < 1:
                runs.append(cur)
                cur = []
            cur.append(b)
        runs.append(cur)

    def linear(r):
        if len(r) < 3:
            return True
        p = np.array([pos(n) for n in r]); v = np.array([n[0] for n in r])
        m, c = np.polyfit(p, v, 1)
        return np.abs(m * p + c - v).max() <= 0.02 * (v.max() - v.min())

    def drawn(r):
        ws = [w for _, w in r]
        if axis == "y":
            x1, lo, hi = max(w[2] for w in ws), min(pos(n) for n in r), max(pos(n) for n in r)
            if any(x1 - 1 <= l[0] <= x1 + 15 and l[1] <= lo + 2 and l[2] >= hi - 2 for l in V):
                return True
            return sum(any(abs(l[0] - pos(n)) < 2.5 and x1 - 1 <= l[1] <= x1 + 15 for l in H) for n in r) >= 2
        y0, lo, hi = min(w[1] for w in ws), min(pos(n) for n in r), max(pos(n) for n in r)
        if any(y0 - 15 <= l[0] <= y0 + 1 and l[1] <= lo + 2 and l[2] >= hi - 2 for l in H):
            return True
        return sum(any(abs(l[0] - pos(n)) < 2.5 and y0 - 15 <= l[2] <= y0 + 1 for l in V) for n in r) >= 2

    keep = []
    while runs:
        r = runs.pop()
        if len(r) < 2:
            continue
        if linear(r):
            if drawn(r):
                keep.append(r)
            continue
        k = max(range(1, len(r)), key=lambda i: pos(r[i]) - pos(r[i - 1]))
        runs += [r[:k], r[k:]]
    return sorted(keep, key=lambda r: (pos(r[0]), r[0][1][0]))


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


def _words_in(words, x0, y0, x1, y1):
    return [w for w in words if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1]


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


def _line_text(ws):
    dirs = [_dir(w) for w in ws]
    if ws and dirs and all(dirs):                       # a label set vertically: read along its direction
        up = dirs[0][1] < 0
        return " ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[0]), -w[3] if up else w[1])))
    return " ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[3]), w[0]))) or None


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
    plain = rows_of(words)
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


def _axes(page, ycols, xrows, H, V):
    """The plot area of each y-axis tick column, with the x-axis tick row printed just below it if there is one."""
    found = []
    for yc in ycols:
        yx0, yx1 = min(w[0] for _, w in yc), max(w[2] for _, w in yc)
        ys = [(w[1] + w[3]) / 2 for _, w in yc]
        top, bot = min(ys), max(ys)
        spine = [l for l in V if yx1 - 1 <= l[0] <= yx1 + 15 and l[1] <= top + 2 and l[2] >= bot - 2]
        left = min(spine, key=lambda l: l[0]) if spine else None
        if left:
            top, bot = min(top, left[1]), max(bot, left[2])
        xl = left[0] if left else yx1 + 2
        cand = [r for r in xrows if bot - 6 <= min(w[1] for _, w in r) <= bot + 25
                and xl - 15 <= (r[0][1][0] + r[0][1][2]) / 2 <= xl + 0.6 * page.rect.width]
        xr = min(cand, key=lambda r: (min(w[1] for _, w in r) - bot, (r[0][1][0] + r[0][1][2]) / 2 - xl), default=None)
        base = [l for l in H if abs(l[0] - bot) < 3 and l[1] <= xl + 3]
        if base:
            right = max(l[2] for l in base)
        elif xr:
            cs = [(w[0] + w[2]) / 2 for _, w in xr]
            right = cs[-1] + 0.5 * (cs[-1] - cs[0]) / max(len(cs) - 1, 1)
        else:
            nxt = [min(w[0] for _, w in c) for c in ycols if c is not yc and min(w[0] for _, w in c) > yx1 + 10
                   and min((w[1] + w[3]) / 2 for _, w in c) < bot and max((w[1] + w[3]) / 2 for _, w in c) > top]
            right = min(nxt) - 5 if nxt else page.rect.width
        found.append((yc, xr, yx0, pymupdf.Rect(xl, top - 2, right + 2, bot + 2)))
    return found


def panels(page, words, H, V):
    """Every axis pair in the figure, found from its tick labels: a y-axis tick column, with the x-axis tick row
    printed just below it (or no x row: a categorical axis, as in bar charts). Each panel gets its own linear fits
    and the marks inside its plot area in data units: markers (2-15 pt), bars (filled rectangles standing on a
    common baseline, with the category word printed under them and the legend entry of their colour), lines
    (stroked polylines) and, for marks under 2 pt (scatter clouds), only their count and range. A panel with both
    axes but no vector marks is kept (its data is an embedded image: measure it with the fits)."""
    nums = [(v, w) for w in words if (v := parse_num(w[4])) is not None]
    # an x-axis "0" printed under the y-axis "0" can join that column: words of x rows of 3+ labels are not y ticks;
    # two y labels of side-by-side panels can sit on one baseline: an x row using a y column's words is dropped
    xrows = tick_runs(nums, "x", H, V)
    on_x = {id(w) for r in xrows if len(r) >= 3 for _, w in r}
    ycols = tick_runs([n for n in nums if id(n[1]) not in on_x], "y", H, V)
    on_y = {id(w) for c in ycols for _, w in c}
    xrows = [r for r in xrows if not any(id(w) in on_y for _, w in r)]
    plain = [w for w in words if parse_num(w[4]) is None]
    drawings = page.get_drawings()
    images = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    page_area = page.rect.get_area()
    clips = [pymupdf.Rect(d["scissor"]) for d in page.get_drawings(extended=True)
             if d["type"] == "clip" and d.get("scissor") and pymupdf.Rect(d["scissor"]).get_area() < 0.9 * page_area]

    def plot_box(r):
        """The plot area a line is clipped to: the largest clip rectangle holding the line (matplotlib, MATLAB and
        pgfplots clip curves to the axes box; MATLAB adds a clip per line inside it)."""
        hold = [c for c in clips if c.x0 - 0.5 <= r.x0 and c.y0 - 0.5 <= r.y0 and r.x1 <= c.x1 + 0.5 and r.y1 <= c.y1 + 0.5
                and min(abs(c.x0 - r.x0), abs(c.y0 - r.y0), abs(c.x1 - r.x1), abs(c.y1 - r.y1)) < 0.3]
        return max(hold, key=lambda c: c.get_area()) if hold else None
    found = _axes(page, ycols, xrows, H, V)
    regions = [f[3] for f in found]
    swatches, vbars = [], []                  # (x, y, colour, dashes, label) and (x, y_top, y_bottom, colour)
    for d in drawings:
        if d["type"] != "s" or {it[0] for it in d["items"]} != {"l"}:
            continue
        col = tuple(round(v, 3) for v in d.get("color") or [])
        for it in d["items"]:
            a, b = it[1], it[2]
            if abs(a.x - b.x) < 0.05 and abs(a.y - b.y) > 0.5:
                vbars.append(((a.x + b.x) / 2, min(a.y, b.y), max(a.y, b.y), col))
        subs = _subpaths(d["items"])
        if len(subs) == 1 and all(abs(p.y - subs[0][0].y) < 0.05 for p in subs[0]):
            a, b = min(subs[0], key=lambda p: p.x), max(subs[0], key=lambda p: p.x)
            if 5 <= abs(a.x - b.x) <= 40:
                x1 = max(a.x, b.x)
                row = sorted((w for w in words if abs((w[1] + w[3]) / 2 - a.y) < 4 and 0 <= w[0] - x1 < 12), key=lambda w: w[0])
                if row:
                    lab, last = [], row[0][0]
                    for w in sorted((w for w in words if abs((w[1] + w[3]) / 2 - a.y) < 4 and w[0] >= x1), key=lambda w: w[0]):
                        if w[0] - last > 8:
                            break
                        lab.append(w)
                        last = w[2]
                    swatches.append(((a.x + b.x) / 2, a.y, col, d.get("dashes"), " ".join(w[4] for w in lab) or None))
    # a line of words between two panels is the x-axis label of the panel above (measured from its tick labels) or
    # the title of the panel below, whichever it is closer to
    role = {}
    cat_rows = set()                     # the category labels under a bar chart are neither a title nor a label
    for yc, xr, _, r in found:
        if xr is None:
            below = [w for w in plain if r.x0 <= (w[0] + w[2]) / 2 <= r.x1 and r.y1 - 2 <= w[1] <= r.y1 + 20]
            top_line = min((w[1] for w in below), default=0)
            cat_rows |= {id(w) for w in below if w[1] <= top_line + 8}
    for w in plain:
        if not _upright(w) or id(w) in cat_rows \
                or any(r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for r in regions):
            continue
        cx, cy, opts = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2, []
        for yc, xr, _, r in found:
            if r.x0 <= cx <= r.x1:
                if 0 <= r.y0 - cy <= 25:
                    opts.append((r.y0 - cy, "title", id(r)))
                if xr and 0 <= cy - max(v[3] for _, v in xr) <= 25:
                    opts.append((cy - max(v[3] for _, v in xr), "x_label", id(r)))
        if opts:
            role[id(w)] = min(opts)[1:]
    out = []
    for yc, xr, yx0, region in found:
        others = [r for r in regions if r is not region]
        inside_other = lambda w: any(r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for r in others)
        mine = lambda kind: [w for w in plain if role.get(id(w)) == (kind, id(region))]
        xl, top, right, bot = region.x0, region.y0 + 2, region.x1 - 2, region.y1 - 2
        # ticks snap only to strokes that touch the axis (tick marks, grid lines): a flat stretch of a data curve near
        # a label would otherwise win
        yfit = fit_axis([(v, (w[1] + w[3]) / 2) for v, w in yc], [l[0] for l in H if l[1] <= xl + 6 and l[2] >= xl - 6], "y")
        xfit = fit_axis([(v, (w[0] + w[2]) / 2) for v, w in xr], [l[0] for l in V if l[1] <= bot + 6 and l[2] >= bot - 6], "x") \
            if xr else None
        tx = (lambda px: round(xfit["slope"] * px + xfit["intercept"], 6)) if xfit else (lambda px: None)
        ty = lambda py: round(yfit["slope"] * py + yfit["intercept"], 6)
        markers, boxes, lines_, cloud = [], [], [], []
        for d in drawings:
            r = d["rect"]
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            if not region.contains(pymupdf.Point(cx, cy)):
                continue
            kinds = "".join(it[0] for it in d["items"])
            if r.width < 2 and r.height < 2 and d["type"] in ("f", "fs"):
                if max(r.width, r.height) >= 0.3:      # smaller fills are drawing dust, not data
                    cloud.append((cx, cy))
            elif d["type"] in ("f", "fs") and kinds == "re" and r.width >= 0.8 and r.width < 0.8 * region.width \
                    and r.height < 0.98 * region.height:
                boxes.append(d)                  # a bar, a legend swatch or a square marker: decided below
            elif 2 <= r.width < 15 and abs(r.width - r.height) < 1.5 and d["type"] in ("f", "fs") \
                    and (set(kinds) == {"c"} or kinds in ("llll", "qu", "lll")):
                if kinds == "lll":
                    cx, cy = (sum(it[1].x for it in d["items"]) / 3, sum(it[1].y for it in d["items"]) / 3)
                markers.append({"shape": "circle" if set(kinds) == {"c"} else {"llll": "diamond_or_square", "qu": "square",
                                "lll": "triangle"}[kinds], "size_pt": round(r.width, 2), "x": tx(cx), "y": ty(cy),
                                "center_pt": [round(cx, 1), round(cy, 1)], "fill": d.get("fill")})
            elif 2 <= r.width < 15 and abs(r.width - r.height) < 1.5 and d["type"] == "s" and set(kinds) == {"c"}:
                markers.append({"shape": "open_circle", "size_pt": round(r.width, 2), "x": tx(cx), "y": ty(cy),
                                "center_pt": [round(cx, 1), round(cy, 1)], "stroke": d.get("color")})
            elif d["type"] == "s" and set(kinds) == {"l"}:
                subs = _subpaths(d["items"])
                small = 2 <= r.width < 15 and 2 <= r.height < 15 and abs(r.width - r.height) < 1.5
                if small and len(subs) == 2 and all(len(s) == 2 for s in subs):
                    markers.append({"shape": "cross", "size_pt": round(r.width, 2), "x": tx(cx), "y": ty(cy),
                                    "center_pt": [round(cx, 1), round(cy, 1)], "stroke": d.get("color")})
                    continue
                if small and len(subs) == 1 and len(subs[0]) in (4, 5) and subs[0][0] == subs[0][-1]:
                    vx = subs[0][:-1]          # a closed outline: a triangle sits on its centroid, not its box centre
                    gx, gy = sum(p.x for p in vx) / len(vx), sum(p.y for p in vx) / len(vx)
                    markers.append({"shape": "open_triangle" if len(vx) == 3 else "open_square_or_diamond",
                                    "size_pt": round(r.width, 2), "x": tx(gx), "y": ty(gy),
                                    "center_pt": [round(gx, 1), round(gy, 1)], "stroke": d.get("color")})
                    continue
                for pts in subs:
                    if all(abs(p.x - pts[0].x) < 0.5 for p in pts) or all(abs(p.y - pts[0].y) < 0.5 for p in pts):
                        continue                 # grid, tick and axis lines
                    ln = {"stroke": d.get("color"), "width": round(d.get("width") or 0, 2),
                          "dashes": d.get("dashes"), "points": [[tx(p.x), ty(p.y)] for p in pts], "_pts": pts}
                    box = plot_box(r)
                    edge = [k for k, p in enumerate(pts) if box is not None and (
                        min(abs(p.x - box.x0), abs(p.x - box.x1)) < 0.3 or min(abs(p.y - box.y0), abs(p.y - box.y1)) < 0.3)]
                    if edge:
                        # the curve leaves the plot area here and is cut at its edge: these vertices are the axis
                        # limit, not data values
                        ln["clipped_vertices"] = edge
                    lines_.append(ln)
        for l in lines_:                         # a vertex under a data marker is a plotted value, not a cut
            if l.get("clipped_vertices"):
                keep = [k for k in l["clipped_vertices"] if not any(
                    abs(m["center_pt"][0] - l["_pts"][k].x) <= 1.5 and abs(m["center_pt"][1] - l["_pts"][k].y) <= 1.5
                    for m in markers)]
                if keep:
                    l["clipped_vertices"] = keep
                else:
                    del l["clipped_vertices"]
        filled = {tuple(m["center_pt"]) for m in markers if m["shape"] != "open_circle"}
        markers = [m for m in markers if m["shape"] != "open_circle" or not any(
            abs(m["center_pt"][0] - a) <= 0.3 and abs(m["center_pt"][1] - b) <= 0.3 for a, b in filled)]  # outline of a filled marker
        # a line's series: the legend swatch of its colour (a short horizontal stroke with words to its right), preferring
        # one inside this panel; an error bar: a vertical stroke of the line's colour through a vertex
        key = lambda c: tuple(round(v, 3) for v in c or [])
        for l in lines_:
            sw = [s for s in swatches if s[2] == key(l["stroke"]) and s[3] == l["dashes"]] or \
                 [s for s in swatches if s[2] == key(l["stroke"])]
            sw.sort(key=lambda s: not region.contains(pymupdf.Point(s[0], s[1])))
            l["series"] = sw[0][4] if sw else None
            bars_ = [v for v in vbars if v[3] == key(l["stroke"]) and region.contains(pymupdf.Point(v[0], (v[1] + v[2]) / 2))
                     and v[2] - v[1] < 0.9 * region.height]
            eb = []
            for p in l.pop("_pts"):
                hit = [v for v in bars_ if abs(v[0] - p.x) < 0.6 and v[1] - 0.5 <= p.y <= v[2] + 0.5]
                if hit:
                    v = min(hit, key=lambda v: abs((v[1] + v[2]) / 2 - p.y))
                    eb.append({"x": tx(p.x), "y": ty(p.y), "lo": ty(v[2]), "hi": ty(v[1])})
            if eb:
                l["error_bars"] = eb
        bars, legend = [], {}
        edges = Counter(round(b["rect"].y1 * 2) / 2 for b in boxes) + Counter(round(b["rect"].y0 * 2) / 2 for b in boxes)
        baseline = edges.most_common(1)[0][0] if edges and edges.most_common(1)[0][1] >= 2 else None
        if baseline is not None:
            baseline = float(np.median([e for b in boxes for e in (b["rect"].y0, b["rect"].y1) if abs(e - baseline) < 0.6]))
        swatch_x = [b["rect"].x0 for b in boxes]
        below = [w for w in plain if region.y1 - 2 <= w[1] <= region.y1 + 20]
        band = [w for w in below if w[1] <= min((v[1] for v in below), default=0) + 8]
        for b in boxes:
            r = b["rect"]
            on = baseline is not None and (abs(r.y1 - baseline) < 0.6 or abs(r.y0 - baseline) < 0.6)
            if not on:
                row = sorted((w for w in plain if abs((w[1] + w[3]) / 2 - (r.y0 + r.y1) / 2) < 4 and w[0] >= r.x1),
                             key=lambda w: w[0])
                if row and row[0][0] - r.x1 < 12 and r.width <= 25 and r.height <= 12:   # a legend swatch
                    stop = min((x for x in swatch_x if x > r.x1), default=1e9)
                    lab, last = [], row[0][0]
                    for w in row:
                        if w[0] >= stop or w[0] - last > 8:
                            break
                        lab.append(w)
                        last = w[2]
                    legend[tuple(round(c, 3) for c in b.get("fill") or [])] = " ".join(w[4] for w in lab) or None
                elif 2 <= r.width < 15 and abs(r.width - r.height) < 1.5:
                    markers.append({"shape": "square", "size_pt": round(r.width, 2), "x": tx((r.x0 + r.x1) / 2),
                                    "y": ty((r.y0 + r.y1) / 2), "center_pt": [round((r.x0 + r.x1) / 2, 1),
                                    round((r.y0 + r.y1) / 2, 1)], "fill": b.get("fill")})
                continue
            bars.append({"x_center_pt": round((r.x0 + r.x1) / 2, 1), "width_pt": round(r.width, 2), "_x": (r.x0, r.x1),
                         "value": ty(r.y0 if abs(r.y1 - baseline) < 0.6 else r.y1), "baseline_value": ty(baseline),
                         "fill": [round(c, 3) for c in b.get("fill") or []]})
        # bars side by side (touching) form one category; category words are matched to the groups left to right
        # when their counts agree (rotated labels are anchored off-centre), else by nearest centre
        bars.sort(key=lambda b: b["_x"][0])
        groups = []
        for b in bars:
            if groups and b["_x"][0] - groups[-1][-1]["_x"][1] < max(0.3, 0.05 * (b["_x"][1] - b["_x"][0])):
                groups[-1].append(b)
            else:
                groups.append([b])
        cats = sorted(band, key=lambda w: (w[0] + w[2]) / 2)
        for i, g in enumerate(groups):
            gx = (g[0]["_x"][0] + g[-1]["_x"][1]) / 2
            cat = cats[i] if len(cats) == len(groups) else min(cats, key=lambda w: abs((w[0] + w[2]) / 2 - gx), default=None)
            for b in g:
                b["category_word"] = cat[4] if cat else None
                b["series"] = legend.get(tuple(b["fill"]))
                del b["_x"]
        under = [i for i in images if (i & region).get_area() > 0.25 * region.get_area()]
        if not (markers or bars or lines_ or cloud or (xfit and under)):
            continue                                  # a colour bar or a tick column with nothing to its right
        p = {"bbox_pt": [round(v, 1) for v in region], "x_axis": xfit, "y_axis": yfit, "x_categorical": xr is None,
             "title": _line_text(mine("title")), "x_label": _line_text(mine("x_label")),
             "y_label": _line_text(_words_in([w for w in plain if not inside_other(w)], yx0 - 30, region.y0, yx0 - 1,
                                             region.y1)),
             "markers": markers, "bars": bars, "lines": lines_}
        if cloud:
            xs, ys2 = [c[0] for c in cloud], [c[1] for c in cloud]
            g5 = lambda v: float(f"{v:.5g}") if v is not None else None
            p["point_cloud"] = {"n": len(cloud), "x_range": [tx(min(xs)), tx(max(xs))] if xfit else None,
                                "y_range": [ty(max(ys2)), ty(min(ys2))],
                                "points": [[g5(tx(cx)), g5(ty(cy))] for cx, cy in cloud]}
        if under and not (markers or bars or lines_ or cloud):
            p["image_only"] = "the data is an embedded image; measure positions in figure points and convert with the fits"
        out.append(p)
    return out


def analyse(path):
    page = pymupdf.open(path)[0]
    _vertical(page)
    words = page.get_text("words")
    W, Hh = page.rect.width, page.rect.height
    nums = [(parse_num(w[4]), w) for w in words if parse_num(w[4]) is not None]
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
    tx = lambda px: xfit["slope"] * px + xfit["intercept"] if xfit else None
    ty = lambda py: yfit["slope"] * py + yfit["intercept"] if yfit else None
    label_words = [w for w in words if parse_num(w[4]) is None]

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
            pts = [p for it in d["items"] for p in (it[1], it[-1])]
            paths.append({"kind": "curve", "start_pt": [round(pts[0].x, 1), round(pts[0].y, 1)],
                          "end_pt": [round(pts[-1].x, 1), round(pts[-1].y, 1)], "stroke": d.get("color"),
                          "dashes": d.get("dashes")})
        elif d.get("type") == "s" and kinds.startswith("l") and d.get("dashes") not in (None, "[] 0"):
            pts = [p for it in d["items"] for p in (it[1], it[-1])]
            paths.append({"kind": "dashed_polyline", "points_data": [[tx(p.x), ty(p.y)] for p in pts[::2] + [pts[-1]]],
                          "stroke": d.get("color"), "dashes": d.get("dashes")})
    marker_like = lambda d: 2 < d["rect"].width < 40 and abs(d["rect"].width - d["rect"].height) < 1.5
    pans = panels(page, words, H, V)
    segments, boxes = segments_and_boxes(page, words, marker_like, [pymupdf.Rect(p["bbox_pt"]) for p in pans])
    return {"file": path, "page_size_pt": [W, Hh], "x_axis": xfit, "y_axis": yfit,
            "markers": markers, "paths": paths, "segments": segments, "filled_boxes": boxes,
            "panels": pans,
            "text_blocks": _text_blocks(page)}


def drawn_region(page, number):
    """The area of a figure drawn in LaTeX (TikZ, pgfplots), found from its caption: the drawings and figure-sized
    text lines above the "Figure N:" line, in the caption's column, up to the first line of body text or a gap."""
    lines_ = [(l, b) for b in page.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]]
    txt = lambda l: "".join(s["text"] for s in l["spans"]).strip()
    hit = next(((l, b) for l, b in lines_ if re.match(rf"Figure\s+{re.escape(str(number))}\s*[:.]", txt(l))), None)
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
    inside = lambda r: x0 <= (r.x0 + r.x1) / 2 <= x1 and r.y1 <= cap.y0 + 1
    items = [(d["rect"], False) for d in page.get_drawings() if inside(d["rect"]) and d["rect"].height < 0.8 * page.rect.height]
    for l, _ in lines_:
        r = pymupdf.Rect(l["bbox"])
        if inside(r) and r != cap:
            items.append((r, max(s["size"] for s in l["spans"]) >= body - 0.3 and r.width > 0.5 * block.width))
    region, top = None, cap.y0
    for r, body_line in sorted(items, key=lambda it: -it[0].y1):
        if body_line or r.y1 < top - (14 if region is not None else 24):     # LaTeX's skip above a caption is wider
            break
        region = pymupdf.Rect(r) if region is None else region | r
        top = min(top, r.y0)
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
            try:
                res = analyse(str(P / man.get("src_root", "raw/src") / s))
            except Exception as e:  # one odd figure must not stop the run
                print(f"WARNING chart_points {s}: {e}")
                continue
            (out_dir / f"{Path(s).stem}.json").write_text(json.dumps(
                res, indent=1, ensure_ascii=False, default=lambda o: list(o) if hasattr(o, "__iter__") else str(o)))
    # a figure drawn in the LaTeX itself (TikZ, pgfplots) has no figure file: its printed area is cropped from the PDF
    drawn = 0
    for f in man["figures"]:
        if not f.get("drawn_in_tex") or any(s.lower().endswith(".pdf") for s in f.get("sources") or []) or not f.get("number"):
            continue
        crop = P / "work/figsrc" / f"{f['id']}.pdf"
        try:
            where = crop_drawn(P, f, crop)
            if where is None:
                print(f"WARNING chart_points {f['id']}: caption \"Figure {f['number']}:\" not found in raw/paper.pdf")
                continue
            res = analyse(str(crop))
        except Exception as e:
            print(f"WARNING chart_points {f['id']}: {e}")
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
