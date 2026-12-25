#!/usr/bin/env python3
"""Draw charts from known random data, for random_charts.py. Needs matplotlib, which paper-extract itself does not: run it with another Python.

    <python with matplotlib> draw_charts.py <folder> <first seed> <number of charts> [pdf|png|mixed]

Chart <seed> becomes <folder>/m<seed>.pdf (or .png) and m<seed>.json, which holds the truth: every plot area with its place on the page, its axes, and the
data drawn in it. The same seed always gives the same chart."""
import json
import pathlib
import random
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Polygon  # noqa: E402

NAMES = ["Trout", "Pike", "Perch", "Alpha run", "Model B", "baseline", "ours (full)", "w/o memory", "GPT-J", "N = 512", "lambda 0.1", "Control",
         "Treated", "Species A", "k = 3", "Observed", "Theory", "Null model", "fit", "Site 12"]
COLOURS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#17becf", "#000000", "#7f7f7f", "#e6ab02", "#003399"]
WORDS = ["Loss", "Accuracy", "Rate", "Score", "Density", "Depth", "Count", "Reward", "Flow", "Error", "Yield", "Power"]
UNITS = ["", "", " (%)", " (ms)", " [km]", " (thousands)", " (a.u.)"]
CATS = ["Elbe", "Rhine", "Oder", "Main", "Weser", "Ems", "Inn", "Isar", "Lech", "Saale"]
MARKS = ["o", "s", "^", "D", "v", "x", "+", "*", "<", ">", "P", "X", "."]


class Chart:
    def __init__(self, seed):
        self.r, self.np, self.panels, self.kinds = random.Random(seed), np.random.default_rng(seed), [], []

    def scale(self):
        """A typical size and offset of numbers on an axis."""
        r = self.r
        size = r.choice([1, 1, 1, 10, 100, 1000, 0.1, 0.01, 1e4, 1e6, 1e-3])
        return size, r.choice([0, 0, 0, r.uniform(-1, 1), r.uniform(1, 5)]) * size

    def curve(self, n, lo=0.0, hi=1.0):
        """n values between lo and hi with one of several shapes, steep ones included."""
        r, t = self.r, np.linspace(0, 1, n)
        kind = r.choice(["line", "decay", "sine", "walk", "logistic", "spike", "power", "flat"])
        y = {"line": lambda: t * r.choice([1, -1]), "decay": lambda: np.exp(-t * r.uniform(2, 25)), "sine": lambda: np.sin(t * r.uniform(3, 30)),
             "walk": lambda: np.cumsum(self.np.normal(size=n)), "logistic": lambda: 1 / (1 + np.exp(-(t - r.uniform(.3, .7)) * r.uniform(8, 80))),
             "spike": lambda: np.exp(-((t - r.uniform(.2, .8)) / r.uniform(.005, .08)) ** 2), "power": lambda: (t + .02) ** r.uniform(-1.2, 2),
             "flat": lambda: np.zeros(n) + r.choice([0, 0, .3])}[kind]()
        if r.random() < .4:
            y = y + self.np.normal(size=n) * .03 * (np.ptp(y) or 1)
        a, b = y.min(), y.max()
        f = np.zeros(n) + y[0] if a == b else (y - a) / (b - a)
        u, v = sorted((r.uniform(0, 1), r.uniform(0, 1)))
        if v - u < .15:
            u, v = 0, 1
        return lo + (hi - lo) * (u + (v - u) * f)


