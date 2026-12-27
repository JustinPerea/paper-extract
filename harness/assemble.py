#!/usr/bin/env python3
"""Stage 5: assemble the agent-ready paper.

Combines pandoc prose (work/body.tex), parsed tables, agent-authored figure/equation
transcriptions (agent/), verbatim prompts and the bibliography into out/paper.md, and writes
sidecar files: references.json, equations.json, source_comments.md, figures/*.png.
usage: assemble.py <paper_dir>
"""
import json, pathlib, re, shutil, subprocess, sys, unicodedata
import drawn
from figsource import PGFPLOTS_INTRO, PGFPLOTS_SOURCE, chart_stem, pgfplots_note, pgfplots_warning, preview_angle
from safetext import clean, code, esc, esc_with_addresses, fence, rich
from texmath import cell_to_text, small_script, tex_to_text
import latex_tables
from meaning import render_equation
from views import Views, auto_header, count_tokens

P = pathlib.Path(sys.argv[1]).resolve()
W, A, O = P / "work", P / "agent", P / "out"
(O / "validation_report.md").unlink(missing_ok=True)      # it describes the text this run replaces
shutil.rmtree(O / "figures", ignore_errors=True)  # regenerated in full: no images from earlier runs
(O / "figures").mkdir(parents=True)
# Agent-curated sidecars: plotted data (figure JSON) and executable code derived from the paper.
for sub, dest in (("data", O / "figures"), ("code", O / "code")):
    for f in sorted((A / sub).glob("*")) if (A / sub).is_dir() else []:
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest / f.name)
man = json.loads((W / "manifest.json").read_text())
meta = json.loads((P / "raw/metadata.json").read_text())
tables = latex_tables.main(P)



# Text of the paper that is Markdown already (safetext.esc), while pandoc's own HTML and escapes around it are changed: each piece stands there as a mark, and is put back at the end
done = []


def keep(markdown):
    done.append(markdown)
    return f"\ue010{len(done) - 1}\ue011"


def put_back(text):
    while (t := re.sub("\ue010(\\d+)\ue011", lambda m: done[int(m.group(1))], text)) != text:
        text = t
    return text


def close_address_emphasis(blocks):
    """A final break inside the italic addresses puts two spaces before the closing
    star in Markdown. The end of the centered paragraph already ends that line."""
    if len(blocks) < 2 or blocks[1] != {"t": "Para", "c": [{"t": "Str", "c": "ZZABSTRACTZZ"}]}:
        return
    center = blocks[0]
    if center["t"] != "Div" or center["c"][0][1] != ["center"]:
        return
    paragraphs = center["c"][1]
    if len(paragraphs) != 1 or paragraphs[0]["t"] != "Para":
        return
    inlines = paragraphs[0]["c"]
    # The names end with a break, then come the first mark and the italic addresses.
    if [x["t"] for x in inlines[-3:]] != ["LineBreak", "Span", "Emph"]:
        return
    address = inlines[-1]["c"]
    if [x["t"] for x in address[-2:]] == ["Span", "LineBreak"]:
        address.pop()


def pandoc(tex):
    """(Markdown, or None when pandoc cannot read it; its message). --sandbox: the text is untrusted; pandoc may read only what it is given. It goes through pandoc's syntax tree,
    where a link and a listing are what they are: the address of each link of the LaTeX goes on the list (links), and a listing gets a fence, because four spaces before a line are a
    listing for some readers and the next paragraph of a list for others."""
    run = lambda *args, **k: subprocess.run(["pandoc", "--sandbox", *args], capture_output=True, text=True, **k)
    cp = run("-f", "latex", "-t", "json", input=clean(tex))
    if cp.returncode:
        return None, cp.stderr.strip()
    tree = json.loads(cp.stdout)
    if man.get("abstract_in_body") and man["title_block"].get("title_from_body"):
        close_address_emphasis(tree["blocks"])
    todo = [tree["blocks"]]
    while todo:
        x = todo.pop()
        if isinstance(x, dict) and x.get("t") == "Link" and re.match(r"(?i)(?:https?|ftp)://|mailto:", x["c"][2][0]):
            x["c"][2] = [x["c"][2][0].replace("(", "%28").replace(")", "%29"), ""]
            links.add(x["c"][2][0])
        elif isinstance(x, dict) and x.get("t") == "CodeBlock" and x["c"][0] == ["", [], []]:          # with any setting pandoc writes the fence itself
            x["c"][0][1] = ["code"]
        todo += [v for v in (x.values() if isinstance(x, dict) else x) if isinstance(v, (dict, list))]
    cp = run("-f", "json", "-t", "gfm", "--wrap=none", "--shift-heading-level-by=1", input=json.dumps(tree))
    return (cp.stdout, "") if cp.returncode == 0 else (None, cp.stderr.strip())


