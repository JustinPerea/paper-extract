#!/usr/bin/env python3
"""Compare the chart values paper-extract publishes with the data the charts were drawn from.

    .venv/bin/python harness/tests/random_charts.py --plotter <python with matplotlib> [--first 1] [--count 400] [--form pdf|png] [--other 100] [--wide 260] [--show 20]

draw_charts.py (matplotlib), draw_charts_other.py (pgfplots, gnuplot, R) and draw_charts_wide.py (matplotlib, seaborn, ReportLab) draw random charts; every chart then goes through the same code as a figure of a
paper, and each row of its CSV is compared with the data. The tool itself needs none of these programs. A row is
  right                  a value of the data (or a point on its line) lies where the row says, and every field of the row is right
  wrong                  anything else, without a word in the row's note
  wrong, with a note     the same, but the note says that something is not certain
Wrong series names, wrong axis labels, and marks that are missing are counted on their own; a missing mark is "named" when the JSON says that values of its panel were left out. That is a weak test: any word in the
figure is enough. "said" is the strict one: what a reader of the CSV sees about the same plot has to speak of the same kind of mark, or give the reason why the whole plot
has no values. Error bars that are drawn and missing are counted in the same way.
Exit code 1 when a value is wrong without a note, or a name is wrong."""
import argparse
import collections
import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]


def place(v, lim, log):
    """Where a value stands on its axis: 0 at one end of the plot, 1 at the other."""
    if v is None or log and v <= 0:
        return None
    f = math.log10 if log else float
    return (f(v) - f(lim[0])) / (f(lim[1]) - f(lim[0]))


class Truth:
    """One plot area of the drawing, in points."""

    def __init__(self, p):
        self.p, b = p, p["bbox"]
        self.w, self.h = (b[2] - b[0], b[3] - b[1]) if b else p["size"]
        self.series = p["series"]
        self.labels = {"x": p.get("xlabel"), "y": p.get("ylabel")}
        self.names = {s["name"] for s in self.series if s["name"]}
        for s in self.series:
            s["X"] = [self.x(v) for v in s.get("x") or []] or None
            s["Y"] = [self.y(v) for v in s.get("y") or []] or None

    def x(self, v):
        q = place(v, self.p["xlim"], self.p["xlog"])
        return None if q is None else q * self.w

    def y(self, v):
        q = place(v, self.p["ylim"], self.p["ylog"])
        return None if q is None else q * self.h

    def inside(self, X, Y, by=0.5):
        return (X is None or -by <= X <= self.w + by) and (Y is None or -by <= Y <= self.h + by)


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def line_dist(s, X, Y):
    pts = [(a, b) for a, b in zip(s["X"], s["Y"]) if a is not None and b is not None]
    return min((seg_dist(X, Y, *a, *b) for a, b in zip(pts, pts[1:])), default=math.hypot(X - pts[0][0], Y - pts[0][1]) if pts else 1e9)


def at_x(s, xs, ys, X):
    """The values of ys at X, on the straight pieces between its points (all of them, where the line stands upright)."""
    out = []
    for (a, ya), (b, yb) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        if None not in (a, b, ya, yb) and min(a, b) - .4 <= X <= max(a, b) + .4:
            out.append(ya if abs(b - a) < 1e-9 else ya + (yb - ya) * max(0, min(1, (X - a) / (b - a))))
    return out


LINES, MARKS = {"line", "outline", "both"}, {"marker", "bare error bar", "both"}


