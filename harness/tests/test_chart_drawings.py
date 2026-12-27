"""What the values of a drawn chart must get right: small charts drawn here with PyMuPDF, read through chart_points.py and chart_values.py, and compared as the
rows of the published CSV. test_source_checks.py runs them. random_charts.py does the same with hundreds of random charts of four plotting programs."""
import json
import math
import re
import pathlib
import sys

import pymupdf

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import chart_points  # noqa: E402
import chart_values  # noqa: E402

RED, BLUE, GREEN, BLACK, GREY = (1, 0, 0), (0, 0, 1), (0, 0.6, 0), (0, 0, 0), (0.6, 0.6, 0.6)


class Plot:
    """One plot area with its scales, drawn as a plotting program would: axis lines, tick marks, numbers."""

    def __init__(self, page, box, xs, ys, xlog=False, ylog=False, xnums=None, ynums=None, xlim=None, ylim=None, frame=True):
        self.page, self.box, self.xlog, self.ylog = page, box, xlog, ylog
        self.xlim, self.ylim = xlim or (xs[0], xs[-1]), ylim or (ys[0], ys[-1])
        x0, y0, x1, y1 = box
        if frame:
            page.draw_line((x0, y0), (x0, y1), color=BLACK, width=0.8)
            page.draw_line((x0, y1), (x1, y1), color=BLACK, width=0.8)
        for v, text in zip(xs, xnums or [f"{v:g}" for v in xs]):
            page.draw_line((self.X(v), y1), (self.X(v), y1 + 4), color=BLACK, width=0.8)
            self.text(text, self.X(v), y1 + 14, "middle")
        for v, text in zip(ys, ynums or [f"{v:g}" for v in ys]):
            page.draw_line((x0 - 4, self.Y(v)), (x0, self.Y(v)), color=BLACK, width=0.8)
            self.text(text, x0 - 7, self.Y(v) + 3, "end")

    def text(self, text, x, y, at="start", size=9):
        if text:
            w = pymupdf.get_text_length(text, fontsize=size)
            self.page.insert_text((x - {"start": 0, "middle": w / 2, "end": w}[at], y), text, fontsize=size)

    def X(self, v):
        f = math.log10 if self.xlog else float
        return self.box[0] + (f(v) - f(self.xlim[0])) / (f(self.xlim[1]) - f(self.xlim[0])) * (self.box[2] - self.box[0])

    def Y(self, v):
        f = math.log10 if self.ylog else float
        return self.box[3] - (f(v) - f(self.ylim[0])) / (f(self.ylim[1]) - f(self.ylim[0])) * (self.box[3] - self.box[1])

    def at(self, pts):
        return [(self.X(x), self.Y(y)) for x, y in pts]

    def line(self, pts, colour=RED, dashes=None, width=1):
        self.page.draw_polyline(self.at(pts), color=colour, width=width, dashes=dashes)

    def dots(self, pts, colour=RED, r=3):
        for p in self.at(pts):
            self.page.draw_circle(p, r, color=None, fill=colour)

    def bar(self, x, y, width, colour=BLUE, base=0):
        x0, x1 = self.X(x - width / 2), self.X(x + width / 2)
        self.page.draw_rect((x0, min(self.Y(y), self.Y(base)), x1, max(self.Y(y), self.Y(base))), color=None, fill=colour)


def read(td, draw, size=(460, 300)):
    """(CSV rows, the figure's JSON) of the page that draw(page) makes."""
    n = len(list(td.glob("chart*.pdf")))
    doc = pymupdf.open()
    draw(doc.new_page(width=size[0], height=size[1]))
    path = td / f"chart{n}.pdf"
    doc.save(path)
    (td / "work/charts").mkdir(parents=True, exist_ok=True)
    found = chart_points.analyse(str(path))
    (td / f"work/charts/chart{n}.json").write_text(json.dumps({**found, "file": f"work/chart{n}.pdf"}, default=list))
    fig = chart_values.build(td, {"figures": [{"id": "fig1", "number": "1", "sources": [f"chart{n}.pdf"]}]}).get("fig1")
    return (list(chart_values.rows(fig)) if fig else []), fig or {}


def sure(rows):
    """The rows a reader would trust."""
    return [r for r in rows if not r["note"]]


def close(a, b, by=0.01):
    return a is not None and b is not None and abs(a - b) <= by * max(1, abs(b))


BOX = (60, 30, 400, 240)
UP = [(0, 10), (2, 30), (4, 25), (6, 60), (8, 80)]
MIDDLE = UP[1:4]


def test_error_bars_are_strokes_of_their_own(td):
    """A steep stretch of a line, a tick mark on the axis and the bar of another series are no error bars; a stroke of its own through a point is one."""
    def steep(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line([(0, 10), (2, 10), (2, 70), (4, 70), (4, 20), (8, 20)])
        p.line([(0, 0), (2, 0), (4, 0), (6, 0), (8, 0)], colour=BLACK)          # on the axis, where the tick marks start
    rows, _ = read(td, steep)
    assert len([r for r in rows if r["mark"] == "line"]) == 11 and not any(r["y_low"] or r["y_high"] for r in rows), rows

    def bars(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP[:-1]), p.dots(UP[:-1])
        for x, y in UP[:-1]:
            page.draw_line((p.X(x), p.Y(y - 5)), (p.X(x), p.Y(y + 8)), color=RED, width=1)
        p.dots([(1, 50), (3, 50), (5, 50)], BLUE)
    rows, _ = read(td, bars)
    red = [r for r in rows if r["colour"] == "#ff0000"]
    assert len(red) == 8 and all(close(r["y_low"], r["y"] - 5) and close(r["y_high"], r["y"] + 8) for r in red), red
    assert not any(r["y_low"] for r in rows if r["colour"] == "#0000ff"), rows


def test_a_stroke_between_two_marks(td):
    """Two marks joined by an upright stroke are "before" and "after": the stroke is no error bar."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, a, b in ((1, 20, 40), (3, 30, 70), (5, 25, 45)):
            page.draw_line((p.X(x), p.Y(a)), (p.X(x), p.Y(b)), color=RED, width=0.8)
            p.dots([(x, a)]), p.dots([(x, b)], BLUE)
    rows, fig = read(td, draw)
    assert len(rows) == 6 and not any(r["y_low"] for r in rows) and "3 strokes between two marks" in json.dumps(fig["drawn_but_not_measured"]), (rows, fig["drawn_but_not_measured"])


def test_every_plot_has_its_own_numbers(td):
    """The x axis of a plot is printed under it: the row of numbers of the plot beside it is another scale."""
    def draw(page):
        a = Plot(page, (60, 30, 200, 240), [0, 1], [0, 20, 40], xlim=(0, 1.3))
        b = Plot(page, (250, 30, 420, 238), [-2, 0, 2], [0, 20, 40])                      # its numbers stand a little higher
        a.line([(0.2, 5), (0.5, 35), (0.7, 5)]), b.line([(-1, 5), (0, 30), (1, 5)], BLUE)
    rows, _ = read(td, draw)
    got = {r["colour"]: [round(q["x"], 2) for q in rows if q["colour"] == r["colour"]] for r in rows}
    assert got == {"#ff0000": [0.2, 0.5, 0.7], "#0000ff": [-1, 0, 1]}, got


def test_borrowed_scale(td):
    """A plot without numbers takes those of the plot beside it only when its own tick marks stand at the same heights; the JSON says whose scale it is."""
    def draw(shift):
        def go(page):
            a = Plot(page, (60, 30, 200, 240), [0, 1, 2], [0, 20, 40])
            b = Plot(page, (230, 30, 420, 240), [0, 1, 2], [0, 20, 40], ynums=["", "", ""], ylim=(0, 40 + shift))
            a.dots([(1, 10), (2, 30)]), b.dots([(0.5, 10), (1.5, 20)], BLUE)
        return go
    rows, fig = read(td, draw(0))
    assert [round(r["y"], 1) for r in rows if r["colour"] == "#0000ff"] == [10, 20] and "printed at the plot left of" in json.dumps(fig), fig
    rows, fig = read(td, draw(0.6))
    assert not [r for r in rows if r["colour"] == "#0000ff"] and "tick marks differ" in json.dumps(fig["panels_without_values"]), fig


def test_a_line_stored_as_its_outline(td):
    """The two edges of a thick line stored as a filled shape are no values: at a peak they are not the line. The JSON says that the shape was left out."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        mid = p.at([(x / 10, 40 + 35 * math.exp(-((x - 40) / 3) ** 2)) for x in range(5, 76)])
        ring = []
        for sign in (1, -1):
            side = []
            for (x0, y0), (x1, y1) in zip(mid, mid[1:]):
                n = math.hypot(x1 - x0, y1 - y0)
                side.append((x0 + sign * 1.5 * (y1 - y0) / n, y0 - sign * 1.5 * (x1 - x0) / n))
            ring += side[::sign]
        page.draw_polyline(ring, color=None, fill=RED, closePath=True)
        p.dots([(1, 20), (7, 20)], BLUE)
    rows, fig = read(td, draw)
    assert {r["colour"] for r in rows} == {"#0000ff"} and "stored as its outline" in json.dumps(fig["drawn_but_not_measured"]), fig.get("drawn_but_not_measured")


def _legend(p, x, y, entries, box=True):
    """entries: (name, colour, dashes, mark)"""
    if box:
        p.page.draw_rect((x - 6, y - 10, x + 110, y + 14 * len(entries) - 4), color=GREY, fill=(1, 1, 1), width=0.5)
    for k, (name, colour, dashes, mark) in enumerate(entries):
        if dashes is not None:
            p.page.draw_line((x, y + 14 * k), (x + 22, y + 14 * k), color=colour, width=1, dashes=dashes or None)
        if mark:
            p.page.draw_circle((x + 11, y + 14 * k), 3, color=None, fill=colour)
        p.text(name, x + 28, y + 14 * k + 3)


def test_a_name_needs_the_whole_look(td):
    """A legend names the solid line; the dashed line of the same colour stays without a name, and the CSV shows the dashes and the width."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP), p.line([(x, y / 2) for x, y in UP], dashes="[4 2] 0"), p.line([(x, 70 - y / 2) for x, y in UP], BLUE)
        _legend(p, 80, 50, [("Trout", RED, "", False), ("Pike", BLUE, "", False)])
    rows, _ = read(td, draw)
    got = {(r["series"], r["colour"], r["dash"], r["line_width"]) for r in rows}
    assert got == {("Trout", "#ff0000", "solid", 1), (None, "#ff0000", "dashed [4 2]", 1), ("Pike", "#0000ff", "solid", 1)}, got


def test_a_legend_in_one_row(td):
    """In a row of samples and texts each text stands between two samples: it names the one before it, as the outer ones show."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k, (text, colour) in enumerate((("Best of 1", RED), ("Best of 4", BLUE), ("Best of 16", GREEN))):
            p.line([(x, y / 2 + 12 * k) for x, y in UP], colour)
            page.draw_line((90 + 90 * k, 280), (108 + 90 * k, 280), color=colour, width=1)
            p.text(text, 114 + 90 * k, 283, size=12)
    rows, _ = read(td, draw)
    assert {(r["series"], r["colour"]) for r in rows} == {("Best of 1", "#ff0000"), ("Best of 4", "#0000ff"), ("Best of 16", "#009900")}, rows


def test_names_of_overlapping_texts(td):
    """A label that another text runs over keeps its own words or gives no name, and "3" in the title "Run 3 of 5" is no tick label."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP), p.line([(x, 70 - y / 2) for x, y in UP], BLUE)
        _legend(p, 80, 50, [("Rainbow trout", RED, "", False), ("Pike", BLUE, "", False)])
        p.text("n = 24", 150, 51)
        p.text("Run 3 of 5", 230, 266, "middle")
    rows, _ = read(td, draw)
    assert {(r["series"], r["colour"]) for r in rows} <= {("Rainbow trout", "#ff0000"), (None, "#ff0000"), ("Pike", "#0000ff")}, {r["series"] for r in rows}
    assert [round(r["x"], 2) for r in rows if r["series"] == "Pike"] == [0, 2, 4, 6, 8], rows


def test_marks_that_are_no_bars(td):
    """Squares in the plot are marks at their middle, not bars to their upper edge. Bars stand on the axis, and each has its place on a numeric axis."""
    squares = [(1, 30), (3, 45), (5, 45), (7, 20)]

    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in p.at(squares):
            page.draw_rect((x - 4, y - 4, x + 4, y + 4), color=None, fill=GREEN)
    rows, _ = read(td, draw)
    assert sorted((round(r["x"], 1), round(r["y"], 1), r["mark"]) for r in rows) == [(x, y, "marker (square)") for x, y in squares], rows

    def bars(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in squares:
            p.bar(x, y, 1.2)
    rows, _ = read(td, bars)
    assert sorted((round(r["x"], 1), round(r["y"], 1), r["mark"], round(r["baseline"], 3)) for r in rows) == [(x, y, "bar", 0) for x, y in squares], rows


def test_heat_map_has_no_points(td):
    """The cells of a heat map are no marks and no bars; they are counted as left out."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for i in range(8):
            for j in range(8):
                page.draw_rect((p.X(i), p.Y(10 * j + 10), p.X(i + 1), p.Y(10 * j)), color=None, fill=((i * j % 7) / 7, i / 8, j / 8))
    rows, fig = read(td, draw)
    assert not rows and "64 cells of a heat map" in json.dumps(fig["panels_without_values"]), fig


def test_letters_and_arrows_are_no_points(td):
    """The letter O drawn as a shape is two rings; an open arrowhead is no line, and neither is the shaft that ends in it."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots(UP)
        shape = page.new_shape()
        shape.draw_circle((200, 60), 4), shape.draw_circle((200, 60), 2.6)
        shape.finish(color=None, fill=BLACK, even_odd=True)
        shape.commit()
        page.draw_line((260, 60), (300, 90), color=BLACK, width=0.8)
        page.draw_polyline([(292, 88), (300, 90), (297, 82)], color=BLACK, width=0.8)
    rows, _ = read(td, draw)
    assert len(sure(rows)) == 5 and {r["colour"] for r in rows} == {"#ff0000"}, rows


def test_band_with_steps(td):
    """A filled band gives its lower and upper edge at every point. One whose edges run in steps gives nothing: a step has two heights at one place."""
    lo, hi = [(0, 10), (2, 20), (4, 30), (6, 20)], [(0, 30), (2, 50), (4, 60), (6, 50)]
    steps = lambda pts: [q for (a, y), (b, _) in zip(pts, pts[1:]) for q in ((a, y), (b, y))]

    def draw(up, low):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            page.draw_polyline(p.at(up + low[::-1]), color=None, fill=(0.6, 0.8, 1), closePath=True)
            p.dots(UP)
        return go
    rows, _ = read(td, draw(hi, lo))
    assert [(round(r["x"]), round(r["y_low"]), round(r["y_high"])) for r in rows if r["mark"] == "band"] == [(x, a, b) for (x, a), (_, b) in zip(lo, hi)], rows
    rows, fig = read(td, draw(steps(hi), steps(lo)))
    assert not [r for r in rows if r["mark"] == "band"] and "area with steps" in json.dumps(fig["drawn_but_not_measured"]), fig
    # an area down to the axis: its lower edge is 0 everywhere
    rows, _ = read(td, draw([(0, 0), *hi[1:], (8, 40)], [(0, 0), (8, 0)]))
    assert [round(r["y_low"], 2) for r in rows if r["mark"] == "band"] == [0] * 5, rows


def test_a_label_the_scale_does_not_explain(td):
    """The last bar of this axis holds everything above 32: its place on the scale is no value, and its row says so."""
    def draw(page):
        p = Plot(page, BOX, [0, 8, 16, 24, 32, 40], [0, 2, 4, 6], xnums=["0", "8", "16", "24", "32", ">32"], xlim=(0, 44))
        for x, y in ((4, 5), (12, 3), (20, 2), (28, 1), (40, 4)):
            p.bar(x, y, 7)
    rows, _ = read(td, draw)
    assert len(rows) == 5 and len(sure(rows)) == 4 and ">32" in next(r["note"] for r in rows if r["note"]) and all(r["x"] < 32 for r in sure(rows)), rows


def test_factor_at_the_end_of_an_axis(td):
    """1e6 over the y axis multiplies its numbers. An offset such as +1.2e3 is not understood, and gives no scale."""
    def draw(text):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.dots(UP)
            p.text(text, BOX[0], BOX[1] - 6)
        return go
    rows, _ = read(td, draw("1e6"))
    assert [round(r["y"]) for r in rows] == [y * 10 ** 6 for _, y in UP], rows
    rows, fig = read(td, draw("+1.2e3"))
    assert not rows and "offset" in json.dumps(fig["panels_without_values"]), (rows, fig)


def _power(p, exponent, x, y, drawn):
    """10 with a raised exponent; a minus drawn as a bar, as older versions of matplotlib do."""
    p.page.insert_text((x, y), "10", fontsize=9)
    w = pymupdf.get_text_length("10", fontsize=9)
    if exponent < 0 and drawn:
        p.page.draw_rect((x + w + 0.8, y - 6.2, x + w + 4.2, y - 5.6), color=None, fill=BLACK)
        p.page.insert_text((x + w + 5, y - 3.5), str(-exponent), fontsize=6)
    else:
        p.page.insert_text((x + w, y - 3.5), str(exponent), fontsize=6)


def test_powers_of_ten(td):
    """10^-3 with a drawn minus is not 10^3, and the tick marks of 9 × 10^k, close under those of 10^(k+1), are not taken for them."""
    for drawn in (False, True):
        def draw(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [1e-4, 1e-3, 1e-2, 1e-1], ylog=True, ynums=[""] * 4)
            for e in range(-4, 0):
                _power(p, e, BOX[0] - 26, p.Y(10.0 ** e) + 4.6, drawn)
                for m in range(2, 10) if e < -1 else ():
                    page.draw_line((BOX[0] - 2.5, p.Y(m * 10.0 ** e)), (BOX[0], p.Y(m * 10.0 ** e)), color=BLACK, width=0.6)
            p.dots([(1, 2e-4), (3, 5e-3), (5, 0.04)])
        rows, _ = read(td, draw)
        assert [close(math.log10(r["y"]), math.log10(v), 0.002) for r, v in zip(rows, (2e-4, 5e-3, 0.04))] == [True] * 3, (drawn, [r["y"] for r in rows])


def test_second_axis(td):
    """2611.34867 Figure 5: a plotting program draws one axis after the other, each with its tick marks and its lines, so the order shows which line belongs to which scale. Where
    both axes come first and both lines after them nothing shows it: then there are no values, and the reason names the two scales."""
    x0, y0, x1, y1 = BOX

    def draw(order):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80], frame=False)

            def frame():
                for a, b in (((x0, y0), (x0, y1)), ((x1, y0), (x1, y1)), ((x0, y1), (x1, y1)), ((x0, y0), (x1, y0))):
                    page.draw_line(a, b, color=BLACK, width=0.8)

            def right():
                for v, text in ((0, "0.0"), (40, "0.5"), (80, "1.0")):
                    page.draw_line((x1, p.Y(v)), (x1 + 4, p.Y(v)), color=BLACK, width=0.8), p.text(text, x1 + 7, p.Y(v) + 3)
                at = pymupdf.Point(x1 + 36, 150)
                page.insert_text(at, "Share", fontsize=9, rotate=90)
            step = {"F": frame, "R": right, "1": lambda: p.line(UP), "2": lambda: p.line([(x, 70 - y / 2) for x, y in UP], BLUE)}
            for k in order:
                step[k]()
        return go
    for order in ("1FR2F", "F1RF2", "F1R2"):             # matplotlib; pgfplots; one frame for both
        rows, _ = read(td, draw(order))
        got = {(r["colour"], r["y_axis"], round(r["x"], 2), round(r["y"], 3)) for r in rows}
        assert got == {("#ff0000", "left", x, y) for x, y in UP} | {("#0000ff", "right", x, round((70 - y / 2) / 80, 3)) for x, y in UP}, (order, rows)
        assert not any("second y axis" in r["note"] for r in rows) and all("Share" in (r["y_label"] or "") for r in rows if r["y_axis"] == "right"), rows
    rows, fig = read(td, draw("FR12"))
    assert not rows and "two y axes (left 0 to 80, right 0.0 to 1.0)" in json.dumps(fig["panels_without_values"]), (rows, fig["panels_without_values"])

    def colour_bar(page):                                # 2611.34798 Figure S4: numbers beside a colour bar are no second axis
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP)
        page.draw_rect((410, 36, 418, 234), color=BLACK, fill=(0.5, 0.2, 0.6), width=0.8)
        for k in range(3):
            page.draw_line((418, 44 + 90 * k), (421, 44 + 90 * k), color=BLACK, width=0.8), page.insert_text((424, 47 + 90 * k), str(100 - 50 * k), fontsize=9)
    rows, _ = read(td, colour_bar)
    assert [(round(r["x"], 2), round(r["y"], 1)) for r in rows] == UP and not any(r["note"] and "second y axis" in r["note"] for r in rows), rows


def test_text_drawn_as_shapes(td):
    """Without a text layer the scale is read with OCR, and most values of such charts were wrong: none is published, and the JSON says why."""
    axis = {"scale": "linear", "slope": 1.0, "intercept": 0.0, "max_residual": 0.0, "ticks": [{"value": 0.0, "pos": 0}, {"value": 9.0, "pos": 9}]}
    (td / "work/charts").mkdir(parents=True)
    (td / "work/charts/wave.json").write_text(json.dumps({"file": "work/wave.pdf", "axis_calibration": "ocr_vector", "panels": [
        {"x_axis": axis, "y_axis": axis, "markers": [{"shape": "circle", "x": 1.0, "y": 2.0}], "bars": [], "lines": [{"stroke": [0, 0, 0], "kind": "polyline", "points": [[0, 1], [1, 2], [2, 1]]}]}]}))
    fig = chart_values.build(td, {"figures": [{"id": "fig1", "number": "1", "sources": ["wave.pdf"]}]})["fig1"]
    assert not fig["panels"] and "drawn as shapes" in fig["panels_without_values"][0]["reason"], fig


def test_a_clip_around_every_line(td):
    """MATLAB cuts each line to its own rectangle. These rectangles are no plots, and the lines belong to the plot they lie in."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        doc = page.parent
        for pts, colour in (([(1, 50), (3, 80), (8, 40)], "1 0 0"), ([(2, 10), (5, 80), (8, 60)], "0 0 1")):
            q = [(x, 300 - y) for x, y in p.at(pts)]
            x0, y0, x1, y1 = min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q)
            ops = f"q {x0} {y0} {x1 - x0} {y1 - y0} re W n {colour} RG 1 w {q[0][0]} {q[0][1]} m " + " ".join(f"{x} {y} l" for x, y in q[1:]) + " S Q\n"
            xref = doc.get_new_xref()
            doc.update_object(xref, "<<>>")
            doc.update_stream(xref, ops.encode())
            page.set_contents(xref) if not page.get_contents() else doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in [*page.get_contents(), xref]) + "]")
    rows, fig = read(td, draw)
    got = {c: [(round(r["x"], 1), round(r["y"], 1)) for r in rows if r["colour"] == c] for c in ("#ff0000", "#0000ff")}
    assert got == {"#ff0000": [(1, 50), (3, 80), (8, 40)], "#0000ff": [(2, 10), (5, 80), (8, 60)]} and {r["panel"] for r in rows} == {1}, (got, fig)


def append(page, ops):
    """Add PDF operators to a page as they stand."""
    doc, xref = page.parent, page.parent.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, ops.encode())
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in [*page.get_contents(), xref]) + "]")


def said(fig):
    return json.dumps([fig["drawn_but_not_measured"], fig["panels_without_values"]])


def test_numbers_at_the_right_edge(td):
    """Two pictures side by side: numbers with tick marks at the right edge of the first plot are its own, not those of the second."""
    def draw(second):
        def go(page):
            one, two = pymupdf.open(), pymupdf.open()
            a = Plot(one.new_page(width=195, height=270), (40, 30, 170, 240), [0, 1, 2], [0, 20, 40] if second else [], ylim=(0, 40))
            for v, text in ((0, "0"), (20, "5"), (40, "10")):
                a.page.draw_line((170, a.Y(v)), (174, a.Y(v)), color=BLACK, width=0.8)
                a.text(text, 177, a.Y(v) + 3)
            b = Plot(two.new_page(width=220, height=270), (20, 30, 180, 240), [0, 1, 2], [0, 100, 200], ynums=["", "", ""])
            for v in (0, 100, 200):
                b.text(str(v), 184, b.Y(v) + 3)
            a.line([(0.5, 8), (1, 30), (1.5, 20)]), b.line([(0.5, 50), (1, 70), (1.5, 20)], BLUE)
            page.show_pdf_page(pymupdf.Rect(0, 0, 195, 270), one, 0), page.show_pdf_page(pymupdf.Rect(195, 0, 415, 270), two, 0)
        return go
    rows, _ = read(td, draw(False))
    got = [round(r["y"], 1) for r in rows if r["colour"] == "#ff0000"]
    assert got == [2, 7.5, 5], got
    rows, fig = read(td, draw(True))
    assert not any(r["colour"] == "#ff0000" for r in rows) and any("two y axes" in q["reason"] for q in fig["panels_without_values"]), (rows, fig["panels_without_values"])
    assert any(r["colour"] == "#0000ff" for r in rows), rows


