"""Output stage shared by the TeX route (assemble.py) and the PDF route (assemble_pdf.py).

paper.md (full), paper.slim.md (pointers to parts/*.md), index.json (line/byte ranges, token counts), and the
header built from arXiv metadata. Both routes write the same formats, so validate.py and agents read them the same way.
"""
import json, re, shutil, subprocess, unicodedata

from labelpages import why_no_page
from safetext import code, esc, known_addresses, link, settle
from texmath import cell_to_text

try:
    import tiktoken
    _enc = tiktoken.get_encoding("o200k_base")
    count_tokens = lambda s: len(_enc.encode(s))
    TOKENIZER = "o200k_base"
except ImportError:  # rough fallback; index.json records which one was used
    count_tokens = lambda s: round(len(s) / 4)
    TOKENIZER = "chars/4 estimate"


_EXPLANATION = re.compile(
    r"(?m)(?P<quote>^>[ \t]*)?(?P<mark>\*{1,2}|_{1,2})(?:Explanation added during extraction \(not paper text\)|Extraction note):?"
    r"(?P=mark):?(?P<same>[^\n]*)(?:\n|\Z)")
_BULLETS = re.compile(r"\n*(?:[ \t]*[-*•] .*(?:\n|\Z)(?:[ \t]+\S.*(?:\n|\Z))*)+")
_PARAGRAPH = re.compile(r"\n*(?:(?!#|```|<!--|\||\*\*Eq\.|\*\*Unnumbered)\S.*(?:\n|\Z))+")


def without_explanations(text):
    """The text with every labelled explanation or extraction note blanked, line count kept.

    What a label covers: the whole blockquote it opens; else the rest of its line; else (label alone on its line) the
    paragraph below it and the bullet list below that, or the bullet list alone.
    """
    out, pos = [], 0
    for m in _EXPLANATION.finditer(text):
        if m.start() < pos:
            continue
        end = m.end()
        if m["quote"]:
            end = re.compile(r"(?:>.*(?:\n|\Z))*").match(text, end).end()
        elif not m["same"].strip():
            for block in (_BULLETS,) if _BULLETS.match(text, end) else (_PARAGRAPH, _BULLETS):
                below = block.match(text, end)
                end = below.end() if below else end
        out += [text[pos:m.start()], "\n" * text.count("\n", m.start(), end)]
        pos = end
    return "".join(out) + text[pos:]


MARKS = re.compile(r"ZZOBJ[a-z]+_\w+?ZZ|ZZENDOBJZZ")          # around each figure, table and equation (Views.owned)


def addresses_of(P, meta):
    """The addresses that this paper has: in the links and the text of its PDF, and in arXiv's facts about it. Only they can stand behind the words of a link in paper.md."""
    import pymupdf
    doc = pymupdf.open(P / "raw/paper.pdf") if (P / "raw/paper.pdf").exists() else []
    texts = [l.get("uri") or "" for page in doc for l in page.get_links()]
    for page in doc:
        t = page.get_text()
        texts += [t, t.replace("\n", "")]          # an address can go on in the next line
    ours = [f"https://arxiv.org/abs/{meta.get('id')}", f"https://doi.org/{meta.get('doi')}"]
    return known_addresses(*texts, *ours, *re.findall(r'https?://[^\s"]+', json.dumps(meta, ensure_ascii=False)))


def links_of(P):
    """The addresses that a link in this paper's files may have: the list that the conversion wrote, or a new one."""
    if (f := P / "work/links.json").exists():
        return set(json.loads(f.read_text()))
    meta = json.loads(f.read_text()) if (f := P / "raw/metadata.json").exists() else {}
    return addresses_of(P, meta)


