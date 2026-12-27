#!/usr/bin/env python3
"""Stage 5b: publish the values measured in charts as out/charts/<figure id>.csv and .json.

The chart stages leave what they measure in work/charts/, one file per source file, in the form each stage needs. This stage
collects it per figure, under the figure's id as the rest of out/ uses it. It measures nothing and rounds nothing: every value
is copied as it stands in work/charts/.

  CSV   one row per value: panel, series, x, y and what a bar, a category or an error bar needs (COLUMNS below).
  JSON  the same rows by panel and series, with the axes (label, unit, scale, printed tick labels), whether each axis could be
        calibrated, and how exact the values are.

Every row says how its value was obtained:
  from the drawing   chart_points.py converted the coordinates of the PDF's own lines and marks
  from pixels        raster_chart.py measured the chart in an image
  read by a model    crop_read.py: models looked at the image; "agreement" says whether they agree with each other and the pixels
A panel without a readable value axis gets no values and is listed under "panels_without_values" with the reason. Without a scale on
the x axis only bars and markers are kept: a line or a cloud of dots with heights alone is no data, and "values_left_out" says so.

out/charts/ is made again from nothing on every run, so a figure that is gone leaves no file. The line under a figure's caption in paper.md names its CSV
(views.link_values), and so does index.json.
usage: chart_values.py <paper_dir>
"""
import csv, io, json, math, pathlib, posixpath, re, shutil, sys
from figsource import chart_stem
from safetext import code, esc, harmless
from views import link_values

DRAWING, PIXELS, MODEL = "from the drawing", "from pixels", "read by a model"
ROTATED_AXES = "Unverified axes and values. Measurements follow the stored drawing. The exported x and y axes may be reversed. Check the printed page."
ROTATED_IMAGE = "Unverified image orientation. The source specifies a quarter turn. Check the printed page."
OLD_ROTATED_AXES = "Unverified axes and values. The image may be rotated. The displayed x and y axes may be reversed. Check the printed page."
COLUMNS = ["panel", "panel_name", "series", "legend_text", "colour", "dash", "line_width", "mark", "layer", "segment", "same_point", "category", "x", "y", "y_low", "y_high", "x_low", "x_high", "baseline",
           "y_axis", "how_obtained", "agreement", "readings", "note", "panel_left_out", "x_label", "x_unit", "y_label", "y_unit"]
SAID = ("elsewhere", "sides_open", "layers_open", "boxes_unread", "names_unread", "labels_unread", "labels_absent")          # what plot_areas.py says is missing from a plot
METHODS = {
    DRAWING: "chart_points.py: the coordinates of the lines and marks in the PDF, converted with a scale fitted to the printed tick labels. "
             "Symbols of a legend, the frame of the plot and arrowheads are left out where that is certain; where it is not, the value has a note",
    PIXELS: "raster_chart.py: positions in the image, converted with a scale fitted to the printed tick labels, which were read with OCR. Symbols of a "
            "legend and the drawn axes are left out where that is certain; where it is not, the value has a note",
    MODEL: "crop_read.py: a model looked at a crop of the image and estimated each value; with several runs the value is their median, and there is no value where they differ too much: that row has both readings instead. "
           "agreement: confirmed = the runs and the pixel measurement agree; runs agree = no pixel measurement at that x; one run = only "
           "one run gave the value; check = the runs or the pixels disagree, so look at the figure before using it",
}
_UNIT_WORD = (r"(?:%|‰|°|°?[CFK]|[kMGTPµμmnpfcdhd]?(?:s|m|g|L|l|Hz|eV|V|A|W|J|Pa|bar|N|T|mol|M|B|b|Da|pc|K)|sec|secs|seconds?|mins?|minutes?|h|hrs?|"
              r"hours?|d|days?|weeks?|months?|yrs?|years?|Å|AU|au|M_?[⊙☉]|dB|px|pixels?|[KMGT]i?B|bits?|bytes?|tokens?|kcal|cal|USD|\$|rpm|"
              r"a\.u\.|arb\. units|dex|mag|nats?|FLOPs?)")
_UNIT = re.compile(rf"(?:10\^?\{{?[−-]?\d+\}}?\s*)?{_UNIT_WORD}(?:\^?\{{?[−-]?[\d⁻⁰¹²³]+\}}?)?"
                   rf"(?:\s*[/·* ]\s*{_UNIT_WORD}(?:\^?\{{?[−-]?[\d⁻⁰¹²³]+\}}?)?)*")


def unit_of(label):
    """The unit an axis label prints in its last brackets, "Time (ms)" or "Flux [erg/s]", or that it is as a whole, "ms" or "Million JPY"; None when what stands there is no unit."""
    whole = (label or "").strip()
    if len(whole) > 1 and (re.fullmatch(r"(?:(?:thousand|million|billion|trillion)s?\s+(?:of\s+)?)?(?:JPY|USD|EUR|GBP|CNY|CHF|KRW|INR|yen|euros?|(?:US )?dollars?)", whole, re.I) or _UNIT.fullmatch(whole)):
        return whole
    m = re.search(r"[(\[]([^()\[\]]+)[)\]]\s*$", label or "")
    return m.group(1).strip() if m and _UNIT.fullmatch(m.group(1).strip()) else None


def _what(items):
    """A list of what a stage saw in a plot and did not measure, as words: "3 filled shapes, 1 curve"."""
    plural = lambda w, n: w if n == 1 else re.sub(r"^((?:[\w-]+ )*?)(error bar|edge|end|value|mark|line|stroke|stripe|cell|rectangle|shape|outline|curve|image|area|bar|bracket|piece|dot|band|triangle)\b", r"\1\2s",
                                                  re.sub(r"^box\b", "boxes", w), count=1)
    return ", ".join(f"{q['count']} {plural(q['what'], q['count'])}".replace("lines that goes on", "lines that go on") for q in items)


def _hex(c):
    """A PDF colour (0 to 1 per channel) as #rrggbb; None when it is not one."""
    c = [c[0]] * 3 if isinstance(c, (list, tuple)) and len(c) == 1 else c
    if not isinstance(c, (list, tuple)) or len(c) != 3:
        return None
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(255 * v))) for v in c)


def _axis(label, scale, ticks, **more):
    return {"label": label or None, "unit": unit_of(label), "scale": scale, "calibrated": bool(ticks), "printed_ticks": ticks, **more}


def _series(name, colour, mark, points, **more):
    points = [{k: v for k, v in p.items() if v is not None} for p in points]
    return {"name": name or None, "colour": colour, "mark": mark, **{k: v for k, v in more.items() if v}, "points": points}


def _clean(series):
    """The series without points that have no value, and without empty series. A line whose x axis has no numbers keeps its y."""
    held = lambda s, p: any(k in p for k in ("y", "y_low", "y_high", "x_end", "readings")) or "x" in p and ("category" in p or s["mark"] == "reference line")
    for s in series:
        s["points"] = [p for p in s["points"] if held(s, p)]
    return [s for s in series if s["points"]]


NO_X = "the scale of its x axis could not be read"
PIXEL_NOTE = "measured in the pixels of an image, where about two values in five were wrong in tests: compare it with the figure before use"
MODEL_NOTE = "read by a model and not confirmed by a measurement: compare it with the figure before use"
LEAVES = "the line leaves the plot behind this point: it is not joined to the next one"
GOES_ON = "from this point the line runs on to the edge of the plot and out of it: that piece is not given"
RETURNS = "the line comes back into the plot before this point: it is not joined to the one before"
GAPS = {"bends": "the image has the line elsewhere than on the straight connection", "covered": "something else lies over the line", "blank": "no ink of the line was found",
        None: "the line was not measured"}          # None: a file of an older version, which did not look
CUT = "the line is cut at the edge of the plot here: this is the limit of the axis, not a value"


def _needs_x(series):
    """(what can be used without a scale on the x axis, how many values cannot): a bar has a category and a marker its height."""
    keep = [s for s in series if s["mark"] == "bar" or s["mark"] == "reference line" and "y" in s["points"][0] or s["mark"].startswith("marker")]
    for s in keep:
        for p in s["points"] if s["mark"].startswith("marker") else []:
            p.pop("x", None)                             # a place on a scale that was not accepted is no value
            p["note"] = "; ".join(n for n in (p.get("note"), NO_X.replace("its", "the")) if n)
    return keep, sum(len(s["points"]) for s in series if s not in keep)


# ---------- the three kinds of files in work/charts/ ----------
def _drawn_axis(fit, label):
    if not fit:
        return _axis(label, None, [])
    scale = fit.get("scale") or "linear"
    err = "in units of the axis" if scale == "linear" else "in powers of ten"
    return _axis(label, scale, [t["value"] for t in fit.get("ticks") or []], **({"unit": fit["printed_unit"]} if fit.get("printed_unit") else {}),
                 largest_tick_label_error=fit.get("max_residual"), error_given=err, **({"one_point": abs(fit["slope"])} if fit.get("slope") else {}))


def _dash(d):
    """The dashes of a line in a word, with the pattern: "solid", "dotted [1 2]", "dashed [6 3]"."""
    n = [float(v) for v in re.findall(r"\d*\.?\d+", (d or "").split("]")[0])]
    if not n or not any(n):
        return "solid"
    n = n[:2] if len(n) > 2 and all(abs(v - n[k % 2]) < 0.02 for k, v in enumerate(n)) else n
    return ("dash-dotted" if len(n) > 2 else "dotted" if n[0] <= n[-1] * 0.7 and n[0] < 3 else "dashed") + " [" + " ".join(f"{v:g}" for v in n) + "]"


