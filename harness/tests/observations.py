"""A third count of a chart whose data is known, after faults that an independent review found in the second one (occurrences.py, which stays as it was, so that its published numbers can be compared).

Each drawn observation ends in exactly one class, and each published row too; nothing leaves the sums:

    observation: right | x or y wrong | y only, identity open | on a published line of its own series, without a row | series given as one level line | missing
    row:         the partner of an observation | the second row of a point that is drawn twice | on a line of its own series between two points | wrong

What is new against the second count: points on the edge of the plot have classes of their own; a line or a level line stands in only for vertices of the series it belongs to; an error bar counts when both ends are
right and in order, also on a point that has no row; bases of bars and names of series are checked; and a note counts for a wrong coordinate only when it is about that axis, for an extra mark only when it says that
the mark may be none. A note is a warning and never makes a value right. No sum here is a proof that charts of papers are read correctly.
Whose axis a value is on is checked only where the data of a chart says it ("side"); without that the count takes the first of two plots at one place for the left one, and cannot tell."""
import collections
import math
import re

SAME = {"#a05000": "#bf8040"}          # the brown of pgfplots is another one than that of gnuplot and R
NO_X = "the scale of the x axis could not be read"
KIND = {"point": r"\bmarks?\b(?! beside)|with data in it|heat map|surface", "bar": r"\bbars?\b|standing on no axis|hatch|pattern",
        "vertex": r"\bcurves?\b|goe?s? on outside|under another|less than two points|pieces? of a line|with data in it|heat map|surface"}
AXIS = lambda a: "|".join((rf"\b{a} axis\b", rf"\b{a} cannot be told from 0", rf"\b{a} scale\b", "compare (?:it|the scale) with the figure", *(("left scale", "right scale", r"belongs to the \w+ y axis", "limit of the axis") if a == "y" else ())))
EXTRA = r"may be the symbol of a legend|may be an annotation|be an annotation|nothing shows whether it is data|may belong to another plot|a letter|compare it with the figure|a line that leads to something|out of sight elsewhere"


