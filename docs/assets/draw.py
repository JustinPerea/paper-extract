#!/usr/bin/env python3
"""Draw the README's pictures as SVG: wide and phone, light and dark.

    PAPER_EXTRACT_DOCLING=off .venv/bin/paper-extract run docs/example/paper.pdf --dir papers/example
    python3 docs/assets/draw.py papers/example

The example's words and values are read from the converted files. The test results are the constants below;
docs/results.md explains them. Needs pdftocairo (Poppler) and nothing outside Python's standard library.
"""
import csv
import json
import pathlib
import re
import subprocess
import sys
from html import escape

HERE = pathlib.Path(__file__).resolve().parent
PAGE = HERE.parent / "example/paper.pdf"

# docs/results.md
TOKENS = {"pdf": 66_000, "files": 8_000}        # median input tokens per question
CORRECT = {"pdf": 82, "files": 118, "of": 120}
PAPERS = [
    ("30 previously unseen papers on macOS", [
        ("99%+ of words accounted for", 30, 30),
        ("99.9%+ of words accounted for", 19, 30),
        ("Passed every required check", 3, 30),
    ]),
    ("85 papers used during development on Linux", [
        ("99%+ of words accounted for", 78, 84),
        ("99.9%+ of words accounted for", 54, 84),
        ("Passed every required check", 15, 85),
    ]),
]

THEMES = {
    "light": dict(ink="#1f2328", muted="#59636e", line="#d1d9e0", strong="#818b98", panel="#f6f8fa", accent="#0969da", soft="#ddf4ff",
                  off="#d1d9e0", ok="#1a7f37", scan="#9a6700", fail="#d1242f", paper="#ffffff", bg="#ffffff",
                  Glass="#d9601a", Stoneware="#1f6fd0", Steel="#00977a"),
    "dark": dict(ink="#f0f6fc", muted="#9198a1", line="#3d444d", strong="#656c76", panel="#151b23", accent="#4493f8", soft="#152c4d",
                 off="#3d444d", ok="#3fb950", scan="#d29922", fail="#f85149", paper="#e6e8eb", bg="#0d1117",
                 Glass="#e76624", Stoneware="#338ced", Steel="#00a888"),
}
SANS = '-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif'
MONO = 'ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,"Liberation Mono",monospace'


WIDE, PHONE = 760, 360
SHOWN = {WIDE: 838, PHONE: 360}     # GitHub's README column is 838 px wide in a window of 1280 px or more, and 638 px at 1000 px


class Drawing:
    def __init__(self, phone, theme):
        self.w, self.c, self.out = PHONE if phone else WIDE, THEMES[theme], []

    def raw(self, s):
        self.out.append(s)

    def rect(self, x, y, w, h, fill="none", stroke="none", r=6, sw=1, dash=""):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.raw(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{r}" fill="{self.c.get(fill, fill)}" stroke="{self.c.get(stroke, stroke)}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=13, fill="ink", bold=False, mono=False, anchor="start"):
        cls = " ".join(n for n, on in (("m", mono), ("b", bold)) if on)
        self.raw(f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{self.c.get(fill, fill)}"' + (f' class="{cls}"' if cls else "")
                 + (f' text-anchor="{anchor}"' if anchor != "start" else "") + f">{escape(s, quote=False)}</text>")

    def lines(self, x, y, rows, step=18, **kw):
        for k, row in enumerate(rows):
            self.text(x, y + k * step, row, **kw)

    def path(self, d, stroke="strong", sw=1.5, arrow=False, dash=""):
        self.raw(f'<path d="{d}" fill="none" stroke="{self.c.get(stroke, stroke)}" stroke-width="{sw}" stroke-linejoin="round"' + (' marker-end="url(#a)"' if arrow else "")
                 + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    def dot(self, x, y, fill, r=3):
        self.raw(f'<circle cx="{x:g}" cy="{y:g}" r="{r}" fill="{self.c.get(fill, fill)}"/>')

    def save(self, name, height, title):
        self.raw("</svg>")
        k = SHOWN[self.w] / self.w
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{SHOWN[self.w]}" height="{height * k:.0f}" viewBox="0 0 {self.w} {height:g}" role="img">'
                f"<title>{escape(title)}</title><style>text{{font-family:{SANS}}}.m{{font-family:{MONO}}}.b{{font-weight:600}}</style>"
                f'<defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto">'
                f'<path d="M1 1 7 4 1 7" fill="none" stroke="{self.c["strong"]}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker></defs>')
        (HERE / name).write_text(head + "\n" + "\n".join(self.out) + "\n")