def _drawn_series(p, segment=0):
    """The series of one measurement. Points of lines have the number of their unbroken piece: only points with the same number are joined in the picture. segment: the last number used."""
    out = []
    said = lambda *ns: "; ".join(dict.fromkeys(n for n in ns if n)) or None
    twice = {tuple(m["vertex_of"]) for m in p.get("markers") or [] if m.get("vertex_of")}          # one point, drawn as a vertex of a line and as a mark
    same = lambda li, vi: f"{p.get('side', 'line')} {li + 1}, point {vi + 1}"
    for li, l in enumerate(p.get("lines") or []):
        cut, bars = set(l.get("clipped_vertices") or []), {e.get("at", (e["x"], e["y"])): e for e in l.get("error_bars") or []}
        per = {int(k): n for k, n in (l.get("point_notes") or {}).items()}
        right, across = l.get("points_y2") or [], {e["at"]: e for e in l.get("level_bars") or []}
        pts, breaks = [], set(l.get("breaks_after") or [])
        segment += 1
        for k, (x, y) in enumerate(l["points"]):
            segment += k - 1 in breaks
            e = bars.get(k) or bars.get((x, y)) or {}
            f = across.get(k) or {}
            pts.append({"x": x, "y": y, "y_low": e.get("lo"), "y_high": e.get("hi"), "x_low": f.get("lo"), "x_high": f.get("hi"),
                        "y_right_axis": right[k][1] if k < len(right) else None, "segment": segment, "same_point": same(li, k) if (li, k) in twice else None,
                        "note": said(CUT if k in cut else None, LEAVES if k in breaks else None, RETURNS if k - 1 in breaks else None, GOES_ON if k in (l.get("goes_on_at") or []) else None, per.get(k), e.get("note"), f.get("note"), l.get("note"))})
        out.append(_series(l.get("series"), _hex(l.get("stroke") or l.get("fill")), "line", pts, dash=_dash(l.get("dashes")), line_width=l.get("width"), drawn_as=l.get("kind"), legend_text=l.get("legend_text")))
    by = {}
    for m in p.get("markers") or []:
        by.setdefault((m.get("series"), _hex(m.get("stroke") or m.get("fill")), m.get("shape"), m.get("legend_text")), []).append(
            {"x": m.get("x"), "y": m.get("y"), "y_low": m.get("lo"), "y_high": m.get("hi"), **dict(zip(("x_low", "x_high"), m.get("across") or ())), "same_point": same(*m["vertex_of"]) if m.get("vertex_of") else None, "note": m.get("note")})
    out += [_series(name, colour, f"marker ({(shape or 'unknown').replace('_', ' ')})", pts, legend_text=text) for (name, colour, shape, text), pts in by.items()]
    by = {}
    for b in p.get("bars") or []:
        level = bool(b.get("level"))
        layer = f"{b['layer']} of {b['layers']}" if b.get("layer") else None
        if b.get("layer_from") == "order":
            b = {**b, "note": said(b.get("note"), "its layer is taken from the order in which the bars of this colour stand over each other")}
        by.setdefault((b.get("series"), _hex(b.get("fill")), level, layer, b.get("legend_text")), []).append(
            {"category": b.get("category_word"), "x": b.get("value") if level else b.get("at"), "y": b.get("at") if level else b.get("value"),
             "y_low": b.get("lo"), "y_high": b.get("hi"), **dict(zip(("x_low", "x_high"), b.get("edges") or ())), "baseline": b.get("baseline_value"), "note": b.get("note")})
    out += [_series(name, colour, "horizontal bar" if level else "bar", pts, layer=layer, legend_text=text) for (name, colour, level, layer, text), pts in by.items()]
    for b in p.get("bands") or []:
        out.append(_series(b.get("series"), _hex(b.get("fill")), "band", [{"x": q["x"], "y_low": q["lo"], "y_high": q["hi"], "note": said(q.get("note"), b.get("note"))} for q in b["points"]], legend_text=b.get("legend_text")))
    for l in p.get("reference_lines") or []:
        out.append(_series(None, _hex(l.get("stroke")), "reference line", [{"x": l.get("x"), "y": l.get("y"), "note": l.get("note")}], dash=_dash(l.get("dashes"))))
    if p.get("point_cloud"):
        out.append(_series(None, None, "dot", [{"x": x, "y": y} for x, y in p["point_cloud"]["points"]]))
    for h in p.get("header_bars") or []:
        out.append(_series(None, None, "strip above the plot", [{"x": g.get("x0"), "x_end": g.get("x1"), "colour": _hex(g.get("fill"))} for g in h["segments"]]))
    return out


def _exactness(p):
    """How far to trust the values of one panel of a drawing. The numbers come from random_charts.py."""
    loose = [a for a in ("x", "y") if (F := p.get(f"{a}_axis")) and F.get("snapped_to_lines") == 0]
    out = ("the place of each mark is taken from the PDF without rounding, and the scale is fitted to the tick marks at the printed numbers. In charts drawn from known data, "
           "values without a note were at most 0.35 points of the page from the true ones; one_point says what that is in units of the axis. A line has the points the "
           "drawing program kept: it can leave out points in the middle of a straight stretch. Programs that draw for a screen (D3, Vega) set the tick marks half a pixel beside "
           "the data, and the values are then off by as much")
    if loose:
        out += f". On the {' and '.join(loose)} axis no tick marks stand at the numbers: that scale is fitted to the middle of the printed numbers and can be off by two points"
    return out


OCR_NOTE = "the numbers of the axes are drawn as shapes and were read with OCR: compare the scale with the figure"


def _read_with_ocr(p):
    """(the plot with what is certain enough, or why nothing is). The numbers of its axes are shapes, and OCR read them. A scale counts when three or more of them stand at tick marks of
    their own, each within a tenth of a point; one taken from the plot beside it does not (1602.03837 Figure 4: 9.5% too high). A curve stored as its outline has two edges and no middle."""
    said = "its text is drawn as shapes, so its scale could not be read for certain"
    proven = lambda A: A and len(A.get("ticks") or []) >= 3 and (A.get("snapped_to_lines") or 0) >= 3 and A.get("slope") and (A.get("max_residual") or 0) <= 0.1 * abs(A["slope"])
    # chart_points.py marks a scale that it took from another plot; numbers at the same heights in two plots are no sign of it, both can be printed
    borrowed = [a for a in "xy" if (p.get(f"{a}_axis") or {}).get("shared")]
    if not (proven(p.get("x_axis")) and proven(p.get("y_axis"))):
        return p, said
    if borrowed:
        return p, f"its text is drawn as shapes, and its {' and its '.join(borrowed)} scale could only be taken from another plot of the figure"
    if p.get("y2_axis"):
        return p, "its text is drawn as shapes, and which of its two y axes a line belongs to is not known"
    if p.get("axis_ends"):
        return p, f"its text is drawn as shapes, and something is drawn at the end of its {' and its '.join(p['axis_ends'])} axis that can be a factor such as 1e6"
    # what stands in a frame in the plot is the symbol of a legend or the data of an inset
    X, Y = p["x_axis"], p["y_axis"]
    back = lambda A, v: ((math.log10(v) if A.get("scale") == "log10" else v) - A["intercept"]) / A["slope"] if A.get("scale") != "log10" or v > 0 else -1e9
    framed = lambda x, y: any(r[0] - 1 <= x <= r[2] + 1 and r[1] - 1 <= y <= r[3] + 1 for r in p.get("frames_inside") or [])
    lines = [{**l, "note": OCR_NOTE} for l in p.get("lines") or [] if not any(framed(back(X, x), back(Y, y)) for x, y in l["points"]) and l.get("stroke") and l.get("kind") == "polyline" and len(l["points"]) >= 20]
    # behind the last number that was read the axis can be broken or end in a label such as ">32" (1602.03837 Figure 4)
    ts = sorted(t["value"] for t in X["ticks"])
    last = ts[-1] + 0.6 * (ts[-1] - ts[-2]) if X.get("scale") != "log10" else None
    for l in lines:
        if last is not None and (far := {str(k): f"behind {ts[-1]:g}, the last number that was read on the x axis: the scale can end before this point" for k, (x, _) in enumerate(l["points"]) if x > last}):
            l["point_notes"] = {**(l.get("point_notes") or {}), **far}
    alike = {}
    for m in p.get("markers") or []:
        alike.setdefault((m.get("shape"), str(m.get("fill")), str(m.get("stroke"))), []).append(m)
    # marks of an inset can stand out of its frame a little: a look that stands mostly in a frame belongs to it
    all_ = alike
    alike = {k: [m for m in ms if not framed(*m["center_pt"])] for k, ms in alike.items() if sum(framed(*m["center_pt"]) for m in ms) < 0.4 * len(ms)}
    # a frame with a curve of its own is an inset, whose marks can stand anywhere near it; and a mark in the colour of the text can be a letter
    inset = any(sum(framed(back(X, x), back(Y, y)) for x, y in l["points"]) >= 3 for l in p.get("lines") or [])
    inky = lambda ms: max(ms[0].get("fill") or ms[0].get("stroke") or [0]) < 0.3
    n_inky = 0 if inset else sum(len(ms) for ms in alike.values() if len(ms) >= 5 and inky(ms))
    alike = {} if inset else {k: ms for k, ms in alike.items() if not (len(ms) >= 5 and inky(ms))}
    marks = [{**m, "note": OCR_NOTE} for ms in alike.values() if len(ms) >= 5 and "triangle" not in str(ms[0].get("shape")) for m in ms]          # a single circle can be a letter
    rest = len(p.get("lines") or []) - len(lines)
    # marks that are not given, by the reason
    framed_, few, three = 0, 0, 0
    for ms in () if inset else all_.values():
        if len(ms) >= 5 and inky(ms):
            continue
        into = sum(framed(*m["center_pt"]) for m in ms)
        left = len(ms) - into if into < 0.4 * len(ms) else 0
        framed_ += len(ms) - left
        three, few = three + left * ("triangle" in str(ms[0].get("shape"))), few + left * ("triangle" not in str(ms[0].get("shape")) and left < 5)
    gone = [{"what": what, "count": n} for n, what in ((sum(len(ms) for ms in all_.values()) if inset else 0, "mark beside an inset (whose they are, the plot's or the inset's, is not certain)"),
                                                       (n_inky, "mark in the colour of the text (a point or a letter)"), (framed_, "mark in a frame in the plot (the symbol of a legend, or a point of an inset or of the data)"), (three, "triangle, whose centre is not certain"),
                                                       (few, "mark of a look that fewer than five have (a letter, an annotation or a point)")) if n]
    if not lines and not marks:
        return p, said + (" and its curves are stored as filled outlines, as short pieces or as nodes of a smooth curve" if rest else "") + (f"; not given: {_what(gone)}" if gone else "")
    more = [{"what": "curve stored as a filled outline or in short pieces", "count": rest}] if rest else []
    return {"bbox_pt": p.get("bbox_pt"), "title": p.get("title"), "x_label": p.get("x_label"), "y_label": p.get("y_label"), "x_axis": p["x_axis"], "y_axis": p["y_axis"], "lines": lines,
            "markers": marks, "names_unread": "no series has a name and no axis has a label: the text of the plot is drawn as shapes", **{k: p[k] for k in (*SAID, "doubts", "scale_from") if p.get(k)}, "not_measured": [*(p.get("not_measured") or []), *more, *gone, *([{"what": "band or bar", "count": n}] if (n := len(p.get("bars") or []) + len(p.get("bands") or [])) else [])]}, None