def judge(row, t, tol):
    """(why the row is wrong or None, the series it may belong to) in plot area t."""
    mark = row["mark"]
    num = lambda k: row.get(k) if isinstance(row.get(k), (int, float)) else None
    X, Y = t.x(num("x")) if num("x") is not None else None, t.y(num("y")) if num("y") is not None else None
    if num("x") is not None and X is None or num("y") is not None and Y is None:
        return "no such place on a log axis", []
    if mark == "band" or "edge of a band" in mark:
        fits = []
        for s in t.series:
            if s["mark"] == "band" and X is not None:
                lo, hi = [t.y(v) for v in s["lo"]], [t.y(v) for v in s["hi"]]
                near = lambda ys, v: v is not None and any(abs(q - v) <= tol for q in at_x(s, s["X"], ys, X))
                clip = lambda v: v
                ok = near(lo, clip(t.y(num("y_low")))) and near(hi, clip(t.y(num("y_high")))) if mark == "band" else near(lo if "lower" in mark else hi, Y)
                if s.get("step") and max((abs(p - q) for e in (lo, hi) for p, q in zip(e, e[1:]) if None not in (p, q)), default=0) > tol:
                    ok = False
                if ok:
                    fits.append(s)
        return (None if fits else "band not where the data is"), fits
    if mark == "bar":
        fits, why = [], "bar not where the data is"
        for s in t.series:
            if s["mark"] == "bar":
                for k, v in enumerate(s["y"]):
                    if Y is None or abs(t.y(v) - Y) > tol:
                        continue
                    cats, cat = s.get("cats"), row.get("category")
                    if num("baseline") is not None and abs(t.y(s["base"][k]) - t.y(num("baseline"))) > tol:
                        why = "wrong baseline"
                        continue
                    if cats and cats[k] is not None:
                        if cat != cats[k] and cat is not None:
                            why = "wrong category"
                            continue
                        if num("x") is not None:
                            why = "x of a bar with a category"
                            continue
                    elif s["X"] and s["X"][k] is not None and X is not None:
                        if abs((t.x(s["group"][k]) if s.get("group") else s["X"][k]) - X) > tol:
                            why = "wrong x of a bar"
                            continue
                    elif cat is not None and s["X"] and s["X"][k] is not None:
                        c = None
                        try:
                            c = t.x(float(str(cat).replace("−", "-")))
                        except ValueError:
                            pass
                        steps = [abs(q - s["X"][k]) for j, q in enumerate(s["X"]) if j != k and q is not None]            # bars side by side at a number have it as their name
                        if c is None or abs(c - s["X"][k]) > max(tol, 0.5 * min(steps, default=0)):
                            why = "tick label as category"
                            continue
                    if num("y_low") is not None and ("lo" not in s or abs(t.y(s["lo"][k]) - t.y(num("y_low"))) > tol or abs(t.y(s["hi"][k]) - t.y(num("y_high"))) > tol):
                        why = "wrong error bar"
                        continue
                    fits.append(s)
        return (None if fits else why), fits
    if mark == "horizontal bar":
        why = "bar not where the data is"
        for s in t.series:
            for k, v in enumerate(s["x"]) if s["mark"] == "hbar" else ():
                if X is not None and abs(t.x(v) - X) <= tol:
                    if num("baseline") is not None and abs(t.x(s["base"][k]) - t.x(num("baseline"))) > tol:
                        why = "wrong baseline"
                    elif row.get("category") and row["category"] != s["cats"][k]:
                        why = "wrong category"
                    else:
                        return None, [q for q in t.series if q["mark"] == "hbar" and any(abs(t.x(w) - X) <= tol for w in q["x"])]
        return why, []
    if mark == "reference line":
        for s in t.series:
            if X is not None and s["mark"] == "upright" and abs(s["X"][0] - X) <= tol:
                return None, [s]
            if Y is not None and s["Y"] and s["mark"] in LINES | {"level"} and any(abs(a - Y) <= tol and abs(b - Y) <= tol for a, b in zip(s["Y"], s["Y"][1:] or s["Y"]) if None not in (a, b)):
                return None, [s]
        return "reference line without one", []
    if X is None or Y is None:
        fits = [s for s in t.series if s["mark"] in MARKS | LINES and Y is not None and any(q is not None and abs(q - Y) <= tol for q in s["Y"])]
        return (None if fits else "mark not where the data is"), fits
    fits, why = [], f"{'line' if mark in ('line', 'series') else 'mark'} not where the data is"
    for s in t.series:
        if s["mark"] == "level" and mark != "marker" and abs(s["Y"][0] - Y) <= tol:
            fits.append(s)
        if s["mark"] == "upright" and "marker" not in mark and abs(s["X"][0] - X) <= tol:
            fits.append(s)
        if not s["X"] or not s["Y"] or s["mark"] not in LINES | MARKS:
            continue
        if mark in ("line", "dot of a dotted line"):
            ok = s["mark"] in LINES and line_dist(s, X, Y) <= tol + (s.get("width_pt") or 0)
        else:
            ok = s["mark"] in MARKS and any(None not in (a, b) and abs(a - X) <= tol and abs(b - Y) <= tol for a, b in zip(s["X"], s["Y"]))
        if not ok:
            continue
        if num("y_low") is not None or num("y_high") is not None:
            lo, hi = t.y(num("y_low")), t.y(num("y_high"))
            if not any(None not in (a, lo, hi) and abs(a - X) <= tol and abs(t.y(p) - lo) <= tol and abs(t.y(q) - hi) <= tol for a, p, q in zip(s["X"], s.get("lo") or [], s.get("hi") or [])):
                why = "wrong error bar"
                continue
        fits.append(s)
    return (None if fits else why), fits


def overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    i = max(0, w) * max(0, h)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i or 1)


# words that speak of a kind of mark
KIND = {"marker": r"\bmark|\bdot|circle|square|triangle|surface|heat|image|x axis could not|second y", "line": r"\bline|curve|stroke|outline|surface|heat|image|filled shape|x axis could not|second y",
        "bar": r"second y|\bbar|rectangle|shape|pattern|heat|image", "error bar": r"second y|error bar|upright stroke|level stroke|edge of the plot"}


def compare(truth, fig, boxes, image):
    """Counter of what the CSV of one chart holds, and examples of what is wrong. boxes: {(work file, panel there): plot area in points}."""
    import chart_values
    panels, c, bad = [Truth(p) for p in truth["panels"]], collections.Counter(), []
    tol = 2.5 * 72 / truth["dpi"] if image else 0.35
    got = [(q, m) for q in (fig or {}).get("panels", []) for m in q["measurements"]]
    seen = {id(t): [] for t in panels}
    for q, m in got:
        rows = list(chart_values.rows({"panels": [{**q, "measurements": [m]}]}))
        box = boxes.get((m["measured_in"], m["panel_there"]))
        if box and all(t.p["bbox"] for t in panels):
            best = max(overlap(box, t.p["bbox"]) for t in panels)
            cand = [t for t in panels if overlap(box, t.p["bbox"]) >= best - 0.02 and best > 0]
        else:
            cand = panels
        # two axes on one plot area, or no known place: the one that fits more rows
        t = max(cand, key=lambda t: sum(judge(r, t, tol)[0] is None for r in rows), default=None)
        if t is None:
            c["wrong"] += len(rows)
            bad.append(("no such plot area", None))
            continue
        for a in "xy":
            said, want = m["axes"][a]["label"], cand[0].labels[a]           # the second axis of a plot area is drawn after its own
            if said and want is not None and "".join(said.split()) != "".join(want.split()):
                c["wrong axis label"] += 1
                bad.append(("axis label", f"{a}: {said!r} for {want!r}"))
        for r in rows:
            why, fits = judge(r, t, tol)
            seen[id(t)].append(r)
            for what in (f"chart: {t.p['kind']}", f"mark: {'marker' if r['mark'].startswith('marker') else r['mark']}"):
                c[(what, ("wrong" if why else "right") + (", with a note" if r["note"] else ""))] += 1
            if why:
                c["wrong, with a note" if r["note"] else "wrong"] += 1
                if not r["note"]:
                    bad.append((f"{why} [{r['mark']}]", {k: v for k, v in r.items() if v not in (None, "") and k not in ("how_obtained", "x_label", "y_label", "panel_name")}))
                continue
            c["right" if not r["note"] else "right, with a note"] += 1
            if r["series"] and (None in (r["x"], r["y"]) and r["mark"].startswith("marker") or "off by a point or two" in r["note"]):
                continue                 # many points stand at one height, or near one place
            if r["series"]:              # where two series cross, the row may be nearer to the other one
                fits = fits + judge(r, t, 3 * tol)[1]
            if r["series"] and r["series"] not in {s["name"] for s in fits} | {s.get("of") for s in fits if s["mark"] == "band"}:
                c["wrong name"] += 1
                bad.append(("wrong name", {k: r[k] for k in ("panel", "series", "colour", "mark", "x", "y")} | {"true": [s["name"] for s in fits]}))
            elif r["series"]:
                c["named"] += 1
    # what is drawn and not in the CSV
    left = bool(fig) and bool(fig["panels_without_values"] or fig["values_left_out"] or fig.get("drawn_but_not_measured"))
    told = {id(t): "; ".join(dict.fromkeys(q for r in seen[id(t)] for q in (r["panel_left_out"], r["note"]) if q and q != "yes")) for t in panels}
    for t in panels:                      # two axes on one plot area: a reader sees them as one
        same = [q for q in panels if q is not t and t.p["bbox"] and q.p["bbox"] and overlap(t.p["bbox"], q.p["bbox"]) > 0.95]
        told[id(t)] += "".join("; " + told[id(q)] for q in same if not seen[id(t)] and seen[id(q)])
    without = [t for t in panels if not seen[id(t)] and not told[id(t)]]
    places = {tuple(round(v) for v in t.p["bbox"]) if t.p["bbox"] else id(t) for t in without}
    whole = not fig or len(places) <= len(fig["panels_without_values"])
    for t in panels:
        said = lambda kind: whole if any(t is q for q in without) else re.search(KIND[kind], told[id(t)]) is not None
        rows, near = seen[id(t)], lambda X, Y, r: abs(X - r[0]) <= tol and abs(Y - r[1]) <= tol
        at = [(t.x(r["x"]) if isinstance(r["x"], (int, float)) else None, t.y(r["y"]), r["mark"], r["colour"]) for r in rows if isinstance(r["y"], (int, float))]
        level = [(t.y(r["y"]), r["colour"]) for r in rows if r["mark"] == "reference line" and isinstance(r["y"], (int, float))]
        named = left or any("second" in r["note"] for v in seen.values() for r in v) or any("x axis could not be read" in r["note"] or "off by a point or two" in r["note"] for r in rows)
        marks, lines, bars = ([q for q in at if None not in q[:2] and ("marker" in q[2] or q[2] == "dot")], [q for q in at if None not in q[:2] and q[2] == "line"] + [q for y, c in level for q in ((0, y, "line", c), (t.w, y, "line", c))], [q for q in at if q[2] == "bar"])
        for s in t.series:
            if s["mark"] == "both":      # one of them is enough
                want = [(a, b) for a, b in zip(s["X"], s["Y"]) if None not in (a, b) and t.inside(a, b, -0.5)]
                miss = sum(not any(near(a, b, q) for q in marks + lines) and not any(q[0] is None and abs(q[1] - b) <= tol for q in at) for a, b in want)
            elif s["mark"] in ("marker",) and s["X"]:
                want = [(a, b) for a, b in zip(s["X"], s["Y"]) if None not in (a, b) and t.inside(a, b, -0.5)]
                miss = sum(not any(near(a, b, q) for q in marks) for a, b in want)
            elif s["mark"] in LINES and s["X"]:
                want = [(a, b) for a, b in zip(s["X"], s["Y"]) if None not in (a, b) and t.inside(a, b, -0.5)]
                if image:
                    miss = sum(not any(abs(q[0] - a) <= 3 + tol for q in lines) for a, b in want)
                else:                    # a drawing program leaves out points in the middle of a straight stretch
                    seg = [(p, q) for p, q in zip(lines, lines[1:]) if p[3] == q[3]]
                    miss = sum(not any(near(a, b, q) for q in lines) and not any(seg_dist(a, b, *p[:2], *q[:2]) <= 3 * tol for p, q in seg) for a, b in want)
            elif s["mark"] == "hbar":
                want = s["x"]
                miss = sum(not any(isinstance(r["x"], (int, float)) and r["mark"] == "horizontal bar" and abs(t.x(v) - t.x(r["x"])) <= tol for r in rows) for v in want)
            elif s["mark"] == "bar":
                want = [v for v, f in zip(s["y"], s["base"]) if v != f]
                miss = sum(not any(q[1] is not None and abs(t.y(v) - q[1]) <= tol for q in bars) for v in want)
            else:
                continue
            if miss:
                kind = "bar" if "bar" in s["mark"] else "line" if s["mark"] in LINES else "marker"
                c["missing, said" if said(kind) else "missing, not said in the CSV"] += miss
                if not said(kind):
                    c[("not said", kind, t.p["kind"])] += miss
            if s.get("lo") and s["mark"] in LINES | MARKS | {"both"} and s["X"]:         # an error bar: the point is there, and the ends are not
                for a, b, lo, hi in zip(s["X"], s["Y"], s["lo"], s["hi"]):
                    if None in (a, b, t.y(lo), t.y(hi)) or not t.inside(a, b, -0.5) or abs(t.y(lo) - t.y(hi)) < 2:
                        continue
                    at_ = [r for r in rows if isinstance(r["y"], (int, float)) and abs(t.y(r["y"]) - b) <= tol and (not isinstance(r["x"], (int, float)) or abs(t.x(r["x"]) - a) <= tol) and r["mark"] != "bar"]
                    if at_:
                        c["error bars drawn"] += 1
                        if not any(r["y_low"] not in (None, "") for r in at_):
                            c["error bar missing, said" if any(re.search(KIND["error bar"], r["note"]) for r in at_) or said("error bar") else "error bar missing, not said in the CSV"] += 1
            c["marks drawn"] += len(want)
            c[(f"chart: {t.p['kind']}", "drawn")] += len(want)
            c[(f"chart: {t.p['kind']}", "missing, named" if named or not fig else "missing")] += miss
            c["missing, named" if named or not fig else "missing"] += miss
            if miss and not named and fig:
                bad.append((f"missing without a word: {s['mark']}", {"name": s["name"], "colour": s.get("colour"), "missing": miss, "of": len(want), "kind": t.p["kind"]}))
    c["charts with values" if got else "charts without values"] += 1
    return c, bad


