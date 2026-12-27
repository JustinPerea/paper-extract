#!/usr/bin/env python3
"""Draw the charts of chart_families/ (matplotlib, seaborn, ReportLab) and write what they show next to each, in the form random_charts.py compares.

    <python with matplotlib, seaborn and reportlab> draw_charts_wide.py <folder> <first seed> <count>

Each seed draws one family, in turn."""
import collections
import json
import pathlib
import random
import sys

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent)]
from matplotlib import rc_context, rcdefaults  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from chart_families import axes, bars, curves, panels, press  # noqa: E402

rcdefaults()                     # a matplotlibrc of the computer can set another font, and the same seed would then draw another chart
FAMILY = {name: module for module in (axes, bars, curves, panels, press) for name in module.FAMILIES}
SIZE = (360, 252)


def series_of(points, categorical):
    """The points of one plot area as series; "both": a line, a mark or both stand at each point."""
    groups = collections.defaultdict(list)
    for p in points:
        groups[p["series"], p["color"], p["role"]].append(p)
    out = []
    for (name, colour, role), ps in groups.items():
        s = {"name": name, "colour": colour, "dash": None, "x": [p["x"] for p in ps], "y": [p["y"] for p in ps]}
        if role in ("point", "flier"):
            s["mark"] = "both"
            if "ylow" in ps[0]:
                s.update(lo=[p["ylow"] for p in ps], hi=[p["yhigh"] for p in ps])
        elif role == "bar":
            s.update(mark="bar", base=[p["base"] for p in ps], cats=[p.get("label") for p in ps] if categorical else None)
            if "group" in ps[0]:
                s["group"] = [p["group"] for p in ps]
        else:                                        # the parts of a box plot and the cells of a heat map are not read
            continue
        out.append(s)
    return out


def draw(path, family, seed):
    rng, module = random.Random(seed), FAMILY[family]
    if module is press:
        got = press.draw(path, family, rng)
        frames, points, variants, by = got["axes"], got["points"], got["variants"], got["backend"]
    else:
        with rc_context({"font.size": 9, "pdf.fonttype": rng.choice([3, 42]), "path.simplify": False}):
            fig = Figure(figsize=(SIZE[0] / 72, SIZE[1] / 72), dpi=72)
            fig.subplots_adjust(left=.19, right=.95, bottom=.18, top=.87)
            seen, points = [], []

            def record(ax, series, x, y, role="point", **more):
                if ax not in seen:
                    seen.append(ax)
                points.append(dict(axis=seen.index(ax), series=series, role=role, x=float(x), y=float(y), **more))
            variants = module.draw(fig, family, rng, record)
            fig.savefig(path, metadata={"CreationDate": None})
            frames = []                              # the place of an inset is known after the drawing only
            for ax in seen:
                b = ax.bbox
                frames.append(dict(box=[b.x0, SIZE[1] - b.y1, b.x1, SIZE[1] - b.y0], xlim=list(ax.get_xlim()), ylim=list(ax.get_ylim()), xscale=ax.get_xscale(), yscale=ax.get_yscale()))
        by = variants.get("library", "matplotlib")
    numbers = lambda k: all(str(p.get("label", "0")).lstrip("-").isdigit() for p in points if p["axis"] == k)
    return {"seed": seed, "by": f"{by}, families", "form": "pdf", "size": list(SIZE), "panels": [
        {"bbox": f["box"], "xlim": f["xlim"], "ylim": f["ylim"], "xlog": f["xscale"] == "log", "ylog": f["yscale"] == "log", "xlabel": None, "ylabel": None, "kind": f"family {family}",
         "series": series_of([p for p in points if p["axis"] == k], not numbers(k))} for k, f in enumerate(frames)]}


def main(folder, first, count):
    out, names = pathlib.Path(folder), sorted(FAMILY)
    out.mkdir(parents=True, exist_ok=True)
    for seed in range(first, first + count):
        path = out / f"w{seed}.pdf"
        truth = draw(path, names[seed % len(names)], seed)
        path.with_suffix(".json").write_text(json.dumps(truth, default=float))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