def _from_drawing(P, rel, source, rotated=False):
    """The panels of one chart_points.py file."""
    ch = json.loads((P / rel).read_text())
    if ch.get("stale"):
        yield {"name": None, "letter": None, "source": source, "file": rel, "index": 0, "how": DRAWING, "side": None, "axes": {k: _axis(None, None, []) for k in "xy"}, "series": [], "left_out": 0, "not_measured": [],
               "remarks": [], "gaps": [], "exactness": "", "why": _stale(ch, rel, bool(ch.get("panels") or ch.get("markers") or ch.get("paths")))}
        return
    outlined, panels = ch.get("axis_calibration") == "ocr_vector", ch.get("panels") or []
    # a file of an older version, published again without measuring again
    reads = ch.get("reads") or []
    any_old = OLD_FILE if "page_size_pt" in ch and "two y axes" not in reads else None
    if not panels and ch.get("x_axis") and ch.get("y_axis"):      # rows and columns of numbers, but no plot area they belong to
        panels = [{"x_axis": ch.get("x_axis"), "y_axis": ch.get("y_axis"), "no_area": True}]
    pieces = {}
    for k, p in ((k, q) for k, p in enumerate(panels) for q in (p, p.get("right")) if q):          # a plot with two y axes is one plot with two measurements
        old = any_old or (OLD_SIDES if p.get("side") and "the printed side of each line" not in reads else None)
        axes = {"x": _drawn_axis(p.get("x_axis"), p.get("x_label")), "y": _drawn_axis(p.get("y_axis"), p.get("y_label"))}
        if p.get("y2_axis"):
            axes["y_right"] = _drawn_axis(p["y2_axis"], None)
        # Calibration describes the stored drawing. Even a perfect fit cannot tell which axis runs across the printed page.
        if rotated or p.get("sideways_ticks"):
            for axis in axes.values():
                axis.update(orientation="unverified", warning=ROTATED_AXES)
        why = None
        level = any(b.get("level") for b in p.get("bars") or [])
        if outlined:
            p, why = _read_with_ocr(p)
        elif p.get("no_area"):
            why = "no plot area was found around its numbers"
        elif not axes["y"]["calibrated"] and not level:
            why = (p.get("why") or {}).get("y") or "the scale of its y axis could not be read"
        elif p.get("image_only"):
            why = "its data is an image inside the drawing"
        series, left = ([] if why else _clean(_drawn_series(p, pieces.get(k, 0)))), 0
        pieces[k] = max([pieces.get(k, 0), *(q["segment"] for s in series for q in s["points"] if "segment" in q)])
        for q in (q for s in series for q in s["points"]) if old else ():
            q["note"] = "; ".join(n for n in (OLD_ROW[old], q.get("note")) if n)
        if level and not axes["y"]["calibrated"]:
            left = sum(len(s["points"]) for s in series if s["mark"] != "horizontal bar")
            series = [s for s in series if s["mark"] == "horizontal bar"]
        elif series and not axes["x"]["calibrated"]:
            series, left = _needs_x(series)
            why = (p.get("why") or {}).get("x") or NO_X if left and not series else None
        more = p.get("not_measured") or []
        if not series and not why and p.get("sides_open"):
            why = p["sides_open"] + (f"; {_what(more)}" if more else "")
        if not series and not why and more:
            rest = [w for w in more if not (p.get("boxes_unread") and w["what"].startswith("box of a box plot"))]
            why = "nothing in its plot area could be read as data: " + "; ".join([*([p["boxes_unread"]] if p.get("boxes_unread") else []), *([_what(rest)] if rest else [])])
        yield {"name": p.get("title"), "letter": p.get("letter"), "source": source, "file": rel, "index": k, "how": DRAWING, "side": p.get("side"), "axes": axes, "series": series, "left_out": left if series else 0,
               "not_measured": more, "remarks": [*([p["sides_from"]] if p.get("sides_from") else []), *(p.get("scale_from") or []), *(p.get("doubts") or []), *(p[k] for k in SAID if p.get(k))],
               "gaps": [*([old] if old else []), *(p[k] for k in SAID if p.get(k))],
               "exactness": _exactness(p),
               **({"why": "; ".join(w for w in (why or "no marks were found in its plot area", p.get("elsewhere")) if w)} if not series else {})}


OLD_FILE = ("this measurement was made by an older version, which did not look for a second y axis, or gave a line to the wrong one of two: if the plot has two, some of its values can stand on the wrong scale "
            "(run chart_points.py again)")
OLD_SIDES = ("this measurement was made by an older version, which gave a line to the left or the right y axis also where only the order of the drawing or an axis left over spoke for it: "
             "some of its values can stand on the wrong scale (run chart_points.py again)")
OLD_ROW = {OLD_FILE: "measured by an older version, which did not look for a second y axis, or gave a line to the wrong one of two",
           OLD_SIDES: "measured by an older version, which could give a line to the wrong one of two y axes"}


def _stale(ch, rel, numbers):
    """Why a work file of an earlier run is not published."""
    return f"{ch['stale']}, so nothing is known about its plots" + (f"; the numbers of an earlier run are in {rel}, and are not given here because this run did not find them" if numbers else "")


MODEL_GAP = "a model read one value for each mark: error bars, intervals and bands around them are not given"
IMAGE = ("this plot is an image: only its marks and lines are measured, no error bars, bands or bars without a printed value, and marks that touch, lie under something or are pale, "
         "and parts of lines, can be missing without being counted")
BEYOND = "value beyond the numbers of the x axis (of the plot beside it)"