def one(job):
    """(chart, counts, examples) of one drawing."""
    path, folder = pathlib.Path(job[0]), pathlib.Path(job[1])
    import pymupdf
    import chart_points
    import chart_values
    truth = json.loads(path.with_suffix(".json").read_text())
    P, name, boxes, image = folder / path.stem, path.stem, {}, truth["form"] == "png"
    (P / "work/charts").mkdir(parents=True, exist_ok=True)
    try:
        if image:
            import raster_chart
            arr = raster_chart.image_file(path)
            truth["dpi"] = arr.shape[1] * 72 / truth["size"][0]
            out, _ = raster_chart.analyse(arr, 26)
            rel, k = f"work/charts/{name}_raster.json", 72 / truth["dpi"]
            (P / rel).write_text(json.dumps({"figure": name, "image": {"source": f"{name}.png", "width": arr.shape[1], "height": arr.shape[0]}, **out}))
            boxes = {(rel, p["panel"]): [v * k for v in p["plot_box_px"]] for p in out["panels"]}
        else:
            if truth["form"] == "shapes":
                pdf = path.with_suffix(".pdf")
                pdf.write_bytes(pymupdf.open(path).convert_to_pdf())
                path = pdf
            out, rel = chart_points.analyse(str(path)), f"work/charts/{name}.json"
            (P / rel).write_text(json.dumps(out, default=lambda o: list(o) if hasattr(o, "__iter__") else float(o)))
            f = truth["size"][0] / out["page_size_pt"][0]
            boxes = {(rel, k): [v * f for v in p["bbox_pt"]] for k, p in enumerate(out["panels"])}
        man = {"figures": [{"id": name, "number": "1", "sources": [f"{name}.{'png' if image else 'pdf'}"]}]}
        if not image:
            d = json.loads((P / rel).read_text())
            (P / rel).write_text(json.dumps({**d, "file": f"work/{name}.pdf"}))
        fig = chart_values.build(P, man).get(name)
        c, bad = compare(truth, fig, boxes, image)
        import occurrences
        tol = 2.5 * 72 / truth["dpi"] if image else 0.35
        report = "\n".join(l for l in chart_values.report(P, P / "out", man)[0] if "Figure 1" in l) if fig is None else None
        import observations
        c.update({("third", k): n for k, n in observations.score([Truth(p) for p in truth["panels"]], fig, boxes, overlap, tol, report).items()})
        c.update({("second", k): n for k, n in occurrences.score([Truth(p) for p in truth["panels"]], fig, boxes, overlap, tol, report).items()})
    except Exception:
        import traceback
        c, bad = collections.Counter({"stopped": 1}), [("stopped", traceback.format_exc()[-900:])]
    return path.stem, truth, c, bad