class Views:
    def __init__(self, O, meta, man, links=None):
        self.O, self.meta, self.man = O, meta, man
        self.parts = {}  # key -> (full text, slim pointer)
        self.links = addresses_of(O.parent, meta) if links is None else set(links)

    def settled(self, text):
        """The text as it goes to a file (safetext.settle)."""
        return settle(text, self.links)

    def part(self, key, text, what, extra=""):
        """Register a block that the slim view replaces with a one-line pointer."""
        text = text.strip("\n")
        pointer = f"> **Slim view:** {what} omitted ({count_tokens(text)} tokens) → `parts/{key}.md`{extra}"
        self.parts[key] = (text, pointer)
        return f"ZZPART{key}ZZ"

    @staticmethod
    def owned(kind, key, block):
        """A figure, table or equation as it stands in the text, between two marks that write() takes out again. The index gets its exact range from them: a printed number can
        belong to two objects."""
        return f"ZZOBJ{kind}_{key}ZZ{block}ZZENDOBJZZ"

    PROVENANCE_NOTE = (
        "> **Extraction note:** Sections labelled \"(written during extraction, not paper text)\", "
        "\"*Explanation added during extraction*\", figure transcriptions, and `> **Extraction note:**` "
        "callouts are extractor-generated aids or measurements, not statements by the paper's authors. "
        "Do not cite extractor-computed values as results reported by the paper."
    )

    def with_note(self, doc):
        """The provenance note directly after the first H1 title line (or at the top), so both views carry it."""
        if self.PROVENANCE_NOTE in doc:
            return doc
        if (self.man.get("title_block") or {}).get("before_title"):
            m_h1 = re.search(r"(?m)^# [^\n]+\n+", doc)
        else:
            m_h1 = re.match(r"# [^\n]+\n+", doc)
        k = m_h1.end() if m_h1 else 0
        return doc[:k] + self.PROVENANCE_NOTE + "\n\n" + doc[k:]

    def expand(self, doc):
        """The text with every registered block written out in full."""
        return re.sub(r"ZZPART(\w+?)ZZ", lambda m: self.parts[m.group(1)][0], MARKS.sub("", doc))

    def write(self, doc, keep=True):
        """paper.md (full), paper.slim.md (pointers) and index.json (line/byte ranges, token counts). What they are made from is kept in work/views.json,
        because the values measured in charts are linked after this (link_values)."""
        O, man, meta = self.O, self.man, self.meta
        # the last step before the files: nothing that a paper or an agent wrote is HTML or a link after it, whatever has put it here
        # Settle each block without the index marks. A mark right after a closing code fence would hide the end of the equation.
        pieces = re.split(f"({MARKS.pattern})", doc)
        doc = "".join(piece if i % 2 else self.settled(piece) for i, piece in enumerate(pieces))
        self.parts = parts = {k: (self.settled(text), self.settled(pointer)) for k, (text, pointer) in self.parts.items()}
        if keep and (O.parent / "work").is_dir():
            (O.parent / "work/links.json").write_text(json.dumps(sorted(self.links), indent=0, ensure_ascii=False))
            (O.parent / "work/views.json").write_text(json.dumps({"doc": doc, "parts": parts}, ensure_ascii=False))
        doc = self.with_note(doc)
        rx = re.compile(r"ZZPART(?P<part>\w+?)ZZ|ZZOBJ(?P<kind>[a-z]+)_(?P<key>\w+?)ZZ|ZZENDOBJZZ")
        full, size, spans, pos = [], 0, [], 0          # spans: [kind, id, where it starts and ends in the full text]
        for m in rx.finditer(doc):
            full.append(doc[pos:m.start()])
            size, pos = size + len(full[-1]), m.end()
            if m["part"]:
                full.append(parts[m["part"]][0])
                size += len(full[-1])
            elif m["kind"]:
                spans.append([m["kind"], m["key"], size, None])
            else:
                spans[-1][3] = size
        full = "".join(full) + doc[pos:]
        slim = re.sub(r"ZZPART(\w+?)ZZ", lambda m: parts[m.group(1)][1], MARKS.sub("", doc))
        (O / "paper.md").write_text(full)
        (O / "paper.slim.md").write_text(slim)
        pdir = O / "parts"
        shutil.rmtree(pdir, ignore_errors=True)
        pdir.mkdir()
        for key, (text, _) in parts.items():
            (pdir / f"{key}.md").write_text(text + "\n")

        def loc(a, b):
            return {"line_start": full.count("\n", 0, a) + 1, "line_end": full.count("\n", 0, max(a, b - 1)) + 1,
                    "byte_start": len(full[:a].encode()), "byte_end": len(full[:b].encode()), "tokens": count_tokens(full[a:b])}

        heads, fence = [], False
        for m in re.finditer(r"(?m)^.*$", full):
            line = m.group(0)
            if line.startswith("```"):
                fence = not fence
            h = re.match(r"(#{1,4}) (.+)", line) if not fence else None
            if h:
                heads.append((m.start(), len(h.group(1)), h.group(2).strip()))
        sections = []
        for k, (a, lvl, title) in enumerate(heads):
            b = next((x[0] for x in heads[k + 1:] if x[1] <= lvl), len(full))
            sections.append({"title": title, "level": lvl, **loc(a, b)})
        objects, of = [], {(kind, x["id"]): x for kind, name in (("figure", "figures"), ("table", "tables"), ("equation", "equations")) for x in man[name]}
        for kind, key, start, end in spans:
            x = of[kind, key]
            numbers = x.get("numbers") or ([x["number"]] if x.get("number") else [])
            if kind != "equation" and (not numbers or x.get("part")):          # no number is printed, or it is the second part of a table
                continue
            head = re.compile(r"[ \t]*\*\*" + {"figure": "Figure ", "table": "Table "}.get(kind, r"(?:Eq\. \(|Unnumbered equation \()")).search(full, start, end)
            start = head.start() if head else start
            sec = [s["title"] for s in sections if s["byte_start"] <= len(full[:start].encode()) < s["byte_end"]]
            side = {"equation": ["equations.json"], "figure": [f"figures/{key}.png", f"figures/{key}.json"], "table": [f"tables/{key}.csv"]}[kind]
            objects.append({"kind": kind, "number": numbers[0] if numbers else None, "id": key, **({"numbers": numbers} if len(numbers) > 1 else {}),
                            "section": sec[-1] if sec else None, **loc(start, end),
                            **({"page": int(x["page"])} if kind == "figure" and x.get("preview_angles") and x.get("page") else {}),
                            "part": f"parts/{key}.md" if key in parts else None,
                            "sidecars": [s for s in side if (O / s).exists()]})
        index = {"paper": meta["title"], "arxiv_id": meta["id"], "tokenizer": TOKENIZER,
                 "files": {"paper.md": {"tokens": count_tokens(full), "lines": full.count("\n"), "bytes": len(full.encode())},
                           "paper.slim.md": {"tokens": count_tokens(slim), "lines": slim.count("\n"), "bytes": len(slim.encode())}},
                 "how_to_use": "Line ranges are 1-based and inclusive in paper.md. Read a section or object by its range, or "
                               "read paper.slim.md and open the parts/*.md file a pointer names. Expanding every pointer in "
                               "paper.slim.md with its part file reproduces paper.md exactly (checked by validate.py).",
                 "sections": sections, "objects": objects,
                 # where the paper's labels point in the PDF, and those whose page is not certain. A name that is in neither is no label of the paper
                 **({"label_pages": {k: int(lab["page"]) for k, lab in man["labels"].items() if lab.get("page")},
                     "labels_without_page": why_no_page(man["labels_without_page"]) if man.get("labels_without_page") else {}} if man.get("labels") else {}),
                 "parts": {k: {"tokens": count_tokens(t)} for k, (t, _) in parts.items()}}
        (O / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n")
        return full, slim


# what link_line adds; no word of it is evidence that the paper's text is there
WORKING = " The files in work/charts/ that the text below names are working files that are not in this folder: what was measured is in this CSV."
VALUES_LINK = re.compile(r" Measured values: `charts/\w+\.csv`\.(?:" + re.escape(WORKING) + r")?|; measured values: `charts/\w+\.csv`|[ ;] ?[Mm]easured values: none: [^\n]*? \(section 5b of `validation_report\.md`\)[.]?")


def link_line(line, fid, csv=None, why=None, working=False, warning=None):
    """The image under a caption, with its measured values or why it has none, and any warning about its orientation."""
    if not line.startswith("*") or not re.search(rf"`figures/{re.escape(fid)}(?:_page\d+)?\.\w+`", line):
        return line
    if warning and warning not in line and (" The transcription below was written during extraction" in line or "; no caption found)" in line):
        line += f"\n\n> **Extraction note:** {warning}"
    if why:
        why = " ".join(re.sub(r"[`*_\[\]<>|\\]", "", why).split())            # it can quote the figure
        said, csv = f"none: {why} (section 5b of `validation_report.md`)", "measured values: none"
        if csv in line.lower():
            return line
        if " The transcription below was written during extraction" in line:
            return line.replace(" The transcription below was written during extraction", f" Measured values: {said}. The transcription below was written during extraction", 1)
        return line.replace("; no caption found)", f"; measured values: {said}; no caption found)", 1)
    if not csv or csv in line:
        return line
    if " The transcription below was written during extraction" in line:
        return line.replace(" The transcription below was written during extraction", f" Measured values: `{csv}`.{WORKING if working else ''} The transcription below was written during extraction", 1)
    return line.replace("; no caption found)", f"; measured values: `{csv}`; no caption found)", 1)


def link_values(P, csvs, none=None, warnings=None):
    """Link the CSV or say why it is missing. A figure can have an orientation warning even without a chart.
    Rebuild paper.md, paper.slim.md and parts/ from work/views.json after the charts have been measured."""
    W, O = P / "work", P / "out"
    if not (W / "views.json").exists():
        return
    kept = json.loads((W / "views.json").read_text())
    doc, V = kept["doc"], Views(O, json.loads((P / "raw/metadata.json").read_text()), json.loads((W / "manifest.json").read_text()), links_of(P))
    V.parts = {k: tuple(v) for k, v in kept["parts"].items()}
    lines, ocr = doc.split("\n"), W / "paper_ocr.md"
    turned = {f["id"]: f["page"] for f in V.man.get("figures", []) if f.get("preview_angles") and f.get("page")}
    # a figure in which no plot was found (a diagram) can have a note that names a working file too
    cited = {k: "no plot with axes was found in it" for k, v in V.parts.items() if k.startswith("fig") and "work/charts/" in v[0] and k not in csvs and k not in (none or {})}
    warnings = warnings or {}
    none = {**{f: None for f in warnings if f not in csvs}, **(none or {}), **cited}
    for fid, csv, why in [*((f, c, None) for f, c in csvs.items()), *((f, None, w) for f, w in none.items())]:
        if why and "work/charts/" in V.parts.get(fid, ("",))[0]:          # the note was written from a measurement that is no longer published
            why += ". Chart numbers in the transcription below that cite work/charts/ are estimates which no published measurement confirms"
        working = bool(csv) and "work/charts/" in V.parts.get(fid, ("",))[0]
        warning = warnings.get(fid)
        link = lambda l: link_line(l, fid, csv, why, working, warning)
        k = next((k for k, l in enumerate(lines) if link(l) != l), None)
        if k is None:
            continue
        before, lines[k] = lines[k], link(lines[k])
        # Keep the image and values in the adjacent part that read --figure opens. A warning must travel with them
        # even when the generated placeholder separates the image from its vector text. Preserve that paragraph too.
        placeholder = "no transcription written for this figure yet."
        gap = 4 if warning and lines[k + 1:k + 4] == ["", f"> **Extraction note:** {placeholder}", ""] else 2
        if k + gap < len(lines) and not lines[k + 1] and MARKS.sub("", lines[k + gap]) == f"ZZPART{fid}ZZ":
            text, pointer = V.parts[fid]
            text = "\n".join([*lines[k:k + gap], text])
            image = re.search(r"`figures/[^`]+`", before).group()
            if fid in turned:
                image += f" (page {turned[fid]} of the PDF)"
            pointer = re.sub(r"omitted \(\d+ tokens\)", f"omitted ({count_tokens(text)} tokens)", pointer, count=1) + f" · image: {image}"
            if csv or why:
                pointer += " · measured values: " + (f"`{csv}`" if csv else "none, see there why")
            if warning:
                pointer += " · " + warning + (" · " + placeholder if gap == 4 else "")
            V.parts[fid] = (text, pointer)
            del lines[k:k + gap]
        if ocr.exists():                         # on a scan the text before the repairs changes in the same place
            old, repairs = ocr.read_text(), json.loads((O / "ocr_repairs.json").read_text())
            at = old.find(before)
            if at >= 0 and link(before) not in old:
                new = link(before)
                ocr.write_text(old[:at] + new + old[at + len(before):])
                for r in repairs:
                    r["at"] += (len(new) - len(before)) * (r["at"] > at)
                (O / "ocr_repairs.json").write_text(json.dumps(repairs, indent=1, ensure_ascii=False))
    V.write("\n".join(lines), keep=False)


def venue_lines(pdf):
    """Venue/copyright/date/reference-format lines a class file prints on page 1 (not in the LaTeX source)."""
    import pymupdf
    page = pymupdf.open(pdf)[0]
    H = page.rect.height
    out = []
    VENUE_CUE = re.compile(
        r"\b(Conference|Proceedings|Workshop|Symposium|Preprint|Copyright|Accepted|Published|Under review"
        r"|Creative Commons|ACM ISBN|ISBN|Licensed under)\b|©|doi\.org/10\.\d+",
        re.I,
    )
    for b in page.get_text("dict")["blocks"]:
        blines = [
            (l["bbox"][1], " ".join("".join(s["text"] for s in l["spans"]).split()))
            for l in b.get("lines", [])
        ]
        blines = [(y, t) for y, t in blines if t]
        if not blines:
            continue
        btext = " ".join(t for _, t in blines)
        # acmart prints an "ACM Reference Format:" block on page 1 (typically mid-left column)
        if btext.startswith("ACM Reference Format:"):
            out.extend(t for _, t in blines)
            continue
        # Bottom-margin copyright/venue block: keep all lines in the block when any line has a venue/copyright cue
        if blines[0][0] > 0.75 * H and VENUE_CUE.search(btext):
            out.extend(t for _, t in blines)
            continue
        for y, t in blines:
            if y > 0.75 * H and VENUE_CUE.search(t):
                out.append(t)
            elif y < 0.12 * H and re.fullmatch(
                    r"(?:20\d{2}-\d{1,2}-\d{1,2}|\d{1,2}\s+[A-Z][a-z]+\s+20\d{2}|[A-Z][a-z]+\s+\d{1,2},?\s+20\d{2})", t):
                out.append(t)
    return out


_TITLE_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})