def test_numbers_that_stand_beside_their_tick_marks(td):
    """Numbers written beside their long tick mark fit the short marks as well, after a shift: the long marks count. Without long marks there is no scale."""
    def draw(long, grid=False):
        def go(page):
            p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 20))
            for v in range(21):
                if long or v % 5:
                    page.draw_line((p.X(v), 240), (p.X(v), 240 + (3 if v % 5 else 6)), color=BLACK, width=0.6)
            for v in (0, 5, 10, 15, 20):
                p.text(str(v), p.X(v - 1), 256, "middle")
                if grid:
                    page.draw_line((p.X(v), 30), (p.X(v), 240), color=GREY, width=0.4)
            p.line([(5, 10), (10, 50), (15, 30)])
        return go
    rows, _ = read(td, draw(True))
    assert [round(r["x"], 1) for r in rows] == [5, 10, 15], rows
    for grid in (False, True):
        rows, _ = read(td, draw(False, grid))
        assert not sure(rows) or [round(r["x"], 1) for r in rows] == [5, 10, 15], rows


def test_slanted_powers(td):
    """The raised exponent of a slanted 10^2 is no third digit of 102."""
    def draw(page):
        p = Plot(page, BOX, [1, 10, 100], [0, 20, 40, 60, 80], xlog=True, xnums=["", "", ""])
        page.insert_font(fontname="helv")
        c, ops = math.sqrt(0.5), "BT "
        for k, v in enumerate((1, 10, 100)):
            x, y = p.X(v) - 12, 38
            ops += f"/helv 10 Tf {c} {c} {-c} {c} {x} {y} Tm (10) Tj /helv 7 Tf {c} {c} {-c} {c} {x + c * 11.2 - c * 4} {y + c * 11.2 + c * 4} Tm ({k}) Tj "
        append(page, ops + "ET")
        p.line([(1, 10), (10, 50), (100, 30)])
    rows, _ = read(td, draw)
    assert [round(r["x"], 1) for r in rows] == [1, 10, 100], rows


def test_bars_have_their_whole_labels(td):
    """A label of two lines is given in full; two labels that one text command writes are not taken for one."""
    def bars(names):
        def go(page):
            p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 4))
            for k, text in enumerate(names):
                p.bar(k + 0.5, 20 + 10 * k, 0.6)
                for j, line in enumerate(text.split("\n")):
                    p.text(line, p.X(k + 0.5), 254 + 11 * j, "middle")
        return go
    rows, _ = read(td, bars(["Inn\n(n=38)", "Main\n(n=4)", "Elbe\n(n=9)", "Oder\n(n=77)"]))
    assert [r["category"] for r in rows] == ["Inn (n=38)", "Main (n=4)", "Elbe (n=9)", "Oder (n=77)"], rows

    def joined(page):
        bars(["", "", "", ""])(page)
        page.insert_font(fontname="helv")
        ops = "BT /helv 9 Tf 1 0 0 1 90 44 Tm [(Alpha)-6900(Beta)]TJ ET BT /helv 9 Tf 1 0 0 1 260 44 Tm [(Gamma)-6300(Delta)]TJ ET"
        append(page, ops)
    rows, _ = read(td, joined)
    assert len(rows) == 4 and all(r["category"] in (None, "", w) for r, w in zip(rows, ("Alpha", "Beta", "Gamma", "Delta"))), rows


def test_stems_and_level_error_bars(td):
    """The stem of a mark is no error bar, the error bar of an x value is no line, and wide caps are no lines."""
    pts = [(1, 20), (2, 55), (4, 30), (6, 70), (7, 45)]

    def stems(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in pts:
            page.draw_line((p.X(x), p.Y(0)), (p.X(x), p.Y(y)), color=RED, width=1)
        p.dots(pts)
    rows, fig = read(td, stems)
    assert len(rows) == 5 and not any(r["y_low"] or r["y_high"] for r in rows) and "upright strokes" in said(fig), (rows, said(fig))

    def level(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in pts:
            page.draw_line((p.X(x - 0.8), p.Y(y)), (p.X(x + 0.7), p.Y(y)), color=RED, width=1)
        p.dots(pts)
    rows, fig = read(td, level)
    assert {r["mark"] for r in rows} == {"marker (circle)"} and all(close(r["x_low"], r["x"] - 0.8) and close(r["x_high"], r["x"] + 0.7) for r in rows), rows

    def caps(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in pts[1:4]:
            page.draw_line((p.X(x), p.Y(y - 9)), (p.X(x), p.Y(y + 9)), color=RED, width=1)
            for v in (y - 9, y + 9):
                page.draw_line((p.X(x) - 15, p.Y(v)), (p.X(x) + 15, p.Y(v)), color=RED, width=1)
        p.dots(pts[1:4])
    rows, _ = read(td, caps)
    assert len(rows) == 3 and all(close(r["y_low"], r["y"] - 9) and close(r["y_high"], r["y"] + 9) for r in rows), rows


def test_strokes_that_are_no_series(td):
    """A stroke that leads from a curve to its name, an axis drawn in one go with its end ticks, and a single rectangle around something."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        page.draw_polyline([(60, 246), (60, 240), (400, 240), (400, 246)], color=BLACK, width=0.8)
        p.line(UP)
        page.draw_line((p.X(6), p.Y(60)), (p.X(7), p.Y(60)), color=RED, width=0.7)
        p.text("Perch", p.X(7) + 3, p.Y(60) + 3)
        page.draw_rect((p.X(1) - 5, p.Y(70) - 5, p.X(1) + 5, p.Y(70) + 5), color=BLUE, width=0.8)
    rows, _ = read(td, draw)
    red = [(round(r["x"], 1), round(r["y"], 1)) for r in rows if r["colour"] == "#ff0000"]
    assert red == UP and not [r for r in sure(rows) if r["colour"] != "#ff0000"], rows


def test_cells_of_two_colours(td):
    """The cells of a map with two colours are no square marks."""
    def draw(page):
        p = Plot(page, (60, 30, 180, 150), [0, 2, 4, 6, 8, 10], [0, 2, 4, 6, 8, 10])
        for i in range(10):
            for j in range(10):
                page.draw_rect((p.X(i) + 0.5, p.Y(j + 1) + 0.5, p.X(i + 1) - 0.5, p.Y(j) - 0.5), color=None, fill=RED if (i * j + i) % 3 else BLUE)
    rows, fig = read(td, draw)
    assert not rows and "100 cells" in said(fig), (rows[:3], said(fig))


def test_the_whole_text_of_a_label(td):
    """A raised exponent is part of an axis label. A text with a character that is drawn as a shape is not given at all."""
    def draw(bracket):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.line(UP)
            p.text("Mass at scale p = 2", 180, 275, size=10)
            page.insert_text((180 + pymupdf.get_text_length("Mass at scale p = 2", fontsize=10), 271), "18", fontsize=7)
            if bracket:
                page.draw_polyline([(179.5, 266), (177, 271), (179.5, 277), (178.7, 271)], color=None, fill=BLACK, closePath=True)
        return go
    rows, _ = read(td, draw(False))
    assert {r["x_label"] for r in rows} == {"Mass at scale p = 2^{18}"}, rows[:1]
    rows, _ = read(td, draw(True))
    assert {r["x_label"] for r in rows} <= {None, ""}, rows[:1]


def test_small_and_doubtful_scales(td):
    """A bar of half a point has its value at its end. K can be 1024. A scale taken from the plot beside it is named in the note. A slanted rectangle stops nothing."""
    def tiny(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in ((1, 60), (3, 0.18), (5, 40), (7, 20)):
            p.bar(x, y, 1.2)
        page.draw_quad(pymupdf.Quad((200, 60), (220, 70), (190, 80), (210, 90)), color=GREY)
    rows, _ = read(td, tiny)
    got = [(round(r["y"], 2), round(r["baseline"], 2)) for r in rows if r["mark"] == "bar"]
    assert got == [(60, 0), (0.18, 0), (40, 0), (20, 0)], got

    def kilo(page):
        p = Plot(page, BOX, [128, 512, 2048, 8192, 32768], [0, 20, 40], xlog=True, xnums=["128", "512", "2K", "8K", "32K"])
        p.dots([(512, 10), (2048, 20), (32768, 30)])
    rows, _ = read(td, kilo)
    assert len(rows) == 3 and not sure(rows), rows

    def beside(page):
        a = Plot(page, (60, 30, 200, 240), [0, 1, 2], [0, 20, 40])
        b = Plot(page, (230, 30, 420, 240), [0, 1, 2], [0, 20, 40], ynums=["", "", ""])
        a.dots([(1, 10), (1.5, 30), (0.5, 20)]), b.dots([(0.5, 10), (1.5, 20), (1, 25)], BLUE)
    rows, _ = read(td, beside)
    assert all(("left of it" in r["note"]) == (r["colour"] == "#0000ff") for r in rows) and len(rows) == 6, rows


def test_names_that_are_not_certain(td):
    """In a legend for colours and dashes, a black dashed sample stands for every dashed line. A mark of another size than the sample is another series."""
    def factors(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for colour, y in ((BLACK, 10), (RED, 40)):
            p.line([(x, v + y) for x, v in ((0, 10), (3, 14), (8, 20))], colour)
            p.line([(x, v + y) for x, v in ((0, 1), (3, 7), (8, 9))], colour, dashes="[4 2] 0")
        for k, (text, colour, dash) in enumerate((("Lion", BLACK, None), ("Adam", RED, None), ("test", BLACK, "[4 2] 0"))):
            page.draw_line((420, 50 + 14 * k), (440, 50 + 14 * k), color=colour, width=1, dashes=dash)
            p.text(text, 445, 53 + 14 * k)
    rows, _ = read(td, factors, (520, 300))
    assert "test" not in {r["series"] for r in rows} and "Adam" in {r["series"] for r in rows}, {(r["series"], r["colour"], r["dash"]) for r in rows}

    def sizes(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots([(1, 20), (3, 60), (5, 40), (6, 10)], r=4), p.dots([(2, 30), (4, 50), (7, 70), (7.5, 20)], r=1.2)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_circle((430, 50 + 14 * k), 4, color=None, fill=colour)
            p.text(("Perch", "Trout")[k], 440, 53 + 14 * k)
    rows, _ = read(td, sizes, (520, 300))
    assert {round(r["x"], 1) for r in rows if r["series"] == "Perch"} <= {1, 3, 5, 6}, rows


def test_a_legend_belongs_to_one_plot(td):
    """The legend of a plot lies over an inset: it names nothing there. A small square in a legend names marks, not a filled band of its colour."""
    def inset(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        q = Plot(page, (240, 60, 380, 150), [0, 1, 2], [0, 5, 10])
        p.line([(0, 5), (3, 20), (8, 10)]), p.line([(0, 15), (3, 5), (8, 20)], BLUE)
        q.line([(0, 2), (1, 9), (1.3, 3)]), q.line([(0, 4), (1, 3), (1.3, 5)], BLUE)
        page.draw_rect((330, 40, 396, 92), color=GREY, fill=(1, 1, 1), width=0.5)
        for k, (text, colour) in enumerate((("Perch", RED), ("Trout", BLUE))):
            page.draw_line((335, 70 + 14 * k), (350, 70 + 14 * k), color=colour, width=1)
            p.text(text, 355, 73 + 14 * k)
    rows, _ = read(td, inset)
    assert {r["panel"] for r in rows} == {1, 2} and not [r for r in rows if r["panel"] == 2 and r["series"]], {(r["panel"], r["series"]) for r in rows}

    def band(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        page.draw_polyline(p.at([(0, 5), (3, 20), (8, 10), (8, 20), (3, 32), (0, 12)]), color=None, fill=RED, closePath=True)
        for x, y in p.at([(1, 60), (4, 70), (6, 50)]):
            page.draw_rect((x - 2, y - 2, x + 2, y + 2), color=None, fill=RED)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_rect((420, 60 + 14 * k, 424, 64 + 14 * k), color=None, fill=colour)
            p.text(("Perch", "Trout")[k], 432, 65 + 14 * k)
    rows, _ = read(td, band, (520, 300))
    assert {(r["mark"], r["series"]) for r in rows} == {("band", None), ("marker (square)", "Perch")}, {(r["mark"], r["series"]) for r in rows}


def test_shadows_and_marks_over_bars(td):
    """The shadow of a bar is no bar, and a stroke from a bar up to a letter is no error bar."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        data = [(1, 60), (3, 30), (5, 40), (7, 20)]
        for x, y in data:
            page.draw_rect((p.X(x - 0.5) + 3, p.Y(y) + 3, p.X(x + 0.5) + 3, 240), color=None, fill=GREY)
        for x, y in data:
            p.bar(x, y, 1)
            page.draw_line((p.X(x), p.Y(y)), (p.X(x), p.Y(y + 6)), color=BLACK, width=0.8)
            p.text("a", p.X(x), p.Y(y + 7), "middle")
    rows, fig = read(td, draw)
    assert {r["colour"] for r in rows} == {"#0000ff"} and not any(r["y_low"] for r in rows) and "shadow" in said(fig), (rows, said(fig))


def test_scale_straight_around_zero(td):
    """symlog: the threshold is not printed. It follows from where the numbers stand, also when the first power printed lies inside the straight part."""
    def draw(limit, ticks):
        def go(page):
            d, a = 25, 10 / 9
            X = lambda v: 230 + math.copysign(d * (a * abs(v) / limit if abs(v) <= limit else a + math.log10(abs(v) / limit)), v)
            p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 1))
            page.insert_font(fontname="helv")
            for v in ticks:
                page.draw_line((X(v), 240), (X(v), 244), color=BLACK, width=0.8)
                if v == 0:
                    p.text("0", X(v), 256, "middle")
                else:
                    e, sign = str(round(math.log10(abs(v)))), "-" if v < 0 else ""
                    w = pymupdf.get_text_length(sign + "10", fontsize=9)
                    x = X(v) - (w + pymupdf.get_text_length(e, fontsize=6)) / 2
                    append(page, f"BT /helv 9 Tf {x} {300 - 256} Td ({sign}10) Tj /helv 6 Tf {w} 4 Td ({e}) Tj ET")
            page.draw_polyline([(X(x), p.Y(y)) for x, y in ((-3e6, 10), (-2e5, 30), (0, 20), (5e5, 50), (4e6, 70), (5e7, 60))], color=RED, width=1)
        return go
    rows, _ = read(td, draw(2e6, (-1e8, -1e7, -1e6, 0, 1e6, 1e7, 1e8)))
    assert len(rows) == 6 and all(close(r["x"], v, 0.02) for r, v in zip(rows, (-3e6, -2e5, 0, 5e5, 4e6, 5e7))) and len(sure(rows)) == 6, rows
    rows, _ = read(td, draw(2e4, (-1e8, -1e7, -1e6, 0, 1e6, 1e7, 1e8)))
    assert not sure(rows), rows


def test_decimal_commas_and_uneven_marks(td):
    """0,250 is a quarter. Two numbers with uneven marks between them are no straight scale."""
    def comma(page):
        p = Plot(page, BOX, [0, 0.5, 1, 1.5], [0, 0.2, 0.4, 0.6, 0.8], xnums=["0,000", "0,500", "1,000", "1,500"], ynums=["0,000", "0,200", "0,400", "0,600", "0,800"])
        p.line([(0, 0.3), (1, 0.72), (1.5, 0.1)])
    rows, _ = read(td, comma)
    assert [(round(r["x"], 2), round(r["y"], 2)) for r in rows] == [(0, 0.3), (1, 0.72), (1.5, 0.1)], rows

    def root(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 100])
        for v in (10, 20, 40, 60, 80):
            y = 240 - 210 * math.sqrt(v / 100)
            page.draw_line((57, y), (60, y), color=BLACK, width=0.6)
        p.line([(0, 30), (4, 72), (8, 10)])
    rows, _ = read(td, root)
    assert not sure(rows), rows


def test_a_second_axis_in_other_words(td):
    """Numbers with a unit at the right edge, or a title along it, are a second axis too."""
    def draw(texts, title):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for v, text in zip((0, 40, 80), texts):
                page.draw_line((400, p.Y(v)), (404, p.Y(v)), color=BLACK, width=0.8)
                p.text(text, 407, p.Y(v) + 3)
            if title:
                page.insert_text((412, 160), title, fontsize=9, rotate=90)
            p.line(UP), p.line([(x, 80 - y) for x, y in UP], BLUE)
        return go
    for case in (("1 ms", "2 ms", "3 ms"), None), ((), "Memory use"):
        rows, said = read(td, draw(*case))
        why = said["panels_without_values"][0]["reason"]          # on which scale a line was drawn is not known: no number
        assert not rows and "second y axis" in why and "neither the print nor the drawing shows" in why, (case, rows, why)

    def twin(page, text="%d ms", caps=False):
        """matplotlib's twinx: tick marks across the frame, data, frame; then the same for the axis at the right."""
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        across = lambda x, vs, n=3.5: [page.draw_line((x - n / 2, p.Y(v)), (x + n / 2, p.Y(v)), color=BLACK if n < 5 else RED, width=0.8) for v in vs]
        across(BOX[0], (0, 20, 40, 60, 80))
        p.line(UP)
        page.draw_rect(BOX, color=BLACK, width=0.8)
        if caps:
            across(BOX[2], (30, 55), 6)
            return
        across(BOX[2], (10, 30, 50, 70))
        for k, v in enumerate((10, 30, 50, 70)):
            p.text(text % k, 407, p.Y(v) + 3)
        p.line([(x, 80 - y) for x, y in UP], BLUE)
        page.draw_rect(BOX, color=BLACK, width=0.8)
    rows, said = read(td, twin)
    assert {r["colour"] for r in rows} == {"#ff0000"} and len(rows) == 5, ("the order of the drawing says that blue belongs to the axis in ms", rows)
    rows, _ = read(td, lambda page: twin(page, caps=True))
    assert len(rows) == 5 and not any("second y axis" in (r["note"] or "") for r in rows), ("two caps at the right edge are no axis", rows)


def test_strokes_that_are_no_error_bars(td):
    """The mark "|" on a line, and the strokes from points to a fit."""
    def ticks(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP[:4])
        for x, y in p.at(UP[:4]):
            page.draw_line((x, y - 3), (x, y + 3), color=RED, width=1)
    rows, _ = read(td, ticks)
    assert len(rows) == 4 and not any(r["y_low"] or r["y_high"] for r in rows), rows

    def fit(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line([(0, 10), (8, 70)], BLACK)
        pts = [(1, 30), (2, 15), (3, 32), (4, 55), (5, 40), (6, 70), (7, 62)]
        for x, y in pts:
            page.draw_line((p.X(x), p.Y(y)), (p.X(x), p.Y(10 + 7.5 * x)), color=GREY, width=0.6)
        p.dots(pts)
    rows, _ = read(td, fit)
    assert len(rows) == 9 and not any(r["y_low"] or r["y_high"] for r in rows), rows


def test_labels_under_some_of_the_bars(td):
    """When every third bar has a label, or a second line names a group, no bar gets the label of another."""
    def draw(names, width=0.8):
        def go(page):
            p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, len(names)))
            for k, text in enumerate(names):
                p.bar(k + 0.5, 20 + 4 * k, width)
                for j, line in enumerate(text.split("\n")):
                    p.text(line, p.X(k + 0.5), 254 + 11 * j, "middle")
        return go
    rows, _ = read(td, draw(["", "Feb", "", "", "May", "", "", "Aug", "", "", "Nov", ""]))
    assert len(rows) == 12 and not sure(rows) and not any(r["category"] for r in rows), rows
    rows, _ = read(td, draw(["a", "b\nSet 1", "c", "d", "e\nSet 2", "f"]))
    assert len(rows) == 6 and not sure(rows), rows


def test_looks_that_differ_in_little(td):
    """Faint points and points with a rim are not the full ones that the legend shows. Two lines of a legend entry are one name. (a) is no label."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k, (x, y) in enumerate(p.at([(1, 20), (2, 30), (3, 25), (4, 60), (5, 50), (6, 70)])):
            page.draw_circle((x, y), 3, color=None, fill=RED, fill_opacity=1 if k % 2 else 0.3)
        for x, y in p.at([(1.5, 60), (3.5, 70), (5.5, 10)]):
            page.draw_circle((x, y), 3, color=BLACK, fill=BLUE, width=0.6)
        for x, y in p.at([(0.5, 40), (2.5, 50), (7, 30)]):
            page.draw_circle((x, y), 3, color=None, fill=BLUE)
        for k, (text, colour) in enumerate((("mean\n(this paper)", RED), ("raw", BLUE))):
            page.draw_circle((430, 50 + 23 * k), 3, color=None, fill=colour)
            for j, line in enumerate(text.split("\n")):
                p.text(line, 440, 53 + 23 * k + 10 * j)
        p.text("(a)", 230, 272, "middle")
    rows, fig = read(td, draw, (520, 300))
    got = {n: sorted(round(r["x"], 1) for r in rows if r["series"] == n) for n in {r["series"] for r in rows}}
    assert got == {"mean (this paper)": [2, 4, 6], "raw": [0.5, 2.5, 7], None: [1, 1.5, 3, 3.5, 5, 5.5]} and {r["x_label"] for r in rows} <= {None, ""}, (got, rows[0]["x_label"])
    # Color alone does not tell whether nearby text is a legend entry for these markers.
    hints = [s for s in fig["panels"][0]["measurements"][0]["series"] if s.get("legend_text")]
    assert sorted((s["legend_text"], len(s["points"])) for s in hints) == [("mean", 3), ("raw", 3)]
    assert all(("Unverified legend" in (r["note"] or "")) == bool(r["legend_text"]) for r in rows)
    assert all(not s["name"] and any("Unverified legend" in w for w in s["warnings"]) for s in hints)
    shown = chart_values.text(fig, "a.csv", "a.json")
    assert "(the legend has" not in shown and all(f"possible legend text: {s['legend_text']}" in shown for s in hints)
    assert "Unverified legend" in chart_values.as_csv(fig)
    # The same series in a saved export that already had warnings, before this one was added.
    for s in hints:
        s["warnings"].remove(chart_values.LEGEND_HINT)
        for p in s["points"]:
            p["note"] = p["note"].removeprefix(chart_values.LEGEND_HINT).lstrip()
    before = json.dumps(fig)
    assert chart_values.text(fig, "a.csv", "a.json") == shown and json.dumps(fig) == before


def test_more_things_that_are_no_data(td):
    """A bracket over two bars, the box of a box plot that is a square, the rim of a line, and strokes that stop short of their points."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.bar(1, 30, 1), p.bar(3, 40, 1)
        page.draw_polyline(p.at([(1, 50), (1, 53), (3, 53), (3, 50)]), color=BLACK, width=0.8)
    rows, _ = read(td, draw)
    assert {r["mark"] for r in rows} == {"bar"}, rows

    def boxes(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in p.at([(2, 30), (4, 40), (6, 60)]):
            page.draw_line((x, y - 40), (x, y + 40), color=BLACK, width=0.8)
            page.draw_rect((x - 9, y - 9, x + 9, y + 9), color=BLACK, fill=BLUE, width=0.8)
            page.draw_line((x - 9, y + 2), (x + 9, y + 2), color=RED, width=0.8)
        p.dots([(2, 70), (4, 72)])
    rows, fig = read(td, boxes)
    assert {r["mark"] for r in rows} <= {"marker (circle)"} and "box" in said(fig), (rows, said(fig))

    def lines(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP, BLACK, width=3), p.line(UP, RED)
        pts = p.at([(0, 60), (2, 70), (4, 50), (6, 20), (8, 40)])
        for a, b in zip(pts, pts[1:]):
            n = math.dist(a, b)
            u = ((b[0] - a[0]) / n * 5, (b[1] - a[1]) / n * 5)
            page.draw_line((a[0] + u[0], a[1] + u[1]), (b[0] - u[0], b[1] - u[1]), color=BLUE, width=0.8)
        for q in pts:
            page.draw_circle(q, 2.5, color=None, fill=BLUE)
    rows, _ = read(td, lines)
    assert {(r["colour"], r["mark"]) for r in rows} == {("#ff0000", "line"), ("#0000ff", "marker (circle)")} and len(rows) == 10, rows


def test_reference_lines_and_font_marks(td):
    """One level and one upright line of one style are no grid. Points that are characters of a font are counted as left out."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        page.draw_line((60, p.Y(40)), (400, p.Y(40)), color=BLACK, width=0.5), page.draw_line((p.X(4), 30), (p.X(4), 240), color=BLACK, width=0.5)
        p.line(UP)
        for x, y in p.at([(1, 60), (2, 70), (3, 10), (5, 30), (7, 20)]):
            page.insert_text((x, y), "l", fontname="zadb", fontsize=7)
    rows, fig = read(td, draw)
    assert sorted((r["x"], r["y"]) for r in rows if r["mark"] == "reference line" for r in [{k: None if r[k] is None else round(r[k]) for k in "xy"}] if r["x"] is None) == [(None, 40)] \
        and [round(r["x"]) for r in rows if r["mark"] == "reference line" and r["x"] is not None] == [4] and "5 marks printed as a character" in said(fig), (rows, said(fig))


def test_hatched_bars(td):
    """A bar that is filled with a pattern has the colour of the pattern's ground and its own height, not that of the tiles."""
    def draw(page):
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 4))
        doc = page.parent
        tiles = {}
        for name, rgb in (("P1", "0 0 1"), ("P2", "1 0 0")):
            xref = doc.get_new_xref()
            doc.update_object(xref, "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 72 72]/XStep 72/YStep 72/Resources<<>>>>")
            doc.update_stream(xref, f"{rgb} rg 0 0 72 72 re f 0 0 0 RG 1 w 0 0 m 72 72 l S".encode())
            tiles[name] = xref
        kind, res = doc.xref_get_key(page.xref, "Resources")
        where, key = (int(res.split()[0]), "Pattern") if kind == "xref" else (page.xref, "Resources/Pattern")
        doc.xref_set_key(where, key, "<<" + "".join(f"/{n} {x} 0 R" for n, x in tiles.items()) + ">>")
        for k, (y, name) in enumerate(((50, "P1"), (70, "P2"), (30, "P1"), (15, "P2"))):
            x0, w, top = p.X(k + 0.2), p.X(k + 0.8) - p.X(k + 0.2), p.Y(y)
            append(page, f"/Pattern cs /{name} scn {x0} 60 {w} {240 - top} re f")
        if marks:                                    # squares cut to the plot, and one of them out of sight: that is no tile
            squares = "".join(f"{x - 3} {y - 3} 6 6 re f " for x, y in ((430, 280), (100, 250), (200, 255), (300, 245)))
            append(page, f"q 60 60 340 210 re W n 0 0.6 0 rg {squares} Q")
    marks = False
    rows, _ = read(td, draw)
    assert [(round(r["y"]), r["colour"], r["mark"]) for r in rows] in ([(50, "#0000ff", "bar"), (30, "#0000ff", "bar"), (70, "#ff0000", "bar"), (15, "#ff0000", "bar")],), rows
    marks = True
    rows, _ = read(td, draw)
    assert sum(r["mark"] == "marker (square)" for r in rows) == 3 and sum(r["mark"] == "bar" for r in rows) == 4, rows


