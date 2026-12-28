#!/usr/bin/env python3
"""Stage 6: check out/paper.md against the arXiv PDF and the manifest.

1. Text accounting: every PDF word must be explained by the output or by an explicit exclusion rule.
   a. exact: inside a word 8-gram that also occurs in paper.md
   b. reordered in place: the run's words all occur between the 8-grams that bracket it in paper.md
      (inline math, interleaved captions, footnote placement), not counting words an exact match already used for
      PDF text elsewhere (overview, transcriptions, explanations and "> **Extraction note:**" blockquotes are
      not evidence)
   c. figure / table / equation: words that belong to that object in the source AND occur in the
      object's output (transcription + JSON, Markdown table + CSV, equation block)
   d. excluded: matched by a rule in EXCLUDE (not paper content, e.g. arXiv's margin stamp)
   Anything else is listed in full as unaccounted and fails the run.
2. Numbers: every numeric token in the PDF must appear in paper.md (or a sidecar file).
3. Structure: object counts, leftover placeholders / LaTeX commands / unresolved refs.
4. Claims: arithmetic re-checks listed in agent/claims.json.
Writes out/validation_report.md and exits non-zero on failures.
usage: validate.py <paper_dir>
"""
import sys
import guard

if __name__ == "__main__" and guard.INSIDE not in sys.argv:
    sys.exit(guard.run(__file__, sys.argv[1]))          # the check runs in a program of its own, so that there is a report when it breaks or takes too long

if guard.INSIDE in sys.argv:
    guard.limit()

import ast, bisect, csv, functools, itertools, json, math, operator, os, pathlib, re, unicodedata
import pymupdf
import agentnums
import chart_values
import inplace
import judge
import meaning
import noterefs
import drawn as drawings
import passages
import pdf_equations
import plain_words
import signs
import structure
import raster_chart
import scan
import tablecheck
from figsource import chart_stem
from labelpages import labels_said
from safetext import clean, code, esc, fence, harmless, settle
from pdftext import MATHFONT, STAMP, Margins, footnote_marks, running_heads, text_dict
from texmath import FUNC_NAMES, tex_to_text
from views import VALUES_LINK, links_of, without_explanations
from collections import Counter, defaultdict

P = pathlib.Path(sys.argv[1]).resolve()
O = P / "out"
(O / "validation_report.md").unlink(missing_ok=True)      # after a crash there is no report, rather than the last run's
man = json.loads((P / "work/manifest.json").read_text())
published = (O / "paper.md").read_text()
# On a scan the text checks (sections 1 and 2) compare the PDF's OCR text with the OCR text the assembler kept; what an
# agent then read from the page images is checked as a list of repairs, and everything after that uses paper.md itself
_ocr_md = P / "work/paper_ocr.md"
md = _ocr_md.read_text() if man.get("scan") and _ocr_md.exists() else published
PDF = P / man.get("text_pdf", "raw/paper.pdf")   # PDF route on a scan: the OCRed copy
# the stamp of papers before 2007 has no subject class; arXiv's own TeX adds the notice about figures that it could not place
EXCLUDE = [("arXiv identifier stamp in the page margin", STAMP.pattern),
           ("arXiv's notice about a figure", r"This figure \"[^\"\n]+\" is available in \"\w+\"\s+format from:\s+https?://arxiv\.org/ps/\S+")]
# a glyph the PDF maps to no character prints as ⍰ (glyphs.py); the word it touches cannot be checked, so word pieces
# joined to one are taken out on both sides and counted
UNKNOWN_WORD = re.compile(r"[\w⍰]*⍰[\w⍰]*")
UNKNOWN_RULE = "word pieces joined to a glyph the PDF maps to no character (⍰)"

# PyMuPDF rather than pdftotext: pdftotext always removes line-end hyphens (turning real compounds
# like free-form into "freeform") and merges side-by-side captions; PyMuPDF keeps both as printed.

_doc = pymupdf.open(PDF)
if guard.INSIDE in sys.argv:
    guard.limit(len(_doc))
_marks = footnote_marks(_doc)
n_marks = sum(len(v) for v in _marks.values())
sidecars = " ".join(p.read_text() for p in (O / "tables").glob("*.csv"))
sidecars += " ".join(p.read_text() for p in (O / "figures").glob("*.json"))


# letters that Unicode does not split into a letter and a mark; many PDFs draw them as a letter and a stroke
_NO_PARTS = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ħ": "h", "ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE"})


@functools.lru_cache(maxsize=50_000)
def plain(t):
    """Drop accents, including the spacing accents PDF text uses (Guti´errez → Gutierrez)."""
    if t.isascii():          # nearly every line, and this is called several hundred thousand times
        return re.sub(r"(?<=[A-Za-z])`(?=[A-Za-z])", "", t) if "`" in t else t
    t = re.sub(r"[\u00b4\u00a8\u02c6\u02dc\u00af\u02d8\u02c7\u00b8\u02da\u02d9]|(?<=[A-Za-z])\u0060(?=[A-Za-z])", "", t).replace("ı", "i")
    t = t.translate(_NO_PARTS)
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c))


SUB, SUP = r"(\{[^{}]*\}|\w+)", r"(\{[^{}]*\}|\(\w+\)|\w+)"
# a base can follow a one-letter script with no space: D_eH_{low}^{t_D}
STACKED = re.compile(rf"(?:\b|(?<=[_^]\w))(\w)(?:_{SUB}\^{SUP}|\^{SUP}_{SUB})")


def stack_parts(m):
    """(base, sub, sup) of a stacked script, whichever order it is written in."""
    sub, sup = (m.group(2), m.group(3)) if m.group(2) else (m.group(5), m.group(4))
    return m.group(1), sub.strip("{}"), sup.strip("{}")


@functools.lru_cache(maxsize=100_000)
def strip_md(t, stack_sep=" ", stack_lead=""):
    """Make Markdown/Unicode math tokenize the way the PDF text layer renders it."""
    t = UNKNOWN_WORD.sub(" ", plain(t))
    t = re.sub(r"(\S)\[\^(\d+)\](?!:)", r"\1", t)               # footnote marks are dropped on both sides
    t = re.sub(r"(?m)^\[\^(\d+)\]:\s*", "", t)
    # raised citation and affiliation numbers after a word (dataset^{14}, changes^{16,17}): dropped like the PDF's
    # raised marks; after a one-letter base (n^{2}) it is math and stays
    t = re.sub(r"(?<=[A-Za-z]{3})\^\{[\d,–\-*†‡ ]+\}", "", t)
    if t.startswith("> "):                 # the author block: Ablikim^1, Adlarson^73
        t = re.sub(r"(?<=[A-Za-z]{2})\^(?:\d{1,3}(?=,|;|\.?$| )|\{[\d,*†‡]+\})", "", t)
    # marks with letters (72A, note b) are compared: they print glued to the name, Sosio72A,72C (see _whole_lists in pdftext.py)
    t = re.sub(r"(?<=[A-Za-z]{2})\^\{(\d{1,3}[A-Z]?(?:,(?:\d{1,3}[A-Z]?|[a-z]|[∗*†‡§¶]))*)\}", r"\1", t)
    t = re.sub(r"\b10\.\d{4,9}/\S+|https?://\S+", lambda m: m.group(0).replace("_", " "), t)  # DOIs/URLs: _ is not a subscript
    t = re.sub(r"Σ(?=(?:_(?:\{[^{}]*\}|\w+))?\^)", "P", t)     # an upper limit prints glued to the sum: Σ_{m=1}^{h_n} → "Phn m 1"
    t = re.sub(r"Σ", " P ", t)                                  # cmex summation glyph extracts as "P"
    # a script inside a braced script prints with it: σ_i^{C_{sw}} → σ_i^{Csw}, so the stacked rule below sees it
    while (t2 := re.sub(r"(\{[^{}]*?)[_^]\{([^{}]*)\}", r"\1\2", t)) != t:
        t = t2
    # stacked scripts print superscript first: t_v^{err} → "terr v", y_v^{(b)} → "y(b) v"
    t = STACKED.sub(lambda m: "{0}{4}{2}{3}{1}".format(*(re.sub(r"[_^{}]", "", x) for x in stack_parts(m)), stack_sep, stack_lead), t)
    while (t2 := re.sub(r"(\w)[_^]\{([^{}]*)\}", r"\1\2", t)) != t:  # braced scripts, inner first: ℝ^{w_{span}} → ℝwspan
        t = t2
    t = re.sub(r"\b([A-Za-z])_([A-Za-z]\w*)", r"\1\2", t)       # single-letter base: k_semantic → ksemantic
    t = re.sub(r"\b(\w)[_^](\w{1,5})(?![\w_])", r"\1\2", t)     # short scripts: m_t → mt
    t = re.sub(r"(\d)\^(\d{1,3})\b", r"\1\2", t)                 # powers print as plain digits: 10^4 → 104
    t = re.sub(r"\b(log|exp|max|min|arg|sin|cos)_(\w{1,5})\b", r"\1\2", t)  # log_k → logk
    t = re.sub(r"\*\*(?=\w)|(?<=\w)\*\*", "", t)                 # bold inside a word: **B**idirectional
    t = re.sub(r"[*_`#>|]", " ", t)
    return t


word_count, hyphen_count = Counter(), Counter()  # filled from paper.md once it is tokenized


md_flat = ""  # paper.md, lowercased with collapsed spaces, for tie-breaks


def should_join(a, b, nxt=""):
    """A hyphen at a line end is either a word split (con-struction) or a real compound (query-stage,
    Fast R-CNN): join when the output uses the joined word more often than the hyphenated one. When it
    uses both, the form followed by the same next word in the output decides."""
    j, h = (a + b).lower(), (a + "-" + b).lower()
    if word_count[j] and hyphen_count[h] and nxt:
        joined_here, hyph_here = f"{j} {nxt.lower()}" in md_flat, f"{h} {nxt.lower()}" in md_flat
        if joined_here != hyph_here:
            return joined_here
    return word_count[j] > 0 and word_count[j] >= hyphen_count[h]


def norm(t, vocab=None):
    t = unicodedata.normalize("NFKC", plain(t))
    # a line-end hyphen after a digit is a range or a compound (pp. 439-\n458, 3-\nyear), never a split word
    if vocab is not None:          # "691Har-/bor": a number printed right against a word that is cut at the end of the line is two words, when paper.md has the second one
        t = re.sub(r"(?<!\w)(\d+)([^\W\d_]+)-\n([^\W\d_]+)", lambda m: f"{m.group(1)} {m.group(2)}{m.group(3)}" if word_count[(m.group(2) + m.group(3)).lower()] else m.group(), t)
    t = re.sub(r"(\w+)-\n(\w+)(?=(\W{1,3}\w+)?)", lambda m: m.group(1) + m.group(2)
               if not m.group(1)[-1].isdigit()
               and (vocab is None or should_join(m.group(1), m.group(2), re.sub(r"\W", "", m.group(3) or "")))
               else m.group(1) + " " + m.group(2), t)
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.findall(r"[a-z0-9]+", t.lower())


report, failures = ["# Validation report", ""], []

# ---------- 1. text accounting ----------
# Text written during extraction (overview, figure transcriptions, explanations) is not evidence that a paper
# word survived. Words printed inside a figure are credited through that figure's object (section c below).
LINKS = links_of(P)


def as_published(text):
    """An agent's text as it stands in paper.md: HTML in it, and a link to an address that the paper does not have, are text there."""
    return settle(text, LINKS)


def check_pdf_proposals(text):
    """Replay accepted PDF proposals and rejections with a glyph-checked layout. Only the exact attribution is converter text.
    The returned text keeps the formula and every line number. Section 5 reports each replay separately."""
    if man.get("route") != "pdf" or man.get("scan"):
        return text, {}
    automatic = [(i, e) for i, e in enumerate(man["equations"])
                 if (e.get("rendering") == "proposal" or
                     (e.get("rendering") == "layout" and e.get("latex_proposal") and
                      (e.get("proposal_check") or {}).get("status") == "mismatch"))
                 and not (P / "agent/equations" / f"{e['id']}.md").exists()]
    if not automatic:
        return text, {}
    try:
        cache = json.loads((P / "work/docling/formulas.json").read_text())
        sidecar = json.loads((O / "equations.json").read_text())
        index = json.loads((O / "index.json").read_text())
        objects = [o for o in index["objects"] if o["kind"] == "equation"]
    except (OSError, ValueError, KeyError, TypeError):
        return text, {e["id"]: "cannot read the formula cache, equation records or index" for _, e in automatic}

    lines, checks = text.split("\n"), {}
    # The index gives both line and byte ranges in the unmodified publication.
    byte_at = [0]
    for line in lines:
        byte_at.append(byte_at[-1] + len(line.encode()) + 1)
    for i, e in automatic:
        eid = e["id"]
        try:
            engine = cache["engine"]
            if (engine != man["equation_engine"] or
                    not re.fullmatch(r"Docling (?:\?|[0-9]+(?:\.[0-9]+)+(?:a[0-9]+|b[0-9]+|rc[0-9]+|\.post[0-9]+|\.dev[0-9]+)?) \(formula enrichment model\)", engine)):
                checks[eid] = "the proposal engine does not match the formula cache"
                continue
            obj = objects[i]
            if (eid != f"eq{i + 1}" or obj["id"] != eid or obj["number"] != e["number"] or
                    obj.get("numbers") != (e["numbers"] if len(e["numbers"]) > 1 else None) or
                    obj["sidecars"] != ["equations.json"] or sidecar[i] != e or
                    e["crop"] != f"equations/{eid}.png" or not (O / e["crop"]).is_file()):
                checks[eid] = "the index, equation record or crop does not match this display"
                continue
            page = _doc[int(e["page"]) - 1]
            rect = pymupdf.Rect(e["bbox"])
            replay = pdf_equations.record(page, rect, eid, e["numbers"], cache["formulas"], engine)
            replay["rendering"], block = pdf_equations.automatic_block(page, rect, replay, engine)
            if replay != e:
                checks[eid] = "the cached proposal, its glyph check or its repairs differ"
                continue
            note_line = pdf_equations.at_index(lines, obj, as_published(block))
            if (note_line is None or
                    obj["byte_start"] != byte_at[obj["line_start"] - 1] or obj["byte_end"] != byte_at[obj["line_end"]] - 1):
                checks[eid] = "the published formula or its attribution differs from the checked proposal"
                continue
            checks[eid] = ""
            lines[note_line - 1] = ""
        except (KeyError, IndexError, TypeError, ValueError):
            checks[eid] = "incomplete data for the checked proposal"
    return "\n".join(lines), checks


md, proposal_checks = check_pdf_proposals(md)
overview = as_published((P / "agent/overview.md").read_text().strip()) if (P / "agent/overview.md").exists() else ""
evidence = md.replace(overview, "\n" * overview.count("\n")) if overview else md     # keeps paper.md line numbers
transcriptions = sorted((P / "agent/figures").glob("*.md")) if (P / "agent/figures").is_dir() else []
for _tf in transcriptions:
    _body = as_published(_tf.read_text().strip()).strip("\n")
    if _body.strip():
        evidence = evidence.replace(_body, "\n" * _body.count("\n"))
_h = evidence.find("\n## ")
# affiliation marks in the header (Xu¹, ¹Shanghai) are dropped like the PDF's raised marks
evidence = re.sub(r"(?<=\w)[¹²³⁴⁵⁶⁷⁸⁹⁰]+|[¹²³⁴⁵⁶⁷⁸⁹⁰]+(?=\w)", "", evidence[:_h]) + evidence[_h:]
# labelled explanations and extraction notes are not paper text either: a note that quotes a footnote must not stand
# in for the footnote
evidence = VALUES_LINK.sub("", without_explanations(evidence))
# the address behind a link's words is not printed: [our data](https://example.org) gives the words "our data"
LINK_TARGET = re.compile(r"(?<=\])\((?:https?://|mailto:|www\.)[^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)")
evidence = LINK_TARGET.sub("", evidence)
md_lines = evidence.split("\n")
mw, ml = [], []          # paper.md tokens and the line each comes from
_fenced = False             # in a listing, b**2 is code and no bold text; blocks marked "text" hold equations and prompts
for _k, _line in enumerate(md_lines):
    if _line.startswith("```"):
        _fenced = not _fenced and _line.strip() not in ("```", "```text")
    _t = norm(plain(_line) if _fenced or _line.startswith("    ") else strip_md(_line))
    mw += _t; ml += [_k] * len(_t)
vocab = set(mw)
mw_text = f" {' '.join(mw)} "
word_count.update(mw)
md_flat = " ".join(re.sub(r"[^\w\s-]", " ", plain(evidence)).lower().split())
hyphen_count.update(f"{a}-{b}".lower() for a, b in re.findall(r"(\w+)-(\w+)", plain(evidence)))

compounds = {f"{a}-{b}".lower() for a, b in re.findall(r"(?<!\w)(?=(\w+)-(\w+))", plain(evidence))}         # both of difference-in-difference


def join_split_words(page_blocks):
    """A word hyphenated at the end of a text block whose rest starts a later block: a column or page
    break, often with a page number or footnotes in between (high- … way). Join it when the joined
    word is a word of the output; a wrong join only removes a word elsewhere, so it cannot hide text."""
    flat = [(p, b) for p, bl in enumerate(page_blocks) for b in range(len(bl))]
    joins = []
    for n, (p, b) in enumerate(flat):
        lines = page_blocks[p][b]
        m = re.search(r"([A-Za-z]+)-$", lines[-1].rstrip()) if lines else None
        if not m:
            continue
        for k, (p2, b2) in enumerate(flat[n + 1:]):
            if p2 > p + 1:
                break
            first = page_blocks[p2][b2][0].lstrip() if page_blocks[p2][b2] else ""
            y = re.match(r"[a-z]+", first)
            whole = re.match(r"[a-z]+", plain(first))          # differences, also where its ff is one glyph
            if whole and k == 0 and (f"{m.group(1)}-{whole.group(0)}".lower() in compounds          # difference-in-|difference goes on right there, and is no word cut in two
                                     or f" {m.group(1).lower()}- {whole.group(0)} " in f" {md_flat} "):          # in- and out-degrees
                break
            if y and should_join(plain(m.group(1)), y.group(0)):
                if k > 0:  # the next block itself is handled by the line-end rule in norm()
                    lines[-1] = lines[-1].rstrip()[:m.start()] + m.group(1) + y.group(0)
                    page_blocks[p2][b2][0] = first[y.end():]
                    joins.append(f"p{p + 1}: {m.group(1)}- … {y.group(0)} (p{p2 + 1})")
                break
    return joins


RUNNING = running_heads(_doc)
MARGINS = Margins(_doc)
running_words = sum(len(re.findall(r"[a-z0-9]+", plain(t).lower())) for t in RUNNING.values())
def join_spans(spans):
    """A line's spans, with a space where the gap between two spans is a word space the PDF stores no
    character for (math italic next to text: "units i and" would otherwise read "iand")."""
    out, prev = "", None
    for s in spans:
        if prev is not None and out and not out[-1].isspace() and not s["text"][:1].isspace() \
                and s["bbox"][0] - prev["bbox"][2] > 0.15 * max(s["size"], prev["size"]):
            out += " "
        out += s["text"]; prev = s
    return out


def _in_margin(page, bbox, frac=0.14):
    w, h = page.rect.width, page.rect.height
    return bbox[3] < frac * h or bbox[1] > (1 - frac) * h or bbox[2] < frac * w or bbox[0] > (1 - frac) * w


def page_numbers(doc):
    """{(page, block, line)} of the printed page numbers that stand outside the margin strip below: a number alone on the first or the last line of its
    page that counts with the pages. LaTeX's article class prints it at 84% of an A4 page."""
    found = {}
    for pno, page in enumerate(doc):
        lines = [(l["bbox"][1], bi, li, "".join(s["text"] for s in l["spans"]).strip()) for bi, b in enumerate(text_dict(page)["blocks"]) for li, l in enumerate(b.get("lines", []))
                 if abs(l.get("dir", (1, 0))[1]) < 0.1]
        lines = sorted(x for x in lines if x[3])
        for y, bi, li, t in [x for x in lines if x[0] < lines[0][0] + 3 or x[0] > lines[-1][0] - 3] if len(lines) > 1 else []:          # also beside a running head
            if re.fullmatch(r"[-–—]?\s*\d{1,4}\s*[-–—]?|(?:[Pp]age\s+)?\d{1,4}\s*(?:/|of)\s*\d{1,4}|[A-Z][-.]?\d{1,3}", t):          # 7, – 7 –, 7/40, page 7 of 40, S7 of a supplement
                found[(pno, bi, li)] = (t[:1] if t[:1].isupper() and t[1:2] != "a" else "", int(re.search(r"\d+", t).group()) - pno)
    often = Counter(found.values())
    return {k for k, shift in found.items() if often[shift] >= 2 or len(doc) == 1 and shift == ("", 1)}


PAGE_NUMBERS = page_numbers(_doc)
def _numbered_sides(doc):
    """{(page, right side)} where numbers alone in the margin go up along the text: line numbers. A single one is the number of a section."""
    out = set()
    for pno, page in enumerate(doc):
        w = page.rect.width
        alone = [(l["bbox"][1], l["bbox"][0] > 0.5 * w, int(t)) for b in text_dict(page)["blocks"] for l in b.get("lines", [])
                 if re.fullmatch(r"\d{1,3}", t := "".join(s["text"] for s in l["spans"]).strip()) and (l["bbox"][2] < 0.14 * w or l["bbox"][0] > 0.86 * w)]
        for side in (False, True):
            ns = [n for _, s, n in sorted(alone) if s == side]
            if len(ns) >= 5 and sum(a < b for a, b in zip(ns, ns[1:])) >= 0.8 * (len(ns) - 1):
                out.add((pno, side))
    return out


numbered_sides = _numbered_sides(_doc)
lone_numbers = {}          # 1-based page -> page and line numbers that are left out, for the report
page_blocks = []
margin_text = {}   # 1-based page -> text printed in page margins (for independent furniture verification)
for pno, page in enumerate(_doc):
    blks, mlines = [], []
    for bi, b in enumerate(text_dict(page)["blocks"]):
        if b["type"] != 0:
            continue
        lines_out = []
        for li, l in enumerate(b["lines"]):
            if (pno, bi, li) in RUNNING and man.get("route") != "pdf" or (pno, bi, li) in PAGE_NUMBERS:
                if (pno, bi, li) in PAGE_NUMBERS:
                    mlines.append("".join(s["text"] for s in l["spans"]))
                    lone_numbers.setdefault(pno + 1, []).append(mlines[-1].strip())
                continue
            txt = join_spans([s for k, s in enumerate(l["spans"]) if (bi, li, k) not in _marks.get(pno, ())])
            if _in_margin(page, l["bbox"], frac=0.14):
                mlines.append(txt)
                # A number alone in the margin beside the text (a line number), or above or below it when it counts with the pages. Any other one can be the
                # cell of a table at the top of the page, and has to be in paper.md like the rest
                if re.fullmatch(r"\s*\d{1,3}\s*", txt) and (MARGINS.is_head(txt, pno) or (pno, l["bbox"][0] > 0.5 * page.rect.width) in numbered_sides
                                                              and (l["bbox"][2] < 0.14 * page.rect.width or l["bbox"][0] > 0.86 * page.rect.width)):
                    lone_numbers.setdefault(pno + 1, []).append(txt.strip())
                    continue
            lines_out.append(txt)
        blks.append(lines_out)
    page_blocks.append(blks)
    margin_text[pno + 1] = " ".join(mlines)
split_joins = join_split_words(page_blocks)
_page_raw = {pno: "".join("\n".join(lines) + "\n" for lines in blocks) for pno, blocks in enumerate(page_blocks, 1)}


def _url_join(m):
    """A URL broken across lines, unless the next line is something else (the next footnote's URL)."""
    if re.match(r"https?:", m.group(2)) or m.group(1).endswith("."):
        return m.group(0)
    # the word the join creates must be one of the output's words (the rest of the URL may break again later)
    a = re.search(r"[a-z0-9]+$", plain(m.group(1)).lower())
    b = re.match(r"[a-z0-9]+", plain(m.group(2)).lower())
    return m.group(1) + m.group(2) if not (a and b) or (a.group(0) + b.group(0)) in vocab else m.group(0)


# PDF route: running headers/footers the layout model found, and table header rows printed again on a continuation
# page (given once in paper.md), are excluded only after independently verifying margin/repeat placement in the PDF
FURNITURE = {"repeated table header": "table header row repeated on a continuation page (listed in the report)"}
FURNITURE_DEFAULT = "page header/footer (layout model; listed in the report)"
furniture_seen = []
pages, excluded = [], Counter()
if running_words:
    excluded["running head/foot repeated in the page margin (listed in the report)"] = running_words