def example(folder):
    out = pathlib.Path(folder) / "out"
    rows = [r for r in csv.DictReader((out / "charts/fig1.csv").open()) if r["mark"] == "line"]
    chart = {}
    for r in rows:
        chart.setdefault(r["series"], []).append((round(float(r["x"])), round(float(r["y"]))))
    md = (out / "paper.md").read_text()
    index = json.loads((out / "index.json").read_text())
    sizes = [(s["title"], s["tokens"]) for s in index["sections"][1:]] + [(f'{o["kind"].capitalize()} {o["number"]}', o["tokens"]) for o in index["objects"]]
    verdict = re.search(r"\*\*Verdict: (\w+)\*\*", (out / "validation_report.md").read_text())[1]
    return dict(chart=chart, sentence=md.split("## 2 Results\n\n")[1].split("\n")[0], table=(out / "tables/table01.csv").read_text().splitlines(), sizes=sizes, verdict=verdict)


def page_svg(box):
    """The part of the example page in box as shapes, so no font is needed to show it."""
    s = subprocess.run(["pdftocairo", "-svg", str(PAGE), "-"], check=True, capture_output=True, text=True).stdout
    s = re.sub(r"<\?xml.*?\?>|</?svg[^>]*>", "", s)
    s = re.sub(r'<use xlink:href="#glyph[^>]* y="([\d.]+)"/>', lambda m: m[0] if box[1] - 5 < float(m[1]) < box[3] + 5 else "", s)
    used = set(re.findall(r'xlink:href="#(glyph[\w-]+)"', s))
    s = re.sub(r'<g id="(glyph[\w-]+)">.*?</g>', lambda m: m[0] if m[1] in used else "", s, flags=re.S)
    s = re.sub(r"<g [^>]*>\s*</g>", "", s)
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"(\.\d\d)\d+", r"\1", s)).strip()


def crop(d, page, x, y, w, box):
    """Part of the page, w wide on the drawing. Returns its height and the scale."""
    x0, y0, x1, y1 = box
    k = w / (x1 - x0)
    h = (y1 - y0) * k
    d.rect(x, y, w, h, fill="paper", stroke="line")
    d.raw(f'<svg x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}">{page}</svg>')
    return h, k


def wrap(s, n):
    rows = [""]
    for word in s.split():
        if len(rows[-1]) + len(word) + 1 > n and rows[-1]:
            rows.append("")
        rows[-1] = (rows[-1] + " " + word).strip()
    return rows


def chart_table(d, chart, x, y, w, name_w, size=12, step=22, only=None, mark=None):
    xs = [p[0] for p in next(iter(chart.values()))]
    col = (w - name_w) / len(xs)
    d.text(x, y, "Minutes", size=size, fill="muted", mono=True)
    for k, v in enumerate(xs):
        d.text(x + name_w + (k + 1) * col, y, str(v), size=size, fill="muted", mono=True, anchor="end")
    for j, (name, pts) in enumerate((n, p) for n, p in chart.items() if not only or n in only):
        yy = y + (j + 1) * step
        d.dot(x + 4, yy - 4, name, 4)
        d.text(x + 14, yy, name, size=size, mono=True)
        for k, (_, v) in enumerate(pts):
            last = mark == name and k == len(pts) - 1
            if last:
                d.rect(x + w - 26, yy - 14, 32, 20, fill="soft", r=4)
            d.text(x + name_w + (k + 1) * col, yy, f"{v}°" if last else str(v), size=size, mono=True, anchor="end", bold=last)