def test_more_signs_of_other_things(td):
    """Tick marks at other heights on the right are a second axis. A stem whose mark is out of sight is no reference line. Caps as wide as a square do not make it
    the box of a box plot."""
    def right(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for v in (5, 28, 51, 74):
            page.draw_line((400, p.Y(v)), (404, p.Y(v)), color=BLACK, width=0.8)
        p.line(UP), p.line([(x, 80 - y) for x, y in UP], BLUE)
    rows, fig = read(td, right)
    assert not rows and "second y axis" in fig["panels_without_values"][0]["reason"], (rows, fig)

    def stems(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in ((1, 30), (2.7, 50), (3, 80), (5, 40), (7, 20)):
            page.draw_line((p.X(x), 240), (p.X(x), p.Y(y)), color=GREEN, width=0.8)
            if y < 80:
                p.dots([(x, y)], GREEN)
    rows, _ = read(td, stems)
    assert len(rows) == 4 and {r["mark"] for r in rows} == {"marker (circle)"}, rows

    def caps(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in p.at(UP[:-1]):
            page.draw_line((x, y - 2), (x, y + 2), color=BLACK, width=0.6)
            for v in (y - 2, y + 2):
                page.draw_line((x - 4, v), (x + 4, v), color=BLACK, width=0.6)
            page.draw_rect((x - 4, y - 4, x + 4, y + 4), color=None, fill=BLUE)
    rows, _ = read(td, caps)
    assert sum(r["mark"] == "marker (square)" for r in rows) == 4, rows


def test_units_and_factors(td):
    """77K can be kelvin and 30m metres: such values have a note. A factor counts in each form it is printed in; a factor with an offset gives no scale."""
    def draw(nums, extra=None, at=(60, 24)):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80], ynums=nums)
            p.line(MIDDLE)
            if extra:
                page.insert_text(at, extra, fontname="helv", fontsize=9)
        return go
    plain = ["0", "20", "40", "60", "80"]
    for nums in ([f"{v}K" for v in (0, 20, 40, 60, 80)], [f"{v}m" for v in (0, 20, 40, 60, 80)]):
        rows, _ = read(td, draw(nums))
        assert len(rows) == 3 and not sure(rows), rows
    rows, _ = read(td, draw(["0", "500", "1k", "1.5k", "2k"]))
    assert [round(r["y"]) for r in sure(rows)] == [750, 625, 1500], rows
    for text in ("\u00d71000", "\u00d7 1,000", "(\u00d710\u00b3)", "1e3"):
        rows, _ = read(td, draw(plain, text))
        assert [round(r["y"]) for r in sure(rows)] == [30000, 25000, 60000], (text, rows)
    rows, _ = read(td, draw(plain, "1e-3+1.2345e3"))
    assert not rows, rows


def test_groups_of_bars_on_a_number_axis(td):
    """Bars side by side belong to the number in the middle of their group, also when a bar is missing or a number is not printed."""
    def draw(page):
        p = Plot(page, BOX, [2010, 2012, 2014], [0, 20, 40, 60, 80], xlim=(2009, 2015))
        for k, year in enumerate(range(2010, 2015)):
            if year != 2012:
                p.bar(year - 0.2, 20 + 5 * k, 0.4, RED)
            p.bar(year + 0.2, 60 - 5 * k, 0.4, BLUE)
    rows, _ = read(td, draw)
    got = {c: [round(r["x"], 2) for r in rows if r["colour"] == c] for c in ("#ff0000", "#0000ff")}
    assert got == {"#ff0000": [2010, 2011, 2013, 2014], "#0000ff": [2010, 2011, 2012, 2013, 2014]}, got


def test_cut_error_bars_of_bars(td):
    """The error bar of a bar that ends at the edge of the plot has a note, as those of points have."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in ((1, 50), (3, 76), (5, 40)):
            p.bar(x, y, 1)
            page.draw_line((p.X(x), p.Y(y - 6)), (p.X(x), p.Y(min(80, y + 6))), color=BLACK, width=0.8)
    rows, _ = read(td, draw)
    assert [bool(r["note"]) for r in rows] == [False, True, False] and all(r["y_high"] for r in rows), rows


def test_what_a_label_is(td):
    """A label or title of two lines is given in full. A caption, one of several texts in a row, the title of a legend and a text that lost a part are no labels."""
    def draw(texts):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.line(UP)
            for text, x, y, size in texts:
                p.text(text, x, y, "middle", size)
        return go
    rows, _ = read(td, draw([("Number of parameters", 230, 270, 9), ("(millions)", 230, 281, 9), ("Accuracy on the test set", 230, 13, 9), ("(n = 34)", 230, 24, 9)]))
    assert (rows[0]["x_label"], rows[0]["panel_name"]) == ("Number of parameters (millions)", "Accuracy on the test set (n = 34)"), rows[0]
    for texts in ([("Fig. 3. Training curves.", 230, 272, 9)], [("Kidney", 110, 272, 9), ("Spleen", 230, 272, 9), ("Liver", 350, 272, 9)], [("Mass of", 218, 272, 9), ("fish", 245, 272, 11)],
                  [("a. Training loss", 230, 272, 9)]):
        rows, _ = read(td, draw(texts))
        assert not rows[0]["x_label"], (texts, rows[0]["x_label"])


def test_thresholds_are_no_grid(td):
    """Two or three parallel lines of one style are thresholds; a line at every number is a grid. A level stroke over a few points has a note."""
    def draw(at):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.dots([(1, 20), (3, 40), (5, 10), (7, 70)])
            for x in at:
                page.draw_line((p.X(x), 30), (p.X(x), 240), color=GREY, width=0.5, dashes="[3 2] 0")
        return go
    rows, _ = read(td, draw((3, 5)))
    assert sorted(round(r["x"], 1) for r in rows if r["mark"] == "reference line") == [3, 5], rows
    rows, _ = read(td, draw((0, 2, 4, 6, 8)))
    assert not [r for r in rows if r["mark"] == "reference line"], rows

    def star(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP)
        page.draw_line((p.X(1), p.Y(70)), (p.X(5), p.Y(70)), color=BLACK, width=0.8)
    rows, _ = read(td, star)
    assert not [r for r in sure(rows) if r["colour"] == "#000000"], rows


def test_cells_with_gaps_and_plots_with_insets(td):
    """The cells of a map with empty places are no square marks. A plot without tick marks is not taken for the ground of its inset."""
    def cells(page):
        p = Plot(page, (60, 30, 260, 230), [0, 5, 10], [0, 5, 10])
        for i, j in ((1, 1), (1, 2), (2, 2), (3, 2), (3, 3), (4, 5), (5, 5), (5, 6), (6, 6), (7, 8), (8, 8), (2, 7), (9, 1)):
            page.draw_rect((p.X(i), p.Y(j + 1), p.X(i + 1), p.Y(j)), color=None, fill=BLUE)
    rows, fig = read(td, cells)
    assert not rows and "13 cells" in said(fig), (rows, said(fig))

    def inset(page):
        page.draw_rect(BOX, color=None, fill=(0.92, 0.92, 0.95))
        p = Plot(page, BOX, [], [], xlim=(0, 8), ylim=(0, 80), frame=False)
        for v in (0, 2, 4, 6, 8):
            page.draw_line((p.X(v), 30), (p.X(v), 240), color=(1, 1, 1), width=0.8), p.text(str(v), p.X(v), 254, "middle")
        for v in (0, 20, 40, 60, 80):
            page.draw_line((60, p.Y(v)), (400, p.Y(v)), color=(1, 1, 1), width=0.8), p.text(str(v), 53, p.Y(v) + 3, "end")
        p.line(UP)
        page.draw_rect((280, 150, 380, 210), color=None, fill=(1, 1, 1))
        q = Plot(page, (280, 150, 380, 210), [0, 1, 2], [0, 5, 10])
        q.line([(0.5, 2), (1, 9), (1.5, 3)], BLUE)
    rows, _ = read(td, inset)
    assert {r["colour"] for r in rows} == {"#ff0000", "#0000ff"}, rows


def test_logarithmic_marks_say_where_the_numbers_stand(td):
    """Numbers written a little beside their mark, all marks of one length: the marks at 2, 3 ... 9 show which one is the decade."""
    def draw(page):
        p = Plot(page, BOX, [1, 1000], [0, 20, 40, 60, 80], xlog=True, xnums=["", ""])
        for e in range(4):
            for m in range(1, 10):
                if m * 10 ** e <= 1000:
                    page.draw_line((p.X(m * 10 ** e), 240), (p.X(m * 10 ** e), 244), color=BLACK, width=0.8)
            page.insert_font(fontname="helv")
            append(page, f"BT /helv 9 Tf {p.X(10 ** e) - 5 - 7.5} 44 Td (10) Tj /helv 6 Tf 10 4 Td ({e}) Tj ET")
        p.line([(1, 10), (10, 50), (100, 30), (1000, 60)])
    rows, _ = read(td, draw)
    assert [round(r["x"], 1) for r in rows] == [1, 10, 100, 1000] or not sure(rows), rows

    def few(page):                                   # numbers that are no whole ones, each with its mark and nothing between
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [3, 4.5, 6, 7.5], ylog=True, ylim=(2.8, 8))
        p.line([(1, 3.5), (3, 5), (6, 7)])
    rows, _ = read(td, few)
    assert [round(r["y"], 2) for r in sure(rows)] == [3.5, 5, 7], rows


def test_the_last_number_and_the_neighbours_numbers(td):
    """1 ... 10000, 1e+05: the last one is a number of the axis and no factor. 1e+05 under the plot beside this one is no factor either."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [1, 100, 10000, 1e6], ylog=True, ynums=["1", "100", "10000", "1e+06"])
        p.line([(1, 25), (3, 400), (6, 9000)])
    rows, _ = read(td, draw)
    assert all(close(r["y"], v) for r, v in zip(rows, (25, 400, 9000))) and len(rows) == 3, rows

    def two(page):
        a = Plot(page, (60, 30, 190, 240), [0, 1, 2], [0, 20, 40])
        b = Plot(page, (235, 30, 420, 240), [0, 50000, 100000], [0, 20, 40], xnums=["1e+05", "50000", "0"], xlim=(100000, 0))
        a.line([(0.5, 10), (1, 30), (1.5, 20)]), b.line([(20000, 10), (40000, 30), (60000, 20)], BLUE)
    rows, _ = read(td, two)
    assert [round(r["x"], 1) for r in rows if r["colour"] == "#ff0000"] in ([0.5, 1, 1.5], []), rows


def test_entries_of_a_legend(td):
    """An entry whose sample is not known does not lengthen the name above it. A sign of a symbol font is no text. Short names count too."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots([(1, 20), (3, 60), (5, 40)]), p.dots([(2, 50), (4, 30), (6, 70)], BLUE)
        for k, (text, colour) in enumerate((("Q1", RED), ("Q2", None), ("Q3", BLUE))):
            if colour:
                page.draw_circle((430, 50 + 11 * k), 3, color=None, fill=colour)
            else:
                page.draw_bezier((427, 61), (429, 56), (431, 66), (433, 61), color=GREEN, width=1)
            p.text(text, 440, 53 + 11 * k)
    rows, _ = read(td, draw, (520, 300))
    assert {(r["series"], r["colour"]) for r in rows} <= {("Q1", "#ff0000"), ("Q3", "#0000ff"), (None, "#ff0000"), (None, "#0000ff")}, rows

    def signs(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP), p.line([(x, 80 - y) for x, y in UP], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((80, 45 + 12 * k), (100, 45 + 12 * k), color=colour, width=1)
            page.insert_text((104, 48 + 12 * k), "lq"[k], fontname="zadb", fontsize=7)
    rows, _ = read(td, signs)
    assert not any(r["series"] for r in rows), rows

    def inside(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots([(1, 20), (3, 60), (5, 40), (6.5, 70)]), p.dots([(2, 50), (4, 30), (6, 10)], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_circle((330, 50 + 40 * k), 3, color=None, fill=colour)
            p.text(("k = 3", "Q1")[k], 340, 53 + 40 * k)
    rows, _ = read(td, inside)
    assert len(sure(rows)) <= 7 and not [r for r in sure(rows) if close(r["x"], 270 / 42.5, 0.001)], rows


def test_marks_on_the_samples_of_a_framed_legend(td):
    """A legend can show two marks on each line, and an empty rectangle for a histogram: none of them is data."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(MIDDLE), p.line([(x, 75 - y) for x, y in MIDDLE], BLUE), p.dots(MIDDLE, BLACK, 2)
        page.draw_rect((290, 40, 390, 80), color=BLACK, fill=(1, 1, 1), width=0.5)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((297, 52 + 14 * k), (321, 52 + 14 * k), color=colour, width=1)
            for x in (301, 317):
                page.draw_circle((x, 52 + 14 * k), 2, color=None, fill=BLACK)
            p.text(("Perch", "Trout")[k], 328, 55 + 14 * k)
    rows, _ = read(td, draw)
    assert sum(r["mark"].startswith("marker") for r in rows) == 3, rows


def test_labels_beside_categories(td):
    """The label under a row of categories is the x label; the heading of a row of plots is no part of the y label. The JSON says when no name could be read."""
    def draw(page):
        for k, name in enumerate(("English", "German")):
            p = Plot(page, (90, 20 + 130 * k, 400, 110 + 130 * k), [], [0, 40, 80], xlim=(0, 4))
            for j, text in enumerate(("Inn", "Main", "Elbe", "Oder")):
                p.bar(j + 0.4, 20 + 9 * j, 0.4, RED), p.bar(j + 0.8, 60 - 9 * j, 0.4, BLUE)
                p.text(text, p.X(j + 0.6), p.box[3] + 11, "middle")
            p.text("River", 245, p.box[3] + 22, "middle")
            page.insert_text((66, 85 + 130 * k), "Accuracy", fontsize=9, rotate=90)
            page.insert_text((55, 80 + 130 * k), name, fontsize=9, fontname="hebo", rotate=90)
    rows, fig = read(td, draw)
    assert {(r["x_label"], r["y_label"]) for r in rows} == {("River", "Accuracy")} and "no series has a name" in json.dumps(fig), ({(r["x_label"], r["y_label"]) for r in rows})


def test_years_in_a_legend_and_bars_beside_text(td):
    """A legend can name its series 2022 and 2023: marks under each other beside such numbers get a note. A bar in another colour before a number is no minus."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots([(1, 20), (3, 60), (5, 40)]), p.dots([(2, 50), (4, 30), (6, 10)], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_circle((330, 45 + 11 * k), 3, color=None, fill=colour)
            p.text(str(2022 + k), 320, 48 + 11 * k, "end")
    rows, _ = read(td, draw)
    assert len(sure(rows)) == 6, rows

    def names(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP), p.line([(x, 80 - y) for x, y in UP], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((80, 45 + 14 * k), (100, 45 + 14 * k), color=colour, width=1)
            p.text(f"{k + 2} layers", 106, 48 + 14 * k)
            page.draw_rect((101, 44.8 + 14 * k, 105.5, 45.2 + 14 * k), color=None, fill=GREEN)
    rows, _ = read(td, names)
    assert {r["series"] for r in rows} <= {"2 layers", "3 layers", None}, rows


def test_a_legend_in_a_row_under_several_plots(td):
    """The entries of a row are one legend and speak for every plot that has their colours. A title over the end of a tick mark is no legend entry, and a label of two
    lines under an axis without numbers is not half read."""
    def draw(page):
        for k in range(3):
            p = Plot(page, (40 + 160 * k, 40, 180 + 160 * k, 160), [], [0, 40, 80], xlim=(0, 4))
            for j in range(4):
                p.bar(j + 0.4, 20 + 9 * j + k, 0.4, RED), p.bar(j + 0.8, 60 - 9 * j + k, 0.4, BLUE)
            p.text("Win rate over time", 110 + 160 * k, 36, "middle")
            page.draw_line((36 + 160 * k, 33), (40 + 160 * k, 33), color=BLACK, width=0.5)
            for j, text in enumerate(("Aspect ratio", "(width)", "/ depth")):
                page.insert_text((60 + 160 * k + 50 * j, 172), text, fontsize=9)
            p.text("Small model", 110 + 160 * k, 184, "middle")
        for k, colour in enumerate((RED, BLUE)):
            page.draw_rect((180 + 90 * k, 200, 194 + 90 * k, 206), color=None, fill=colour)
            page.insert_text((198 + 90 * k, 206), ("Perch", "Trout")[k], fontsize=8)
    rows, fig = read(td, draw, (520, 300))
    assert len(rows) == 24 and all(r["series"] == {"#ff0000": "Perch", "#0000ff": "Trout"}[r["colour"]] for r in rows), rows
    assert not any(r["x_label"] for r in rows), rows


def test_legends_that_leave_the_plot_and_numbers_beside_their_marks(td):
    """Of two entries with one look, one of them outside the plot, neither names the line. Numbers printed sideways
    that all stand a little beside a mark of many can belong to the next one."""
    def draw(page):
        p = Plot(page, (60, 30, 130, 240), [0, 1, 2], [0, 20, 40, 60, 80])
        p.line([(0.2, 20), (0.9, 35), (1.7, 10)], BLACK)
        for k, x in enumerate((68, 140)):
            page.draw_line((x, 45), (x + 16, 45), color=BLACK, width=1)
            p.text(("Perch", "Trout")[k], x + 20, 48)
    rows, _ = read(td, draw)
    assert len(rows) == 3 and not any(r["series"] for r in rows), rows

    def beside(page, off):
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 8))
        for k in range(41):
            page.draw_line((p.X(k / 5), 240), (p.X(k / 5), 243), color=BLACK, width=0.6)
        for v in (0, 2, 4, 6, 8):
            page.insert_text((p.X(v) + 2.5 + off, 263), f"{v}.0", fontsize=9, rotate=90)
        p.line(UP)
    rows, _ = read(td, lambda page: beside(page, 0))
    assert len(sure(rows)) == 3 and close(rows[1]["x"], 2), rows
    rows, _ = read(td, lambda page: beside(page, 1.3))
    assert len(rows) == 5 and not sure(rows), rows


def test_the_tick_of_the_next_plot_is_no_part_of_a_legend_row(td):
    """A sample between two texts has the name that stands on the side the other sample of its row has it, whatever stands at that height beside the next plot."""
    def draw(page):
        p = Plot(page, (40, 30, 240, 200), [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        Plot(page, (300, 30, 440, 200), [0, 2, 4], [0, 20, 40])
        for pts, colour in ((MIDDLE, "0 0 0"), ([(x, 78 - y) for x, y in MIDDLE], "0 0 1")):         # cut to the plot, as matplotlib does it
            q = [(x, 300 - y) for x, y in p.at(pts)]
            append(page, f"q 40 100 200 170 re W n {colour} RG 1 w {q[0][0]} {q[0][1]} m " + " ".join(f"{x} {y} l" for x, y in q[1:]) + " S Q\n")
        p.dots(MIDDLE, BLACK)
        page.draw_line((60, 45), (80, 45), color=BLACK, width=1), page.draw_circle((70, 45), 3, color=None, fill=BLACK), p.text("Perch", 87, 48)
        page.draw_line((118, 45), (138, 45), color=BLUE, width=1), p.text("Trout", 145, 48)
        page.draw_line((440, 45), (443.5, 45), color=BLACK, width=0.6), p.text("Pike", 436, 48, "end")
    rows, _ = read(td, draw, (520, 300))
    assert {r["series"] for r in rows if r["colour"] == "#0000ff"} <= {"Trout", None} and len(rows) >= 6, rows


def test_a_tick_beside_the_corner_number_is_no_legend(td):
    """Tick marks drawn into the plot, the number 0 of the other axis beside one of them, and a black line as wide as they are: the line is not called 0. Where the
    0 of both axes meet in the corner, both belong to their scales. A legend near the axis does not name the line either."""
    def draw(page, legend=False):
        p = Plot(page, (60, 30, 400, 240), [], [], xlim=(0, 8), ylim=(0, 80))
        for v in range(0, 9, 2):
            page.draw_line((p.X(v), 240), (p.X(v), 236), color=BLACK, width=0.8), page.draw_line((60, p.Y(10 * v)), (64, p.Y(10 * v)), color=BLACK, width=0.8)
            p.text(str(v), p.X(v), 247, "middle"), p.text(str(10 * v), 57, p.Y(10 * v) + 3, "end")
        q = [(x, 300 - y) for x, y in p.at([(0.5, 12), (2, 30), (4, 25), (6, 60), (7, 70)])]                 # cut to the plot, as matplotlib does it
        append(page, f"q 60 60 340 210 re W n 0 0 0 RG 0.8 w {q[0][0]} {q[0][1]} m " + " ".join(f"{x} {y} l" for x, y in q[1:]) + " S Q\n")
        if legend:
            p.dots([(1, 50), (3, 70), (5, 20), (7, 15)], RED)
            page.draw_circle((74, p.Y(20)), 3, color=None, fill=RED), p.text("Treated", 68 + 13, p.Y(20) + 3)
            p.text("Dose", 66, p.Y(40) + 3)
    rows, _ = read(td, draw)
    assert len(sure(rows)) == 5 and not any(r["series"] for r in rows) and close(rows[0]["y"], 12), rows
    rows, _ = read(td, lambda page: draw(page, True))
    assert not any(r["series"] for r in rows if r["mark"] == "line"), rows


def test_a_legend_over_two_plots_names_no_line(td):
    """A legend that covers the edges of two plots: whose it is, is not known."""
    def draw(page):
        a, b = Plot(page, (40, 30, 220, 200), [0, 2, 4], [0, 20, 40]), Plot(page, (260, 30, 440, 200), [0, 2, 4], [0, 20, 40])
        for p in (a, b):
            p.line([(0.5, 10), (1.5, 30), (3.5, 20)], RED), p.line([(0.5, 5), (1.5, 15), (3.5, 38)], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((180 + 90 * k, 150), (200 + 90 * k, 150), color=colour, width=1), a.text(("Perch", "Trout")[k], 204 + 90 * k, 153)
            page.draw_line((180 + 90 * k, 164), (200 + 90 * k, 164), color=(GREEN, BLACK)[k], width=1), a.text(("Pike", "Eel")[k], 204 + 90 * k, 167)
    rows, _ = read(td, draw, (520, 300))
    assert len(rows) >= 12 and not any(r["series"] for r in rows), rows


def test_a_legend_in_a_row_in_the_plot(td):
    """Samples of one size at one height, each with its text at the same distance, are a legend, though no frame is around them. Years in a row are names too."""
    def draw(page):
        p = Plot(page, BOX, [], [0, 40, 80, 120], xlim=(0, 4))
        for j, text in enumerate(("Inn", "Main", "Elbe", "Oder")):
            p.bar(j + 0.4, 20 + 9 * j, 0.4, RED), p.bar(j + 0.8, 60 - 9 * j, 0.4, BLUE), p.text(text, p.X(j + 0.6), 252, "middle")
        for k, colour in enumerate((RED, BLUE)):
            page.draw_rect((180 + 70 * k, 40, 196 + 70 * k, 46), color=None, fill=colour), p.text(("Perch", "Trout")[k], 201 + 70 * k, 46, size=8)
    rows, _ = read(td, draw)
    assert {(r["colour"], r["series"]) for r in rows} == {("#ff0000", "Perch"), ("#0000ff", "Trout")} and len(rows) == 8, rows

    def years(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k, colour in enumerate((RED, BLUE, GREEN)):
            p.dots([(1 + k, 20), (3 + k, 60 - 9 * k), (5 + k / 2, 40)], colour)
            page.draw_circle((180 + 45 * k, 40), 3, color=None, fill=colour), p.text(str(2019 + k), 188 + 45 * k, 43)
    rows, _ = read(td, years)
    assert len(sure(rows)) == 9 and len(rows) == 12, rows


def test_hatched_bars_keep_their_colour(td):
    """A bar as wide as it is high, filled, then outlined: it has the colour of its filling. Hatching without the form it is cut to is no data."""
    def draw(page):
        p = Plot(page, BOX, [], [0, 40, 80], xlim=(0, 8))
        for j, h in enumerate((70, 30, 12.95, 50)):
            r = (p.X(2 * j + 0.8), p.Y(h), p.X(2 * j + 1.6), p.Y(0))
            page.draw_rect(r, color=None, fill=BLUE), page.draw_rect(r, color=BLACK, width=0.6)
            p.text("ABCD"[j], (r[0] + r[2]) / 2, 252, "middle")
        page.draw_line((0, 0), (0, 0))
        shape = page.new_shape()
        for k in range(9):
            shape.draw_line((36 + 18 * k, 180), (54 + 18 * k, 162))
        shape.finish(color=GREEN, width=1), shape.commit()
    rows, fig = read(td, draw)
    assert {(r["colour"], r["mark"]) for r in rows} == {("#0000ff", "bar")} and len(rows) == 4 and "pattern" in json.dumps(said(fig)), rows


def test_a_factor_with_an_offset(td):
    """matplotlib prints ×10^1+10^6 when it takes both out of the numbers: the values are then not what stands beside the ticks."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 0.2, 0.4, 0.6, 0.8, 1])
        p.line([(1, 0.2), (3, 0.7), (6, 0.5)])
        p.text("×10¹+10³", 60, 26)
    rows, _ = read(td, draw)
    assert not sure(rows), rows


def test_the_bins_of_a_histogram(td):
    """Bars that touch each other are bins: the CSV has the edges of each. Bars with gaps between them have none."""
    def draw(page, gap=0):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for lo, hi, n in ((0, 1, 10), (1, 2, 40), (2, 4, 60), (4, 7, 25)):
            p.bar((lo + hi) / 2, n, hi - lo - gap)
    rows, _ = read(td, draw)
    assert [(round(r["x_low"], 2), round(r["x_high"], 2)) for r in rows] == [(0, 1), (1, 2), (2, 4), (4, 7)], rows
    rows, _ = read(td, lambda page: draw(page, 0.3))
    assert len(rows) == 4 and not any(r["x_low"] for r in rows), rows

    def groups(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for j in (1, 3, 5, 7):
            p.bar(j - 0.4, 10 * j, 0.8), p.bar(j + 0.4, 70 - 5 * j, 0.8)
    rows, _ = read(td, groups)
    assert len(rows) == 8 and not any(r["x_low"] for r in rows) and all("side by side" in r["note"] for r in rows), rows


def test_powers_whose_exponent_is_as_large_as_the_number(td):
    """In small type 2^4 has a raised 4 of the size of the 2: the two are one number, not the numbers of two axes that meet."""
    def draw(page):
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(1, 6))
        for v in (2, 3, 4, 5):
            page.draw_line((p.X(v), 240), (p.X(v), 244), color=BLACK, width=0.8)
            p.text("2", p.X(v) - 1.4, 252, "middle", 5), p.text(str(v + 2), p.X(v), 250, size=5)
        p.dots([(2, 20), (3, 50), (5, 70)])
    rows, _ = read(td, draw)
    assert not [r for r in sure(rows) if r["x"] and r["x"] < 10 and round(r["x"]) in (4, 5, 7)], rows


def test_what_is_left_out_is_said(td):
    """A printed axis label that is not certain, and a line that runs out of its plot, are named in the JSON."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line([(1, 20), (3, 60), (5, 40), (7, 95)])
        p.text("Length of", 150, 266), p.text("the river", 250, 266)
    rows, fig = read(td, draw)
    text = json.dumps(fig)
    assert not any(r["x_label"] for r in rows) and "the label of the x axis could not be read" in text and "goes on outside the plot" in text, text[:1500]
    _, fig = read(td, lambda page: Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]).line(UP))
    assert "could not be read" not in json.dumps(fig)


def test_the_clip_of_a_line_beside_the_numbers(td):
    """1512.03385 Figure 6: a line is cut to a rectangle that starts a few points right of the axis and reaches from the top to the bottom. The rectangle is no second plot, and
    the legend names the lines."""
    def draw(page):
        p = Plot(page, BOX, [], [], xlim=(0, 8), ylim=(0, 80))
        for v in range(0, 9, 2):
            page.draw_line((p.X(v), 240), (p.X(v), 236), color=BLACK, width=0.8), page.draw_line((60, p.Y(10 * v)), (64, p.Y(10 * v)), color=BLACK, width=0.8)
            p.text(str(v), p.X(v), 245.5, "middle", 5), p.text(str(10 * v), 60, p.Y(10 * v) + 1, "end", 5)
        for pts, colour in ((UP[1:], "1 0 0"), ([(x, 85 - y) for x, y in UP[1:]], "0 0 1")):
            q = [(x, 300 - y) for x, y in p.at(pts)]
            append(page, f"q 66 59.4 331 210.6 re W n {colour} RG 1 w {q[0][0]} {q[0][1]} m " + " ".join(f"{x} {y} l" for x, y in q[1:]) + " S Q\n")
        page.draw_rect((290, 36, 380, 66), color=BLACK, fill=(1, 1, 1), width=0.5)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((296, 44 + 12 * k), (316, 44 + 12 * k), color=colour, width=1), p.text(("Perch", "Trout")[k], 321, 47 + 12 * k)
    rows, _ = read(td, draw)
    assert {(r["panel"], r["series"]) for r in rows} == {(1, "Perch"), (1, "Trout")}, rows


def test_a_note_under_a_legend(td):
    """A note in larger type that stands right under the last entry by chance is no second line of its name; a second line in the same type is."""
    def draw(page, size, off):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(MIDDLE), p.line([(x, 78 - y) for x, y in MIDDLE], BLUE)
        for k, colour in enumerate((RED, BLUE)):
            page.draw_line((296, 44 + 12 * k), (316, 44 + 12 * k), color=colour, width=1), p.text(("Perch", "Trout")[k], 321, 47 + 12 * k)
        p.text("n = 24", 321 + off, 69, size=size)
    rows, _ = read(td, lambda page: draw(page, 9, 0))
    assert {r["series"] for r in rows} == {"Perch", "Trout n = 24"}, rows
    rows, _ = read(td, lambda page: draw(page, 10, -0.7))
    assert "Trout n = 24" not in {r["series"] for r in rows} and len(rows) == 6, rows


def left_out(rows):
    """What the CSV itself says is missing from the panel."""
    return "; ".join(dict.fromkeys(r["panel_left_out"] for r in rows if r["panel_left_out"] and r["panel_left_out"] != "yes"))


def test_error_bars_in_both_directions(td):
    """error_xy-420342, error_xy-730082, error_x-410029: level error bars, with and without caps, give x_low and x_high, beside upright ones and alone. The legend shows its symbols
    with such bars around them, and they are named all the same."""
    spots = [(1, 20, 0.4, 0.9, 6), (3, 55, 0.7, 0.5, 9), (5, 35, 1.0, 0.6, 4), (7, 52, 0.3, 0.8, 11)]

    def draw(page, up=True, caps=True):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])

        def bars(x, y, lo, hi, dy, ink):
            page.draw_line((lo, y), (hi, y), color=ink, width=1)
            if up:
                page.draw_line((x, y - dy), (x, y + dy), color=ink, width=1)
            if caps:
                for e in (lo, hi):
                    page.draw_line((e, y - 3), (e, y + 3), color=ink, width=1)
                for e in (y - dy, y + dy) if up else ():
                    page.draw_line((x - 3, e), (x + 3, e), color=ink, width=1)
            page.draw_circle((x, y), 2, color=None, fill=ink)
        for k, ink in enumerate((RED, BLUE)):
            for x, y, a, b, c in spots:
                bars(p.X(x), p.Y(y + 9 * k), p.X(x - a), p.X(x + b), 210 / 80 * c, ink)
            bars(110 + 90 * k, 16, 106 + 90 * k, 114 + 90 * k, 4, ink), p.text(("Perch", "Trout")[k], 122 + 90 * k, 19)
    for up in (True, False):
        for caps in (True, False):
            rows, _ = read(td, lambda page: draw(page, up, caps))
            got = sorted((r["series"] or "" if caps else "", r["x"], r["x_low"], r["x_high"], r["y"], r["y_low"]) for r in sure(rows) if r["x_low"])
            want = sorted((n if caps else "", x, x - a, x + b, y + 9 * k, y + 9 * k - c if up else None) for k, n in enumerate(("Perch", "Trout")) for x, y, a, b, c in spots)
            assert len(got) == 8 and all((not caps or g[0] == w[0]) and all(p is q is None or close(p, q) for p, q in zip(g[1:], w[1:])) for g, w in zip(got, want)), (up, caps, got, want)


def test_a_single_point_with_its_bar(td):
    """vertical_interval_without_connecting_line: one mark, one upright or level stroke through it. A stroke that fits two ways is named at the point."""
    def draw(page, level):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        x, y = p.X(4), p.Y(40)
        page.draw_line((x - 40, y) if level else (x, y - 40), (x + 40, y) if level else (x, y + 40), color=BLUE, width=1)
        page.draw_circle((x, y), 2, color=BLUE, fill=BLUE)
    for level in (False, True):
        (r,), _ = read(td, lambda page: draw(page, level))
        lo, hi, half = (r["x_low"], r["x_high"], 40 / 42.5) if level else (r["y_low"], r["y_high"], 40 / 210 * 80)
        assert close(lo, (4 if level else 40) - half) and close(hi, (4 if level else 40) + half), r

    def two(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.dots([(1, 20), (3, 50), (5, 30), (7, 60)], BLUE)
        page.draw_line((p.X(3), p.Y(35)), (p.X(3), p.Y(65)), color=BLUE, width=1)
    rows, _ = read(td, two)
    assert [bool("upright stroke runs through" in r["note"]) for r in rows] == [r["x"] and abs(r["x"] - 3) < 0.1 for r in rows], rows


def test_boxes_of_a_box_plot_are_named_with_their_places(td):
    """box-410001, box-410079: every box is counted and named with its category in the CSV itself, whether it is filled, outlined or a square, and no part of it is data."""
    def draw(page, kind):
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 8))
        for k, (q1, med, q3) in enumerate(((20, 27, 40), (30, 34, 45), (25, 30.5, 36.4))):
            x = p.X(1.5 + 2.5 * k)
            r = (x - 15, p.Y(q3), x + 15, p.Y(q1))
            if kind == "polyline":
                page.draw_polyline([(r[0], r[1]), (r[0], r[3]), (r[2], r[3]), (r[2], r[1]), (r[0], r[1])], fill=(.3, .4, .8), color=None)
            else:
                page.draw_rect(r, color=BLACK, fill=(.3, .4, .8) if kind == "filled" else None, width=1)
            page.draw_line((r[0], p.Y(med)), (r[2], p.Y(med)), color=RED, width=1)
            for a, b in ((q1, q1 - 10), (q3, q3 + 12)):
                page.draw_line((x, p.Y(a)), (x, p.Y(b)), color=BLACK, width=1), page.draw_line((x - 7, p.Y(b)), (x + 7, p.Y(b)), color=BLACK, width=1)
            p.dots([(1.5 + 2.5 * k, 70)], RED, 2), p.text(("Inn", "Main", "Elbe")[k], x, 253, "middle")
    for kind in ("filled", "open", "polyline"):
        rows, fig = read(td, lambda page: draw(page, kind))
        assert len(rows) == 3 and all(close(r["y"], 70) for r in rows) and "3 boxes of a box plot (at Inn, Main, Elbe): the median, the quartiles and the whiskers are not measured" in left_out(rows), (kind, rows)
        assert "stroke" not in left_out(rows) and "rectangle" not in left_out(rows), left_out(rows)
        assert "NOT IN THESE VALUES: 3 boxes" in chart_values.text(fig, "a.csv", "a.json")

    def bars(page):                                      # bars with error bars are no boxes
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 8))
        for k, h in enumerate((30, 55, 42)):
            p.bar(1.5 + 2.5 * k, h, 1), page.draw_line((p.X(1.5 + 2.5 * k), p.Y(h - 6)), (p.X(1.5 + 2.5 * k), p.Y(h + 6)), color=BLACK, width=1), p.text("abc"[k], p.X(1.5 + 2.5 * k), 253, "middle")
    def band(page):                                      # 2611.34798 Figure 5d: the ground of a small plot, a grey level line and a dashed upright one through its middle
        small = (60, 30, 140, 90)
        p = Plot(page, small, [0, 4, 8], [0, 40, 80])
        page.draw_rect(small, color=None, fill=(1, 1, 1))
        up, low = [(x, 50 + x) for x in range(1, 8)], [(x, 50 - x * x / 3) for x in range(7, 0, -1)]
        page.draw_polyline(p.at(up[:4] + low[3:] + up[:1]), color=None, fill=(1, .8, .8)), page.draw_line((60, p.Y(50)), (140, p.Y(50)), color=(.8, .8, .8), width=.5)
        page.draw_line((p.X(4), 30), (p.X(4), 90), color=(.4, .4, .4), dashes="[3 2] 0", width=.5), p.line([(1, 48), (4, 52)], RED)
    rows, _ = read(td, band)
    assert "box" not in left_out(rows) and any(r["mark"] == "reference line" and close(r["x"], 4) for r in rows if r["x"]), rows
    rows, _ = read(td, bars)
    assert [round(r["y"]) for r in rows] == [30, 55, 42] and all(close(r["y_high"], r["y"] + 6) for r in rows) and "box" not in left_out(rows), rows


def test_a_line_with_a_gap_keeps_its_short_pieces(td):
    """missing-410090, missing-950168, shallow_segment_before_gap: the pieces of one path before and after a gap are data, however short or level they are."""
    for pieces in ([[(0.2, 30), (0.5, 33)], [(2, 40), (3, 20), (5, 60), (7, 50)]], [[(0.2, 30), (0.3, 31)], [(2, 40), (3, 20), (5, 60), (7, 50)]],
                   [[(1, 40), (1.6, 40.15)], [(5, 20), (6, 60)]], [[(1, 20), (3, 50), (5, 30)], [(7, 40), (7.3, 44)]]):
        def draw(page):
            p, path = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]), page.new_shape()
            for q in pieces:
                for a, b in zip(p.at(q), p.at(q[1:])):
                    path.draw_line(a, b)
            path.finish(color=BLUE, width=1, closePath=False), path.commit()
        rows, _ = read(td, draw)
        want = [q for piece in pieces for q in piece]
        assert len(sure(rows)) == len(want) and all(close(r["x"], x) and close(r["y"], y) for r, (x, y) in zip(rows, want)), (want, rows)


def test_bars_painted_through_their_own_form(td):
    """clipped_fill_survives, short_bar_keeps_endpoint: a rectangle that is painted through a clip is as large as what can be seen of it."""
    def draw(page):
        Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 8))
        p = Plot.__new__(Plot)
        p.page, p.box, p.xlim, p.ylim, p.xlog, p.ylog = page, BOX, (0, 8), (0, 80), False, False
        for k, h in enumerate((40, 5, 60)):
            x0, x1, y = p.X(1 + 2.5 * k), p.X(1.4 + 2.5 * k), p.Y(h)
            append(page, f"q {x0} 60 {x1 - x0} {240 - y} re W n 0 0 1 rg {x0} {300 - 255} {x1 - x0} {255 - y} re f Q\n")
            page.insert_text(((x0 + x1) / 2 - 3, 253), "ABC"[k], fontsize=9)
    rows, _ = read(td, draw)
    assert [(r["mark"], r["category"]) for r in rows] == [("bar", c) for c in "ABC"] and all(close(r["y"], v) and close(r["baseline"], 0) for r, v in zip(rows, (40, 5, 60))), rows


def test_the_axes_of_an_inset_are_no_data(td):
    """inset: the axis lines and tick marks of the small plot are no line, no error bar and no reference line of the plot around it."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        Plot(page, (240, 60, 380, 130), [10, 15, 20], [10, 15, 20]).dots([(15, 15)], BLUE)
        p.dots([(1, 20), (2, 30), (3, 25)], RED)
    rows, _ = read(td, draw)
    assert sorted((r["mark"], round(r["x"]), round(r["y"])) for r in rows) == [("marker (circle)", 1, 20), ("marker (circle)", 2, 30), ("marker (circle)", 3, 25), ("marker (circle)", 15, 15)], rows
    assert not any(r["y_low"] or r["x_low"] for r in rows), rows


def test_whiskers_are_no_shafts_and_letters_name_a_plot(td):
    """opposing_triangles_with_whiskers_survive: triangles of two series with short level bars are points. lower_panel_title: the printed (b) is the name of its plot."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y, d, ink in ((2, 20, -1, BLUE), (6, 60, 1, RED)):
            a, b = p.X(x), p.Y(y)
            page.draw_line((a - 2.8, b), (a + 2.8, b), color=ink)
            page.draw_polyline([(a, b + 2 * d), (a + 2, b - 2 * d), (a - 2, b - 2 * d), (a, b + 2 * d)], color=ink, fill=ink, closePath=True)
        page.draw_circle((p.X(4), p.Y(40)), 2, color=BLUE, fill=BLUE), p.text("(b)", 62, 24)
    rows, _ = read(td, draw)
    assert sorted(round(r["x"]) for r in rows) == [2, 4, 6] and {r["panel_name"] for r in rows} == {"(b)"}, rows


def test_why_a_scale_was_not_read(td):
    """rotated_label_snaps_to_marker, offset-410014: slanted numbers are named as slanted, and an offset keeps its raised digits: ×10¹+10⁶ is not ×101+106."""
    def slanted(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [], ylim=(0, 80))
        for v in (0, 40, 80):
            page.draw_line((56, p.Y(v)), (60, p.Y(v)), color=BLACK, width=0.8)
            at = pymupdf.Point(36, p.Y(v) + 11)
            page.insert_text(at, f"{v}.0", fontsize=9, morph=(at, pymupdf.Matrix(35)))
        p.dots([(2, 20), (4, 60)])
    _, fig = read(td, slanted)
    why = json.dumps(fig["panels_without_values"])
    assert "slanted" in why and "40.0" in why and "no y scale is printed" not in why, why

    def offset(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 0.2, 0.4, 0.6, 0.8, 1])
        p.line([(1, 0.2), (3, 0.7), (6, 0.5)])
        ops = "BT /helv 9 Tf 60 274 Td (\\32710) Tj /helv 6 Tf 4 Ts (1) Tj /helv 9 Tf 0 Ts (+10) Tj /helv 6 Tf 4 Ts (6) Tj ET\n"
        page.insert_text((200, 290), " ", fontname="helv", fontsize=9), append(page, ops)
    rows, fig = read(td, offset)
    text = json.dumps(fig, ensure_ascii=False)
    assert not rows and "×10^{1}+10^{6}" in text and "×101+106" not in text, text[:900]

    def one(page):                                       # 2611.34867 Figure 3
        p = Plot(page, BOX, [0, 4, 8], [0, 20, 40, 60, 80], xnums=["", "20", ""])
        p.line([(1, 20), (3, 70), (6, 50)])
    rows, fig = read(td, one)
    assert not rows and "only one number (20) is printed at its x axis" in json.dumps(fig), fig


def test_the_csv_says_what_is_missing(td):
    """A reader of the CSV sees that names are missing, which names the legend has, and that something was drawn and not measured, without opening the JSON."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP), p.line([(x, 85 - y) for x, y in UP], RED)
        for k, name in enumerate(("Perch", "Trout")):
            page.draw_line((80, 45 + 14 * k), (100, 45 + 14 * k), color=RED, width=1), p.text(name, 106, 48 + 14 * k)
        page.draw_polyline([(300, 100), (340, 90), (350, 130), (300, 100)], color=GREEN, width=1, closePath=True)
    rows, fig = read(td, draw)
    first = [r for k, r in enumerate(rows) if k == 0 or r["panel_left_out"] != "yes"]
    assert first and all("Perch, Trout" in r["panel_left_out"] and "closed outline" in r["panel_left_out"] for r in first) and all(r["panel_left_out"] for r in rows), rows
    assert "panel_left_out" in chart_values.as_csv(fig).split("\n")[0] and "Perch, Trout" in chart_values.as_csv(fig) and "Perch, Trout" in chart_values.text(fig, "a.csv", "a.json")
    rows, _ = read(td, lambda page: Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]).line(UP))
    assert {r["panel_left_out"] for r in rows} == {"no label was found at the x and the y axis", "yes"}, rows          # nothing else is missing
    page_ = lambda page: (Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]).line(UP), page.insert_text((215, 275), "Weeks", fontsize=9), page.insert_text(pymupdf.Point(38, 150), "Fish", fontsize=9, rotate=90))
    rows, _ = read(td, page_)
    assert not any(r["panel_left_out"] for r in rows) and rows[0]["x_label"] == "Weeks" and rows[0]["y_label"] == "Fish", rows

    def blue(page):                                     # the colour beside a text, where it is there once: the reader can find the series
        draw(page), page.draw_line((80, 73), (100, 73), color=BLUE, width=1), page.insert_text((106, 76), "Pike", fontsize=9)
    rows, _ = read(td, blue)
    assert "the legend has: Perch, Trout, Pike beside #0000ff)" in rows[0]["panel_left_out"], rows[0]