def title_text(text):
    """Compare line wraps, composed accents and Latin printing ligatures without folding scripts or losing signs."""
    text = text.translate(_TITLE_LIGATURES)
    return " ".join(unicodedata.normalize("NFC", text).split())


def address_lines(lines, fields):
    """Keep complete LaTeX contact fields in the lines after the references on one PDF page.
    A field can wrap. A tick or part of an address by itself is no evidence."""
    key = lambda t: re.sub(r"[\W_]+", "", title_text(t).lower())
    wanted = {k for field in fields if len(k := key(field)) >= 4 and any(c.isalpha() for c in k)}
    longest = max(map(len, wanted), default=0)
    label = re.compile(r"(?i)^[⁰¹²³⁴⁵⁶⁷⁸⁹]*\s*(?:(?:e-?mail(?: address)?|url|current address|address):\s*)?")
    keys = [key(label.sub("", line)) for line in lines]
    out, i = [], 0
    while i < len(lines):
        text, end = "", i
        # Bound the search by the same forty lines as the old after-references reader.
        for j in range(i, min(i + 40, len(lines))):
            if not keys[j] or len(text) + len(keys[j]) > longest:
                break
            text += keys[j]
            if text in wanted:
                end = j + 1
        out.extend(lines[i:end])
        i = max(i + 1, end)
    return out


