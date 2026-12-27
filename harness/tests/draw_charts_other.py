"""Charts from known random data drawn with pgfplots, gnuplot and R, for random_charts.py. Each needs its own program and is left out without it.

draw(program, folder, seeds) writes <letter><seed>.pdf and the truth <letter><seed>.json in the form draw_charts.py describes. What a plot area's place on
the page is not known for pgfplots (bbox null): then the comparison goes by the axis limits alone."""
import json
import math
import pathlib
import random
import shutil
import subprocess

PROGRAMS = {"pgfplots": ("p", "pdflatex"), "gnuplot": ("g", "gnuplot"), "R": ("r", "Rscript")}
NAMES = ["Trout", "Pike", "Perch", "Alpha run", "Model B", "baseline", "Control", "Treated", "Species A", "Observed", "Theory", "Null model"]
COLOURS = {"blue": "#0000ff", "red": "#ff0000", "black": "#000000", "teal": "#008080", "orange": "#ff8000", "violet": "#800080", "brown": "#a05000"}


def available():
    return [p for p, (_, exe) in PROGRAMS.items() if shutil.which(exe)]


def curve(r, n):
    k, a, b = r.choice(["line", "decay", "sine", "walk", "logistic", "spike", "flat"]), r.uniform(.2, .8), r.uniform(4, 60)
    y, w = [], 0.0
    for i in range(n):
        t = i / max(1, n - 1)
        w += r.gauss(0, 1)
        y.append({"line": t, "decay": math.exp(-t * b / 3), "sine": math.sin(t * b / 2), "walk": w, "logistic": 1 / (1 + math.exp(-(t - a) * b)),
                  "spike": math.exp(-((t - a) * b / 2) ** 2), "flat": 0.0}[k])
    lo, hi = min(y), max(y)
    return [.05 + .9 * (v - lo) / (hi - lo) for v in y] if hi > lo else [r.choice([0.0, .4])] * n


def panel(r, kinds, logs=True):
    """The data and the axes of one plot area, before any program draws it."""
    p = {"kind": r.choice(kinds), "xlog": False, "ylog": False, "series": []}
    size, off = r.choice([1, 1, 10, 100, 1000, .1, .01]), r.choice([0, 0, 1, -1])
    x0, y0 = off * size, r.choice([0, 0, 1, -.5]) * (ys := r.choice([1, 1, 10, 100, .1]))
    x1, y1 = x0 + size * r.uniform(.6, 1.4), y0 + ys * r.uniform(.6, 1.4)
    if logs and p["kind"] != "bars" and r.random() < .25:
        p["xlog"], x0 = True, 10.0 ** r.randint(-4, 3)
        x1 = x0 * 10 ** r.randint(2, 5)
    if logs and p["kind"] != "bars" and r.random() < .25:
        p["ylog"], y0 = True, 10.0 ** r.randint(-4, 3)
        y1 = y0 * 10 ** r.randint(2, 5)
    at = lambda f, a, b, log: a * (b / a) ** f if log else a + (b - a) * f
    names, colours = r.sample(NAMES, 5), r.sample(sorted(COLOURS), 5)
    p["legend"] = r.random() < .7
    if p["kind"] == "bars":
        n = r.randint(3, 7)
        y0 = 0.0
        p["n"] = n
        x0, x1 = .25, n + .75
        for j in range(1):
            y = [r.uniform(.05, .95) * y1 for _ in range(n)] if y1 > 0 else [r.uniform(.05, .95) * ys for _ in range(n)]
            y1 = max(y) / .9
            p["series"].append({"name": names[j], "mark": "bar", "x": [i + 1 for i in range(n)], "y": y, "base": [0] * n, "colour": COLOURS[colours[j]], "ink": colours[j], "dash": "-"})
    else:
        for j in range(r.randint(1, 4)):
            n = r.choice([4, 7, 12, 30, 90])
            f = sorted(r.random() for _ in range(n)) if r.random() < .3 else [i / (n - 1) for i in range(n)]
            c = [r.random() for _ in range(n)] if p["kind"] == "points" else curve(r, n)
            s = {"name": names[j], "x": [at(q, x0, x1, p["xlog"]) for q in f], "y": [at(q, y0, y1, p["ylog"]) for q in c], "colour": COLOURS[colours[j]], "ink": colours[j],
                 "dash": r.choice(["-", "-", "--", ":"]), "width": r.choice([.4, .8, 1.5, 2.5])}
            if p["kind"] == "errors":
                s["lo"] = [at(max(0, q - r.uniform(.01, .08)), y0, y1, p["ylog"]) for q in c]
                s["hi"] = [at(min(1, q + r.uniform(.01, .08)), y0, y1, p["ylog"]) for q in c]
            s["mark"] = {"points": "marker", "errors": "marker"}.get(p["kind"], "line")
            s["both"] = p["kind"] == "lines" and n <= 30 and r.random() < .4
            s["symbol"] = r.randint(0, 5)
            p["series"].append(s)
    p["xlim"], p["ylim"], p["xlabel"], p["ylabel"] = [x0, x1], [y0, y1], r.choice(["Depth (m)", "Time (ms)", "Flow", ""]), r.choice(["Rate", "Loss", "Yield (%)", ""])
    return p