links = set()           # the addresses of the links that the LaTeX has


def paragraphs(tex):
    """The text cut at blank lines that stand outside every group and environment."""
    out, cur, depth = [], [], 0
    for par in re.split(r"(\n\s*\n)", tex):
        depth += len(re.findall(r"(?<!\\)\{|\\begin\s*\{", par)) - len(re.findall(r"(?<!\\)\}|\\end\s*\{", par))
        cur.append(par)
        if depth <= 0 and par.strip():
            out.append("".join(cur))
            cur, depth = [], 0
    return out + (["".join(cur)] if cur else [])


def own_text(tex):
    """A paragraph read by our own reader. pandoc escapes what would be HTML or a link in Markdown; here nobody has."""
    return keep(rich(cell_to_text(tex), start=True))


def by_items(tex):
    """A paragraph with a list that pandoc cannot read as a whole: the text before it, each item with its number, and the text after it. None when it holds no list."""
    m = re.search(r"\\begin\s*\{(enumerate|itemize)\}(.*)\\end\s*\{\1\}", tex, re.S)
    if not m or "\\begin" in m.group(2):
        return None
    read = lambda t: (pandoc(t)[0] or own_text(t)).strip()
    items = [t for t in re.split(r"\\item(?![A-Za-z])", m.group(2))[1:] if t.strip()]
    lines = [f"{f'{k}.' if m.group(1) == 'enumerate' else '-'} " + read(t).replace("\n\n", "\n\n    ") for k, t in enumerate(items, 1)]
    return "\n\n".join(x for x in (read(tex[:m.start()]), "\n\n".join(lines), read(tex[m.end():])) if x)


_body = re.sub("[\ue010\ue011]", "", (W / "body.tex").read_text())
_md, _said = pandoc(_body)
unread = []             # paragraphs that pandoc cannot read: their words are kept by our own reader, without lists and notes
if _md is None:
    _parts = []
    for _par in paragraphs(_body):
        _one, _why = pandoc(_par)
        if _one is None:
            unread.append(_why.splitlines()[1] if len(_why.splitlines()) > 1 else _why[:200])
            _one = by_items(_par) or own_text(re.sub(r"\\(?:section|subsection|subsubsection)\*?\s*\{", r"{", _par))
        # every piece numbers its notes from 1
        _n = len(re.findall(r"(?m)^\[\^\d+\]:", "\n".join(_parts)))
        _parts.append(re.sub(r"\[\^(\d+)\]", lambda m: f"[^{int(m.group(1)) + _n}]", _one.strip("\n")))
    _md = "\n\n".join(_parts) + "\n"
    print(f"WARNING: pandoc could not read {len(unread)} paragraph(s): {'; '.join(unread[:3])}")
(W / "pandoc.md").write_text(_md)
md = (W / "pandoc.md").read_text()
md = re.sub(r"\$`(.+?)`\$", lambda m: keep(esc(tex_to_text(m.group(1).replace("\n", " ")))), md, flags=re.S)
md = re.sub(r"(?m)^ZZBULLETZZ ", "- ", md)
# \\'{\\i} in a word is the letter í, not a dotless i with an accent beside it: Rodríguez can be searched for
md = re.sub("(?<=[^\\W\\d_])\u0131([\u0300-\u0308])|\u0131([\u0300-\u0308])(?=[^\\W\\d_])", lambda m: unicodedata.normalize("NFC", "i" + (m.group(1) or m.group(2))), md)
md = re.sub(r"(?m)^<div class=\"[\w-]+\">\n\n?|^</div>\n?", "", md)  # wrappers pandoc keeps for unknown environments