def draw(folder, plotter, first, count, form, other, procs, wide=0):
    """Draw the charts, a few hundred at once in every process; returns the files."""
    import draw_charts_other
    jobs, step = [], max(1, math.ceil(count / procs))
    for a in range(first, first + count, step):
        jobs.append(subprocess.Popen([plotter, str(HERE / "draw_charts.py"), str(folder), str(a), str(min(step, first + count - a)), form], stderr=subprocess.PIPE, text=True))
    step = max(1, math.ceil(wide / procs))
    for a in range(first, first + (wide if form != "png" else 0), step):
        jobs.append(subprocess.Popen([plotter, str(HERE / "draw_charts_wide.py"), str(folder), str(a), str(min(step, first + wide - a))], stderr=subprocess.PIPE, text=True))
    for j in jobs:
        err = j.communicate()[1]
        if j.returncode:
            raise SystemExit(f"{pathlib.Path(j.args[1]).name} stopped: {err[-900:]}")
    if form != "png" and other:
        have = draw_charts_other.available()
        print("drawn with matplotlib" + "".join(f", {p}" for p in have) + "".join(f"; {p} is not installed" for p in draw_charts_other.PROGRAMS if p not in have))
        for p in have:
            draw_charts_other.draw(p, folder / p, range(first, first + other))
    return sorted(q.with_suffix("." + {"pdf": "pdf", "shapes": "svg", "png": "png"}[json.loads(q.read_text())["form"]]) for q in folder.rglob("*.json"))