def _near(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def _of_bars(way, text):
    """Whether a sentence speaks of the error bars of this direction."""
    return any(re.search(r"error bar|\bstroke", s) and ("level" in s) == (way == "level") for s in re.split(r"; |, (?=\d+ )", text or ""))


def _dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def drawn(t, tol=0.35):
    """The observations of one plot area: dicts with kind, colour, X, Y, the ends (low, high) of its error bars, its series, whether it lies on the edge."""
    out = []
    for k, s in enumerate(t.series):
        kind = {"marker": "point", "bare error bar": "point", "both": "both", "line": "vertex", "bar": "bar"}.get(s["mark"])
        if not kind:
            continue
        ends = lambda a, b, conv: [(conv(p), conv(q)) if p is not None and q is not None else None for p, q in zip(s.get(a) or [], s.get(b) or [])]
        up, across = ends("lo", "hi", t.y), ends("xlo", "xhi", t.x)
        ys = s.get("Y") or [t.y(v) for v in s.get("y") or []]
        for i, y in enumerate(ys):
            x = t.x(s["group"][i]) if s.get("group") else s["X"][i] if s.get("X") else None
            if y is None or s.get("x") and x is None or not t.inside(x, y, 0.5):
                continue
            whole = lambda b: b if b and None not in b and abs(b[0] - b[1]) >= 2 else None
            out.append({"kind": kind, "colour": SAME.get(s.get("colour"), s.get("colour")), "X": x, "Y": y, "upright": whole(up[i]) if i < len(up) else None, "level": whole(across[i]) if i < len(across) else None,
                        "series": k, "name": s.get("name"), "base": t.y(s["base"][i]) if s["mark"] == "bar" and s.get("base") else None, "edge": kind != "bar" and not t.inside(x, y, -0.5)})
    return out


def _ends(have, want, tol):
    if have[0] is None and have[1] is None:
        return "missing"
    if None in have:
        return "only one end"
    if _near(have[0], want[0], tol) and _near(have[1], want[1], tol):
        return "right"
    return "ends exchanged" if _near(have[0], want[1], tol) and _near(have[1], want[0], tol) else "wrong"


def score(panels, fig, boxes, overlap, tol=0.35, report=None, examples=None):
    """Counter. The arguments are those of occurrences.score(). A plot area of the truth can say which axis it is ("side": "left" or "right"); else the first of two at one place is the left one."""
    import chart_values
    c, num = collections.Counter(), lambda r, k: r.get(k) if isinstance(r.get(k), (int, float)) else None
    note = lambda what, **k: examples.append((what, k)) if examples is not None else None

    def home(box, side):
        known = [t for t in panels if t.p["bbox"]]
        if not box or not known:
            return panels[0] if len(panels) == 1 else None
        best = max(overlap(box, t.p["bbox"]) for t in known)
        same = [t for t in known if best > 0 and overlap(box, t.p["bbox"]) >= best - 0.02]
        said = [t for t in same if t.p.get("side") == (side or "left")]
        return said[0] if said else None if any(t.p.get("side") for t in same) else same[1] if side == "right" and len(same) > 1 else same[0] if same else None
    rows, said, none = {id(t): [] for t in panels}, {id(t): [] for t in panels}, {}
    for q in (fig or {}).get("panels", []):
        for m in q["measurements"]:
            t = home(boxes.get((m["measured_in"], m["panel_there"])), m.get("y_axis"))
            got = list(chart_values.rows({"panels": [{**q, "measurements": [m]}]}))
            c["rows"] += len(got)
            if t is None:
                c["rows of no plot"] += len(got)
                continue
            rows[id(t)] += got
            said[id(t)] += [s for s in re.split(r"; |, (?=\d+ )", chart_values.missing(m)) if not s.startswith(("this plot is an image", "no series has", "some series have"))]
    number = {k + (0 if f.endswith("_raster.json") else 1): box for (f, k), box in boxes.items()}
    for q in (fig or {}).get("panels_without_values", []):
        for side in (q["y_axis"],) if q.get("y_axis") else ("left", "right"):
            t = home(number.get(q.get("panel")), side)
            if t is not None:
                none[id(t)] = q["reason"]
    for t in panels:
        want, free = drawn(t), []
        for r in rows[id(t)]:
            x, y = num(r, "x"), num(r, "y")
            kind = "vertex" if r["mark"] == "line" else "bar" if r["mark"] == "bar" else "point" if r["mark"].startswith("marker") or r["mark"] == "dot" else "level line" if r["mark"] == "reference line" and y is not None else None
            if kind:
                free.append({"kind": kind, "colour": SAME.get(r["colour"], r["colour"]) or None, "X": t.x(x) if x is not None else None, "Y": t.y(y) if y is not None else None, "row": r, "used": None})
        ends_of = lambda f, way: [conv(v) if (v := num(f["row"], k)) is not None else None for k, conv in ((("y_low", t.y), ("y_high", t.y)) if way == "upright" else (("x_low", t.x), ("x_high", t.x)))]
        kin = lambda f, w: f["kind"] == w["kind"] or w["kind"] == "both" and f["kind"] in ("point", "vertex")
        ink = lambda f, w: f["colour"] is None or w["colour"] is None or f["colour"] == w["colour"]
        place = lambda f, w: _near(f["Y"], w["Y"], tol) and (_near(f["X"], w["X"], tol) or w["kind"] == "bar" and (f["X"] is None or w["X"] is None) or f["X"] is None and w["X"] is None)
        # 1. rows at the place of an observation; those that agree in more (error bars, name, base) first, so that the order of rows or of points decides nothing
        pairs = []
        for i, w in enumerate(want):
            for j, f in enumerate(free):
                if kin(f, w) and ink(f, w) and place(f, w):
                    agree = sum(2 * (_ends(ends_of(f, k), w[k], tol) == "right") if w[k] else (ends_of(f, k) == [None, None]) for k in ("upright", "level"))
                    agree += (f["row"]["series"] == w["name"]) + (w["base"] is not None and (b := num(f["row"], "baseline")) is not None and _near(t.y(b), w["base"], tol))
                    pairs.append((-agree, abs(f["Y"] - w["Y"]) + (abs(f["X"] - w["X"]) if None not in (f["X"], w["X"]) else 0), i, j))
        partner = {}
        for _, _, i, j in sorted(pairs):
            if i not in partner and free[j]["used"] is None:
                partner[i], free[j]["used"] = free[j], "partner"
        for i, f in partner.items():
            if want[i]["kind"] == "both":                        # the same point as a vertex and as a mark: two rows, one observation
                for g in free:
                    if g["used"] is None and g["kind"] != f["kind"] and g["kind"] in ("point", "vertex") and ink(g, f) and _near(g["X"], f["X"], tol) and _near(g["Y"], f["Y"], tol):
                        g["used"] = "second row"
                        break
        # 2. the published line pieces of each series: whose they are is what most of their rows are partners of
        owner = collections.defaultdict(collections.Counter)
        for i, f in partner.items():
            if f["kind"] == "vertex":
                owner[f["colour"], f["row"].get("segment")][want[i]["series"]] += 1
        pieces = collections.defaultdict(list)
        for f in free:
            if f["kind"] == "vertex" and None not in (f["X"], f["Y"]):
                pieces[f["colour"], f["row"].get("segment")].append((f["X"], f["Y"]))
        lines = collections.defaultdict(list)
        for key, who in owner.items():
            lines[who.most_common(1)[0][0]].append(pieces[key])
        flat = {k: ys for k in {w["series"] for w in want} if len(ys := [w["Y"] for w in want if w["series"] == k]) >= 2 and max(ys) - min(ys) <= tol}
        level_used = {}
        for i, w in enumerate(want):
            f, where = partner.get(i), "on the edge" if w["edge"] else "inside"
            state = "right" if f else None
            if not f and w["kind"] == "vertex" and w["X"] is not None and any(_dist(w["X"], w["Y"], *a, *b) <= tol for p in lines[w["series"]] for a, b in zip(p, p[1:])):
                state = "on a published line of its series, without a row"
            if not state and w["kind"] == "vertex" and w["series"] in flat:
                g = level_used.get(w["series"]) or next((g for g in free if g["kind"] == "level line" and g["used"] is None and g["colour"] == w["colour"] and _near(g["Y"], w["Y"], tol)), None)
                if g:
                    level_used[w["series"]], g["used"], state = g, "level line", "its series is given as one level line"
            if not state and w["X"] is not None:
                g = next((g for g in free if g["used"] is None and g["X"] is None and kin(g, w) and ink(g, w) and _near(g["Y"], w["Y"], tol) and NO_X in (g["row"]["note"] or "")), None)
                if g:
                    f, g["used"], state = g, "partner", "right y without x, and the row says so: which point it is stays open"
            if not state:                                        # a row of the same look with one coordinate right and the other one wrong
                g = next((g for g in free if g["used"] is None and kin(g, w) and ink(g, w) and None not in (g["X"], g["Y"], w["X"]) and (_near(g["X"], w["X"], tol) != _near(g["Y"], w["Y"], tol))), None)
                if g:
                    a = "y" if _near(g["X"], w["X"], tol) else "x"
                    f, g["used"] = g, "wrong"
                    state = f"{a} wrong, " + (f"with a note about the {a} axis" if re.search(AXIS(a), g["row"]["note"] or "") else "with another note" if g["row"]["note"] else "without a note")
                    note(state, colour=w["colour"], X=w["X"], Y=w["Y"], row=g["row"])
            if not state:
                kind = "point" if w["kind"] == "both" else w["kind"]
                words = [s for s in said[id(t)] if re.search(KIND[kind], s) or w["colour"] and re.search(rf"what is drawn in [#\w, ]*{w['colour']}\b.* it has no values", s)]
                state = "missing: " + ("this plot has no values, with a reason" if id(t) in none else "this kind of object is named for this plot" if words else "a count of shapes that nothing explains"
                                       if any(re.match(r"(?:drawn but not measured: )?\d+ ", s) for s in said[id(t)]) else
                                       "the figure has no file, and the report " + ("says only that no plot was found" if "no plot with axes was found" in report else "gives the reason") if fig is None and report else "not named")
                if state.endswith("not named"):
                    note(state, kind=kind, colour=w["colour"], X=w["X"], Y=w["Y"], edge=w["edge"])
            c[f"observation {where}: {state}"] += 1
            for way in ("upright", "level"):
                if not w[way]:
                    continue
                got = _ends(ends_of(f, way), w[way], tol) if f else "missing with its row"
                told = "" if got == "right" else ", named at the point" if f and (_of_bars(way, f["row"]["note"]) or got == "wrong" and re.search(AXIS("y" if way == "upright" else "x"), f["row"]["note"] or "")) else ", named for the plot" if any(_of_bars(way, s) for s in said[id(t)]) or id(t) in none else ", not named"
                c[f"{way} error bar: {got}{told}"] += 1
                if got not in ("right", "missing with its row"):
                    note(f"{way} error bar: {got}{told}", colour=w["colour"], X=w["X"], Y=w["Y"], want=w[way], row=f["row"])
            if f and state == "right":
                if w["name"]:
                    c["name: " + ("right" if f["row"]["series"] == w["name"] else "none given" if not f["row"]["series"] else "wrong")] += 1
                elif f["row"]["series"]:
                    c["name: given to a series that has none"] += 1
                if w["base"] is not None:
                    b = num(f["row"], "baseline")
                    c["base of a bar: " + ("none given" if b is None else "right" if _near(t.y(b), w["base"], tol) else "wrong")] += 1
        own = collections.defaultdict(list)                      # what a row of a line can lie on: the straight pieces between two points of one series of its colour
        for s in t.series:
            if s["mark"] in ("line", "both", "outline"):
                own[SAME.get(s.get("colour"), s.get("colour"))].append([(a, b) for a, b in zip(s.get("X") or [], s.get("Y") or []) if None not in (a, b)])
        for f in free:
            if f["used"]:
                c[{"partner": "row: the partner of an observation", "second row": "row: the second row of one point", "level line": "row: a level line that stands for a series", "wrong": "row: one coordinate wrong"}[f["used"]]] += 1
            elif f["kind"] == "vertex" and None not in (f["X"], f["Y"]) and any(_dist(f["X"], f["Y"], *a, *b) <= tol for p in own[f["colour"]] for a, b in zip(p, p[1:])):
                c["row: on a line of its colour between two points"] += 1
            elif f["kind"] == "level line" and any(s["mark"] == "level" and _near(t.y(v), f["Y"], tol) and (s.get("colour") is None or SAME.get(s["colour"], s["colour"]) == f["colour"]) for s in t.series for v in s.get("y") or []):
                c["row: a level line that is drawn"] += 1
            elif f["kind"] == "vertex" and any(s["mark"] == "level" and s.get("colour") is None and _near(t.y(v), f["Y"], tol) for s in t.series for v in s.get("y") or []) and f["Y"] is not None:
                c["row: on a level line of unknown colour"] += 1
            else:
                told = f["row"]["note"] or ""
                c["row: nothing is drawn there, " + ("and its note says that it may be no data" if re.search(EXTRA, told) else "with a note about another matter" if told else "without a note")] += 1
                note("nothing is drawn there", colour=f["colour"], X=f["X"], Y=f["Y"], row=f["row"])
    return c