def table_of(html):
    """A table that pandoc can only give as HTML (a tabular outside a table float, with cells over several columns), as a Markdown table."""
    from html.parser import HTMLParser
    rows = []

    class Cells(HTMLParser):
        open = None

        def handle_starttag(self, tag, attrs):
            if tag == "tr":
                rows.append([])
            elif tag in ("td", "th") and rows:
                self.open = [[], int(dict(attrs).get("colspan") or 1)]

        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.open:
                rows[-1] += [keep(esc(put_back(" ".join("".join(self.open[0]).split())), cell=True))] + [""] * (self.open[1] - 1)
                self.open = None

        def handle_data(self, data):
            if self.open:
                self.open[0].append(data)
    Cells().feed(html)
    rows = [r for r in rows if any(r)]
    if not rows:
        return ""
    width = max(map(len, rows))
    rows = [r + [""] * (width - len(r)) for r in rows]
    return "\n".join(["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width] + ["| " + " | ".join(r) + " |" for r in rows[1:]])


def plain_html(text):
    """The HTML pandoc falls back to, as plain text: CO<sub>2</sub> is CO₂, 1<sup>st</sup> is 1^{st}, an address without http:// is the address."""
    text = re.sub(r"<(sub|sup)>(.*?)</\1>", lambda m: keep(small_script(esc(m.group(2).replace("\\", "")), "sub" if m.group(1) == "sub" else "super")), text)
    text = re.sub(r'<a href="([^"]*)" class="uri">(.*?)</a>', lambda m: m.group(2) if m.group(2).strip() == m.group(1).strip() else f"[{m.group(2)}]({m.group(1)})", text)
    while (t := re.sub(r"<span(?: [\w-]+=\"[^\"]*\")*>((?:(?!</?span).)*)</span>", r"\1", text)) != text:
        text = t
    text = re.sub(r"<table>.*?</table>", lambda m: table_of(m.group(0)), text, flags=re.S)
    return re.sub(r"(?<!\\)</?(?:u|a|div|span|p|br)(?:\s[^<>]*)?/?>", "", text)          # the paper's own "<a>" comes as \\<a>


def unescape_prose(text):
    """Pandoc's defensive escapes outside code: \\[11, 7\\] (reads like LaTeX display math), Task \\#1, a \\* b, and
    small-caps spans. Only escapes whose removal cannot start a link, heading or emphasis are removed."""
    def fix(s):
        s = re.sub(r'<span class="smallcaps">(.*?)</span>', r"\1", s)
        s = s.replace("<!-- -->", "")      # pandoc's separator between adjacent inline pieces ("3×<!-- -->3")
        s = re.sub(r"(?<=[A-Za-z0-9])\\_(?=[A-Za-z0-9])", "_", s)   # intraword _ cannot start emphasis
        s = re.sub(r"\\\[([^\[\]\n]*?)\\\](?![(\[:])", lambda m: "[" + m.group(1) + "]" if not m.group(1).startswith("^") else m.group(0), s)
        s = re.sub(r"\\\((\w{1,5})\\\)", r"(\1)", s)               # \(ii\): no list of Markdown has such labels
        s = re.sub(r"(?m)(?<=\S)\\#", "#", s)
        return re.sub(r"(?<= )\\\*(?= )", "*", s)
    parts = re.split(r"(```.*?```|`[^`\n]+`)", text, flags=re.S)
    return "".join(p if k % 2 else fix(plain_html(p)) for k, p in enumerate(parts))


md = put_back(unescape_prose(md))
float_notes = {}
md = re.sub(r"ZZ(FIGURE|TABLE)(\w+?)ZZ((?:\[\^\d+\])+)",
            lambda m: float_notes.__setitem__(m.group(2), m.group(3)) or f"ZZ{m.group(1)}{m.group(2)}ZZ", md)
missing = []
V = Views(O, meta, man)
V.links |= links
part, parts = V.part, V.parts


def agent_file(rel):
    f = A / rel
    if f.exists():
        return V.settled(f.read_text().strip())
    missing.append(rel)
    return None


def _safe_fig_src(s):
    """Resolve a manifest figure source path and confine it to raw/src or work/pages."""
    cand = (P / "raw/src" / s).resolve()
    allowed = ((P / "raw/src").resolve(), (P / "work/pages").resolve())
    return cand if any(cand.is_relative_to(r) for r in allowed) else None


def render_images(f):
    """Rasterize/copy each source image; figures drawn in TeX get the rendered PDF page instead."""
    fid, images = f["id"], []
    for k, s in enumerate(f.get("sources") or []):
        src = _safe_fig_src(s)
        if src is None or not src.is_file():
            continue
        name = fid if k == 0 else f"{fid}_{k + 1}"
        if src.suffix.lower() == ".pdf":
            subprocess.run(["pdftoppm", "-png", "-r", "150", "-singlefile", str(src), str(O / f"figures/{name}")], check=True)
            if angle := preview_angle(f, k):
                # TeX angles are counterclockwise. Permute the fresh pixels once, leaving the measured PDF alone.
                import numpy as np
                import pymupdf
                path = O / f"figures/{name}.png"
                pix = pymupdf.Pixmap(str(path))
                rgb = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                turned = pymupdf.Pixmap(pix.colorspace, pix.height, pix.width, np.rot90(rgb, angle // 90).tobytes(), pix.alpha)
                turned.set_dpi(pix.yres, pix.xres)
                turned.save(str(path))
            images.append(f"figures/{name}.png")
        elif src.suffix.lower() in (".png", ".jpg", ".jpeg"):
            shutil.copy2(src, O / f"figures/{name}{src.suffix.lower()}")
            images.append(f"figures/{name}{src.suffix.lower()}")
    crop = W / "figsrc" / f"{fid}.pdf"           # a figure drawn in the LaTeX, cropped from the PDF by chart_points
    if not images and crop.exists():
        subprocess.run(["pdftoppm", "-png", "-r", "200", "-singlefile", str(crop), str(O / f"figures/{fid}")], check=True)
        images.append(f"figures/{fid}.png")
    if not images and f.get("page"):
        p = f["page"]
        subprocess.run(["pdftoppm", "-png", "-r", "110", "-f", p, "-l", p, "-singlefile", str(P / "raw/paper.pdf"),
                        str(O / f"figures/{fid}_page{p}")], check=True)
        images.append(f"figures/{fid}_page{p}.png")
    return images


def pgfplots_block(f, warning):
    """Keep every typed pair in the JSON. The Markdown table has one row per distinct x."""
    pg = f["pgfplots"]
    xs = list(dict.fromkeys(x for s in pg["series"] for x, _ in s["points"]))
    names = [s["legend"] or f"series {k + 1}" for k, s in enumerate(pg["series"])]
    lines = [] if warning else [PGFPLOTS_INTRO, ""]
    ax = pg["axis"]
    if ax:
        lines += [" · ".join(f"{k.replace('label', '-axis')}: {esc(str(v))}" for k, v in ax.items()), ""]
    row = lambda cells: "| " + " | ".join(esc(str(c), cell=True) for c in cells) + " |"
    lines += [row([ax.get("xlabel", "x")] + names), "|" + "---|" * (len(names) + 1)]
    for x in xs:
        vals = [next((y for xx, y in s["points"] if xx == x), "") for s in pg["series"]]
        lines.append(row([x] + vals))
    if not (A / "data" / f"{f['id']}.json").exists():
        status = {"table_status": "unverified", "table_warning": warning} if warning else {}
        data = {"source": PGFPLOTS_SOURCE, **status, **pg}
        (O / "figures" / f"{f['id']}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return "\n".join(lines)


def pgfplots_in_transcription(f, body):
    """True when a table of the transcription has, for every x the pgfplots source types, the row x | y1 | y2 ...
    with exactly the typed strings: the automatic table would then only repeat it."""
    pg = f["pgfplots"]
    rows = {tuple(c.strip() for c in l.strip().strip("|").split("|")) for l in (body or "").splitlines() if l.startswith("|")}
    xs = list(dict.fromkeys(x for s in pg["series"] for x, _ in s["points"]))
    return bool(xs) and all(tuple([x] + [next((y for xx, y in s["points"] if xx == x), "") for s in pg["series"]]) in rows
                            for x in xs)


def vector_text_block(f):
    """Fallback for vector figures with no transcription: the text printed inside them, in PDF block order, after the
    labels the LaTeX sets around the panels."""
    out, srcs, touching = [], f.get("sources") or [], False
    if f.get("source_text"):
        out.append(f"- around the panels (typed in the LaTeX): {esc(f['source_text'])}")
    paths = [(k, s, W / "charts" / f"{chart_stem(s)}.json") for k, s in enumerate(srcs)]
    if not paths:
        paths = [(0, f["id"], W / "charts" / f"{f['id']}.json")]
    for k, s, cj in paths:
        if cj.exists():
            data = json.loads(cj.read_text())
            blocks = [drawn.shown(b) for b in drawn.kept(P, man, f, data)]
            touching |= any(b.get("digits_in_a_row") for b in data.get("text_blocks") or [])
            if blocks:
                out += ([f"Panel {k + 1} ({code(s)}):"] if len(srcs) > 1 else []) + [f"- {esc(b)}" for b in blocks]
    if not out:
        return None
    return ("Text printed inside the figure, machine-extracted from the vector PDF in block order "
            "(positions and meaning not interpreted; raised and lowered characters are marked ^{…} and _{…}"
            + ("; a long run of digits here can be several numbers of an axis that touch each other: read them in the figure" if touching else "") + "):\n\n"
            + "\n".join(out))


def fig_block(m):
    fid = m.group(1)
    f = next(x for x in man["figures"] if x["id"] == fid)
    n = f["number"]
    images = render_images(f)
    body = agent_file(f"figures/{fid}.md")
    curated = (A / "data" / f"{fid}.json").exists()
    files = ([A / "data" / f"{fid}.json"] if curated else []) + sorted((A / "data").glob(f"{fid}_*.json"))
    data = "".join(f" · data: `figures/{p.name}`" for p in files)
    pg = f.get("pgfplots")
    if pg:
        warning = pgfplots_warning(pg)
        table = pgfplots_block(f, warning)
        pointer = "" if curated and body else f" · data: `figures/{fid}.json`"
        notice = ""
        if warning:
            notice = pgfplots_note(esc(warning), fid, curated) + "\n\n"
            pointer += " · " + esc(warning)
    if body:
        same = pg and pgfplots_in_transcription(f, body)
        if same and warning:
            # Matching the visible rows does not establish that every coordinate appears.
            body, data = notice + body, data + pointer
        body = part(fid, body, "figure transcription", data)
        if same and not warning:
            body += ("\n\n> **Extraction note:** every coordinate typed in the figure's pgfplots source appears, as typed, "
                     "in a row of the table above (checked when this file was assembled)"
                     + ("." if curated else f"; machine-readable copy: `figures/{fid}.json`."))
        elif pg and not same:
            body += "\n\n" + part(f"{fid}_pgfplots", notice + table, "figure data", pointer)
    elif pg:
        body = part(fid, notice + table, "figure data", pointer)
        auto = vector_text_block(f)
        if auto:
            body += "\n\n" + part(f"{fid}_text", auto, "figure text")
    else:
        auto = vector_text_block(f)
        note = "> **Extraction note:** no transcription written for this figure yet."
        body = note + ("\n\n" + part(fid, auto, "figure text") if auto else "")
    where = f"page {f['page']} of the PDF" if f.get("page") else "page not labelled in the source"
    if not f.get("page") and (name := f.get("label") or f.get("label_beside")):
        where = f"page of the PDF not certain: that of its label {code(name)} could not be confirmed"
    elif not f.get("page") and f.get("labels_nearby"):
        where = f"page of the PDF not certain: several figures are printed as Figure {n}, and nothing tells which one {', '.join(map(code, f['labels_nearby']))} belongs to"
    shots = ", ".join(f"`{i}`" for i in images) or "none (no image file in the source)"
    kind = "Image" if len(images) <= 1 else "Images"
    if images and "_page" in images[0]:
        kind, where = "Image (whole PDF page; the figure is drawn in LaTeX)", where
    elif images and (W / "figsrc" / f"{fid}.pdf").exists() and not f.get("sources"):
        kind = "Image (the figure is drawn in LaTeX; cropped from the PDF, vector copy `work/figsrc/" + fid + ".pdf`)"
    title = f"**Figure {n}.**" if n else "**Figure (unnumbered).**"
    return (f"{title} {rich(f['caption'])}".rstrip() + f"\n\n*{kind}: {shots} ({where}). The transcription below was written "
            f"during extraction; it is not text from the paper.*\n\n{body}")


def table_block(m):
    key = m.group(1)
    caption, _, body = tables[key].partition("\n\n")
    csv = O / "tables" / f"{key}.csv"
    cols = csv.read_text().splitlines()[0] if csv.exists() else ""
    cols = cols if len(cols) <= 160 else cols[:157] + "…"
    rows = sum(1 for l in body.splitlines() if l.startswith("|")) - 2
    return (f"{caption}\n\n{part(key, body, f'table ({rows} rows)', f' · CSV: `tables/{key}.csv` · columns: {esc(cols)}')}"
            f"\n\n*Data: `tables/{key}.csv`*")


def eq_block(m):
    e = man["equations"][int(m.group(1)) - 1]
    custom = agent_file(f"equations/{e['id']}.md")
    if custom:
        return custom
    head, text = render_equation(e)
    return head + "\n\n" + fence(text)


def prompt_block(m):
    p = man["prompts"][int(m.group(1)) - 1]
    words = len(p["text"].split())
    return (f"**{esc(p['title'])}** (verbatim from the paper)\n\n"
            f"{part(f'prompt{m.group(1)}', fence(p['text']), f'verbatim prompt ({words} words)')}")


def clean_title(b):
    return re.sub(r",\s*\d{4}$", "", b["title"])


def refs_block(_):
    # Entries keep the exact wording LaTeX printed (year, "URL", doi); only URLs become autolinks.
    lines = []
    for b in man["bibliography"]:
        pr = b["printed"]
        title = f" *{esc(pr[1])}*" if len(pr) > 1 else ""
        rest = (" " + esc_with_addresses(" ".join(pr[2:]))) if len(pr) > 2 else ""
        lines.append(f"- **[{esc(str(b['label']))}]** {esc_with_addresses(pr[0])}{title}{rest}")
    result = f"## {esc(man.get('references_heading') or 'References')}\n\n" + part("references", "\n".join(lines), f"reference list ({len(lines)} entries)",
                                        " · data: `references.json`")
    for note in man.get("addresses_after_references", []):
        result += f"\n\n> **Extraction note:** The following address lines appear on PDF page {note['page']}.\n\n"
        result += "  \n".join(esc(t, start=True) for t in note["lines"])
    return result


md = re.sub(r"(?m)(?<=\S)[ \t]*(ZZEQUATION\d+ZZ)", r"\n\n\1", re.sub(r"(ZZEQUATION\d+ZZ)[ \t]*(?=\S)", r"\1\n\n", md))          # a displayed formula is a paragraph
# a block inside a list stands at the margin: only its first line would be indented, and tools look for it at the start of a line
md = re.sub(r"(?m)^[ \t]+(?=ZZ(?:FIGURE|TABLE|EQUATION|PROMPT)\w+ZZ)", "", md)
# "Lake" typed in a figure stands in the drawing and, from the LaTeX, right behind the figure's place: one printed word, published in the list of the drawing
for _f in man["figures"]:
    if not (A / "figures" / f"{_f['id']}.md").exists() and (_m := re.search(rf"ZZFIGURE{re.escape(_f['id'])}ZZ\n\n(?!#|ZZ|\||[-*>`!])([^\n]{{1,200}})(?=\n\n|\n?\Z)", md)) and drawn.typed_twice(P, man, _f, _m.group(1)):
        md = md[:_m.start(1)] + md[_m.end(1):].lstrip("\n")
md = re.sub(r"ZZFIGURE(\w+)ZZ", lambda m: V.owned("figure", m.group(1), fig_block(m)), md)
md = re.sub(r"ZZTABLE(\w+)ZZ", lambda m: V.owned("table", m.group(1), table_block(m)), md)
md = re.sub(r"ZZEQUATION(\d+)ZZ", lambda m: V.owned("equation", man["equations"][int(m.group(1)) - 1]["id"], eq_block(m)), md)
md = re.sub(r"ZZPROMPT(\d+)ZZ", prompt_block, md)
md = re.sub(r"ZZREFERENCESZZ", refs_block, md)
for fid, ref in float_notes.items():             # a caption footnote's reference goes back where its mark was printed
    e = next(x for x in man["figures"] + man["tables"] if x["id"] == fid)
    i = md.find(f"ZZOBJ{'figure' if e in man['figures'] else 'table'}_{fid}ZZ")
    line_end = md.find("\n", i) if i >= 0 else -1
    tail = rich(e.get("caption_mark_after", ""))[-40:]
    j = md.find(tail, i, line_end) if tail and i >= 0 else -1
    at = j + len(tail) if j >= 0 else line_end
    if at >= 0:
        md = md[:at] + ref + md[at:]
md = re.sub(r"\n{3,}", "\n\n", md)
# \thanks footnote belongs to the title block, which is rebuilt in the header
md = re.sub(r"(?m)^\[\^1\]: Corresponding author\.\n?", "", md)

# sidecars first: V.write() lists the ones that exist
for b in man["bibliography"]:
    b["title"] = clean_title(b)
(O / "references.json").write_text(json.dumps(man["bibliography"], indent=1, ensure_ascii=False))
(O / "equations.json").write_text(json.dumps(
    [{**{k: v for k, v in e.items() if k != "labels"}, "plain_text": tex_to_text(e["latex"]).strip()} for e in man["equations"]], indent=1, ensure_ascii=False))
src_files = sorted({c.get("file", man.get("main_tex", "main.tex")) for c in man["source_comments"]})
prose = [c for c in man["source_comments"] if len(c["text"].split()) >= 12 and not c["text"].lstrip().startswith(("\\begin", "\\item", "\\subsection", "\\texttt"))]
sc = ["# Commented-out passages in the LaTeX source", "",
      "> **Warning:** none of this text appears in the published PDF. It is draft or removed material that exists only "
      "as `%` comments in " + (code(src_files[0]) if len(src_files) == 1 else "the LaTeX source files") + ". Use it only as background, never as a claim made by the paper.", ""]
for c in prose:
    sc += [f"## {esc(c.get('file', 'main.tex'))} line {c['start_line']}", "", fence(c["text"].strip(), "latex"), ""]
(O / "source_comments.md").write_text(V.settled("\n".join(sc)))
header = agent_file("header.md") or auto_header(P, meta, man, *(["the PDF"] if man["title_block"].get("source") == "pdf" else []))
overview = agent_file("overview.md") or ""
abstract = f"## Abstract\n\n{rich(man['abstract'], start=True)}" if man["abstract"].strip() else ""
opening = ""
if man.get("abstract_in_body") and (boundary := re.search(r"(?m)^ZZABSTRACTZZ$", md)):
    opening, md = md[:boundary.start()], md[boundary.end():]
paper, slim = V.write("\n\n".join(x for x in [header, overview, opening.strip(), abstract, md.strip()] if x) + "\n")

(W / "missing_agent_files.json").write_text(json.dumps(missing))
print(f"wrote {O/'paper.md'} ({count_tokens(paper)} tokens) and paper.slim.md ({count_tokens(slim)} tokens); "
      f"missing agent files: {missing}")