ORDER = ["right", "right, with a note", "wrong, with a note", "wrong", "named", "wrong name", "wrong axis label", "marks drawn", "missing, named", "missing", "missing, said", "missing, not said in the CSV",
         "error bars drawn", "error bar missing, said", "error bar missing, not said in the CSV", "charts with values",
         "charts without values", "stopped"]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--plotter", required=True, help="a Python that has matplotlib")
    a.add_argument("--first", type=int, default=1)
    a.add_argument("--count", type=int, default=400, help="charts drawn with matplotlib")
    a.add_argument("--other", type=int, default=100, help="charts drawn with each of pgfplots, gnuplot and R")
    a.add_argument("--wide", type=int, default=0, help="charts of the 26 families in chart_families/ (needs seaborn and reportlab as well)")
    a.add_argument("--form", default="pdf", choices=["pdf", "png"])
    a.add_argument("--folder", help="keep the charts here (default: a temporary folder)")
    a.add_argument("--procs", type=int, default=4)
    a.add_argument("--show", type=int, default=20)
    o = a.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        D = pathlib.Path(o.folder or tmp)
        (D / "charts").mkdir(parents=True, exist_ok=True)
        files = draw(D / "charts", o.plotter, o.first, o.count, o.form, o.other, o.procs, o.wide)
        with ProcessPoolExecutor(o.procs) as ex:
            res = list(ex.map(one, [(str(f), str(D / "papers")) for f in files], chunksize=4))
    total, by, why, charts = collections.Counter(), {}, collections.Counter(), collections.defaultdict(list)
    for name, truth, c, bad in res:
        total += c
        kind = truth["by"] + (", text as shapes" if truth["form"] == "shapes" else "")
        by.setdefault(kind, collections.Counter()).update(c)
        for w, what in bad:
            why[w] += what["missing"] if w.startswith("missing") else 1
            if len(charts[w]) < 6 and name not in charts[w]:
                charts[w].append(name)
    (D / "result.json").write_text(json.dumps([(n, {str(k): v for k, v in c.items()}, bad) for n, _, c, bad in res], default=str)) if o.folder else None
    for kind, c in [*by.items(), ("ALL", total)]:
        n = c["charts with values"] + c["charts without values"] + c["stopped"]
        print(f"{kind}: {n} charts; " + ", ".join(f"{k} {c[k]}" for k in ORDER if c[k]))
    print()
    for (_, kind, chart), n in sorted(((k, n) for k, n in total.items() if isinstance(k, tuple) and k[0] == "not said"), key=lambda q: -q[1])[:12]:
        print(f"  {n:6}  not said in the CSV: {kind} in a chart of {chart}")
    for what in sorted({k[0] for k in total if isinstance(k, tuple) and k[0] not in ("not said", "second", "third")}):
        n = {k: total[(what, k)] for k in ("right", "right, with a note", "wrong, with a note", "wrong", "drawn", "missing, named", "missing")}
        print(f"  {what:34}" + ", ".join(f"{k} {v}" for k, v in n.items() if v))
    print()
    for w, n in why.most_common(o.show):
        print(f"{n:6}  {w}: {' '.join(charts[w])}")
    second = {k[1]: n for k, n in total.items() if isinstance(k, tuple) and k[0] == "second"}
    print("\nThe second count (occurrences.py): one row for one observation, both ends of an error bar, and only a sentence about the lost thing names it")
    for k in sorted(second):
        print(f"  {second[k]:7}  {k}")
    third = {k[1]: n for k, n in total.items() if isinstance(k, tuple) and k[0] == "third"}
    print("\nThe third count (observations.py): each observation and each row in one class; error bars, bases and names checked; a note counts only for its own matter")
    for k in sorted(third):
        print(f"  {third[k]:7}  {k}")
    clean = not (total["wrong"] or total["wrong name"] or total["wrong axis label"] or total["stopped"])
    print("\nNO WRONG VALUE WITHOUT A NOTE" if clean else "\nWRONG VALUES")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