def style(c):
    r = c.r
    matplotlib.rcdefaults()
    plt.rcParams.update({
        "font.size": r.choice([6, 7, 8, 9, 10, 10, 12, 14]), "pdf.fonttype": r.choice([3, 42]), "axes.linewidth": r.choice([.4, .5, .8, .8, 1, 1.5]),
        "xtick.direction": r.choice(["out", "out", "in", "inout"]), "axes.spines.top": (top := r.random() < .6), "axes.spines.right": top,
        "lines.linewidth": r.choice([.5, .8, 1, 1.5, 1.5, 2, 3]), "lines.markersize": r.choice([2, 3, 4, 5, 6, 6, 8]), "legend.frameon": r.random() < .7,
        "font.family": r.choice(["DejaVu Sans", "DejaVu Sans", "DejaVu Serif"]), "axes.grid": r.random() < .35, "grid.linewidth": r.choice([.4, .8]),
        "legend.fancybox": r.random() < .5, "grid.linestyle": r.choice(["-", "--", ":"]), "axes.axisbelow": r.choice([True, "line"]),
        "mathtext.fontset": r.choice(["dejavusans", "dejavusans", "cm", "stix"]), "axes.formatter.use_mathtext": r.random() < .3,
        "axes.unicode_minus": r.random() < .7, "svg.fonttype": "path", "xtick.major.size": r.choice([2, 3.5, 3.5, 5])})
    plt.rcParams["ytick.direction"] = plt.rcParams["xtick.direction"]