def truth(seed, by, size, panels):
    """The truth file: a line with marks is two series, and a pgfplots plot area has no known place."""
    for p in panels:
        both = [dict(s, mark="marker") for s in p["series"] if s.get("both")]
        p["series"] += both
        for s in p["series"]:
            if not p["legend"]:
                s["name"] = None
        p["legend"] = bool(p["legend"])
    return {"seed": seed, "by": by, "form": "pdf", "size": size, "panels": panels}


def pgf(folder, seeds):
    from pymupdf import open as pdf
    docs, body = [], []
    for seed in seeds:
        r = random.Random(f"pgf{seed}")
        p = panel(r, ["lines", "lines", "points", "errors", "bars"])
        w, h = r.randint(120, 260), r.randint(90, 180)
        o = [f"scale only axis,width={w}pt,height={h}pt", f"xmin={p['xlim'][0]:.10g},xmax={p['xlim'][1]:.10g},ymin={p['ylim'][0]:.10g},ymax={p['ylim'][1]:.10g}",
             f"xlabel={{{p['xlabel'].replace('%', chr(92) + '%')}}},ylabel={{{p['ylabel'].replace('%', chr(92) + '%')}}}", f"legend pos={r.choice(['north west', 'north east', 'south east', 'outer north east'])}"]
        o += [q for q, yes in (("xmode=log", p["xlog"]), ("ymode=log", p["ylog"]), ("axis lines=left", r.random() < .3), ("grid=major", r.random() < .3),
                               ("scaled ticks=false,tick label style={/pgf/number format/fixed,/pgf/number format/precision=6}", r.random() < .5)) if yes]
        plots = []
        for s in p["series"]:
            pts = " ".join(f"({x:.10g},{y:.10g})" + (f" +- (0,{b - y:.10g}) -= (0,{y - a:.10g})" if "lo" in s else "") for x, y, a, b in zip(s["x"], s["y"], s.get("lo", s["y"]), s.get("hi", s["y"])))
            mark = ["*", "square*", "triangle*", "o", "x", "diamond*"][s.get("symbol", 0)]
            dash = {"-": "solid", "--": "dashed", ":": "dotted"}[s["dash"]]
            if s["mark"] == "bar":
                how = f"ybar,bar width={r.uniform(.4, .8):.2f},fill={s['ink']}"
            else:
                how = f"{s['ink']},{dash},line width={s['width']}pt," + (f"mark={mark},mark options={{solid}}" if s["both"] or s["mark"] == "marker" else "no marks") \
                    + (",only marks" if s["mark"] == "marker" else "") + (",error bars/.cd,y dir=both,y explicit" if "lo" in s else "")
            plots.append(f"\\addplot[{how}] coordinates {{{pts}}};" + (f"\\addlegendentry{{{s['name']}}}" if p["legend"] else ""))
        body.append("\\begin{tikzpicture}\\begin{axis}[" + ",".join(o) + "]\n" + "\n".join(plots) + "\n\\end{axis}\\end{tikzpicture}")
        docs.append((seed, truth(seed, "pgfplots", [w, h], [dict(p, bbox=None, size=[w, h])])))
    tex = "\\documentclass[tikz,border=3pt]{standalone}\\usepackage{pgfplots}\\pgfplotsset{compat=1.18}\\begin{document}\n" + "\n".join(body) + "\n\\end{document}\n"
    (folder / "pgf.tex").write_text(tex)
    run = subprocess.run(["pdflatex", "-interaction=batchmode", "pgf.tex"], cwd=folder, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    doc = pdf(folder / "pgf.pdf")
    if len(doc) != len(docs):
        raise SystemExit(f"pgfplots made {len(doc)} of {len(docs)} charts: {run.stdout[-300:]}")
    for k, (seed, t) in enumerate(docs):
        one = pdf()
        one.insert_pdf(doc, from_page=k, to_page=k)
        one.save(folder / f"p{seed}.pdf")
        (folder / f"p{seed}.json").write_text(json.dumps(t))


def _grid(r):
    return r.choice([(1, 1), (1, 1), (1, 2), (2, 2), (1, 3), (2, 1)])


def gnuplot(folder, seeds):
    for seed in seeds:
        r = random.Random(f"gnu{seed}")
        rows, cols = _grid(r)
        W, H = cols * r.randint(190, 300), rows * r.randint(150, 230)
        out = [f"set term pdfcairo size {W / 72:.6f}in,{H / 72:.6f}in font 'DejaVu Sans,{r.choice([8, 10, 12])}' fontscale 0.5", f"set output 'g{seed}.pdf'", "set multiplot"]
        panels = []
        for i in range(rows * cols):
            p = panel(r, ["lines", "lines", "points", "errors"] if rows * cols > 1 else ["lines", "points", "errors", "bars"])
            ix, iy = i % cols, i // cols
            a, b = (ix + .2) / cols, (ix + .94) / cols
            t, u = 1 - (iy + .1) / rows, 1 - (iy + .78) / rows                # top and bottom edge, measured from below
            p["bbox"] = [a * W, (1 - t) * H, b * W, (1 - u) * H]
            out += ["reset", f"set lmargin at screen {a:.6f}; set rmargin at screen {b:.6f}; set tmargin at screen {t:.6f}; set bmargin at screen {u:.6f}",
                    f"set xrange [{p['xlim'][0]:.10g}:{p['xlim'][1]:.10g}]; set yrange [{p['ylim'][0]:.10g}:{p['ylim'][1]:.10g}]", f"set xlabel '{p['xlabel']}'; set ylabel '{p['ylabel']}'",
                    "set logscale x; set format x '10^{%L}'" if p["xlog"] else "", "set logscale y; set format y '10^{%L}'" if p["ylog"] else "",
                    r.choice(["", "", "set grid"]), r.choice(["", "set key bottom", "set key left"]) if p["legend"] else "unset key"]
            plots = []
            for j, s in enumerate(p["series"]):
                rows_ = "\n".join(" ".join(f"{v:.12g}" for v in q) for q in zip(s["x"], s["y"], s.get("lo", s["y"]), s.get("hi", s["y"])))
                out.append(f"$d{i}_{j} << EOD\n{rows_}\nEOD")
                pt = [7, 5, 9, 6, 2, 1][s.get("symbol", 0)]
                look = f"lc rgb '{s['colour']}'"
                how = "with boxes fs solid" if s["mark"] == "bar" else f"with {'linespoints' if s.get('both') else 'lines'} lw {s.get('width', 1) * 2} dt {dict(zip(('-', '--', ':'), (1, 2, 3)))[s['dash']]} pt {pt}" if s["mark"] == "line" else f"with {'yerrorbars' if 'lo' in s else 'points'} pt {pt}"
                plots.append(f"$d{i}_{j} using 1:2{':3:4' if 'lo' in s else ''} {how} {look} title '{s['name']}'")
            if any(s["mark"] == "bar" for s in p["series"]):
                out.append("set boxwidth 0.7")
            out.append("plot " + ", ".join(plots))
            panels.append(p)
        (folder / f"g{seed}.gp").write_text("\n".join([*out, "unset multiplot", "set output"]) + "\n")
        subprocess.run(["gnuplot", f"g{seed}.gp"], cwd=folder, capture_output=True, stdin=subprocess.DEVNULL, check=True)
        (folder / f"g{seed}.json").write_text(json.dumps(truth(seed, "gnuplot", [W, H], panels)))


def rplot(folder, seeds):
    out = []
    for seed in seeds:
        r = random.Random(f"R{seed}")
        rows, cols = _grid(r)
        w, h, mai, cex = r.uniform(2.6, 4), r.uniform(2.2, 3.2), [.7, .7, .3, .15], r.choice([.7, .9, 1])
        out += [f"pdf('r{seed}.pdf', width={w * cols:.6f}, height={h * rows:.6f}); par(mfrow=c({rows},{cols}), mai=c({','.join(map(str, mai))}), cex={cex}, las={r.choice([0, 1])})"]
        panels = []
        vec = lambda v: "c(" + ",".join(f"{q:.12g}" for q in v) + ")"
        for i in range(rows * cols):
            p = panel(r, ["lines", "points", "errors", "bars"])
            x, y = (i % cols) * w * 72, (i // cols) * h * 72
            p["bbox"] = [x + mai[1] * 72, y + mai[2] * 72, x + (w - mai[3]) * 72, y + (h - mai[0]) * 72]
            s0 = p["series"][0]
            if p["kind"] == "bars":                        # barplot() puts its bars at 0.7, 1.9, 3.1 ...
                s0["x"] = [.7 + 1.2 * k for k in range(p["n"])]
                cats = ["Elbe", "Rhine", "Oder", "Main", "Weser", "Ems", "Inn"][:p["n"]]
                s0["cats"], s0["x"] = cats, None
                p["xlim"], p["xlabel"] = [0, 1.2 * p["n"] + .2], ""
                out.append(f"barplot({vec(s0['y'])}, names.arg=c({','.join(repr(c) for c in cats)}), col='{s0['colour']}', ylim={vec(p['ylim'])}, ylab='{p['ylabel']}', yaxs='i')")
            else:
                logs = ("x" if p["xlog"] else "") + ("y" if p["ylog"] else "")
                out.append(f"plot(1, 1, type='n', xlim={vec(p['xlim'])}, ylim={vec(p['ylim'])}, log='{logs}', xlab='{p['xlabel']}', ylab='{p['ylabel']}', xaxs='i', yaxs='i')")
                for s in p["series"]:
                    pch = [16, 15, 17, 1, 4, 3][s["symbol"]]
                    lty = {"-": 1, "--": 2, ":": 3}[s["dash"]]
                    if s["mark"] == "line":
                        out.append(f"lines({vec(s['x'])}, {vec(s['y'])}, col='{s['colour']}', lty={lty}, lwd={s['width']}" + (f", type='o', pch={pch})" if s["both"] else ")"))
                    else:
                        out.append(f"points({vec(s['x'])}, {vec(s['y'])}, col='{s['colour']}', pch={pch})")
                    if "lo" in s:
                        out.append(f"suppressWarnings(arrows({vec(s['x'])}, {vec(s['lo'])}, {vec(s['x'])}, {vec(s['hi'])}, angle=90, code=3, length=.03, col='{s['colour']}'))")
                if p["legend"]:
                    S = p["series"]
                    out.append(f"legend('{r.choice(['topleft', 'topright', 'bottomright'])}', c({','.join(repr(s['name']) for s in S)}), col=c({','.join(repr(s['colour']) for s in S)}), "
                               + (f"lty=c({','.join(str({'-': 1, '--': 2, ':': 3}[s['dash']]) if s['mark'] == 'line' else 'NA' for s in S)}), " if any(s["mark"] == "line" for s in S) else "") +
                               f"pch=c({','.join(str([16, 15, 17, 1, 4, 3][s['symbol']]) if s['both'] or s['mark'] != 'line' else 'NA' for s in S)}), bty='{r.choice('on')}', cex=.8)")
            if p["kind"] == "bars":
                p["legend"] = False
            panels.append(p)
        out.append("invisible(dev.off())")
        (folder / f"r{seed}.json").write_text(json.dumps(truth(seed, "R", [w * cols * 72, h * rows * 72], panels)))
    (folder / "charts.R").write_text("\n".join(out) + "\n")
    subprocess.run(["Rscript", "--vanilla", "charts.R"], cwd=folder, capture_output=True, stdin=subprocess.DEVNULL, check=True)


def draw(program, folder, seeds):
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    {"pgfplots": pgf, "gnuplot": gnuplot, "R": rplot}[program](folder, list(seeds))