def test_hatching_tells_series_apart(td):
    """grouped-410006, stacked-410023, grouped-730136: bars of one colour that differ only in their hatching get the names of the legend's samples, and their categories."""
    tiles = {"P1": "", "P2": "0 0 m 72 72 l S", "P3": "0 0 m 72 72 l S 0 72 m 72 0 l S"}

    def draw(page, stacked):
        p, doc = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 4)), page.parent
        refs = {}
        for name, strokes in tiles.items():
            refs[name] = doc.get_new_xref()
            doc.update_object(refs[name], "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 72 72]/XStep 72/YStep 72/Resources<<>>>>")
            doc.update_stream(refs[name], f"0 0 1 rg 0 0 72 72 re f 0 0 0 RG 1 w {strokes}".encode())
        for k in range(4):
            p.text("ABCD"[k], p.X(k + 0.5), 253, "middle")
        for j, name in enumerate(("Train", "Test", "Holdout")):
            page.insert_text((100 + 80 * j, 46), name, fontsize=8)
        kind, res = doc.xref_get_key(page.xref, "Resources")
        where, key = (int(res.split()[0]), "Pattern") if kind == "xref" else (page.xref, "Resources/Pattern")
        doc.xref_set_key(where, key, "<<" + "".join(f"/{n} {x} 0 R" for n, x in refs.items()) + ">>")
        for j, name in enumerate(tiles):
            paint = "0 0 1 rg" if name == "P1" else f"/Pattern cs /{name} scn"
            append(page, f"{paint} {80 + 80 * j} 254 16 6 re f")
            for k in range(4):
                h, lo = 10 + 4 * j + 3 * k, sum(10 + 4 * i + 3 * k for i in range(j)) if stacked else 0
                x0, w = p.X(k + (0.2 if stacked else 0.2 + 0.2 * j)), 340 / 4 * (0.6 if stacked else 0.2)
                append(page, f"{paint} {x0} {300 - p.Y(lo)} {w} {p.Y(lo) - p.Y(lo + h)} re f")
    for stacked in (False, True):
        rows, _ = read(td, lambda page: draw(page, stacked))
        got = sorted((r["series"], r["category"], round(r["y"] - r["baseline"])) for r in rows)
        assert got == sorted((n, "ABCD"[k], 10 + 4 * j + 3 * k) for j, n in enumerate(("Train", "Test", "Holdout")) for k in range(4)) and {r["colour"] for r in rows} == {"#0000ff"}, (stacked, got)