for pno, blocks in enumerate(page_blocks, 1):
    t = _page_raw[pno]
    m_norm = " ".join(re.findall(r"[a-z0-9]+", plain(margin_text[pno]).lower()))
    for fu in (x for x in man.get("furniture", []) if x["page"] == pno):
        clean_fu = re.sub(r"\[\^[^\]]*\]:?\s*", "", fu["text"])
        rx = r"\s*".join(re.escape(w) for w in re.findall(r"\S", clean_fu))
        # Independently verify furniture: headers/footers must sit in the page margin (or be a standalone page number);
        # repeated table headers must actually appear on another page of the PDF.
        fu_toks = re.findall(r"[a-z0-9]+", plain(clean_fu).lower())
        if fu["kind"] == "repeated table header":
            pat = r"(?<![A-Za-z0-9])" + rx + r"(?![A-Za-z0-9])" if rx else ""
            verified = bool(pat) and any(op != pno and re.search(pat, ot) for op, ot in _page_raw.items())
        else:
            # a line that no other page prints in this place is text until something else accounts for it
            _run = Counter(w for (p, _, _), x in RUNNING.items() if p + 1 == pno for w in re.findall(r"[a-z0-9]+", plain(x).lower()))
            verified = (not fu_toks or " ".join(fu_toks) in m_norm) and (MARGINS.is_head(clean_fu, pno - 1) or not Counter(w for w in fu_toks if not re.fullmatch(r"\d{1,3}", w)) - _run)
        # whole words only (a footer "7" is not the 7 in "37000"); footers are printed last, headers first
        hits = list(re.finditer(r"(?<![A-Za-z0-9])" + rx + r"(?![A-Za-z0-9])", t)) if (rx and verified) else []
        # A margin page number on its own PyMuPDF line was already stripped above while Docling may merge it
        # into the same page-header/footer text; retry the already margin-verified text without leading/trailing 1-3 digit page number.
        if not hits and verified and fu["kind"] != "repeated table header":
            trimmed = re.sub(r"^(?:\d{1,3}\s+)|(?:\s+\d{1,3})$", "", clean_fu.strip()).strip()
            if trimmed and trimmed != clean_fu.strip() and re.search(r"[A-Za-z]", trimmed):
                rx2 = r"\s*".join(re.escape(w) for w in re.findall(r"\S", trimmed))
                # on a line of its own: "3 of 14" is gone as a page number, and its "of" is no word of the text
                hits = list(re.finditer(r"(?m)^[ \t]*" + rx2 + r"[ \t]*$", t))
        hit = (hits[-1] if fu["kind"] == "page-footer" else hits[0]) if hits else None
        if hit:
            excluded[FURNITURE.get(fu["kind"], FURNITURE_DEFAULT)] += len(re.findall(r"[a-z0-9]+", hit.group(0).lower()))
            t = t[:hit.start()] + " " + t[hit.end():]
        # a repeated margin line is already gone from the page's text, as one of the running heads
        gone = Counter(w for (p, _, _), x in RUNNING.items() if p + 1 == pno for w in re.findall(r"[a-z0-9]+", plain(x).lower()))
        furniture_seen.append((pno, fu["kind"], fu["text"], bool(hit) or bool(fu_toks) and not Counter(w for w in fu_toks if not re.fullmatch(r"\d{1,3}", w)) - gone))
    # what the layout model did not name: a repeated line of the margin that still stands on a line of its own
    for x in (x for (p, _, _), x in RUNNING.items() if p + 1 == pno and man.get("route") == "pdf"):
        if m := re.search(r"(?m)^[ \t]*" + r"\s*".join(re.escape(w) for w in x.split()) + r"[ \t]*$", t):
            t = t[:m.start()] + " " + t[m.end():]
    # URLs and DOIs broken over several lines, including right after "https:" (each pass joins one more line)
    while (t2 := re.sub(r"(https?:(?://)?\S*|\b10\.\d{4,9}/\S*)\n(\S+)", _url_join, t)) != t:
        t = t2
    for m in UNKNOWN_WORD.finditer(t):
        excluded[UNKNOWN_RULE] += len(norm(m.group(0)))
    t = UNKNOWN_WORD.sub(" ", t)
    for name, rx in EXCLUDE if pno == 1 else EXCLUDE[1:]:        # a reference can quote a stamp
        for m in re.finditer(rx, t):
            excluded[name] += len(re.findall(r"[a-z0-9]+", m.group(0).lower()))
        t = re.sub(rx, " ", t)
    pages.append(t)
# Code listings: the class prints a number before each line, and sets the letters of a word apart ("m a t h . s q r t") to keep columns. A number counts as
# a line number only when it follows the one before it and the text after it is a line of a listing in paper.md; letters are joined only to a word of paper.md.
_code_lines, _fence = set(), False
for _l in md_lines:
    _fence ^= _l.lstrip().startswith("```")
    if _fence or _l.startswith("    "):
        _code_lines |= {"".join(norm(_l)), re.sub(r"\s", "", _l)}
_code_lines.discard("")


def line_numbers_out(t):
    lines, last, gone = t.split("\n"), 0, set()
    for k, l in enumerate(lines):
        m = re.fullmatch(r"\s*(\d{1,3})(?:\s+(\S.*))?\s*", l)
        if not m or int(m.group(1)) not in (1, last + 1):
            continue
        n, rest = int(m.group(1)), ([m.group(2)] if m.group(2) else []) + lines[k + 1:k + 7]
        # wide gaps cut a code line into pieces
        after = ["".join(rest[:e]) for e in range(1, len(rest) + 1)]
        if any({"".join(norm(a)), re.sub(r"\s", "", a)} & _code_lines for a in after) or n > 1 and rest and re.fullmatch(rf"\s*{n + 1}\s*", rest[0]):
            gone.add((k, m.group(1)))
            last = n
    for k, n in gone:
        lines[k] = lines[k].replace(n, "", 1)
    return "\n".join(lines), len(gone)


def spaced_letters_joined(toks):
    out, k = [], 0
    while k < len(toks):
        j = k
        while j < len(toks) and len(toks[j]) == 1 and toks[j].isalpha():
            j += 1
        end = next((e for e in range(j, k + 2, -1) if "".join(toks[k:e]) in vocab), None) if j - k >= 3 else None
        out.append("".join(toks[k:end]) if end else toks[k])
        k = end or k + 1
    return out


if _code_lines:
    for p, t in enumerate(pages):
        pages[p], _n = line_numbers_out(t)
        if _n:
            excluded["line numbers of code listings"] += _n
pdf = "\n".join(pages)
pw, pg = [], []
for p, t in enumerate(pages, 1):
    toks = spaced_letters_joined(norm(t, vocab)) if _code_lines else norm(t, vocab)
    pw += toks; pg += [p] * len(toks)
# The head and foot of a longtable are printed again on every page it runs over. paper.md gives the head once, in front
# of the first row: a later copy in front of any other row is one of the repeats.
_md_text = " " + " ".join(mw) + " "
for _t in man["tables"]:
    for _head, _in_first in _t.get("printed_again") or []:
        _head = norm(_head, vocab)
        _n = len(_head)
        _hits = [i for i in range(len(pw) - _n + 1) if pw[i:i + _n] == _head] if _head else []
        for _i in reversed(_hits[1:] if _in_first else _hits):
            if f" {' '.join(pw[_i:_i + _n + 3])} " not in _md_text:
                del pw[_i:_i + _n], pg[_i:_i + _n]
                excluded[f"head or foot of {_t['id']} printed again on another page"] += _n
N = 8
gram_pos = defaultdict(list)
for i in range(len(mw) - N + 1):
    gram_pos[tuple(mw[i:i + N])].append(i)
status = [None] * len(pw)
for i in range(len(pw) - N + 1):
    if tuple(pw[i:i + N]) in gram_pos:
        for k in range(i, i + N):
            status[k] = "exact"
if len(pw) <= 40 and not any(status):          # a paper of a few words has no eight in a row to start from: all of it, in this order
    _few = [w for k, w in enumerate(mw) if not (_l := md_lines[ml[k]].strip()).startswith(("# ", "> **", "**arXiv", "**Source", "**Authors", "**Author block", "**Also printed", "**Title", "**Figure (unnumbered)", "*Data", "*Image", "![", "---"))]
    _few_bare = [w for k, w in enumerate(mw) if not (md_lines[ml[k]].startswith("##") and w.isdigit())][-len(pw):]          # a heading's number, which the PDF can have in a line of its own
    if passages.whole(pw, _few) or passages.whole(pw, _few_bare):
        status = ["exact"] * len(pw)
# A passage the PDF prints twice matches twice against one copy in paper.md. Where the PDF has more copies of an
# 8-gram than paper.md, a copy keeps its exact status only if it also lines up with its neighbouring words in paper.md;
# the others go through the checks below like any other run (in place, break, objects), so a deleted copy is caught.
pdf_gram_pos = defaultdict(list)
for i in range(len(pw) - N + 1):
    pdf_gram_pos[tuple(pw[i:i + N])].append(i)
surplus = {g for g, ps in pdf_gram_pos.items() if g in gram_pos and len(ps) > len(gram_pos[g])}
md_join = " " + " ".join(mw) + " "
repeat_copies = []                       # (page, passage) copies of a repeated passage that did not line up
repeat_tok = set()                       # their tokens: only an in-place or break window can account for them
_starts = sorted(i for g in surplus for i in pdf_gram_pos[g])
_groups = []
for i in _starts:
    if _groups and i == _groups[-1][1] + 1:
        _groups[-1][1] = i
    else:
        _groups.append([i, i])
for a, b in _groups:
    ctx = " " + " ".join(pw[max(0, a - 4):b + N + 4]) + " "
    if ctx in md_join:
        continue
    for k in range(a, b + N):
        if not any(tuple(pw[s:s + N]) in gram_pos and tuple(pw[s:s + N]) not in surplus
                   for s in range(max(0, k - N + 1), min(k, len(pw) - N) + 1)):
            status[k] = None
            repeat_tok.add(k)
    repeat_copies.append((pg[a], " ".join(pw[a:b + N])))
exact_share = sum(s == "exact" for s in status) / len(pw)
# paper.md words an exact match used for PDF text elsewhere (8-grams printed once in paper.md): an in-place or break
# window for run [i, j) does not offer them, or a figure caption placed between two paragraphs vouches for words
# deleted next to it. Words matched by PDF text in or next to the run stay (math reordered within a derivation).
md_src = defaultdict(list)                  # paper.md token -> PDF starts of the 8-grams that matched it
for g, ps in gram_pos.items():
    if len(ps) == 1 and g in pdf_gram_pos:
        for k in range(ps[0], ps[0] + N):
            md_src[k] += pdf_gram_pos[g]


def free_bag(a, b, i, j):
    return Counter(mw[k] for k in range(max(0, a), min(b, len(mw)))
                   if not md_src.get(k) or any(p + N > i - N and p < j + N for p in md_src[k]))

# Footnotes stand at the foot of the page in the PDF and at the end of paper.md. A note shorter than an 8-gram (an address) cannot match exactly there,
# and some classes print its number as plain text ("7. example.org/x"). The PDF's words are that note when all of the note's words follow each other, once for
# each copy in paper.md; the number before them is its number when it is the one paper.md gives it, or is off by the same count as at least two others.
_notes = [(m.group(1), t) for l in md_lines if (m := re.match(r"\[\^([^\]]+)\]:", l)) for t in [norm(strip_md(l))] if t]
_notes += [("", t) for m in re.finditer(r"\[footnote: ([^\[\]]*)\]", evidence) for t in [norm(strip_md(m.group(1)))] if t]      # in captions and abstracts
# a short heading that a float separates from its text, in the PDF or in paper.md, is found the same way: all of its words, in one place, once
_notes += [("", t) for l in md_lines if (m := re.match(r"#{2,6} (.+)", l)) for t in [norm(strip_md(m.group(1)))] if 0 < len(t) < N]
_pw_at = defaultdict(list)
for i, w in enumerate(pw):
    _pw_at[w].append(i)
_note_at = []           # (paper.md number, the printed words before the note, place in the PDF, words that only this rule can account for)
_note_taken = set()
# a short heading, or a short note without a number, is only looked for where the PDF has it on a line of its own: the heading "Encoder" is no evidence for the
# word "encoder" in a sentence
_own_line = defaultdict(list)
for _t in pages:
    _ls = [norm(l) for l in _t.split("\n") if norm(l)]
    for _k, _l in enumerate(_ls):
        if len(_l) <= N + 2:
            _own_line[" ".join(_l)].append((_ls[_k - 1][-2:] if _k else [], _ls[_k + 1][:2] if _k + 1 < len(_ls) else []))


def _stands_alone(t, i):
    n = len(t)
    for said in (t, pw[i - 1:i + n] if i else t, pw[i - 2:i + n] if i > 1 else t):          # also with its number: 3.1 Encoder
        for before, after in _own_line.get(" ".join(said), ()):
            if not before or pw[max(0, i + n - len(said) - len(before)):i + n - len(said)] == before or not after or pw[i + n:i + n + len(after)] == after:
                return True
    return False


for _num, _t in _notes:
    _hits = [i for i in _pw_at[_t[0]] if pw[i:i + min(len(_t), N)] == _t[:N] and i not in _note_taken and (len(_t) >= N or _num and (i and pw[i - 1].isdigit() and len(pw[i - 1]) < 4 or _t[0] in ("http", "https", "www") and len(_t) >= 4) or _stands_alone(_t, i))]
    _short = len(_t) < N
    # of several places take the one that starts with the note's own number, then one that nothing else accounts for
    _hits.sort(key=lambda i: (not (i and pw[i - 1] == _num), not (_short and any(s is None for s in status[i:i + len(_t)]))))
    if _hits and (_num or any(s is None for s in status[_hits[0]:_hits[0] + len(_t)])):
        _note_taken.add(_hits[0])
        _note_at.append((_num, pw[_hits[0] - 1] if _hits[0] else "", _hits[0], len(_t) if _short else 0))
_shift = Counter(int(b) - int(n) for n, b, _, _ in _note_at if n.isdigit() and b.isdigit() and len(b) < 4)
for _num, _before, i, _n in _note_at:
    for k in range(i, i + _n):
        status[k] = status[k] or "break"
    if i and status[i - 1] is None and _num.isdigit() and _before.isdigit() and len(_before) < 4 and (
            _before == _num or _shift[int(_before) - int(_num)] >= 3):
        status[i - 1] = "break"

# a note's mark right after a digit reads as part of the number: "Model-2" with note 8 extracts as "28"
_marked = {(w[-1], norm(m.group(2))[-1] + m.group(3)) for l in md_lines
           for m in re.finditer(r"(\S*[^\W\d]\S*?)\W(\w*\d)\[\^(\d{1,3})\]", l) if norm(m.group(2)) and (w := norm(strip_md(m.group(1))))}
for i in range(1, len(pw)):
    if status[i] is None and (pw[i - 1], pw[i]) in _marked:
        status[i] = "break"

runs, i = [], 0
while i < len(pw):
    if status[i]:
        i += 1; continue
    j = i
    while j < len(pw) and not status[j]:
        j += 1
    runs.append((i, j)); i = j


# A stacked x_s^p prints in TeX source order: "xp s" (p written first) or "xs p". paper.md uses one
# order, so a window that contains one rendering also accepts the other.
stacked = []
for m in STACKED.finditer(plain(md)):
    b, sub, sup = stack_parts(m)
    stacked.append((Counter(norm(f"{b}{sup} {sub}")), Counter(norm(f"{b}{sub}{sup}"))))


MATHCH = re.compile("[_^{}/=≈∝∼∈ℝℕℤΣ∑∏∫√×·∀∃≤≥≠→←↦∞∂∇⊤⊥\u0302\u0303\u0304\u0305\u0307\u20d7\u0370-\u03ff\U0001d400-\U0001d7ff]")


_line_tok0 = {}
for _k, _l in enumerate(ml):
    _line_tok0.setdefault(_l, _k)


@functools.lru_cache(maxsize=None)
def _word_tokens(li):
    """The paper.md token index at which each whitespace word of evidence line li starts (and one past the last)."""
    return [_line_tok0.get(li, 0) + n for n in inplace.words_before([w + " " for w in md_lines[li].split()], lambda t: norm(strip_md(t)))]


@functools.lru_cache(maxsize=None)
def _line_math(li):
    """The inline math spans of a paper.md line, (text, first token, end token) of each: runs of words that hold a math character, with the one- and two-letter words between them."""
    words, at, out = md_lines[li].split(), _word_tokens(li), []
    group, has, w0 = [], False, 0
    for w, ch in enumerate(words + [None]):
        if ch is not None and ((is_math := bool(MATHCH.search(unicodedata.normalize("NFD", ch)))) or len(ch.strip(".,;:()")) <= 2):
            w0 = w if not group else w0
            group.append(ch); has = has or is_math
            continue
        if has:
            out.append((" ".join(group), at[w0], at[w]))
        group, has = [], False
    return out


def _lines_at(a, b):
    """The paper.md lines holding tokens [a, b)."""
    return range(ml[max(0, min(a, len(mw)) - 1)], ml[min(b, len(mw) - 1)] + 1) if mw else ()


def math_groups(a, b):
    """The inline math spans in the paper.md lines holding tokens [a, b)."""
    return [x for li in _lines_at(a, b) for x in _line_math(li)]


def math_variants(a, b):
    """Other tokenizations of the inline math at paper.md tokens [a, b): the PDF may print a script joined
    (rdmodel), split (w q i) or with no spaces (qiki). Only math spans that reach into [a, b) are added (a span
    of glyphs norm() drops, such as √, counts when it touches it), and without their words outside [a, b): the
    PDF text there matched them, so a word deleted inside cannot be found again in a twin next to it (1/2 Δt
    diffusion, 1/2 Δt settling)."""
    bag = Counter()
    for g, s, e in math_groups(a, b):
        if s <= b and e >= a:
            bag += _both_of(g) - Counter(mw[k] for k in range(s, e) if not a <= k < b)
    return bag


_both_of = functools.lru_cache(maxsize=None)(lambda g: both(g))
SUB_SUP_SWAP = re.compile(r"(_(?:\{[^{}]*\}|[^\W_]))(\^(?:\{[^{}]*\}|[^\W_]))")


@functools.lru_cache(maxsize=None)
def _line_glued(li):
    """The part of math_glued() that comes from one line."""
    # an operator glyph also prints glued to what follows it: √(2 n_s E/m) → "p2 nsE m"
    # stacked limits print superscript before subscript: LSE_{k=0}^{K_d-1} → "lsekd 1 k 0"
    res = []
    for g, _, _ in _line_math(li):
        sw = SUB_SUP_SWAP.sub(r"\2\1", g)
        res.append(["".join(norm(strip_md(g))), "".join(norm(strip_md(sw))),
                    "".join(norm(re.sub(r"[_^{}]", "", cmex_uni(g))))]
                   + ["".join(norm(strip_md(g.replace(sym, gl)))) for sym, gls in CMEX_UNI.items() if sym in g for gl in gls.split()])
    return res


def math_glued(a, b):
    """The inline math spans in the paper.md lines holding tokens [a, b), each as one run of letters and digits.
    The PDF splits and glues scripts by their print position (B^x H_t → "B xHt", Q_{Aj} → "QA j"), so a PDF word
    found inside one of these runs is that math, printed with other breaks."""
    res = [x for li in _lines_at(a, b) for x in _line_glued(li)]
    # adjacent token pairs in the window (narrow inter-word space before italic math: "uses K" → "usesk"):
    # tagged as exact-join tuples ("join", a, b) so a substring inside a single word cannot falsely match
    lo, hi = max(0, a), min(len(mw), b)
    for k in range(lo, max(lo, hi - 1)):
        res.append([("join", mw[k], mw[k + 1])])
    return res


CAPTION_LINE = re.compile(r"\*\*(?:Figure|Table) [^*\n]*?\.\*\*")


win_at = {}                  # (i, j) -> the run's in-place window, as paper.md tokens
win_beside = {}              # (i, j) -> how many words of the PDF before and after the run that window holds as well
win_glued = {}               # (i, j) -> math_glued() of the run's in-place window
_taken = set()               # paper.md windows matched to a run whose bracketing 8-grams occur more than once


def bracketed(lefts, rights, cap):
    """The paper.md stretches from each left 8-gram's end to the next right 8-gram, shortest first."""
    pairs = ((l, rights[n]) for l in lefts if (n := bisect.bisect_left(rights, l)) < len(rights))
    return sorted((r - l, l, r) for l, r in pairs if r - l <= cap)


def local_window(i, j):
    """Output tokens between the 8-grams that bracket PDF run [i, j)."""
    if i < N or j + N > len(pw):
        return None
    lefts = [s + N for s in gram_pos.get(tuple(pw[i - N:i]), [])]
    rights = gram_pos.get(tuple(pw[j:j + N]), [])
    cap = 6 * (j - i) + 600
    found = bracketed(lefts, rights, cap)
    # in dense math the words next to a run are matched by 8-grams that reach past them, so the 8-gram just
    # before or after the run may not occur in paper.md: take the nearest one within 8 words instead
    before = after = 0          # so many words of the PDF beside the run stand in the window too
    if not found and i >= 2 * N and j + 2 * N <= len(pw):
        lefts, before = next(((ls, d) for d in range(N + 1) if (ls := [s + N for s in gram_pos.get(tuple(pw[i - N - d:i - d]), [])])), ([], 0))
        rights, after = next(((rs, d) for d in range(N + 1) if (rs := gram_pos.get(tuple(pw[j + d:j + d + N]), []))), ([], 0))
        found = bracketed(lefts, rights, cap)
    if not found:
        return None
    best = found[0]
    # the same 16 words can surround different passages, and the shortest stretch need not be this run's. Each stretch
    # answers for one run, or words deleted from one copy would be found in the other
    if len(found) > 1:
        need = Counter(pw[i:j])
        short = lambda w: sum((need - (free_bag(w[1], w[2], i, j) | math_variants(w[1], w[2]))).values())
        best = min((w for w in found if w not in _taken), key=short, default=best)
        _taken.add(best)
    # glued math is read from the window widened by one word: a glyph that norm() drops (√, ∫) leaves an empty
    # window (math_variants takes the spans that touch the window)
    win_at[(i, j)] = (best[1], best[2])
    win_beside[(i, j)] = (before, after)
    lo, hi = max(0, best[1] - 1), min(len(mw), best[2] + 1)
    win = free_bag(best[1], best[2], i, j) | math_variants(best[1], best[2])
    win_glued[(i, j)] = math_glued(lo, hi)
    # a heading the PDF prints after a float's caption sits before the float in paper.md (and the reverse): when a
    # bracketing 8-gram lies in a caption line, the words just outside that caption belong to the window too
    # (not when the run stands inside the caption: its words are there or nowhere)
    k = (j - i) + 20 if not (best[1] and best[2] < len(mw) and ml[best[1] - 1] == ml[best[2]]) else 0
    if k and best[1] > 0 and CAPTION_LINE.match(md_lines[ml[best[1] - 1]]):
        s = ml.index(ml[best[1] - 1])
        win |= free_bag(s - k, s, i, j)
    if k and best[2] < len(mw) and CAPTION_LINE.match(md_lines[ml[best[2]]]):
        e = len(ml) - ml[::-1].index(ml[best[2]])
        win |= free_bag(e, e + k, i, j)
    for sup_first, sub_first in stacked:
        if not (sup_first - win):
            win |= win + sub_first
    return win


def _figure_lists():
    """paper.md lines that list the words drawn in a figure: the page prints them wherever the figure stands, so they are no neighbours of the text."""
    out, on = set(), False
    for k, l in enumerate(md_lines):
        s = l.strip()
        # an empty line behind the points ends the list: the program writes none into it, and what follows is text
        if s.startswith("Text printed inside the figure, machine-extracted"):
            on, points = True, False
        elif on:
            points |= s.startswith("- ")
            on = not points if not s else s.startswith(("- ", "Panel "))
        if on:
            out.add(k)
    return out


FIGURE_LISTS = _figure_lists()


def _float_lines():
    """paper.md lines of figures and tables, from the caption to the last line the harness writes for them. A float stands between two sentences in one place
    in the PDF and in another in paper.md, so the text goes on behind it."""
    out, on, drawn = set(FIGURE_LISTS), None, set()
    for k, l in enumerate(md_lines):
        s = l.strip()
        drawn = drawn | set(norm(s)) if k in FIGURE_LISTS else drawn if on == "figure" else set()
        if CAPTION_LINE.match(s):
            on = "table" if s.startswith("**Table") else "figure"
        elif on == "figure" and s and drawn and set(norm(strip_md(s))) <= drawn:          # words typed in the figure, which paper.md also has as text
            pass
        elif on == "table" and s and not s.startswith(("|", "*Data", "*Merged", "Table note", "*Table note")) or on == "figure" and s and not (
                s.startswith(("*Image", "> **Extraction", "![")) or k in FIGURE_LISTS):
            on = None
        if on:
            out.add(k)
    return out


FLOAT_LINES = _float_lines()
_flow = [k for k in range(len(mw)) if ml[k] not in FLOAT_LINES]          # paper.md's words without its floats


def flow_bag(at, k, i, j):
    """The k words of the running text after the place `at` (before it when k is negative)."""
    n = bisect.bisect_left(_flow, at)
    return Counter(mw[x] for x in (_flow[n:n + k] if k > 0 else _flow[max(0, n + k):n]) if not md_src.get(x) or any(p + N > i - N and p < j + N for p in md_src[x]))


def split_window(i, j):
    """A run cut by a page, column or footnote break: its words continue the output right after the PDF
    text before it, and/or lead up to the output of the PDF text after it (footnotes sit at the end of
    paper.md). When those two contexts sit next to each other in paper.md, nothing was moved, so the run
    is missing text, not a break: None. Returns the bag of the two short stretches, or None."""
    lefts = [s + N for s in gram_pos.get(tuple(pw[i - N:i]), [])][:5] if i >= N else []
    rights = gram_pos.get(tuple(pw[j:j + N]), [])[:5] if j + N <= len(pw) else []
    lefts, rights = [l for l in lefts if ml[l - 1] not in FIGURE_LISTS], [r for r in rights if ml[r] not in FIGURE_LISTS]
    cap = 6 * (j - i) + 600
    if any(0 <= r - l <= cap for l in lefts for r in rights) or not (lefts or rights):
        return None
    k = (j - i) + 20
    halves_l = []
    for l in lefts:
        b = free_bag(l, l + k, i, j) | flow_bag(l, k, i, j) | math_variants(l, min(l + k, len(mw)))
        if l > 0 and CAPTION_LINE.match(md_lines[ml[l - 1]]):
            s = ml.index(ml[l - 1])
            b |= free_bag(s - k, s, i, j)
        halves_l.append(b)
    halves_l = halves_l or [Counter()]
    halves_r = []
    for r in rights:
        b = free_bag(r - k, r, i, j) | flow_bag(r, -k, i, j) | math_variants(max(0, r - k), r)
        if r < len(mw) and CAPTION_LINE.match(md_lines[ml[r]]):
            e = len(ml) - ml[::-1].index(ml[r])
            b |= free_bag(e, e + k, i, j)
        halves_r.append(b)
    halves_r = halves_r or [Counter()]
    need = Counter(pw[i:j])
    return min((a + b for a in halves_l for b in halves_r), key=lambda bag: sum((need - bag).values()))