CROP = (62, 330, 550, 700)       # the results of the example, in points of its page


def hero(theme, ex, page, phone):
    d = Drawing(phone, theme)
    d.text(0, 13, "The page", bold=True)
    h, k = crop(d, page, .5, 24, (360 if phone else 366) - 1, CROP)
    X, W, y = (0, 360, 24 + h + 34) if phone else (410, 350, 13)
    d.text(X, y, "What your agent reads", bold=True)
    y += 11
    regions = [366, 488, 641]                                        # text, chart and table: the middle of each on the page
    blocks = [("paper.md", 76 if phone else 50), ("charts/fig1.csv", 100 if phone else 76), ("tables/table01.csv", 86 if phone else 77)]
    gap = 14 if phone else (h - sum(b[1] for b in blocks) - 3 * 18) / 2
    for j, (name, bh) in enumerate(blocks):
        d.text(X, y + 12, name, size=12, fill="muted", mono=True)
        top = y + (20 if phone else 18)
        d.rect(X + .5, top, W - 1, bh, fill="panel")
        if j == 0:
            d.lines(X + 12, top + (23 if phone else 20), wrap(ex["sentence"], 46 if phone else 60), size=13 if phone else 11.8)
        elif j == 1:
            chart_table(d, ex["chart"], X + 12, top + (21 if phone else 17), W - 28, 96, step=22 if phone else 17.5)
        else:
            d.lines(X + 12, top + (19 if phone else 17), ex["table"], size=12, mono=True, step=19 if phone else 17.5)
        if not phone:
            d.path(f"M374 {24 + (regions[j] - CROP[1]) * k:g}h28", arrow=True)
        y = top + bh + gap
    y = (y - gap if phone else 24 + h) + 18
    d.rect(.5, y, d.w - 1, 64 if phone else 40, stroke="line")
    d.dot(20, y + 20.5, "ok", 9)
    d.raw(f'<path d="M16 {y + 20.5:g}l3 3 5.5-6" fill="none" stroke="{d.c["bg"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>')
    d.text(37, y + 25, ex["verdict"], bold=True)
    d.text(80, y + 25, "Checked against the PDF. Every word and" if phone else "Checked against the PDF. Every word and number it prints was found in paper.md.", fill="muted")
    if phone:
        d.text(80, y + 45, "number it prints was found in paper.md.", fill="muted")
    d.save(f"hero-{'phone-' if phone else ''}{theme}.svg", y + (65 if phone else 41), "A page of an example paper beside the text, chart values and table that paper-extract wrote from it")