def test_the_frame_of_a_figure_is_no_legend(td):
    """Two points of m200000 (seed 200000 of random_charts.py) were lost: the rectangle around the whole figure was taken for the frame of its legend, and points left of
    the words of the legend for its symbols."""
    colours = ((RED, BLUE, GREEN, BLACK), ((1, 0.6, 0), (0.6, 0, 1), (0, 0.6, 1), (0.6, 0.6, 0)))          # each plot has its own
    data = [[(1.03, 43.5), (3, 50), (5, 30), (7, 60)], [(1.03, 32), (4, 70), (6, 15), (7.5, 20)], [(3, 20), (4, 40), (6, 55)], [(2.5, 10), (5, 60), (7, 35)]]

    def draw(page):
        page.draw_rect((2, 2, 798, 118), color=None, fill=(1, 1, 1))
        for left, inks in zip((0, 390), colours):                                       # two plots, each with its legend
            p = Plot(page, (60 + left, 8, 400 + left, 98), [0, 2, 4, 6, 8], [0, 40, 80])
            for q, ink in zip(data, inks):                          # cut to the plot, as matplotlib does it; the symbols of the legend are not
                for x, y in p.at(q):
                    append(page, f"q {60 + left} 22 340 90 re W n {ink[0]} {ink[1]} {ink[2]} rg {x - 2} {120 - y - 2} m {x + 2} {120 - y - 2} l {x} {120 - y + 2} l h f Q\n")
            for k, (name, ink) in enumerate(zip(("Perch", "Trout", "Pike", "Eel"), inks)):
                page.draw_circle((96 + left, 36 + 13 * k), 2, color=None, fill=ink), p.text(name, 112 + left, 39 + 13 * k)
    rows, _ = read(td, draw, (800, 120))
    have = {(r["panel"], r["colour"], round(r["x"], 2)) for r in rows if "triangle" in r["mark"]}
    assert have == {(k, "#%02x%02x%02x" % tuple(round(255 * v) for v in ink), x) for k, inks in enumerate(colours, 1) for q, ink in zip(data, inks) for x, _ in q}, rows


def test_plain_numbers_on_a_logarithmic_axis(td):
    """The numbers 2 to 7 on an axis whose marks stand as a logarithm has them, and evenly: from the drawing to the values of the CSV."""
    def draw(page, log):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [2, 3, 4, 5, 6, 7], ylog=log)
        p.line([(1, 2.5), (3, 6.5), (6, 14 ** 0.5)])
    for log in (True, False):
        rows, fig = read(td, lambda page: draw(page, log))
        assert [round(r["y"], 3) for r in rows] == [2.5, 6.5, 3.742] and fig["panels"][0]["measurements"][0]["axes"]["y"]["scale"] == ("log10" if log else "linear"), (log, rows)


def test_square_marks_among_error_bars_are_no_boxes(td):
    """Square marks of one series between the bars and caps of others, all as wide as a mark, are points: no box of a box plot, and none of them is lost."""
    series = ((RED, 5, 3, "circle"), (BLUE, 0, 9, "square"), (GREEN, -6, 6, "circle"))          # points above the squares, half length of the bars

    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k in range(1, 8):
            for ink, up, e, mark in series:              # the bar of the red point ends at the top of the square, and a cap of the green one crosses its middle
                x, y = p.X(k), p.Y(30 + 5 * k % 17) - up
                for d in (-e, e):                        # pgfplots draws each half on its own
                    page.draw_line((x, y), (x, y + d), color=ink, width=0.4), page.draw_line((x - 2, y + d), (x + 2, y + d), color=ink, width=0.4)
                page.draw_rect((x - 2, y - 2, x + 2, y + 2), color=ink, fill=ink, width=0.4) if mark == "square" else page.draw_circle((x, y), 2, color=ink, fill=ink)
    rows, _ = read(td, draw)
    assert "box" not in left_out(rows) and len(rows) == 21, (left_out(rows), len(rows))
    half = dict(zip(("#ff0000", "#0000ff"), (3, 9)))
    assert all(close(r["y"] - r["y_low"], half.get(r["colour"], 6) * 80 / 210, 0.02) for r in sure(rows)) and len(sure(rows)) == 21, rows


def test_a_legend_beside_a_map_and_words_in_pieces(td):
    """2611.34798 Figure 2: a bar chart with a legend beside a map of thousands of small shapes, and words that the program wrote in pieces, a new one after each kerned pair."""
    font = pymupdf.Font("helv")

    def pieces(page, x, y, *parts):                     # each piece starts at the end of the one before it, pulled back as the pair is kerned
        for text, back in parts:
            page.insert_text((x - 9 * back, y), text, fontsize=9)
            x += font.text_length(text, 9) - 9 * back

    def draw(page):
        for k in range(4200):
            page.draw_rect((410 + k % 70 * 3, 30 + k // 70 * 3, 412.4 + k % 70 * 3, 32.4 + k // 70 * 3), color=None, fill=(0.9, 0.5 * (k % 3) / 3, 0.2))
        p = Plot(page, (60, 30, 380, 240), [0, 1], [0, 20, 40, 60, 80], xnums=["", ""])
        for k, (ink, h) in enumerate(((RED, 30), (BLUE, 45), (RED, 52), (BLUE, 25))):
            x = 100 + 28 * k + 90 * (k // 2)
            page.draw_rect((x, p.Y(h), x + 28, p.Y(0)), color=None, fill=ink)
        for ink, y in ((RED, 40), (BLUE, 54)):
            page.draw_rect((290, y, 306, y + 6), color=None, fill=ink)
        pieces(page, 312, 46.5, ("SCA", 0), ("T", 0.074), ("TER", 0)), pieces(page, 312, 60.5, ("P", 0), ("AND", 0.074), ("A", 0))
        pieces(page, 200, 275, ("Group", 0), ("A", -0.4))         # two texts with a space between them are not one word
    rows, _ = read(td, draw, (640, 300))
    assert sorted((r["series"], round(r["y"])) for r in rows if r["mark"] == "bar") == [("PANDA", 25), ("PANDA", 45), ("SCATTER", 30), ("SCATTER", 52)], rows


def test_points_with_names_in_them_and_arrows_between_them(td):
    """2611.34624 Figure 2: circles with h0, h1 … in them are the data, and the heads of the curved arrows between them are not. 2001.08361 Figure 19: among the lines of a plot, one
    with two points only, and short, is data too, with a note."""
    pts = [(7, 8), (4.5, 25), (3, 60), (1.5, 40), (2.2, 70)]

    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        at = p.at(pts)
        for a, b in zip(at, at[1:]):
            n = math.dist(a, b)
            u, v = ((b[0] - a[0]) / n, (b[1] - a[1]) / n), (-(b[1] - a[1]) / n, (b[0] - a[0]) / n)
            tip = (b[0] - 14 * u[0], b[1] - 14 * u[1])
            foot = (tip[0] - 8 * u[0], tip[1] - 8 * u[1])
            page.draw_bezier(a, (a[0] + n * u[0] / 3 + 6 * v[0], a[1] + n * u[1] / 3 + 6 * v[1]), (a[0] + n * u[0] / 2 + 6 * v[0], a[1] + n * u[1] / 2 + 6 * v[1]), tip, color=BLACK, width=1.5)
            page.draw_polyline([tip, (foot[0] + 4 * v[0], foot[1] + 4 * v[1]), (foot[0] - 4 * v[0], foot[1] - 4 * v[1])], color=None, fill=BLACK, closePath=True)
        for k, (x, y) in enumerate(at):
            page.draw_circle((x, y), 12, color=BLUE if k % 2 else RED, fill=(1, 1, 1), width=2), p.text(f"h{k}", x, y + 3, "middle")
    rows, _ = read(td, draw)
    assert sorted((round(r["x"], 2), round(r["y"], 1)) for r in rows) == sorted((x, float(y)) for x, y in pts), rows
    assert all(re.search(r'a circle with "h\d" in it', r["note"]) for r in rows), rows

    def short(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for q, ink in (([(1, 70), (2, 40), (4, 25), (7, 20)], RED), ([(2, 72), (3, 50), (5, 35), (7, 30)], BLUE), ([(6, 60), (7, 50)], GREEN)):
            append(page, f"q 60 60 340 210 re W n {ink[0]} {ink[1]} {ink[2]} RG 1 w " + " ".join(f"{x} {300 - y} {'l' if k else 'm'}" for k, (x, y) in enumerate(p.at(q))) + " S Q\n")
    rows, _ = read(td, short)
    two = [r for r in rows if close(r["y"], 60) or close(r["y"], 50, 0.05) and close(r["x"], 7)]
    assert len(rows) == 10 and len(two) == 2 and all("a series of two points, or a line that leads to something" in r["note"] for r in two), rows


def test_contour_lines_and_their_short_pieces(td):
    """2611.34867 Figure U1: the lines of a map are cut where their numbers stand. A piece of three points is a part of the line, and white lines are named as left out."""
    up, piece = [(6, 80), (6.2, 60), (6.5, 45), (6.9, 32), (7.1, 28)], [(7.4, 12), (7.42, 10), (7.45, 8)]

    def draw(page):
        page.draw_rect(BOX, color=None, fill=(0, 0.1, 0.4))
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for ink, pieces in (((1, 1, 1), [[(1, 80), (1.1, 60), (1.2, 0)]]), (BLACK, [up, piece])):
            path = " ".join(f"{x} {300 - y} {'l' if k else 'm'}" for q in pieces for k, (x, y) in enumerate(p.at(q)))
            append(page, f"q 60 60 340 210 re W n {ink[0]} {ink[1]} {ink[2]} RG 1.5 w {path} S Q\n")
    rows, fig = read(td, draw)
    said = left_out(rows) + json.dumps([fig.get("panels_without_values"), fig.get("drawn_but_not_measured")])
    assert "1 white line on a dark ground or an image" in said, said
    assert [(round(r["x"], 2), round(r["y"], 1)) for r in rows if r["mark"] == "line"] == up + piece, rows


def test_labels_that_start_at_the_edge_of_the_page(td):
    """2611.34867 Figure F.1: a page trimmed close to its tick labels. −14 is whole when its minus is on the page; 14 that starts there can have lost a sign."""
    def edge(first, at):
        def go(page):
            p = Plot(page, (24, 30, 364, 240), [0, 2, 4, 6, 8], [-14, -12, -10, -8], ynums=[""] * 4)
            for v in (-14, -12, -10, -8):
                page.insert_text((at if v < -9 else at + 5, p.Y(v) + 3), f"{first}{-v}", fontsize=9)
            p.line([(1, -13), (3, -9), (5, -11)], RED)
        return go
    rows, _ = read(td, edge("-", 0.4), (400, 280))
    assert [round(r["y"], 1) for r in rows] == [-13, -9, -11], rows

    def small(values):
        def go(page):
            p = Plot(page, (24, 30, 364, 240), [0, 2, 4, 6, 8], [0.46, 0.5, 0.54, 0.58], ynums=[""] * 4)
            for v, printed in zip((0.46, 0.5, 0.54, 0.58), values):
                page.insert_text((0.4, p.Y(v) + 3), printed, fontsize=9)
            p.line([(1, 0.47), (3, 0.57), (5, 0.52)], RED)
        return go
    rows, _ = read(td, small(["0.46", "0.50", "0.54", "0.58"]), (400, 280))          # 2611.34867 Figure 5
    assert [round(r["y"], 2) for r in rows] == [0.47, 0.57, 0.52], rows
    rows, fig = read(td, small(["0.58", "0.54", "0.50", "0.46"]), (400, 280))         # falling: −0.58 to −0.46 can have lost its signs
    assert not rows and "cut off" in json.dumps(fig["panels_without_values"]), rows
    for first, at in (("", 0.4), ("-", -1.5)):
        rows, fig = read(td, edge(first, at), (400, 280))
        assert not rows and "a part of its tick labels is cut off" in json.dumps(fig["panels_without_values"]), (first, at, rows)


def test_bars_without_height_are_zeros(td):
    """2612.07908 Figure 2f: where the count is 0 the bar is drawn without any height. It has the colour and the width of its series and lies on the axis: its value is 0."""
    def draw(page):
        p = Plot(page, BOX, [], [0, 20, 40, 60], xlim=(0, 8))
        for k, (red, blue) in enumerate(((39, 50), (0, 0), (56, 50))):
            for j, (v, ink) in enumerate(((red, RED), (blue, BLUE))):
                x0, x1 = p.X(0.6 + 2.5 * k + j), p.X(1.5 + 2.5 * k + j)
                append(page, f"{ink[0]} {ink[1]} {ink[2]} rg {x0} {300 - p.Y(0)} {x1 - x0} {p.Y(0) - p.Y(v)} re f\n")
        append(page, f"0 0.6 0 rg {p.X(7.6)} {300 - p.Y(0)} 3 0 re f\n")          # in no colour of the bars: not known
    rows, _ = read(td, draw)
    assert sorted((r["colour"], round(r["y"])) for r in rows if r["mark"] == "bar") == [("#0000ff", 0), ("#0000ff", 50), ("#0000ff", 50), ("#ff0000", 0), ("#ff0000", 39), ("#ff0000", 56)], rows
    assert all(abs(r["y"]) < 1e-5 for r in rows if round(r["y"]) == 0), rows

    def thin(page):                                      # one point of the page is 0.002: a bar of 0.00008 is 0.04 points high, and no zero
        p = Plot(page, BOX, [], [-0.1, 0, 0.1, 0.2, 0.3], xlim=(0, 8))
        page.draw_line((60, p.Y(0)), (400, p.Y(0)), color=BLACK, width=0.5)
        for k, v in enumerate((0.3, 0.00008, 0, -0.00008, 0.2, None)):
            x0, x1 = p.X(0.4 + 1.2 * k), p.X(1.3 + 1.2 * k)
            if v is not None:
                append(page, f"1 0 0 rg {x0} {300 - p.Y(0):.6f} {x1 - x0} {p.Y(0) - p.Y(v):.6f} re f\n")
    rows, fig = read(td, thin)
    bars = [r for r in rows if r["mark"] == "bar"]
    assert len(bars) == 5 and all(abs(r["y"] - v) < 2e-6 and abs(r["baseline"]) < 2e-6 for r, v in zip(bars, (0.3, 0.00008, 0, -0.00008, 0.2))), bars
    line = [l.split(",") for l in chart_values.as_csv(fig).split("\n")]
    y = [float(l[line[0].index("y")]) for l in line[1:] if len(l) > 5 and l[line[0].index("mark")] == "bar"]
    assert abs(y[1] - 0.00008) < 2e-6 and abs(y[2]) < 2e-6 and abs(y[3] + 0.00008) < 2e-6, y


def test_marks_that_were_lost_without_a_word(td):
    """Found by random_charts.py once it asked what the CSV says about each missing mark: gnuplot's filled circles of two arcs, squares with caps as wide as they are, open marks with
    a text printed over a few of them, and a bar as high as the plot. All of them are data."""
    pts = [(1, 20), (2, 35), (3, 30), (4, 55), (5, 50), (6, 65), (7, 60)]

    def circles(page):
        p, k, q = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]), 3 * 4 / 3, 300
        for x, y in p.at(pts):
            y = q - y
            append(page, f"q 1 0 0 rg 1 0 0 RG 1 w {x + 3} {y} m {x + 3} {y - k} {x - 3} {y - k} {x - 3} {y} c {x - 3} {y + k} {x + 3} {y + k} {x + 3} {y} c B Q\n")
    rows, _ = read(td, circles)
    assert [(round(r["x"], 2), round(r["y"], 1)) for r in rows] == pts and all("circle" in r["mark"] for r in rows), rows

    def squares(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k, (x, y) in enumerate(p.at(pts)):
            page.draw_line((x, y - 9), (x, y + 9), color=BLUE, width=0.5)
            for v in (y - 9, y - 2 * (k < 3), y + 9):  # gnuplot draws a stroke through the middle, and the caps of other points cross three of the squares
                page.draw_line((x - 3, v), (x + 3, v), color=BLUE, width=0.5)
            page.draw_rect((x - 3, y - 3, x + 3, y + 3), color=BLUE, fill=BLUE, width=0.5)
    rows, _ = read(td, squares)
    assert "box" not in left_out(rows) and [(round(r["x"], 2), round(r["y"], 1)) for r in rows if "square" in r["mark"]] == pts, rows

    def text_over(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for x, y in p.at(pts):
            page.draw_polyline([(x - 5, y), (x, y - 5), (x + 5, y), (x, y + 5)], color=BLACK, fill=(1, 1, 1), closePath=True)
        x, y = p.at(pts)[2]
        p.text("R", x, y + 3, "middle")
    rows, _ = read(td, text_over)
    assert [(round(r["x"], 2), round(r["y"], 1)) for r in rows] == pts, rows

    def bars(page):
        p = Plot(page, BOX, [], [0, 20, 40, 60, 80], xlim=(0, 8))
        for k, v in enumerate((30, 80, 55, 20)):
            page.draw_rect((p.X(0.5 + 2 * k), p.Y(v), p.X(1.5 + 2 * k), p.Y(0)), color=BLACK, fill=(1, 0.5, 0), width=0.5), p.text("ABCD"[k], p.X(1 + 2 * k), 253, "middle")
    rows, _ = read(td, bars)
    assert [(r["category"], round(r["y"])) for r in rows if r["mark"] == "bar"] == [("A", 30), ("B", 80), ("C", 55), ("D", 20)], rows


def test_a_plot_that_was_not_found_is_named(td):
    """A plot without numbers and frame beside one that has them: its line and its marks are not measured, and the CSV of the figure says that something stands there."""
    def draw(page):
        Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]).line(UP)
        page.draw_polyline([(460 + 12 * k, 150 + 40 * math.sin(k)) for k in range(12)], color=BLUE, width=1)
        for k in range(9):
            page.draw_circle((470 + 13 * k, 60 + 7 * (k % 3)), 2.5, color=None, fill=RED)
    rows, _ = read(td, draw, (640, 300))
    assert "1 line and 9 marks stand outside the plots that were found" in rows[0]["panel_left_out"], rows[0]
    rows, _ = read(td, lambda page: Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80]).line(UP), (640, 300))
    assert rows[0]["panel_left_out"] in ("no label was found at the x and the y axis", "no series has a name: no legend was found; no label was found at the x and the y axis"), rows[0]          # and nothing else


def test_highlighted_points_that_are_not_clipped(td):
    """2611.34798 Figure 2: three black rings around points of a cloud are drawn without the clip of the cloud. They are given, with a note, and not only counted."""
    rings = [(1.5, 60), (4, 30), (6.5, 70)]

    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for k, (x, y) in enumerate(p.at([(0.5 + 0.18 * k, 20 + 7 * (k * 5 % 8)) for k in range(40)])):
            append(page, f"q 60 60 340 210 re W n 1 0 0 rg {x - 2} {300 - y - 2} m {x + 2} {300 - y - 2} l {x} {300 - y + 2} l h f Q\n")
        for x, y in p.at(rings):
            page.draw_circle((x, y), 4, color=BLACK, width=1)
    rows, _ = read(td, draw)
    got = [r for r in rows if "circle" in r["mark"]]
    assert [(round(r["x"], 2), round(r["y"], 1)) for r in got] == rings and all("not cut to the plot area" in r["note"] for r in got), rows


def test_slanted_categories_and_level_axis_labels(td):
    """2611.34798 Figure 2: slanted words end at the tick marks of the groups. 2611.34722 Figure 1: the label of the y axis is printed level, in three lines, beside the axis."""
    names = ["prop.", "PCC_spot", "cos", "spat_pcc"]

    def draw(words, shift=0):
        def go(page):
            p = Plot(page, BOX, [], [0, 0.2, 0.4, 0.6, 0.8], xlim=(0, 8))
            for k, word in enumerate(words):
                x = p.X(1 + 2 * k)
                page.draw_line((x, 240), (x, 244), color=BLACK, width=0.8)
                for j, ink in enumerate((RED, BLUE)):
                    page.draw_rect((x - 24 + 24 * j, p.Y(0.2 + 0.1 * k + 0.05 * j), x + 24 * j, p.Y(0)), color=None, fill=ink)
                w = pymupdf.get_text_length(word, fontsize=9)
                at = pymupdf.Point(x - w * math.cos(math.radians(30)) + shift * k, 249 + w / 2)
                page.insert_text(at, word, fontsize=9, morph=(at, pymupdf.Matrix(30)))
            page.draw_line((60.4, 30), (60.4, 244), color=BLACK, width=0.8)             # the axis line goes on below the plot and looks like a tick mark
            for k, line in enumerate(("Supply", "Shock", "(%)")):
                page.insert_text((34 - pymupdf.get_text_length(line, fontname="hebo", fontsize=9), 126 + 12 * k), line, fontname="hebo", fontsize=9)
        return go
    rows, _ = read(td, draw(names))
    assert [r["category"] for r in sorted(rows, key=lambda r: r["y"])] == [n for n in names for _ in (0, 1)] and {r["y_label"] for r in rows} == {"Supply Shock (%)"}, rows
    rows, _ = read(td, draw(names, shift=12))                   # the words drift away from the marks: whose they are is not known
    assert not any(r["category"] for r in rows) and all("which category" in r["note"] for r in rows), rows


def test_a_line_that_leaves_the_plot_is_broken_there(td):
    """2611.31334 Figure 10: a line goes out of the plot and comes back 80 points further on. The two points around the gap are not joined in the picture, and the CSV must not let
    a reader join them. A line that only leaves, a dashed one and two lines of one colour keep one number each."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        for q, ink, dash in (([(0.5, 40), (1, 60), (1.5, 110), (3, 130), (4, 95), (4.5, 70), (5, 50)], RED, ""), ([(0.5, 20), (2, 30), (3, 40), (7, 60), (8.6, 70)], BLUE, ""),
                             ([(1, 10), (3, 15), (5, 12), (7, 8)], GREEN, "[4 3] 0 d"), ([(5.5, 40), (6, 35), (7, 30)], RED, "")):
            append(page, f"q 60 60 340 210 re W n {ink[0]} {ink[1]} {ink[2]} RG 1 w {dash} " + " ".join(f"{x} {300 - y} {'l' if k else 'm'}" for k, (x, y) in enumerate(p.at(q))) + " S Q\n")
    rows, fig = read(td, draw)
    of = lambda ink: [(round(r["x"], 1), r["segment"]) for r in rows if r["colour"] == ink]
    red, blue, green = of("#ff0000"), of("#0000ff"), next(of(r["colour"]) for r in rows if r["colour"] not in ("#ff0000", "#0000ff"))
    assert [x for x, _ in red] == [0.5, 1, 4.5, 5, 5.5, 6, 7] and [k for _, k in red] == [red[0][1]] * 2 + [red[2][1]] * 2 + [red[4][1]] * 3 and len({k for _, k in red}) == 3, red
    assert len({k for _, k in blue}) == len({k for _, k in green}) == 1 and len({r["segment"] for r in rows}) == 5, rows
    note = {round(r["x"], 1): r["note"] for r in rows if r["colour"] == "#ff0000"}
    assert "not joined to the next one" in note[1] and "not joined to the one before" in note[4.5] and not note[0.5] and not note[5], note
    text = chart_values.text(fig, "a.csv", "a.json")
    assert "in 2 pieces that are not joined" in text and "| segment |" in text and "not joined to the next one" in text, text


def test_a_plot_without_values_is_named_in_the_csv(td):
    """shared_y: the plot on the right has no scale of its own and gives nothing. Who has only the CSV sees that, at the first row of the plot that has values."""
    def draw(page):
        p = Plot(page, (60, 30, 200, 240), [0, 1, 2], [0, 1, 2])
        p.dots([(1, 1)])
        q = Plot(page, (240, 30, 380, 240), [0, 1, 2], [], ylim=(0, 2))
        for v in (0.3, 0.9, 1.3):
            page.draw_line((236, q.Y(v)), (240, q.Y(v)), color=BLACK, width=0.8)
        q.dots([(1, 1.5)], BLUE)
    rows, fig = read(td, draw)
    assert [r["panel"] for r in rows] == [1] and "this file has no values of panel 2" in rows[0]["panel_left_out"] and "no y scale is printed at it" in rows[0]["panel_left_out"], rows
    assert "this file has no values of panel 2" in chart_values.as_csv(fig)


def test_error_bars_of_points_close_above_each_other(td):
    """2305.18290 Figure 3: two points at one x, 0.45 points of the page apart, each with its capped bar. Each bar has one of them in its middle. Without caps nothing tells the bars
    apart, and the points say so."""
    pts = [(1, 30), (2, 40), (3, 50), (3, 50.17), (5, 60), (6, 55)]
    half = [5, 6, 4, 7, 5, 6]

    def draw(caps):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for (x, y), h in zip(pts, half):
                a, b = (p.X(x), p.Y(y - h)), (p.X(x), p.Y(y + h))
                page.draw_line(a, b, color=RED, width=0.8)
                for q in (a, b) if caps else ():
                    page.draw_line((q[0] - 3, q[1]), (q[0] + 3, q[1]), color=RED, width=0.8)
            p.line(pts, RED)
        return go
    rows, _ = read(td, draw(True))
    assert len(rows) == 6 and all(close(r["y_low"], y - h, 0.02) and close(r["y_high"], y + h, 0.02) for r, (_, y), h in zip(rows, pts, half)), rows
    rows, _ = read(td, draw(False))
    assert [r["y_low"] is None for r in rows] == [False, False, True, True, False, False] and all("can be error bars of it or of another point" in r["note"] for r in rows[2:4]), rows


def test_one_point_drawn_twice_and_values_at_zero(td):
    """2611.34798 Figure 5: a point drawn as a vertex of a line and as a mark is one observation, and both rows name it. Marks of another series at the same place are not that point.
    m01077-multi: 0.001 on an axis that runs to 1000 lies on the 0 line, and its digits come from the rounding in the file."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line(UP, RED), p.dots(UP, RED), p.dots([UP[2], (6.5, 70)], BLUE, 2)
    rows, _ = read(td, draw)
    line, marks = [r["same_point"] for r in rows if r["mark"] == "line"], [r["same_point"] for r in rows if r["mark"] != "line" and r["colour"] == "#ff0000"]
    assert line == marks and len(set(line)) == 5 and None not in line and all(r["same_point"] is None for r in rows if r["colour"] == "#0000ff"), rows

    def zero(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 250, 500, 750, 1000])
        p.dots([(1, 0.012), (3, 0), (5, 0.6), (7, 400)])
    rows, _ = read(td, zero)
    assert [("cannot be told from 0" in r["note"]) for r in sorted(rows, key=lambda r: r["x"])] == [True, False, False, False], rows


