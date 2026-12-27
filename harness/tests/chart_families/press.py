"""Second PDF backend with explicit page geometry and unrounded input values."""
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor

FAMILIES = ("press_line", "press_scatter", "press_bar")


def draw(path, family, rng):
    page = Canvas(str(path), pagesize=(360, 252), invariant=1)
    page.setFont("Helvetica", 9)
    x0, y0, w, h = 49, 36, 289, 196
    n = rng.randint(4, 12)
    step = rng.choice([1, 5, 10, 100])
    axes = dict(box=[x0, 252-y0-h, x0+w, 252-y0], xlim=[0, n], ylim=[0, step*5],
                xscale="linear", yscale="linear")
    page.setLineWidth(.7)
    framed = bool(rng.getrandbits(1))
    if framed:
        page.rect(x0, y0, w, h)
    else:
        page.line(x0, y0, x0+w, y0)
        page.line(x0, y0, x0, y0+h)
    for i in range(n+1):
        x = x0 + w * i / n
        page.line(x, y0, x, y0-3)
        page.drawCentredString(x, y0-14, str(i))
    for j in range(6):
        y = y0 + h * j / 5
        page.line(x0-3, y, x0, y)
        page.drawRightString(x0-6, y-3, str(j * step))
    page.drawCentredString(x0+w/2, 7, "Elapsed time (s)")
    color = rng.choice(["#75427f", "#24699f", "#d9551e"])
    page.setStrokeColor(HexColor(color))
    page.setFillColor(HexColor(color))
    page.setLineWidth(1.5)
    path_obj = page.beginPath()
    points = []
    for i in range(n):
        x, y = i + .5, step * rng.uniform(.3, 4.7)
        u, v = x0 + w*x/n, y0 + h*y/(5*step)
        point = dict(axis=0, series="Signal", color=color, role="point",
                     x=x, y=y, px=u, py=252-v)
        if family == "press_bar":
            page.rect(u-.35*w/n, y0, .7*w/n, v-y0, fill=1, stroke=0)
            point.update(role="bar", base=0, value=y, width=.7)
        elif family == "press_line":
            (path_obj.lineTo if i else path_obj.moveTo)(u, v)
        else:
            page.circle(u, v, rng.choice([2, 2.5, 3]), fill=1, stroke=0)
        points.append(point)
    if family == "press_line":
        page.drawPath(path_obj)
    page.save()
    return dict(backend="reportlab", axes=[axes], points=points, variants=dict(framed=framed))