def section(start, stops, nth=0):
    """The text of paper.md from the nth line that starts so to the next line that starts with a stop."""
    lines = md.split("\n")
    at = [k for k, l in enumerate(lines) if l.startswith(start)]
    if not at:
        return ""
    a = at[min(nth, len(at) - 1)]
    # a figure or table ends at the next "**Figure N.**" / "**Table N.**" the assembler writes, not at an agent's
    # "**Figure N: title**" line inside a transcription
    obj = lambda l, s: re.match(r"\*\*(Figure|Table) [^*\n]*?\.\*\*", l) if s in ("**Figure ", "**Table ") else True
    b = next((k for k in range(a + 1, len(lines)) if any(lines[k].startswith(s) and obj(lines[k], s) for s in stops)),
             len(lines))
    return "\n".join(lines[a:b])


# Big operators and wide accents come from the cmex font, whose glyphs extract as letters: the text and display
# sizes of ∑ are "P" and "X", of ∫ "R" and "Z", of √ "p" to "t"; \widehat prints "b"-"d", \widetilde "e"-"g".
# newtx's txex prints ∑ as "Õ"/"Í" and ∏ as "Ö" (plain() makes them O and I).
# Tall extensible \sqrt in cmex10 draws top hook "v", repeated vertical stem "u", and bottom "t"
CMEX_UNI = {"∑": "P X O I", "Σ": "P X O I", "∫": "R Z", "∏": "Q Y O", "Π": "Q Y O", "√": "p q r s t u u u u v", "∮": "H I",
            "⋃": "S", "⋂": "T", "⨁": "L M", "⨂": "N O", "⨀": "J K", "∐": "a"}
CMEX_TEX = {"sum": "P X O I", "int": "R Z", "iint": "R R Z Z", "iiint": "R R R Z Z Z", "prod": "Q Y O",
            "sqrt": "p q r s t u u u u v", "oint": "H I", "bigcup": "S", "bigcap": "T", "bigoplus": "L M",
            "bigotimes": "N O", "bigodot": "J K", "coprod": "a", "widehat": "b c d", "widetilde": "e f g"}


def cmex_uni(t, sep="", lead="", glue=False, size=0):
    t = unicodedata.normalize("NFD", t)
    for acc, glyph in (("\u0302", "bcd"[size]), ("\u0303", "efg"[size])):     # Ĉ_s → "bCs", ỹ_t → "eyt"; wider: "c", "d"
        t = re.sub(r"(\w)" + acc + r"((?:_|\^)(?:\{[^{}]*\}|\w))?",
                   lambda m: lead + glyph + sep + m.group(1) + re.sub(r"[_^{}]", "", m.group(2) or ""), t)
    # an upper limit prints glued to the operator glyph: Σ_{t'=0}^t → "It t'=0" (txex), "Pt" (cmex)
    # (or before it: Σ_{s=1}^S → "SX s=1"), and a radical bottom glyph glues to the first token inside it (√(N...) → "tN")
    if glue:
        t = re.sub(r"([∑Σ∫∏Π])(_(?:\{[^{}]*\}|\w))?\^(\{[^{}]*\}|\w)", lambda m: " " + " ".join(
            g + m.group(3).strip("{}") + " " + m.group(3).strip("{}") + g for g in CMEX_UNI[m.group(1)].split())
            + " " + (m.group(2) or "")[1:].strip("{}") + " ", t)
        t = re.sub(r"√\s*\(?\s*(\w+)", lambda m: " " + " ".join(
            g + m.group(1) for g in ("p", "q", "r", "s", "t")) + " u u u u v " + m.group(1) + " ", t)
    return "".join(f" {CMEX_UNI[c]} " if c in CMEX_UNI else c for c in t)


GREEK_SYMBOL = str.maketrans("αβγδεζηθικλμνξπρστυφχψωϕϵ", "abgdezhqiklmnxprstufcywfe")   # Symbol-font encoding: τ prints "t"