def test_one_error_bar_belongs_to_one_mark(td):
    """Two marks almost at one place, and the bar of one of them was given to both, without a note (r331014, g332020 of random_charts.py)."""
    def draw(near):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            pts = [(0.5 + 0.7 * k, 20 + 5 * k) for k in range(10)]
            p.dots(pts, BLUE)
            for x, y in p.at(pts):
                page.draw_line((x, y - 9), (x, y + 6), color=BLUE, width=0.6)
                for v in (y - 9, y + 6):
                    page.draw_line((x - 2, v), (x + 2, v), color=BLUE, width=0.6)
            x, y = p.at(pts)[4]
            page.draw_circle((x + near, y), 3, color=None, fill=BLUE)
        return go
    for near, bars, noted in ((0.18, 10, 1), (0.0, 9, 2), (9.0, 10, 0)):
        rows, _ = read(td, draw(near))
        at = [r for r in rows if abs(r["y"] - 40) < 0.01]
        assert len(rows) == 11 and sum(r["y_low"] is not None for r in rows) == bars, (near, [(r["x"], r["y_low"], r["note"]) for r in at])
        assert sum("upright strokes run through this point" in (r["note"] or "") for r in at) == noted, (near, [(r["x"], r["y_low"], r["note"]) for r in at])


def test_tick_marks_among_error_bars(td):
    """Error bars that cross the lower edge in the ink of the tick marks hid them, and the scale was fitted to the middle of the labels (g332005)."""
    def draw(page):
        for a, b in (((60, 40), (60, 240)), ((60, 240), (400, 240))):
            page.draw_line(a, b, color=BLACK, width=0.6)
        for k in range(6):
            x = 60 + 60 * k
            page.draw_line((x, 240), (x, 236), color=BLACK, width=0.6), page.draw_line((60, 240 - 36 * k), (64, 240 - 36 * k), color=BLACK, width=0.6)
            for text, (cx, y) in ((str(10 * k), (x + 1.3, 252)), (str(k), (50, 243 - 36 * k))):
                page.insert_text((cx - pymupdf.get_text_length(text, fontsize=9) / 2, y), text, fontsize=9)
        for k in range(12):
            x, y = 71 + 26.3 * k, 234 + 0.2 * k
            page.draw_circle((x, y), 2, color=None, fill=BLACK), page.draw_line((x, y - 4 - 0.7 * k), (x, 240.5 + 0.1 * k), color=BLACK, width=0.6)
    rows, _ = read(td, draw)
    assert len(rows) == 12 and all(abs(r["x"] - (11 + 26.3 * k) / 6) < 0.01 and "no tick marks were found" not in (r["note"] or "") for k, r in enumerate(rows)), rows[:2]


def test_one_entry_for_a_family_of_lines(td):
    """2611.34867 Figure 4: "analytical" names three dashed lines. All of them get the name, and the note says that they are several. Control: a line in two pieces, one behind the other."""
    def draw(pairs):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.line([(0.5, 5), (4, 30), (7.5, 10)], RED, width=3)
            for pts in pairs:
                p.line(pts, BLACK, "[7 3] 0")
            page.draw_rect((80, 50, 190, 84), color=GREY, fill=(1, 1, 1), width=0.5)
            for k, (name, colour, dash, w) in enumerate((("measured", RED, None, 3), ("analytical", BLACK, "[7 3] 0", 1))):
                page.draw_line((86, 60 + 14 * k), (110, 60 + 14 * k), color=colour, dashes=dash, width=w)
                page.insert_text((116, 63 + 14 * k), name, fontsize=9)
        return go
    three = [[(0.5, 20 + 12 * k), (3, 25 + 12 * k), (7.5, 40 + 12 * k)] for k in range(3)]
    rows, _ = read(td, draw(three))
    black = [r for r in rows if r["colour"] == "#000000"]
    assert len(black) == 9 and {r["series"] for r in black} == {"analytical"} and [r["note"].split("this is number ")[1] for r in black] == [f"{k} of them" for k in (1, 1, 1, 2, 2, 2, 3, 3, 3)], black
    assert {r["series"] for r in rows if r["colour"] == "#ff0000"} == {"measured"} and len({r["segment"] for r in black}) == 3, rows
    rows, _ = read(td, draw([[(0.5, 20), (3, 25), (4, 40)], [(4.5, 50), (6, 55), (7.5, 40)]]))
    black = [r for r in rows if r["colour"] == "#000000"]
    assert len(black) == 6 and {r["series"] for r in black} == {"analytical"} and not any(r["note"] for r in black), black


def test_a_pasted_picture_of_a_plot(td):
    """2001.08361 Figure 5: the clip of a pasted picture runs a few points around the frame, and was taken for the plot: its frame became two reference lines, and its scale was fitted to the
    labels. Its legend, whose text is drawn as shapes, gave two points. Control: two marks in a frame without letters stay data."""
    def draw(letters):
        def go(page):
            page.draw_rect((52, 35, 396, 262), color=None, fill=(1, 1, 1))
            p = Plot(page, (56, 40, 390, 250), [], [], xlim=(0, 10), ylim=(-1, 10), frame=False)
            page.draw_rect(p.box, color=BLACK, width=0.5)
            for v in range(0, 11, 2):
                page.draw_line((56, p.Y(v)), (390, p.Y(v)), color=GREY, width=0.3), p.text(str(v), 48, p.Y(v) + 4.2, "end")
                page.draw_line((p.X(v), 250), (p.X(v), 254), color=BLACK, width=0.5), p.text(str(v), p.X(v), 266, "middle")
            pts = [(1, 1), (3, 2), (5, 2.5), (7, 5), (9, 8)]
            p.line(pts), p.dots(pts)
            page.draw_rect((66, 46, 150, 72), color=GREY, fill=(1, 1, 1), width=0.5)
            page.draw_line((70, 59), (90, 59), color=RED, width=1), page.draw_circle((80, 59), 3, color=None, fill=RED)
            for k in range(5 if letters else 0):
                x = 97 + 6 * k
                page.draw_polyline([(x, 62), (x + 2, 55), (x + 4, 62), (x, 62)], color=None, fill=BLACK)
        return go
    rows, fig = read(td, draw(True))
    marks = [r for r in rows if r["mark"].startswith("marker")]
    assert [(round(r["x"], 3), round(r["y"], 3)) for r in marks] == [(1, 1), (3, 2), (5, 2.5), (7, 5), (9, 8)], marks
    assert not any(r["mark"] == "reference line" or "tick marks were found" in (r["note"] or "") for r in rows), rows
    assert "legend whose text is drawn as shapes" in rows[0]["panel_left_out"], rows[0]
    rows, _ = read(td, draw(False))
    assert sum(r["mark"].startswith("marker") for r in rows) == 6, rows


def test_the_first_number_of_the_plot_below(td):
    """2611.31334 Figure 13: plots that touch. The "1.0" of the lower one stands at the lower end of the upper one and made its numbers repeat: the upper plot had no values, and no x scale from
    the lower one. Control: a number that repeats within one plot is still a reason to give nothing."""
    def draw(again=None):
        def go(page):
            for k, (y0, y1) in enumerate(((30, 130), (130, 230))):
                p = Plot(page, (60, y0, 360, y1), [0, 5, 10] if k else [], [0.2, 0.4, 0.6, 0.8, 1.0], ynums=["0.2", "0.4", "0.6", again or "0.8", "1.0"] if not k else ["0.2", "0.4", "0.6", "0.8", "1.0"],
                         xlim=(0, 10), ylim=(0, 1))
                page.draw_rect(p.box, color=BLACK, width=0.8)
                for x in (0, 5, 10):
                    page.draw_line((p.X(x), y1), (p.X(x), y1 - 3), color=BLACK, width=0.8)
                p.line([(1, 0.9 - 0.1 * k), (4, 0.5), (9, 0.1 + 0.1 * k)], RED if k else BLUE)
        return go
    rows, fig = read(td, draw())
    assert [(r["panel"], round(r["x"], 3), round(r["y"], 3)) for r in rows] == [(1, 1, 0.9), (1, 4, 0.5), (1, 9, 0.1), (2, 1, 0.8), (2, 4, 0.5), (2, 9, 0.2)], (rows, fig.get("panels_without_values"))
    assert "the scale is that of the plot under it" in rows[0]["note"] and not any("does not explain" in (r["note"] or "") for r in rows), rows
    rows, fig = read(td, draw("0.6"))
    assert {r["panel"] for r in rows} == {2} and "repeat" in fig["panels_without_values"][0]["reason"], (rows, fig)


def test_a_scale_that_can_be_logit(td):
    """0.1, 0.5 and 0.9 at even distances are printed by a linear and by a logit axis. Marks between them at even steps settle it, and so does a fourth number."""
    def draw(ys, more=()):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], ys, ylim=(0, 1))
            for v in more:
                page.draw_line((BOX[0] - 2, p.Y(v)), (BOX[0], p.Y(v)), color=BLACK, width=0.8)
            p.dots([(k + 0.5, 0.15 + 0.1 * k) for k in range(7)])
        return go

    def twin(page):
        """The doubt is about the left scale, and no doubt about the values on the right one."""
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0.1, 0.5, 0.9], ylim=(0, 1))
        p.line([(k + 0.5, 0.15 + 0.1 * k) for k in range(7)])
        page.draw_rect(BOX, color=BLACK, width=0.8)
        for v in (0, 10, 20, 30, 40):
            page.draw_line((400, p.Y(v / 40)), (404, p.Y(v / 40)), color=BLACK, width=0.8), p.text(str(v), 407, p.Y(v / 40) + 3)
        p.line([(k + 0.5, 0.8 - 0.1 * k) for k in range(7)], BLUE)
        page.draw_rect(BOX, color=BLACK, width=0.8)
    rows, _ = read(td, twin)
    assert {(r["y_axis"], "logit" in (r["note"] or "")) for r in rows} == {("left", True), ("right", False)}, rows
    for ys, more, noted in (([0.1, 0.5, 0.9], (), True), ([0.1, 0.5, 0.9], (0.2, 0.3, 0.4, 0.6, 0.7, 0.8), False), ([0.1, 0.3, 0.5, 0.7], (), False), ([0.2, 0.5, 0.8], (0.3,), True), ([0.48, 0.5, 0.52], (), False)):
        rows, _ = read(td, draw(ys, more))
        assert len(rows) == 7 and all(("logit" in (r["note"] or "")) == noted for r in rows), (ys, more, rows[0])


def test_the_label_of_the_next_plot(td):
    """A right axis without a label took the left label of the plot beside it (m331102; 2611.31334 Figure 13). Control: a label of its own."""
    def draw(own):
        def go(page):
            for x0, label in ((60, None), (262, "Depth (m)")):
                p = Plot(page, (x0, 40, x0 + 130, 230), [0, 2, 4], [0, 20, 40, 60, 80])
                p.line([(0.5, 10), (2, 40), (3.5, 60)])
                page.draw_rect(p.box, color=BLACK, width=0.8)
                if label:
                    page.insert_text((240, 156), label, fontsize=9, rotate=90)
                    continue
                for v in (0, 10, 20, 30, 40):
                    page.draw_line((190, p.Y(2 * v)), (194, p.Y(2 * v)), color=BLACK, width=0.8), p.text(str(v), 197, p.Y(2 * v) + 3)
                p.line([(0.5, 70), (2, 50), (3.5, 20)], BLUE)
                page.draw_rect(p.box, color=BLACK, width=0.8)
                if own:
                    page.insert_text((217, 156), "Flow (l/s)", fontsize=9, rotate=90)
        return go
    for own in (False, True):
        rows, _ = read(td, draw(own))
        got = {(r["panel"], r["y_axis"], r["y_label"]) for r in rows}
        assert got == {(1, "left", None), (1, "right", "Flow (l/s)" if own else None), (2, None, "Depth (m)")}, (own, got)


def test_a_constant_profile(td):
    """2611.34867 Figure 3: upright lines of 120 points each, the constant abundance over height, were one reference line each. Control: a line of two points is one."""
    def draw(n):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            p.line([(3, 5 + 70 * k / (n - 1)) for k in range(n)], RED, width=3)
            p.line([(5 + 0.1 * k, 10 * k) for k in range(8)], BLUE)
            if n == 2:
                page.draw_line((p.X(1), 30), (p.X(1), 240), color=GREEN, width=1)
        return go
    rows, _ = read(td, draw(30))
    red = [r for r in rows if r["colour"] == "#ff0000"]
    assert len(red) == 30 and {r["mark"] for r in red} == {"line"} and all(abs(r["x"] - 3) < 0.001 for r in red) and abs(red[-1]["y"] - 75) < 0.01, red[:2]
    rows, _ = read(td, draw(2))
    assert {(r["mark"], r["x"]) for r in rows if r["colour"] == "#009900"} == {("reference line", 1.0)}, [(r["mark"], r["colour"], r["x"], r["y"], r["panel_left_out"]) for r in rows]


def test_where_a_line_leaves_the_plot_for_good(td):
    """m332024: the last point inside is not the end of the line. The point says so. Control: a line that ends inside."""
    def draw(page):
        p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
        p.line([(1, 10), (2, 30), (3, 60), (4, 95), (5, 130)])
        p.line([(1, 50), (4, 40), (7, 30)], BLUE)
    rows, _ = read(td, draw)
    assert [(r["colour"], round(r["y"]), "that piece is not given" in (r["note"] or "")) for r in rows] == [("#ff0000", 10, False), ("#ff0000", 30, False), ("#ff0000", 60, True),
                                                                                              ("#0000ff", 50, False), ("#0000ff", 40, False), ("#0000ff", 30, False)], rows


def test_a_point_at_the_place_of_a_legend_symbol(td):
    """Two marks 0.25 pt apart beside the text of a legend: only one can be its symbol, and both were dropped (r332011, m332013). Now both stay with the note. Control: one mark there is the symbol."""
    def draw(two):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for k, (name, colour) in enumerate((("Perch", RED), ("Trout", BLUE))):
                p.dots([(0.7 + 0.8 * j, 12 + 5 * j + 14 * k) for j in range(7)], colour)
                page.draw_circle((330, 190 + 16 * k), 3, color=None, fill=colour), page.insert_text((342, 193 + 16 * k), name, fontsize=9)
            page.draw_rect((320, 178, 385, 216), color=GREY, width=0.5)
            if two:
                page.draw_circle((330.25, 190), 3, color=None, fill=RED)
        return go
    rows, _ = read(td, draw(False))
    assert len(rows) == 14 and not any(r["note"] for r in rows), rows
    rows, _ = read(td, draw(True))
    extra = [r for r in rows if "two marks stand almost at one place" in (r["note"] or "")]
    assert len(rows) == 16 and len(extra) == 2 and {r["colour"] for r in extra} == {"#ff0000"}, [(r["x"], r["y"], r["colour"], r["note"]) for r in rows]


def _two_scales(order, left=range(0, 101, 20), right=range(0, 1001, 250), print_=True, extra=None, second="Delay (ms)"):
    """The chart of the independent review: load (red, left, 0 to 100) and delay (blue, right, 0 to 1000), the same picture in any order of drawing. order: L, R the two axes, a, b the lines, A, B their
    marks. print_=False: all text black and no legend, so that only the order tells the two apart."""
    X, L, R = lambda x: 80 + 76 * x, lambda v: 300 - 2.4 * v, lambda v: 300 - 0.24 * v
    load, delay = [(1, 20), (2, 35), (3, 25), (4, 40)], [(1, 800), (2, 650), (3, 850), (4, 700)]

    def draw(page):
        def axis(side):
            x, colour = (80, RED) if side == "L" else (460, BLUE)
            colour = colour if print_ else BLACK
            for v in left if side == "L" else right:
                y = (L if side == "L" else R)(v)
                page.draw_line((x - 4, y) if side == "L" else (x, y), (x, y) if side == "L" else (x + 4, y), color=colour, width=0.8)
                t = f"{v:g}"
                page.insert_text((x - 7 - pymupdf.get_text_length(t, fontsize=10), y + 3.5) if side == "L" else (x + 7, y + 3.5), t, fontsize=10, color=colour)
            page.insert_text((44 if side == "L" else 510, 205), "Load (W)" if side == "L" else second, fontsize=10, rotate=90, color=colour)
        page.draw_rect((80, 60, 460, 300), color=BLACK, width=0.8)
        for k in range(6):
            page.draw_line((X(k), 300), (X(k), 304), color=BLACK, width=0.8), page.insert_text((X(k) - 3, 316), str(k), fontsize=10)
        page.insert_text((250, 332), "Time (s)", fontsize=10)
        for c in order:
            if c in "LR":
                axis(c)
            pts, colour, scale = (load, RED, L) if c in "aA" else (delay, BLUE, R)
            if c in "ab":
                page.draw_polyline([(X(x), scale(y)) for x, y in pts], color=colour, width=1)
            if c in "AB":
                for x, y in pts:
                    page.draw_circle((X(x), scale(y)), 3, color=None, fill=colour)
        if extra:
            extra(page, X, L, R)
        if print_:
            for x, colour, text in ((130, RED, "Load (left, W)"), (290, BLUE, "Delay (right, ms)")):
                page.draw_line((x, 45), (x + 22, 45), color=colour, width=1), page.insert_text((x + 28, 48.5), text, fontsize=10, color=colour)
    return draw


def test_the_print_and_not_the_order_says_which_axis(td):
    """An independent review: charts with one and the same picture gave 200 for 20 when the file drew the lines in another order. The colour of the axes, the legend and the caption say whose a line is."""
    want = {("left", "#ff0000", "Load (W)"): [20, 35, 25, 40], ("right", "#0000ff", "Delay (ms)"): [800, 650, 850, 700]}
    names = {"left": "Load (left, W)", "right": "Delay (right, ms)"}
    caution = "Unverified legend assignment. Text matched to unnamed markers by color may be a plot annotation. Check the printed key."
    seen = marked = None
    for order in ("LaRb", "RbLa", "LbRa", "LRab", "bLRa", "LaARbB", "LaRbAB", "LRbaBA"):
        rows, fig = read(td, _two_scales(order), (540, 360))
        got = {}
        for r in rows:
            got.setdefault((r["y_axis"], r["colour"], r["y_label"]), []).append(round(r["y"], 2))
        times = 2 if "A" in order else 1
        if times == 1:
            assert got == {k: v * times for k, v in want.items()} and not any(r["note"] for r in rows), (order, got, rows and rows[0], fig.get("panels_without_values"))
        else:
            assert got == {k: v * times for k, v in want.items()}, (order, got, rows)
        # With both a line and circles in one color, the legend text is a hint for both. Only the circles get the caution.
        expected = []
        for side, name in names.items():
            expected.extend((side, "line", x, name, None, "") if times == 1 else (side, "line", x, None, name, "") for x in range(1, 5))
            if times == 2:
                expected.extend((side, "marker (circle)", x, None, name, caution) for x in range(1, 5))
        assert [(r["y_axis"], r["mark"], r["x"], r["series"], r["legend_text"], r["note"]) for r in rows] == expected, (order, rows)
        warnings = [s["warnings"] for p in fig["panels"] for m in p["measurements"] for s in m["series"]]
        assert warnings == ([[], []] if times == 1 else [[], [caution], [], [caution]]), (order, warnings)
        assert {(r["series"], r["y_axis"]) for r in rows} <= {("Load (left, W)", "left"), ("Delay (right, ms)", "right"), (None, "left"), (None, "right")}, (order, rows)
        # the pictures are the same, pixel by pixel
        picture = pymupdf.open(sorted(td.glob("chart*.pdf"), key=lambda p: int(p.stem[5:]))[-1])[0].get_pixmap(dpi=144).samples
        if times == 1:
            assert seen in (None, picture), order
            seen = picture
        else:
            assert marked in (None, picture), order
            marked = picture


def test_a_legend_that_reaches_out_of_the_plot_is_no_title(td):
    """m331061: "Perch", the last text of a legend, stood right of the plot and was taken for the title of the right axis, and its line for one of that axis."""
    def legend_out(page, X, L, R):
        page.draw_rect((300, 64, 520, 82), color=GREY, width=0.5)
        for x, colour, name in ((306, RED, "Trout"), (420, BLUE, "Perch")):
            page.draw_line((x, 73), (x + 24, 73), color=colour, width=1), page.insert_text((x + 60 if name == "Perch" else x + 28, 76), name, fontsize=9)
    for second in ("Delay (ms)", "ms"):
        rows, _ = read(td, _two_scales("LabR", print_=False, extra=legend_out, second=second), (540, 360))
        lines = [r for r in rows if r["mark"] == "line"]
        assert _by_line(lines) == {("line", "#ff0000", "left"): [20, 35, 25, 40], ("line", "#0000ff", "left"): [80, 65, 85, 70]}, (second, rows)
        assert all("only the order" in r["note"] and "there it reads" in r["note"] for r in lines), (second, rows)


def test_a_side_that_only_the_order_tells(td):
    """All text black and no legend: the order of the drawing is all there is. Each value says so and gives the reading on the other axis; where the order says nothing, there is no value. The words
    of a caption are print: "load (red) and delay (blue)" settles it."""
    rows, fig = read(td, _two_scales("LaRb", print_=False), (540, 360))
    assert len(rows) == 8 and all("only the order in which the file draws things" in r["note"] for r in rows), rows
    assert "there it reads 200" in rows[0]["note"] and [r["y_axis"] for r in rows] == ["left"] * 4 + ["right"] * 4, rows
    assert "there it reads 80" in rows[4]["note"], rows[4]
    assert all("Unverified axis" in r["note"] and "wrong scale" in r["note"] for r in rows)
    ranges = [line for line in chart_values.text(fig, "a.csv", "a.json").splitlines() if ", line: " in line]
    assert len(ranges) == 2 and all(line.index("wrong scale") < line.index(", x ") for line in ranges), ranges
    rows, fig = read(td, _two_scales("LRab", print_=False), (540, 360))
    assert not rows and "neither the print nor the drawing shows" in fig["panels_without_values"][0]["reason"], (rows, fig)
    path = sorted(td.glob("chart*.pdf"), key=lambda p: int(p.stem[5:]))[-1]
    got = chart_points.analyse(str(path), "Daily load (red) and delay (blue) of the pump.")["panels"][0]
    y = lambda q: [round(p[1], 2) for l in q["lines"] for p in l["points"]]
    assert y(got) == [20, 35, 25, 40] and y(got["right"]) == [800, 650, 850, 700], got


def test_a_reference_line_alone_on_the_right_axis(td):
    """A labelled 700 ms line, the only thing on the right axis, was gone without a word. With a second blue line it was there."""
    def limit(page, X, L, R):
        page.draw_line((80, R(700)), (460, R(700)), color=BLUE, width=1, dashes="[5 3] 0")
        page.insert_text((200, R(700) - 6), "Delay limit 700 ms (right)", fontsize=10)
    rows, _ = read(td, _two_scales("LaR", extra=limit), (540, 360))
    assert [(r["mark"], r["y_axis"], r["x"], round(r["y"], 3)) for r in rows if r["colour"] == "#0000ff"] == [("reference line", "right", None, 700.0)], rows
    assert [round(r["y"], 2) for r in rows if r["colour"] == "#ff0000"] == [20, 35, 25, 40], rows


def test_two_or_one_numbers_on_one_of_two_axes(td):
    """Two printed numbers show no even scale: the note stands at the values of that axis and not at those of the other. One number is one number, and not "no numbers"."""
    two = "has only two printed numbers"
    for left, right, doubtful in ((range(0, 101, 20), (10, 1000), "right"), ((0, 100), range(0, 1001, 250), "left")):
        rows, _ = read(td, _two_scales("LaRb", left, right), (540, 360))
        assert len(rows) == 8 and {(r["y_axis"], two in (r["note"] or "")) for r in rows} == {(doubtful, True), ("right" if doubtful == "left" else "left", False)}, (left, right, [(r["y_axis"], r["note"]) for r in rows])

    def ticks(page, X, L, R):
        for v in (125, 375, 625, 875):
            page.draw_line((460, R(v)), (464, R(v)), color=BLUE, width=0.8)
    rows, fig = read(td, _two_scales("LaRb", right=(500,), extra=ticks), (540, 360))
    assert [round(r["y"], 2) for r in rows] == [20, 35, 25, 40] and "only one number (500) is printed at it" in fig["panels_without_values"][0]["reason"], (rows, fig["panels_without_values"])

    def with_unit(numbers):                              # m332070: "1000 ms" is printed there, and the reason said that no numbers are
        def go(page, X, L, R):
            ticks(page, X, L, R)
            for v in (125, 375, 625, 875) if numbers else ():
                page.insert_text((467, R(v) + 3.5), f"{v} ms", fontsize=10, color=BLUE)
        return go
    for numbers, why in ((True, 'what is printed at it (such as "'), (False, "no numbers are printed at it")):
        rows, fig = read(td, _two_scales("LaRb", right=(), extra=with_unit(numbers)), (540, 360))
        reason = fig["panels_without_values"][0]["reason"]
        assert [round(r["y"], 2) for r in rows] == [20, 35, 25, 40] and why in reason and ("no numbers" in reason) != numbers, (numbers, rows, reason)