def draw_panel(c, ax, kind, log=("", ""), limits=None, lone=True):
    """Draw one plot area and note its truth. limits: (xlim, ylim) shared with another plot area."""
    r, series, extra = c.r, [], {}
    (sx, ox), (sy, oy) = c.scale(), c.scale()
    if limits:
        (x0, x1), (y0, y1) = limits
    else:
        x0, x1, y0, y1 = ox, ox + sx * r.uniform(.5, 1.5), oy, oy + sy * r.uniform(.5, 1.5)
    if log[0] == "log":
        x0 = 10.0 ** r.randint(-6, 4)
        x1 = x0 * 10 ** r.uniform(1.3, 6)
        ax.set_xscale("log")
    if log[1] == "log":
        y0 = 10.0 ** r.randint(-6, 4)
        y1 = y0 * 10 ** r.uniform(1.3, 6)
        ax.set_yscale("log")
    X = lambda n: 10 ** np.linspace(np.log10(x0), np.log10(x1), n) if log[0] == "log" else np.linspace(x0, x1, n)
    to_y = (lambda f: 10 ** (np.log10(y0) + np.asarray(f) * (np.log10(y1) - np.log10(y0)))) if log[1] == "log" else (lambda f: y0 + np.asarray(f) * (y1 - y0))
    k = r.randint(1, 6 if kind in ("lines", "scatter", "mixed") else 3)
    names, colours = r.sample(NAMES, 8), r.sample(COLOURS, 8)
    if r.random() < .25:
        colours = [colours[0], colours[0], colours[1], colours[1]] + colours[4:]          # two looks of one colour
    dashes = ["-", "--", ":", "-."]
    with_legend = r.random() < .75

    def add(name, mark, x=None, y=None, colour=None, dash="-", **more):
        series.append({"name": name if with_legend and name else None, "mark": mark, "x": None if x is None else np.asarray(x, float).tolist(),
                       "y": None if y is None else np.asarray(y, float).tolist(), "colour": matplotlib.colors.to_hex(colour) if colour else None, "dash": dash, **more})

    def lines(j, marker=False):
        n = r.choice([3, 5, 6, 8, 12, 20, 40, 100, 200, 400])
        if marker:
            n = min(n, 40)
        x, y = X(n), to_y(c.curve(n))
        if r.random() < .3 and log[0] != "log":
            x = np.sort(c.np.uniform(x0, x1, n))
        dash = dashes[j % 4] if colours[j] in colours[:j] or r.random() < .3 else "-"
        m = r.choice(MARKS) if marker else None
        hollow = marker and r.random() < .3
        ax.plot(x, y, color=colours[j], ls=dash, marker=m, label=names[j], **({"markerfacecolor": "white"} if hollow else {}), clip_on=r.random() > .05)
        add(names[j], "line", x, y, colours[j], dash)
        if m:
            add(names[j], "marker", x, y, colours[j])

    def scatter(j):
        n = r.choice([4, 8, 15, 30, 80, 300])
        x = 10 ** c.np.uniform(np.log10(x0), np.log10(x1), n) if log[0] == "log" else c.np.uniform(x0, x1, n)
        y = to_y(c.np.uniform(0, 1, n))
        m, s = r.choice(MARKS), r.choice([.4, 2, 6, 15, 25, 36, 80, 150])
        look = {"facecolors": "none", "edgecolors": colours[j]} if r.random() < .3 and m not in "x+.*" else {"color": colours[j]}
        ax.scatter(x, y, s=s, marker=m, label=names[j], alpha=r.choice([1, 1, .6]), **look)
        add(names[j], "marker", x, y, colours[j])

    def errorbar(j):
        n = r.choice([3, 4, 5, 8, 12])
        x = X(n + 2)[1:-1]
        f = np.clip(c.curve(n), .12, .88)
        lo, hi = to_y(f - c.np.uniform(.02, .1, n)), to_y(f + c.np.uniform(.02, .1, n))
        y = to_y(f)
        m = r.choice(["o", "s", "", "^"])
        ax.errorbar(x, y, yerr=[y - lo, hi - y], color=colours[j], marker=m, capsize=r.choice([0, 2, 3]), ls=(ls := r.choice(["-", "-", "none", "--"])), label=names[j])
        if ls != "none":
            add(names[j], "line", x, y, colours[j], ls, lo=lo.tolist(), hi=hi.tolist())
        if m:
            add(names[j], "marker", x, y, colours[j], lo=lo.tolist(), hi=hi.tolist())
        if not m and ls == "none":
            add(names[j], "bare error bar", x, y, colours[j], lo=lo.tolist(), hi=hi.tolist())

    def band(j):
        n = r.choice([5, 10, 30, 100])
        x, f = X(n), np.clip(c.curve(n), .1, .9)
        w = np.abs(c.curve(n, .01, .1))
        lo, hi = to_y(f - w), to_y(f + w)
        ax.plot(x, to_y(f), color=colours[j], label=names[j])
        step = r.choice([None, None, None, "mid", "post"])
        ax.fill_between(x, lo, hi, color=colours[j], alpha=r.choice([.2, .3, 1.0]) if step is None else .3, step=step, lw=0)
        add(names[j], "line", x, to_y(f), colours[j])
        add(None, "band", x, None, colours[j], lo=lo.tolist(), hi=hi.tolist(), step=step, of=names[j])

    def step(j):
        n = r.choice([5, 8, 15, 40])
        x, y, where = X(n), to_y(c.curve(n)), r.choice(["pre", "post", "mid"])
        ln, = ax.step(x, y, where=where, color=colours[j], label=names[j])
        if where == "post":
            px, py = np.repeat(x, 2)[1:], np.repeat(y, 2)[:-1]
        elif where == "pre":
            px, py = np.repeat(x, 2)[:-1], np.repeat(y, 2)[1:]
        else:
            m = (x[1:] + x[:-1]) / 2
            px, py = np.concatenate([[x[0]], np.repeat(m, 2), [x[-1]]]), np.repeat(y, 2)
        add(names[j], "line", px, py, colours[j])

    def hist():
        data, bins = c.np.normal(size=r.choice([50, 400])) * (x1 - x0) / 8 + (x0 + x1) / 2, r.choice([6, 12, 30])
        h, e = np.histogram(data, bins=bins)
        kindh = r.choice(["bar", "bar", "step", "stepfilled"])
        ax.hist(data, bins=e, color=colours[0], label=names[0], histtype=kindh, **({"edgecolor": r.choice(["black", "white"])} if kindh == "bar" and r.random() < .5 else {}))
        if kindh == "bar":
            add(names[0], "bar", (e[1:] + e[:-1]) / 2, h, colours[0], base=[0] * len(h), left=e[:-1].tolist(), right=e[1:].tolist())
        else:
            add(names[0], "outline", np.repeat(e, 2), np.concatenate([[0], np.repeat(h, 2), [0]]), colours[0])

    def bars(how):
        n, g = r.randint(2, 8), r.randint(1, 4) if how != "simple" else 1
        cats = r.sample(CATS, n)
        numeric = r.random() < .2 and how != "horizontal"
        at = np.arange(n) * (r.choice([1, 2, 5]) if numeric else 1)
        unit = at[1] - at[0]
        width = r.choice([.5, .8, .9]) * unit
        base = np.zeros(n)
        negative = how in ("simple", "grouped") and r.random() < .2
        hatch = {"hatch": r.choice(["//", "xx", "\\\\"])} if r.random() < .2 else {}
        for j in range(g):
            v = c.np.uniform(.05, 1, n) * sy * (np.where(c.np.random(n) < .4, -1, 1) if negative else 1)
            if how == "stacked":
                ax.bar(at, v, width, bottom=base, color=colours[4 + j], label=names[j], **hatch)
                add(names[j], "bar", at if numeric else None, base + v, colours[4 + j], base=base.tolist(), cats=None if numeric else cats, left=(at - width / 2).tolist())
                base = base + v
            elif how == "horizontal":
                ax.barh(at, v, .8, color=colours[4 + j], label=names[j], left=base, **hatch)
                add(names[j], "hbar", base + v, None, colours[4 + j], base=base.tolist(), cats=cats)
                base = base + v
            else:
                w = width / g
                err = np.abs(v) * .1 if r.random() < .3 else None
                p = at - width / 2 + w * (j + .5)
                ax.bar(p, v, w, color=colours[4 + j], label=names[j], yerr=err, capsize=r.choice([0, 2]), **({"edgecolor": "black"} if r.random() < .3 else {}), **(hatch if j % 2 == 0 else {}))
                add(names[j], "bar", p if numeric else None, v, colours[4 + j], base=[0] * n, cats=None if numeric else cats, left=(p - w / 2).tolist(), **({"group": at.tolist()} if numeric else {}),
                    **({"lo": (v - err).tolist(), "hi": (v + err).tolist()} if err is not None else {}))
        if how == "horizontal":
            ax.set_yticks(at, cats)
        elif not numeric:
            two = r.random() < .2
            shown = [f"{q}\n{r.choice(['basin', 'river'])}" for q in cats] if two else cats
            ax.set_xticks(at, shown, rotation=(rot := 0 if two else r.choice([0, 0, 0, 45, 90])), ha="right" if rot == 45 else "center")
            if two:
                for s in series:
                    if s.get("cats") is not None:
                        s["cats"] = [q.replace("\n", " ") for q in shown]

    def heat():
        a = c.np.uniform(size=(r.randint(3, 12), r.randint(3, 12))) * sy
        if r.random() < .5:
            im = ax.imshow(a, aspect="auto", extent=(x0, x1, y0, y1), cmap=r.choice(["viridis", "coolwarm", "Greys"]))
        else:
            im = ax.pcolormesh(np.linspace(x0, x1, a.shape[1] + 1), np.linspace(y0, y1, a.shape[0] + 1), a, cmap=r.choice(["viridis", "coolwarm"]))
        ax.grid(False)
        if r.random() < .7:
            ax.figure.colorbar(im, ax=ax)
        add(None, "heat map")

    def outline(j):
        """A thick line stored as its filled outline."""
        n = r.choice([20, 60, 150])
        x, y = X(n), to_y(np.clip(c.curve(n), .05, .95))
        ax.set_xlim(x0, x1), ax.set_ylim(to_y(0), to_y(1))
        ax.figure.canvas.draw()
        p, w = ax.transData.transform(np.column_stack([x, y])), r.choice([.6, 1, 2, 4])
        d = np.gradient(p, axis=0)
        nrm = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-9)[:, None]
        ring = np.vstack([p + nrm * w / 2, (p - nrm * w / 2)[::-1]])
        ax.add_patch(Polygon(ax.transData.inverted().transform(ring), closed=True, fc=colours[j], ec="none", label=names[j]))
        add(names[j], "outline", x, y, colours[j])

    def stem(j):
        """A mark on an upright stroke that starts at one level: no error bar."""
        n = r.choice([5, 8, 12])
        x, y, foot = X(n + 2)[1:-1], to_y(c.np.uniform(.2, .95, n)), float(to_y(0 if r.random() < .6 else .1))
        ax.vlines(x, foot, y, color=colours[j], lw=1)
        ax.scatter(x, y, color=colours[j], marker="o", s=20, label=names[j], zorder=3)
        add(names[j], "marker", x, y, colours[j])

    def xerr(j):
        """Error bars that lie, with and without caps, and points with a line to a name."""
        n = r.choice([4, 6, 9])
        x, y = np.sort(c.np.uniform(x0 + .15 * (x1 - x0), x1 - .15 * (x1 - x0), n)), to_y(np.linspace(.1 + .05 * j, .85 + .05 * j, n))
        ax.errorbar(x, y, xerr=c.np.uniform(.02, .12, n) * (x1 - x0), fmt=r.choice(["o", "s"]), color=colours[j], capsize=r.choice([0, 3, 14]), label=names[j])
        add(names[j], "marker", x, y, colours[j])

    def leader():
        """A short stroke in the colour of a line that leads to its name."""
        lines(0)
        s = series[-1]
        m = len(s["x"]) // 2
        px, py = s["x"][m], s["y"][m]
        if log[0] != "log":
            ax.plot([px, px + .08 * (x1 - x0)], [py, py], color=colours[0], lw=1)
            ax.text(px + .09 * (x1 - x0), py, names[7], color=colours[0], va="center")
            add(None, "leader", [px, px + .08 * (x1 - x0)], [py, py], colours[0])

    if kind == "lines":
        for j in range(k):
            lines(j, marker=r.random() < .35)
    elif kind == "stem":
        stem(0)
    elif kind == "xerr" and log[0] != "log":
        for j in range(min(k, 2)):
            xerr(j)
    elif kind == "xerr":
        scatter(0)
    elif kind == "leader":
        leader()
    elif kind == "heat line":
        nx, ny = r.randint(4, 12), r.randint(3, 8)
        x0, x1, y0, y1 = 0, nx, 0, ny
        two = r.random() < .3
        for i in range(nx):
            for q in range(ny):
                ax.add_patch(matplotlib.patches.Rectangle((i, q), 1, 1, fc=plt.get_cmap("viridis")(r.choice([.2, .7]) if two else r.random()), ec=r.choice(["none", "white"])))
        ax.set_xlim(0, nx), ax.set_ylim(0, ny)
        lx, ly = np.arange(nx) + .5, c.np.uniform(.5, ny - .5, nx)
        ax.plot(lx, ly, color="red", marker="o", label=names[0])
        add(None, "heat map"), add(names[0], "line", lx, ly, "red"), add(names[0], "marker", lx, ly, "red")
    elif kind == "scatter":
        for j in range(k):
            scatter(j)
    elif kind == "mixed":
        for j in range(k):
            r.choice([lines, scatter, errorbar, band, lambda j: lines(j, True)])(j)
    elif kind in ("errorbar", "band", "step", "outline"):
        for j in range(k):
            {"errorbar": errorbar, "band": band, "step": step, "outline": outline}[kind](j)
    elif kind == "hist":
        hist()
    elif kind == "heat":
        heat()
    else:
        bars(kind)
    if kind not in ("simple", "grouped", "stacked", "horizontal", "hist", "heat", "heat line"):
        if limits:
            ax.set_xlim(x0, x1), ax.set_ylim(y0, y1)
        elif r.random() < .15:                      # curves leave the plot area
            ax.set_ylim(to_y(.1), to_y(.8))
    # what is drawn in a plot and is no data
    if kind not in ("heat",):
        if r.random() < .15:
            v = float(to_y(r.random())) if kind not in ("simple", "grouped", "stacked", "horizontal", "hist") else float(np.mean(ax.get_ylim()))
            ax.axhline(v, color=r.choice(["k", "grey", "red"]), ls=r.choice(["--", ":", "-"]), lw=.8)
            add(None, "level", None, [v])
        if r.random() < .12 and kind not in ("simple", "grouped", "stacked", "horizontal"):
            v = float(X(11)[r.randint(1, 9)]) if kind != "hist" else float(np.mean(ax.get_xlim()))
            ax.axvline(v, color=r.choice(["k", "grey"]), ls=r.choice(["--", ":"]), lw=.8)
            add(None, "upright", [v])
        if r.random() < .25:
            ax.annotate(r.choice(["peak", "observed", "o", "onset of flow", "p < 0.01", "best run"]), xy=(r.uniform(.2, .8), r.uniform(.2, .8)), xycoords="axes fraction",
                        xytext=(r.uniform(.1, .8), r.uniform(.1, .9)), textcoords="axes fraction",
                        arrowprops=r.choice([None, {"arrowstyle": "->"}, {"arrowstyle": "-|>", "color": colours[0]}, {"arrowstyle": "->", "connectionstyle": "arc3,rad=.3"},
                                             {"facecolor": "black", "width": 1, "headwidth": 5}]))
        if r.random() < .15:
            ax.text(r.uniform(.1, .7), r.uniform(.1, .9), r.choice(["n = 24", "(a)", "R2 = 0.94", "0.5", "down", "No. 3"]), transform=ax.transAxes)
    if kind not in ("simple", "grouped", "stacked", "horizontal") and r.random() < .08:
        ax.invert_xaxis()
    # minor tick marks, and numbers that do not stand on their marks
    if r.random() < .25 and log == ("", ""):
        ax.minorticks_on()
        if r.random() < .3:
            ax.tick_params(which="major", length=0)
            ax.grid(True, which="major")
    if r.random() < .15 and kind not in ("simple", "grouped", "stacked", "horizontal", "tail"):
        plt.setp(ax.get_xticklabels(), rotation=r.choice([30, 45, 60, 90]), ha=r.choice(["right", "center", "left"]), rotation_mode=r.choice(["anchor", "default"]))
    if r.random() < .08 and kind != "horizontal":
        ax.invert_yaxis()
    if with_legend and kind != "heat":
        where = r.choice(["best", "upper right", "lower left", "out right", "above"]) if lone else r.choice(["best", "upper left"])
        how = {"ncol": r.choice([1, 1, 2]), "fontsize": plt.rcParams["font.size"] * r.choice([.7, .9, 1])}
        if where == "out right":
            ax.legend(loc="upper left", bbox_to_anchor=(1.02, 1), **how)
        elif where == "above":
            ax.legend(loc="lower center", bbox_to_anchor=(.5, 1.08), **{**how, "ncol": 3})
        else:
            ax.legend(loc=where, **how)
    elif with_legend:
        pass
    if r.random() < .8:
        ax.set_xlabel(r.choice(WORDS) + r.choice(UNITS))
    if r.random() < .8:
        ax.set_ylabel(r.choice(WORDS) + r.choice(UNITS))
    if r.random() < .4:
        ax.set_title(r.choice(["Rivers", "(a) Flow", "Panel 2", "Run 3 of 5", "b", "Effect of depth"]))
    note = {"kind": kind, "series": series, **extra}
    c.panels.append((ax, note))
    return ax, note


