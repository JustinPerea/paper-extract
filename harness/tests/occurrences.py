"""A second count of what the CSV of a chart holds, beside random_charts.compare(), which stays as it was.

One drawn observation is paired with one published row: the same colour, the same plot and, where a plot has two y axes, the same side. A row can speak for one observation only, and an
observation needs a row of its own also where another series has a point at the same place. An error bar counts when BOTH its ends are right; one end, no end and a wrong end are three
different faults, and every error bar that is drawn is in the count, also when its point is lost.

What is missing is "named" only by a sentence about the same plot: the reason why this plot has no values, or a statement that names this kind of object. A count, a note at another row, a word about
another plot, and a file that is not there name nothing. A wrong row is "warned" only when its note is about what is wrong with it."""
import collections
import math
import re

NO_X = r"values? of lines or dots left out|has no x scale"
KIND = {"point": r"\bmarks?\b(?! beside)|with data in it|heat map|surface|" + NO_X, "bar": r"\bbars?\b|standing on no axis|hatch|pattern", "interval": r"error bar",
        "vertex": r"\bcurves?\b|goe?s? on outside|under another|less than two points|pieces? of a line|with data in it|heat map|surface|" + NO_X}
SAME = {"#a05000": "#bf8040"}          # the brown of pgfplots is another one than that of gnuplot and R
COUNT = r"\d+ [\w ]*(?:stroke|shape|rectangle|outline|line|dot|area|image)"          # "3 short level strokes": something is missing, but the reader is not told what
IMAGE = "this plot is an image: only its marks and lines are measured, "
# parts of the whole sentences the converter writes about the place of a value; a single word such as "legend" would also fit "no legend was found"
FAULT = {"place": "|".join((r"compare (?:it|the scale) with the figure", r"nothing shows that its scale is even", r"has only two printed numbers", r"cannot be told from 0 here", r"may be the symbol of a legend", r"may be an annotation",
                            r"be an annotation", r"limit of the axis, not a value", r"nothing shows whether it is data", r"which its scale does not explain", r"the scale is that of the plot",
                            r"the scale of the . axis could not be read", r"scale can be off", r"can be off by a point", r"the scale can end before this point", r"a line that leads to something")),
         "interval": r"error bar"}


