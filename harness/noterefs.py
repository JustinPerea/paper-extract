"""Compare references in saved notes with the destinations in this conversion.

The optional command prints a private JSON ledger for saved bundles. Validation
passes in the text it has already read. Neither route opens a path from a note.
"""
import argparse
import fnmatch
import itertools
import json
import pathlib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from safetext import code, settle


def compact(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


URL = re.compile(r"https?://[^\s<>`)\"\\]+", re.I)
FILE = re.compile(r"(?<![\w./])(?:[\w*-][\w*.-]*/)*[\w*-][\w*.-]*\.(?:png|jpe?g|pdf|eps|tex|cls|md|csv|json|py|txt|zip)\b", re.I)
FIG = re.compile(r"(?i)\b(?P<supp>supplementary\s+)?(?P<name>fig(?:ure)?s?\.?)\s+(?=[A-Za-z]?\.?\d)")
FID = re.compile(r"\bfig(?:U|S)?\d+\b")
NOTE = re.compile(r"(?i)\b(?:(PDF|extracted)\s+)?footnotes?\s+(?=\d)")
PAGE = re.compile(r"\b(?:(?i:pages?[ -]+|pp?\.\s*)|pp?)(?=\d)")
GROUP = re.compile(r"\b(\w+)\{([\w,]+)\}_(?:\{([\d,]+)\})(\w+\.pdf)")
LABEL = re.compile(r"([A-Za-z]\.?)?(\d{1,4})(?:\(([A-Za-z])\)|([A-Za-z]))?(?!\w|\.\d)")
SIDE = re.compile(r"(?:\s+\((left|right)\)|(?:\s+|-)(left|right)\b)", re.I)
DESCRIPTION = re.compile(r"\s*\(([^();\n]+)\)")
MORE = re.compile(r"\s*(?:,\s*(?:and\s+)?|and\s+|to\s+|[–−-])\s*")
LETTER = re.compile(r"([a-zA-Z])(?!\w)")
NUMBER = re.compile(r"\d{1,4}(?!\w|\.\d)")
WHOLE = re.compile(r"(?i)\bwhole PDF page (?:is )?shown in the image above\b")
FN = re.compile(r"^\[\^(\d+)\]:\s*(.*)")
HD = re.compile(r"^\s*\*\*Figure (.+?)\.\*\*(.*)")
IMAGE = re.compile(r'^\*(?:Printed label: "[^"]+"\. )?Images?(?: \(.*?\))?: ')
PIC = re.compile(r"`(figures/[^`]+\.(?:png|jpe?g))`", re.I)


@dataclass(frozen=True)
class Ref:
    kind: str
    start: int
    end: int
    target: str
    side: str = ""


def series(text, m, kind, prefix="", plural=True):
    """Expand lists and ranges, keeping the span of the phrase that named each item."""
    pos, sep, items, values = m.end(), "", [], []
    sides = {}
    while True:
        if kind == "figure" and (n := LABEL.match(text, pos)):
            base = prefix + (n[1] or "") + n[2]
            panel = n[3] or n[4] or ""
            if prefix == "S" and base.startswith("SS"):
                base = base[1:]
        elif kind == "figure" and items and items[-1][1] and (n := LETTER.match(text, pos)):
            base, panel = items[-1][0], n[1]
        elif kind != "figure" and (n := NUMBER.match(text, pos)):
            base, panel = n[0], ""
        else:
            break
        if items and sep.strip() in ("to", "–", "−", "-"):
            oldbase, oldpanel = items[-1]
            a, b = re.fullmatch(r"(\D*)(\d+)", oldbase), re.fullmatch(r"(\D*)(\d+)", base)
            if oldbase == base and oldpanel and panel and ord(oldpanel) <= ord(panel):
                values.extend(base + chr(i) for i in range(ord(oldpanel) + 1, ord(panel)))
            elif not oldpanel and not panel and a and b and a[1] == b[1] and 0 <= int(b[2]) - int(a[2]) <= 500:
                values.extend(a[1] + str(i) for i in range(int(a[2]) + 1, int(b[2])))
            else:
                values.append(oldbase + oldpanel + sep + base + panel)  # unresolved, fails
        items.append((base, panel))
        values.append(base + panel)
        end = n.end()
        # An intervening description belongs to this member of a figure
        # list. Never continue across a new category (e.g. Methods, Tables).
        if kind == "figure" and (side := SIDE.match(text, end)):
            sides[len(values) - 1] = (side[1] or side[2]).lower()
            end = side.end()
        elif kind == "figure" and plural and (desc := DESCRIPTION.match(text, end)):
            if (join := MORE.match(text, desc.end())) and LABEL.match(text, join.end()):
                end = desc.end()
        follow = MORE.match(text, end)
        if not follow or not plural and not panel and follow[0].strip().startswith(","):
            break
        sep, pos = follow[0], follow.end()
        if not plural and panel and sep.strip().startswith(",") and re.match(r"\d+\b", text[pos:pos + 8]):
            break
    if items:
        for i, value in enumerate(values):
            yield Ref(kind, m.start(), end, value, sides.get(i, ""))


def references(line):
    """Treat code spans as text, and HTTP targets as opaque. A URL can anchor a footnote."""
    text = URL.sub(lambda m: " " * len(m[0]), line)
    for m in re.finditer(r"\b(?:abstract footnote|in the title footnote|footnote above|footnote in Section \d+(?:\.\d+)*)\b", text, re.I):
        yield Ref("named footnote", m.start(), m.end(), m[0])
    for m in re.finditer(r"\bfootnote mark (\d+)\b", text, re.I):
        yield Ref("repair", m.start(), m.end(), m[1])
    for m in re.finditer(r'"Figure [A-Z]"', text):
        yield Ref("quotation", m.start(), m.end(), m[0][1:-1])
    for m in GROUP.finditer(text):
        first, second = m[2].split(","), m[3].split(",")
        if len(first) * len(second) > 500:
            yield Ref("file", m.start(), m.end(), m[0])
            continue
        for a, b in itertools.product(first, second):
            yield Ref("file", m.start(), m.end(), m[1] + a + "_" + b + m[4])
    text = GROUP.sub(lambda m: " " * len(m[0]), text)
    for m in re.finditer(r"\bwork/figsrc\b(?!/)", text):
        yield Ref("file", m.start(), m.end(), m[0])
    for m in re.finditer(r"`(tables/|equations/)`", text):
        yield Ref("file", m.start(), m.end(), m[1])
    for m in re.finditer(r"\b(figures/fig\w+)\.png`? to `?\1_(\d{1,4})\.png\b", text):
        if 2 <= int(m[2]) <= 500:
            for k in range(2, int(m[2])):
                yield Ref("file", m.start(), m.end(), f"{m[1]}_{k}.png")
        else:
            yield Ref("file", m.start(), m.end(), m[0])
    for m in FILE.finditer(text):
        yield Ref("file", m.start(), m.end(), m[0])
    text = FILE.sub(lambda m: " " * len(m[0]), text)
    for m in FIG.finditer(text):
        yield from series(text, m, "figure", "S" if m["supp"] else "", "s" in m["name"].lower())
    for m in FID.finditer(text):
        yield Ref("figure id", m.start(), m.end(), m[0])
    for m in re.finditer(r"\bfig([US]?)\d+ to fig\1\d+\b", text):
        lo, hi = map(int, re.findall(r"\d+", m[0])) if len(m[0]) < 32 else (0, 0)
        if 0 < hi - lo <= 500:
            for number in range(lo + 1, hi):
                yield Ref("figure id", m.start(), m.end(), f"fig{m[1]}{number}")
        else:
            yield Ref("figure id", m.start(), m.end(), m[0])
    for m in NOTE.finditer(text):
        yield from series(text, m, ((m[1] or "").lower() + " footnote").strip(), plural="footnotes" in m[0].lower())
    for m in re.finditer(r"\[\^(\d+)\](:?)", text):
        yield Ref("definition" if m[2] else "extracted footnote", m.start(), m.end(), m[1])
    for m in re.finditer(r"\b(\d{1,4}) (?:scanned )?PDF pages\b", text):
        yield Ref("page count", m.start(), m.end(), m[1])
    for m in re.finditer(r"\b(?:PDF has |arXiv v\d+, )(\d{1,4}) pages\b", text):
        yield Ref("page count", m.start(), m.end(), m[1])
    for m in re.finditer(r"\bfirst pages? of\b", text, re.I):
        yield Ref("source page", m.start(), m.end(), "1")
    for m in PAGE.finditer(text):
        if re.search(r"\d+\s+$", text[max(0, m.start() - 8):m.start()]) and re.match(r"\d+ Figures\b", text[m.end():m.end() + 20]):
            continue  # consecutive metadata counts
        yield from series(text, m, "page", plural=m[0].lower().startswith(("pages", "pp")))
    for m in WHOLE.finditer(text):
        yield Ref("image", m.start(), m.end(), "whole PDF page")


def files(root):
    """Exact case even on a case-insensitive disk. Do not follow links."""
    if root.is_dir() and not root.is_symlink():
        for f in sorted(root.rglob("*")):
            if not f.is_symlink() and f.is_file():
                yield f.relative_to(root).as_posix(), f


def fields(name, text):
    """Keep the JSON key, original line and sibling claim text. Read code as plain text."""
    if not name.endswith(".json"):
        for i, line in enumerate(text.splitlines(), 1):
            yield i, 0, "", line, line
        return
    # Read each JSON string once. Keys are labels, not note bodies. Strings may
    # contain newlines, escaped quotes or Unicode escapes.
    field, row, last, bol, claim = "", 1, 0, 0, ""
    for m in re.finditer(r'"(?:[^"\\]++|\\.)*+"', text):
        if breaks := text.count("\n", last, m.start()):
            row += breaks
            bol = text.rfind("\n", last, m.start()) + 1
        last = m.start()
        word = json.loads(m[0])
        tail = text[m.end():m.end() + 64]
        if re.match(r"\s*:", tail):
            field = word
            if field in ("page", "figure") and (value := re.match(r"[ \t]*:[ \t]*(\d+)\b", tail)):
                yield row, m.end() + value.start(1) - bol, field, value[1], value[1]
            continue
        if field == "claim":
            claim = word
        context = claim + " " + word if field == "where" else word
        yield row, m.start() + 1 - bol, field, word, context


def pdf_text(pdf):
    import pymupdf
    with pymupdf.open(pdf) as doc:
        return [page.get_text() for page in doc]


def page_numbers(pages):
    """Printed journal folios differ from 1-based PDF pages. Require a complete unique sequence."""
    margins = []
    for text in pages:
        lines = text.strip().splitlines()
        margins.append({int(l) for l in lines[:4] + lines[-4:] if re.fullmatch(r"\s*\d{1,4}\s*", l)})
    starts = [n for n in margins[0] if n > 1 and all(n + i in m for i, m in enumerate(margins))] if len(pages) > 1 else []
    return {str(starts[0] + i): i + 1 for i in range(len(pages))} if len(starts) == 1 else {}


def printed_labels(text):
    return {("S" if m[1] and not m[2].startswith("S") else "") + m[2] for m in re.finditer(
        r"\b(?:(Supplementary)\s+)?Fig(?:ure)?\.?\s*([A-Za-z]?\.?\d+[a-zA-Z]?)\b", text, re.I)}


def panels(text):
    found = set(re.findall(r"\(([a-zA-Z])(?:\)|;)|(?<=[\s,])([a-zA-Z]),(?=[a-zA-Z, ]|$)", text))
    labels = {a or b for a, b in found}
    for a, b in re.findall(r"\b([a-zA-Z])[–-]([a-zA-Z])\b", text):
        if a.isupper() == b.isupper() and a <= b:
            labels.update(map(chr, range(ord(a), ord(b) + 1)))
    return labels


@dataclass
class Figure:
    fid: str
    number: str
    at: int
    caption: str
    link: str
    images: list
    page: int
    part: str
    problem: str = ""

    def location(self):
        return f"paper.md:{self.at}, {self.fid}, PDF p.{self.page or '?'}"


def figures(lines, index, manifest, pages, text, outputs, pointers, authored):
    """Read the assembler's own image line, never a transcription mentioning its image."""
    indexed = {o["line_start"]: o for o in index.get("objects", []) if o["kind"] == "figure"}
    live = {f["id"]: f for f in manifest.get("figures", [])}
    labels = [printed_labels(t) for t in pages]
    by_label = defaultdict(list)
    for i, found in enumerate(labels, 1):
        for n in found:
            by_label[n].append(i)
    for i, line in enumerate(lines):
        h = HD.match(line)
        if not h or line.strip() in authored:
            continue
        obj = indexed.get(i + 1, {})
        link = lines[i + 2] if i + 2 < len(lines) and IMAGE.match(lines[i + 2]) else ""
        paths = PIC.findall(link)
        fid = obj.get("id") or pathlib.PurePath(obj.get("part") or (paths[0] if paths else "")).stem
        number = h[1]
        page = int(m[1]) if (m := re.search(r"\bpage (\d{1,5}) of the PDF", link)) else 0
        if not page and len(by_label[number]) == 1:
            page = by_label[number][0]
        part = f"parts/{fid}.md"
        problem = ""
        if number == "(unnumbered)":
            # On scans the label can be separate from the caption. Only an
            # independent printed label on the crop's page can identify it.
            candidates = re.findall(r"(?im)^\s*FIGURE\s+(\d+)\s*$", pages[page - 1]) if 0 < page <= len(pages) else []
            number = candidates[0] if len(candidates) == 1 else ""
        elif not obj or obj.get("number") != number:
            problem = f"index.json gives {obj.get('number')} at heading {number}"
        elif "figures" in manifest and (fid not in live or str(live[fid].get("number")) != number):
            problem = f"manifest gives {live.get(fid, {}).get('number')} for {fid}"
        if not problem and (recorded := live.get(fid, {}).get("page")) and str(recorded) != str(page):
            problem = f"manifest places {fid} on PDF p.{recorded}, view gives p.{page or '?'}"
        if not problem and number:
            parent = number[:-1] if number[-1].isalpha() else ""
            if not 1 <= page <= len(pages):
                problem = f"cannot locate Figure {number} on a PDF page"
            elif number not in labels[page - 1] and not (parent in labels[page - 1] and number[-1] in panels(pages[page - 1])):
                problem = f"PDF p.{page} lacks label {number}, found on pages {by_label[number]}"
            elif compact(h[2])[:23] not in text[page - 1]:
                problem = f"caption at paper.md:{i + 1} does not match PDF p.{page}"
        if not paths or not all(p in outputs and re.fullmatch(rf"figures/{re.escape(fid)}(?:_(?:page)?\d+)?\.\w+", p) for p in paths):
            problem = f"missing or inconsistent image line for {fid}: {paths}"
        elif part not in outputs or part not in pointers or obj and obj.get("part") != part:
            problem = f"missing or inconsistent slim pointer to {part}"
        elif link.strip() in authored:
            problem = "a note cannot supply its own image line"
        yield Figure(fid, number, i + 1, h[2], link, paths, page, part, problem)


def urls(text):
    return {m[0].rstrip(".,;") for m in URL.finditer(text)}


def terms(text):
    return {w for w in re.findall(r"[a-z]{3,}|\d+\.\d+|[a-z]+\d+", unicodedata.normalize("NFKC", text).lower())
            if w not in {"the", "and", "from", "are", "for", "that", "this", "with", "has", "its", "also", "footnote", "section", "where", "pdf", "table"}}


@dataclass
class Definition:
    label: str
    at: int
    text: str
    printed: str = ""
    page: int = 0
    call: str = ""
    section: str = ""

    def location(self):
        return f"[^{self.label}] at paper.md:{self.at} (PDF footnote {self.printed or '?'}, p.{self.page or '?'})"


def definitions(lines, pages, text, authored, scan=False):
    """Find the words following a printed mark, retaining both numbering systems."""
    notes = [Definition(m[1], i, m[2]) for i, l in enumerate(lines, 1) if (m := FN.match(l)) and l.strip() not in authored]
    if not notes:
        return notes
    calls, sections, heading = defaultdict(list), {}, ""
    for l in lines:
        if l.strip() not in authored:
            if head := re.match(r"^##+\s+(\d+(?:\.\d+)*)\b", l):
                heading = head[1]
            if FN.match(l):
                continue
            for m in re.finditer(r"\[\^(\d+)\]", l):
                calls[m[1]].append(l[max(0, m.start() - 180):m.start()])
                sections[m[1]] = heading
    for d in notes:
        d.call = " ".join(calls[d.label])
        d.section = sections.get(d.label, "")
    marks = defaultdict(list)
    for i, t in enumerate(pages, 1):
        for m in re.finditer(r"(?m)^[ \t]*(\d{1,3})(?!\d)[.\s]*", t):
            start = compact(t[m.end():m.end() + 180])
            marks[start[:12]].append((m[1], i, start))
    same = defaultdict(list)
    for d in notes:
        same[compact(d.text)[:65]].append(d)
    for key, group in same.items():
        matches = [(n, p) for n, p, s in marks[key[:12]] if s.startswith(key)]
        if not matches and len(key) > 24 and not urls(group[0].text):
            matches = [(n, p) for n, p, s in marks[key[:12]] if s.startswith(key[:24])]
        if not matches and len(key) > 24 and not urls(group[0].text):
            # A math glyph between the prefix and following words can be
            # encoded differently in the PDF. Require independent words after it.
            matches = [(n, p) for n, p, s in marks[key[:12]]
                       if len(terms(group[0].text) & terms(pages[p - 1])) >= 4 and s.startswith(key[:16])]
        # An identical URL can occur at several printed marks. Use the
        # words immediately before each mark, never the order of the notes.
        for note in group:
            call = compact(note.call)[-17:]
            anchored = [(n, p) for n, p in matches if len(call) >= 8 and call + n in text[p - 1]]
            if len(anchored) == 1:
                note.printed, note.page = anchored[0]
            elif scan and len(group) == len(matches) == 1 and matches[0][0] == note.label:
                # A scanned endnote can be several pages after its call.
                mark, p = matches[0]
                if compact(note.text) in text[p - 1]:
                    note.printed, note.page = mark, p
    if scan:
        # OCR can lose the superscript and damage words. Locate a repaired
        # reference by the complete run of bibliographic numbers in the scan.
        numbers = [" " + " ".join(re.findall(r"\d+", page)) + " " for page in pages]
        for d in notes:
            digits = re.findall(r"\d+", d.text)
            if d.page or len(digits) < 3:
                continue
            key = " " + " ".join(digits) + " "
            if sum(t.count(key) for t in numbers) == 1:
                d.page = next(i for i, t in enumerate(numbers, 1) if key in t)
    return notes


def line_at(lines, text, first=1):
    """Return a line number only for a unique, complete match in this view."""
    return first + lines.index(text) if lines.count(text) == 1 else None


def ok(evidence):
    return "match", evidence


def fail(evidence):
    return "FAIL", evidence


class Check:
    def __init__(self, paper, manifest, published, pages, notes, agents):
        authored = {line.strip() for t in notes.values() for line in t.splitlines() if line.strip()}
        self.published = published
        self.saved = notes
        self.pages = pages
        self.page_text = [compact(t) for t in pages]
        self.folios = page_numbers(pages)
        self.manifest = manifest
        self.lines = published.splitlines()
        self.outputs = dict(files(paper / "out"))
        self.basenames = defaultdict(list)
        for path in self.outputs:
            self.basenames[path.rsplit("/", 1)[-1]].append(path)
        self.sources = dict(files(paper / "raw/src"))
        self.agents = agents
        overview = agents["overview.md"].read_text().splitlines() if "overview.md" in agents else []
        self.numbering_line = next((i for i, s in enumerate(overview, 1)
                                    if re.search(r"\bnumbering\b[^.]{0,64}\b(?:PDF|print\w*)\b", s, re.I)), None)
        self.slim = self.outputs["paper.slim.md"].read_text() if "paper.slim.md" in self.outputs else ""
        self.slim_rows = self.slim.splitlines()
        self.pointers = {m[1]: l for l in self.slim_rows if l.startswith("> **Slim view:**")
                         and (m := re.search(r"→ `(parts/[^`]+)`", l))}
        index = self.json("index.json", {})
        objects = [o for o in index.get("objects", []) if o["kind"] == "figure"]
        self.index_images = {o["line_start"]: o.get("sidecars", []) for o in objects}
        self.figure_ends = {o["line_start"]: o["line_end"] for o in objects if "line_end" in o}
        self.eqs = {e["id"]: e for e in self.json("equations.json", [])}
        self.figs = {}
        self.numbered = defaultdict(list)
        for fig in figures(self.lines, index, manifest, pages, self.page_text, self.outputs, self.pointers, authored):
            self.figs[fig.fid] = fig
            self.numbered[fig.number].append(fig)
        self.scan = manifest.get("scan") or "ocr_repairs.json" in self.outputs
        self.notes = definitions(self.lines, pages, self.page_text, authored, self.scan)
        self.slim_lines = set(self.slim_rows)
        # link_values moves an image line into the figure's own part when
        # there are chart values. A matching line in another part cannot count.
        self.part_images = {}
        for f in self.figs.values():
            if f.link not in self.slim_lines and f.part in self.pointers and f.part in self.outputs:
                with self.outputs[f.part].open() as part:
                    self.part_images[f.part] = part.readline().rstrip("\n")
        self.independent = "\n".join(l for l in self.lines if l.strip() not in authored)
        self.cited_sources = {w for l in self.lines if l.startswith("- [") for w in terms(l.partition("]")[0])}
        self.chart_sources = {}
        self.source_pages = {}
        self.source_stems = defaultdict(set)
        self.tables = {o.get("id") or pathlib.PurePath(o["part"]).stem: o["number"]
                       for o in index.get("objects", []) if o["kind"] == "table" and (o.get("id") or o.get("part"))}
        self.image_of = {p: f for f in self.figs.values() for p in f.images}
        self.figure_sources = {f["id"]: f.get("sources", []) for f in manifest.get("figures", [])}
        self.table_pages = {}
        for i, line in enumerate(self.lines[:-2]):
            if (m := re.match(r"\*\*Table (\d+)\.\*\*", line)) and line.strip() not in authored:
                if page := re.search(r"page (\d+) of the PDF", self.lines[i + 2]):
                    self.table_pages[m[1]] = int(page[1])
        self.headings = None
        self.panel_locations = {}

    def json(self, name, default):
        return json.loads(self.outputs[name].read_text()) if name in self.outputs else default

    def figure(self, target, by_id=False, image=None, side=""):
        panel = ""
        if by_id:
            found = [self.figs[target]] if target in self.figs else []
        else:
            found = self.numbered.get(target, [])
            if not found and target[-1:].isalpha():
                found, panel = self.numbered.get(target[:-1], []), target[-1]
        if len(found) != 1:
            return fail(f"{len(found)} matching figure headings for {target}")
        f = found[0]
        if f.problem:
            return fail(f"{f.location()}: {f.problem}")
        if self.lines[f.at - 1] not in self.slim_lines:
            return fail(f"slim view lacks the heading of {f.location()}")
        if f.link not in self.slim_lines and self.part_images.get(f.part) != f.link:
            return fail(f"slim view lacks the image line of {f.location()}")
        if panel and panel not in panels(f.caption) and not (f.page and panel in panels(self.pages[f.page - 1])):
            return fail(f"{f.location()} has no evidence of panel {panel} in caption or PDF")
        # Several panels can share a file. An ordered list of images alone
        # proves neither which one is on the right nor what its pixels show.
        where = f"{f.location()}, Figure {f.number}, {image or ', '.join(f.images)}, {f.part}"
        if side:
            location = self.panel_location(f, side)
            if not location:
                return fail(f"{where} lacks a matching {side} panel description in both readings")
            where += f", {side} panel described at {location}"
        if panel:
            where += f", panel {panel}"
        if "(unnumbered)" in self.lines[f.at - 1]:
            return "view only", where + ", printed label on crop page, absent from figure index"
        if image and image not in self.index_images.get(f.at, []):
            return "view only", where + ", image omitted from the index entry"
        return ok(where)

    def drawings(self, fid):
        """Read each chart at most once and keep only the two sets of source names."""
        if fid not in self.chart_sources:
            data = self.json(f"charts/{fid}.json", {})
            panels = data.get("panels", [])
            inputs = {m["measured_in"] for p in panels for m in p.get("measurements", []) if m.get("measured_in")}
            sources = {p["source_file"] for p in panels if p.get("source_file")}
            sources.update(p["name"].split(":")[0] for p in data.get("panels_without_values", []) if p.get("name"))
            self.chart_sources[fid] = inputs, sources
        return self.chart_sources[fid]

    def graphics(self, fid):
        return self.figure_sources.get(fid) or self.drawings(fid)[1]

    @staticmethod
    def uses(names, source, page=None):
        # prepare_tex names a clipped page <stem>_p<N>_t<trim>.pdf. Single
        # page sources may keep only the trim suffix.
        stem = re.escape(pathlib.PurePath(source).stem)
        suffix = rf"_p{page}(?:_t[\d.-]+)?" if page else r"(?:_p\d+)?(?:_t[\d.-]+)?"
        return any((s == source and page in (None, "1")) or
                   re.fullmatch(stem + suffix + r"(?:\.pdf)?", pathlib.PurePath(s).name) for s in names)

    def source(self, key, owner, context):
        matches = [key] if key in self.sources else [s for s in self.sources if "/" not in key and s.split("/")[-1] == key]
        if not matches:
            aliases = [s for s in self.sources if s.casefold() == key.casefold()]
            if len(aliases) == 1:
                actual = aliases[0]
                command = re.search(r"\\includegraphics(?:\[[^\]]*\])?\{" + re.escape(key) + r"\}", context)
                if command and actual in self.graphics(owner) and any(
                        command[0] in f.read_text(errors="replace") for k, f in self.sources.items() if k.endswith(".tex")):
                    return "source", f"TeX argument maps to raw/src/{actual} for {owner}"
                return fail(f"raw/src/{key} absent with this spelling, actual file raw/src/{actual}")
        if len(matches) != 1:
            return fail(f"{len(matches)} matches in raw/src for {key}")
        actual = matches[0]
        evidence = "raw/src/" + actual
        if key.endswith((".pdf", ".png")) and (sources := self.graphics(owner)):
            if not self.uses(sources, actual):
                return fail(f"{owner} uses {', '.join(sorted(sources))} instead of {actual}")
            evidence += f", source of {owner}"
        return "source", evidence

    def source_page(self, ref, line, owner, refs):
        import pymupdf
        tail = line[ref.end:].removeprefix(" of").lstrip()
        shown = re.search(r"shown in Fig\. (\d+)", tail)
        if shown:
            figures = self.numbered.get(shown[1], [])
            if len(figures) != 1:
                return fail("no unique figure for the panel pages")
            owner = figures[0].fid
        sources, keys = self.graphics(owner), []
        if group := re.match(r"each (\w+) file\b", tail):
            keys = [key for key in self.sources if key.startswith(group[1] + "_") and key.endswith(".pdf") and self.uses(sources, key)]
        else:
            for m in re.finditer(r"(?:^|, | and )([\w/.-]+\.pdf)\b", tail.split(". ", 1)[0]):
                keys.append(m[1])
        if not keys or not sources:
            return fail(f"cannot identify source pages for {owner}")
        omitted = "not shown in the paper" in tail
        for key in keys:
            if key not in self.sources or not self.uses(sources, key):
                return fail(f"{key} missing or not a source of {owner}")
            if key not in self.source_pages:
                try:
                    with pymupdf.open(self.sources[key]) as doc:
                        self.source_pages[key] = len(doc)
                except (OSError, RuntimeError, ValueError):
                    return fail(f"cannot read the pages of {key}")
            if not ref.target.isdigit() or not 1 <= int(ref.target) <= self.source_pages[key]:
                return fail(f"{key} contains {self.source_pages[key]} pages")
            if self.uses(sources, key, ref.target) == omitted:
                return fail(f"source p.{ref.target} of {key} disagrees with the panels of {owner}")
        use = "outside the displayed panels of" if omitted else "used in"
        return "source", f"source p.{ref.target} of {', '.join(keys)}, {use} {owner}"

    def method(self, ref, line, context, owner, refs):
        """Method citations can name an intermediate used at extraction time.
        A reader instruction still needs a published file, even after a rebuild.
        """
        value = ref.target
        if re.search(r"(?i)(?:see|open|read|available (?:at|in)|linked (?:at|in))\s+`?" + re.escape(value), context):
            return fail(f"{value} is outside out/ and cannot be opened from a saved bundle")
        if value.startswith("scratch/") and re.search(r"\b(?:script|earlier|during extraction)\b", context):
            return "method", "historical measurement script or earlier intermediate, outside bundle"
        if value == "work/ocr.pdf" and self.scan and "OCR" in context:
            return "method", "scan text source, repairs recorded in out/ocr_repairs.json"
        if owner not in self.figs:
            return fail(f"no figure associated with intermediate {value}")
        fig = self.figs[owner]
        if value in ("work/figsrc", f"work/figsrc/{owner}.pdf"):
            if not re.search(r"(?i)\b(?:during extraction|crops?|read from|widths?|rectangle tops|margin)\b", context):
                return fail(f"no published vector file at {value}, image for {fig.location()} is {', '.join(fig.images)}")
            return "method", f"crop used during extraction, outside bundle. Current image for {fig.location()} is {', '.join(fig.images)}"
        pattern = value if "/" in value else "work/charts/" + value
        if pattern.startswith("work/charts/"):
            inputs, sources = self.drawings(owner)
            matched = sorted(fnmatch.filter(inputs, pattern))
            if "*" in pattern:
                # A group cites the drawings of this figure. A single match
                # from a neighboring figure cannot establish that set.
                expected = {f"work/charts/{pathlib.PurePath(s).stem}.json" for s in sources}
                wanted = sorted(fnmatch.filter(expected, pattern))
                if not matched or matched != wanted:
                    return fail(f"{owner} sources require {wanted} for {pattern}, measurements record {matched}")
            if matched:
                return "method", f"out/charts/{owner}.json records {', '.join(matched)} as measurement input"
            # A specific file may be one half of an explicit comparison.
            # A figure mentioned later or in another sentence has no bearing.
            others = {f.fid for r in refs if r.kind == "figure" and r.end <= ref.start
                      and re.search(r"\b(?:same|identical)\b[^.;]*\bas (?:in )?$", line[max(0, r.start - 120):r.start], re.I)
                      and not re.search(r";|\.\s", line[r.end:ref.start])
                      for f in self.numbered.get(r.target, []) if pattern in self.drawings(f.fid)[0]}
            if len(others) == 1:
                return "method", f"out/charts/{others.pop()}.json records {pattern} as measurement input"
            if others:
                return fail(f"ambiguous comparison for {pattern} in {sorted(others)}")
            # No chart series survives for some drawings. Check the intermediate
            # against the drawing's source, never present it as a published path.
            stems = {pathlib.PurePath(s).stem for s in self.figure_sources.get(owner, [])}
            stems.update({owner, owner + "_reading", owner + "_raster"})
            if not self.manifest:
                stems.update(self.source_stems[owner])
            if pattern in {f"work/charts/{stem}.json" for stem in stems}:
                return "method", f"measurement input for {fig.location()}, outside bundle"
        return fail(f"no measured file or matching source for {owner} and {value}")

    def readings(self, fig):
        """The full figure block and the part the slim pointer opens."""
        if not fig or fig.at not in self.figure_ends or fig.part not in self.pointers or fig.part not in self.outputs:
            return None
        return self.lines[fig.at - 1:self.figure_ends[fig.at]], self.outputs[fig.part].read_text().splitlines()

    def panel_location(self, fig, side):
        key = fig.fid, side
        if key not in self.panel_locations:
            self.panel_locations[key] = None
            if views := self.readings(fig):
                full, part = views
                label = re.compile(rf"^\*\*\({side}\)|\b{side} panel\b", re.I)
                parts = {line: i for i, line in enumerate(part, 1) if label.search(line)}
                for i, line in enumerate(full, fig.at):
                    if line in parts:
                        self.panel_locations[key] = f"paper.md:{i} and {fig.part}:{parts[line]}"
                        break
        return self.panel_locations[key]

    def missing_link(self, fig, line, paths):
        readings = self.readings(fig)
        if not readings:
            return "cannot verify the promised link in both views"
        promise = settle(line)
        missing = []
        for file, rows, first in (("paper.md", readings[0], fig.at), (fig.part, readings[1], 1)):
            at = line_at(rows, promise, first)
            if at is None:
                return f"cannot locate the link promise uniquely in {file}"
            # A pointer on the parent slim page is outside the part. The
            # filename in the promise cannot satisfy its own link either.
            below = "\n".join(rows[at - first + 1:])
            targets = {"../" + p if file == fig.part else p for p in paths}
            links = re.finditer(r"`[^`\n]*`|(?<![\\!])\[[^][\n]+\]\(([^()\s]+)\)", below)
            if not any(m[1] in targets for m in links):
                missing.append(f"{file}:{at}")
        if missing:
            return f"no matching link below {' or '.join(missing)}"

    def file(self, name, ref, line, context, owner, refs):
        value = ref.target
        rel = value.removeprefix("out/")
        own = self.figs.get(owner)
        if value.startswith(("work/", "scratch/")) or re.fullmatch(r"fig\w+_(?:reading|raster)\.json", value):
            return self.method(ref, line, context, owner, refs)
        if value in ("chart_points.py", "raster_chart.py", "harness/chart_points.py"):
            return "method", "program used for measurement"
        if "not part of" in context and value.endswith(".csv"):
            return "external", "separate dataset explicitly excluded from the paper"
        if rel in ("tables/", "equations/", "equations/eqN.png"):
            want = ({f"equations/{e}.png" for e in self.eqs} if rel.startswith("equations/")
                    else {f"tables/{k}.csv" for k in self.tables})
            return ok(f"{len(want)} published files") if want and want <= self.outputs.keys() else fail("collection empty or incomplete")
        if value.startswith("agent/") or not value.startswith("out/") and rel in self.agents and rel not in self.outputs:
            key = rel.removeprefix("agent/")
            if key not in self.agents:
                return fail(f"agent/{key} absent")
            if key.startswith("equations/") and pathlib.PurePath(key).stem not in self.eqs:
                return fail(f"agent/{key} has no corresponding display in equations.json")
            if key in self.saved:
                text = self.saved[key]
                if key == name or not text or text not in self.published:
                    return fail(f"agent/{key} has no separate matching note in paper.md")
                part = "parts/" + key.split("/")[-1]
                if text not in self.slim:
                    if part not in self.pointers or part not in self.outputs or text not in self.outputs[part].read_text():
                        return fail(f"agent/{key} has no matching note in the slim view or {part}")
                    return "agent", f"agent/{key} appears in paper.md and {part}"
                return "agent", f"agent/{key} appears in paper.md and paper.slim.md"
            return "agent", f"saved agent/{key}, relative to agent input folder"
        if not value.startswith("out/") and (rel.endswith((".pdf", ".tex", ".eps", ".cls")) or rel.startswith("Figures/")
                                              or rel in self.sources and rel not in self.outputs and not re.match(r"figures/fig[US]?\d", rel)):
            answer = self.source(rel.removeprefix("raw/src/"), owner, context)
            if answer[0] == "source":
                self.source_stems[owner].add(pathlib.PurePath(rel).stem)
            return answer
        paths = self.basenames.get(value, []) if "/" not in value else [rel]
        issues = []
        if len(paths) > 1:
            issues.append(f"ambiguous filename, use a full path from {', '.join(paths)}")
        if re.match(r"`?\s*\(?linked\s+below\b", line[ref.end:ref.end + 64], re.I):
            if problem := self.missing_link(own, line, paths):
                issues.append(problem)
        if issues:
            return fail(". ".join(issues))
        if re.fullmatch(r"fig\w+\.json", rel):
            rel = "figures/" + rel
        if rel not in self.outputs:
            actual = f"{', '.join(own.images)} at {own.location()}" if own else "no such file"
            return fail(f"out/{rel} absent, current target {actual}")
        if rel.startswith("figures/") and not rel.endswith(".json"):
            fig = self.image_of.get(rel)
            if not fig or own and fig != own:
                return fail(f"image belongs to {fig.fid if fig else 'no figure'}, expected {owner} {own.images if own else ''}")
            return self.figure(fig.fid, True, rel)
        if rel.startswith("figures/"):
            fid = re.split(r"[_.]", rel.split("/")[1])[0]
            fig = self.figs.get(fid)
            if not fig or (own and own != fig) or not any(f"`{rel}`" in self.pointers.get(p, "") for p in (fig.part, f"parts/{fid}_pgfplots.md")):
                return fail(f"data file has no matching slim pointer for {owner or fid}")
            data = "data/" + rel.split("/", 1)[1]
            if data in self.agents and self.agents[data].read_bytes() != self.outputs[rel].read_bytes():
                return fail(f"out/{rel} differs from agent/{data}")
        if rel.startswith("code/") and rel in self.agents and self.agents[rel].read_bytes() != self.outputs[rel].read_bytes():
            return fail(f"out/{rel} differs from agent/{rel}")
        if rel.startswith("equations/") and rel.endswith(".png"):
            key = pathlib.PurePath(rel).stem
            if key not in self.eqs or name.startswith("equations/") and key != owner:
                return fail(f"crop disagrees with equations.json or note {owner}")
        if rel.startswith("tables/") and rel.endswith(".csv"):
            key = pathlib.PurePath(rel).stem
            if f"`{rel}`" not in self.pointers.get(f"parts/{key}.md", ""):
                return fail(f"table {key} lacks the matching CSV pointer")
        return ok(f"out/{rel}")

    def named_note(self, ref, line):
        if ref.target.lower() == "abstract footnote":
            notes = re.findall(r"\[footnote: ([^\]]+)\]", self.independent)
            links = urls(line[:ref.start])
            if links and any(links == urls(n.replace("\\#", "#")) for n in notes) and all(compact(u) in self.page_text[0] for u in links):
                return ok("inline footnote in abstract, same addresses on PDF p.1")
        elif ref.target.lower() == "in the title footnote":
            contact = compact(line.partition(":**")[2])
            if len(contact) >= 20 and contact in self.page_text[0]:
                for i, heading in enumerate(self.lines[:-1]):
                    if heading.startswith("**Title footnote:") and contact in compact(self.lines[i + 1]) and self.lines[i + 1] in self.slim_lines:
                        return ok(f"title footnote at paper.md:{i + 2}, same contact details on PDF p.1")
        elif ref.target.lower() == "footnote above":
            title = next((l for l in self.lines if l.startswith("**Title-block footnotes")), "")
            hits = terms(title) & terms(line) & terms(self.pages[0])
            if len(hits) >= 3:
                return ok("title footnote on PDF p.1, shared words " + ", ".join(sorted(hits)[:4]))
        else:
            section = ref.target.split()[-1]
            near = line[:ref.start].rsplit(". ", 1)[-1]
            found = [d for d in self.notes if d.section == section and d.page and len(terms(near) & terms(d.text)) >= 2]
            if len(found) == 1:
                return ok(f"{found[0].location()}, called in section {section}")
        return fail("no unique matching footnote in the stated location")

    def footnote(self, ref, line, context, refs):
        pdf = ref.kind == "pdf footnote"
        found = [n for n in self.notes if (n.printed if pdf else n.label) == ref.target]
        if len(found) != 1:
            return fail(f"{len(found)} matching definitions with that {'printed' if pdf else 'extracted'} number")
        d = found[0]
        pair = [v for v in refs if v.kind == ("extracted footnote" if pdf else "pdf footnote")]
        if pair:
            group = [v for v in refs if v.kind == ref.kind]
            if len(group) != len(pair) or (d.label if pdf else d.printed) != pair[group.index(ref)].target:
                return fail(f"printed and extracted numbers disagree, actual {d.location()}")
        # A header can also name a license, a second project or a table's
        # URL. Keep the resource in this clause. Never pick one by distance.
        boundary = r"; | · |\.\s+(?=[A-Z])|\) and "
        left = re.split(boundary, line[:ref.start])[-1]
        right = re.split(boundary, line[ref.end:], maxsplit=1)[0]
        addresses = urls(left) | urls(right)
        if len(addresses) > 1:
            return fail(f"multiple possible data addresses for {d.location()}")
        local = [n for n in self.notes if addresses & urls(n.text)]
        if addresses:
            if d not in local:
                there = ", ".join(n.location() for n in local) or "no definition"
                return fail(f"data URL belongs to {there}, referenced {d.location()} has different content")
            if not d.page or not all(compact(u) in self.page_text[d.page - 1] for u in addresses):
                return fail(f"{d.location()} address not confirmed on source page")
            anchor = "same URL"
        elif "same URL" in line:
            named = {v.target for v in refs if v.kind == "extracted footnote"}
            if len(named) < 2 or not urls(d.text) or any(urls(n.text) != urls(d.text) for n in self.notes if n.label in named):
                return fail(f"{d.location()} does not establish the claimed common URL")
            anchor = "equal URLs in the stated definitions"
        elif self.scan and line[ref.start:ref.end].startswith("[^"):
            anchor = "printed endnote and repair mark" if d.printed else "repair mark and unique bibliographic numbers on scan"
        else:
            # A text anchor must distinguish this definition or its call
            # from the other notes. No nearest-number fallback.
            wanted = terms(context)
            if "sources cited" in line:
                wanted |= self.cited_sources
            shared = wanted & terms(d.text)
            others = set().union(*(terms(n.text) for n in self.notes if n != d))
            distinct = shared - others
            at_call = wanted & terms(d.call)
            if not distinct and len(shared) < 2 and len(at_call) < 2:
                return fail(f"{d.location()} lacks a distinguishing text or data anchor in the note or call")
            anchor = "matching terms " + ", ".join(sorted(shared | at_call, key=lambda t: (-len(t), t))[:5])
        if self.lines[d.at - 1] not in self.slim_lines:
            return fail(f"definition {d.location()} differs or is missing in the slim view")
        section = re.search(r"Section (\d+(?:\.\d+)*), $", line[max(0, ref.start - 40):ref.start])
        if section and d.section != section[1]:
            return fail(f"{d.location()} called in section {d.section}, expected {section[1]}")
        if not d.call:
            return fail(f"{d.location()} has no corresponding call in the paper")
        if not d.page:
            return fail(f"{d.location()} could not be located on a source page")
        # A matching definition proves what the note meant. It does not
        # make an unqualified extracted number a correct printed citation.
        if ref.kind == "footnote" and d.printed and d.printed != d.label:
            other = [n.location() for n in self.notes if n.printed == ref.target]
            conflict = f" PDF footnote {ref.target} leads to {', '.join(other)}." if other else ""
            review = f" and check the numbering statement at agent/overview.md:{self.numbering_line}" if self.numbering_line else ""
            return fail(f"unqualified number points to {d.location()} by {anchor}.{conflict} "
                        f"Use PDF footnote {d.printed} (extracted footnote {d.label}){review}")
        return ok(f"{d.location()}, {anchor}")

    def section_pages(self, before):
        """Page ranges in outlines, bounded by independently located headings."""
        if self.headings is None:
            printed = defaultdict(set)
            for p, text in enumerate(self.pages, 1):
                for l in text.splitlines():
                    printed[compact(l)].add(p)
            self.headings = {}
            for l in self.independent.splitlines():
                if l.startswith("## ") and len(found := printed[compact(l[3:])]) == 1:
                    self.headings[compact(l[3:])] = next(iter(found))
        start = compact(before.removesuffix(" on"))
        if start.endswith("titlepageabstractkeywords") and "keywords" in self.headings:
            return "title through keywords", 1, self.headings["keywords"]
        if start.endswith("supplementarymaterial") and "supplementarymaterial" in self.headings:
            return "supplementary material", self.headings["supplementarymaterial"], len(self.pages)
        order = list(self.headings)
        for i, h in enumerate(order):
            if not h or not (start.endswith(h) or h == "references" and re.search(r"references\d+$", start)):
                continue
            a = self.headings[h]
            b = self.headings[order[i + 1]] if i + 1 < len(order) else len(self.pages)
            if h == "references" and i + 1 < len(order):
                b -= 1
            return h, a, max(a, b)
        if start.endswith("maintext") and "references" in self.headings:
            return "main text", 1, self.headings["references"]

    def figure_pages(self, fig):
        pages = {fig.page}
        if (0 < fig.page < len(self.pages) and len(fig.caption) > 38
                and compact(fig.caption)[-38:] in self.page_text[fig.page]):
            pages.add(fig.page + 1)
        return pages

    def caption_order(self, fig, page, expected):
        # figure_pages already located the end of the printed caption on
        # the next PDF page. The transcription can repeat that very passage.
        # Locate the whole caption heading and the beginning of the note.
        readings = self.readings(fig)
        note = self.saved.get(f"figures/{fig.fid}.md", "")
        if not readings or not note:
            return fail(f"cannot verify the order of caption and transcription for {fig.location()}")
        full, part = readings
        first = note.splitlines()[0]
        start = line_at(full, first, fig.at)
        part_start = line_at(part, first)
        caption = line_at(self.slim_rows, self.lines[fig.at - 1])
        pointer = line_at(self.slim_rows, self.pointers[fig.part])
        if not all((start, part_start, caption, pointer)):
            return fail(f"cannot locate the caption and transcription uniquely in both views for {fig.location()}")
        evidence = (f"Figure {fig.number} caption ending on PDF p.{page} at paper.md:{fig.at} and paper.slim.md:{caption}, "
                    f"transcription at paper.md:{start} and {fig.part}:{part_start} via paper.slim.md:{pointer}")
        if (fig.at < start) != (caption < pointer):
            return fail(f"views disagree on order of {evidence}")
        actual = "before" if fig.at < start else "after"
        if actual != expected:
            return fail(f"caption end is {actual} the transcription, note says {expected}. {evidence}")
        return ok(evidence)

    def page(self, ref, line, name, owner, refs):
        if "page range" in line and re.search(r"\(\d{4}[a-z]?\)", line):
            return "external", "bibliographic page range"
        if ref.kind == "source page" or re.match(r" of [\w/.-]+\.pdf\b", line[ref.end:]):
            return self.source_page(ref, line, owner, refs)
        n = self.folios.get(ref.target, int(ref.target) if ref.target.isdigit() else 0)
        if not 1 <= n <= len(self.pages):
            return fail(f"no such PDF page or printed folio in {len(self.pages)} pages")
        if name.startswith(("figures/", "data/")):
            f = self.figs.get(owner)
            if not f or f.page != n:
                if f and "caption" in line and n in self.figure_pages(f):
                    return ok(f"{f.location()}, caption continues on PDF p.{n}")
                return fail(f"{owner} is on PDF p.{f.page if f else '?'}")
            return ok(f.location())
        if name.startswith("equations/"):
            page = self.eqs.get(owner, {}).get("page")
            if str(page) != str(n):
                return fail(f"equations.json gives {owner} PDF p.{page}")
            return ok(f"equations.json {owner} PDF p.{n}")
        before, after = line[max(0, ref.start - 120):ref.start].rstrip(), line[ref.end:ref.end + 120]
        where = f"PDF p.{n} of {len(self.pages)}" + (f", printed {ref.target}" if str(n) != ref.target else "")
        if m := re.search(r"\bTable (\d+)(?:,| \(| on)?$", before, re.I):
            p = self.table_pages.get(m[1])
            return ok(f"{where}, Table {m[1]}") if n == p else fail(f"Table {m[1]} has PDF page {p or '?'}")
        # Limit directions to this page mention. A preceding range in
        # the same sentence may refer to several different figures.
        stop = min((r.start for r in refs if r.kind == "page" and r.start > ref.start), default=len(line))
        clause = line[ref.end:stop].lower()
        figures = {r.target for r in refs if r.kind == "figure" and ref.end <= r.start < stop}
        if figures and "caption" in clause and re.search(r"\b(?:end|tail|continu\w*)\b", clause):
            found = [f for label in figures for f in self.numbered.get(label, [])]
            if len(figures) != 1 or len(found) != 1 or n != found[0].page + 1 or n not in self.figure_pages(found[0]):
                return fail(f"{where} lacks a unique caption ending for Figure {', '.join(sorted(figures))}")
            if order := re.search(r"\b(before|after)\b[^.;]*\btranscription\b", clause):
                return self.caption_order(found[0], n, order[1])
            return ok(f"{where}, end of caption of {found[0].location()}")
        group = [r.target for r in refs if r.kind == "page" and r.start == ref.start]
        numbers = {self.folios.get(t, int(t)) for t in group if t.isdigit()}
        labels = [r.target for r in refs if r.kind == "figure" and r.end <= ref.start
                  and re.fullmatch(r"(?: with captions| on|,)?\s*\(?", line[r.end:ref.start])]
        if labels or before.lower().endswith("figures are on pdf"):
            figs = [f for label in labels for f in self.numbered.get(label, [])] if labels else list(self.figs.values())
            drawn = {p for f in figs for p in self.figure_pages(f)}
            if not numbers <= drawn or len(numbers) > 1 and numbers != drawn:
                return fail(f"the figures and their captions occupy PDF pages {sorted(drawn)}")
            return ok(f"{where}, figure or caption on pages {sorted(drawn)}")
        if self.folios and ref.target in self.folios:
            if m := re.search(r'paragraph beginning [“"]([^”"]+)', after):
                if n == min(numbers) and compact(m[1]) not in self.page_text[n - 1]:
                    return fail(f"{where} lacks the quoted opening")
            return ok(where + ", consecutive printed folios")
        if len(numbers) > 1:
            section = self.section_pages(before)
            if not section:
                return fail(f"{where}, no independent heading for this range")
            title, first, last = section
            if numbers != set(range(first, last + 1)):
                return fail(f"{title} occupies PDF pages {first} to {last}")
            return ok(f"{where}, {title} on pages {first} to {last}")
        if m := re.search(r"(Data Accessibility|Code and model availability|Table of Contents|Section (S\d+) is printed) \($", before, re.I):
            key = m[2] or m[1]
            if compact(key) not in self.page_text[n - 1]:
                return fail(f"{where} lacks {key}")
            return ok(f"{where}, {key}")
        if "supplementary title page" in before.lower():
            if "supplementarymaterial" not in self.page_text[n - 1]:
                return fail(f"{where} lacks the supplement heading")
            return ok(f"{where}, start of supplement")
        if name == "header.md" or re.search(r"(?i)title block|licen[cs]e|abstract|introduction", before):
            if n != 1:
                return fail(f"{where} is not the title page")
            return ok(f"{where}, title page")
        return fail(f"{where}, cannot identify the intended passage on this page")

    def resolve(self, name, field, line, context, ref, refs):
        owner = pathlib.PurePath(name).stem.split("_")[0]
        if ref.kind == "file":
            return self.file(name, ref, line, context, owner, refs)
        if ref.kind == "page count":
            actual = f"{len(self.pages)} PDF pages"
            return ok(actual) if ref.target == str(len(self.pages)) else fail(actual)
        if field == "page" and ref.kind == "page" and name in ("layout_overrides.json", "ocr_fixes.json"):
            if not self.scan or len(ref.target) > 5 or not 1 <= int(ref.target) <= len(self.pages):
                return fail("no matching scan page")
            return "input", f"scan instruction for PDF p.{ref.target} of {len(self.pages)}, not a reader link"
        if field == "figure" and name.startswith("data/"):
            f = self.figs.get(owner)
            if not f or f.number != ref.target:
                return fail(f"{owner} has figure number {f.number if f else '?'} in this conversion")
        if ref.kind in ("page", "source page"):
            return self.page(ref, line, name, owner, refs)
        if ref.kind == "quotation":
            if ref.target in self.independent and any(ref.target in text for text in self.pages):
                return "quotation", "unresolved label quoted from the original paper"
            return fail("quotation not found in the paper")
        if ref.kind == "figure":
            # The paper itself can point at the wrong plot. Check a literal
            # quotation against the original wording, separately from the
            # writer's own reference to the correct figure.
            for q in re.finditer(r'["“]([^"”\n]{1,120})["”]', line):
                if q.start() < ref.start and ref.end < q.end() and q[1].rstrip(")").endswith(line[ref.start:ref.end]):
                    phrase = compact(q[1])
                    found = [i for i, t in enumerate(self.page_text, 1) if phrase in t]
                    if found and phrase in compact(self.independent):
                        evidence = f"quoted cross-reference in source text on PDF pages {found}"
                        if ref.side:
                            status, target = self.figure(ref.target, side=ref.side)
                            return status, f"{evidence}, {target}"
                        return "quotation", evidence
                    return fail("quoted cross-reference absent from paper text or PDF")
        if ref.kind == "named footnote":
            return self.named_note(ref, line)
        if ref.kind in ("definition", "repair") or field in ("ocr", "starts") or (field == "why" and ref.kind.endswith("footnote")):
            if field in ("ocr", "starts"):
                return "input", "OCR string before correction, not a destination"
            if not any(d.label == ref.target and d.page for d in self.notes):
                return fail("no corresponding definition on a source page")
            return ok(f"repair of mark [^{ref.target}] with a published definition")
        if ref.kind.endswith("footnote"):
            return self.footnote(ref, line, context, refs)
        if ref.kind == "image":
            f = self.figs.get(owner)
            if not f or not f.images:
                return fail("no matching image")
            if "whole PDF page" not in f.link or not f.images[0].endswith(f"_page{f.page}.png"):
                kind = "a crop" if "cropped" in f.link else "not a whole page"
                return fail(f"current image {f.images[0]} at paper.md:{f.at + 2} is {kind}")
            return self.figure(owner, True)
        if ref.kind == "figure id" and (m := re.search(r"Figure ([\w.]+) is $", line[max(0, ref.start - 40):ref.start])):
            f = self.figs.get(ref.target)
            if f and f.number != m[1]:
                return fail(f"{ref.target} is Figure {f.number}, expected Figure {m[1]}")
        return self.figure(ref.target, ref.kind == "figure id", side=ref.side)


def audit(paper, manifest=None, published=None, pages=None, links=()):
    agents = dict(files(paper / "agent"))
    result = {"paper": paper.name, "files": dict.fromkeys(agents, 0), "references": []}
    cited, notes = [], {}
    for name, path in agents.items():
        if path.suffix.lower() not in (".md", ".json", ".py", ".txt", ".csv"):
            continue
        text = path.read_text()
        if name.endswith(".md"):
            notes[name] = settle(text.strip(), links)
        for line_no, offset, field, line, context in fields(name, text):
            refs = list(references(line))
            if field in ("page", "figure") and line.isdigit():
                refs.append(Ref(field, 0, len(line), line))
            if refs:
                cited.append((name, line_no, offset, field, line, context, refs))
    if not cited:
        return result
    if published is None:
        published = (paper / "out/paper.md").read_text()
    # Keep the original text layer for journal folios and labels on scans.
    # A second OCR pass can lose both. Never launch OCR for this check.
    if pages is None or manifest and manifest.get("scan"):
        pages = pdf_text(paper / "raw/paper.pdf")
    check = Check(paper, manifest or {}, published, pages, notes, agents)
    for name, line_no, offset, field, line, context, refs in cited:
        for ref in sorted(refs, key=lambda r: r.start):
            status, detail = check.resolve(name, field, line, context, ref, refs)
            result["files"][name] += 1
            result["references"].append(dict(file="agent/" + name, line=line_no, column=offset + ref.start + 1,
                                             field=field, kind=ref.kind, reference=line[ref.start:ref.end],
                                             target=ref.target, status=status, evidence=detail))
    for f in check.figs.values():
        for m in re.finditer(r"`(work/figsrc/[^`]+)`", f.link):
            result["references"].append(dict(file="out/paper.md", line=f.at + 2, column=m.start() + 2,
                                             field="", kind="generated", reference=m[1], target=m[1], status="method",
                                             evidence=f"generated vector-copy path outside bundle, durable image {f.images}"))
    return result


def run(paper, manifest=None, published=None, pages=None, links=()):
    ledger = audit(paper, manifest, published, pages, links)
    rows = ledger["references"]
    if not any(r["kind"] != "generated" for r in rows):
        return [], []
    failed = [r for r in rows if r["status"] == "FAIL"]
    report = ["", "## 4c. References in saved notes", ""]
    if failed:
        report += ["**FAIL**. Check each destination against the source. Correct the saved note in `agent/` "
                   "and run the conversion again. Leave the generated files in `out/` alone.", ""]
        for r in failed:
            place = f"{r['file']}:{r['line']}:{r['column']}" + (f" ({r['field']})" if r["field"] else "")
            target = f" ({code(r['target'])})" if r["target"] not in r["reference"] else ""
            report.append(f"- {code(place)} names {code(r['reference'])}{target}. Found {code(r['evidence'])}.")
    else:
        report.append("The local references checked in the saved notes agree with this conversion.")
    for detail in dict.fromkeys(r["evidence"] for r in rows if r["status"] == "view only"):
        report.append(f"- Both views contain a target missing from the index. {code(detail)}")
    if any(r["status"] == "method" and "work/" in r["target"] for r in rows):
        report.append("- Files under `work/` stay on the extraction computer. Use the published images and chart files in `out/`.")
    return report + [""], ["saved note references"] if failed else []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paper", type=pathlib.Path, nargs="+")
    print(json.dumps([audit(p) for p in parser.parse_args().paper], indent=2, ensure_ascii=False))