KINDS = ["lines"] * 5 + ["scatter"] * 3 + ["mixed"] * 3 + ["errorbar"] * 2 + ["band", "band", "step", "outline", "hist", "hist", "simple", "simple", "grouped", "grouped",
                                                                                "stacked", "horizontal", "heat", "stem", "xerr", "leader", "heat line"]


def draw(c):
    r = c.r
    style(c)
    layout = r.choice(["one"] * 5 + ["grid"] * 4 + ["shared", "shared", "inset", "twin", "broken", "tail", "subfigures", "subfigures"])
    logs = lambda: (r.choice(["", "", "", "log"]), r.choice(["", "", "", "log"]))
    size = lambda w, h: (r.uniform(.8, 1.4) * w, r.uniform(.8, 1.4) * h)
    curves = ("lines", "scatter", "mixed", "errorbar", "band", "step", "outline")
    tight = {"layout": "constrained"} if r.random() < .8 else {}
    if layout == "one":
        fig, ax = plt.subplots(figsize=size(4.2, 3), **tight)
        kind = r.choice(KINDS)
        draw_panel(c, ax, kind, logs() if kind in curves else ("", ""))
    elif layout == "grid":
        rows, cols = r.choice([(1, 2), (1, 3), (2, 1), (2, 2), (2, 3), (3, 2)])
        fig, axes = plt.subplots(rows, cols, figsize=size(2.6 * cols, 2.1 * rows), **tight)
        for ax in np.ravel(axes):
            kind = r.choice(KINDS)
            draw_panel(c, ax, kind, logs() if kind in curves else ("", ""), lone=False)
    elif layout == "subfigures":          # each half has its own ground; numbers of one half at its right edge
        fig = plt.figure(figsize=size(6.4, 2.8), layout="constrained")
        for sub in fig.subfigures(1, 2):
            ax = sub.subplots()
            draw_panel(c, ax, r.choice([k for k in KINDS if k in curves]), lone=False)
            how = r.choice(["left", "right", "twin"])
            if how == "right":
                ax.yaxis.tick_right(), ax.yaxis.set_label_position("right")
                ax.set_ylabel("")
            elif how == "twin":
                right = ax.twinx()
                x, y = np.linspace(*sorted(ax.get_xlim()), 12)[1:-1], c.curve(10) * c.scale()[0]
                right.plot(x, y, color="crimson", marker="o")
                if r.random() < .3:              # numbers with a unit, or a title without numbers
                    right.yaxis.set_major_formatter(lambda v, _: f"{v:g} ms")
                elif r.random() < .2:
                    right.set_yticklabels([])
                    right.set_ylabel("Memory use")
                c.panels.append((right, {"kind": "lines", "right": True, "series": [{"name": None, "mark": m, "x": x.tolist(), "y": y.tolist(), "colour": "#dc143c", "dash": "-"} for m in ("line", "marker")]}))
    elif layout == "shared":              # tick labels only at the edge of the grid
        rows, cols = r.choice([(1, 2), (1, 3), (2, 2), (2, 1), (3, 2)])
        fig, axes = plt.subplots(rows, cols, figsize=size(2.4 * cols, 1.9 * rows), sharex=True, sharey=True, **tight)
        (sx, ox), (sy, oy) = c.scale(), c.scale()
        lim = ((ox, ox + sx), (oy, oy + sy))
        for ax in np.ravel(axes):
            draw_panel(c, ax, r.choice([k for k in KINDS if k in curves]), limits=lim, lone=False)
        for ax, _ in c.panels:
            ax.label_outer()
    elif layout == "inset":
        fig, ax = plt.subplots(figsize=size(4.5, 3.4), **tight)
        draw_panel(c, ax, r.choice(curves), logs())
        small = ax.inset_axes([r.choice([.12, .55]), r.choice([.15, .6]), .33, .3])
        small.tick_params(labelsize=5)
        draw_panel(c, small, r.choice(["lines", "scatter", "errorbar"]), lone=False)
    elif layout == "twin":
        fig, ax = plt.subplots(figsize=size(4.2, 3), **tight)
        draw_panel(c, ax, r.choice(["lines", "errorbar", "simple"]))
        right = ax.twinx()
        x, y = np.linspace(*ax.get_xlim(), 12)[1:-1], c.curve(10) * c.scale()[0]
        right.plot(x, y, color="crimson", marker=r.choice(["o", None]), label="right hand")
        c.panels.append((right, {"kind": "lines", "right": True, "series": [{"name": None, "mark": m, "x": x.tolist(), "y": y.tolist(), "colour": "#dc143c", "dash": "-"}
                                                                            for m in ("line", "marker")[:2 if right.lines[0].get_marker() == "o" else 1]]}))
    elif layout == "broken":              # two plot areas with a gap and small slanted strokes at the break
        fig, (a, b) = plt.subplots(2, 1, figsize=size(4, 3.4), sharex=True)
        fig.subplots_adjust(hspace=.06)
        n = r.choice([6, 12, 40])
        x, f, s = np.linspace(0, 10, n), c.curve(n, 0, 1), c.scale()[0]
        y = np.where(np.arange(n) % 5 == 2, f * s + 10 * s, f * s)
        for ax, lim in ((a, (9.9 * s, 11.2 * s)), (b, (-.1 * s, 1.2 * s))):
            col, mk = "#1f77b4", "o"
            ax.plot(x, y, color=col, marker=mk, ls="none")
            ax.set_ylim(*lim)
            c.panels.append((ax, {"kind": "broken", "series": [{"name": None, "mark": "marker", "x": x.tolist(), "y": y.tolist(), "colour": col, "dash": "-"}]}))
        a.spines.bottom.set_visible(False), b.spines.top.set_visible(False)
        a.tick_params(bottom=False, labelbottom=False)
        d = dict(marker=[(-1, -.5), (1, .5)], markersize=8, ls="none", color="k", mec="k", mew=1, clip_on=False)
        a.plot([0, 1], [0, 0], transform=a.transAxes, **d), b.plot([0, 1], [1, 1], transform=b.transAxes, **d)
    else:                                 # the last bar holds everything above a limit: ">8"
        fig, ax = plt.subplots(figsize=size(4, 3), **tight)
        n, w = r.randint(6, 12), r.choice([1, 2, 4])
        v = c.np.uniform(.05, 1, n) * c.scale()[0]
        ax.bar(np.arange(n) * w + w / 2, v, w * .95, color="#1f77b4")
        ax.bar([n * w + w], [v.mean()], w * .95, color="#1f77b4")
        ax.set_xticks([*np.arange(0, n + 1, 2) * w, n * w + w], [*(str(q) for q in np.arange(0, n + 1, 2) * w), f">{n * w}"])
        c.panels.append((ax, {"kind": "tail", "series": [{"name": None, "mark": "bar", "x": [*(np.arange(n) * w + w / 2), None], "y": [*v, v.mean()], "base": [0] * (n + 1),
                                                          "colour": "#1f77b4", "dash": "-", "unsure": [n], "cats": [*[None] * n, f">{n * w}"]}]}))
    return fig


