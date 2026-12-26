"""Output stage shared by the TeX route (assemble.py) and the PDF route (assemble_pdf.py).

paper.md (full), paper.slim.md (pointers to parts/*.md), index.json (line/byte ranges, token counts), and the
header built from arXiv metadata. Both routes write the same formats, so validate.py and agents read them the same way.
"""
import json, re, shutil, subprocess, unicodedata

from safetext import no_html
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


class Views:
    def __init__(self, O, meta, man):
        self.O, self.meta, self.man = O, meta, man
        self.parts = {}  # key -> (full text, slim pointer)

    def part(self, key, text, what, extra=""):
        """Register a block that the slim view replaces with a one-line pointer."""
        text = text.strip("\n")
        pointer = f"> **Slim view:** {what} omitted ({count_tokens(text)} tokens) → `parts/{key}.md`{extra}"
        self.parts[key] = (text, pointer)
        return f"ZZPART{key}ZZ"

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
        m_h1 = re.match(r"(# [^\n]+\n+)", doc)
        k = m_h1.end() if m_h1 else 0
        return doc[:k] + self.PROVENANCE_NOTE + "\n\n" + doc[k:]

    def expand(self, doc):
        """The text with every registered block written out in full."""
        return re.sub(r"ZZPART(\w+)ZZ", lambda m: self.parts[m.group(1)][0], doc)

    def printed(self, text):
        """The text with every tag that the paper prints escaped (<EOS>, <img ...>), in captions, tables and headings too, on both routes. An agent's files stay word for word: an agent
        writes Markdown on purpose, and the validator looks for its text as it is."""
        agent = self.O.parent / "agent"
        kept = sorted({t for f in (agent.rglob("*.md") if agent.is_dir() else ()) if (t := f.read_text().strip()) and t in text}, key=len, reverse=True)
        for n, t in enumerate(kept):
            text = text.replace(t, f"\ue020{n}\ue021")
        text = no_html(text)
        return re.sub("\ue020(\\d+)\ue021", lambda m: kept[int(m.group(1))], text)

    def write(self, doc, keep=True):
        """paper.md (full), paper.slim.md (pointers) and index.json (line/byte ranges, token counts). What they are made from is kept in work/views.json,
        because the values measured in charts are linked after this (link_values)."""
        O, parts, man, meta = self.O, self.parts, self.man, self.meta
        if keep and (O.parent / "work").is_dir():
            (O.parent / "work/views.json").write_text(json.dumps({"doc": doc, "parts": parts}, ensure_ascii=False))
        parts = {k: (self.printed(text), pointer) for k, (text, pointer) in parts.items()}
        doc = self.printed(doc)
        doc = self.with_note(doc)
        rx = re.compile(r"ZZPART(\w+)ZZ")
        full, spans, pos = [], {}, 0
        for m in rx.finditer(doc):
            full.append(doc[pos:m.start()])
            start = sum(map(len, full))
            full.append(parts[m.group(1)][0])
            spans[m.group(1)] = (start, start + len(parts[m.group(1)][0]))
            pos = m.end()
        full = "".join(full) + doc[pos:]
        slim = rx.sub(lambda m: parts[m.group(1)][1], doc)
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
        objects = []
        eq_ids = {n: e["id"] for e in man["equations"] for n in (e.get("numbers") or ([e["number"]] if e["number"] else []))}
        # figures and tables start at the assembler's own "**Figure N.**" (an agent file may use "**Figure N: …**" inside)
        # numbers as printed: 3, S2, 2a, B.1, A1, 1.4, IV; equations also take \tag names
        num2id = {("Figure", f["number"]): f["id"] for f in man["figures"] if f.get("number")}
        num2id.update({("Table", t["number"]): t["id"] for t in man["tables"] if t.get("number") and not t.get("part")})
        for m in re.finditer(r"(?m)^[ \t]*\*\*(?:(Figure|Table) ([\w.]+?)\.\*\*|Eq\. \(((?:[^()\s]|\([^()\s]*\))+)\)(?:[.:]| to \()"
                             r"|Unnumbered equation \((eq\d+)\))", full):
            kind, n, eid = m.group(1) or "Eq", m.group(2) or m.group(3), m.group(4)
            key = (num2id.get((kind, n)) or {"Figure": f"fig{n}", "Table": f"table{int(n):02d}" if n.isdigit() else f"table_{n}"}.get(kind)) if n else None
            if key in spans:
                end = spans[key][1]
            else:  # equation: its code block plus the explanation paragraphs that follow it
                end = full.find("```", full.find("```", m.end()) + 3) + 3
                while (nxt := re.match(r"\n\n(\*Explanation|- |  )", full[end:])):
                    end = full.find("\n\n", end + 2) if full.find("\n\n", end + 2) > 0 else len(full)
            sec = [s["title"] for s in sections if s["byte_start"] <= len(full[:m.start()].encode()) < s["byte_end"]]
            side = (["equations.json"] if kind == "Eq" else
                    [f"figures/{key}.png", f"figures/{key}.json"] if kind == "Figure" else [f"tables/{key}.csv"])
            objects.append({"kind": {"Eq": "equation"}.get(kind, kind.lower()), "number": n,
                            **({"id": eid or eq_ids.get(n)} if kind == "Eq" else {}),
                            "section": sec[-1] if sec else None, **loc(m.start(), end),
                            "part": f"parts/{key}.md" if key in parts else None,
                            "sidecars": [s for s in side if (O / s).exists()]})
        index = {"paper": meta["title"], "arxiv_id": meta["id"], "tokenizer": TOKENIZER,
                 "files": {"paper.md": {"tokens": count_tokens(full), "lines": full.count("\n"), "bytes": len(full.encode())},
                           "paper.slim.md": {"tokens": count_tokens(slim), "lines": slim.count("\n"), "bytes": len(slim.encode())}},
                 "how_to_use": "Line ranges are 1-based and inclusive in paper.md. Read a section or object by its range, or "
                               "read paper.slim.md and open the parts/*.md file a pointer names. Expanding every pointer in "
                               "paper.slim.md with its part file reproduces paper.md exactly (checked by validate.py).",
                 "sections": sections, "objects": objects,
                 "parts": {k: {"tokens": count_tokens(t)} for k, (t, _) in parts.items()}}
        (O / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n")
        return full, slim


# what link_line adds; no word of it is evidence that the paper's text is there
WORKING = " The files in work/charts/ that the text below names are working files that are not in this folder: what was measured is in this CSV."
VALUES_LINK = re.compile(r" Measured values: `charts/\w+\.csv`\.(?:" + re.escape(WORKING) + r")?|; measured values: `charts/\w+\.csv`|[ ;] ?[Mm]easured values: none: [^\n]*? \(section 5b of `validation_report\.md`\)[.]?")


def link_line(line, fid, csv=None, why=None, working=False):
    """The line under a figure's caption that names its image, with the path of its measured values, or why a chart gives none."""
    if why:
        why = " ".join(re.sub(r"[`*_\[\]<>|\\]", "", why).split())            # it can quote the figure
        said, csv = f"none: {why} (section 5b of `validation_report.md`)", "measured values: none"
        if not line.startswith("*") or not re.search(rf"`figures/{re.escape(fid)}(?:_page\d+)?\.\w+`", line) or csv in line.lower():
            return line
        if " The transcription below was written during extraction" in line:
            return line.replace(" The transcription below was written during extraction", f" Measured values: {said}. The transcription below was written during extraction", 1)
        return line.replace("; no caption found)", f"; measured values: {said}; no caption found)", 1)
    if not line.startswith("*") or not re.search(rf"`figures/{re.escape(fid)}(?:_page\d+)?\.\w+`", line) or csv in line:
        return line
    if " The transcription below was written during extraction" in line:
        return line.replace(" The transcription below was written during extraction", f" Measured values: `{csv}`.{WORKING if working else ''} The transcription below was written during extraction", 1)
    return line.replace("; no caption found)", f"; measured values: `{csv}`; no caption found)", 1)


def link_values(P, csvs, none=None):
    """Name the measured values of each figure, {figure id: path of its CSV}, or why a chart has none, {figure id: reason}, in the line under its caption, in paper.md, paper.slim.md and parts/. The charts
    are measured after the PDF route has written these files, so they are written again from work/views.json."""
    W, O = P / "work", P / "out"
    if not (W / "views.json").exists():
        return
    kept = json.loads((W / "views.json").read_text())
    doc, V = kept["doc"], Views(O, json.loads((P / "raw/metadata.json").read_text()), json.loads((W / "manifest.json").read_text()))
    V.parts = {k: tuple(v) for k, v in kept["parts"].items()}
    lines, ocr = doc.split("\n"), W / "paper_ocr.md"
    # a figure in which no plot was found (a diagram) can have a note that names a working file too
    cited = {k: "no plot with axes was found in it" for k, v in V.parts.items() if k.startswith("fig") and "work/charts/" in v[0] and k not in csvs and k not in (none or {})}
    none = {**(none or {}), **cited}
    for fid, csv, why in [*((f, c, None) for f, c in csvs.items()), *((f, None, w) for f, w in (none or {}).items())]:
        if why and "work/charts/" in V.parts.get(fid, ("",))[0]:          # the note was written from a measurement that is no longer published
            why += ". Chart numbers in the transcription below that cite work/charts/ are estimates which no published measurement confirms"
        working = bool(csv) and "work/charts/" in V.parts.get(fid, ("",))[0]
        link = lambda l: link_line(l, fid, csv, why, working)
        k = next((k for k, l in enumerate(lines) if link(l) != l), None)
        if k is None:
            continue
        before, lines[k] = lines[k], link(lines[k])
        # with the figure's note right below it, the line goes into the note's part, so that parts/<id>.md names the values too
        if lines[k + 1:k + 3] == ["", f"ZZPART{fid}ZZ"]:
            text, pointer = V.parts[fid]
            text = f"{lines[k]}\n\n{text}"
            image = re.search(r"`figures/[^`]+`", before).group()
            V.parts[fid] = (text, re.sub(r"omitted \(\d+ tokens\)", f"omitted ({count_tokens(text)} tokens)", pointer, count=1) + f" · image: {image} · measured values: " + (f"`{csv}`" if csv else "none, see there why"))
            del lines[k:k + 2]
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


def auto_header(P, meta, man, author_source="the LaTeX source", venue=True):
    """Header from arXiv or PDF metadata when no agent/header.md has been written."""
    pdf_pages = re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", "--", str(P / "raw/paper.pdf")],
                                                              capture_output=True, text=True).stdout)
    is_non_arxiv = meta.get("source_type") in ("local_pdf", "url_pdf")
    if is_non_arxiv:
        src_label = meta.get("source_url") or meta.get("source_file") or meta["id"]
        facts = [f"<{src_label}>" if str(src_label).startswith("http") else f"`{src_label}`"]
    else:
        facts = [f"[{meta['id']}](https://arxiv.org/abs/{meta['id']})"]
    if meta.get("published"):
        facts.append(f"submitted {meta['published'][:10]}" + (f", updated {meta['updated'][:10]}"
                                                                if meta.get("updated", "")[:10] != meta["published"][:10] else ""))
    if meta.get("categories"):
        facts.append("; ".join(meta["categories"]) if isinstance(meta["categories"], list) else str(meta["categories"]))
    if pdf_pages:
        facts.append(f"{pdf_pages.group(1)} PDF pages")
    if meta.get("comment"):
        facts.append(f"arXiv comment: \"{meta['comment']}\"")
    if meta.get("license"):
        facts.append(f"licence: <{meta['license']}>")
    tb = man.get("title_block") or {}
    # the title as the paper prints it; arXiv's metadata title is typed separately and can differ from it
    printed = re.sub(r"[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹]+(?=\s|$)", "", tb.get("title") or "").strip()
    key = lambda t: re.sub(r"[\W_]+", "", t.lower())
    # arXiv's titles are LaTeX: "$\\sim 3.4 M_{\\odot}$" is ~ 3.4 M_⊙
    arxiv_title = cell_to_text(meta["title"], bold_markdown=False) if re.search(r"[\\$]", meta["title"]) else meta["title"]
    title = printed if man.get("route") != "pdf" and printed else arxiv_title
    src_hdr = "**Source:**" if is_non_arxiv else "**arXiv:**"
    lines = [f"# {title}", ""]
    if meta.get("authors") or not is_non_arxiv:
        lines.append(f"**Authors:** {', '.join(meta.get('authors', []))}")
    lines.append(f"{src_hdr} {' · '.join(facts)}")
    if title != arxiv_title and key(title) != key(arxiv_title):
        lines += ["", f"**Title in the arXiv metadata (differs from the printed title):** {arxiv_title}"]
    said = " ".join(tb.get("title_lines") or [])
    words = lambda t: set(re.findall(r"[a-z]{3,}", unicodedata.normalize("NFKC", t).lower()))
    if words(said) - words(title):          # a subtitle that arXiv does not have
        lines += ["", f"**Title as printed:** {said}"]
    if tb.get("author"):
        lines += ["", f"**Author block as printed (from {author_source}):**", ""] + [f"> {l}  " for l in tb["author"]]
        lines[-1] = lines[-1].rstrip()
    for key, label in (("institute", "Affiliations"), ("correspondingauthor", "Corresponding author(s)"), ("date", "Date line"), ("pacs", "Classification"), ("keywords", tb.get("keywords_label") or "Keywords")):
        if tb.get(key):
            lines += ["", f"**{label} (as printed):** {tb[key]}"]
    v = venue_lines(P / "raw/paper.pdf") if venue else []
    if v:
        lines += ["", "**Printed in the page-1 margin by the class style (taken from the PDF):** " + " ".join(v)]
    if tb.get("thanks"):
        lines += ["", "**Title-block footnotes:**", ""] + [f"- {t}" for t in tb["thanks"]]
    if tb.get("page_notes"):
        lines += ["", "**Also printed on page 1 (taken from the PDF):**", ""] + [f"- {t}" for t in tb["page_notes"]]
    return "\n".join(lines)