def _pixel_series(p):
    """(series, {what was seen and is left out: how many}). Left out is what is wrong more often than right in charts whose data is known
    (harness/tests/random_charts.py --form png): bars, the dots of dotted lines, the edges of bands, straight lines across the plot, short pieces of lines, and
    lines beside bars, which are mostly the outlines of the bars."""
    out, gone = [], {}
    drop = lambda what, n: gone.update({what: gone.get(what, 0) + n}) if n else None
    width = p["plot_box_px"][2] - p["plot_box_px"][0] if p.get("plot_box_px") else 0
    # behind the last printed number an axis goes on for less than one step: what lies further out belongs to the plot beside it
    ticks = sorted(t[0] for t in (p.get("raw_x") or {}).get("ticks") or [])
    step = ticks[1] - ticks[0] if len(ticks) >= 3 and max(abs(b - a - (ticks[1] - ticks[0])) for a, b in zip(ticks, ticks[1:])) < 1e-6 * max(1, abs(ticks[-1])) else None
    away = lambda x: step is not None and isinstance(x, (int, float)) and not ticks[0] - 1.05 * step <= x <= ticks[-1] + 1.05 * step
    # bars of one plot have one width, and none of them is a square; a lone rectangle on the axis can be anything
    wide = sorted(b["px"][2] - b["px"][0] for s in p.get("series") or [] for b in s.get("bars") or [] if b.get("px"))
    common = wide[len(wide) // 2] if wide else 0
    # the pale colour of a band is its line's colour thinned with white: the edges of its area are no line
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)] if re.fullmatch(r"#[0-9a-f]{6}", c or "") else None
    strong = [b for s in p.get("series") or [] if (b := rgb(s.get("color"))) and max(b) - min(b) > 60]          # a grey line is no thinned black one

    def pale(c):
        c = rgb(c)
        for b in strong if c else []:
            share = [(255 - u) / (255 - v) for u, v in zip(c, b) if v < 215]
            if len(share) >= 2 and max(share) < 0.6 and max(share) - min(share) < 0.08 and all(u > 235 for u, v in zip(c, b) if v >= 215):
                return True
        return False
    segment = 0
    has_bars = not wide and any(s.get("bars") for s in p.get("series") or []) or len(wide) >= 2 and sum(abs(w - common) <= max(2, 0.12 * common) for w in wide) >= max(2, 0.6 * len(wide))
    for s in p.get("series") or []:
        c, more = s.get("color"), {"ink": "black or grey, by lightness" if s.get("neutral") else None}
        said = lambda **at: next((u["note"] for u in s.get("unsure") or [] if all(u.get(k) == v for k, v in at.items())), None)
        # a bar with its value printed over it, where both say the same, is certain; the other rectangles are more often wrong than right
        sure = [b for b in s.get("bars") or [] if b.get("agrees")]
        out.append(_series(None, c, "bar", [{"x": b.get("x"), "category": b.get("category"), "y": b["top"], "note": f"the figure prints {b['printed']:g} over this bar" + ("; its category was read with OCR" if b.get("category") else "")} for b in sure], **more))
        drop("rectangle (a bar, or a part of something else)", len(s.get("bars") or []) - len(sure))
        given = [m for m in s.get("markers") or [] if not has_bars and not away(m.get("x"))]
        if len(given) == 2 and all(m.get("px") for m in given) and abs(given[0]["px"][0] - given[1]["px"][0]) <= 2:          # one above the other and nothing else in this colour
            drop("end of an interval", 2)
            given = []
        out.append(_series(None, c, "marker", [{"x": m.get("x"), "y": m["y"], "note": m.get("note")} for m in given], **more))
        drop(BEYOND, sum(away(m.get("x")) for m in s.get("markers") or []) if not has_bars else 0)
        drop("mark beside bars", len(s.get("markers") or []) if has_bars else 0)
        drop("pale piece without a solid spot, beside a stronger ink of its hue (a blurred edge)", (s.get("edge_dots") or 0) + (s.get("edge_lines") or 0))
        drop("dot of a dotted line", len(s.get("dotted_line_dots") or []))
        dots, X = len(s.get("markers") or []), p.get("x_axis")
        for j, t in enumerate(s.get("curves") or []):
            reach = abs(t[-1][0] - t[0][0]) / (X["units_per_pixel"] if X else 1) if t else 0
            if pale(c):
                drop("edge of a filled band", 1)
                continue
            if has_bars or len(t) < 8 or reach < (0.5 if dots >= 5 else 0.2) * width:
                drop("short piece of a line" if not has_bars else "line beside bars", 1)
                continue
            note = said(x=[t[0][0], t[-1][0]]) if t else None
            drop(BEYOND, sum(away(x) for x, _ in t))
            wide = sorted(abs(b[0] - a[0]) for a, b in zip(t, t[1:]))
            broken = dict(s["curve_gaps"][j]) if "curve_gaps" in s else {k: None for k, (a, b) in enumerate(zip(t, t[1:])) if abs(b[0] - a[0]) > 1.5 * wide[len(wide) // 2]}
            rows, segment = [], segment + 1
            for k, (x, y) in enumerate(t):           # only points of one segment may be joined
                why = [note]
                if k - 1 in broken:
                    segment += 1
                    why.append(f"not joined to the point before: between them {GAPS[broken[k - 1]]}")
                if k in broken:
                    why.append(f"not joined to the next point: between them {GAPS[broken[k]]}")
                if not away(x):
                    rows.append({"x": x, "y": y, "segment": segment, "note": "; ".join(w for w in why if w) or None})
            out.append(_series(None, c, "line", rows, **more))
        drop("straight line across the plot", len(s.get("horizontal_lines_y") or []) + len(s.get("vertical_lines_x") or []))
    drop("band", len(p.get("bands") or []))
    for s in out:
        for q in s["points"]:
            q["note"] = "; ".join(n for n in (q.get("note"), PIXEL_NOTE) if n)
    return out, gone


def _from_pixels(P, rel, source, labels):
    """The panels of one raster_chart.py file."""
    ch = json.loads((P / rel).read_text())
    n = ch.get("axes_without_panel") or 0
    lone = [f"the image has {n} more set{'s' * (n > 1)} of axis numbers whose plot could not be measured"] if n else []
    parts = [r["letter"] for r in ch.get("unread_regions") or [] if r.get("letter")]
    lone += [f"nothing was measured in part{'s' * (len(parts) > 1)} {', '.join(parts)} of the image"] if parts else []
    for p in ch.get("panels") or []:
        k, axes, trouble = p["panel"], {}, p.get("scale_trouble") or {}
        for a in ("x", "y"):
            A = p.get(f"{a}_axis") if a not in trouble else None
            axes[a] = _axis(labels.get((k, a)), "linear" if A else None, [t[0] for t in A["ticks"]] if A else [],
                            **({"one_pixel": A["units_per_pixel"], "largest_tick_label_error": A["max_tick_residual"], "error_given": "in units of the axis"} if A else {}),
                            **({"label_read_by": "a model"} if labels.get((k, a)) else {}))
        found, gone = _pixel_series({**p, "raw_x": p.get("x_axis"), "x_axis": p.get("x_axis") if "x" not in trouble else None})
        series, left = (_clean(found) if axes["y"]["calibrated"] and not p.get("heat_map") else []), 0
        if not axes["x"]["calibrated"]:       # without a scale raster_chart.py gives a line's place as a column of the image, which is no value
            series, left = _needs_x(series)
        yield {"name": None, "letter": p.get("letter"), "source": source, "file": rel, "index": k, "how": PIXELS, "axes": axes, "series": series, "left_out": left if series else 0,
               "exactness": "in images of charts whose data is known (random_charts.py), three of five such values lay within 2.5 pixels of the data (one_pixel is in units of the axis); "
                            "two of five did not: they belonged to no data, to another line, or to a scale that was read wrongly. So every value has a note. A plot of the image whose axes were not found is not listed",
               "not_measured": [{"what": w, "count": n} for w, n in sorted(gone.items())], "remarks": list(trouble.values()), "gaps": [IMAGE], "of_image": lone if p is ch["panels"][0] else [],
               "box": p.get("plot_box_px"),
               "raw_bars": [(s.get("color"), b["px"], b["top"]) for s in p.get("series") or [] for b in s.get("bars") or [] if b.get("px")],
               "raw_y": _axis(labels.get((k, "y")), "linear", [t[0] for t in p["y_axis"]["ticks"]], one_pixel=p["y_axis"]["units_per_pixel"], largest_tick_label_error=p["y_axis"]["max_tick_residual"],
                              error_given="in units of the axis") if p.get("y_axis") else None,
               **({"why": trouble.get("y") or ("the scale of its y axis could not be read" if not axes["y"]["calibrated"] else "it looks like a heat map or a photo" if p.get("heat_map")
                                               else trouble.get("x") or NO_X if left else "nothing in its plot area is sure enough to publish: " + _what([{"what": w, "count": n} for w, n in sorted(gone.items())]) if gone
                                               else "no markers or lines were found in its plot area")} if not series else {})}


def _reading_labels(P, name, k):
    """{"x": label, "y": label} as every run of the model read them; a label they disagree about is left out."""
    import crop_read
    got = []
    for f in sorted((P / "work/reading" / name).glob(f"{crop_read.stem(k)}.run*.txt")):
        a = crop_read.parse_answer(f.read_text())
        if a:
            got.append({x: " ".join(str((a.get(f"{x}_axis") or {}).get("label") or "").split()) for x in ("x", "y")})
    return {x: got[0][x] for x in ("x", "y") if got and got[0][x] and len({re.sub(r"\W+", "", g[x]).lower() for g in got}) == 1}


def _from_model(P, rel, source, axes_of):
    """The panels of one crop_read.py file. axes_of: the pixel measurement's axes of the same panel."""
    rd = json.loads((P / rel).read_text())
    for p in rd.get("panels") or []:
        k, sideways, series = p["panel"], "value_axis" in p, []
        for s in p.get("series") or []:
            pts = []
            for q in s["points"]:
                if isinstance(q["x"], str):          # a label of two lines is one label, however a run wrote it
                    q = {**q, "x": " ".join(q["x"].split())}
                    q["x"] = "(no name)" if q["x"] in ("None", "null", "") else q["x"]
                # a horizontal chart's reading is [category, value]: its values lie on the x axis
                val = {"category": str(q["x"]), "x": q["y"]} if sideways else {"category": q["x"], "y": q["y"]} if isinstance(q["x"], str) else {"x": q["x"], "y": q["y"]}
                why = [w for w in [*(q.get("why") or []), f"{q['interpolated_runs']} of the readings lies between two points that the model read" if q.get("interpolated_runs") else None] if w]
                if any(w.startswith("runs differ") for w in why):          # the middle of two different readings is no reading: it can lie between two curves, where nothing is drawn
                    del val["x" if sideways else "y"]
                    val["readings"] = "; ".join(f"{v:.10g}" for v in q["runs"])
                    why = [f"no value: the model read {' and '.join(f'{v:.6g}' for v in q['runs'])}", *(w for w in why if not w.startswith("pixel measurement"))]
                    if isinstance(q.get("pixel"), (int, float)) and p.get("y_span"):          # a file of an older version compared it with their middle, which is not given
                        import crop_read
                        why.append(crop_read.against_readings(q["pixel"], q["runs"], p["y_span"]))
                pts.append({**val, "agreement": q["status"], "runs": q["runs"], "pixel_value": q.get("pixel"), "printed_in_figure": q.get("printed"),
                            "note": "; ".join(why) or ("the value is printed in the figure" if q.get("printed") else None if q["status"] == "confirmed" else MODEL_NOTE)})
            _one_label_twice(pts, s["points"], "x" if sideways else "y")
            name = " / ".join(map(str, s["name"])) if isinstance(s["name"], list) else s["name"]
            series.append(_series(name, s.get("colour"), s.get("style") or "series", pts, follows_in_pixels=s.get("pixel_track")))
        axes = axes_of.get(k)
        labels = _reading_labels(P, rd["name"], k)
        if not axes:
            axes = {a: _axis(labels.get(a), None, [], **({"label_read_by": "a model"} if labels.get(a) else {})) for a in ("x", "y")}
        axes = {a: {f: v for f, v in A.items() if f != "one_pixel"} for a, A in axes.items()}
        yield {"name": None, "letter": p.get("letter"), "source": source, "file": rel, "index": k, "how": MODEL, "axes": axes,
               "notes": p.get("notes"), "readers": p.get("runs"), "series": _clean(series), **({"gaps": [MODEL_GAP]} if series else {}),
               "exactness": "an estimate by eye. confirmed values are within 0.5% of the length of the y axis (or 2 pixels) of the pixel measurement; "
                            "runs agree means the runs are that close to each other, which a shared mistake survives; for the others there is no bound",
               **({"why": "the model gave no values for it"} if not any(s["points"] for s in series) else {})}


def _one_label_twice(pts, points, value):
    """Two runs that spell a label in two ways give one row of the figure as two, each from one run (2611.33634 Figure S1: Fritziana and Frizziana goeldii). They stay, and say so."""
    import difflib
    lone = [k for k, q in enumerate(points) if q.get("status") == "one run" and isinstance(q["x"], str)]
    for i in lone:
        for j in lone:
            if i < j and pts[i].get(value) is not None and pts[i].get(value) == pts[j].get(value) and difflib.SequenceMatcher(None, pts[i]["category"], pts[j]["category"]).ratio() > 0.85:
                for a, b in ((i, j), (j, i)):
                    said = f"one run wrote this label, another one \"{pts[b]['category']}\" with the same value: they can be one row of the figure"
                    pts[a]["note"] = "; ".join(t for t in (said, pts[a].get("note")) if t)


def _bars_that_agree(pixels, read):
    """Bars measured in an image are more often wrong than right (random_charts.py --form png), so they are only counted. Where a reading has the number printed over each bar of a colour,
    and the bars of that colour, from left to right, end there, they are certain, and so is their scale: these are given."""
    for m in pixels:
        mate = next((r for r in read if r["index"] == m["index"]), None)
        ticks = (m.get("raw_y") or {}).get("printed_ticks") or []
        if not mate or len(ticks) < 2:
            continue
        span, new, bad = max(ticks) - min(ticks), [], 0
        for s in mate["series"]:
            colour = str(s.get("follows_in_pixels") or "").split(" ")[0]
            bars, pts = sorted((px, top) for c, px, top in m.get("raw_bars") or [] if c == colour), [p for p in s["points"] if "category" in p and isinstance(p.get("y"), (int, float))]
            if len(bars) < 3 or len(bars) != len(s["points"]) or len(pts) != len(bars):
                continue
            near = [abs(top - p["y"]) <= 0.012 * span for (_, top), p in zip(bars, pts)]
            bad += near.count(False)
            if all(near) and all(p.get("printed_in_figure") for p in pts):
                new.append(_series(None, colour, "bar", [{"category": p["category"], "y": top, "note": f"the figure prints {p['y']:g} over this bar"} for (_, top), p in zip(bars, pts)]))
        if new and not bad:
            m["series"] = [s for s in m["series"] if s["mark"] != "bar"] + new
            m["axes"] = {**m["axes"], "y": m["raw_y"]}
            m.pop("why", None)
            n = sum(len(s["points"]) for s in new)
            for w in m.get("not_measured") or []:
                w["count"] -= n if w["what"].startswith("rectangle") else 0
            m["not_measured"] = [w for w in m.get("not_measured") or [] if w["count"] > 0]


def _right_axes(box, others):
    """Unused y axes beside this plot at the same height. Only a unique candidate can supply a reading's scale."""
    return [a for a in others if a["along"] == "y" and len(a["ticks"]) >= 3 and box and box[0] + 0.75 * (box[2] - box[0]) <= a["at_px"] <= box[2] + 0.35 * (box[2] - box[0])
            and all(box[1] - 12 <= p <= box[3] + 12 for _, p in a["ticks"])]


def _different_y_scale(panel, others):
    """Line-end labels can look like another scale. Compare their heights on the measured scale with the same 1% tolerance as raster_chart.fit_axis."""
    ticks = (panel.get("y_axis") or {}).get("ticks") or []
    if not others or len(ticks) < 2:
        return False
    (lo, bottom), (hi, top) = min(ticks), max(ticks)
    if hi == lo or top == bottom:
        return False
    return any(abs((value - lo) / (hi - lo) - (row - bottom) / (top - bottom)) > 0.01
               for axis in _right_axes(panel.get("plot_box_px"), others) for value, row in axis["ticks"])


def _readings_by_axis(m, mate, away, others):
    """The model reading of a plot whose series stand on two scales, as two measurements: the left one keeps what lies on the numbers of the left axis. The other series (away: these very ones, as two
    series can have one name, or none) go to the right axis when
    its numbers were read and hold their values; else they have no axis, and each value says so (2611.32084 Figure 4: salaries of 5 to 7 stood under "Annual births (thousands)", 650 to 1050)."""
    values = [p["y"] for s in away for p in s["points"] if isinstance(p.get("y"), (int, float))]
    near = _right_axes(m.get("box"), others)
    axis = near[0] if len(near) == 1 else None
    if axis:
        ticks = sorted(t for t, _ in axis["ticks"])
        step = max(q - p for p, q in zip(ticks, ticks[1:]))
        axis = axis if ticks[0] - 1.05 * step <= min(values) and max(values) <= ticks[-1] + 1.05 * step else None
    other = {**mate, "series": away, "axes": dict(mate["axes"])}
    if axis:
        title = {re.split(r" (?:and|with|has|which) ", t)[0].strip(" '\"") for note in mate.get("notes") or [] for t in re.findall(r"right (?:-hand )?(?:y-?\s?)?axis,? (?:is )?(?:labell?ed|titled) ['\"“]?([^'\"”(.,;]{2,60})", note, re.I)}
        other["axes"]["y"] = _axis(next(iter(title)) if len(title) == 1 else None, "linear", [t for t, _ in axis["ticks"]], largest_tick_label_error=axis["max_tick_residual"], error_given="in units of the axis",
                                   **({"label_read_by": "a model"} if len(title) == 1 else {}))
        other["side"], mate["side"] = "right", "left"
        other["gaps"] = [*(mate.get("gaps") or []), *([] if len(title) == 1 else ["the title of the right y axis was not read"])]
    else:
        other["axes"]["y"] = _axis(None, None, [])
        said = f"this value is not on the numbers of the y axis that was read ({min(m['axes']['y']['printed_ticks']):g} to {max(m['axes']['y']['printed_ticks']):g}): it belongs to another axis, whose scale, title and unit are not given"
        for s in other["series"]:
            for p in s["points"]:
                p["note"] = "; ".join(t for t in (said, p.get("note")) if t)
    mate["series"] = [s for s in mate["series"] if not any(s is a for a in away)]
    return other


def _two_scales(pixels, read, others=()):
    """An image with a second y axis: the pixel measurement knows the left one only. Where the reading of a plot has series on another scale, only the traces that confirmed a series on
    the left one keep their values, and the reading is given by axis. others: the axes that raster_chart.py read and no plot uses."""
    for m in pixels:
        ticks = m["axes"]["y"]["printed_ticks"]
        mate = next((r for r in read if r["index"] == m["index"]), None)
        if not mate or len(ticks) < 2:
            continue
        lo, hi = min(ticks), max(ticks)
        heights = {id(s): [p["y"] for p in s["points"] if isinstance(p.get("y"), (int, float))] for s in mate["series"]}
        other = [s for s in mate["series"] if len(heights[id(s)]) >= 3 and (max(heights[id(s)]) < lo - 0.5 * (hi - lo) or min(heights[id(s)]) > hi + 0.5 * (hi - lo))]
        if not other or len(other) == len(mate["series"]):
            continue
        good = {str(s.get("follows_in_pixels") or "").split(" ")[0] for s in mate["series"] if sum(p.get("agreement") == "confirmed" for p in s["points"]) >= 3} - {""}
        gone = [s for s in m["series"] if s["colour"] not in good]
        m["series"] = [s for s in m["series"] if s["colour"] in good]
        n = sum(len(s["points"]) for s in gone)
        called = lambda s: (s["name"] or "a series without a name") + (f" ({s['colour']})" if s.get("colour") and sum(o["name"] == s["name"] for o in mate["series"]) > 1 else "")
        said = f"the plot has a second y axis: {', '.join(map(called, other))} {'is' if len(other) == 1 else 'are'} read on another scale than the one measured in pixels"
        m["remarks"] = [*(m.get("remarks") or []), said]
        m["gaps"] = [*(m.get("gaps") or []), said + (f"; {n} pixel values that no reading confirms on this scale are left out" if n else "")]
        if gone and not m["series"]:
            m["why"] = said
        right = _readings_by_axis(m, mate, other, others)
        if right.get("side"):
            m["side"] = "left"
            for q in pixels:                         # said of the image as a whole
                q["of_image"] = [f"{g}: it is the right y axis, whose values are read by a model only" if g.startswith("the image has 1 more set of axis numbers") else g for g in q.get("of_image") or []]
        else:
            # The reading identified two scales but could not place the second on an axis.
            for measurement in (m, mate):
                measurement["axes"]["y"]["warning"] = RASTER_AXIS
        read.insert(next(k for k, r in enumerate(read) if r is mate) + 1, right)


def _say_of_the_image(pixels, read):
    """What is missing from an image as a whole stands at the first of its plots that has values, whichever that is; at the first plot, as a part of the reason, when none has."""
    said = [g for m in pixels for g in m.pop("of_image", None) or []]
    if said and (m := next((m for m in [*pixels, *read] if m["series"]), None)):
        m["gaps"] = [*said, *(m.get("gaps") or [])]
    elif said:
        pixels[0]["why"] = "; ".join([pixels[0]["why"], *said] if pixels[0].get("why") else said)


def _among_pixels(p, traces, span):
    """Whether the pixel rows that are published show the value that a reading was compared with: a mark at its x, or a line between two points around it."""
    v, x = p["pixel_value"], p.get("x") if p.get("category") is None else None
    for s in traces:
        at = [(q.get("x"), q["y"]) for q in s["points"] if isinstance(q.get("y"), (int, float))]
        parts = [q.get("segment") for q in s["points"] if isinstance(q.get("y"), (int, float))]
        width = max((a for a, _ in at if a is not None), default=0) - min((a for a, _ in at if a is not None), default=0)
        if any(abs(b - v) <= 0.002 * span and (x is None or a is None or abs(a - x) <= 0.05 * (width or 1)) for a, b in at):
            return True
        if x is not None and any(u == w and None not in (a, c) and a != c and min(a, c) <= x <= max(a, c) and abs(b + (d - b) * (x - a) / (c - a) - v) <= 0.01 * span for (a, b), (c, d), u, w in zip(at, at[1:], parts, parts[1:])):
            return True
    return False


def _say_what_confirmed(pixels, read):
    """A reading that was compared with a value measured in the pixels says so when no pixel row shows this value: "confirmed" then speaks of an earlier measurement that a reader cannot see. Where two
    readings differ, the row says in either case where the measurement is."""
    for m in read:
        ticks = m["axes"]["y"].get("printed_ticks") or m["axes"]["x"].get("printed_ticks") or [0, 1]
        for s in m["series"]:
            trace = s.get("follows_in_pixels")
            colours = {str(t).split(" ")[0] for t in (trace if isinstance(trace, list) else [trace]) if t}          # one line can be measured in several pieces
            mine = [q for z in pixels if z["index"] == m["index"] for q in z["series"] if q["colour"] in colours]
            for p in s["points"]:
                if not isinstance(p.get("pixel_value"), (int, float)):
                    continue
                there = _among_pixels(p, mine, abs(max(ticks) - min(ticks)) or 1)
                said = ("the pixel rows of this plot show that measurement" if there else "that measurement is not in this file") if withheld(p) else \
                    None if there else f"during extraction it was compared with {p['pixel_value']:g} from a pixel measurement that is not in this file"
                p["note"] = "; ".join(t for t in (p.get("note"), said) if t) or None


# ---------- one figure ----------
def _work_file(P, name):
    return f"work/charts/{name}" if (P / "work/charts" / name).exists() else None


def _drawn_files(P, man, f):
    """[(chart file, source file, quarter turn at this use)] of a figure's vector drawings, and what is wrong with the others."""
    out, bad = [], []
    pdfs = [(i, s) for i, s in enumerate(f.get("sources") or []) if s.lower().endswith(".pdf")]
    for i, s in pdfs:
        rel = _work_file(P, f"{chart_stem(s)}.json")
        if not rel:
            continue
        # chart files are named after the last part of the source's path, so two sources in different folders can share one
        measured = pathlib.PurePosixPath(json.loads((P / rel).read_text()).get("file") or "")
        want = pathlib.PurePosixPath(re.sub(r"^(?:\.\./)+", "", posixpath.normpath(s)))      # a page cut out of a PDF is ../../work/pages/x.pdf
        if measured.parts[-len(want.parts):] == want.parts:
            out.append((rel, s, i in (f.get("quarter_turns") or ())))
        else:
            bad.append({"source": s, "reason": f"another file with the same name was measured ({measured.name})"})
    if f.get("drawn_in_tex") and not pdfs and (rel := _work_file(P, f"{f['id']}.json")):
        out.append((rel, None, False))
    return out, bad


def figure_values(P, man, f, stopped=()):
    """Everything measured for one figure, or None when no stage found a chart in it."""
    fid, (drawn, missing) = f["id"], _drawn_files(P, man, f)
    natural = lambda q: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", q.name)]
    about = lambda suffix: [q for q in sorted((P / "work/charts").glob(f"*{suffix}"), key=natural) if json.loads(q.read_text()).get("figure") == fid]
    found = [m for rel, s, rotated in drawn for m in _from_drawing(P, rel, s, rotated)]
    rasters = {q.name[:-len("_raster.json")]: q for q in about("_raster.json")}
    readings = {json.loads(q.read_text()).get("name") or q.name[:-len("_reading.json")]: q for q in about("_reading.json")}
    for name in sorted({*rasters, *readings}, key=lambda n: natural(pathlib.PurePath(n))):
        source, axes_of = None, {}
        labels = {}
        if name in readings:
            for p in json.loads(readings[name].read_text()).get("panels") or []:
                labels.update({(p["panel"], a): v for a, v in _reading_labels(P, name, p["panel"]).items()})
        ch = json.loads(rasters[name].read_text()) if name in rasters else {}
        others = ch.get("other_axes") or []
        if name in rasters:
            im = ch.get("image") or {}
            source = im.get("source") or im.get("vector_render")
            got = list(_from_pixels(P, f"work/charts/{rasters[name].name}", source, labels))
            axes_of = {m["index"]: m["axes"] for m in got}
            if ch.get("stale"):          # the readings of a model keep the axes they were made with
                got = [{**got[0], "series": [], "left_out": 0, "not_measured": [], "remarks": [], "gaps": [], "of_image": [], "raw_bars": [], "why": _stale(ch, f"work/charts/{rasters[name].name}", True)}] if got else []
            found += got
        mine = [m for m in found if m["how"] == PIXELS and m["file"].endswith("/" + rasters[name].name)] if name in rasters else []
        read = []
        if name in readings:
            read = list(_from_model(P, f"work/charts/{readings[name].name}", source, axes_of))
            _bars_that_agree(mine, read)
            _two_scales(mine, read, others)
            _say_what_confirmed(mine, read)
            found += read
        # A reading can inherit the pixel scale even when no pixel trace survives. Only the split above resolves the sides.
        extra_y = {p["panel"] for p in ch.get("panels") or [] if _different_y_scale(p, others)}
        for m in mine + read:
            if m["index"] in extra_y and not m.get("side") and m["axes"]["y"]["calibrated"]:
                m["axes"]["y"]["warning"] = RASTER_AXIS
        _say_of_the_image(mine, read)
    if not found and not missing:
        return None
    # a figure of several files: the ones that no stage found a scale in (one with a single file is named in the report as a whole)
    seen = {m["source"] for m in found} | {q["source"] for q in missing}
    missing += [{"source": s, "reason": "no scale was found in it"} for s in f.get("sources") or [] if found and seen != {None} and s not in seen]
    # one number per panel of the figure: the pixel measurement and the model's reading of one panel share it
    several, disputed = len({m["source"] for m in found}) > 1, _disputed(P, fid)
    panels = {}
    for m in found:
        base = re.sub(r"_(?:raster|reading)\.json$", "", m["file"])
        q = panels.setdefault((base, m["how"] == DRAWING, str(m["index"])), {"panel": len(panels) + 1, "name": None, "source_file": m["source"], "measurements": []})
        name = [pathlib.PurePosixPath(m["source"]).stem if several and m["source"] else None, m.get("letter"), m["name"]]
        q["name"] = q["name"] or ": ".join(t for t in name if t) or None
        for s in m["series"]:
            for p in s["points"]:
                if {p.get("category"), s["name"]} & disputed:
                    p["note"] = "; ".join(t for t in (p.get("note"), "disputed: someone compared it with the image and found it wrong") if t)
        q["measurements"].append({"how_obtained": m["how"], "measured_in": m["file"], "panel_there": m["index"], **({"y_axis": m["side"]} if m.get("side") else {}), "axes": m["axes"],
                                  "exactness": m["exactness"], "series": m["series"], **({"why": m["why"]} if m.get("why") else {}),
                                  **{k: m[k] for k in ("remarks", "gaps", "not_measured", "left_out") if m.get(k)}})
    without = [{"panel": q["panel"], "name": q["name"], **({"y_axis": m["y_axis"]} if m.get("y_axis") else {}), "reason": f"{m['how_obtained']}: {m['why']}"} for q in panels.values() for m in q["measurements"] if m.get("why")]
    with_values = [{**q, "measurements": [_warned_measurement(m, stopped) for m in q["measurements"] if m["series"]]} for q in panels.values()]
    with_values = [q for q in with_values if q["measurements"]]
    counts, held = {}, {}
    rotated = False
    for q in with_values:
        for m in q["measurements"]:
            if any(ROTATED_AXES in s["warnings"] for s in m["series"]):
                rotated = True
            n = sum(withheld(p) for s in m["series"] for p in s["points"])
            counts[m["how_obtained"]] = counts.get(m["how_obtained"], 0) + sum(len(s["points"]) for s in m["series"]) - n
            if n:
                held[m["how_obtained"]] = held.get(m["how_obtained"], 0) + n
    twice = sum("same_point" in p for q in with_values for m in q["measurements"] for s in m["series"] if s["mark"] == "line" for p in s["points"])
    return {"figure": fid, "number": f.get("number"), "caption": f.get("caption"), "page": f.get("page"),
            **({"orientation_warning": ROTATED_AXES} if rotated else {}),
            "about": "The extractor measured these values in the figure. Check them against the paper. A passing text check does not verify chart values, even those without warnings. See how_obtained, exactness and the notes.",
            "csv": f"charts/{fid}.csv", "values": {h: n for h, n in counts.items() if n}, **({"withheld": held} if held else {}), **({"points_given_twice": twice} if twice else {}), "methods": {h: METHODS[h] for h in counts},
            "panels": with_values, "panels_without_values": without + missing,
            "values_left_out": [{"panel": q["panel"], "name": q["name"], "values": m["left_out"], "reason": f"{m['how_obtained']}: {NO_X}"}
                                for q in with_values for m in q["measurements"] if m.get("left_out")],
            "drawn_but_not_measured": [{"panel": q["panel"], "name": q["name"], "what": _what(m["not_measured"])} for q in with_values for m in q["measurements"] if m.get("not_measured")]}


def withheld(p):
    """Whether a row has two readings that differ and no value: a record of what was read, and no measurement."""
    return "readings" in p


def how_many(v):
    """"12 values (8 from the drawing, 4 read by a model), 3 withheld": the values of a figure, the readings without a value, and the points that have two rows."""
    n = sum(v["values"].values())
    held, twice = sum((v.get("withheld") or {}).values()), v.get("points_given_twice") or 0
    return (f"{n} value{'s' * (n != 1)}" + (f" ({', '.join(f'{k} {h}' for h, k in v['values'].items())})" if n else "")
            + (f", {held} withheld because the readings of the model differ (both stand in the row)" if held else "")
            + (f"; {twice} point{'s have' if twice != 1 else ' has'} two rows, as a vertex of a line and as a mark (same_point)" if twice else ""))


def _disputed(P, fid):
    f = P / "agent/measure_disputes.json"
    return set(json.loads(f.read_text()).get(fid) or []) if f.exists() else set()


def stopped_methods(P):
    """A whole stage can stop before it gets to mark the old work files stale."""
    f = P / "work/stage_errors.json"
    if not f.is_file():
        return set()
    affected = {"4 chart points": (DRAWING,), "4b raster charts": (PIXELS, MODEL), "4c chart readings": (MODEL,), "5b chart values": tuple(METHODS)}
    return {how for e in json.loads(f.read_text()) for how in affected.get(e["stage"], ())}


OLD_DIFFERENCE = re.compile(r"pixel measurement [^;]+? differs by [^;]+? of the y span")
MIDPOINT = "Unverified comparison. The saved pixel difference used a hidden midpoint."
INTERRUPTED = "Unverified measurements. A chart stage stopped. These values may be from an earlier run. Remeasure the figure."
LEGEND_HINT = "Unverified legend assignment. Text matched to unnamed markers by color may be a plot annotation. Check the printed key."
RASTER_AXIS = "Unverified axis assignment. These values may use the wrong y axis. Check each series against both scales in the figure."


def _risks(m, s, p, legacy):
    """The specific reasons to check this row against the figure."""
    how, note = m["how_obtained"], p.get("note") or ""
    if how == DRAWING:
        # Older exports can have every line on the left, without even a record of the second axis.
        if legacy or any(g in OLD_ROW for g in m.get("gaps", [])):
            yield "Unverified axis assignment. Saved values may use the wrong scale if there are two y axes. Remeasure the drawing."
        elif "y_right" in m["axes"] or "only the order in which the file draws" in note:
            yield "Unverified axis assignment. A series may use the wrong scale. Check which y axis it follows."
        if s["mark"] in ("bar", "horizontal bar") and (legacy or s.get("layer") or "which of them belong together is not known" in note):
            yield "Unverified layer assignment. Bars of one color can belong to different series. Check the stack and legend."
    if how == PIXELS and s["mark"] == "line":
        yield "Unverified line joins. Adjacent samples can switch curves or miss a bend. Check the image before interpolating."
    if how == PIXELS and s["mark"] == "marker":
        if "several points that overlap" in note:
            yield "Unverified image marks. A measured pale spot may contain several overlapping points."
        else:
            yield "Unverified image marks. Pale or overlapping points may be merged or missing."
    if how == MODEL:
        if withheld(p) and OLD_DIFFERENCE.search(note):
            yield MIDPOINT
        elif withheld(p) or p.get("agreement") == "check":
            yield "Unverified reading. The readings or pixels disagree. Check the mark in the figure."
    if "disputed:" in note:
        yield "Unverified measurement. A comparison with the image found an error."


def _without_midpoint(p, note):
    """Old published files preserve both readings and the pixel value, but need not preserve the original axis span."""
    pixel, runs = p.get("pixel_value"), p.get("runs") or []
    if not isinstance(pixel, (int, float)) or len(runs) < 2 or not all(isinstance(v, (int, float)) for v in runs):
        return note
    distances = " and ".join(f"{abs(pixel - v):.4g} from the reading {v:.6g}" for v in dict.fromkeys(runs))
    return OLD_DIFFERENCE.sub(f"pixel measurement {pixel:.4g} lies {distances}", note)


def _saved_second_y(fig, panel):
    """Older exports omit the tick positions. An image-wide count alone can refer to another plot's x axis."""
    gaps = [g for m in panel["measurements"] if m["how_obtained"] in (PIXELS, MODEL) for g in m.get("gaps") or []]
    if any(g.startswith("the plot has a second y axis:") for g in gaps):
        return True
    if len(fig["panels"]) != 1 or not any(re.match(r"the image has \d+ more sets? of axis numbers", g) for g in gaps):
        return False
    caption = fig.get("caption") or ""
    return bool(re.search(r"\b(?:right(?:[- ]hand)? (?:y[- ]?)?axis|(?:two|dual) y[- ]?axes|second y[- ]?axis)\b", caption, re.I)
                or (re.search(r"\bleft(?:[- ]hand)? (?:y[- ]?)?axis\b", caption, re.I) and re.search(r"\bon the right\b", caption, re.I)))


def _warned_measurement(m, stopped, saved=False, second_y=False):
    """Use the same warnings in JSON, CSV and the reader. Add missing ones in memory for a saved export without work files."""
    out = []
    rotated = m["how_obtained"] == DRAWING and m["axes"].get("x", {}).get("orientation") == "unverified"
    y = m["axes"].get("y") or {}
    unassigned = m["how_obtained"] in (PIXELS, MODEL) and not m.get("y_axis") and y.get("calibrated") and (second_y or y.get("warning") == RASTER_AXIS)
    for s in m["series"]:
        # Even an empty list distinguishes a current export from one without this information.
        previous = s.get("warnings")
        # New cautions can apply even to a saved series with existing warnings.
        warnings = dict.fromkeys(previous or [])
        extra = []
        if unassigned and RASTER_AXIS not in warnings:
            extra.append(RASTER_AXIS)
        if rotated and ROTATED_AXES not in warnings and not (saved and OLD_ROTATED_AXES in warnings):
            extra.append(ROTATED_AXES)
        marker_hint = m["how_obtained"] == DRAWING and s["mark"].startswith("marker") and not s["name"] and s.get("legend_text")
        if marker_hint and LEGEND_HINT not in warnings:
            extra.append(LEGEND_HINT)
        if m["how_obtained"] in stopped and INTERRUPTED not in warnings:
            extra.append(INTERRUPTED)
        if previous is not None and not extra:
            out.append(s)
            continue
        points = []
        for p in s["points"]:
            added = list(_risks(m, s, p, legacy=saved)) if previous is None else []
            added.extend(extra)
            if added:
                note = p.get("note") or ""
                if MIDPOINT in added:
                    note = _without_midpoint(p, note)
                p = {**p, "note": " ".join([*added, note]).rstrip()}
                warnings.update(dict.fromkeys(added))
            points.append(p)
        out.append({**s, "warnings": list(warnings), "points": points})
    result = {**m, "series": out}
    if any(LEGEND_HINT in s["warnings"] for s in out):
        # The panel's list of possible names also appears in the CSV and the preview.
        for key in ("gaps", "remarks"):
            if m.get(key):
                result[key] = [t.replace(" (the legend has: ", " (possible legend entries include ", 1)
                               if t.startswith(("no series has a name", "some series have no name")) else t for t in m[key]]
    return result


def missing(m):
    """What a measurement of a panel does not hold, in words: "" when nothing is known to be missing."""
    more = [w for w in m.get("not_measured") or [] if not w["what"].startswith("box of a box plot")]          # gaps says it with their places
    parts = [*(m.get("gaps") or []), *([f"drawn but not measured: {_what(more)}"] if more else []),
             *([f"{m['left_out']} value{'s' * (m['left_out'] != 1)} of lines or dots left out: {NO_X}"] if m.get("left_out") else [])]
    return "; ".join(parts)


def rows(fig):
    """The CSV rows of a figure, one dict per value. panel_left_out says at the first row of each series what is missing from the panel, and "yes" at the others."""
    # a plot of the figure that gave nothing is named where a reader of this file alone sees it: at the first row of every other plot
    where = lambda q: f"panel {q['panel']}" + (f" ({q['name']})" if q.get("name") else "") if "panel" in q else f"the file {q['source']}"
    absent = "; ".join(f"this file has no values of {'what belongs to the ' + q['y_axis'] + ' y axis of ' if q.get('y_axis') else ''}{where(q)}: {q['reason']}" for q in fig.get("panels_without_values") or [])
    for q in fig["panels"]:
        for i, m in enumerate(q["measurements"]):
            lack = "; ".join(t for t in (missing(m), absent if i == 0 else "") if t)
            for s in m["series"]:
                for k, p in enumerate(s["points"]):
                    note = [p.get("note"), f"right-hand y axis: {p['y_right_axis']}" if "y_right_axis" in p else None,
                            f"reaches to x = {p['x_end']}" if "x_end" in p else None]
                    yield {"panel": q["panel"], "panel_name": q["name"], "series": s["name"], "legend_text": s.get("legend_text"), "colour": p.get("colour") or s["colour"], "dash": s.get("dash"),
                           "line_width": s.get("line_width"), "mark": s["mark"],
                           "layer": s.get("layer"), **{k: p.get(k) for k in ("segment", "same_point", "category", "x", "y", "y_low", "y_high", "x_low", "x_high", "baseline")},
                           "y_axis": None if s["mark"] == "reference line" and p.get("y") is None else m.get("y_axis"), "how_obtained": m["how_obtained"], "agreement": p.get("agreement"), "readings": p.get("readings"), "note": "; ".join(t for t in note if t),
                           "panel_left_out": (lack if k == 0 else "yes") if lack and (missing(m) or s is m["series"][0] and k == 0) else None,
                           "x_label": m["axes"]["x"]["label"], "x_unit": m["axes"]["x"].get("unit"), "y_label": m["axes"]["y"]["label"], "y_unit": m["axes"]["y"].get("unit")}


def no_formula(t):
    """A cell with text of the paper. A spreadsheet runs what starts with one of these signs as a formula, so an apostrophe goes before it; a printed number stays one."""
    risky = isinstance(t, str) and re.match(r"\s*[=+\-@＝＋－＠]|[\t\r\n]", t) and not re.fullmatch(r"[+-]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s?%?", t)
    return "'" + t if risky else t


def as_csv(fig):
    out = io.StringIO()
    w = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows({k: no_formula(v) for k, v in r.items()} for r in rows(fig))
    return out.getvalue()


def as_json(fig):
    """Indented, with one point per line: a chart can have thousands."""
    held = []

    def flat(o):
        held.append(json.dumps(o, ensure_ascii=False))
        return f"\0{len(held) - 1}\0"

    def hold(o, key=None):
        if key == "points":
            return [flat(p) for p in o]
        if key == "printed_ticks":
            return flat(o)
        if isinstance(o, dict):
            return {k: hold(v, k) for k, v in o.items()}
        return [hold(v) for v in o] if isinstance(o, list) else o
    text = json.dumps(hold(fig), indent=1, ensure_ascii=False)
    return re.sub(r'"\\u0000(\d+)\\u0000"', lambda m: held[int(m.group(1))], text) + "\n"


# ---------- the folder, the index and the report ----------
def tidy(o):
    """Every number with ten digits and no -0.0: what lies behind them is noise of the arithmetic, and it differs from one computer to another."""
    if isinstance(o, float):
        return float(f"{o:.10g}") + 0.0
    if isinstance(o, dict):
        return {k: tidy(v) for k, v in o.items()}
    return [tidy(v) for v in o] if isinstance(o, list) else o


def build(P, man=None):
    """{figure id: values} for every figure with a chart that a stage looked at, in the order of the paper."""
    man = man or json.loads((P / "work/manifest.json").read_text())
    stopped = stopped_methods(P)
    got = {f["id"]: figure_values(P, man, f, stopped) for f in man.get("figures") or [] if f.get("id")}
    return {fid: tidy(v) for fid, v in got.items() if v}


def why_none(v):
    """Why a figure in which plots with axes were found has no values at all, in one sentence; None for a figure with values and for one that is no chart."""
    without = [q for q in v["panels_without_values"] if "panel" in q]
    if v["panels"] and not v["values"]:
        return f"the readings of the model differ at all {sum(v['withheld'].values())} points, and both stand in charts/{v['figure']}.csv"
    if v["panels"] or not without:
        return None
    by = {}
    for q in without:
        by.setdefault(re.sub(r"^from (?:the drawing|pixels): ", "", q["reason"]), []).append(q["panel"])
    most = sorted(by.items(), key=lambda kv: -len(kv[1]))[:2]
    say = [f"{f'panel{chr(115) * (len(n) > 1)} ' + ', '.join(map(str, n[:6])) + (' and others' if len(n) > 6 else '') + ': ' if len(without) > 1 else ''}{why[:260]}" for why, n in most]
    return "; ".join(say) + ("; others for other reasons" if len(by) > 2 else "")


def without_values(report, figure, *, object_id=None):
    """The lines of section 5b of a validation report about a figure ("3") that has no file in out/charts/."""
    part = report.split("## 5b. Values measured in charts", 1)[-1].split("\n## ", 1)[0] if "## 5b. Values" in report else ""
    name = rf"Figure {re.escape(figure)}" if re.match(r"\w*\d", figure) and not figure.startswith("unnumbered") else rf"unnumbered figure `{re.escape(figure)}`"
    if object_id:
        name += re.escape(f" ({code(object_id)})")
    return [l for l in part.split("\n") if re.match(rf"- {name}(?=[,:])", l) or re.search(rf"no plot with axes was found in .*{name}(?=[,:])", l)]


def files(figs):
    """{file name in out/charts/: text} for the figures that have values."""
    return {name: text for fid, v in figs.items() if v["panels"] for name, text in ((f"{fid}.csv", as_csv(v)), (f"{fid}.json", as_json(v)))}


def _same(a, b):
    """Two files with the same text and the same numbers, up to the last digits, in which two computers can differ."""
    num = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
    if a == b:
        return True
    x, y = [float(v) for v in num.findall(a)], [float(v) for v in num.findall(b)]
    return num.sub("#", a) == num.sub("#", b) and all(p == q or abs(p - q) <= 1e-9 * max(abs(p), abs(q)) for p, q in zip(x, y))


def report(P, O, man):
    """(report lines, failures) for validation_report.md: which figures have values in out/charts/, and which charts have none."""
    figs, C = build(P, man), O / "charts"
    numbers = [f.get("number") for f in man["figures"]]

    def name(v):
        if not v["number"]:
            return f"unnumbered figure {code(v['figure'])}"
        # Repeated printed numbers need the same identity in the report and the reader.
        return f"Figure {v['number']}" + (f" ({code(v['figure'])})" if numbers.count(v["number"]) > 1 else "")

    lines, want = ["", "## 5b. Values measured in charts", ""], files(figs)
    have = [v for v in figs.values() if v["panels"]]
    if any(v["values"] for v in have):
        lines.append(f"{sum(bool(v['values']) for v in have)} of {len(man['figures'])} figures have measured values in `out/charts/`. They are measurements, not text of the paper.")
    else:
        lines.append(f"- no measured values: none of the {len(man['figures'])} figures gave any" + (". The reasons, plot by plot:" if any(v["panels_without_values"] for v in figs.values()) else ""))
    for v in have:
        lines.append(f"- {name(v)}: `charts/{v['figure']}.csv` and `.json`; {len(v['panels'])} panel{'s' * (len(v['panels']) != 1)}; "
                     + (how_many(v) if v.get("withheld") or v.get("points_given_twice") else ", ".join(f"{n} {h}" for h, n in v["values"].items())))
        for q in v["panels"]:
            for m in q["measurements"]:
                warnings = dict.fromkeys(w for s in m["series"] for w in s["warnings"])
                if warnings:
                    n = sum(len(s["points"]) for s in m["series"])
                    lines.append(f"  - Panel {q['panel']}, {n} row{'s' * (n != 1)} {m['how_obtained']}. " + " ".join(warnings))
    for v in figs.values():
        for q in v["panels_without_values"]:
            where = f"panel {q['panel']}" + (f" ({esc(q['name'])})" if q.get("name") else "") + (f", {q['y_axis']} y axis" if q.get("y_axis") else "") if "panel" in q else code(q["source"])
            lines.append(f"- {name(v)}, {where}: no values {q['reason']}" if "panel" in q else f"- {name(v)}, {where}: no values; {q['reason']}")
        for q in v["values_left_out"]:
            lines.append(f"- {name(v)}, panel {q['panel']}" + (f" ({esc(q['name'])})" if q["name"] else "") + f": {q['values']} value{'s' * (q['values'] != 1)} of lines or dots left out, {q['reason']}")
        for q in v["drawn_but_not_measured"]:
            lines.append(f"- {name(v)}, panel {q['panel']}" + (f" ({esc(q['name'])})" if q["name"] else "") + f": drawn but not measured: {q['what']}")
    rest = []
    for f in man["figures"]:
        label = name({"number": f.get("number"), "figure": f["id"]})
        if f.get("quarter_turns") and not figs.get(f["id"], {}).get("orientation_warning"):
            lines.append(f"- {label}: {ROTATED_IMAGE}")
        if f["id"] not in figs:
            rest.append(label)
    if rest:
        lines.append(f"- no plot with axes was found in {', '.join(rest)}: a diagram, a picture, or a chart that was not recognised as one")
    saved = {f.name: f.read_text() for f in C.glob("*") if f.is_file()} if C.is_dir() else {}
    bad = [n for n in sorted({*want, *saved}) if n not in saved or n not in want or not _same(want[n], saved[n])]
    if bad:
        lines.append(f"- FAIL: {len(bad)} file{'s' * (len(bad) != 1)} in `out/charts/` missing, left over or different from what `work/charts/` holds "
                     f"(convert again): {', '.join(bad[:12])}")
    return [harmless(t) for t in lines], ["chart values"] if bad else []          # names of panels and of figures are text of the paper


def text(fig, csv_path, json_path, stopped=()):
    """The values of a figure's JSON for `read --figure`: every series with its count and range, and some of its rows."""
    lengths = [len(s["points"]) for q in fig["panels"] for m in q["measurements"] for s in m["series"]]
    # as many rows per series as keep the whole at about 150: short series such as bars come out complete first
    most = next((n for n in range(12, 1, -1) if sum(min(n, k) for k in lengths) <= 150), 0)
    total = sum(lengths)
    out = [f"--- chart values of {fig['figure']}: {len(fig['panels'])} panel{'s' * (len(fig['panels']) != 1)}, {how_many(fig)} ---",
           "The extractor measured these values in the figure. Check them against the paper. A passing text check does not verify any chart value, even one without a warning.",
           f"All values: {csv_path}", f"With axes and exactness: {json_path}"]
    out += [f"How, {h}: {t}." for h, t in fig["methods"].items()]
    out += [f"How exact, {h}: {t}." for h, t in {m["how_obtained"]: m["exactness"] for q in fig["panels"] for m in q["measurements"]}.items()]

    def axis(a, A):
        if not A["calibrated"]:
            return f"{a}: {A['label'] or 'no label'}, no scale read"
        t = A["printed_ticks"]
        return (f"{a}: {A['label'] or 'no label'}{' in ' + A['unit'] if A.get('unit') and A['unit'] not in (A['label'] or '') else ''}, {A['scale']}, printed labels {min(t):g} to {max(t):g}"
                + (f", one pixel is {A['one_pixel']:.3g}" if "one_pixel" in A else ""))
    shown = 0
    for q in fig["panels"]:
        second_y = _saved_second_y(fig, q)
        for m in q["measurements"]:
            m = _warned_measurement(m, stopped, saved=True, second_y=second_y)
            series = m["series"]
            warnings = dict.fromkeys(w for s in series for w in s["warnings"])
            out += ["", f"Panel {q['panel']}" + (f" ({q['name']})" if q["name"] else "") + (f", {m['y_axis']} y axis" if m.get("y_axis") else "") + f", {m['how_obtained']}. "
                    + "".join(w + " " for w in warnings)
                    + "; ".join(axis(a.replace("y_right", "right-hand y"), A) for a, A in m["axes"].items())]
            if missing(m):
                out.append(f"NOT IN THESE VALUES: {missing(m)}.")
            for s in series:
                pts, cols = s["points"], [c for c in ("segment", "same_point", "category", "x", "x_end", "y", "y_low", "y_high", "x_low", "x_high", "baseline", "y_right_axis", "agreement", "readings", "note")
                                          if any(c in p for p in s["points"])]
                good = [p for p in pts if not withheld(p)]
                span = [f"{c} {min(v):g} to {max(v):g}" for c in ("x", "y") if (v := [p[c] for p in good if isinstance(p.get(c), (int, float))])]
                noted = [p["note"] for p in pts if p.get("note")]          # before the range: a reader takes the numbers from it
                detail = ": " + noted[0] if len(set(noted)) == 1 else ", see the rows. " + " ".join(s["warnings"])
                doubt = f" ({'each' if len(noted) == len(pts) else len(noted)} with a note{detail.rstrip()})" if noted else ""
                parts = len({p["segment"] for p in pts if "segment" in p})
                hint = ""
                if s.get("legend_text"):
                    hint = f" (possible legend text: {s['legend_text']})" if LEGEND_HINT in s["warnings"] else f" (the legend has {s['legend_text']} in this colour)"
                out += ["", f"{s['name'] or 'unnamed'}{hint}, {s['colour'] or 'colour not known'}, {s['mark']}{', layer ' + s['layer'] + ' of this colour' if s.get('layer') else ''}: {len(good) or 'no'} value{'s' * (len(good) != 1)}" + (f", {len(pts) - len(good)} withheld (two readings differ, see \"readings\")" if len(good) < len(pts) else "") + doubt
                        + (f", in {parts} pieces that are not joined (segment)" if parts > 1 else "") + (f", {', '.join(span)}" if span else "")]
                keep = range(len(pts)) if len(pts) <= most else sorted({round(k * (len(pts) - 1) / (most - 1)) for k in range(most)}) if most else []
                if keep:
                    out += ["", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
                    out += ["| " + " | ".join(str(pts[k].get(c, "")).replace("|", "\\|") for c in cols) + " |" for k in keep]
                    if len(keep) < len(pts):
                        out.append(f"({len(keep)} of {len(pts)} rows, evenly spaced)")
                shown += len(keep)
    for q in fig["panels_without_values"]:
        out += ["", f"No values for {'panel ' + str(q['panel']) if 'panel' in q else q['source']}" + (f" ({q['name']})" if q.get("name") else "") + (f", {q['y_axis']} y axis" if q.get("y_axis") else "") + f": {q['reason']}"]
    out += [f"\nPanel {q['panel']}: {q['values']} value{'s' * (q['values'] != 1)} of lines or dots left out, {q['reason']}" for q in fig["values_left_out"]]
    out += [f"\nPanel {q['panel']}: drawn but not measured: {q['what']}" for q in fig.get("drawn_but_not_measured") or []]
    if shown < total:
        out += ["", f"{shown} of {total} rows are printed here. The rest: {csv_path}"]
    return "\n".join(out)


def main(paper):
    P = pathlib.Path(paper).resolve()
    O, C = P / "out", P / "out/charts"
    shutil.rmtree(C, ignore_errors=True)          # generated: a figure that is gone must not leave a file
    man = json.loads((P / "work/manifest.json").read_text())
    figs = build(P, man)
    warnings = {f["id"]: ROTATED_IMAGE for f in man.get("figures") or [] if f.get("quarter_turns")}
    warnings.update({fid: v["orientation_warning"] for fid, v in figs.items() if v.get("orientation_warning")})
    out = files(figs)
    if out:
        C.mkdir(parents=True)
    for name, text in out.items():
        (C / name).write_text(text)
    link_values(P, {fid: f"charts/{fid}.csv" for fid, v in figs.items() if v["values"]}, {fid: w for fid, v in figs.items() if (w := why_none(v))}, warnings)
    # index.json is written before this stage: name the files with their figure, as it does with a table's CSV
    ix = O / "index.json"
    if ix.exists():
        index = json.loads(ix.read_text())
        for o in index.get("objects") or []:
            if o["kind"] == "figure":
                fid = o["id"]
                if fid in warnings:
                    o["orientation_warning"] = warnings[fid]
                else:
                    o.pop("orientation_warning", None)
                o["sidecars"] = [s for s in o["sidecars"] if not s.startswith("charts/")] + [f"charts/{fid}.{e}" for e in ("csv", "json") if f"{fid}.{e}" in out]
        ix.write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n")
    some = sum(bool(v["values"]) for v in figs.values())
    print(f"chart_values: {some} figures with measured values in out/charts/" + (f", and {len(out) // 2 - some} with nothing but readings that differ" if len(out) // 2 > some else ""))


if __name__ == "__main__":
    main(sys.argv[1])