def test_level_intervals_in_the_colour_of_a_line(td):
    """An independent review: level intervals of 22 pt in the look of a line that the legend names became ten points of that line. With caps at both ends a stroke is an interval, also when it is
    long. Where two lines cross at one interval, both points say that its owner is open. Controls: the crossing moved apart by 0.18 and by 9 pt, and intervals of 15 pt."""
    def draw(l, r, shift):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            trout, pike = p.at([(1, 18), (4, 40), (7, 52)]), [(x, y + shift) for x, y in p.at([(1, 55), (4, 40), (7, 27)])]
            page.draw_polyline(trout, color=BLUE, width=1), page.draw_polyline(pike, color=BLUE, width=1, dashes="[5 3] 0")
            for x, y in (trout[0], trout[2], *pike):          # five intervals: the one in the middle belongs to Pike
                page.draw_line((x - l, y), (x + r, y), color=BLUE, width=1)
                for e in (x - l, x + r):
                    page.draw_line((e, y - 1.5), (e, y + 1.5), color=BLUE, width=1)
            for k, (name, dash) in enumerate((("Trout", None), ("Pike", "[5 3] 0"))):
                page.draw_line((80, 50 + 14 * k), (104, 50 + 14 * k), color=BLUE, width=1, dashes=dash), page.insert_text((110, 53 + 14 * k), name, fontsize=9)
            page.draw_rect((74, 42, 150, 72), color=GREY, width=0.5)
        return go
    for l, r in ((10, 12), (9, 6)):
        for shift in (0, 0.18, 9):
            rows, _ = read(td, draw(l, r, shift))
            assert [(q["series"], round(q["x"], 3)) for q in rows] == [(s, x) for s in ("Trout", "Pike") for x in (1, 4, 7)], (l, shift, rows)
            low = [None if q["x_low"] is None else round((q["x"] - q["x_low"]) * 42.5, 1) for q in rows]
            assert low == [l, None, l, l, l if shift else None, l], (l, shift, low)
            open_ = ["which of the level strokes" in (q["note"] or "") for q in rows]
            assert open_ == [False, shift != 9, False, False, shift == 0, False], (l, shift, open_)


def test_layers_of_one_colour(td):
    """2611.34722: a stack of 13 parts in ten colours. Two parts of one colour were one series of 353 bars. Each layer keeps its bars, their base and their sign; no name is guessed. Drawn as one path
    for each layer, bar by bar, column by column, and in the other order. Controls: one colour that stands once in each column, and columns with different numbers of bars."""
    first, second, third = [10, 20, -10, 15], [12, 8, -14, 6], [9, 11, -7, 13]          # red, blue, red again, stacked away from 0

    def draw(how, gone=()):
        def go(page):
            p = Plot(page, BOX, [0, 1, 2, 3, 4], [-40, -20, 0, 20, 40, 60], xlim=(-0.6, 4))
            stack, at = {}, [0] * 4
            for name, colour, part in (("A", RED, first), ("B", BLUE, second), ("C", RED, third)):
                for k, v in enumerate(part):
                    stack[name, k] = (pymupdf.Rect(p.X(k - 0.3), min(p.Y(at[k]), p.Y(at[k] + v)), p.X(k + 0.3), max(p.Y(at[k]), p.Y(at[k] + v))), colour)
                    at[k] += v
            stack = {key: v for key, v in stack.items() if key not in gone}
            names = "CBA" if "swapped" in how else "ABC"
            if "path" in how:
                for name in names:
                    shape = page.new_shape()
                    for (n, k), (r, colour) in stack.items():
                        if n == name:
                            shape.draw_rect(r)
                            tone = colour
                    shape.finish(color=None, fill=tone), shape.commit()
            else:
                keys = sorted(stack, key=lambda q: (names.index(q[0]), q[1]) if "layer" in how else (q[1], names.index(q[0])))
                for key in keys:
                    page.draw_rect(stack[key][0], color=None, fill=stack[key][1])
        return go
    base = lambda parts, k: sum(part[k] for part in parts)
    want = {"A": [(0, first[k]) for k in range(4)], "C": [(base((first, second), k), base((first, second, third), k)) for k in range(4)]}
    for how in ("path", "path swapped", "layer by layer", "layer by layer swapped", "column by column", "column by column swapped"):
        rows, fig = read(td, draw(how))
        red = {n: [(round(r["baseline"]), round(r["y"])) for r in sorted((r for r in rows if r["layer"] == n), key=lambda r: r["x"])] for n in ("1 of 2", "2 of 2")}
        assert list(red.values()) == ([want["C"], want["A"]] if "swapped" in how else [want["A"], want["C"]]), (how, red)
        assert len(rows) == 12 and not any(r["layer"] for r in rows if r["colour"] == "#0000ff") and "2 layers in #ff0000" in rows[0]["panel_left_out"], (how, rows[0])
        assert all(("taken from the order" in (r["note"] or "")) == ("path" not in how) for r in rows if r["layer"]), (how, rows)
        assert all(("Unverified layer" in r["note"]) == bool(r["layer"]) for r in rows)
        assert all("Unverified layer" in v for v in (chart_values.as_csv(fig), chart_values.as_json(fig), chart_values.text(fig, "a.csv", "a.json")))
    rows, _ = read(td, draw("layer by layer", gone=[("C", 2)]))
    red = [r for r in rows if r["colour"] == "#ff0000"]
    assert len(red) == 7 and not any(r["layer"] for r in red) and all("which of them belong together is not known" in r["note"] for r in red), red
    assert all("Unverified layer" in r["note"] for r in red)
    rows, _ = read(td, draw("layer by layer", gone=[("C", k) for k in range(4)]))
    assert len(rows) == 8 and not any(r["layer"] or r["note"] for r in rows), rows


def test_percent_and_the_dot_of_a_letter(td):
    """2001.08361 Figure 5: the axis prints 0% to 10%, and the unit was gone; the dot of an i in a sentence drawn as shapes was a data point. A value stays as it is printed, 7.8 for 7.8%. Controls:
    numbers without the sign, and the same small dot away from any letter."""
    def draw(sign, letters):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 2, 4, 6, 8, 10], ynums=[f"{v}{sign}" for v in (0, 2, 4, 6, 8, 10)])
            p.dots([(1, 1), (3, 2.5), (5, 5), (7, 7.8)])
            x, y = p.at([(2, 8)])[0]
            page.draw_circle((x, y - 6), 0.6, color=None, fill=BLACK)
            for dx in (-10, -5, 2, 7) if letters else ():          # letters: an h without its bar
                page.draw_polyline([(x + dx + a, y - b) for a, b in ((0, 0), (0, 5), (1, 5), (1, 3), (3, 3), (3, 0), (2, 0), (2, 2), (1, 2), (1, 0), (0, 0))], color=None, fill=BLACK)
        return go
    rows, fig = read(td, draw("%", True))
    red = [r for r in rows if r["colour"] == "#ff0000"]
    assert [round(r["y"], 2) for r in red] == [1, 2.5, 5, 7.8] and {(r["y_unit"], r["x_unit"]) for r in red} == {("%", None)}, red
    assert not [r for r in rows if r["colour"] == "#000000" and r["mark"].startswith("marker")] and "dot of a letter" in rows[0]["panel_left_out"], rows
    rows, fig = read(td, draw("", False))
    assert {r["y_unit"] for r in rows} == {None} and [r for r in rows if r["colour"] == "#000000"], rows


def test_the_third_count_of_random_charts(td):
    """observations.py: the reductions of an independent review of the second count. Every one of them passed there."""
    import observations
    import random_charts
    box = [0, 0, 100, 100]

    def truth(*series, **k):
        base = {"cats": None, "group": None, "name": None, "colour": "#ff0000", "mark": "marker"}
        return random_charts.Truth({"bbox": box, "xlim": [0, 2], "ylim": [0, 2], "xlog": False, "ylog": False, "xlabel": None, "ylabel": None, "kind": "points", "series": [{**base, **s} for s in series], **k})

    def fig(*series, gaps=(), side=None, why=()):
        axis = {"label": None, "calibrated": True, "scale": "linear", "printed_ticks": [0, 1, 2], "unit": None}
        m = {"how_obtained": "from the drawing", "measured_in": "f", "panel_there": 0, **({"y_axis": side} if side else {}), "axes": {"x": axis, "y": axis}, "gaps": list(gaps), "not_measured": [],
             "series": [{"name": s[3] if len(s) > 3 else None, "colour": s[0], "mark": s[1], "points": s[2]} for s in series]}
        return {"panels": [{"panel": 1, "name": None, "source_file": "a.pdf", "measurements": [m]}], "panels_without_values": list(why)}
    run = lambda t, f, **k: observations.score(t if isinstance(t, list) else [t], f, {("f", 0): box}, random_charts.overlap, **k)
    dots = lambda *pts, colour="#ff0000", mark="marker (circle)", name=None: (colour, mark, [dict(zip(("x", "y"), p[:2]), **(p[2] if len(p) > 2 else {})) for p in pts], name)
    n = lambda c, word: sum(v for k, v in c.items() if word in k)

    # a point on the edge stays in the sum, with its error bar
    T = truth({"x": [0, 1], "y": [1, 1], "lo": [0.5, 0.5], "hi": [1.5, 1.5]})
    c = run(T, fig(dots((1, 1, {"y_low": 0.5, "y_high": 1.5}))))
    assert (n(c, "observation on the edge: missing"), n(c, "observation inside: right"), c["upright error bar: missing with its row, not named"], c["upright error bar: right"]) == (1, 1, 1, 1), c
    # a line stands in only for vertices of its own series, and says nothing of their error bars
    T = truth({"mark": "line", "x": [0.2, 0.6, 1.0, 1.8], "y": [0.2, 0.6, 1.0, 1.8]}, {"mark": "line", "x": [0.4, 1.4], "y": [0.4, 1.4], "lo": [0.2, 1.2], "hi": [0.6, 1.6]})
    c = run(T, fig(("#ff0000", "line", [{"x": v, "y": v, "segment": 1} for v in (0.2, 1.0, 1.8)])))
    assert (n(c, "on a published line of its series"), n(c, "observation inside: missing"), n(c, "upright error bar: missing with its row")) == (1, 2, 2), c
    # the side of an axis is what the truth says, whatever its place in the list
    left, right = truth({"x": [1], "y": [1]}, side="left"), truth({"x": [1], "y": [0.5]}, side="right")
    assert n(run([right, left], fig(dots((1, 1)), side="left")), "observation inside: right") == 1 and n(run([right, left], fig(dots((1, 1)), side="right")), "observation inside: right") == 0
    # two points at one place with different error bars: the order of the rows decides nothing, and exchanged ends are a fault
    T, a, b = truth({"x": [1, 1], "y": [1, 1], "lo": [0.8, 0.4], "hi": [1.2, 1.6]}), {"y_low": 0.8, "y_high": 1.2}, {"y_low": 0.4, "y_high": 1.6}
    assert run(T, fig(dots((1, 1, a), (1, 1, b)))) == run(T, fig(dots((1, 1, b), (1, 1, a)))) and run(T, fig(dots((1, 1, a), (1, 1, b))))["upright error bar: right"] == 2
    c = run(T, fig(dots((1, 1, {"y_low": 1.2, "y_high": 0.8}), (1, 1, b))))
    assert (c["upright error bar: right"], n(c, "ends exchanged")) == (1, 1), c
    # base and name
    T = truth({"mark": "bar", "x": [1], "y": [1.5], "base": [0], "name": "Trout"})
    good, bad = run(T, fig(dots((1, 1.5, {"baseline": 0}), mark="bar", name="Trout"))), run(T, fig(dots((1, 1.5, {"baseline": 0.75}), mark="bar", name="Pike")))
    assert (good["base of a bar: right"], good["name: right"]) == (1, 1) == (bad["base of a bar: wrong"], bad["name: wrong"]), (good, bad)
    # a note counts for its own matter: a level stroke for a level bar, the x axis for a wrong x, an annotation for an extra mark
    T = truth({"x": [1], "y": [1], "lo": [0.5], "hi": [1.5]})
    c = run(T, fig(dots((1, 1, {"note": "a level stroke runs through this point, perhaps its error bar, and was not measured"}))))
    assert c["upright error bar: missing, not named"] == 1, c
    T = truth({"x": [1], "y": [1]})
    for note, want in (("the x axis has only two printed numbers, and nothing shows that its scale is even", "y wrong, with another note"), ("so it may be an annotation", "y wrong, with another note"),
                       ("the y axis has only two printed numbers, and nothing shows that its scale is even", "y wrong, with a note about the y axis"), (None, "y wrong, without a note")):
        c = run(T, fig(dots((1, 1.7, {"note": note} if note else {}))))
        assert c[f"observation inside: {want}"] == 1 and c["row: one coordinate wrong"] == 1, (note, c)
    # heights exchanged between two points that have no x: right heights, and no claim about which point is which; a wrong end of the error bar is seen
    lost = "the scale of the x axis could not be read"
    T = truth({"x": [0.5], "y": [0.5]}, {"x": [1.5], "y": [1.5], "lo": [1.2], "hi": [1.8]})
    c = run(T, fig(dots((None, 1.5, {"note": lost, "y_low": 1.2, "y_high": 1.95}), (None, 0.5, {"note": lost}))))
    assert n(c, "which point it is stays open") == 2 and n(c, "observation inside: right y") == 2 and n(c, "upright error bar: wrong") == 1 and not c["observation inside: right"], c
    # a level line stands for a level series of its colour and for nothing else
    flat, rising = {"mark": "line", "x": [0.5, 1.5], "y": [1, 1]}, {"mark": "line", "x": [0.5, 1.0, 1.5], "y": [0.5, 1.0, 1.5]}
    across = ("#ff0000", "reference line", [{"y": 1}])
    assert n(run(truth(flat), fig(across)), "given as one level line") == 2 and n(run(truth(rising), fig(across)), "observation inside: missing") == 3
    c = run(truth(flat, {"mark": "level", "y": [1], "x": None}), fig(across, ("#0000ff", "line", [{"x": 0.7, "y": 1}, {"x": 0.9, "y": 1}])))
    assert n(c, "nothing is drawn there") + n(c, "level line of unknown colour") == 2, c
    red = {"mark": "level", "y": [1], "x": None, "colour": "#ff0000"}
    assert run(truth(red), fig(across, ("#0000ff", "line", [{"x": 0.7, "y": 1}, {"x": 0.9, "y": 1}])))["row: nothing is drawn there, without a note"] == 2
    # what the CSV of an image says in general is no word about a lost mark
    lost = fig(dots((0.5, 0.5)), gaps=[chart_values.IMAGE])
    lost["panels"][0]["measurements"][0]["how_obtained"] = "from pixels"
    c = run(truth({"x": [0.5, 1.5], "y": [0.5, 1.5]}), lost)
    assert c["observation inside: missing: not named"] == 1 and "without being counted" in chart_values.IMAGE, c
    # a blurred edge that is left out is no word about a mark either
    lost["panels"][0]["measurements"][0]["not_measured"] = [{"what": "pale piece without a solid spot, beside a stronger ink of its hue (a blurred edge)", "count": 3}]
    c = run(truth({"x": [0.5, 1.5], "y": [0.5, 1.5]}), lost)
    assert "3 pale pieces without a solid spot" in chart_values.missing(lost["panels"][0]["measurements"][0]) and c["observation inside: missing: a count of shapes that nothing explains"] == 1, c
    # what is withheld by its colour is named for that colour only
    held = ["the plot has two y axes, and neither the print nor the drawing shows which of them what is drawn in #000000, #00ff00 belongs to: it has no values"]
    for colour, word in (("#000000", "this kind of object is named for this plot"), ("#0000ff", "not named")):
        c = run(truth({"mark": "line", "x": [0.5, 1.5], "y": [0.5, 1.5], "colour": colour}, {"x": [1], "y": [1]}), fig(dots((1, 1)), gaps=held))
        assert c[f"observation inside: missing: {word}"] == 2, (colour, c)
    # every observation and every row is in one class
    for t, f in ((truth(flat, rising), fig(across, dots((1, 1)))), (T, fig(dots((1, 1), (0.5, 0.5))))):
        c = run(t, f)
        assert n(c, "observation ") == len(observations.drawn(t)) and sum(v for k, v in c.items() if k.startswith("row: ")) == c["rows"], c


def test_an_error_bar_at_a_tick_mark(td):
    """g331010: an error bar in the colour of its mark that ends on the axis where a tick mark stands was taken for that tick mark. In black the two cannot be told apart, and the point says so."""
    def draw(colour):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            pts = [(1, 1.5), (2, 1.5), (3, 30), (5, 40), (7, 50)]
            p.dots(pts, colour)
            for k, (x, y) in enumerate(p.at(pts)):
                top, end = (y - 6, 240) if k < 2 else (y - 10, y + 10)
                page.draw_line((x, top), (x, end), color=colour, width=0.6)
                for v in (top, end) if k > 1 else (top,):
                    page.draw_line((x - 2, v), (x + 2, v), color=colour, width=0.6)
        return go
    rows, _ = read(td, draw(BLUE))
    assert len(rows) == 5 and all(r["y_low"] is not None for r in rows) and abs(rows[1]["y_low"]) < 0.01 and abs(rows[1]["y_high"] - (1.5 + 6 / 210 * 80)) < 0.01, rows
    rows, _ = read(td, draw(BLACK))
    at = next(r for r in rows if r["x"] is not None and abs(r["x"] - 2) < 0.01)
    assert at["y_low"] is not None or "perhaps its error bar" in at["note"], rows


def test_the_legend_entry_of_a_colour(td):
    """2611.31334 Figure 9: each colour has one entry in the legend, and three lines with other widths and dashes. Their own names stay open; the entry of their colour stands in a column of its own.
    Controls: a colour that two entries have, and a number that stands beside a mark."""
    def draw(second):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for k, (w, dash) in enumerate(((1, None), (2.5, None), (1, "[4 2] 0"))):
                p.line([(1, 10 + 8 * k), (4, 20 + 8 * k), (7, 50 + 8 * k)], RED, dashes=dash, width=w), p.line([(1, 70 - 8 * k), (4, 40 - 8 * k), (7, 28 - 8 * k)], BLUE, dashes=dash, width=w)
            for k, (name, colour) in enumerate((("Trout", RED), ("Perch", BLUE), *((("Pike", RED),) if second else ()))):
                page.draw_circle((92, 44 + 14 * k), 3, color=None, fill=colour), page.insert_text((108, 47 + 14 * k), name, fontsize=9)
            page.draw_rect((74, 34, 150, 90), color=GREY, width=0.5)
        return go
    rows, _ = read(td, draw(False))
    lines = [r for r in rows if r["mark"] == "line"]
    assert len(lines) == 18 and not any(r["series"] for r in lines) and {(r["colour"], r["legend_text"]) for r in lines} == {("#ff0000", "Trout"), ("#0000ff", "Perch")}, lines[0]
    rows, _ = read(td, draw(True))
    assert {(r["colour"], r["legend_text"]) for r in rows if r["mark"] == "line"} == {("#ff0000", None), ("#0000ff", "Perch")}, rows[0]


def test_a_work_file_of_an_older_version(td):
    """work/charts/ of an older version, published again: its lines all stand on the left scale, also those of a right axis. The CSV says so at the plot. Controls: the file measured again has the right
    scale and no such sentence, and so has a plot with one axis."""
    draw = _two_scales("LaRb")
    rows, _ = read(td, draw, (540, 360))
    assert len(rows) == 8 and not any("older version" in (r["panel_left_out"] or "") for r in rows), rows
    f = sorted((td / "work/charts").glob("chart*.json"), key=lambda p: int(p.stem[5:]))[-1]
    old = json.loads(f.read_text())
    right = old["panels"][0].pop("right")
    # what such a version wrote: one list of lines, all on the left scale
    left = lambda v: 300 - 0.24 * v
    old["panels"][0]["lines"] += [{**l, "points": [[x, (300 - left(y)) / 2.4] for x, y in l["points"]]} for l in right["lines"]]
    for key in ("reads",):
        old.pop(key)
    for key in ("side", "sides_from"):
        old["panels"][0].pop(key, None)
    f.write_text(json.dumps(old))
    fig = chart_values.build(td, {"figures": [{"id": "fig1", "number": "1", "sources": [f.stem + ".pdf"]}]})["fig1"]
    rows = list(chart_values.rows(fig))
    assert [round(r["y"]) for r in rows if r["colour"] == "#0000ff"] == [80, 65, 85, 70] and "made by an older version" in rows[0]["panel_left_out"] and all("did not look for a second y axis" in r["note"] for r in rows), rows
    assert "made by an older version" in chart_values.text(fig, "a.csv", "a.json")
    assert all("Unverified axis" in r["note"] and "wrong scale" in r["note"] for r in rows)
    # a version in between did look for the second axis, and gave a line to it because of the order of the drawing, or because that axis was left over
    chart_points_file = {**chart_points.analyse(str(f.parent.parent.parent / f"{f.stem}.pdf")), "file": f"{f.stem}.pdf"}
    for reads in (None, ["two y axes"], chart_points.READS):
        f.write_text(json.dumps({**{k: v for k, v in chart_points_file.items() if k != "reads"}, **({"reads": reads} if reads else {})}, default=list))
        fig = chart_values.build(td, {"figures": [{"id": "fig1", "number": "1", "sources": [f.stem + ".pdf"]}]})["fig1"]
        rows, fresh = list(chart_values.rows(fig)), reads == chart_points.READS
        assert {r["y_axis"] for r in rows} == {"left", "right"} and all(("measured by an older version" in (r["note"] or "")) != fresh for r in rows), (reads, rows)
        assert all(("made by an older version" in v) != fresh for v in (rows[0]["panel_left_out"] or "", chart_values.as_csv(fig), json.dumps(fig), chart_values.text(fig, "a.csv", "a.json"))), (reads, rows[0])
        if fresh:
            # A previously published JSON carries no indication that the scale decision was revisited.
            assert "wrong scale" not in chart_values.text(fig, "a.csv", "a.json")
            for m in fig["panels"][0]["measurements"]:
                for s in m["series"]:
                    s.pop("warnings", None)
            before = json.dumps(fig)
            saved = chart_values.text(fig, "a.csv", "a.json")
            ranges = [line for line in saved.splitlines() if ", line: " in line or "printed labels" in line]
            assert len(ranges) == 4 and all("Unverified axis" in line and "wrong scale" in line for line in ranges), ranges
            assert json.dumps(fig) == before and "Remeasure" in saved


def test_one_colour_on_two_axes(td):
    """g_mpl_7575: the title of the right axis is red, and so are a dashed line of that axis and a solid one of the left axis, among others. Both went to the right axis without a word. The red title does not
    decide between them; the order does, and a note says so. In the other order, with the same picture, no value may be wrong without a note. Control: both axes have a colour, and two red lines are the red one's."""
    left = lambda v: 300 - 2.4 * v
    right = lambda v: 300 - 0.24 * v

    def draw(late=False, blue=False):
        def go(page):
            tone = BLUE if blue else BLACK
            for v in range(0, 101, 20):
                page.draw_line((76, left(v)), (80, left(v)), color=BLACK, width=0.8), page.insert_text((56, left(v) + 3.5), str(v), fontsize=10)
            for v in range(6):
                page.draw_line((80 + 76 * v, 300), (80 + 76 * v, 304), color=BLACK, width=0.8), page.insert_text((77 + 76 * v, 316), str(v), fontsize=10)
            page.insert_text((44, 210), "Load (W)", fontsize=10, rotate=90, color=tone)
            line = lambda f, ys, colour, **k: page.draw_polyline([(80 + 76 * x, f(y)) for x, y in zip((1, 2, 3, 4), ys)], color=colour, width=1.5, **k)
            solid = lambda: line(left, (20, 35, 25, 40), RED) if not blue else line(right, (200, 350, 250, 400), RED)
            line(left, (60, 75, 70, 85), tone if blue else GREEN)
            if not late:
                solid()
            page.draw_rect((80, 60, 460, 300), color=BLACK, width=0.8)
            for v in range(0, 1001, 250):
                page.draw_line((460, right(v)), (464, right(v)), color=BLACK, width=0.8), page.insert_text((468, right(v) + 3.5), str(v), fontsize=10)
            page.insert_text((506, 210), "Delay (ms)", fontsize=10, rotate=90, color=RED)
            line(right, (150, 300, 550, 700), RED, dashes="[4 2] 0")
            if late:
                solid()
            page.draw_rect((80, 60, 460, 300), color=BLACK, width=0.8)
        return go
    solid = lambda rows: [r for r in rows if r["colour"] == "#ff0000" and r["dash"] == "solid"]
    rows, _ = read(td, draw(), (540, 360))
    assert [round(r["y"]) for r in solid(rows)] == [20, 35, 25, 40] and all("only the order" in r["note"] for r in rows), rows
    assert [(round(r["y"]), r["y_axis"]) for r in rows if r["dash"].startswith("dashed")] == [(150, "right"), (300, "right"), (550, "right"), (700, "right")], rows
    rows, _ = read(td, draw(late=True), (540, 360))
    assert all("only the order" in r["note"] for r in solid(rows)), rows
    rows, _ = read(td, draw(blue=True), (540, 360))
    assert [round(r["y"]) for r in solid(rows)] == [200, 350, 250, 400] and len(rows) == 12 and not any(r["note"] for r in rows), rows