def auto_header(P, meta, man, author_source="the LaTeX source", venue=True):
    """Header from arXiv or PDF metadata when no agent/header.md has been written."""
    pdf_pages = re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", "--", str(P / "raw/paper.pdf")],
                                                              capture_output=True, text=True).stdout)
    is_non_arxiv = meta.get("source_type") in ("local_pdf", "url_pdf")
    if is_non_arxiv:
        src_label = meta.get("source_url") or meta.get("source_file") or meta["id"]
        facts = [f"<{src_label}>" if str(src_label).startswith("http") else code(src_label)]
    else:
        facts = [link(meta["id"], f"https://arxiv.org/abs/{meta['id']}")]
    if meta.get("published"):
        facts.append(f"submitted {meta['published'][:10]}" + (f", updated {meta['updated'][:10]}"
                                                                if meta.get("updated", "")[:10] != meta["published"][:10] else ""))
    if meta.get("categories"):
        facts.append(esc("; ".join(meta["categories"]) if isinstance(meta["categories"], list) else str(meta["categories"])))
    if pdf_pages:
        facts.append(f"{pdf_pages.group(1)} PDF pages")
    if meta.get("comment"):
        facts.append(f"arXiv comment: \"{esc(meta['comment'])}\"")
    if meta.get("license"):
        facts.append(f"licence: <{meta['license']}>")
    tb = man.get("title_block") or {}
    # the title as the paper prints it; arXiv's metadata title is typed separately and can differ from it
    printed = tb.get("title") or ""
    if tb.get("title_from_body"):
        # This heading replaces the centered text. Make its letters searchable and keep every sign.
        printed = printed.translate(_TITLE_LIGATURES)
    else:
        printed = re.sub(r"[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹]+(?=\s|$)", "", printed).strip()
    key = lambda t: re.sub(r"[\W_]+", "", t.lower())
    # arXiv's titles are LaTeX: "$\\sim 3.4 M_{\\odot}$" is ~ 3.4 M_⊙
    arxiv_title = cell_to_text(meta["title"], bold_markdown=False) if re.search(r"[\\$]", meta["title"]) else meta["title"]
    title = printed if man.get("route") != "pdf" and printed else arxiv_title
    src_hdr = "**Source:**" if is_non_arxiv else "**arXiv:**"
    before = "  \n".join(esc(line, start=True) for line in tb.get("before_title", []))
    lines = ([before, ""] if before else []) + [f"# {esc(title)}", ""]
    if meta.get("authors") or not is_non_arxiv:
        lines.append(f"**Authors:** {esc(', '.join(meta.get('authors', [])))}")
    lines.append(f"{src_hdr} {' · '.join(facts)}")
    if title_text(title) != title_text(arxiv_title) and (tb.get("title_from_body") or key(title) != key(arxiv_title)):
        lines += ["", f"**Title in the arXiv metadata (differs from the printed title):** {esc(arxiv_title)}"]
    said = " ".join(tb.get("title_lines") or [])
    words = lambda t: set(re.findall(r"[a-z]{3,}", unicodedata.normalize("NFKC", t).lower()))
    if words(said) - words(title):          # a subtitle that arXiv does not have
        lines += ["", f"**Title as printed:** {esc(said)}"]
    if tb.get("author"):
        lines += ["", f"**Author block as printed (from {author_source}):**", ""] + [f"> {esc(l)}  " for l in tb["author"]]
        lines[-1] = lines[-1].rstrip()
    for key, label in (("institute", "Affiliations"), ("correspondingauthor", "Corresponding author(s)"), ("date", "Date line"), ("pacs", "Classification"), ("keywords", tb.get("keywords_label") or "Keywords")):
        if tb.get(key):
            lines += ["", f"**{esc(label)} (as printed):** {esc(tb[key])}"]
    flat = lambda t: re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", t)).lower()
    page = flat(subprocess.run(["pdftotext", "-l", "1", "--", str(P / "raw/paper.pdf"), "-"], capture_output=True, text=True, errors="replace").stdout)
    # the PDF's own lines are read in several ways, as the authors' block, the margin's text and a note: a line that page 1 prints once is published once
    once = lambda t: page.count(flat(t)) < 2
    block = {flat(l) for l in tb.get("author") or []}
    v = [t for t in (venue_lines(P / "raw/paper.pdf") if venue else []) if not (flat(t) and flat(t) in block and once(t)) and t not in (tb.get("margin_in_the_text") or [])]
    if v:
        lines += ["", "**Printed in the page-1 margin by the class style (taken from the PDF):** " + esc(" ".join(v))]
    if tb.get("thanks"):
        lines += ["", "**Title-block footnotes:**", ""] + [f"- {esc(t)}" for t in tb["thanks"]]
    shown = [flat(" ".join(v)), *block, *([flat(f"Corresponding author(s) {tb['correspondingauthor']}")] if tb.get("correspondingauthor") else [])]
    notes = [t for t in tb.get("page_notes") or [] if not (once(t) and any((f := flat(t)) == x or len(f) >= 12 and f in x for x in shown))]
    if notes:
        lines += ["", "**Also printed on page 1 (taken from the PDF):**", ""] + [f"- {esc(t)}" for t in notes]
    return "\n".join(lines)