def both(t):
    """Scripts may extract joined (rv) or split (r v), and math prints no spaces (λ_u u_v → λuuv)."""
    flat = re.sub(r"[ \t·]+", "", strip_md(t))
    return (Counter(norm(strip_md(t))) | Counter(norm(t)) | Counter(norm(flat))
            | Counter(norm(re.sub(r"[_^{}]", "", t)))                # QK^T → QKT, as the PDF prints it
            | Counter(norm(strip_md(cmex_uni(t)))) | Counter(norm(re.sub(r"[_^{}\s]", "", cmex_uni(t))))
            | Counter(norm(strip_md(cmex_uni(t, " "))))
            | Counter(norm(strip_md(cmex_uni(t, "", " "))))      # the accent starts a new word: P_sĈ_s → "Ps bCs"
            | Counter(norm(strip_md(cmex_uni(t, " ", " ", size=1)))) | Counter(norm(strip_md(cmex_uni(t, " ", " ", size=2))))
            | Counter(norm(strip_md(cmex_uni(t, glue=True))))
            # a prime prints above the subscript and splits the base from it: a_i′y_1 → "a iy1"
            | Counter(norm(re.sub(r"[_^{}]", "", re.sub(r"(\w)_(\{[^{}]*\}|\w)[′']", r"\1 \2", t))))
            # no spaces except where a stacked script splits off its subscript: A ≈ 17 n_{pier} d_{post}^2 → "17npierd2 post"
            # ... or a tall superscript splits off from its base too: B_nH_n^{Q_n} → "BnH Qn n"; read with TeX's
            # one-character scripts too (s_L^ss_E is s_L^s s_E → "ss LsE")
            | functools.reduce(operator.or_, (Counter(norm(re.sub(r"[ \t·]+", "", strip_md(x, stack_sep="\x01", stack_lead=lead)).replace("\x01", " ")))
                   for x in (t, re.sub(r"([_^])([^\W_])", r"\1{\2}", t)) for lead in ("", "\x01")))
            # the cmex \Big brackets extract as letters, the closing one glued to its exponent: [x]^{1/2} → "h x i1 2"
            | Counter(norm(strip_md(t.replace("[", " h ").replace("]", " i"))))
            # a coefficient sets apart from the letters it multiplies: (6 N B) → "6 NB"
            | Counter(norm(re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)(?=[A-Za-z])", r"\1 ", flat)))
            # an operator name sets apart from its argument: logC̄ → "log C"
            | Counter(norm(strip_md(opsplit := re.sub(r"(?<![A-Za-z])(log|exp|ln|lim|max|min|sup|inf|det|sin|cos|tan)(?=[^\W\d_])", r"\1 ", t))))
            | Counter(norm(re.sub(r"[_^{}]", "", opsplit)))         # logA_KK_j → "log AKKj"
            # an accented letter sets apart from the letter before it: (C̄Ī) → "C I", and its script from it: C̄^2 → "C 2"
            | Counter(norm(strip_md(accsplit := re.sub(r"(?<=[\w\u0300-\u036f])(?=\w[\u0300-\u036f])", " ",
                                                         unicodedata.normalize("NFD", t)))))
            | Counter(norm(re.sub(r"[_^{}]", " ", accsplit)))
            # a subscript digit inside a formula prints lower and splits it: n_{H₂O} → "nH O"
            | Counter(norm(strip_md(re.sub("[\u2080-\u2089]+", " ", t))))
            | Counter(norm(strip_md(t.translate(GREEK_SYMBOL)))) | Counter(norm(re.sub(r"[ \t·]+", "", strip_md(t.translate(GREEK_SYMBOL))))))


def tex_tokens(tex):
    tex = re.sub(r"\\multi(?:column|row)\{[^}]*\}\{[^}]*\}", " ", tex)  # span and alignment arguments
    # \sqrt{N...} can glue the radical bottom glyph "t" onto the first identifier ("tN")
    cm = re.sub(r"\\sqrt\s*\{\s*([A-Za-z]+)", lambda m: f" p q r s t u u u u v t{m.group(1)} {m.group(1)} ", tex)
    cm = re.sub(r"\\(" + "|".join(sorted(CMEX_TEX, key=len, reverse=True)) + r")(?![A-Za-z])",
                lambda m: " " + CMEX_TEX[m.group(1)] + " ", cm)
    tex = re.sub(r"\\sum\b", " P ", tex)
    cm = re.sub(r"\\(?:left|[bB]igg?l?)\s*\[", " h ", re.sub(r"\\(?:right|[bB]igg?r?)\s*\]", " i", cm))   # \Big brackets: "h", "i"

    def common(x):
        x = re.sub(r"\\ell\b", "l", x)                       # ℓ, which NFKC maps to l
        x = re.sub(r"\\(log|exp|ln|lim|max|min|sup|inf|det|sin|cos|tan)\b", r" \1 ", x)   # operator names print as words
        x = re.sub(r"\{\s*\\(?:rm|it|bf|sf|tt|cal)\b\s*", "{", x)   # z_{\rm max} prints "zmax", not "z max"
        x = re.sub(r"\\(?:[a-zA-Z]+|[,;:!])", " ", x)
        return x.replace("{", "").replace("}", "")
    # scripts kept, so a stacked script prints superscript first: D_eH_{\rm low}^{t_D} → "DeHtD low"
    st = re.sub(r"\\(?:[a-zA-Z]+|[,;:!])", " ", re.sub(r"\{\s*\\(?:rm|it|bf|sf|tt|cal|mathrm)\b\s*", "{", tex))
    while (st2 := re.sub(r"\{\{([^{}]*)\}\}", r"{\1}", st)) != st:
        st = st2
    tex, cm = common(tex), common(cm)
    joined = re.sub(r"(\w)[_^](\w+)", r"\1\2", tex)
    return (Counter(norm(joined)) | Counter(norm(strip_md(st))) | Counter(norm(tex)) | Counter(norm(re.sub(r"\s+", "", joined)))
            | Counter(norm(cm)) | Counter(norm(re.sub(r"\s+", "", re.sub(r"(\w)[_^](\w+)", r"\1\2", cm)))))


objects = defaultdict(list)   # page -> [(kind, name, source bag, output bag)]
# A display's output may split or join words differently from the print (\arg\max renders "arg max", the PDF prints
# "argmax"); a word the display prints is accounted for when it occurs in the display's output with spaces removed.
eq_joined = {}                # id(output bag) -> the display's output as one run of normalized tokens


def eq_output(text):
    bag = both(text)
    sw = SUB_SUP_SWAP.sub(r"\2\1", text)
    eq_joined[id(bag)] = "".join(norm(strip_md(text))) + " " + "".join(norm(strip_md(sw)))
    return bag
def float_page(obj, bag):
    """Labelled floats have an .aux page; otherwise use the PDF page that shares the most words with the object."""
    if obj.get("page"):
        return int(obj["page"])
    return max(range(1, len(pages) + 1), key=lambda k: sum((Counter(norm(pages[k - 1])) & bag).values()))


def split_alnum(t):
    """Letters and digits written as one word (v0, a2) split apart: a figure's own file, its transcription and the
    paper's text layer can each glue or split a letter and its raised or lowered digit differently."""
    return re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", t)


_titles_seen = Counter()
for f in man["figures"]:
    src = Counter()
    drawn = [f"{f['id']}.pdf"] if f.get("id") and not f.get("sources") else []
    for s in (f.get("sources") or ([f["source_file"]] if f.get("source_file") else [])) + drawn:
        cj = P / "work/charts" / f"{chart_stem(s)}.json"
        if cj.exists():
            ct = " ".join(b["text"] + " " + b.get("text_marked", "") for b in json.loads(cj.read_text())["text_blocks"])
            src += Counter(norm(ct)) | Counter(norm(ct, vocab=True)) | Counter(norm(split_alnum(ct)))
    if f.get("pgfplots"):
        pj = json.dumps(f["pgfplots"], ensure_ascii=False)
        src += tex_tokens(pj) | Counter(norm(pj))
        # pgfplots prints tick labels with a thousands separator: 1000 -> "1,000"
        src += Counter(norm(" ".join(f"{int(n):,}" for n in re.findall(r"(?<![\d.])\d{4,}(?![\d.])", pj))))
    title = f"Figure {f['number']}" if f["number"] else "Figure (unnumbered)"
    src += tex_tokens(f"{title}: " + f["caption"]) + Counter(norm(f.get("source_text", "")))
    out = section(f"**{title}.**", ["## ", "**Figure ", "**Table "], _titles_seen[title])      # the parts (a), (b) of a figure carry its number too
    _titles_seen[title] += 1
    fj = O / "figures" / f"{f.get('id', 'fig' + str(f['number']))}.json"
    out += fj.read_text() if fj.exists() else ""
    # ... and a script printed apart from its base (10^5 drawn as "10" and a raised "5")
    out_bag = (Counter(norm(strip_md(out))) | Counter(norm(split_alnum(strip_md(out))))
               | Counter(norm(re.sub(r"[_^]", " ", out))))
    if out_bag["figure"]:          # revtex and others print the label as "FIG. 1"
        src["fig"] += 1; out_bag["fig"] += 1
    objects[float_page(f, src)].append(("figure", title, src, out_bag))
# paper.md words that an exact 8-gram of PDF text covers
md_cov = [False] * len(mw)
for _s in range(len(mw) - N + 1):
    if tuple(mw[_s:_s + N]) in pdf_gram_pos:
        for _k in range(_s, _s + N):
            md_cov[_k] = True


def left_over(tokens, on):
    """The words among these tokens of paper.md that do not account for a word of the given PDF pages already: of two copies (a caption that says "Short Run" and
    a header cell that does) that match one place of the PDF, one is left over."""
    taken, out = set(), Counter()
    for k in tokens:
        places = {p + k - s for s in range(max(0, k - N + 1), k + 1) for p in pdf_gram_pos.get(tuple(mw[s:s + N]), ())} if md_cov[k] else ()
        if free := {x for x in places if pg[x] in on} - taken:
            taken.add(min(free))
        elif not md_cov[k] or places and any(pg[x] in on for x in places):
            out[mw[k]] += 1
    return out


def section_tokens(start, stops):
    """The paper.md tokens of the section that section() returns, as indices into mw."""
    a = next((k for k, l in enumerate(md_lines) if l.startswith(start)), None)
    if a is None:
        return range(0)
    b = next((k for k in range(a + 1, len(md_lines)) if any(md_lines[k].startswith(s) and
              (s not in ("**Figure ", "**Table ") or re.match(r"\*\*(Figure|Table) [^*\n]*?\.\*\*", md_lines[k]))
              for s in stops)), len(md_lines))
    return range(bisect.bisect_left(ml, a), bisect.bisect_left(ml, b))


for t in man["tables"]:
    title = (f"Table {t['number']}" + (f", part {t['part']}" if t.get("part") else "")) if t["number"] else "Table (unnumbered)"
    # paper.md's own table, not the CSV (a row deleted from paper.md is still in the CSV), and only its words that no
    # exact 8-gram covers, each credited once: the copy of a number in the next row cannot stand in for a deleted cell
    here = section_tokens(f"**{title}.**", ["## ", "**Figure ", "**Table ", "*Data:"])
    src = (tex_tokens(t.get("tabular", "")) + tex_tokens(f"{title}: " + t.get("caption", ""))
           + Counter(norm(t.get("source_text", ""))))
    on = [int(p) for p in t["pages"]] if t.get("pages") else [float_page(t, src)]            # PDF route: continued tables
    out = left_over(here, set(on))
    for tpg in on:
        objects[tpg].append(("table", title, src, out))
eq_blocks = re.findall(r"```text\n(.*?)```", md, re.S)
header = md[:md.find("\n## ")]
if man.get("route") == "pdf":
    front_bag = Counter(norm(man["title_block"].get("source_text", ""))) + Counter(norm(" ".join(man["title_block"].get("page_notes") or [])))
else:
    tex_src = (P / "raw/src" / man.get("main_tex", "main.tex")).read_text(errors="replace")
    front_bag = tex_tokens(tex_src[tex_src.find("\\title"):tex_src.find("\\maketitle")])
    front_bag |= Counter(norm(" ".join([man["title_block"].get("title") or "", *(man["title_block"].get("author") or [])])))    # the paper's own macros written out
    front_bag |= Counter(norm(man["title_block"].get("institute") or ""))       # with its accents put together
    front_bag += Counter(norm(" ".join(man["title_block"].get("page_notes") or [])))
    front_bag |= Counter(norm(man["title_block"].get("source_text", "")))      # taken from the PDF, where the LaTeX block has other words
    if man["title_block"].get("keywords"):      # the class prints the label ("Key words." or "Keywords:")
        front_bag += Counter(norm("key words keywords and phrases index terms"))
    if man["title_block"].get("correspondingauthor") or any(
            "corresponding" in t.lower() for t in (man["title_block"].get("thanks") or ())):
        front_bag += Counter(norm("corresponding author s"))
    from views import venue_lines as _venue_lines
    _vl = _venue_lines(PDF)
    if _vl:
        front_bag += Counter(norm(" ".join(_vl)))
_header_bag = Counter(norm(strip_md(header)))
if "**Keywords (as printed):**" in header:      # the harness's own label stands for the printed "Key words."
    _header_bag += Counter(["key", "words"])
# the title page need not be the first one: a line can stand before \maketitle
_title_joined = "".join(norm(man["title_block"].get("title") or ""))
_title_page = next((k for k, t in enumerate(pages[:3], 1) if len(_title_joined) > 5 and _title_joined in "".join(norm(t))), 1)
objects[_title_page].append(("front matter", "title block", front_bag, _header_bag))
# PDF route: the reference list is an object too (an OCR layer can store a list's labels as one column block)
ref_part = O / "parts/references.md"
if man.get("references_source"):
    # The list's words in paper.md are body text too, matched in place where they can be. Only the ones no exact
    # 8-gram covers are left for this object, and every credit uses them up: the surviving copy of a journal name
    # printed in two entries cannot stand in for the deleted one.
    _rl = ref_part.read_text().strip("\n").split("\n") if ref_part.exists() else []
    _r0 = next((k for k, l in enumerate(md_lines) if _rl and l == _rl[0]), None)
    _rlines = set(range(_r0, _r0 + len(_rl))) if _r0 is not None else set(range(len(md_lines)))
    ref_out = Counter(mw[k] for k in range(len(mw)) if ml[k] in _rlines and not md_cov[k])
    for rpg, rtext in man["references_source"].items():
        objects[int(rpg)].append(("references", "reference list", Counter(norm(rtext)), ref_out))
# TeX's symbol fonts extract some symbols as letters or digits: \mapsto is "7" and an arrow, two integral signs are "ZZ", a tall bracket is "h". No letter
# and no digit of CMEX is one, and in CMSY only the capitals are (the script letters).
operator_words = defaultdict(set)
operator_glyphs = defaultdict(Counter)      # page -> words made only of such glyphs
operator_letters = defaultdict(list)        # (page, word) -> the letters that such glyphs give it, one Counter for each time it is printed: "2h" is 2 and a tall brace


def _symbols_of(s):
    """For each character of a span, whether a symbol font draws it as something else: every one of CMEX, and all but the capitals (script letters) of CMSY."""
    fnt = re.sub(r"^[A-Z]{6}\+", "", s["font"])
    if re.match(r"(?i)CMEX|LMMathExtension|txex", fnt):
        return [True] * len(s["text"])
    return [not c.isupper() for c in s["text"]] if re.match(r"(?i)CMSY|CMBSY|LMMathSymbols|txsy", fnt) else [False] * len(s["text"])


for _pno, _page in enumerate(_doc, 1):
    for _b in _page.get_text("dict")["blocks"]:
        for _l in _b.get("lines", []):
            _drawn = [_symbols_of(_s) for _s in _l["spans"]]
            for _s, _by in zip(_l["spans"], _drawn):
                operator_glyphs[_pno].update(re.findall(r"[a-z0-9]+", "".join(c if by else " " for c, by in zip(_s["text"], _by)).lower()))
            if any(by and c.isalnum() for _s, _by in zip(_l["spans"], _drawn) for c, by in zip(_s["text"], _by)):
                _t, _from = "", []
                for _n, _s in enumerate(_l["spans"]):
                    _new = join_spans(_l["spans"][:_n + 1])
                    _from += [False] * (len(_new) - len(_t) - len(_s["text"])) + _drawn[_n]
                    _t = _new
                for _m in re.finditer(r"[A-Za-z0-9]+", _t):
                    _by = _from[_m.start():_m.end()]
                    if any(_by) and not all(_by):
                        operator_letters[_pno, _m.group().lower()].append(Counter(c for c, by in zip(_m.group().lower(), _by) if by))
operator_words.update({p: set(c) for p, c in operator_glyphs.items()})
# \underbrace/\overbrace draw their brace with cmex pieces, and the middle piece extracts as the letter "z"
brace_glyphs = Counter()   # page -> stray "z" tokens its displays print
BRACE = re.compile(r"\\(?:under|over)brace\b")
for e in man["equations"]:
    lab = man.get("labels", {}).get(e.get("label") or "", {}) or ({"page": e["page"]} if e.get("page") else {})
    # PDF route: the source of a display is the glyphs the PDF prints for it
    nums = [re.escape(n) for n in (e.get("numbers") or ([e["number"]] if e["number"] else []))]
    if not nums:  # unnumbered display: no tag to find, so use the page that shares the most words with it
        hm = re.search(r"(?m)^\*\*Unnumbered equation \(" + e["id"] + r"\)[^\n]*\n+```text\n(.*?)```", md, re.S)
        block = hm.group(1) if hm else ""
        bag = tex_tokens(e["latex"]) if e.get("latex") else both(e.get("glyphs", ""))
        if block and bag:
            objects[float_page({}, bag)].append(("equation", "unnumbered equation", bag, eq_output(block)))
            brace_glyphs[float_page({}, bag)] += len(BRACE.findall(e.get("latex") or ""))
        continue
    tag = "(?:" + "|".join(nums) + ")"
    # unlabeled equations have no .aux page: use the pages that print their "(N)" tag
    eq_pages = sorted({int(lab["page"])} if lab.get("page") else
                      {k for k, t in enumerate(pages, 1) if re.search(rf"(?m)^\({tag}\)$", t)})
    eq_out = eq_output("\n".join(b for b in eq_blocks if re.search(rf"\({tag}\)\s*$", b, re.M)))
    for pgno in eq_pages:
        tagged = " " + " ".join(f"({n})" for n in (e.get("numbers") or [e["number"]]))
        esrc = tex_tokens(e["latex"] + tagged) if e.get("latex") else both(e.get("glyphs", "") + tagged)
        objects[pgno].append(("equation", f"Eq. {e['number']}", esrc, eq_out))
    if eq_pages:
        brace_glyphs[eq_pages[0]] += len(BRACE.findall(e.get("latex") or ""))

# Body paragraphs: blocks of 2+ lines, mostly in the body font size, at least 30% of the page wide. A run found there
# with its neighbouring words is prose the PDF prints in a paragraph: a figure or table cannot account for it.
_sizes = Counter()
_dict_pages = [text_dict(page)["blocks"] for page in _doc]
for _bl in _dict_pages:
    for b in _bl:
        if b["type"] == 0:
            for l in b["lines"]:
                for s in l["spans"]:
                    _sizes[round(s["size"], 1)] += len(s["text"].strip())
BODY_SIZE = _sizes.most_common(1)[0][0] if _sizes else 0
prose_text = {}
for pno, _bl in enumerate(_dict_pages, 1):
    W_ = _doc[pno - 1].rect.width
    chunks = []
    for bi, b in enumerate(_bl):
        if b["type"] != 0 or len(b["lines"]) < 2 or b["bbox"][2] - b["bbox"][0] < 0.3 * W_:
            continue
        spans = [s for l in b["lines"] for s in l["spans"]]
        n_all = sum(len(s["text"].strip()) for s in spans)
        if n_all and sum(len(s["text"].strip()) for s in spans if abs(s["size"] - BODY_SIZE) <= 0.3) >= 0.8 * n_all:
            # without the marks dropped from the PDF text, so the paragraph reads like the run it is checked against
            chunks.append(" ".join(norm("\n".join(
                join_spans([s for k, s in enumerate(l["spans"]) if (bi, li, k) not in _marks.get(pno - 1, ())])
                for li, l in enumerate(b["lines"])), vocab)))
    prose_text[pno] = " " + " | ".join(chunks) + " "


def in_prose(i, j):
    """The run and the 3 words before or after it sit in one body paragraph (a run at a paragraph's start or end has
    context on one side only)."""
    t = prose_text.get(pg[i], "")
    return f" {' '.join(pw[max(0, i - 3):j])} " in t or f" {' '.join(pw[i:j + 3])} " in t

# captions are running text too: a figure's drawing or a table's cells do not account for a word or a number that is gone from the caption, only its caption in paper.md does
caption_at = {}             # page -> [(words of a printed caption, words of the same caption in paper.md that no exact match uses)]
_CAPTION_START = re.compile(r"\s*(fig(?:ure|\.)?|table)\s*([A-Z]?\.?\d+(?:\.\d+)*|[IVXL]+)\b", re.I)
_our_captions = {(m.group(1).lower(), m.group(2).lower()): k for k, l in reversed(list(enumerate(md_lines))) if (m := re.match(r"\*\*(Figure|Table) ([\w.]+?)\.\*\*", l))}
for pno, blocks in enumerate(page_blocks, 1):
    for _lines in blocks:
        _t = "\n".join(_lines)
        if (m := _CAPTION_START.match(_t)) and (_at := _our_captions.get(("table" if m.group(1)[0] in "tT" else "figure", m.group(2).lower()))) is not None and len(_ws := norm(_t, vocab)) >= 6:
            _k0 = bisect.bisect_left(ml, _at)
            _k1 = bisect.bisect_left(ml, _at + 1)
            caption_at.setdefault(pno, []).append((f" {' '.join(_ws)} ", left_over(range(_k0, _k1), {pno}) + Counter({"fig": 1})))


def in_caption(i, j):
    """What is left of the caption in paper.md, when the run and the words beside it stand in a printed caption."""
    return next((bag for t, bag in caption_at.get(pg[i], ()) if f" {' '.join(pw[max(0, i - 3):j])} " in t and i >= 3 or f" {' '.join(pw[i:j + 3])} " in t), None)


# lines that the harness writes itself, below figures, tables and equations
_BOILER_RE = re.compile(
    r"^(?:\*?(?:Images?|Data|Printed label|Crop of the printed display|Automatic rendering|Merged cells|Code|Source)(?:\s*\([^)]*\))?:|"
    r"\*?The transcription below was written during extraction|"
    r"(?:- )?This figure \"[^\"]+\" is available in \"\w+\"|format from: https?://arxiv\.org/ps/|"        # arXiv's notice, which is left out of the PDF's text too
    r"\*?Data points copied exactly from the figure's pgfplots source|(?:title: .* · )?x-axis: .* · y-axis: |title: .* · [xy]-axis: |"
    r"Text printed inside the figure, machine-extracted|"
    r"\*?\(verbatim from the paper\)|"
    r"\*?Table printed with the figure|"
    r"x-axis: |Panel \d+ \(`|\*Extracted by the PDF route|"
    r"\*\*(?:Eq\. \(|Unnumbered equation\b))"
)
OWN_LINES = {k for k, l in enumerate(md_lines) if _BOILER_RE.match(l.strip()) or l.strip().startswith(("![", "> **"))}
# displays that stand in paper.md as LaTeX (``` math): the names of accents and fonts are not printed
LATEX_WORDS = {"bar", "hat", "tilde", "vec", "dot", "ddot", "overline", "underline", "widehat", "widetilde", "mathbf", "mathrm", "mathcal", "mathbb", "mathfrak", "mathscr", "boldsymbol",
               "bf", "rm", "frac", "left", "right", "quad", "qquad", "cdot", "operatorname", "text", "textbf"}
LATEX_LINES, _on = set(), False
for _k, _l in enumerate(md_lines):
    if _l.strip().startswith("```"):
        _on = not _on and "math" in _l
    elif _on:
        LATEX_LINES.add(_k)


def with_marks(marks, printed):
    """{number as printed: the numbers of paper.md that it is with the mark of a note behind it}, for [(number, note)] of paper.md. 2010[^3] can print as 20103, or as 20101 where a mark of the
    title page shifts the count, but only with the mark of a note that exists."""
    notes = {int(n) for n in re.findall(r"(?m)^\[\^(\d{1,6})\]:", md)}
    highest, last = defaultdict(int), max(notes, default=0)
    for a, b in marks:
        highest[a] = max(highest[a], min(int(b) if len(b) < 7 else last, last))
    out = defaultdict(set)
    for w in printed:
        for cut in range(max(1, len(w) - len(str(last))), len(w)):
            if w[cut] != "0" and w[cut:].isdecimal() and int(w[cut:]) <= highest.get(w[:cut], 0):
                out[w].add(w[:cut])
    return out


noted_words = with_marks(re.findall(r"(\d+)\[\^(\d+)\]", md), {w for w in pw if w.isdecimal()})
# some fonts have no character for an accented letter, and the text layer leaves it out: Rodríguez extracts as "rodrguez"
shed = {}
for _w in {x for x in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", md.replace("ı\u0301", "\u00ed").replace("ı", "i"))) if not x.isascii()}:
    _bare, _whole = "".join(c for c in _w if c.isascii()).lower(), "".join(norm(_w))
    if len(_bare) >= 3 and _bare != _whole and _bare not in mw:
        shed[_bare] = _whole
shed_whole = {v: k for k, v in shed.items()}
figure_captions = {tuple(mw[k + 1:k + 5]) for k in range(len(mw) - 4) if mw[k] == "figure"}


NEGATIONS = {"no", "not", "nor", "never", "without", "neither", "none", "cannot"}


def cut_elsewhere(printed, on_page, here, elsewhere):
    """Whether these printed words are the ones that paper.md has here, cut in other places ("a2k" for "a 2k"). Order carries meaning, so no bag of letters and digits
    excuses anything: 28 is not 82 and 1.28 is not 12.8. Each printed word has to stand in paper.md with its characters in the printed order, on characters that no other word uses,
    and its digits have to be a whole run of digits in one word of paper.md. This is for pieces of formulas: no word that says "not", and no word of four letters or more unless
    paper.md has it in pieces ("l e t t"). elsewhere: words that something else accounts for, which need no place here."""
    chars = "".join(here)
    starts = [0, *itertools.accumulate(map(len, here))]
    word_at = [n for n, w in enumerate(here) for _ in w]
    free = [True] * len(chars)

    def fits(w, at):
        end = at + len(w)
        if not all(free[at:end]):
            return False
        n, m = word_at[at], word_at[end - 1]
        if n == m and at == starts[n] and end == starts[n + 1]:
            return True
        if n == m and at == starts[n] and w.isalpha() and re.fullmatch(re.escape(w) + r"\d{1,3}", here[n]):          # "expression" with the raised number 13 of a reference
            return True
        if w in NEGATIONS:
            return False
        for d in re.finditer(r"\d+", w):
            x, y = at + d.start(), at + d.end()
            k = word_at[x]
            if word_at[y - 1] != k or x > starts[k] and chars[x - 1].isdigit() or y < starts[k + 1] and chars[y].isdigit():
                return False
        if not w.isalpha():
            return True
        if n == m:          # within one word: of a formula, not of a word of the text ("is" in "this")
            return len(w) < 4 and (len(here[n]) <= 3 or not here[n].isalpha())
        return at == starts[n] and end == starts[m + 1] or len(w) < 4 and all(len(here[k]) <= 3 or not here[k].isalpha() for k in range(n, m + 1))

    has, order = Counter(here), []
    for w, p in zip(printed, on_page):          # the words that are cut elsewhere choose first, then those that paper.md has as words
        order.append((has[w] > 0, -len(w), w, p))
        has[w] -= 1
    seen, spare, drawn = Counter(), Counter(elsewhere), Counter()
    for whole, _, w, p in sorted(order, key=lambda x: x[:2]):
        forms = [w]
        if by := operator_letters[p, w][seen[p, w]:seen[p, w] + 1]:          # "2h" is 2 and a tall brace
            seen[p, w] += 1
            for back in (False, True):
                x = list(w)
                for c, count in by[0].items():
                    for _ in range(count):
                        if c in x:
                            del x[len(x) - 1 - x[::-1].index(c) if back else x.index(c)]
                forms.append("".join(x))
        for x in forms:
            places = [m.start() for m in re.finditer(f"(?={re.escape(x)})", chars) if fits(x, m.start())] if x else [-1]
            if places:          # as a word of its own when it can be, so that it leaves the pieces to others
                at = min(places, key=lambda k: k >= 0 and not (k in starts and k + len(x) in starts))
                if at >= 0:
                    free[at:at + len(x)] = [False] * len(x)
                break
        else:
            if spare[w] > 0:
                spare[w] -= 1
            elif operator_glyphs[p][w] > drawn[p, w]:          # drawn by a symbol font as a whole: X for a sum. As often as the page has it
                drawn[p, w] += 1
            else:
                return False
    for (p, w), n in drawn.items():
        operator_glyphs[p][w] -= n
    return True


# where the PDF's words match the text of paper.md itself, not its title block or its reference list
_first_section = next((k for k, l in enumerate(md_lines) if l.startswith("## ")), None)
_at_refs = next((k for k, l in enumerate(md_lines) if re.match(r"##\s+(?:(?:\d+|[IVX]+|[A-Z])\.?\s+)?(?:References|Bibliography|Literature cited|Works cited)\b", l, re.I)), len(md_lines))
if _first_section in (None, _at_refs):          # a letter without headings: its text starts with the abstract or the first long line
    _first_section = next((k for k, l in enumerate(md_lines) if k and (l.startswith("**Abstract**") or len(l.split()) >= 25 and not l.startswith((">", "**", "*", "|", "!", "#")))), _first_section)
_after_title = _first_section or 0
_after_refs = next((k for k in range(_at_refs + 1, len(md_lines)) if md_lines[k].startswith("## ")), len(md_lines))
in_body = [False] * len(pw)
for s in range(len(pw) - N + 1):
    if any(_after_title <= ml[t] and ml[t + N - 1] < len(md_lines) and not _at_refs <= ml[t] < _after_refs for t in gram_pos.get(tuple(pw[s:s + N]), ())):
        in_body[s:s + N] = [True] * N


# a table whose LaTeX words are not the printed ones (a macro in a cell) is still printed row by row: its caption and its rows in one go
_table_texts, _in_table = [], False
for _l in md_lines:
    if _l.startswith("**Table "):
        _table_texts.append(norm(strip_md(_l)))
        _in_table = True
    elif _in_table and _l.startswith("|"):
        _table_texts[-1] += [] if re.fullmatch(r"[|\s:-]+", _l) else norm(strip_md(re.sub(r"(?<!\\)\|", " ", _l)))
    elif _l.strip():
        _in_table = False
# a figure that is only typed words, right above its printed caption; paper.md has them right behind the caption
_page_text = " " + " ".join(w for t in pages for w in norm(t)) + " "
_typed_figures = {}
for _k, _l in enumerate(md_lines):
    if _m := re.match(r"\*\*Figure (\w+)\.\*\*", _l):
        _n = next((n for n in range(_k + 1, len(md_lines)) if md_lines[n].strip() and not md_lines[n].startswith(("![", "*Image", "> ", "Text printed inside", "- "))), None)
        _t = norm(strip_md(md_lines[_n])) if _n is not None and not md_lines[_n].startswith(("#", "*", "|", "`")) else []
        if 0 < len(_t) <= 8 and re.search(rf" {re.escape(' '.join(_t))} fig(?:ure)? {re.escape(_m.group(1).lower())} ", _page_text):
            _typed_figures[_n] = _t
_circled = Counter(unicodedata.normalize("NFKC", c).lower() for l in md_lines for c in l if "\u24b6" <= c <= "\u24e9")
unaccounted = []
swapped = []                # (page, printed words, paper.md's words): the same words between the same neighbours, in another order
for i, j in runs:
    need = Counter(pw[i:j])
    win = local_window(i, j)
    a, b = win_at.get((i, j), (0, 0))
    # one, two or three words of the text, and paper.md has as many others in this very place: they were changed, and no figure or list on the page accounts for them
    changed_here = b - a == j - i <= 3 and win_beside[(i, j)] == (0, 0) and i > 0 and j < len(pw) and in_body[i - 1] and in_body[j]
    if b - a == j - i and win_beside[(i, j)] == (0, 0) and pw[i:j] != mw[a:b] and Counter(mw[a:b]) == need and len(need) > 1 \
            and (a and b < len(ml) and ml[a - 1] == ml[b] and not md_lines[ml[a]].startswith("|") and (in_prose(i, j) or in_caption(i, j) is not None)
                 or ml[a] == ml[b - 1] and md_lines[ml[a]].startswith("#")) \
            and all(w.isdigit() or w.isalpha() and len(w) > 1 for w in need):          # letters alone are formulas, which print in many orders
        swapped.append((pg[i], " ".join(pw[max(0, i - 3):j + 3]), ml[a] + 1, " ".join(mw[max(0, a - 3):b + 3])))
    if win is not None and not (need - win):
        for k in range(i, j):
            status[k] = "reordered"
        continue
    brk = split_window(i, j)
    if brk is not None and not (need - brk):
        for k in range(i, j):
            status[k] = "break"
        continue
    left = Counter(need)
    credit = Counter()
    for k in range(i, j):
        if left[pw[k]] > 0 and any(f" {' '.join([*pw[max(0, k - 2):k], x])} " in mw_text or f" {' '.join([*pw[max(0, k - 1):k], x, *pw[k + 1:k + 2]])} " in mw_text
                                   for x in noted_words.get(pw[k], ())):          # 2010[^1] prints as 20101, between the same words
            left[pw[k]] -= 1
            credit["reordered"] += 1
    for w in [w for w in left if w in shed]:
        credit["reordered"] += left[w]
        left[w] = 0
    # paper.md writes "Figure 3" where the caption prints "Fig. 3", in a caption as large as the text too: the same number and the same words must follow
    for k in range(i, j):
        if pw[k] == "fig" and tuple(pw[k + 1:k + 5]) in figure_captions:
            left["fig"] -= 1
            credit["figure"] += 1
    prose_run = in_prose(i, j)
    caption_run = None if prose_run else in_caption(i, j)
    if caption_run is not None:
        take = left & caption_run
        credit["figure"] += sum(take.values())
        left -= take
        caption_run -= take
    # a copy of a repeated passage whose other copy matched: the reference list's bag would count the surviving copy's
    # words a second time (figures legitimately print a sentence or the title again, so they keep their credit)
    repeat_run = any(k in repeat_tok for k in range(i, j))
    for kind, name, src, out in [o for p in dict.fromkeys(pg[i:j]) for o in objects.get(p, [])]:          # a run can go over pages with a figure and nothing else
        if changed_here and kind != "equation" or ((prose_run or caption_run is not None) and kind in ("figure", "table", "equation")) or (repeat_run and kind == "references"):
            continue
        # a number that is gone from a sentence is not the [1] of the reference list on the same page, nor one of the title block
        if prose_run and kind in ("references", "front matter") and i and j < len(pw) and in_body[i - 1] and in_body[j]:
            continue
        joined = eq_joined.get(id(out), "")
        # a figure repeats labels across panels (shared axes, the same sentence in each panel) and a transcription
        # gives them once, so a figure word needs to be present, not present as often as printed
        have = (lambda w: src[w] if out[w] else 0) if kind == "figure" else \
            (lambda w: max(out[w], joined.count(w) if joined else 0))
        take = Counter({w: min(c, src[w], have(w)) for w, c in left.items() if min(c, src[w], have(w)) > 0})
        credit[kind] += sum(take.values())
        left -= take
        # an object prints each word as often as its source says, and no more: runs on its page share that budget,
        # so a deleted body passage cannot borrow words the figure or table prints
        for w, c in take.items():
            src[w] -= c
            if kind in ("references", "table"):
                out[w] -= c
    for p in dict.fromkeys((pg[i], pg[j - 1])):
        take = min(left["z"], brace_glyphs[p])
        if take > 0:
            credit["brace glyph"] += take; left["z"] -= take; brace_glyphs[p] -= take
    for p in dict.fromkeys((pg[i], pg[j - 1])):
        take = +((left - (win or brk or Counter())) & operator_glyphs[p])          # what paper.md has here needs no other account
        credit["operator glyph"] += sum(take.values())
        left -= take
        operator_glyphs[p] -= take
    left = +left
    # two words that the text layer glues ("payoffmatrix", after a ligature; "Hausdorffpairs"): paper.md has them one after the other in the same place
    a, b = win_at.get((i, j), (0, 0))
    for w in [w for w in left if len(w) >= 4 and w.isalpha()]:          # letters only: "2026a" is no two words
        pairs = sum(mw[k] + mw[k + 1] == w or mw[k] + mw[k + 1] + (mw[k + 2] if k + 2 < b else "") == w for k in range(a, max(a, b - 1)))
        if not pairs:          # no window: the two printed words before it say where it stands
            pairs = sum(any(w[:c] in vocab and w[c:] in vocab and f" {' '.join([*pw[k - 2:k], w[:c], w[c:]])} " in mw_text for c in range(2, len(w)) if len(w) - c > 1 or c > 2) for k in range(max(2, i), j) if pw[k] == w)
        take = min(left[w], pairs)
        credit["reordered"] += take
        left[w] -= take
    left = +left
    # Formulas in the text print without word breaks, and the PDF and paper.md cut them into words in other places (a^2 K: "a2k", "a 2k")
    if left:
        a, b = win_at.get((i, j), (0, 0))
        # without neighbours on both sides (at a page break, beside a float): the words right behind the ones before the run, or right before the ones after it
        k = j - i + 4
        stretches = [(a, b)] if (i, j) in win_at else [(l, min(l + k, len(mw))) for l in ([s + N for s in gram_pos.get(tuple(pw[i - N:i]), [])][:3] if i >= N else [])] \
            + [(max(0, r - k), r) for r in gram_pos.get(tuple(pw[j:j + N]), [])[:3]]
        # the window can reach over the words beside the run: they are asked for as well, or paper.md's copy of them would stand in for a word that is gone
        before, after = win_beside.get((i, j), (0, 0)) if b > a else (0, 0)
        for a, b in stretches:
            here = [mw[k] for k in range(a, b) if ml[k] not in OWN_LINES and (ml[k] not in LATEX_LINES or mw[k] not in LATEX_WORDS)          # "fig2.png" is no 2 of the paper
                    and (not md_src.get(k) or any(p + N > i - N and p < j + N for p in md_src[k]))]
            if cut_elsewhere(pw[i - before:j + after], pg[i - before:j + after], here, need - left):
                credit["reordered"] += sum(left.values())
                left = Counter()
                break
    for kind, bag in (("reordered", win), ("break", brk)):
        if bag is not None:
            take = left & bag
            credit[kind] += sum(take.values())
            left -= take
    # a math word glued or split differently from the window's inline math; each occurrence credits once, and the
    # run's words already credited use up their own occurrence first (ipvi credited leaves no "pv" inside it)
    def _glued_match(w, v):
        if isinstance(v, tuple):
            _, lhs, rhs = v
            if not lhs or not rhs:
                return False
            joined = lhs + rhs
            # Must span the boundary between lhs and rhs (not sit wholly inside lhs or wholly inside rhs)
            pos = joined.find(w)
            return pos != -1 and pos < len(lhs) < pos + len(w)
        return w in v

    def _glued_consume(w, v):
        if isinstance(v, tuple):
            return ("join", "", "")
        return v.replace(w, " ", 1)

    glued = [list(g) for g in win_glued.get((i, j), [])]
    for w, c in (need - left).items():
        for _ in range(c if len(w) >= 2 else 0):
            k = next((n for n, g in enumerate(glued) if any(_glued_match(w, v) for v in g)), None)
            if k is None:
                break
            glued[k] = [_glued_consume(w, v) for v in glued[k]]
    for w in list(left):
        while left[w] > 0 and len(w) >= 2 and not w.isdigit():
            k = next((n for n, g in enumerate(glued) if any(_glued_match(w, v) for v in g)), None)
            if k is None:
                break
            glued[k] = [_glued_consume(w, v) for v in glued[k]]
            credit["reordered"] += 1
            left[w] -= 1
    # PDF font kerning can split one CamelCase/compound word into two adjacent tokens (e.g. "ProofWidgets" -> "Proof Widgets")
    if win is not None and left:
        win_rem = Counter(win)
        k_idx = i
        while k_idx + 1 < j:
            a, b = pw[k_idx], pw[k_idx + 1]
            if left[a] > 0 and left[b] > 0 and len(a) >= 2 and len(b) >= 2 and not a.isdigit() and not b.isdigit():
                joined_ab = a + b
                if win_rem[joined_ab] > 0:
                    win_rem[joined_ab] -= 1
                    left[a] -= 1
                    left[b] -= 1
                    credit["reordered"] += 2
                    k_idx += 2
                    continue
            k_idx += 1
    left = +left
    # assign statuses token by token, in the order the credits were earned
    pool = [k for k, n in credit.items() for _ in range(n)]
    rest = Counter(left)
    for k in range(i, j):
        if rest[pw[k]] > 0:
            rest[pw[k]] -= 1; status[k] = None
        else:
            status[k] = pool.pop(0) if pool else "reordered"
    # a letter in a circle, "\u24e1", is two letters on top of each other in some text layers: "ro"
    if left and all(any(_circled[x] for x in {w.replace("o", "", 1), w[:1], w[1:]} if len(w) == 2 and "o" in w and x) for w in left):
        for w, n in left.items():
            _circled[next(x for x in (w.replace("o", "", 1), w[:1], w[1:]) if _circled[x])] -= n
        for k in range(i, j):
            status[k] = status[k] or "reordered"
        left = Counter()
    if left and j - i >= 3 and any("".join(pw[i:j]) in "".join(t) for t in _table_texts) and _page_text.count(f" {' '.join(pw[i:j])} ") <= sum(" ".join(t).count(" ".join(pw[i:j])) for t in _table_texts) \
            or left and any(+left == Counter(t) and pw[i:i + len(t)] == t and pw[i + len(t)] in ("fig", "figure") for t in _typed_figures.values() if i + len(t) < len(pw)):
        for k in range(i, j):
            status[k] = status[k] or "table"
        left = Counter()
    if left:
        diag = ("in-place window: " + ("found" if win is not None else "none (no bracketing 8-grams within reach)")
                + "; objects on page: " + (", ".join(n for _, n, _, _ in objects.get(pg[i], [])) or "none"))
        unaccounted.append((pg[i], " ".join(pw[i:j]), dict(left), " ".join(pw[max(0, i - 8):i]), " ".join(pw[j:j + 8]), diag))

tot = len(pw) + sum(excluded.values())
cnt = Counter(s or "unaccounted" for s in status)
labels_ = [("exact", "exact 8-gram match"), ("reordered", "same words, reordered in place"),
           ("break", "same words, split at a page, column or footnote break"),
           ("brace glyph", "\\underbrace/\\overbrace pieces, which extract as \"z\""),
           ("operator glyph", "symbols that TeX's fonts extract as letters (∫ as \"Z\", ↦ as \"7\")"),
           ("figure", "figure text → transcription / figure JSON"), ("table", "table text → Markdown table"),
           ("equation", "equation glyphs → equation block"), ("front matter", "title block → header"),
           ("unaccounted", "unaccounted")]
acc = (tot - cnt["unaccounted"]) / tot
report += ["## 1. Text accounting", "",
           f"- PDF words: {tot} (of which {sum(excluded.values())} excluded by rule); paper.md words used as evidence: {len(mw)} "
           "(overview, figure transcriptions, extraction explanations and extraction notes not counted)",
           f"- Footnote/affiliation marks dropped from the PDF text before matching: {n_marks} (raised digits/symbols in "
           "the text font, note numbers that start footnote lines, and raised note letters); paper.md's `[^N]` marks are dropped too",
           f"- Words hyphenated across a column, page or footnote break, joined: {len(split_joins)}"
           + (f" ({'; '.join(split_joins)})" if split_joins else ""),
           f"- Passages the PDF prints more often than paper.md holds them: {len(repeat_copies)} cop"
           f"{'y' if len(repeat_copies) == 1 else 'ies'} not lined up with their neighbouring words, checked like any other run",
           f"- Exact 8-gram coverage (strictest view): **{exact_share:.2%}**",
           f"- Accounted for: **{acc:.2%}**", "", "| Status | Words | Share |", "|---|---:|---:|"]
for key, lab in labels_:
    report.append(f"| {lab} | {cnt[key]} | {cnt[key] / tot:.2%} |")
for name, n in excluded.items():
    report.append(f"| excluded: {name} | {n} | {n / tot:.2%} |")
if man.get("route") == "pdf":
    _fb = P / "work/tex_fallback.json"
    if _fb.exists():
        _fbd = json.loads(_fb.read_text())
        why = f"automatic PDF-route fallback after {_fbd.get('stage', 'TeX build')} failed ({_fbd.get('error') or 'see ' + _fbd.get('log', 'the output of that stage')})"
    else:
        why = "no TeX source" if (P / "raw/no_tex_source").exists() else "PAPER_ROUTE=pdf"
    head = [f"Route: PDF text layer ({why}). {('Text layer: ' + man['ocr'] + '. ') if man.get('ocr') else ''}"
            f"Equation LaTeX engine: {man.get('equation_engine')}."]
    gr = man.get("glyph_repair") or {}
    if gr.get("stopped"):
        head.append(f"The fonts of this PDF could not be checked ({code(gr['stopped'])}): letters and symbols are given as its text layer has them, and some can be wrong.")
        failures.append("fonts not checked")
    if gr.get("unmapped"):
        head.append(f"Text layer: `work/text.pdf`, the PDF with characters added for {gr['unmapped']} glyphs its text layer "
                    f"maps to none ({gr['labelled_exact']} by exact outline match with a full copy of the font or its known outlines, "
                    f"{gr['labelled_agent']} from agent/glyphs.json, {gr['unknown']} unknown and shown as ⍰); every count "
                    f"below is against that text.")
        head += [f"- glyph label error: {p}" for p in gr.get("problems", [])]
        head += [f"- glyph label warning (shape suggestion disagrees; not a failure): {w}" for w in gr.get("warnings", [])]
        if gr.get("engine_read"):
            head.append(f"- checked equation proposals read {gr['engine_read']} of these glyphs (`work/glyphs/engine_labels.json`; "
                        f"{gr['engine_read_unknown']} still unknown); disagreements with their labels: {len(gr.get('engine_warnings', []))}")
        head += [f"- glyph label warning (checked proposal reads another character; not a failure): {w}"
                 for w in gr.get("engine_warnings", [])]
        if gr.get("ocr_shape_read"):
            head.append(f"- OCR and the shape match agree on {gr['ocr_shape_read']} of these glyphs (`ocr_shape` in "
                        f"`work/glyphs/unmapped.json`; {gr.get('ocr_shape_read_unknown', 0)} still unknown); disagreements "
                        f"with their labels: {len(gr.get('ocr_warnings', []))}")
        if gr.get("labelled_agent"):
            head.append(f"- agent labels that agree with a machine reading made without the agent (proposal, or OCR + shape): "
                        f"{gr.get('agent_checked', 0)} of {gr['labelled_agent']}")
        head += [f"- glyph label warning (OCR and the shape match read another character; not a failure): {w}"
                 for w in gr.get("ocr_warnings", [])]
        if gr.get("problems"):
            failures.append("glyph labels")
    report[2:2] = head + [""]
if furniture_seen:
    report += ["", f"Page headers/footers and repeated table headers excluded ({len(furniture_seen)}; text as printed, "
                   f"NOT FOUND = not excluded):", ""]
    report += [f"- p{p} ({k}): {code(t[:120])}" + ("" if ok else " NOT FOUND") for p, k, t, ok in furniture_seen]
if RUNNING:          # every one of them: the converter leaves these lines out as well, so a reader is the only one who can notice a line that belongs to the paper
    report += ["", f"Running heads/feet excluded ({len(RUNNING)} lines; margin text repeated on several pages):", ""]
    _where = {}
    for (p, _, _), t in sorted(RUNNING.items()):
        _where.setdefault(re.sub(r"\d+", "#", t), []).append((p + 1, t))
    for _same in _where.values():
        _pp = sorted({p for p, _ in _same})
        report.append(f"- p{', '.join(map(str, _pp[:12]))}{' …' if len(_pp) > 12 else ''}: {code(_same[0][1][:120])}" + (" (with other numbers)" if len({t for _, t in _same}) > 1 else ""))
if lone_numbers:
    _all = [(p, n) for p, ns in sorted(lone_numbers.items()) for n in ns]
    report += ["", f"Numbers alone in the page margin excluded ({len(_all)}; page numbers and line numbers): "
               + ", ".join(f"{n} (p{p})" for p, n in _all[:40]) + (" …" if len(_all) > 40 else "")]
report += ["", f"Unaccounted runs ({len(unaccounted)}):", ""]
for p, run, left, before, after, diag in unaccounted:
    report.append(f"- p{p}: …{before} **{code(run[:300])}** {after}… — missing: {left} ({diag})")
# headings, word by word, each has to be printed as it stands: they are short, often stand beside a figure or right behind the title block, and there is little around them to compare
raw_texts = ["\n".join("".join(s["text"] for s in l["spans"]) for b in text_dict(page)["blocks"] for l in b.get("lines", [])) for page in _doc]
raw_pages = [norm(t, vocab) for t in raw_texts]          # with every mark and number
raw_words, raw_page = [w for ws in raw_pages for w in ws], [p for p, ws in enumerate(raw_pages, 1) for w in ws]
_raw_text = f" {' '.join(raw_words)} "
_raw_flat, _pw_text = _raw_text.replace(" ", ""), f" {' '.join(pw)} "
_most_alike = functools.lru_cache(maxsize=None)(lambda t: inplace.most_alike(raw_words, Counter(t), len(t)))
for _n, _l in enumerate(md_lines, 1):
    if not re.match(r"#{2,6} ", _l) or re.search(r"[\^_{}]", _l) or _n - 1 >= _at_refs:
        continue
    _t = norm(strip_md(re.sub(r"\[\^[^\]]*\]", "", _l)))
    if len(_t) < 2 or f" {' '.join(_t)} " in _raw_text or f" {' '.join(_t)} " in _pw_text or "".join(_t) in _raw_flat:
        continue
    # the stretch of the PDF that is most like it: other words, one more or one less, or another order
    _w = len(_t)
    _score, _k = _most_alike(tuple(_t))
    if _score >= 0.5 * _w:
        swapped.append((raw_page[-_k], " ".join(raw_words[-_k:-_k + _w]), _n, " ".join(_t)))
swapped = list({(p, n): (p, x, n, y) for p, x, n, y in swapped}.values())
if swapped:
    report += ["", f"Words in another order, and headings with another number ({len(swapped)}):", ""] + [f"- p{p}, L{n}: the PDF prints {code(x)}, paper.md has {code(y)}" for p, x, n, y in swapped[:20]]
    failures.append("word order")
if unaccounted:
    failures.append("unaccounted text")

# ---------- 1b. symmetric body-prose precision (output -> PDF) ----------
# paper text behind a label the harness writes: checked for insertions, left out of the body-prose precision
_LABELLED_RE = re.compile(r"^(?:\*\*(?:Figure|Table)\b|\*?Table notes?(?:\s*\([^)]*\))?:|\[\^)")
_agent_md_lines = set()
if (P / "agent").is_dir():
    for _af in (P / "agent").rglob("*.md"):
        for _al in as_published(_af.read_text(errors="ignore")).splitlines():
            _as = LINK_TARGET.sub("", _al).strip()          # as in the evidence
            if _as:
                _agent_md_lines.add(_as)
_prose_line, _paper_line, _ref_line, _listed_line = [], [], [], []
_in_code = _in_refs = _past_hdr = _figure_text = False
for _li, _ln in enumerate(md_lines):
    _s = _ln.strip()
    _past_hdr |= _li >= _after_title > 0
    # the assembler's list of the words drawn in a figure: read from the figure's PDF, in no reading order
    _figure_text = _s.startswith("Text printed inside the figure, machine-extracted") or "no caption found).*" in _s \
        or _figure_text and (not _s or _s.startswith(("- ", "Panel ")))
    _heading = _s.startswith("## ")
    if _s.startswith("```"):
        _in_code = not _in_code
    elif _heading:
        _past_hdr = True
        _in_refs = bool(re.match(r"^##\s+(?:(?:\d+|[IVX]+)\s+)?(?:References|Bibliography|Literature cited|Works cited|Références|Literatur)\b", _s, re.I))
    _paper_line.append(
        _past_hdr and not _in_code and not _figure_text and bool(_s)
        and not _s.startswith(("```", "#", "|", ">", "![", "---"))
        and not _BOILER_RE.match(_s)
        and _s not in _agent_md_lines
    )
    _ref_line.append(_in_refs)
    _listed_line.append(_figure_text)
    _prose_line.append(_paper_line[-1] and not _in_refs and not _LABELLED_RE.match(_s))
_pw_vocab = set(pw)
_pw_alpha = [w for w in pw if w.isalpha()]
_pw_bigrams = {(_pw_alpha[i], _pw_alpha[i + 1]) for i in range(max(0, len(_pw_alpha) - 1))}
_prose_toks = [k for k in range(len(mw)) if _prose_line[ml[k]]]
_prose_exact = sum(1 for k in _prose_toks if md_cov[k])
_prose_prec = f"**{_prose_exact / len(_prose_toks):.2%}** ({_prose_exact}/{len(_prose_toks)} prose tokens)" if _prose_toks else "not measured, because paper.md has no line that counts as running text"
_link_uris = {l["uri"] for page in _doc for l in page.get_links() if l.get("uri")}
_pdf_alnum = " ".join(re.sub(r"[^a-z0-9]", "", plain(t).lower()) for t in [pdf, *sorted(_link_uris)])


_CITED = re.compile(r"([^\W\d_][\w'’.-]*(?: [\w'’.-]+){0,4}? (?:et al\.?|(?:and|&) [^\W\d_][\w'’ -]*?)),? [(\[]?(?:19|20)\d\d")


@functools.lru_cache(maxsize=None)
def _added_words(li):
    """Words of a paper.md line that are not in the PDF's running text there, for a reason the harness knows: its own
    labels, author names it repeats in a citation, and URLs the PDF prints or links to (one broken over lines splits
    into other words there, and a link's address is not printed at all)."""
    line = md_lines[li]
    out = {"figure", "table", "unnumbered"} if _LABELLED_RE.match(line.strip()) else set()
    out |= {"footnote"} if "[footnote:" in line or "[^" in line else set()
    if "(verbatim from the paper)" in line:
        out |= {"verbatim", "from", "the", "paper"}
    if _ref_line[li] and (m := re.match(r"\s*- \*\*\[(.+?)\]\*\*", line)):
        out |= set(norm(strip_md(m.group(1))))
    for m in _CITED.finditer(strip_md(line)):
        names = norm(m.group(1))
        while names and f" {' '.join(names)} " not in _pw_text:      # words before the names belong to the sentence
            names = names[1:]
        out |= set(names) if len(names) >= 3 else set()
    for u in re.findall(r"https?://\S+|\b10\.\d{4,9}/\S+", line):
        a = re.sub(r"[^a-z0-9]", "", plain(u).lower())
        if a and a in _pdf_alnum:
            out |= set(norm(strip_md(u)))
    return frozenset(out)


@functools.lru_cache(maxsize=None)
def _plain_words(li):
    """Words a line writes as words, not as parts of math (P^{SC}_s tokenises to "psc")."""
    line = unicodedata.normalize("NFKD", md_lines[li])
    line = "".join(c for c in line if not unicodedata.combining(c))
    return {w.lower() for w in re.findall(r"(?<![\w^_{}\\])[A-Za-z]+(?![\w^_{}])", line)}


# Every run of words with no exact 8-gram match is compared with the PDF text between the nearest exact matches on
# each side, wherever they are: text added at the end of a paragraph has none after it on its own line
_exact_at = [k for k in range(len(mw) - N + 1) if all(md_cov[k:k + N]) and tuple(mw[k:k + N]) in pdf_gram_pos]
_exact_flow = [k for k in _exact_at if ml[k] not in FLOAT_LINES]
inserted_runs, _unplaced_toks = [], 0


def run_together(w, k, j, l, r):
    """How many times w in paper.md's words [k, j) is there because the PDF, in its words [l, r), cuts the text in other places: "pairs" where it prints "Hausdorffpairs", or "problem" where
    it prints "prob lem". It has to be the whole printed word: the "not" of "another" is none."""
    whole = {t for t in pw[l:r] if len(t) > len(w) and w in t}
    found = 0
    for at in (x for x in range(k, j) if mw[x] == w):
        found += any("".join(mw[s:e]) in whole for s in range(max(0, at - 4), at + 1) for e in range(at + 1, min(len(mw), at + 5) + 1) if e - s > 1)
    if w.isalpha():          # "biomarkers" with the raised numbers of its references: biomarkers11
        found = max(found, sum(bool(re.fullmatch(re.escape(w) + r"\d{1,3}", t)) for t in pw[l:r]))
    return found + (0 if w in NEGATIONS else sum("".join(pw[s:e]) == w for s in range(l, r) if w.startswith(pw[s]) for e in range(s + 2, min(r, s + 5) + 1)))


@functools.lru_cache(maxsize=None)
def _unlike(windows, more):
    """Of the windows of the PDF, the first of those that have the same words, also `more` words to each side: a phrase that comes back M times has M windows for each of its M places."""
    out = {}
    for l, r in windows:
        out.setdefault((min(l, more), min(len(pw) - r, more), *pw[max(0, l - more):r + more]), (l, r))
    return list(out.values())


_k = 0
while _k < len(mw):
    if md_cov[_k] or not _paper_line[ml[_k]] or ml[_k] in _typed_figures:
        _k += 1
        continue
    _j = _k
    while _j < len(mw) and not md_cov[_j] and ml[_j] == ml[_k]:
        _j += 1
    _run = mw[_k:_j]
    _a = bisect.bisect_right(_exact_at, _k - N) - 1
    _b = bisect.bisect_left(_exact_at, _j)
    _lo, _hi = _exact_at[_a] if _a >= 0 else None, _exact_at[_b] if _b < len(_exact_at) else None
    ls = [x + N for x in pdf_gram_pos[tuple(mw[_lo:_lo + N])]] if _lo is not None else []
    rs = pdf_gram_pos[tuple(mw[_hi:_hi + N])] if _hi is not None else []
    _gap = (_hi if _hi is not None else _j) - (_lo + N if _lo is not None else _k)
    # anchors the PDF prints several times (tick labels, a caption shared by a series of figures) give one window per
    # copy, and the shortest need not be the copy this run comes from
    def _between(ls, rs, gap):
        """The PDF's text between the two neighbours, when the PDF has them one after the other at about this distance."""
        pairs = ((l, rs[_n]) for l in ls if (_n := bisect.bisect_left(rs, l)) < len(rs))
        return [(l, r) for l, r in pairs if r - l <= 6 * gap + 300]
    windows = _between(ls, rs, _gap)
    # a figure or a table stands next to these words in paper.md: also what the PDF has between the neighbours in the running text. Never a window that is open
    # on one side when the place is known: it would excuse a "not" that was put in here because the PDF has one further on
    _at_float = any(x is not None and ml[x] in FLOAT_LINES for x in (_lo, _hi))
    if (not windows or _at_float) and ml[_k] not in FLOAT_LINES:
        _fa, _fb = bisect.bisect_right(_exact_flow, _k - N) - 1, bisect.bisect_left(_exact_flow, _j)
        if _fa >= 0 and _fb < len(_exact_flow):
            _fl, _fr = _exact_flow[_fa], _exact_flow[_fb]
            _fls, _frs = [x + N for x in pdf_gram_pos[tuple(mw[_fl:_fl + N])]], pdf_gram_pos[tuple(mw[_fr:_fr + N])]
            _fgap = bisect.bisect_left(_flow, _fr) - bisect.bisect_left(_flow, _fl + N)
            # a page of figures between the two in the PDF: right behind the words before them, or right before the words after them
            windows += _between(_fls, _frs, _fgap) or ([(l, l + _fgap + 5) for l in _fls] + [(max(0, r - _fgap - 5), r) for r in _frs] if _fgap <= 40 else [])
    _near = 2 * _gap + 60       # a float or a page break between the two: look beside each instead
    windows = windows or [(l, l + _near) for l in ls] + [(max(0, r - _near), r) for r in rs]
    if not windows:
        _unplaced_toks += len(_run)
    windows = _unlike(tuple(windows), N + len(_run))
    extra = None
    # all of it stands there in one piece, a few words outside the window: the words typed in a figure, right before its caption. Not when paper.md says it more often than the PDF
    _phrase = f" {' '.join(_run)} "
    if len(_run) >= 3 and any(_phrase in f" {' '.join(pw[max(0, l - N - len(_run)):r + N + len(_run)])} " for l, r in windows) and mw_text.count(_phrase) <= _pw_text.count(_phrase):
        _k = _j
        continue
    for l, r in windows:
        left = {w: c for w, c in (Counter(_run) - Counter(pw[l:r])).items()
                if len(w) >= 2 and w in _plain_words(ml[_k]) and w not in _added_words(ml[_k]) and shed_whole.get(w) not in _pw_vocab
                and c > run_together(w, _k, _j, max(0, l - 2), min(len(pw), r + 2))}
        if extra is None or sum(left.values()) < sum(extra.values()):
            extra = left
    _said = _run
    if (_m := _LABELLED_RE.match(md_lines[ml[_k]].strip())) and (_lab := re.match(r"\*\*[^*]+\*\*", md_lines[ml[_k]].strip())):
        _lab = norm(strip_md(_lab.group(0)))            # "Table 8, part b." is the harness's own title for a part
        _said = _run[len(_lab):] if _run[:len(_lab)] == _lab else _run
        if _said != _run and len(_said) < 3 and _said and not any(f" {' '.join([*x, *_said])} " in _pw_text for x in (_lab, ["fig", *_lab[1:]], ["tab", *_lab[1:]])):
            _said = _run            # two words prove nothing unless they stand right after the figure's number
    if "[footnote:" in md_lines[ml[_k]] and "footnote" in _said:       # our word for a note's place; the note itself is printed at the foot of the page
        _said = [w for w in _said if w != "footnote"]
        _m = True
    if extra and not (_m and (len(_said) >= 3 or _said != _run) and (not _said or f" {' '.join(_said)} " in _pw_text)):
        inserted_runs.append((ml[_k] + 1, dict(extra), " ".join(_run)[:120]))
    _k = _j
# Case 2: whole inserted/hallucinated prose paragraphs (vocab < 50%, or domain-vocab bigram overlap < 25%)
for _li, _ln in enumerate(md_lines):
    if not _prose_line[_li]:
        continue
    _toks = [w for w in norm(strip_md(_ln)) if w.isalpha() and len(w) >= 3]
    if len(_toks) >= 8:
        _hit = sum(1 for w in _toks if w in _pw_vocab)
        if _hit / len(_toks) < 0.5:
            inserted_runs.append((_li + 1, {"ungrounded_paragraph": f"{_hit}/{len(_toks)} words in PDF"}, _ln.strip()[:120]))
            continue
    _atoks = [w for w in norm(strip_md(_ln)) if w.isalpha()]
    if len(_atoks) >= 12:
        _bhit = sum(1 for i in range(len(_atoks) - 1) if (_atoks[i], _atoks[i + 1]) in _pw_bigrams)
        if _bhit / (len(_atoks) - 1) < 0.25:
            inserted_runs.append((
                _li + 1,
                {"ungrounded_bigrams": f"{_bhit}/{len(_atoks) - 1} bigrams in PDF"},
                _ln.strip()[:120],
            ))

# Case 3: text where nothing above looks: in a block of code or a quotation, and before the first heading
_known3 = set(zip(raw_words, raw_words[1:], raw_words[2:])) | set(zip(pw, pw[1:], pw[2:]))
_meta_words = norm(json.dumps(json.loads((P / "raw/metadata.json").read_text()), ensure_ascii=False)) if (P / "raw/metadata.json").exists() else []
_agent_words = [w for f in sorted((P / "agent").rglob("*")) if f.suffix in (".md", ".json") for w in norm(strip_md(f.read_text(errors="ignore")))] if (P / "agent").is_dir() else []
_engine = str(man.get("equation_engine") or "")
for _ws in (_meta_words, _agent_words, norm(f"Equations: {_engine}"), norm(f"Not engine LaTeX: the LaTeX proposed by {_engine} did not match the PDF glyphs")):
    _known3 |= set(zip(_ws, _ws[1:], _ws[2:]))
_elsewhere = [(n, l) for n, l in enumerate(md_lines) if l.strip() and not _paper_line[n] and l.strip() not in _agent_md_lines and not l.strip().startswith(("|", "![", "```", "#")) and not re.match(r'(?:- )?This figure "[^"]+" is available in|format from: https?://arxiv', l.strip())]
# an equation that is the rendering of its LaTeX, or has the very glyphs of the PDF's display (section 3): not its order, which the page cuts in its own way, but each of its words has to be printed. And the labels that the LaTeX
# types around the panels of a figure are no sentence: drawn.py looks for each of them
_eq_lines = meaning.lines_of_right_equations(P, man, md)
_all_letters = _raw_text.replace(" ", "") + "".join(pw)
_eq_foreign = [(n, l) for n, l in _elsewhere if n in _eq_lines and any("".join(norm(w)) not in _all_letters for w in meaning.equation_words(l))]
_elsewhere = [(n, l) for n, l in _elsewhere if n not in _eq_lines and not l.startswith("- around the panels (typed in the LaTeX): ")]
_foreign = structure.foreign(_elsewhere, _known3, _raw_text.replace(" ", "") + "".join(pw), lambda t: norm(strip_md(t)))
if _foreign:          # our own sentences are read from the code only when there is something to excuse
    _foreign = structure.foreign([x for x in _elsewhere if x[0] in {n for n, _ in _foreign}], _known3 | structure.own_words(pathlib.Path(__file__).parent, lambda t: norm(strip_md(t))),
                                 _raw_text.replace(" ", "") + "".join(pw), lambda t: norm(strip_md(t)))
for _li, _t in _foreign + _eq_foreign:
    inserted_runs.append((_li + 1, dict(Counter(norm(strip_md(_t)))), _t[:120]))

report += ["", f"- Body-prose exact 8-gram precision (output -> PDF): {_prose_prec}; runs with words the PDF does not print there (body, captions, notes, references): {len(inserted_runs)}"]
if _unplaced_toks:
    report.append(f"  - {_unplaced_toks} words have no exact match before or after them to compare with")
for _lnno, _ex, _snip in inserted_runs[:20]:
    report.append(f"  - L{_lnno}: {code(_snip)} — extra: {_ex}")
if inserted_runs:
    failures.append("inserted/ungrounded text")

# sentence by sentence, as one piece: also in the front matter, in a paper of one line, and in lines too short for the eight words in a row that the accounting starts from
_pieces_all = _pieces_read = 0
# the title block word for word as views.auto_header() writes it from raw/metadata.json, the manifest and the PDF; the label of a line excuses nothing that stands behind it
_top, _wanted, _as_written, title_block_differs = published.split("\n"), [], set(), []
if not (P / "agent/header.md").exists() and (P / "raw/metadata.json").exists():
    from views import Views, auto_header
    _about = json.loads((P / "raw/metadata.json").read_text())
    _head = auto_header(P, _about, man, author_source="page 1 of the PDF", venue=False) if man.get("route") == "pdf" else \
        auto_header(P, _about, man, *(["the PDF"] if man["title_block"].get("source") == "pdf" else []))
    _wanted = Views(O, _about, man, LINKS).with_note(as_published(_head) + "\n").rstrip("\n").split("\n")
    _as_written, title_block_differs = passages.header(_top, _wanted)
    _from_data = [n for n in sorted(_as_written) if _top[n].startswith(("# ", "**Authors:**", "**Title in the arXiv"))]
    _names = [a for a in _about.get("authors") or [] if norm(a)]
    _printed_names = [a for a in _names if norm(a)[-1] in _raw_text.split()]
    _data_source = "the data of the PDF file" if _about.get("source_type") in ("local_pdf", "url_pdf") else "arXiv's data"
    if (man.get("title_block") or {}).get("title_from_body"):
        _title_source = f"The heading matches the centered LaTeX title and the printed page. Author metadata comes from {_data_source}"
    else:
        _title_source = f"The lines # and **Authors:** come from {_data_source}, not from the page"
    report += ["", f"- Title block: {len(_as_written)} of its {len(_wanted)} lines stand in paper.md as the program writes them" + ("" if not title_block_differs else ", and another one stands between or in place of them")
               + ". " + _title_source
               + (f"; the family names of {len(_printed_names)} of the {len(_names)} authors are printed" if _names else "; that data names no author")]
    for n, want, got in title_block_differs:
        report.append(f"  - L{n + 1}: the program writes {code(want[:160]) if want else 'nothing'}, paper.md has {code(got[:160]) if got else 'nothing'}")
    if title_block_differs:
        failures.append("title block")
piece_order, piece_signs, piece_places, _halves = [], [], [], []
if not man.get("scan"):
    _full = md.split("\n") if md.count("\n") + 1 == len(md_lines) else md_lines
    _ours_only = re.compile(r"\*\*(?:Figure|Table) \(unnumbered\)\.\*\*|\*\*Title-block footnotes:\*\*|\*\*Author block as printed \(from [^():]*\):\*\*|\*\*Also printed on page 1 \(taken from the PDF\):\*\*|#+ (?:Abstract|References)|\*\*Appendi(?:x|ces)\*\*")
    # agent/header.md stands in paper.md without the targets of its links
    _by_agent = {"".join(norm(strip_md(re.sub(r"\]\([^)\s]*\)", "]", l)))) for l in _agent_md_lines}
    _authored, _listing, _labelled, _fence = [], [], [], None
    for _li, _ln in enumerate(_full):
        _s = _ln.strip()
        if _s.startswith("```"):
            _fence = None if _fence is not None else _s[3:]
        elif not _s or _li in LATEX_LINES or _s in _agent_md_lines or md_lines[_li].strip() in _agent_md_lines or "".join(norm(strip_md(re.sub(r"\]\([^)\s]*\)", "]", _s)))) in _by_agent:
            continue
        elif _fence is not None:
            if _fence != "text":
                _listing.append((_li, _ln))
        elif not (_li in OWN_LINES or _li in FIGURE_LISTS or _s.startswith(("|", "![", "*Data", "*Image", "*Printed", "---", "Text printed inside", "Panel ")) or "**Extraction note:**" in _s
                  or "added during extraction" in _s or _BOILER_RE.match(_s) or _ours_only.fullmatch(_s) or _li in _as_written and _s.startswith(("# ", "**arXiv:**", "**Source:**", "**Authors:**", "**Title in the arXiv"))):
            _authored.append((_li, _ln))
            if _ln.startswith("    "):          # pandoc writes a listing without a language like this
                _listing.append((_li, _ln))
        elif _li not in _as_written and not _s.startswith(("|", "![", "---", "- ")) and not _ours_only.fullmatch(_s):
            _labelled.append((_li, _top[_li] if len(_top) == len(_full) else _ln))
    _words_of = lambda t: norm(strip_md(t))
    # where the title block ends: its labels, and the lines of the lists under them
    _front_end, _in_list_of = 0, False
    for _li, _ln in enumerate(_full):
        _s = _ln.strip()
        if _s.startswith(("**Author block", "**Also printed", "**Title-block footnotes")):
            _in_list_of = True
        elif _s and not (_li < 14 and _s.startswith(("# ", "**")) or _s.startswith("> **Extraction note:**") and _li < 6 or _in_list_of and _s.startswith((">", "- "))):
            break
        _front_end = _li + 1
    _page = passages.Page(raw_words, ["".join(pw)], raw_page, passages.sentence_ends(raw_texts, raw_pages, lambda t: norm(t, vocab)))
    _found = passages.pieces(_authored, _words_of)
    _pieces_all = sum(len(w) for _, _, w in _found)
    _pieces_read = sum(len(w) for _, _, w in _found if _page.count("".join(w)))
    # a longer piece only where nothing around it is matched: beside matched words the comparison above has looked at it
    _alone = [x for x in _found if len(x[2]) > 7 and not any(md_cov[k] for k in range(bisect.bisect_left(ml, x[0]), bisect.bisect_left(ml, x[0] + 1)))]
    _not_there = passages.not_printed(_found, _page) + passages.not_printed(_alone, _page, 10**6)
    _program_words = structure.own_vocabulary(pathlib.Path(__file__).parent) | set(_agent_words) | set(_meta_words) | set(norm(json.dumps(
        [man.get("equation_engine"), [[f.get("id"), f.get("source_file"), f.get("sources")] for f in man["figures"]]], ensure_ascii=False)))
    _program_words |= {w for p in _doc for f in p.get_fonts() for w in norm(f[3])}          # a note names the fonts whose symbols it could not read
    _merged = [x for x in _labelled if re.match(r"\*?Merged cells", x[1].strip())]          # our own sentences, with the words of the table's cells
    _not_there += structure.payloads([x for x in _labelled if x not in _merged], _program_words, _page, _words_of) + structure.payloads(_merged, _program_words | set(raw_words), _page, _words_of)
    # the words drawn in a figure: every list against its own drawing, line by line
    _in_figure = lambda n: next((re.match(r"\*\*(Figure [^*]*?)\.\*\*", l).group(1) for l in reversed(_full[:n + 1]) if re.match(r"\*\*Figure [^*]*?\.\*\*", l)), "a figure")
    _drawn_lines = [(n, "- " + t) for _, _, _items in drawings.lists(_full) for n, t in _items]
    _odd_drawn, _gone_drawn, drawings_unread = drawings.check(P, man, _top if len(_top) == len(_full) else _full, lambda t: as_published(esc(t)))
    odd_drawings = [(n, f"{label}: {t}", why) for n, label, t, why in _odd_drawn] + [(n, f"{label}: {t}", "is in the drawing and not in the list") for n, label, t in _gone_drawn]
    _abstract_line = next((n for n, l in enumerate(_full) if l.strip() == "## Abstract"), None)
    _abstract_at = next((_page.places("".join(w), 1) for n, _, w in _found if _abstract_line is not None and n > _abstract_line and len(w) > 4), [])
    doubled = passages.repeated(_found, _page, {n for n, _ in _authored if n < _front_end}, abstract=_abstract_at[0] if _abstract_at else None, cells=[c for l in _full if l.startswith("|") for x in re.split(r"(?<!\\)\|", l) if (c := "".join(_words_of(x)))])
    cut_words = passages.boundaries(_found, _page, "\n".join(pages))
    odd_captions = passages.captions(_authored, _page, _words_of) + [(n, t) for n, t in passages.headings(_authored, [p.get_text("words") for p in _doc], _words_of)]
    _order = passages.reordered(_authored, _page, _words_of)
    # the caption of a part, "(a) North", in the list of the words drawn in the figure as well, while the page prints it once
    _part_captions = {"".join(w): c for n, c, w in _found if len(w) > 1 and _full[n].startswith("**Figure")}
    doubled += [(n, f"{_in_figure(n)}: {_full[n][2:].strip()}", 2, 1) for n, l in _drawn_lines if (_j := "".join(_words_of(l[2:]))) in _part_captions and _page.count(_j) == 1]
    # "Lake" typed in a figure, in the list of the drawing and once more as a paragraph of the text, while the page has one such line
    _drawn_flat, _printed_flat = Counter(drawings.flat(l[2:]) for _, l in _drawn_lines), drawings.printed_lines(P)
    for _j, _ns in {j: [n for n, l in _authored if not l.startswith(("#", "- ", ">", "*", "[^")) and drawings.flat(l) == j] for j in _drawn_flat if len(j) > 2}.items():
        if _ns and _printed_flat[_j] and _printed_flat[_j] < _drawn_flat[_j] + len(_ns):
            doubled.append((_ns[-1], _full[_ns[-1]].strip(), _drawn_flat[_j] + len(_ns), _printed_flat[_j]))
    doubled = [(*x, []) if len(x) == 4 else x for x in doubled]
    _prose_authors = passages.prose_among_authors(list(enumerate(_full[:_front_end])), range(_front_end))
    # the PDF route, and nothing at all below the title block: whatever the paper says stands among the authors. A page with a title, names and addresses alone has nothing else to say
    if man.get("route") == "pdf" and not _prose_authors and pw and not any(n >= _front_end for n, _ in _authored) and not man["figures"] and not man["tables"] and not man["equations"]:
        _known = {w for a in (json.loads((P / "raw/metadata.json").read_text()).get("authors") or [] if (P / "raw/metadata.json").exists() else []) for w in _words_of(str(a))}
        _last = [(n, _full[n][2:].strip()) for n in range(_front_end) if _full[n].startswith("> ") and "**Extraction note:**" not in _full[n]][-1:]
        _prose_authors = [(n, t) for n, t in _last if set(_words_of(t)) - _known and not re.search(r"@|\b(?:Universit|Department|Institut|Laborator|School|College|Cent(?:er|re)\b|Faculty)", t)]

    _lost_stars = passages.lost_stars(_found, pages)
    _bare_signs, _signs_bare = passages.sign_row(_found, pages)
    _bare_signs += passages.sign_row(passages.pieces([(n, _top[n][2:]) for n in _as_written if _top[n].startswith("# ")], _words_of), pages, 60)[0]          # "<Field Notes" as the title
    _odd_code = passages.code_lines(_listing, [(n, c) for n, l in _authored if n >= _front_end for c in re.findall(r"(?<!`)`([^`]+)`(?!`)", l)], _page, pages, norm)
    _odd_symbols = passages.symbols(_found, "".join(pages), pages)
    _odd_symbols += [(n, f"{x} is missing", t) for n, x, t in passages.lost_symbols(_found, md, pages)]
    _heads = {tuple(_words_of(l)[-3:]) for l in _full if l.startswith("#")}
    _lone = [(n, "## " + l) for n, l in _authored if not re.match(r"[#>*]|- |\[\^|    ", l) and len(l.split()) <= 8 and not re.search(r"[.,:;]\s*$", l) and tuple(_words_of(l)[-3:]) not in _heads]
    odd_captions += passages.headings(_lone, [p.get_text("words") for p in _doc], _words_of) + passages.in_the_title_block(_authored, range(_front_end))
    odd_captions += passages.merged_headings(_authored, [p.get_text("words") for p in _doc], _words_of)
    odd_captions += passages.caption_numbers(list(enumerate(_full)), _page, _words_of)
    odd_captions += passages.bare_labels([(n, l) for n, l in enumerate(_full) if n >= _front_end], pages, _words_of)
    _bare_signs += passages.other_letters(_found, pages)
    _not_there += passages.unprinted_words(_found, _page)
    _not_there += [x for x in passages.lone_words([x for x in _authored if x[0] >= _front_end], passages.printed_rows([text_dict(p) for p in _doc]), _words_of) if x not in _not_there]
    if len(pw) < 200:          # a formula is often printed in another order; in a paper of a few lines it is looked at all the same
        _not_there += [x for x in passages.surplus(_found, _page, pages) if x not in _not_there]
    cut_words += [(n, "no quotation mark", w) for n, w in passages.quotes_in_words(_authored, _page)]
    _marks_left = passages.private(md + "".join(f.read_text(errors="ignore") for f in sorted((O / "tables").glob("*.csv"))), "".join(pages))
    _halves = passages.interrupted([(n, l) for n, l in _authored if n not in FLOAT_LINES and not l.startswith(("**Figure", "**Table"))],
                                   {n for n, l in enumerate(_full) if l.startswith(("**Figure", "**Table"))}, _page, _words_of)
    report += ["", f"- Sentence by sentence: {_pieces_read:,} of the {_pieces_all:,} words of the paper in paper.md, its front matter included, stand in the PDF as whole sentences or lines; {_signs_bare:,} short ones "
               "were compared with their signs too"]
    for _name, _what, _rows in (("text not in the PDF", "not printed", [(n, code(t[:160])) for n, t in _not_there]),
                                ("copied text", "printed less often than paper.md has it", [(n, f"{code(t[:160])}: {k} times in paper.md, {p} in the PDF" + (f"; as well it could be the copy in line {', '.join(str(x + 1) for x in others)}" if others else "")) for n, t, k, p, others in doubled]),
                                ("text among the authors", "running text in the block of the authors", [(n, code(t[:160])) for n, t in _prose_authors]),
                                ("drawing text", "a list of drawn words that differs from its drawing", [(n, f"{code(t[:200])} {why}") for n, t, why in odd_drawings]),
                                ("signs", "a star that the PDF prints in front of a line", [(n, code(t[:160])) for n, t in _lost_stars]),
                                ("words joined or cut", "other spaces between words", [(n, f"the PDF prints {code(a)}, paper.md has {code(b)}") for n, a, b in cut_words]),
                                ("other captions or headings", "a caption or a heading that the PDF prints in another way", [(n, f"the PDF prints {code(t)}") for n, t in odd_captions]),
                                ("word order", "the words of a line in another order", [(n, f"the PDF prints {code(t)}") for n, t in _order]),
                                ("signs", "another sign in a short line", [(n, f"the PDF prints {code(a)}, paper.md has {code(b)}") for n, a, b in _bare_signs]),
                                ("symbols not in the PDF", "a symbol that the PDF has nowhere", [(n, f"{x} in {code(t)}") for n, x, t in _odd_symbols]),
                                ("code not in the PDF", "code with a word or a mark that is not printed there", [(n, code(w)) for n, w in _odd_code]),
                                ("internal characters", "marks of this program that were left behind", [(-1, f"{len(_marks_left)} different characters for private use")] if _marks_left else [])):
        if _rows:
            report += [f"  - {_what}: {len(_rows)}"] + [f"  - {f'L{n + 1}' if n >= 0 else 'paper.md or a table'}: {t}" for n, t in _rows[:20]]
            if _name not in failures:
                failures.append(_name)
    inserted_runs += [(n + 1, dict(Counter(_words_of(t))), t[:120]) for n, t in _not_there + [(n, t) for n, t, _ in odd_drawings[:len(_odd_drawn)]]]
    if _halves:
        report.append(f"- A figure or a table stands in the middle of {len(_halves)} sentence{'s' if len(_halves) > 1 else ''} in paper.md, where the paper's source has it. The PDF prints the sentence in one go: "
                      + "; ".join(f"L{n + 1} {code(t)}" for n, t in _halves[:8]))
    _starts_at = sorted(_page.starts)

    def _page_with(t):
        """The page that prints these words, or None."""
        at = _page.places("".join(_words_of(t)), 1)
        return raw_page[bisect.bisect_right(_starts_at, at[0]) - 1] if at else None

    piece_order = [(_page_with(a), n + 1, a, b) for n, a, b in cut_words] + [(_page_with(t), n + 1, t, md_lines[n].strip()) for n, t in _order]
    piece_signs = [(_page_with(t), n + 1, "* " + t, t) for n, t in _lost_stars] + [(_page_with(b), n + 1, a, b) for n, a, b in _bare_signs] + [(_page_with(t), n + 1, "another symbol", x) for n, x, t in _odd_symbols]
    piece_places = [(n + 1, f"“{t[:120]}” {why}") for n, t, why in odd_drawings] + [(n + 1, f"“{t[:90]}” stands {k} times in paper.md, {p} in the PDF") for n, t, k, p, _ in doubled] + [(n + 1, f"“{t[:90]}” is running text and stands among the authors") for n, t in _prose_authors] + [(n + 1, f"the PDF prints “{t}”") for n, t in odd_captions]
    if _pieces_all and not _pieces_read and pw and "nothing compared" not in failures:
        failures.append("nothing compared")

# percent signs, minus signs and relations are no words, so nothing above sees them
sign_places, _signs_seen, number_places = [], 0, []
title_from_metadata = title_among_authors = False
drawings_unread = []
if not man.get("scan"):
    _own_text = [(n, re.sub(r"\[\^[^\]]*\]", "", l)) for n, l in enumerate(md_lines, 1) if n - 1 not in OWN_LINES | FIGURE_LISTS | LATEX_LINES and not l.startswith("|")]
    number_places, _numbers_seen = signs.compare_numbers(pages, _own_text)
    number_places += signs.compare_written(pages, _own_text)[0]
    report += ["", f"- Numbers by their place: {_numbers_seen} times a number of a sentence stands between the same words in the PDF and in paper.md; {len(number_places)} times it is another one"]
    report += [f"  - p{p}, L{n}: the PDF prints {code(a)}, paper.md has {code(b)}" for p, n, a, b in number_places[:20]]
    if number_places:
        failures.append("other numbers")
    sign_places, _signs_seen = signs.compare(pages, [(n, l) for n, l in enumerate(md_lines, 1) if n > (_after_title or 1) and n - 1 not in OWN_LINES | FIGURE_LISTS | LATEX_LINES])
    report += ["", f"- Signs: at {_signs_seen} places the PDF or paper.md has one of {signs.SIGNS} or a minus sign between words that both have; they differ at {len(sign_places)}. "
               "Signs in formulas that are cut into words in another way are not compared"]
    report += [f"  - p{p}, L{n}: the PDF prints {code(a)}, paper.md has {code(b)}" for p, n, a, b in sign_places[:20]]
    if sign_places:
        failures.append("signs")
    script_places, _scripts_seen = signs.compare_scripts(_marked := signs.with_scripts(_doc, text_dict), [(n, l) for n, l in enumerate(md.split("\n") if md.count("\n") + 1 == len(md_lines) else md_lines, 1) if n > 1 and n - 1 not in OWN_LINES | FIGURE_LISTS | LATEX_LINES
                                                                                                          and l.strip() not in _agent_md_lines and not l.startswith("|")], _after_title)
    report += ["", f"- Raised and lowered characters: {_scripts_seen} compared at the same word; {len(script_places)} are other ones"]
    report += [f"  - p{p}, L{n}: the PDF prints {code(a)}, paper.md has {code(b)}" for p, n, a, b in script_places[:20]]
    if script_places:
        failures.append("raised characters")
    _other_notes = passages.note_numbers(_authored, _marked, lambda t: norm(strip_md(t)))
    _shift = {int(a) - int(b) for _, _, a, b in _other_notes}
    # one number for all of them, and the first ones belong to the title block: paper.md counts from the first note of the text
    notes_shifted = len(_shift) == 1 and 0 < min(_shift) <= 9 and all(re.search(rf"\^\{{\s*{k}\s*\}}", " ".join(_marked)) for k in range(1, min(_shift) + 1))
    if _other_notes:
        report += ["", f"- Notes with another number than on the page: {len(_other_notes)}" + (f". Every one is {min(_shift)} lower in paper.md, because the first note is printed with the title (not an error)" if notes_shifted else "")]
        report += [f"  - L{n + 1}: behind {code(w)} the page has note {a}, paper.md has [^{b}]" for n, w, a, b in _other_notes[:20]]
        if not notes_shifted:
            failures.append("note numbers")
            piece_places += [(n + 1, f"behind “{w}” the page has note {a}, paper.md has note {b}") for n, w, a, b in _other_notes]
    sign_places += script_places
    odd_numbers = structure.numbers_nowhere([(n, l) for n, l in enumerate(md_lines, 1) if n > (_after_title or 1) and l.strip() and n - 1 not in FIGURE_LISTS | LATEX_LINES and l.strip() not in _agent_md_lines
                                              and not l.lstrip().startswith(("|", "![", "*Data", "*Image", "**Figure", "**Table", "#", "[^", "- ["))  and "engine" not in l[:40] and not l.startswith("- **[")],
                                             " ".join([*pages, *pw, *raw_words, *_meta_words, *_agent_words]) + " " + "".join(raw_words))
    report += ["", f"- Numbers that the PDF prints nowhere beside the same letters, also inside formulas: {len(odd_numbers)}"] + [f"  - L{n}: {code(t)}" for n, t in odd_numbers[:20]]
    inserted_runs += [(n, dict(Counter(norm(t))), t) for n, t in odd_numbers]
    if odd_numbers:
        failures.append("numbers not in the PDF")

# every three words in a row of the text, place by place: words that changed places, a word gone beside its twin, a passage copied to another paragraph
if not man.get("scan"):
    _pw_places = defaultdict(list)
    for k in range(len(pw) - 4):
        _pw_places[tuple(pw[k:k + 5])].append(k)
    _in_list = {n for n, l in enumerate(md_lines) if l.startswith("    ") and len(re.findall(r"\b[a-z]{3,}\b", l)) >= 6 and not re.search(r"[{};]|==|\w\(", l)}          # the text below a point of a list
    _own = [n for n, l in enumerate(md_lines) if n >= (_after_title or 1) and l.strip() and n not in OWN_LINES | FIGURE_LISTS | LATEX_LINES and (n in _in_list or not l.startswith("    ")) and not l.startswith(("|", "```", ">", "**Authors", "**Title", "**Affiliations"))]

    @functools.lru_cache(maxsize=None)
    def _pieces(li):
        """A line's words, cut after = and < too, and the place of each in mw."""
        ws, before = inplace.pieces(md_lines[li], lambda t: norm(strip_md(t)))
        first = bisect.bisect_left(ml, li)
        return ws, [*(first + n for n in before[:-1]), bisect.bisect_left(ml, li + 1)]

    def _has_scripts(a, b):
        ws, at = _pieces(ml[a])
        # the first piece that ends behind a, to the last one that starts before b
        return any(re.search(r"^\[\^|(?<!\[)\^|[_{}\\\u0370-\u03ff\u2100-\u2bff\U0001d400-\U0001d7ff]", ws[k])
                   for k in range(max(0, bisect.bisect_right(at, a) - 1), min(len(ws), bisect.bisect_left(at, b))) if at[k + 1] > a)

    _moved, _n_compared, _n_alone = inplace.compare(pw, mw, _spans := [(bisect.bisect_left(ml, n), bisect.bisect_left(ml, n + 1)) for n in _own], _has_scripts, _raw_text, lambda x, y: f"{x}-{y}" in md_flat,
                                                   {**noted_words, **{k: {v} for k, v in shed.items()}})
    in_place = [(pg[x], ml[a] + 1, " ".join(pw[x:y]), " ".join(mw[a:b])) for x, y, a, b in _moved]
    _others = {**noted_words, **{k: {v} for k, v in shed.items()}}
    # an entry of the reference list without the key that we put before it
    _bodies = [(s, s) if "[footnote:" in md_lines[n] else (s + (len(norm(strip_md(m.group(0)))) if (m := re.match(r"- \*\*\[[^\]]*\]\*\*", md_lines[n])) else 0), e) for n, (s, e) in zip(_own, _spans)]

    def _other_caption(x, a):
        """Whether the PDF prints pw[x] in the caption of another figure or table than paper.md's caption at mw[a]: of two captions that are nearly the same, one can be cut by a page break."""
        m = structure.CAPTION.match(md_lines[ml[a]].strip())
        if not m:
            return False
        near = pw[max(0, x - (a - bisect.bisect_left(ml, ml[a])) - 12):x]
        labels = {v for u, v in zip(near, near[1:]) if re.match(r"(?:fig|tab)", u) and re.match(r"[a-z]?\d", v)}
        return bool(labels) and norm(m.group(2))[-1:] and norm(m.group(2))[-1] not in labels

    in_place += [(pg[x], ml[a] + 1, " ".join(pw[x:y]), " ".join(mw[a:b])) for x, y, a, b in inplace.at_home(pw, mw, _bodies, _has_scripts, _raw_text, _others, _own_line)
                 if not _other_caption(x, a) and not any(ml[a] == ml[c] and abs(a - c) < 12 for _, _, c, _ in _moved)]
    in_place = [x for x in in_place if not (x[1] - 1 in _eq_lines and [w for w in x[3].split() if w != "cancel"] == x[2].split())]          # cancel(...) is our word for a term that is struck out
    report += ["", f"- Words in a row: at {_n_compared} places paper.md and the PDF have other words between the same neighbours, or cut them in another way; {len(in_place)} of them are differences. "
               f"{_n_alone} more places were not compared (formulas, page breaks, floats)"]
    report += [f"  - p{p}, L{n}: the PDF prints {code(a)}, paper.md has {code(b)}" for p, n, a, b in in_place[:20]]
    if in_place:
        failures.append("other words in place")
    # two paragraphs that changed places: the first words of each follow something else in the PDF
    _caption_like = re.compile(r"(?i)(?:fig|tab|abb|cuadro|gr[áa]fic)\w*\.?\s*\d+\w?\s*(?:[.:|–—-]|$|(?-i:[A-Z(]))|\*?(?:table )?notes?\b|\\?[*†‡§¶]|\^\{?\W?\w")          # a caption that stands in the text, a note with its mark
    _pars = [(n, s, e, k) for n, (s, e) in zip(_own, _spans) if e - s >= 12 and sum(len(w) > 2 and w.isalpha() for w in mw[s:e]) >= 8 and not _caption_like.match(md_lines[n]) and n not in FLOAT_LINES and not re.match(r"\[\^|#|- \*\*\[", md_lines[n]) and not _at_refs <= n < _after_refs
             for k in [pdf_gram_pos.get(tuple(mw[s:s + N]), ())] if len(k) == 1]
    _begins = {k[0]: n for n, _, _, k in _pars}
    _follows = {}          # paragraph -> the one that the PDF prints right behind it
    for n, s, e, k in _pars:
        z = pdf_gram_pos.get(tuple(mw[e - N:e]), ())
        if len(z) == 1 and z[0] + N in _begins:
            _follows[n] = _begins[z[0] + N]
    _next = {a[0]: b[0] for a, b in zip(_pars, _pars[1:])}
    moved_pars = [(n, m, _next[n]) for n, m in _follows.items() if _next.get(n) not in (None, m) and _follows.get(m) == _next[n] and _next.get(_next[n]) == m]
    # a paragraph that stands far from its place: it is out of the PDF's order, and its neighbours there stand side by side in paper.md, or its neighbours here do so in the PDF. The note of a
    # figure or a table moves with it, and the first page has notes and abstracts in many orders
    _printed_order = sorted(range(len(_pars)), key=lambda i: _pars[i][3][0])
    _rank = {i: r for r, i in enumerate(_printed_order)}
    _said_already = {x for m in moved_pars for x in m}

    def _by_float(n):
        near = [next((k for k in r if md_lines[k].strip()), None) for r in (range(n - 1, -1, -1), range(n + 1, len(md_lines)))]
        return any(k is not None and (k in FLOAT_LINES or md_lines[k].startswith(("|", "**Figure", "**Table", "![", "*Image", "*Data"))) for k in near)

    for i in inplace.out_of_order([k[0] for _, _, _, k in _pars]):
        n, at, r = _pars[i][0], pg[_pars[i][3][0]], _rank[i]
        around = [pg[_pars[j][3][0]] for j in (i - 1, i + 1) if 0 <= j < len(_pars)]
        closed_here = 0 < r < len(_pars) - 1 and _printed_order[r + 1] - _printed_order[r - 1] == 1
        closed_there = 0 < i < len(_pars) - 1 and _rank[i + 1] - _rank[i - 1] == 1
        if n not in _said_already and at > 1 and not (_by_float(n) and not in_prose(_pars[i][3][0] + 6, _pars[i][3][0] + 11)) and (closed_here or closed_there or i == 0 and r > 2 or i == len(_pars) - 1 and r < len(_pars) - 3 or around and min(abs(at - p) for p in around) > 1):
            before = _pars[_printed_order[r - 1]][0] if r else n
            moved_pars.append((before, n, _next.get(before, n)))
    # paragraphs beside a figure that say what it shows, "Figure 9 plots ...": the PDF can print the figure on either side of them, so they are compared with each other only
    _tells = [(n, k[0]) for n, _, _, k in _pars if re.match(r"(?:Fig(?:ure|\.)|Table) \w+ [a-z]", md_lines[n])]
    moved_pars += [(_tells[i - 1][0] if i else _tells[i][0], _tells[i][0], _tells[min(i + 1, len(_tells) - 1)][0]) for i in inplace.out_of_order([k for _, k in _tells]) if _tells[i][0] not in _said_already]
    _by_start = {" ".join(mw[s:s + 5]): n for n, s, _, _ in _pars}          # and a paragraph that stands below the heading of another one
    _starts = set(_by_start.values())
    _word_at = [0, *itertools.accumulate(len(w) + 1 for w in pw)]          # where each word begins in _pw_text, less one

    @functools.lru_cache(maxsize=None)
    def _behind_title(title):
        """The paragraphs whose first words the PDF prints right behind these words."""
        ks = [bisect.bisect_left(_word_at, m.end() - 1) for m in re.finditer(rf" {re.escape(title)} ", _pw_text)] if title else []
        return {_by_start[x] for k in ks if (x := " ".join(pw[k:k + 5])) in _by_start}

    for h, (s, e) in zip(_own, _spans):
        if md_lines[h].startswith("##") and h < _at_refs and (y := next(iter(_own[bisect.bisect_right(_own, h):][:1]), None)) in _starts:
            _title = [w for k, w in enumerate(mw[s:e]) if not all(x.isdigit() for x in mw[s:s + k + 1])]
            _behind = _behind_title(" ".join(_title))
            if _behind and y not in _behind:
                moved_pars.append((h, min(_behind), y))
    report += ["", f"- Paragraphs that the PDF prints right behind each other: {len(_follows)}; {len(moved_pars)} of them have another one behind them in paper.md"]
    report += [f"  - behind L{n + 1} the PDF prints that of L{m + 1}, paper.md has that of L{b + 1}" for n, m, b in moved_pars[:20]]
    if moved_pars:
        failures.append("order of paragraphs")
    # the sentence that the PDF prints right behind each sentence
    _sentences, _in_line, _items = [], [], set()
    _marks_here = inplace.printed_items(pages, lambda t: norm(t, vocab), pw, pg, _pw_places)
    _item_starts = {tuple(pw[k + 1:k + 6]) for k in _marks_here}
    for n, (s, e) in zip(_own, _spans):
        if n in FLOAT_LINES or _at_refs <= n < _after_refs or "[footnote:" in md_lines[n] or _caption_like.match(md_lines[n]) or e - s < 12 and not re.search(r"[.!?:][)\"”’\]]*(?:\[\^\w+\])*\s*$", md_lines[n]) \
                or re.match(r"\[\^|#|\*\*(?:Figure|Table)|\*?(?:Table )?notes?\b", md_lines[n], re.I):
            continue
        cuts = [m.end() for m in re.finditer(r"[.!?][)\"”’\]]*(?:\[\^\w+\])*\s+(?=[A-Z(\"“\[])", md_lines[n])]
        b = [s, *(s + len(norm(strip_md(md_lines[n][:c]))) for c in cuts), e]
        item = e - s >= 6 and tuple(mw[s + 1:s + 6]) in _item_starts and inplace.ITEM_START.match(md_lines[n])
        for x, y in zip(b, b[1:]):
            if y - x >= 5 and sum(len(w) > 2 and w.isalpha() for w in mw[x:y]) >= 3:
                # Keep the mark on the sentence even if the period made a cut. A repeated heading can have the same words without the mark.
                if item and x <= s + 1 and y - s >= 6 and sum(len(w) > 2 and w.isalpha() for w in mw[s + 1:y]) >= 3:
                    _items.add(len(_sentences))
                    x = s
                _sentences.append(mw[x:y])
                _in_line.append(n)
    _labels = {tuple(t) for n, (s, e) in zip(_own, _spans) if 0 < e - s <= 8 for t in (mw[s:e], [w for k, w in enumerate(mw[s:e]) if not all(x.isdigit() for x in mw[s:s + k + 1])]) if t}
    _behind_each = inplace.after_each(pw, _sentences, _labels, marks=_marks_here, items=_items)
    _said_as_heading = {tuple(w[k:]) for l in md_lines if l.startswith("#") for w in [norm(strip_md(l))] for k in (0, 1, 2)}
    moved_sentences, _linked = [], set()          # lines that the PDF joins to another line of the text
    for a, bs in _behind_each.items():
        for b in bs:
            if _in_line[a] != _in_line[b]:
                _linked |= {_in_line[a], _in_line[b]}
    for a, bs in _behind_each.items():
        b = min(bs, key=lambda x: abs(x - a - 1))
        c = a + 1 if a + 1 < len(_sentences) else None
        # a note at the foot of the page that paper.md has between the two: in the PDF nothing of the text stands right before or behind it
        while c is not None and c != b and _in_line[c] != _in_line[a] and _in_line[c] not in _linked:
            c = c + 1 if c + 1 < len(_sentences) else None
        # a heading that asks what a sentence asks too: "How many boats are out at sea?"
        if b != c and tuple(_sentences[b]) not in _said_as_heading and not any(_by_float(_in_line[x]) for x in (a, c) if x is not None) and not any(re.match(r"(?i)\W*(?:key ?words|index terms)", md_lines[_in_line[x]]) for x in (a, b, c) if x is not None):
            moved_sentences.append((_in_line[a] + 1, " ".join(_sentences[a][-6:]), " ".join(_sentences[b][:6]), " ".join(_sentences[c][:6]) if c is not None else "nothing"))
    report += ["", f"- Sentences: for {len(_behind_each)} the PDF shows which one follows; {len(moved_sentences)} have another one behind them in paper.md"]
    report += [f"  - L{n}: behind {code('… ' + a)} the PDF prints {code(b + ' …')}, paper.md has {code(c + ' …')}" for n, a, b, c in moved_sentences[:20]]
    if moved_sentences:
        failures.append("order of sentences")
    # captions, headings, notes and entries of the reference list
    _four_at = defaultdict(list)
    for k in range(len(pw) - 3):
        _four_at[tuple(pw[k:k + 4])].append(k)

    def _printed_at(lines):
        """The middle of the places where the PDF prints the words of these lines."""
        said = [w for n in lines if not re.fullmatch(r"[|\s:-]+", md_lines[n]) for w in norm(strip_md(re.sub(r"(?<!\\)\|", " ", md_lines[n])))]
        at = sorted(p[0] for k in range(len(said) - 3) if len(p := _four_at.get(tuple(said[k:k + 4]), ())) == 1)
        return at[len(at) // 2] if len(at) >= 3 else None

    _raw_at = defaultdict(list)
    for k, w in enumerate(raw_words):
        _raw_at[w].append(k)

    def _heading_at(n):
        t = norm(strip_md(re.sub(r"\[\^[^\]]*\]", "", md_lines[n])))
        at = [k for k in _raw_at.get(t[0], ()) if raw_words[k:k + len(t)] == t] if t else []
        return at[0] if len(at) == 1 else None

    _heads = [(n, _heading_at(n)) for n, l in enumerate(md_lines) if re.match(r"#{2,6} ", l) and n >= _after_title and len(norm(strip_md(l))) > 1]
    _notes_at = [(n, k[0]) for n, l in enumerate(md_lines) if re.match(r"\[\^\d+\]:", l) for s in [bisect.bisect_left(ml, n)] for k in [_pw_places.get(tuple(mw[s:s + 5]), ())] if len(k) == 1]
    _title_words = norm(strip_md(next((l for l in md_lines[:12] if l.startswith("# ")), "")))
    _known_title = norm(strip_md(str(json.loads((P / "raw/metadata.json").read_text()).get("title") or ""))) if (P / "raw/metadata.json").exists() else []
    title_differs = bool(_title_words) and "".join(_title_words) not in ("".join(_known_title), "") and "".join(_title_words) not in _raw_text.replace(" ", "")
    report += ["", "- The title is " + ("neither printed in the PDF nor in raw/metadata.json" if title_differs else "printed in the PDF or stands in raw/metadata.json")]
    if title_differs:
        inserted_runs.append((next(n for n, l in enumerate(md_lines, 1) if l.startswith("# ")), dict(Counter(_title_words)), " ".join(_title_words)))
        failures.append("another title")
    title_from_metadata = bool(_title_words) and "".join(_title_words) not in _raw_text.replace(" ", "") and not title_differs
    if title_from_metadata:
        _large, _large_page = passages.printed_title([p.get_text("words") for p in _doc], _words_of)
        _at_title = next((n for n in range(_front_end) if _large and _full[n].startswith("> ") and "".join(_words_of(_full[n][2:])) == "".join(_large)), None)
        if _at_title is not None:
            title_among_authors = True
            piece_places.append((_at_title + 1, f"the PDF prints “{' '.join(_large)}” as the title (page {_large_page}); paper.md has it among the authors"))
            report += ["", f"- L{_at_title + 1}: {code(_full[_at_title][2:].strip())} is printed as the title, in the largest type of page {_large_page}; paper.md has it among the authors, and the title of raw/metadata.json above"]
            failures.append("another title")
        report[-1] = "- The title stands in raw/metadata.json; the PDF does not print it like this. A title that the PDF prints stands in the title block, if it was found"
    misplaced = structure.captions(structure.floats(md_lines, FLOAT_LINES), man, _printed_at)
    misplaced += [(n, f"the section {md_lines[n].lstrip('# ')[:60]!r} is out of the PDF's order") for n in structure.in_order(_heads)]
    misplaced += [(n, "this note is out of the PDF's order") for n in structure.in_order(_notes_at)]
    _blocks = structure.floats(md_lines)
    _float_places = [_printed_at([b["line"]]) for b in _blocks]
    if all(x <= y for k in ("Figure", "Table") for ps in [[p for b, p in sorted(zip(_blocks, _float_places), key=lambda z: int(z[0]["number"]) if z[0]["number"].isdigit() else 0)
                                                          if b["kind"] == k and b["number"].isdigit() and p is not None]] for x, y in zip(ps, ps[1:])):
        misplaced += structure.moved_floats(_blocks)
    # LaTeX moves a figure away from its paragraph, so this is no error, only something to know
    _away = []
    for b, at in zip(_blocks, _float_places):
        around = [pg[k[0]] for n, _, _, k in _pars if n < b["line"]][-1:] + [pg[k[0]] for n, _, _, k in _pars if n > b["line"]][:1]
        if at is not None and around and min(abs(pg[at] - x) for x in around) > 2:
            _away.append(f"{b['kind']} {b['number']} (L{b['line'] + 1}) is printed on page {pg[at]}, the text around it on page {around[0]}")
    if _away:
        report += ["", "- Figures and tables that stand in paper.md where the paper's source has them, three pages or more from where the PDF prints them (not an error): " + "; ".join(_away)]
    misplaced += structure.moved_marks(md_lines, _marked, lambda t: norm(strip_md(t)), {n for n, l in enumerate(md_lines) if n < _after_title or l.startswith(("[^", "|", "#")) or l.strip() in _agent_md_lines}, _raw_text)
    misplaced += structure.reference_keys([(n, md_lines[n]) for n in range(_at_refs, _after_refs)], lambda t: norm(strip_md(t)),
                                          lambda t, joined=_raw_text.replace(" ", ""): joined.count(t))
    _raw_four = defaultdict(list)
    for k in range(len(raw_words) - 3):
        _raw_four[tuple(raw_words[k:k + 4])].append(k)
    for n in range(_at_refs + 1, _after_refs):
        if m := re.match(r"- (?:\*\*)?\[[^\]]*\](?:\*\*)?\s", md_lines[n]):
            for a, b, _ in inplace.spliced(raw_words, _raw_four, norm(strip_md(md_lines[n][m.end():])))[:1]:
                misplaced.append((n, f"behind \"{' '.join(raw_words[max(0, a - 5):a])}\" this entry goes on with \"{' '.join(raw_words[b:b + 5])}\", which is printed in another one"))
    _entries = [(n, k[0]) for n in range(_at_refs + 1, _after_refs) if (m := re.match(r"- (?:\*\*)?\[[^\]]*\](?:\*\*)?\s", md_lines[n]))
                for k in [_raw_four.get(tuple(norm(strip_md(md_lines[n][m.end():]))[:4]), ())] if len(k) == 1]
    misplaced += [(n, "this reference is out of the PDF's order") for n in structure.in_order(_entries) if len(_entries) > 3]
    report += ["", f"- Captions, headings, notes and references that stand at the wrong place: {len(misplaced)}"] + [f"  - L{n + 1}: {code(t)}" for n, t in misplaced[:20]]
    if misplaced:
        failures.append("wrong place")
    copies = [(ml[a] + 1, " ".join(mw[a:b])) for a, b in inplace.copied(pw, mw, [s for n, s in zip(_own, _spans) if not _at_refs <= n < _after_refs], _raw_text)]
    report += ["", f"- Passages of eight words or more that paper.md has more often than the PDF: {len(copies)}"] + [f"  - L{n}: {code(t[:200])}" for n, t in copies[:20]]
    if copies and "copied text" not in failures:
        failures.append("copied text")
else:
    in_place, copies, moved_sentences, misplaced = [], [], [], []

_META_TITLE = "# " + str(json.loads((P / "raw/metadata.json").read_text()).get("title")) if (P / "raw/metadata.json").exists() else ""
_first_heading = next((k for k, _ln in enumerate(md_lines) if _ln.startswith("## ")), len(md_lines))


def _printed_part(li):
    """What a paper.md line repeats from the paper: "" for the agent's text and for lines the harness writes itself."""
    s = md_lines[li].strip()
    if s in _agent_md_lines or _BOILER_RE.match(s) or s.startswith(("![", "> **")):
        return ""
    if li < _first_heading and (s == _META_TITLE or s.startswith("**") and "(as printed):**" not in s):
        return ""       # arXiv's own title and facts
    s = re.sub(r"\[braced (?:below|above): ", "[", s)          # our words for a brace with a label
    return re.sub(r"^(?:\*\*(?:(?:Figure|Table) [^*]*|[^*]*\(as printed\):)\*\*|\*?Table notes?(?:\s*\([^)]*\))?:)", "", s)


# TeX the converter had no rule for keeps its command name ("binom 5kp^k"), or is glued to what follows ("partialV_s").
# Any command name of the source counts when the PDF never prints it as a word; the harness and agents write "caption"
# and "footnote" themselves.
if (P / "raw/src").is_dir():
    _tex_names = {n for ext in ("*.tex", "*.sty", "*.bbl")
                  for f in [*(P / "raw/src").rglob(ext), *(f for f in (P / "build").glob(ext) if f.is_file() and f.stat().st_nlink == 1)]
                  if f.is_file() and f.resolve().is_relative_to(P.resolve())
                  for n in re.findall(r"\\([A-Za-z]{3,})", f.read_text(errors="ignore"))} - {"caption", "footnote"} - FUNC_NAMES       # \\lim prints "lim"
    # \\DeclareMathOperator{\\fav}{fav} prints its own name
    _tex_names -= {m.group(1) for f in (P / "raw/src").rglob("*") if f.suffix in (".tex", ".sty") and f.is_file() and f.resolve().is_relative_to(P.resolve())
                   for m in re.finditer(r"\{?\\([A-Za-z]{3,})\}?\s*\{\s*(?:\\(?:operatorname\*?|mathrm|text|textrm|textsf|mathsf|textsc|texttt|mathtt|mathop|mathbf|textbf|textit|mathit|ensuremath)\s*\{\s*)*\1\s*\}",
                                        f.read_text(errors="ignore"))}
    _pdf_flat = unicodedata.normalize("NFKC", pdf)
    _pdf_flat += "\n" + re.sub(r"([A-Za-z])-\s*\n\s*(?=[a-z])", r"\1", _pdf_flat)            # words broken at a line's end are printed too
    _pdf_letters = {w.lower() for w in re.findall(r"[A-Za-z]+", _pdf_flat)}
    _leaks, _code = [], False
    for _li, _ln in enumerate(md_lines):
        _code ^= _ln.startswith("```")
        if _code:
            continue
        _ln = re.sub(r"https?://\S+|\S*/\S*\.\w+", " ", _printed_part(_li))
        for _m in re.finditer(r"(?<![A-Za-z\\])([A-Za-z]{3,}?)(?=[A-Z_^{\d]|(?![A-Za-z]))", _ln):
            _word = re.match(r"[A-Za-z]+", _ln[_m.start():]).group(0)
            # a word that starts with a command's name (\\Ring, RingBell) is the paper's own when the page prints it whole
            if _m.group(1) in _tex_names and (_word not in _pdf_flat if _word != _m.group(1) else _word.lower() not in _pdf_letters):
                _leaks.append((_li + 1, _m.group(1), _ln[max(0, _m.start() - 30):_m.end() + 30].strip()))
    report.append(f"- LaTeX command names left in the text: {len(_leaks)}")
    report += [f"  - L{n}: {code(name)} in {code(near)}" for n, name, near in _leaks[:20]]
    if _leaks:
        failures.append("LaTeX left in the text")

# ---------- 2. numbers ----------
report += ["", "## 2. Numbers", ""]
pdf_n = unicodedata.normalize("NFKC", pdf)
pdf_nums = Counter(re.findall(r"\d+(?:\.\d+)?", pdf_n))
out_n = unicodedata.normalize("NFKC", md + sidecars)     # both sides: superscript digits (10⁻¹³⁵) are digits
_joined = re.sub(r"(\d)\^\{?(\d+)", r"\1\2", out_n)        # 10^{18} prints as 1018
md_nums = set(re.findall(r"\d+(?:\.\d+)?", out_n)) | set(re.findall(r"\d+", out_n)) | set(re.findall(r"\d+(?:\.\d+)?|\d+", _joined)) | set(re.findall(r"\d+", _joined))     # 0.94^{31} (a note) too
# a range whose dash the PDF does not store: 17–39 extracts as 1739
md_nums |= {a + b for a, b in re.findall(r"(\d+)[–—](\d+)", out_n)}
# the mark of a note stands glued to a number before it: 2010[^1] prints as 20101
noted = set(with_marks(re.findall(r"(\d+(?:\.\d+)?)\[\^(\d+)\]", out_n), pdf_nums))
noted |= {a + b for a, b in re.findall(r"(\d+\.\d+) ?([01])(?![\d.])", out_n)}          # 0.5 before a vector of ones: 0.51
noted |= {re.sub(r"\s", "", x) for x in re.findall(r"(?<![\d.])\d{1,3}(?:[ \u2009\u202f\u00a0]\d{3})+(?!\d)", out_n)}         # 39 872 with a thin space, which a text layer can leave out
md_nums |= noted
miss = sorted((n for n in pdf_nums if n not in md_nums), key=lambda s: (len(s), s))
# Signed negative numbers: flipping -12.5 to +12.5 must be caught even though "12.5" is in md_nums
_neg_rx = re.compile(r"(?:^|[\s(\[=<>≤≥≈~±,;:])([-−]\d+(?:\.\d+)?)")
pdf_negs = {n for m in _neg_rx.finditer(pdf_n) if float(n := m.group(1).replace("−", "-")) != 0.0}
out_neg_norm = re.sub(r"-\s+(\d)", r"-\1", out_n.replace("−", "-").replace("–", "-"))
md_negs = set(re.findall(r"-\d+(?:\.\d+)?", out_neg_norm)) | {f"-{n}" for n in re.findall(r"-\s*\(+(\d+(?:\.\d+)?)", out_neg_norm)} | set(re.findall(r"-\d+", re.sub(r"(\d)\^\{?(\d+)", r"\1\2", out_neg_norm)))       # -2^{53} prints as -253
miss_neg = sorted(n for n in pdf_negs if n not in md_negs)
report.append(f"- distinct numeric tokens in PDF: {len(pdf_nums)}; missing from output: {len(miss)}; signed negatives: {len(pdf_negs)} (missing sign: {len(miss_neg)})")
if miss:
    failures.append("missing numbers")
if miss_neg:
    failures.append("missing signed numbers")
for n in miss:
    ctx = re.search(r".{0,50}(?<![\d.])" + re.escape(n) + r"(?![\d.]).{0,50}", pdf_n.replace("\n", " "))
    report.append(f"  - `{n}` — context: {code(ctx.group(0) if ctx else '?')}")
for n in miss_neg[:20]:
    report.append(f"  - signed `{n}` missing minus sign in output")
# Sidecar consistency: agent/data/fig*.json must match out/figures/fig*.json
_sidecar_bad = []
if (P / "agent/data").is_dir():
    for _adf in sorted((P / "agent/data").glob("*.json")):
        _odf = O / "figures" / _adf.name
        if not _odf.exists() or _odf.read_text() != _adf.read_text():
            _sidecar_bad.append(f"out/figures/{_adf.name} missing or out of sync with agent/data/{_adf.name}")
if _sidecar_bad:
    report += [f"- sidecar consistency: FAIL ({len(_sidecar_bad)})"] + [f"  - {b}" for b in _sidecar_bad]
    failures.append("sidecar consistency")

# Table CSV <-> Markdown numeric and signed-negative multiplicity parity (catches dropped duplicates and per-cell sign flips)
_tbl_mult_bad = []
if (O / "tables").is_dir() and (O / "parts").is_dir():
    for _tcsv in sorted((O / "tables").glob("*.csv")):
        _tpart = O / "parts" / f"{_tcsv.stem}.md"
        if not _tpart.exists():
            continue
        _cnorm = unicodedata.normalize("NFKC", _tcsv.read_text(errors="ignore")).replace("−", "-")
        _pnorm = unicodedata.normalize("NFKC", _tpart.read_text(errors="ignore")).replace("−", "-")
        _c_nums = Counter(re.findall(r"\d+(?:\.\d+)?", _cnorm))
        _p_nums = Counter(re.findall(r"\d+(?:\.\d+)?", _pnorm))
        _c_negs = Counter(re.findall(r"-\d+(?:\.\d+)?", re.sub(r"-[ \t]+(\d)", r"-\1", _cnorm)))
        _p_negs = Counter(re.findall(r"-\d+(?:\.\d+)?", re.sub(r"-[ \t]+(\d)", r"-\1", _pnorm)))
        _miss_cnt = {k: v - _p_nums[k] for k, v in _c_nums.items() if _p_nums[k] < v}
        _miss_ncnt = {k: v - _p_negs[k] for k, v in _c_negs.items() if _p_negs[k] < v}
        if _miss_cnt or _miss_ncnt:
            _tbl_mult_bad.append(
                f"{_tcsv.name} vs parts/{_tpart.name}: missing counts={dict(list(_miss_cnt.items())[:6])}"
                + (f", missing signed counts={dict(list(_miss_ncnt.items())[:6])}" if _miss_ncnt else "")
            )
if _tbl_mult_bad:
    report += [f"- table CSV/Markdown number multiplicity: FAIL ({len(_tbl_mult_bad)})"] + [f"  - {b}" for b in _tbl_mult_bad[:20]]
    failures.append("table number multiplicity")
else:
    report.append("- table CSV/Markdown number multiplicity: OK")
OCR_SOURCE = bool(man.get("ocr")) or scan.is_scan(_doc)
_tbl_lines, _tbl_fail, _tbl_warn = tablecheck.run(O, man, _doc, ocr=OCR_SOURCE)
report += _tbl_lines
failures += _tbl_fail
_tbl_words = []
for _t in man["tables"]:
    _af = P / "agent/tables" / f"{_t['id']}.md"
    if not _af.exists():
        continue
    if not _t.get("needs_agent"):
        _tbl_words.append(f"agent/tables/{_af.name} is not used: the PDF's own cells are published for {_t['id']}")
        continue
    _rows = scan.table_rows(_af.read_text()) or []
    _bag = lambda text: Counter(re.findall(r"[^\W_]+(?:\.\d+)?|[-+±]", unicodedata.normalize("NFKC", text).replace("−", "-").replace("–", "-").replace("—", "-").lower()))
    _have, _print = _bag(" ".join(c for r in _rows for c in r)), _bag(_t.get("source_text", ""))
    _added, _lost = dict(_have - _print), dict(_print - _have)
    if OCR_SOURCE:
        report.append(f"- {_t['id']}, read from the page image: {sum(_have.values())} words, numbers and signs; "
                      f"{sum(_added.values())} differ from the OCR text (`ocr_repairs.json`): {' '.join(_added)[:400] or 'none'}")
    elif _added or any(k not in "-+±" for k in _lost):
        _tbl_words.append(f"{_t['id']}: its words are not the ones the PDF prints there; added {dict(list(_added.items())[:8])}, "
                          f"missing {dict(list(_lost.items())[:8])}")
if _tbl_words:
    report += [f"- agent-arranged tables: FAIL ({len(_tbl_words)})"] + [f"  - {b}" for b in _tbl_words]
    failures.append("agent table words")
_agent_problems = json.loads((P / "work/agent_problems.json").read_text()) if (P / "work/agent_problems.json").exists() else []
if _agent_problems:
    report += [f"- agent files that could not be applied: FAIL ({len(_agent_problems)})"] + [f"  - {b}" for b in _agent_problems]
    failures.append("agent files not applied")
_no_figure = raster_chart.files_without_figure(P, man)
if _no_figure:
    report += [f"- chart files of figures that this conversion does not have: FAIL ({len(_no_figure)}); the LaTeX and the PDF route name figures "
               f"differently. If the route changed by accident, repair the LaTeX build; otherwise delete these files and convert again"] + [
        f"  - `work/charts/{name}_raster.json` is about {fid}" for name, fid in _no_figure.items()]
    failures.append("chart files without a figure")
if man.get("figure_file_problems"):
    report += ["- figure files that were not used: FAIL; the LaTeX names one that leads out of the source folder, or none exactly of several that "
               "differ only in the case of letters"] + [
        f"  - {b}" for b in man["figure_file_problems"]]
    failures.append("figure files")
if man.get("missing_figures"):
    report += [f"- figures that LaTeX was asked to place and that are not in the compiled paper: FAIL ({len(man['missing_figures'])})"] + [
        f"  - {b}" for b in man["missing_figures"]]
    failures.append("figures missing from the build")
if OCR_SOURCE and man.get("scan"):
    _rep_lines, _rep_bad = scan.check_repairs(P, md, published)
    report += ["", "### Repairs read from the page images", ""] + _rep_lines
    if _rep_bad:
        failures.append("scan repairs")
md = published

report += ["", "## 3. Structure", ""]
eq_code = "\n".join(re.findall(r"```text\n(.*?)```", md, re.S))
eq_numbers = {n for e in man["equations"] for n in (e.get("numbers") or ([e["number"]] if e["number"] else []))}
checks = {
    # numbers as printed: 3, S2, 2a, B.1, A1, 1.4, IV, or a \tag name
    "figures": (len(re.findall(r"^\*\*Figure (?:[\w.]+?|\(unnumbered\))\.\*\*", md, re.M)), len(man["figures"])),
    "tables": (len(re.findall(r"^\*\*Table (?:[\w.]+?(?:, part \w+)?|\(unnumbered\))\.\*\*", md, re.M)), len(man["tables"])),
    "numbered equations": (sum(1 for n in eq_numbers if re.search(r" \(" + re.escape(n) + r"\)\s*$", eq_code, re.M)),
                           len(eq_numbers)),
    "unnumbered equations": (len(set(re.findall(r"(?m)^\s*\*\*Unnumbered equation \((eq\d+)\)", md))
                                 & {e["id"] for e in man["equations"] if not e["number"]}),
                             sum(1 for e in man["equations"] if not e["number"])),
    "prompts": (md.count("(verbatim from the paper)"), len(man["prompts"])),
    "references": (len(re.findall(r"^- \*\*\[", md, re.M)), len(man["bibliography"])),
}
for k, (got, want) in checks.items():
    ok = got == want
    report.append(f"- {k}: {got}/{want} {'OK' if ok else 'MISMATCH'}")
    if not ok:
        failures.append(k)
_md_nonblank = [l.strip() for l in md.split("\n") if l.strip()]
_md_at = defaultdict(list)
for _i, _l in enumerate(_md_nonblank):
    _md_at[_l].append(_i)


def _agent_text_published(path):
    """The agent file's lines form one block of paper.md; the header may have automatic lines between its own."""
    want = [l.strip() for l in as_published(path.read_text()).splitlines() if l.strip()]
    if not want or any(_md_nonblank[i:i + len(want)] == want for i in _md_at[want[0]]):
        return True
    rest = iter(_md_nonblank)
    return path.name == "header.md" and all(l in rest for l in want)


_ag_files = [P / "agent/header.md", P / "agent/overview.md"]
_ag_files += [P / f"agent/equations/{e['id']}.md" for e in man["equations"]]
_ag_files += sorted((P / "agent/figures").glob("*.md"))
_ag_files += [P / f"agent/tables/{t['id']}.md" for t in man["tables"] if t.get("needs_agent")]
_ag_files = [f for f in _ag_files if f.exists()]
_ag_bad = [str(f.relative_to(P)) for f in _ag_files if not _agent_text_published(f)]
report.append(f"- agent-written files published word for word in paper.md: {len(_ag_files) - len(_ag_bad)}/{len(_ag_files)} "
              + ("OK" if not _ag_bad else f"FAIL {_ag_bad[:10]}"))
if _ag_bad:
    failures.append("agent text differs from paper.md")
if man.get("citations") and not man["bibliography"]:
    # 0 = 0 above: a bibliography format the parser does not know yields no entries at all
    report.append(f"- bibliography: the text cites {len(man['citations'])} keys but no reference entry was parsed: FAIL")
    failures.append("no reference entries parsed")
# code blocks blanked line for line, so match positions keep paper.md's line numbers
body_no_code = re.sub(r"```.*?```", lambda m: "\n" * m.group().count("\n"), md, flags=re.S)
# Commands literally printed in the PDF (e.g., dataset excerpts quoting LaTeX or \n escapes) are content, not converter debris
_latex_cmd_matches = [m for m in re.finditer(r"\\[A-Za-z]{2,}", body_no_code) if m.group() not in pdf and m.group() not in re.sub(r"\\\s(?=[A-Za-z])", r"\\", pdf)]
leftovers = {"placeholders": re.findall(r"ZZ[A-Z]+\d*ZZ", md), "latex commands": [m.group() for m in _latex_cmd_matches],
             # a paper can print "??" itself; more of them than the PDF prints are ours
             "unresolved refs": (lambda ours: ours if len(ours) > len(re.findall(r"\?\?+", pdf)) or "UNRESOLVED" in ours else [])(re.findall(r"\?\?+|UNRESOLVED", md)),
             # converter debris: pandoc's empty-group separator, symbol names left as words in superscripts
             "html comments": re.findall(r"<!--.*?-->", body_no_code, re.S),
             # (a letter drawn raised in a figure is listed as ^{S}, so those lists are left out)
             "symbol names as superscripts": re.findall(
                 r"\^\{\\?(?:dag|ddag|dagger|ddagger|circ|prime|star|ast|S|P)\}",
                 "\n".join(l for l, listed in zip(body_no_code.split("\n"), _listed_line) if not listed))}


def where(pos):
    """paper.md line of a position and the heading or object it sits under (explanation bullets are scanned too)."""
    head = re.findall(r"(?m)^(?:#+ .+|\*\*(?:Figure|Table|Eq\.|Unnumbered equation)[^*]*\*\*)", md[:pos])
    return f"line {md.count(chr(10), 0, pos) + 1}" + (f", under {head[-1].strip('#* ')[:60]}" if head else "")


for k, v in leftovers.items():
    report.append(f"- leftover {k}: {len(v)} {sorted(set(v))[:15]}")
    if k == "latex commands" and v:
        report += [f"  - `{m.group()}` ({where(m.start())})" for m in _latex_cmd_matches[:20]]
    if v:
        failures.append(k)


def _markdown_failure(failure, message=None, body=None, *, pending=False):
    """Only a completed read with real findings can include the rejected report as fenced text."""
    names = plain_words.markdown_names(failures, _markdown_kinds) if body is None else dict.fromkeys(failures)
    if pending:
        names[guard.CHECKS_PENDING] = None
    names[failure] = None
    summary = plain_words.markdown_failure(names, message or failure, tot, exact_share * 100, acc * 100,
                                           findings=_markdown_kinds.total() if body is None or _markdown_kinds else None)
    final = summary if body is None else summary + "\n## Report as text\n\n" + fence(body) + "\n"
    (O / "validation_report.md").write_text(final)
    if pending:
        return
    print(summary)
    print("failures:", list(map(plain_words.failure_label, names)))
    sys.exit(guard.STOPPED if body is None else 1)


# pandoc reads the finished files: nothing in them may work as HTML or as a link that we did not write
_works, _markdown_stop = [], None
for name in ("paper.md", "paper.slim.md", "source_comments.md"):
    try:
        if not (O / name).exists():
            continue
        findings, _markdown_stop = judge.check(name, (O / name).read_text(), LINKS)
    except (OSError, UnicodeError):
        _markdown_stop = f"{judge.INCOMPLETE}{name} because the file could not be read"
        break
    _works.append((name, findings))
    if _markdown_stop:
        break
_markdown_kinds = Counter((name, what) for name, w in _works for what, _ in (w or ()))
if _markdown_kinds:
    failures.append("HTML or links from the paper")
if _markdown_stop:
    # Keep the known stop even if a later, unrelated check crashes. Replace this summary when those checks finish.
    _markdown_failure(_markdown_stop, pending=True)
elif any(w is None for _, w in _works):
    report.append("- HTML and links in the finished files: not checked, because pandoc is not installed")
else:
    report.append(f"- {plain_words.PANDOC_COUNT}: {_markdown_kinds.total()} {'FAIL' if _markdown_kinds else 'OK'}")
    report += [f"  - {name}: {what}: {code(t[:200])}" for name, w in _works for what, t in w[:10]]
cited = set(re.findall(r"\(([^()]*?\d{4}[a-z]?)\)", md))
labels = {b["label"] for b in man["bibliography"]}
used = {l for l in labels if l in md}
report.append(f"- bibliography entries cited in text: {len(used)}/{len(labels)}")

# ---------- 3b. slim view and index ----------
report += ["", "## 3b. Slim view and index", ""]
slim_f, idx_f = O / "paper.slim.md", O / "index.json"
idx = {}
if slim_f.exists() and idx_f.exists():
    try:
        slim = slim_f.read_text()
        expanded = re.sub(r"(?m)^> \*\*Slim view:\*\* .*?→ `(parts/[\w.]+\.md)`.*$",
                          lambda m: (O / m.group(1)).read_text().rstrip("\n"), slim)
        same = expanded == md
    except (OSError, UnicodeError) as ex:
        if not _markdown_stop:
            raise
        same = False
        failures.append("missing slim view part" if isinstance(ex, FileNotFoundError) else "could not read paper.slim.md or one of its parts")
    report.append(f"- expanding every pointer in paper.slim.md reproduces paper.md exactly: {'OK' if same else 'FAIL'}")
    if not same:
        failures.append("slim view expansion")
    idx = json.loads(idx_f.read_text())
    lines = md.split("\n")
    bad = [s["title"] for s in idx["sections"] if not lines[s["line_start"] - 1].lstrip("#").strip() == s["title"]]
    bad += [f"{o['kind']} {o['number'] or o.get('id')}" for o in idx["objects"]
            if not re.match(r"\s*\*\*(Figure|Table|Eq\.) \(?" + re.escape(o["number"]) + r"(?!\w|\.\w)" if o["number"]
                            else r"\*\*Unnumbered equation \(" + str(o.get("id")) + r"\)", lines[o["line_start"] - 1])]
    bad += [f"byte range of {s['title']}" for s in idx["sections"]
            if md.encode()[s["byte_start"]:s["byte_end"]].decode(errors="replace").split("\n")[0].lstrip("#").strip() != s["title"]]
    kinds = Counter(o["kind"] for o in idx["objects"])
    want = {"figure": sum(1 for f in man["figures"] if f["number"]),
            "table": sum(1 for t in man["tables"] if t["number"] and not t.get("part")),
            "equation": len(man["equations"])}
    bad += [f"index lists {kinds[k]} {k}s, paper has {n}" for k, n in want.items() if kinds[k] != n]
    report.append(f"- index.json: {len(idx['sections'])} sections, {len(idx['objects'])} objects; "
                  f"ranges that do not start at their heading/object: {len(bad)}" + (f" {bad}" if bad else ""))
    report.append(f"- tokens ({idx['tokenizer']}): paper.md {idx['files']['paper.md']['tokens']}, "
                  f"paper.slim.md {idx['files']['paper.slim.md']['tokens']}")
    if bad:
        failures.append("index ranges")
else:
    report.append("- paper.slim.md / index.json missing")
    failures.append("slim view / index missing")
mrep, mfail = meaning.run(P, O, man, proposal_checks)
failures += mfail

report += ["", "## 4. Claim re-computation", ""]
cf = P / "agent/claims.json"


def _resolve_table_csv(table_spec):
    tdir = (O / "tables").resolve()
    if not tdir.is_dir():
        raise ValueError("no out/tables directory")
    if isinstance(table_spec, int):
        cands = [f"table{table_spec:02d}.csv", f"table{table_spec}.csv"]
    else:
        s = str(table_spec).strip()
        if "/" in s or "\\" in s or ".." in s:
            raise ValueError(f"unsafe table identifier {s!r}")
        cands = [s if s.endswith(".csv") else f"{s}.csv"]
        if not s.startswith("table") and s.isdigit():
            cands.append(f"table{int(s):02d}.csv")
    for name in cands:
        p = (tdir / name).resolve()
        if p.is_relative_to(tdir) and p.is_file():
            return p
    raise ValueError(f"table CSV not found for {table_spec!r}")


def _parse_cell_float(raw):
    s = unicodedata.normalize("NFKC", str(raw)).replace("−", "-").replace("–", "-")
    s = re.sub(r"[*_`]", "", s).strip()
    # Strip trailing ± uncertainty before extracting primary number
    s = re.split(r"±|\+/-", s)[0].strip()
    s = re.sub(r"^-\s+(?=[\d.])", "-", s)      # a sign set apart to align a column: "− 25"
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", s)
    if not m:
        raise ValueError(f"no numeric value in cell {raw!r}")
    return float(m.group(0).replace(",", ""))


def _load_table_rows(table_spec):
    p = _resolve_table_csv(table_spec)
    with open(p, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        raise ValueError(f"empty CSV {p.name}")
    return rows


def _pick(names, spec, what):
    """Index of the one name that is spec, else is spec ignoring case ("M_t" and "m_t" are two columns), else holds it."""
    q = str(spec).strip()
    for same in (lambda n: n == q, lambda n: n.lower() == q.lower(), lambda n: q.lower() in n.lower()):
        hits = [i for i, n in enumerate(names) if same(n.strip())]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f"{what} {spec!r} is ambiguous: {[names[i] for i in hits][:6]}; give its number instead")
    raise ValueError(f"{what} {spec!r} not found in {[n for n in names][:30]}")


def _col_index(headers, col_spec):
    if isinstance(col_spec, int):
        if col_spec < 1 or col_spec > len(headers):
            raise ValueError(f"column index {col_spec} out of range 1..{len(headers)}")
        return col_spec - 1
    return _pick(headers, col_spec, "column")


def _claim_cell(table_spec, row_spec, col_spec):
    """Read one numeric cell from out/tables/<table_spec>.csv (1-based row/col or label/header match)."""
    rows = _load_table_rows(table_spec)
    headers, body = rows[0], [r for r in rows[1:] if r]
    ci = _col_index(headers, col_spec)
    if isinstance(row_spec, int):
        if row_spec < 1 or row_spec > len(body):
            raise ValueError(f"row index {row_spec} out of range 1..{len(body)}")
        return _parse_cell_float(body[row_spec - 1][ci])
    return _parse_cell_float(body[_pick([r[0] for r in body], row_spec, "row")][ci])


def _claim_col(table_spec, col_spec):
    """Read all numeric values from one column of out/tables/<table_spec>.csv."""
    rows = _load_table_rows(table_spec)
    headers, body = rows[0], rows[1:]
    ci = _col_index(headers, col_spec)
    vals = []
    for r in body:
        if ci < len(r):
            try:
                vals.append(_parse_cell_float(r[ci]))
            except ValueError:
                continue
    return vals


_TABLE_FNS = {"cell": _claim_cell, "col": _claim_col}
SAFE = {"abs": abs, "min": min, "max": max, "round": round, "sum": sum, "sqrt": math.sqrt,
        "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp, "len": len}
_AST_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
_AST_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_AST_CMP = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


def _eval_claim_expr(expr, table_fns=None):
    """Evaluate a pure arithmetic/comparison claim expression via AST (with optional confined live table cell()/col() reads)."""
    tree = ast.parse(str(expr), mode="eval")
    tfns = table_fns or {}

    def _ev(node, env, allow_str=False):
        if isinstance(node, ast.Expression):
            return _ev(node.body, env)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, bool)):
                return node.value
            if allow_str and isinstance(node.value, str):
                return node.value
            raise ValueError(f"unsupported constant type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if node.id in env:
                return env[node.id]
            raise ValueError(f"unknown name {node.id!r}")
        if isinstance(node, ast.UnaryOp) and type(node.op) in _AST_UN:
            return _AST_UN[type(node.op)](_ev(node.operand, env))
        if isinstance(node, ast.BinOp):
            left, right = _ev(node.left, env), _ev(node.right, env)
            if isinstance(node.op, ast.Pow):
                if abs(float(right)) > 1000:
                    raise ValueError(f"exponent too large: {right}")
                return left ** right
            if type(node.op) in _AST_BIN:
                return _AST_BIN[type(node.op)](left, right)
        if isinstance(node, ast.Compare):
            left = _ev(node.left, env)
            for op, comp in zip(node.ops, node.comparators):
                if type(op) not in _AST_CMP:
                    raise ValueError(f"unsupported comparison: {type(op).__name__}")
                right = _ev(comp, env)
                if not _AST_CMP[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, (ast.List, ast.Tuple)):
            vals = [_ev(e, env) for e in node.elts]
            return vals if isinstance(node, ast.List) else tuple(vals)
        if isinstance(node, ast.ListComp) and len(node.generators) == 1:
            gen = node.generators[0]
            if not isinstance(gen.target, ast.Name):
                raise ValueError("unsupported comprehension target")
            seq = _ev(gen.iter, env)
            if not isinstance(seq, (list, tuple)) or len(seq) > 10000:
                raise ValueError("comprehension iterable must be a bounded list/tuple")
            out = []
            for item in seq:
                sub = dict(env)
                sub[gen.target.id] = item
                if all(_ev(cond, sub) for cond in gen.ifs):
                    out.append(_ev(node.elt, sub))
            return out
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id in SAFE:
                return SAFE[node.func.id](*(_ev(a, env) for a in node.args))
            if node.func.id in tfns:
                return tfns[node.func.id](*(_ev(a, env, allow_str=True) for a in node.args))
        raise ValueError(f"unsupported syntax: {type(node).__name__}")

    return _ev(tree, {})


OPS_ = {"==": None, "<": float.__lt__, ">": float.__gt__, "<=": float.__le__, ">=": float.__ge__}
_claim_recomputed_vals = []
_live_cell_claims = 0
_total_claims = 0
if not cf.exists():
    if man.get("tables") and (P / "agent/overview.md").exists():
        report.append("- FAIL: paper has extracted tables but `agent/claims.json` is missing")
        failures.append("missing claims.json")
    else:
        report.append("- none (no `agent/claims.json`)")
else:
    try:
        _claims_data = json.loads(cf.read_text())
        if not isinstance(_claims_data, list):
            raise ValueError("agent/claims.json must be a JSON array of claim objects")
    except Exception as ex:
        report.append(f"- ERROR claims.json — {type(ex).__name__}: {ex}")
        failures.append("claims")
        _claims_data = []
    for _ci, c in enumerate(_claims_data):
        _total_claims += 1
        if not isinstance(c, dict):
            report.append(f"- ERROR claims[{_ci}] — expected JSON object, got {type(c).__name__}")
            failures.append("claims"); continue
        _missing = [k for k in ("claim", "stated", "expr") if k not in c]
        if _missing:
            report.append(
                f"- ERROR claims[{_ci}] — missing required key(s) {_missing} "
                '(expected schema: {"claim": str, "where": str, "stated": number|list, "expr": str|list, "op": "==", "tol": 0.005})'
            )
            failures.append("claims"); continue
        _claim_name = str(c["claim"])
        _claim_where = str(c.get("where", ""))
        _expr_s = " ".join(str(x) for x in c["expr"]) if isinstance(c["expr"], list) else str(c["expr"])
        if re.search(r"\b(?:cell|col)\s*\(", _expr_s):
            _live_cell_claims += 1
        # a claim may state several values ("27.6 vs 25.1"): stated is then a list, paired with a list of expressions
        # (or one expression returning a list); op and tol are one value or one per stated value
        many = isinstance(c["stated"], list)
        stated = c["stated"] if many else [c["stated"]]
        try:
            stated_f = [float(s) for s in stated]
            if isinstance(c["expr"], list):
                vals = [float(_eval_claim_expr(e, _TABLE_FNS)) for e in c["expr"]]
            else:
                v = _eval_claim_expr(c["expr"], _TABLE_FNS)
                vals = [float(x) for x in v] if many and isinstance(v, (list, tuple)) else [float(v)]
            if len(vals) != len(stated_f):
                raise ValueError(f"{len(vals)} recomputed values for {len(stated_f)} stated values")
            each = lambda key, dflt: (c[key] if isinstance(c.get(key), list) else [c.get(key, dflt)] * len(stated_f))
            ops, tols = each("op", "=="), [float(x) for x in each("tol", 0.005)]
            if len(ops) != len(stated_f) or len(tols) != len(stated_f):
                raise ValueError("op/tol list length must match stated list length")
            for o in ops:
                if o not in OPS_:
                    raise ValueError(f"unsupported op {o!r}")
        except Exception as ex:
            report.append(f"- ERROR {_claim_name} — `{c['expr']}`: {type(ex).__name__}: {ex}")
            failures.append("claims"); continue
        _claim_recomputed_vals.extend(vals)
        _claim_recomputed_vals.extend(stated_f)
        holds = all(abs(v - s) <= t if o == "==" else OPS_[o](v, s) for v, s, o, t in zip(vals, stated_f, ops, tols))
        if c.get("expect", "match") == "mismatch":   # a known inconsistency in the paper, written up in overview.md
            tag = "PAPER" if not holds else "STALE"
        else:
            tag = "OK" if holds else "DIFF"
        st = ", ".join(f"{o if o != '==' else ''}{s}" for s, o in zip(stated, ops))
        rc = ", ".join(f"{v:.4f}" for v in vals)
        report.append(f"- {tag} {_claim_name} — stated {f'[{st}]' if many else st}, recomputed {f'[{rc}]' if many else rc} ({_claim_where})")
        if tag in ("DIFF", "STALE"):
            failures.append("claims")
    if _total_claims:
        report.append(f"- live table-cell claims (`cell()`/`col()`): {_live_cell_claims}/{_total_claims}")

# ---------- 4b. numbers the agent wrote ----------
_num_rep, _num_warn = agentnums.run(P, man, evidence, _claim_recomputed_vals, _doc)
report += _num_rep

# ---------- 4c. destinations named in saved notes ----------
_ref_rep, _ref_fail = noterefs.run(P, man, published, raw_texts, LINKS)
report += _ref_rep
failures += _ref_fail

report += mrep
_cv_rep, _cv_fail = chart_values.report(P, O, man)
report += _cv_rep
failures += _cv_fail
warnings = list(meaning.WARNINGS) + _tbl_warn
if drawings_unread:
    warnings.append(f"the words drawn in {', '.join(drawings_unread[:8])} could not be compared with the drawing, because its file is not there")
if title_from_metadata:
    warnings.append(f"the title in paper.md comes from arXiv's data, and the PDF does not print it like this: {code(' '.join(_title_words))}")
_stopped = json.loads((P / "work/stage_errors.json").read_text()) if (P / "work/stage_errors.json").exists() else []
if _stopped:
    report += ["", "## 5. Stages that stopped", ""] + [f"- stage {e['stage']}: {code(e['error'])}" for e in _stopped]
    failures.append("chart stage stopped")
warnings += _num_warn
_hidden = scan.hidden_text_pages(_doc)
if _hidden and not OCR_SOURCE:
    warnings.insert(0, f"the text of page{'' if len(_hidden) == 1 else 's'} {', '.join(map(str, _hidden[:20]))} is an OCR layer over a "
                       f"page image: nothing checks it against the printed page")
if (P / "work/ocr_prepass.json").exists():
    _ocd = json.loads((P / "work/ocr_prepass.json").read_text())
    if _ocd.get("ran"):
        _wb = _ocd.get("words_before", 0)
        _prefix = (f"PDF was re-OCRed from scan images ({_wb} embedded words across {_ocd.get('pages', 0)} pages)"
                   if _wb >= 25 * max(1, _ocd.get("pages", 1))
                   else f"PDF had no embedded text layer ({_wb} words across {_ocd.get('pages', 0)} pages)")
        warnings.insert(0, f"{_prefix}; ran Tesseract OCR pre-pass ({_ocd.get('words_after', 0)} words; "
                           f"searchable copy at {_ocd.get('ocr_pdf', 'work/ocr.pdf')}, raw/paper.pdf untouched)")
if man.get("route") == "pdf" and (P / "work/tex_fallback.json").exists():
    _fbd = json.loads((P / "work/tex_fallback.json").read_text())
    warnings.insert(0, f"TeX stage {_fbd.get('stage', '1b build TeX')!r} failed; fell back automatically to the PDF route "
                       f"({_fbd.get('error') or 'see ' + _fbd.get('log', 'the output of that stage')})")
if man.get("missing_from_tex"):
    warnings.insert(0, man["missing_from_tex"])
if man.get("latex_error"):
    warnings.append(f"the paper's LaTeX has an error, and the build went on after it, as arXiv's does: {code(man['latex_error'])}")
if man.get("pstricks"):
    warnings.append(man["pstricks"])
if man.get("labels_without_page"):
    warnings.append(labels_said(man["labels_without_page"]))
mf = P / "work/missing_agent_files.json"
if mf.exists() and json.loads(mf.read_text()):
    warnings.insert(0, f"agent files not written yet: {json.loads(mf.read_text())} (the run can pass without them, "
                       f"but the extraction is not finished; see the README's agent-file table)")
failures[:] = dict.fromkeys(failures)          # two checks can find the same kind of error; the name stands once
if _markdown_stop:
    _markdown_failure(_markdown_stop)
VERDICT = "FAIL" if failures else "SCAN" if OCR_SOURCE else "PASS"
head = [f"**Verdict: {VERDICT}**" + {
    "FAIL": f" (failures: {', '.join(failures)})",
    "SCAN": " (the text was read by OCR from page images. Every check below that can fail the run passed, but they compare "
            "paper.md with the OCR text, not with the printed page, so this is not a PASS)",
    "PASS": " (every check below that can fail the run passed)"}[VERDICT], ""]
_page_of = lambda n: next((p for p, t in enumerate(pages, 1) if re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", unicodedata.normalize("NFKC", t))), None)


def _lost(p, run, left, before):
    """(page, its missing words in order, the stretch from the first to the last of them as printed, the words before that stretch)."""
    toks, need = run.split(), Counter(left)
    at = []
    for k, w in enumerate(toks):
        if need[w] > 0:
            need[w] -= 1
            at.append(k)
    a, b = (at[0], at[-1] + 1) if at else (0, len(toks))
    return p, [toks[k] for k in at], plain_words.as_printed(toks[a:b], pages[p - 1]), plain_words.as_printed((before.split() + toks[:a])[-6:], pages[p - 1])


_fb = json.loads((P / "work/tex_fallback.json").read_text()) if man.get("route") == "pdf" and (P / "work/tex_fallback.json").exists() else {}
_fb_error = str(_fb.get("error") or "")
_axes_warning = plain_words.chart_warning(O, idx.get("objects", []))
head += plain_words.explain(
    VERDICT, failures, tot, [_lost(p, run, left, before) for p, run, left, before, _, _ in unaccounted],
    [(k, w if isinstance(next(iter(w.values()), None), int) else ["a", "paragraph"]) for k, w, _ in inserted_runs],
    [(k, name) for k, name, _ in (_leaks if (P / "raw/src").is_dir() else [])] + [(md[:m.start()].count("\n") + 1, m.group()) for m in _latex_cmd_matches],
    [(n, _page_of(n)) for n in miss + miss_neg], [l.strip()[2:] for l in _tbl_lines if l.startswith("  - ")] + _tbl_mult_bad, str(P),
    chart_warning=_axes_warning, warnings=warnings,
    no_figure_notes=sum(1 for f in (json.loads(mf.read_text()) if mf.exists() else []) if f.startswith("figures/")),
    install=man.get("missing_from_tex") or (_fb_error if "tlmgr" in _fb_error or "install" in _fb_error.lower() else None),
    fell_back=_fb_error or (f"stage {_fb['stage']} failed" if _fb else None), route=man.get("route") or "tex", unknown=published.count("⍰"),
    signs=sign_places + piece_signs, halves=len(_halves), other=number_places, order=[(p, n, x, y) for p, x, n, y in swapped] + in_place + piece_order, misplaced=piece_places + [(n, f"behind \"{a}\" the PDF prints \"{b} …\"") for n, a, b, c in moved_sentences] + [(n + 1, t) for n, t in misplaced])
report[2:2] = head
_one_line = lambda ls: "\n".join(" ".join(clean(l).split("\n")) for l in ls)          # a line break in a piece of the paper begins no line of ours
_final = harmless(_one_line(report) + "\n")
_live, _markdown_stop = judge.check("validation_report.md", _final, addresses=False)
if _markdown_stop:
    _markdown_kinds.update(("validation_report.md", what) for what, _ in _live)
    _markdown_failure(_markdown_stop)
if _live:
    # Quote the body as before, without the superseded verdict or its advice.
    _markdown_failure("HTML or links in the report",
                      f"Pandoc found {len(_live)} problem{'s' if len(_live) != 1 else ''} in validation_report.md. The first was {_live[0][0]}. Please report this error",
                      _final.split("\n", 2 + len(head))[-1])
(O / "validation_report.md").write_text(_final)
if os.environ.get(plain_words.RUN_SUMMARY) == "1":
    if _markdown_kinds and not any(what in ("HTML", "a link") for _, what in _markdown_kinds):
        # The command prints this route before it knows whether the PDF comparison will finish.
        failures = list(plain_words.markdown_names(failures, _markdown_kinds))
        head = [f"**Verdict: FAIL** (failures: {', '.join(failures)})", ""] + plain_words.warning_lines(warnings)
    elif _axes_warning:
        # The final summary will print the chart warning and next step. Keep the verdict and all other warnings here.
        head = head[:2] + plain_words.warning_lines(warnings)
print(harmless(_one_line(head)))
print("\n".join(l for l in report if re.match(r"- (PDF words|Exact 8-gram|Accounted for|Unaccounted)", l)))
print("failures:", failures)
sys.exit(1 if failures else 0)