def _near(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def drawn(t):
    """[(kind, colour, X, Y, (lo, hi) or None, (xlo, xhi) or None, series, on the edge)] of one plot area of the truth, in points; only what lies inside the plot."""
    out = []
    for k, s in enumerate(t.series):
        kind = {"marker": "point", "bare error bar": "point", "both": "both", "line": "vertex", "bar": "bar"}.get(s["mark"])
        if not kind:
            continue
        ys, bars = s.get("Y") or [t.y(v) for v in s.get("y") or []], lambda a, b, conv: [(conv(p), conv(q)) if p is not None and q is not None else None for p, q in zip(s.get(a) or [], s.get(b) or [])]
        up, across = bars("lo", "hi", t.y), bars("xlo", "xhi", t.x)
        for i, y in enumerate(ys):
            x = t.x(s["group"][i]) if s.get("group") else s["X"][i] if s.get("X") else None          # a bar of a group is published at the number under its group (README)
            if y is None or s.get("x") and x is None or not t.inside(x, y, 0.5):
                continue
            whole = lambda b: b if b and None not in b and abs(b[0] - b[1]) >= 2 else None
            out.append((kind, SAME.get(s.get("colour"), s.get("colour")), x, y, whole(up[i]) if i < len(up) else None, whole(across[i]) if i < len(across) else None, k, kind != "bar" and not t.inside(x, y, -0.5)))
    return out


def _span(have, want, tol):
    """right, missing, partial or wrong: the two published ends of an error bar against the drawn ones."""
    if have[0] is None and have[1] is None:
        return "missing"
    if None in have:
        return "partial"
    return "right" if all(_near(h, w, tol) for h, w in zip(sorted(have), sorted(want))) else "wrong"


def score(panels, fig, boxes, overlap, tol=0.35, report=None, examples=None):
    """Counter. panels: the plot areas of the truth (random_charts.Truth) in the order they were drawn; two on one place are the left and the right axis. fig: the published JSON or None.
    boxes: {(work file, number there): plot area}. report: the lines about this figure in section 5b, the only word a reader gets where there is no file."""
    import chart_values
    c = collections.Counter()
    num = lambda r, k: r.get(k) if isinstance(r.get(k), (int, float)) else None

    def home(box, side):
        """The plot area of the truth at a place; of two on one place the first is the left axis."""
        known = [t for t in panels if t.p["bbox"]]
        if not box or not known:
            return panels[0] if len(panels) == 1 else None
        best = max(overlap(box, t.p["bbox"]) for t in known)
        same = [t for t in known if best > 0 and overlap(box, t.p["bbox"]) >= best - 0.02]
        return same[1] if side == "right" and len(same) > 1 else same[0] if same else None
    rows, said, none = {id(t): [] for t in panels}, {id(t): "" for t in panels}, {}
    for q in (fig or {}).get("panels", []):
        for m in q["measurements"]:
            t = home(boxes.get((m["measured_in"], m["panel_there"])), m.get("y_axis"))
            got = list(chart_values.rows({"panels": [{**q, "measurements": [m]}]}))
            c["rows"] += len(got)
            if t is None:
                c["rows of no plot"] += len(got)
                continue
            rows[id(t)] += got
            said[id(t)] += "; " + chart_values.missing(m).replace(IMAGE, "")
            for a in "xy":
                have, want = m["axes"][a]["label"], (t if a == "y" else next(p for p in panels if p.p["bbox"] == t.p["bbox"])).labels[a]          # two y axes share the x axis of the first
                if have and want is not None and "".join(have.split()) != "".join(want.split()) and examples is not None:
                    examples.append(("axis label", (a, have, want)))
                if have and want is not None:
                    c["axis label right" if "".join(have.split()) == "".join(want.split()) else "axis label wrong"] += 1
    number = {k + (0 if f.endswith("_raster.json") else 1): box for (f, k), box in boxes.items()}          # the plots of one file are numbered as they are in it
    for q in (fig or {}).get("panels_without_values", []):
        for side in ("left", "right"):
            t = home(number.get(q.get("panel")), side)
            if t is not None:
                none[id(t)] = q["reason"]
    for t in panels:
        want, have, free = drawn(t), rows[id(t)], []
        for r in have:
            x, y = num(r, "x"), num(r, "y")
            kind = "vertex" if r["mark"] == "line" else "bar" if r["mark"] == "bar" else "point" if r["mark"].startswith("marker") or r["mark"] == "dot" else None
            if kind:
                free.append([kind, SAME.get(r["colour"], r["colour"]) or None, t.x(x) if x is not None else None, t.y(y) if y is not None else None, r, False])
        runs = collections.defaultdict(list)          # the published lines, piece by piece as "segment" joins them
        for kind, colour, X, Y, r, _ in free:
            if kind == "vertex" and None not in (X, Y):
                runs[(colour, r.get("segment"))].append((X, Y))
        lost, gone = collections.Counter(), collections.defaultdict(list)
        for kind, colour, X, Y, up, across, _, edge in sorted(want, key=lambda w: (w[7], w[0] == "both", str(w[1]))):
            fits = [f for f in free if not f[5] and (f[0] == kind or kind == "both" and f[0] in ("point", "vertex")) and (f[1] is None or colour is None or f[1] == colour) and _near(f[3], Y, tol)
                    and (f[2] is None and kind == "bar" or f[2] is None and X is None or _near(f[2], X, tol) or kind == "bar" and X is None)]
            # of rows at one place the one whose error bar fits belongs to this observation
            value = lambda f: (_span([t.y(v) if (v := num(f[4], k)) is not None else None for k in ("y_low", "y_high")], up, tol) == "right" if up else True) \
                and (_span([t.x(v) if (v := num(f[4], k)) is not None else None for k in ("x_low", "x_high")], across, tol) == "right" if across else True)
            hit = next((f for f in fits if value(f)), fits[0] if fits else None)
            if edge and not hit:          # half of it is cut away: it may be missing, and is right when it is there
                continue
            if not hit and kind == "vertex" and any(r["mark"] == "reference line" and SAME.get(r["colour"], r["colour"]) == colour and num(r, "y") is not None and _near(t.y(num(r, "y")), Y, tol) for r in have):
                c["vertices of a level line that is given as one line across the plot"] += 1
                continue
            if not hit and kind == "vertex" and None not in (X, Y) and any(k[0] in (None, colour) and any(_seg(X, Y, *a, *b) <= tol for a, b in zip(p, p[1:])) for k, p in runs.items()):
                c["vertices on a published line that have no row: plotting programs leave out what does not change a line"] += 1
                continue
            c["observations drawn"] += 1
            for b, name, keys, conv in ((up, "upright", ("y_low", "y_high"), t.y), (across, "level", ("x_low", "x_high"), t.x)):
                if b:
                    c[f"{name} error bars drawn"] += 1
                    state = _span([conv(v) if (v := num(hit[4], k)) is not None else None for k in keys], b, tol) if hit else "lost with its point"
                    c[f"{name} error bar {state}"] += 1
                    if hit and state in ("wrong", "partial") and examples is not None:
                        examples.append(("error bar", (name, state, colour, X, Y, b, [hit[4].get(k) for k in keys], (hit[4]["note"] or "")[:60])))
                    if hit and state != "right":
                        c["interval faults named at the point" if re.search(FAULT["interval"], hit[4]["note"] or "") else "interval faults named for the plot" if re.search(KIND["interval"], said[id(t)]) else
                          "interval faults: only a count of strokes" if re.search(r"\d+ [\w ]*stroke", said[id(t)]) else "interval faults not named"] += 1
            if not hit and X is not None:
                half = next((f for f in free if not f[5] and f[2] is None and (f[0] == kind or kind == "both" and f[0] in ("point", "vertex")) and (f[1] is None or colour is None or f[1] == colour)
                             and _near(f[3], Y, tol) and "the scale of the x axis could not be read" in (f[4]["note"] or "")), None)
                if half:
                    half[5] = True
                    c["observations with the right y and no x, which the row says"] += 1
                    continue
            if hit:
                hit[5] = True
                if kind == "both":                       # the same point as a vertex and as a mark: two rows, one observation
                    for f in free:
                        if not f[5] and f[0] != hit[0] and f[1] == hit[1] and _near(f[2], hit[2], tol) and _near(f[3], hit[3], tol):
                            f[5] = True
                            c["second rows of one observation"] += 1
                            break
                c["observations right"] += 1
            else:
                lost["point" if kind == "both" else kind] += 1
                gone[kind if kind != "both" else "point"].append((colour, round(X, 1) if X is not None else None, round(Y, 1)))
        for kind, n in lost.items():
            c["observations missing"] += n
            if id(t) in none:
                c["missing: this plot has no values, with a reason"] += n
            elif fig is None and report:
                c["missing: the figure has no file, and the report " + ("says only that no plot was found in it" if "no plot with axes was found" in report else "gives the reason")] += n
            elif re.search(KIND[kind], said[id(t)]):
                c["missing: this kind of object is named for this plot"] += n
            elif re.search(COUNT, said[id(t)]):
                c["missing: only a count of unexplained shapes"] += n
            else:
                c["missing: not named"] += n
                if examples is not None:
                    examples += [("not named", (kind, *w)) for w in gone[kind]]
        # rows that no observation explains; a vertex on the straight piece between two others is none
        pts = {k: [(a, b) for a, b in zip(s.get("X") or [], s.get("Y") or []) if None not in (a, b)] for k, s in enumerate(t.series) if s["mark"] in ("line", "both", "outline")}
        for kind, colour, X, Y, r, used in free:
            if used:
                continue
            if kind == "vertex" and None not in (X, Y) and any((s.get("colour") is None or SAME.get(s["colour"], s["colour"]) == colour) and any(_seg(X, Y, *a, *b) <= tol for a, b in zip(pts[k], pts[k][1:])) for k, s in enumerate(t.series) if k in pts):
                c["rows on a drawn line between its points"] += 1
                continue
            if kind == "vertex" and any(s["mark"] == "level" and _near(t.y(v), Y, tol) for s in t.series for v in s.get("y") or []):
                c["rows on a line drawn across the plot"] += 1
                continue
            c["rows wrong"] += 1
            note = r["note"] or ""
            c["wrong: the note is about the fault" if re.search(FAULT["place"], note) else "wrong: another note" if note else "wrong: no note"] += 1
            if examples is not None:
                examples.append(("wrong, noted" if re.search(FAULT["place"], note) else "wrong", (kind, colour, X, Y, r["mark"], note[:50])))
    return c


def _seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)