def main(folder, first, count, form="pdf"):
    out = pathlib.Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for seed in range(first, first + count):
        c = Chart(seed)
        fig = draw(c)
        fig.canvas.draw()
        W, H = fig.get_size_inches() * 72
        how = {"pdf": "pdf", "png": "png"}.get(form) or c.r.choice(["pdf"] * 6 + ["shapes", "png", "png"])
        how = "shapes" if how == "pdf" and c.r.random() < .06 else how
        dpi = c.r.choice([150, 200, 300])
        name = out / f"m{seed}"
        if how == "shapes":
            fig.savefig(f"{name}.svg")
        else:
            fig.savefig(f"{name}.{how}", dpi=dpi)
        # the layout is only final once the figure has been saved
        truth = {"seed": seed, "by": "matplotlib", "form": how, "size": [W, H], "panels": []}
        for ax, note in c.panels:
            b = ax.get_window_extent().transformed(fig.dpi_scale_trans.inverted())
            truth["panels"].append({"bbox": [b.x0 * 72, H - b.y1 * 72, b.x1 * 72, H - b.y0 * 72], "xlim": list(map(float, ax.get_xlim())), "ylim": list(map(float, ax.get_ylim())),
                                    "xlog": ax.get_xscale() == "log", "ylog": ax.get_yscale() == "log",
                                    "xlabel": ax.get_xlabel(), "ylabel": ax.get_ylabel(), **note})
        plt.close(fig)
        pathlib.Path(f"{name}.json").write_text(json.dumps(truth, default=float))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), *sys.argv[4:5])