def test_caps_at_the_right_edge_are_no_tick_marks(td):
    """embed_7096: the caps of the last error bar stand at the right edge of a plot and were taken for tick marks in a colour of a second axis: the line went to an axis that is not there, and its error bars
    became a line. Control: tick marks in the colour of the line at the numbers of a real second axis."""
    def draw(ticks):
        def go(page):
            p = Plot(page, BOX, [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for k in range(3):
                page.insert_text((BOX[2] + 14, BOX[3] - 15 - 80 * k), str(100 + 100 * k), fontsize=9)
                if ticks:
                    page.draw_line((BOX[2], BOX[3] - 18 - 80 * k), (BOX[2] + 4, BOX[3] - 18 - 80 * k), color=RED, width=0.8)
            pts = [(1, 20), (3, 35), (5, 50), (8, 62)]
            p.line(pts, RED)
            for x, y in p.at(pts):
                page.draw_line((x, y - 9), (x, y + 9), color=RED, width=0.8)
                for v in (y - 9, y + 9):
                    page.draw_line((x - 1.2, v), (x + 1.2, v), color=RED, width=0.8)
            p.line([(1, 60), (4, 30), (7, 10)], BLUE)
        return go
    rows, fig = read(td, draw(False))
    assert not any(r["y_axis"] == "right" for r in rows), rows
    rows, _ = read(td, draw(True))
    assert [(round(r["y"], 1), r["y_axis"], r["y_low"] is not None) for r in rows if r["colour"] == "#ff0000"] == [(143.1, "right", True), (192.3, "right", True), (241.6, "right", True), (280.9, "right", True)], rows


def test_marks_of_the_next_plot_are_no_title(td):
    """embed_7096: the plot at the right prints its marks as characters, and has its numbers at its left side. The numbers were taken for a second axis, and the coloured characters for its title. No line may
    be given on that axis. And with a real second axis, the caps of error bars at both edges stay with their line; they were lines of the other axis."""
    def draw(real, blue=True):
        def go(page):
            p = Plot(page, (60, 30, 230, 240), [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for v in (0, 20, 40, 60, 80) if real and blue else ():          # the left axis is the blue one
                page.draw_line((56, p.Y(v)), (60, p.Y(v)), color=BLUE, width=0.8)
            for k in range(6):
                y = 236 - 40 * k
                page.insert_text((262, y), str(30 + 10 * k), fontsize=8)
                if real:
                    page.draw_line((230, y - 3), (234, y - 3), color=RED, width=0.8)
                else:
                    page.insert_text((284, y - 12), "l", fontsize=9, color=RED)
            pts = [(0, 20), (3, 35), (5, 50), (8, 62)]
            p.line(pts, RED)
            for x, y in p.at(pts):
                page.draw_polyline([(x - 2, y - 9), (x, y - 9), (x + 2, y - 9)], color=RED, width=0.8), page.draw_line((x, y - 9), (x, y + 9), color=RED, width=0.8)
                page.draw_polyline([(x + 2, y + 9), (x, y + 9), (x - 2, y + 9)], color=RED, width=0.8)
            p.line([(1, 60), (4, 30), (7, 10)], BLUE)
        return go
    rows, _ = read(td, draw(False))
    assert not any(r["y_axis"] == "right" for r in rows), rows
    rows, _ = read(td, draw(True))
    assert [(r["colour"], r["y_axis"]) for r in rows if r["mark"] == "line"] == [("#0000ff", "left")] * 3 + [("#ff0000", "right")] * 4 and len(rows) == 7, rows
    rows, _ = read(td, draw(True, blue=False))          # nothing printed speaks for the blue line: that one axis is left over does not either
    assert [(r["colour"], r["y_axis"]) for r in rows] == [("#ff0000", "right")] * 4 and "drawn in #0000ff belongs to" in rows[0]["panel_left_out"], rows


def _units(order="LRab", left=RED, right=BLACK, keys=("Pump A (W)", "Pump B (W)"), titles="up", extra=None, lines=((RED, "L", (20, 35, 25, 40)), (BLUE, "L", (80, 65, 85, 70)))):
    """The second drawing of the independent review: the plot from (80, 60) to (460, 300), W at the left and ms at the right; lines are (colour, whose scale, values)."""
    X, L, R = lambda x: 80 + 76 * x, lambda v: 300 - 2.4 * v, lambda v: 300 - 0.24 * v

    def draw(page):
        def axis(side):
            x, colour = (80, left) if side == "L" else (460, right)
            for v in range(0, 101, 20) if side == "L" else range(0, 1001, 250):
                y = (L if side == "L" else R)(v)
                page.draw_line((x - 4, y) if side == "L" else (x, y), (x, y) if side == "L" else (x + 4, y), color=BLACK if titles != "up" else colour, width=0.8)
                page.insert_text((x - 7 - pymupdf.get_text_length(str(v), fontsize=10), y + 3.5) if side == "L" else (x + 7, y + 3.5), str(v), fontsize=10, color=BLACK if titles != "up" else colour)
            text = "Load (W)" if side == "L" else "Delay (ms)"
            if titles == "up":
                page.insert_text((44 if side == "L" else 510, 205), text, fontsize=10, rotate=90, color=colour)
            else:                                        # level titles behind the numbers
                page.insert_text((55 - pymupdf.get_text_length(text, fontsize=7) if side == "L" else 489, 182), text, fontsize=7, color=colour)
        page.draw_rect((80, 60, 460, 300), color=BLACK, width=0.8)
        for k in range(6):
            page.draw_line((X(k), 300), (X(k), 304), color=BLACK, width=0.8), page.insert_text((X(k) - 3, 316), str(k), fontsize=10)
        page.insert_text((250, 332), "Time (s)", fontsize=10)
        for c in order:
            if c in "LR":
                axis(c)
            else:
                colour, side, ys = lines["abc".index(c)]
                page.draw_polyline([(X(x), (L if side == "L" else R)(y)) for x, y in zip((1, 2, 3, 4), ys)], color=colour, width=1)
        if extra:
            extra(page, X, L, R)
        for (colour, _, _), text, x in zip(lines, keys or (), (130, 290)):
            page.draw_line((x, 45), (x + 22, 45), color=colour, width=1), page.insert_text((x + 28, 48.5), text, fontsize=10, color=BLACK)
    return draw


def _by_line(rows):
    got = {}
    for r in rows:
        got.setdefault((r["mark"], r["colour"], r["y_axis"]), []).append(round(r["y"], 2))
    return got


def test_a_second_axis_is_no_proof_for_what_is_left_over(td):
    """An independent review: one axis is red, the other black, and both lines are watts. The red line was given to the red axis, and the blue one to the axis that was left: 800 for 80, without a word. The printed units
    decide; where nothing is printed, the line has no value or the note of the order. Mirrored, with a limit that belongs to the other axis, with "left" in the legend, and with both entries exchanged."""
    red, blue, limit = ("line", "#ff0000"), ("line", "#0000ff"), ("reference line", "#0000ff")
    watts = {(*red, "left"): [20, 35, 25, 40], (*blue, "left"): [80, 65, 85, 70]}
    for order in ("LRab", "LaRb", "RbLa", "LbRa"):
        rows, _ = read(td, _units(order), (540, 360))
        assert _by_line(rows) == watts and not any(r["note"] for r in rows) and {r["y_unit"] for r in rows} == {"W"}, (order, _by_line(rows), rows and rows[0])

    def bound(text):
        return lambda page, X, L, R: (page.draw_line((80, 132), (460, 132), color=BLUE, width=1, dashes="[5 3] 0"), page.insert_text((300, 126), text, fontsize=9, color=BLUE))
    for text in ("Delay limit 700 ms (right)", "limit 700 (ms)"):
        rows, _ = read(td, _units(extra=bound(text)), (540, 360))
        assert _by_line(rows) == {**watts, (*limit, "right"): [700]} and not any(r["note"] for r in rows), (text, _by_line(rows))
    ms = ((RED, "R", (200, 350, 250, 400)), (BLUE, "R", (800, 650, 850, 700)))
    rows, _ = read(td, _units(left=BLACK, right=BLUE, keys=("Pump A (ms)", "Pump B (ms)"), lines=ms), (540, 360))
    assert _by_line(rows) == {(*red, "right"): [200, 350, 250, 400], (*blue, "right"): [800, 650, 850, 700]} and not any(r["note"] for r in rows), _by_line(rows)
    rows, _ = read(td, _units(keys=("Pump A (left)", "Pump B (left, W)")), (540, 360))
    assert _by_line(rows) == watts, _by_line(rows)
    # the legend says the opposite of the colours of the axes: two printed statements against each other
    rows, fig = read(td, _units(left=RED, right=BLUE, keys=("Pump A (ms)", "Pump B (W)")), (540, 360))
    assert not rows, rows
    # nothing printed about the blue line: no value, and the red one stays
    rows, _ = read(td, _units(keys=None), (540, 360))
    assert _by_line(rows) == {(*red, "left"): [20, 35, 25, 40]} and "what is drawn in #0000ff belongs to" in rows[0]["panel_left_out"], (_by_line(rows), rows[0])
    rows, _ = read(td, _units("LaRb", keys=None, lines=((RED, "L", (20, 35, 25, 40)), (BLUE, "R", (800, 650, 850, 700)))), (540, 360))
    assert [bool(r["note"]) for r in rows] == [False] * 4 + [True] * 4 and all("only the order" in r["note"] for r in rows[4:]) and round(rows[4]["y"]) == 800, rows


def test_a_colour_that_both_axes_have(td):
    """Both axes red and no legend: red was struck from the left axis and then, the left list being empty, stayed with the right one. Eight values without a note. Nothing shows a side there."""
    rows, fig = read(td, _units(left=RED, right=RED, keys=None), (540, 360))
    assert not rows and "neither the print nor the drawing shows" in fig["panels_without_values"][0]["reason"], (_by_line(rows), fig)
    rows, _ = read(td, _units(left=RED, right=RED, keys=("Pump A (W)", "Pump B (ms)"), lines=((RED, "L", (20, 35, 25, 40)), (BLUE, "R", (800, 650, 850, 700)))), (540, 360))
    assert _by_line(rows) == {("line", "#ff0000", "left"): [20, 35, 25, 40], ("line", "#0000ff", "right"): [800, 650, 850, 700]}, _by_line(rows)


def test_level_titles_behind_the_numbers(td):
    """Titles printed level behind the numbers, in the colours of the axes: the plot had no value at all, because a title had to stand upright. The text of a legend there is still no title."""
    lines = ((RED, "L", (20, 35, 25, 40)), (BLUE, "R", (800, 650, 850, 700)))
    want = {("line", "#ff0000", "left"): [20, 35, 25, 40], ("line", "#0000ff", "right"): [800, 650, 850, 700]}
    for how in ("level", "up"):
        rows, _ = read(td, _units(right=BLUE, keys=None, titles=how, lines=lines), (540, 360))
        assert _by_line(rows) == want and not any(r["note"] for r in rows), (how, _by_line(rows), rows and rows[0])

    def key(page, X, L, R):                              # a sample stands before the text: an entry of a legend
        page.draw_line((464, 100), (482, 100), color=BLUE, width=1), page.insert_text((489, 103), "Perch", fontsize=7, color=BLUE)
    rows, _ = read(td, _units(left=BLACK, right=BLACK, keys=None, extra=key, lines=lines), (540, 360))
    assert not any(r["y_axis"] == "right" and not r["note"] for r in rows), rows


def test_the_colours_without_a_side_are_named_at_either_axis(td):
    """Three lines, and the print settles one. The two others were named when the left axis kept its line, and not when the right one did: there the reader saw only "no marks were found"."""
    three = lambda a, b, c: ((RED, a, (20, 35, 25, 40) if a == "L" else (200, 350, 250, 400)), (BLUE, b, (80, 65, 85, 70) if b == "L" else (800, 650, 850, 700)), ((0, 0.6, 0), "L", (50, 57, 45, 53)))
    for left, right, keeps, gone in ((RED, BLACK, "#ff0000", "#0000ff, #009900"), (BLACK, BLUE, "#0000ff", "#ff0000, #009900")):
        rows, fig = read(td, _units("LRabc", left=left, right=right, keys=None, lines=three("L", "L" if left == RED else "R", "L")), (540, 360))
        assert {r["colour"] for r in rows} == {keeps} and len(rows) == 4, rows
        said = f"what is drawn in {gone} belongs to: it has no values"
        for view in (rows[0]["panel_left_out"], json.dumps(fig), chart_values.text(fig, "a.csv", "a.json"), chart_values.as_csv(fig)):
            assert said in view, (keeps, view[:700])
        assert "no marks were found" not in json.dumps(fig), fig["panels_without_values"]


def test_numbers_in_a_font_of_drawings(td):
    """An independent review, with an older PyMuPDF: a file of matplotlib in Type 3 fonts has its numbers as text, and the reason said that they are not text. What is known is only that they were not read."""
    from plot_areas import Shape, _why_no_numbers
    box = lambda y: Shape({"type": "f", "fill": (0, 0, 0), "items": [("re", pymupdf.Rect(40, y, 45, y + 6), 1)]}, [], 1)
    why = _why_no_numbers((60, 30, 400, 240), "y", [], [box(y) for y in (40, 100, 160)])
    assert "Type 3" in why and "not as text" not in why, why


def test_the_numbers_of_the_next_plot_are_no_second_axis(td):
    """embed_7096: a plot whose neighbour has its numbers close to it lost all values: "the plot has two y axes". The tick marks of those numbers stand at the axis line of the neighbour. Control: the same numbers with
    tick marks at the edge of the plot are a second axis, and nothing says whose the line is."""
    def draw(whose):
        def go(page):
            p = Plot(page, (60, 30, 230, 240), [0, 2, 4, 6, 8], [0, 20, 40, 60, 80])
            for k in range(5):
                y = 220 - 40 * k
                page.insert_text((252, y + 3), str(30 + 10 * k), fontsize=8)
                page.draw_line((264, y), (268, y), color=BLACK, width=0.8) if whose == "next" else page.draw_line((230, y), (234, y), color=BLACK, width=0.8)
            if whose == "next":                          # an axis line without a frame, and marks printed as characters: no plot that is found
                page.draw_line((268, 220), (268, 60), color=BLACK, width=0.8)
                for k in range(6):
                    page.insert_text((280 + 15 * k, 200 - 20 * k), "l", fontsize=9, color=RED)
                for y in (180, 140):                     # the caps of an error bar at the edge, at the height of two of the numbers
                    page.draw_line((228.8, y), (231.2, y), color=RED, width=0.8)
                page.draw_line((230, 180), (230, 140), color=RED, width=0.8)
            p.line(UP, RED)
        return go
    rows, fig = read(td, draw("next"))
    assert _by_line(rows) == {("line", "#ff0000", None): [round(y, 2) for _, y in UP]} and not any("second y axis" in (r["note"] or "") for r in rows), (rows, fig and fig["panels_without_values"])
    rows, fig = read(td, draw("own"))
    assert not rows and "two y axes" in fig["panels_without_values"][0]["reason"], (rows, fig)


def test_numbers_that_are_no_text(td):
    """The reason must be true: "no scale is printed" was also said of numbers that are drawn as shapes (m332050). Control: a plot without any numbers."""
    def draw(page, shapes=True):
        for a, b in (((60, 40), (60, 240)), ((60, 240), (400, 240))):
            page.draw_line(a, b, color=BLACK, width=0.8)
        for k in range(5):
            x, y = 60 + 80 * k, 240 - 45 * k
            page.draw_line((x, 240), (x, 244), color=BLACK, width=0.8), page.draw_line((56, y), (60, y), color=BLACK, width=0.8)
            if shapes:
                for q in ((x - 2, 248), (44, y - 3)):          # a 4 of three edges
                    page.draw_polyline([q, (q[0] + 4, q[1] + 4), (q[0] + 2, q[1] + 7), q], color=None, fill=BLACK)
        for k in range(8):
            page.draw_circle((90 + 35 * k, 220 - 20 * k), 3, color=None, fill=RED)
    rows, fig = read(td, draw)
    assert not rows and "numbers beside its y axis are drawn as shapes" in fig["panels_without_values"][0]["reason"], fig
    rows, fig = read(td, lambda page: draw(page, False))
    assert not rows and "no y scale is printed at it" in fig["panels_without_values"][0]["reason"], fig


def test_labels_at_uneven_distances_from_their_marks(td):
    """gnuplot leaves a space before a positive number, so that -10 and 10 stand at different distances from their tick marks (g331008): the marks count, not the middle of the labels.
    And a mark on the left edge does not make the mirrored tick marks at the right a second axis. Control: a number too far from any mark."""
    def draw(page, off=1.0):
        xs = [60 + 45 * k for k in range(5)]
        for a, b in (((60, 50), (260, 50)), ((60, 250), (260, 250)), ((60, 50), (60, 250)), ((260, 50), (260, 250))):
            page.draw_line(a, b, width=0.5)
        for k, x in enumerate(xs):
            page.draw_line((x, 250), (x, 247), width=0.5)
            v = 10 * (k - 2)
            w = pymupdf.get_text_length(str(v), "helv", 8)
            page.insert_text((x - w / 2 + (off if v > -1 else 0), 262), str(v), fontsize=8)
        for k in range(5):
            y = 250 - 45 * k
            for x in (60, 257):
                page.draw_line((x, y), (x + 3, y), width=0.5)
            page.insert_text((44, y + 2.8), str(k), fontsize=8)
        for d in (-4, 4):                    # a mark on the left edge, its strokes longer than the tick marks
            page.draw_line((60, 130 + d), (66, 130 + d), color=(0, 0, 0), width=0.5)
        for k in range(8):
            page.draw_circle((80 + 20 * k, 230 - 15 * k), 2, color=None, fill=(0, 0, 1))
    rows, _ = read(td, draw)
    blue = [r for r in rows if r["colour"] == "#0000ff"]
    assert len(blue) == 8 and all(abs(r["x"] - (10 * (20 + 20 * k) / 45 - 20)) < 0.01 and abs(r["y"] - (20 + 15 * k) / 45) < 0.01 for k, r in enumerate(blue)), blue
    assert not any("tick marks were found" in (r["note"] or "") or "second y axis" in (r["note"] or "") for r in blue), blue[0]
    rows, _ = read(td, lambda page: draw(page, 2.6))
    assert all(r["x"] is None and "the scale of the x axis could not be read" in r["note"] for r in rows if r["colour"] == "#0000ff"), rows[:2]


def test_the_second_count_of_random_charts(td):
    """occurrences.py: one row for one observation, on its own axis; error bars need both ends; and only a sentence about the lost thing itself names it."""
    import occurrences
    import random_charts
    box = [0, 0, 100, 100]

    def truth(*series, ylim=(0, 2), bbox=box, ylabel=None):
        base = {"cats": None, "group": None, "name": None, "colour": "#ff0000", "mark": "marker"}
        return random_charts.Truth({"bbox": bbox, "xlim": [0, 2], "ylim": list(ylim), "xlog": False, "ylog": False, "xlabel": None, "ylabel": ylabel, "kind": "points", "series": [{**base, **s} for s in series]})

    def fig(*ms, without=()):
        axis = {"label": None, "calibrated": True, "scale": "linear", "printed_ticks": [0, 1, 2], "unit": None}
        measured = lambda m: {"how_obtained": "from the drawing", "measured_in": "f", "panel_there": m.get("there", 0), **({"y_axis": m["side"]} if "side" in m else {}),
                              "axes": {"x": axis, "y": {**axis, "label": m.get("ylabel")}}, "gaps": m.get("gaps", []), "not_measured": [],
                              "series": [{"name": None, "colour": s[0], "mark": s[1], "points": s[2]} for s in m["series"]]}
        return {"panels": [{"panel": 1 + m.get("there", 0), "name": None, "source_file": "a.pdf", "measurements": [measured(m)]} for m in ms], "panels_without_values": list(without)}
    run = lambda panels, f, boxes=None, **k: occurrences.score(panels, f, boxes or {("f", 0): box}, random_charts.overlap, **k)
    dot = lambda x, y, colour="#ff0000", **k: (colour, "marker (circle)", [{"x": x, "y": y, **k}])
    named = lambda c: {k: v for k, v in c.items() if k.startswith("missing: ")}

    # two axes on one place: B = 15 is lost, and a caution at A says nothing about it
    A, B = truth({"x": [0.5], "y": [0.5]}, ylabel="L"), truth({"x": [1], "y": [15], "colour": "#0000ff"}, ylim=(10, 20), ylabel="R")
    only = {"series": [dot(0.5, 0.5, note="nothing else looks like this mark, so it may be an annotation")], "ylabel": "L", "side": "left"}
    c = run([A, B], fig(only))
    assert (c["observations right"], c["observations missing"], named(c)) == (1, 1, {"missing: not named": 1}), c
    right = {"series": [dot(1, 15, "#0000ff")], "side": "right"}
    c = run([A, B], fig(only, {**right, "ylabel": "R"}))
    assert (c["observations right"], c["observations missing"], c["axis label right"], c["axis label wrong"]) == (2, 0, 2, 0), c
    c = run([A, B], fig(only, {**right, "ylabel": "L"}))
    assert (c["axis label right"], c["axis label wrong"]) == (1, 1), c
    c = run([A, B], fig({"series": [dot(0.5, 0.5), dot(1, 1, "#0000ff", note="no legend was found")], "side": "left"}))          # 15 given as 1 on the left scale
    assert (c["observations right"], c["rows wrong"], c["wrong: another note"], c["observations missing"]) == (1, 1, 1, 1), c

    # a reason counts for its own plot only, and no file names nothing
    two, boxes = [truth({"x": [1], "y": [1]}), truth({"x": [1], "y": [1.5]}, bbox=[120, 0, 220, 100])], {("f", 0): box, ("f", 1): [120, 0, 220, 100]}
    for panel, want in ((2, {"missing: this plot has no values, with a reason": 1}), (99, {"missing: not named": 1})):
        c = run(two, fig({"series": [dot(1, 1)]}, without=[{"panel": panel, "name": None, "reason": "no y scale is printed at it"}]), boxes)
        assert named(c) == want, (panel, c)
    assert named(run([two[0]], None)) == {"missing: not named": 1} and named(run([two[0]], None, report="- Figure 1: no values")) == {"missing: the figure has no file, and the report gives the reason": 1}

    # error bars: both ends, on every point that is drawn
    T = [truth({"x": [1], "y": [1], "lo": [0.5], "hi": [1.5], "xlo": [0.8], "xhi": [1.2]})]
    whole = {"y_low": 0.5, "y_high": 1.5, "x_low": 0.8, "x_high": 1.2}
    assert (lambda c: (c["upright error bar right"], c["level error bar right"], c["interval faults not named"]))(run(T, fig({"series": [dot(1, 1, **whole)]}))) == (1, 1, 0)
    c = run(T, fig({"series": [dot(1, 1, y_low=0.5, x_low=0.8, x_high=1.9)], "gaps": ["no series has a name: no legend was found"]}))
    assert (c["upright error bar partial"], c["level error bar wrong"], c["interval faults not named"]) == (1, 1, 2), c
    c = run(T, fig({"series": [("#0000ff", "line", [{"x": 0, "y": 0}])]}))
    assert (c["upright error bars drawn"], c["upright error bar lost with its point"], c["level error bars drawn"]) == (1, 1, 1), c
    T = [truth({"x": [1, 1], "y": [0.5, 1.5], "lo": [0.3, 1.3], "hi": [0.7, 1.7]})]
    c = run(T, fig({"series": [("#ff0000", "marker (circle)", [{"x": 1, "y": 0.5, "y_low": 1.3, "y_high": 1.7}, {"x": 1, "y": 1.5, "y_low": 0.3, "y_high": 0.7}])]}))
    assert (c["observations right"], c["upright error bar wrong"]) == (2, 2), c

    # two series at one place are two observations
    T = [truth({"x": [1], "y": [1]}, {"x": [1], "y": [1], "colour": "#0000ff"})]
    c = run(T, fig({"series": [dot(1, 1)]}))
    assert (c["observations right"], c["observations missing"], c["missing: not named"]) == (1, 1, 1), c


def test_random_chart_drawings(td):
    """Charts of known random data drawn by the plotting programs of this computer: no row without a note is wrong. pgfplots comes with the TeX that the
    other tests need; gnuplot and R are used when they are there."""
    import draw_charts_other
    import random_charts
    wrong, right = [], 0
    for program in draw_charts_other.available():
        draw_charts_other.draw(program, td / program, range(900, 930))
        for f in sorted((td / program).glob("[pgr]9*.pdf")):
            name, _, counts, bad = random_charts.one((str(f), str(td / "papers")))
            right += counts["right"]
            wrong += [(name, *b) for b in bad if not b[0].startswith("missing")]
    assert right > 1000 and not wrong, (right, wrong[:5])


TESTS = [f for name, f in list(globals().items()) if name.startswith("test_")]