def reading(theme, ex, phone):
    d = Drawing(phone, theme)
    W = 360 if phone else 228
    H = 156
    heads = [("Index", "what is in the paper, and its size"), ("One section", "only the part it needs"), ("One figure or table", "the values behind it")]
    d.text(0, 13, "Question: how warm is the tea in the", size=13, fill="muted") if phone else d.text(0, 13, "Question: how warm is the tea in the steel cup after 60 minutes?", fill="muted")
    if phone:
        d.text(0, 31, "steel cup after 60 minutes?", fill="muted")
    y0 = 58 if phone else 44
    for k, (head, sub) in enumerate(heads):
        h = [H, 116, 92][k] if phone else H
        x, y = (0, y0) if phone else (k * (W + 38), y0)
        d.text(x, y, head, bold=True, size=14)
        d.text(x, y + 18, sub, size=12, fill="muted")
        top = y + 28
        d.rect(x + .5, top, W - 1, h, fill="panel")
        if k == 0:
            for j, (name, n) in enumerate(ex["sizes"]):
                yy = top + 25 + j * 23
                if name == "2 Results":
                    d.rect(x + 6, yy - 16, W - 12, 23, fill="soft", r=4)
                d.text(x + 14, yy, name, bold=name == "2 Results")
                d.text(x + W - 14, yy, f"{n} tokens", size=12, fill="muted", anchor="end")
        elif k == 1:
            d.text(x + 14, top + 25, "2 Results", bold=True)
            rows = wrap(ex["sentence"], 46 if phone else 29)
            if not phone:
                rows = rows[:5]
            d.raw(f'<text x="{x + 14:g}" y="{top + 49:g}" font-size="13" fill="{d.c["ink"]}"><tspan class="b" fill="{d.c["accent"]}">Figure 1</tspan>{escape(rows[0].removeprefix("Figure 1"))}</text>')
            d.lines(x + 14, top + 69, rows[1:], step=20)
        else:
            d.text(x + 14, top + 25, "Figure 1", bold=True)
            d.text(x + W - 14, top + 25, "°C, measured", size=12, fill="muted", anchor="end")
            if phone:
                chart_table(d, ex["chart"], x + 14, top + 50, W - 34, 84, only=["Steel"], mark="Steel")
            else:
                pts = ex["chart"]["Steel"]
                d.dot(x + 18, top + 46, "Steel", 4)
                d.text(x + 28, top + 50, "Steel", mono=True, size=12)
                for j, (a, b) in enumerate(pts[-4:]):
                    yy, last = top + 73 + j * 22, j == 3
                    if last:
                        d.rect(x + 6, yy - 16, W - 12, 23, fill="soft", r=4)
                    d.text(x + 14, yy, f"{a} minutes", size=12, mono=True, bold=last)
                    d.text(x + W - 14, yy, f"{b}", size=12, mono=True, anchor="end", bold=last)
        if k < 2:
            if phone:
                d.path(f"M180 {top + h + 6}v18", arrow=True)
            else:
                d.path(f"M{x + W + 8} {top + h / 2}h22", arrow=True)
        y0 = top + h + 46 if phone else y0
    y = (y0 - 14 if phone else top + H + 50)
    d.text(0, y, "Input tokens for one question in our reading test, median" if not phone else "Median input tokens per question", bold=True, size=14)
    if phone:
        d.text(0, y + 18, "in our reading test", size=12, fill="muted")
        y += 18
    full = 360 if phone else 410
    for k, (key, name) in enumerate((("pdf", "Plain text of the PDF"), ("files", "paper-extract files"))):
        yy = y + 18 + k * (66 if phone else 40)
        bx = 0 if phone else 152
        by = yy + 22 if phone else yy
        bw = full * TOKENS[key] / TOKENS["pdf"]
        d.text(0, yy + (13 if phone else 18), name)
        right = f'{CORRECT[key]} of {CORRECT["of"]} correct answers'
        d.text(d.w, yy + (13 if phone else 18), right, bold=key == "files", anchor="end")
        d.rect(bx, by, bw, 26, fill="accent" if key == "files" else "off", r=4)
        label = f"about {TOKENS[key]:,}"
        d.text(bx + (bw + 8 if key == "files" else 10), by + 18, label, bold=key == "files")
    d.save(f"reading-{'phone-' if phone else ''}{theme}.svg", by + 28, "What an agent reads: the index, one section, then one figure or table")


def results(theme, phone):
    d = Drawing(phone, theme)
    x0, full = (0, 360) if phone else (206, 430)
    y = 0
    for heading, rows in PAPERS:
        d.text(0, y + 15, heading, bold=True, size=14)
        y += 28
        attempted = rows[-1][2]
        pitch = full / attempted
        for k, (name, n, of) in enumerate(rows):
            by = y + 22 if phone else y + 2
            last = k == 2
            d.text(0, y + (14 if phone else 18), name, bold=last)
            d.text(d.w, y + (14 if phone else 18), f"{n} of {of} papers", bold=True, anchor="end")
            for j in range(attempted):
                if j < of:
                    d.raw(f'<rect x="{x0 + j * pitch:.2f}" y="{by}" width="{pitch * .62:.2f}" height="22" rx="1" fill="{d.c[("ok" if last else "accent") if j < n else "off"]}"/>')
                else:
                    d.raw(f'<rect x="{x0 + j * pitch + .5:.2f}" y="{by + .5}" width="{pitch * .62 - 1:.2f}" height="21" rx="1" fill="none" stroke="{d.c["strong"]}" stroke-width=".8"/>')
            y += 58 if phone else 38
        y += 8
    d.save(f"results-{'phone-' if phone else ''}{theme}.svg", by + 24, "Word coverage and required checks on previously unseen papers and papers used during development")


def node(d, x, y, w, h, head, sub, stroke="line", fill="panel"):
    d.rect(x + .5, y + .5, w - 1, h - 1, fill=fill, stroke=stroke, r=8)
    d.text(x + 14, y + 25, head, bold=True, size=14)
    d.lines(x + 14, y + 45, sub, size=12.5, fill="muted", step=17)


VERDICTS = [("PASS", "ok", ["Every check that can fail the run", "passed. Warnings can remain."]), ("SCAN", "scan", ["The same, but against OCR text.", "Compare it with the page images."]),
            ("FAIL", "fail", ["A check failed or a step stopped.", "The report says where to look."])]


def verdict(d, x, y, w, k):
    name, color, rows = VERDICTS[k]
    d.rect(x + .5, y + .5, w - 1, 73, stroke="line", r=8)
    cx, cy = x + 23, y + 21
    d.dot(cx, cy, color, 8)
    mark = ["M-3.6 .2l2.4 2.4 4.8-5.2", "M-3.6 0h7.2", "M-2.8-2.8l5.6 5.6M2.8-2.8l-5.6 5.6"][k]
    d.raw(f'<path transform="translate({cx:g} {cy:g})" d="{mark}" fill="none" stroke="{d.c["bg"]}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
    d.text(x + 38, y + 26, name, bold=True, size=14)
    d.lines(x + 14, y + 47, rows, size=12.5, fill="muted", step=17)


def pipeline(theme, phone):
    d = Drawing(phone, theme)
    texts = [("Your paper", ["PDF, arXiv ID,", "DOI or link"]), ("LaTeX source", ["tried first when the", "paper has it"]), ("PDF", ["text and layout, or", "OCR for a scan"]),
             ("Markdown, CSV, JSON", ["text, tables, equations", "and chart values"]), ("Check", ["words, numbers, table", "rows and structure"])]
    if phone:
        node(d, 0, 0, 360, 60, "Your paper", ["PDF, arXiv ID, DOI or link"])
        d.path("M84 64v26", arrow=True)
        d.path("M276 64v26", arrow=True)
        node(d, 0, 94, 168, 76, *texts[1])
        node(d, 192, 94, 168, 76, *texts[2])
        d.path("M171 132h17", arrow=True, dash="4 3")
        d.text(0, 189, "If the source is missing or fails, it reads the PDF.", size=12, fill="muted")
        d.path("M84 198v22", arrow=True)
        d.path("M276 198v22", arrow=True)
        node(d, 0, 224, 360, 60, "Markdown, CSV, JSON", ["text, tables, equations and chart values"])
        d.path("M180 288v22", arrow=True)
        node(d, 0, 314, 360, 60, "Check against the original PDF", ["words, numbers, table rows and structure"], stroke="accent", fill="soft")
        d.path("M180 378v22", arrow=True)
        for k in range(3):
            verdict(d, 0, 404 + k * 84, 360, k)
        height = 404 + 2 * 84 + 75
    else:
        w = [124, 152, 152, 178, 166]
        x = [0, 170, 170, 368, 594]
        y = [57, 0, 114, 57, 57]
        for k in range(5):
            node(d, x[k], y[k], w[k], 76, *texts[k], stroke="accent" if k == 4 else "line", fill="soft" if k == 4 else "panel")
        d.path("M128 86h19V38h19", arrow=True)
        d.path("M128 104h19v48h19", arrow=True)
        d.path("M192 80v30", arrow=True, dash="4 3")
        d.text(201, 99, "missing or fails", size=12, fill="muted")
        d.path("M326 38h19v48h19", arrow=True)
        d.path("M326 152h19v-48h19", arrow=True)
        d.path("M550 95h40", arrow=True)
        d.path("M62 137v79H650V137", arrow=True, stroke="accent")
        d.text(368, 208, "the original PDF, to compare with", size=12, fill="muted")
        d.path("M700 137v99H121v18", arrow=True)
        d.path("M380 236v18", arrow=True)
        d.path("M639 236v18", arrow=True)
        for k in range(3):
            verdict(d, k * 259, 258, 242, k)
        height = 258 + 75
    d.save(f"pipeline-{'phone-' if phone else ''}{theme}.svg", height, "How paper-extract converts and checks a paper")


STEPS = {
    "search": ("Search by question", ["Exa is one of several", "options"], True),
    "library": ("Shared library", ["look there before", "converting"], True),
    "paper": ("Give it a paper", ["PDF, arXiv ID, DOI", "or link"], False),
    "convert": ("Convert and check", ["files and a report", ""], False),
    "read": ("Your agent reads it", ["index, section, then", "figure or table"], False),
    "repair": ("Repair small errors", ["when the printed page", "supports it"], True),
    "share": ("Share a conversion", ["after it passes review", ""], True),
}


def roadmap(theme, phone):
    d = Drawing(phone, theme)

    def step(name, x, y, w, h):
        head, sub, planned = STEPS[name]
        d.rect(x + .75, y + .75, w - 1.5, h - 1.5, fill="none" if planned else "soft", stroke="strong" if planned else "accent", r=8, sw=1.25, dash="5 4" if planned else "")
        d.text(x + 14, y + 25, head, bold=True, size=14)
        d.lines(x + 14, y + 45, [r for r in sub if r] if phone else [" ".join(sub).strip()], size=12.5, fill="muted", step=17)

    def legend(x, y):
        d.rect(x + .75, y + .75, 22, 14, fill="soft", stroke="accent", r=4, sw=1.25)
        d.text(x + 32, y + 12.5, "Works today")
        d.rect(x + .75, y + 24.75, 22, 14, stroke="strong", r=4, sw=1.25, dash="4 3")
        d.text(x + 32, y + 36.5, "Planned")

    dash = dict(arrow=True, dash="4 3")
    if phone:
        w, h, r = 170, 80, 190                      # today on the left, planned on the right
        for name, x, y in (("paper", 0, 0), ("search", r, 0), ("library", r, 110), ("convert", 0, 220), ("read", 0, 330), ("repair", r, 330), ("share", r, 440)):
            step(name, x, y, w, h)
        d.path("M85 84v132", arrow=True)
        d.path("M275 84v22", **dash)
        d.path("M275 194v66H174", **dash)
        d.text(285, 224, "not there", size=12, fill="muted")
        d.text(285, 240, "yet", size=12, fill="muted")
        d.path("M85 304v22", arrow=True)
        d.path("M174 280h101v46", **dash)
        d.path("M275 414v22", **dash)
        legend(0, 462)
        height = 521
    else:
        w, h, x, y = 226, 62, [0, 267, 534], [0, 104, 208]
        for name, i, j in (("search", 0, 0), ("library", 1, 0), ("paper", 0, 1), ("convert", 1, 1), ("read", 2, 1), ("repair", 1, 2), ("share", 2, 2)):
            step(name, x[i], y[j], w, h)
        d.path("M230 31h33", **dash)
        d.path("M380 66v34", **dash)
        d.text(390, 87, "not there yet", size=12, fill="muted")
        d.path("M497 31H647V100", **dash)
        d.text(507, 23, "already converted", size=12, fill="muted")
        d.path("M230 135h33", arrow=True)
        d.path("M497 135h33", arrow=True)
        d.path("M380 170v34", **dash)
        d.path("M497 239h33", **dash)
        legend(0, 219)
        height = 271
    d.save(f"roadmap-{'phone-' if phone else ''}{theme}.svg", height, "What paper-extract does today and what is planned")


def main():
    ex, page = example(sys.argv[1]), page_svg(CROP)
    for theme in THEMES:
        for phone in (False, True):
            hero(theme, ex, page, phone)
            reading(theme, ex, phone)
            results(theme, phone)
            pipeline(theme, phone)
            roadmap(theme, phone)


if __name__ == "__main__":
    main()
