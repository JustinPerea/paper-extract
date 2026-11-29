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
import json, pathlib, re, sys, unicodedata
import pymupdf
import meaning
from pdftext import MATHFONT, footnote_marks
from texmath import tex_to_text
from collections import Counter, defaultdict

P = pathlib.Path(sys.argv[1]).resolve()
O = P / "out"
man = json.loads((P / "work/manifest.json").read_text())
md = (O / "paper.md").read_text()
PDF = P / man.get("text_pdf", "raw/paper.pdf")   # PDF route on a scan: the OCRed copy
EXCLUDE = [("arXiv identifier stamp in the page margin", r"arXiv:\d{4}\.\d{4,5}v\d+\s*\[[^\]\n]+\]\s*\d{1,2}\s+\w{3}\s+\d{4}")]
# a glyph the PDF maps to no character prints as ⍰ (glyphs.py); the word it touches cannot be checked, so word pieces
# joined to one are taken out on both sides and counted
UNKNOWN_WORD = re.compile(r"[\w⍰]*⍰[\w⍰]*")
UNKNOWN_RULE = "word pieces joined to a glyph the PDF maps to no character (⍰)"

# PyMuPDF rather than pdftotext: pdftotext always removes line-end hyphens (turning real compounds
# like free-form into "freeform") and merges side-by-side captions; PyMuPDF keeps both as printed.

_doc = pymupdf.open(PDF)
_marks = footnote_marks(_doc)
n_marks = sum(len(v) for v in _marks.values())
sidecars = " ".join(p.read_text() for p in (O / "tables").glob("*.csv"))
sidecars += " ".join(p.read_text() for p in (O / "figures").glob("*.json"))


def plain(t):
    """Drop accents, including the spacing accents PDF text uses (Guti´errez → Gutierrez)."""
    t = re.sub(r"[\u00b4\u00a8\u02c6\u02dc\u00af\u02d8\u02c7\u00b8\u02da]", "", t).replace("ı", "i")
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c))


SUB, SUP = r"(\{[^{}]*\}|\w+)", r"(\{[^{}]*\}|\(\w+\)|\w+)"
STACKED = re.compile(rf"\b(\w)(?:_{SUB}\^{SUP}|\^{SUP}_{SUB})")


def stack_parts(m):
    """(base, sub, sup) of a stacked script, whichever order it is written in."""
    sub, sup = (m.group(2), m.group(3)) if m.group(2) else (m.group(5), m.group(4))
    return m.group(1), sub.strip("{}"), sup.strip("{}")


def strip_md(t):
    """Make Markdown/Unicode math tokenize the way the PDF text layer renders it."""
    t = UNKNOWN_WORD.sub(" ", plain(t))
    t = re.sub(r"(\S)\[\^(\d+)\](?!:)", r"\1", t)               # footnote marks are dropped on both sides
    t = re.sub(r"(?m)^\[\^(\d+)\]:\s*", "", t)
    # raised citation and affiliation numbers after a word (dataset^{14}, changes^{16,17}): dropped like the PDF's
    # raised marks; after a one-letter base (n^{2}) it is math and stays
    t = re.sub(r"(?<=[A-Za-z]{3})\^\{[\d,–\-*†‡ ]+\}", "", t)
    t = re.sub(r"\b10\.\d{4,9}/\S+|https?://\S+", lambda m: m.group(0).replace("_", " "), t)  # DOIs/URLs: _ is not a subscript
    t = re.sub(r"Σ(?=(?:_(?:\{[^{}]*\}|\w+))?\^)", "P", t)     # an upper limit prints glued to the sum: Σ_{m=1}^{h_n} → "Phn m 1"
    t = re.sub(r"Σ", " P ", t)                                  # cmex summation glyph extracts as "P"
    # stacked scripts print superscript first: t_v^{err} → "terr v", y_v^{(b)} → "y(b) v"
    t = STACKED.sub(lambda m: "{0}{2} {1}".format(*(re.sub(r"[_^{}]", "", x) for x in stack_parts(m))), t)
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
overview = (P / "agent/overview.md").read_text().strip() if (P / "agent/overview.md").exists() else ""
evidence = md.replace(overview, "") if overview else md
transcriptions = sorted((P / "agent/figures").glob("*.md")) if (P / "agent/figures").is_dir() else []
for _tf in transcriptions:
    _body = _tf.read_text().strip("\n")
    if _body.strip():
        evidence = evidence.replace(_body, "\n" * _body.count("\n"))      # keeps paper.md line numbers
_h = evidence.find("\n## ")
# affiliation marks in the header (Xu¹, ¹Shanghai) are dropped like the PDF's raised marks
evidence = re.sub(r"(?<=\w)[¹²³⁴⁵⁶⁷⁸⁹⁰]+|[¹²³⁴⁵⁶⁷⁸⁹⁰]+(?=\w)", "", evidence[:_h]) + evidence[_h:]
evidence = re.sub(r"\*Explanation added during extraction \(not paper text\):\*\n(?:[ \t]*-.*\n|[ \t]+\S.*\n)*", "", evidence)
# "> **Extraction note:** ..." blockquotes (agent table notes, assembler notes) are extraction text too: a note that
# quotes a footnote must not stand in for the footnote
evidence = re.sub(r"(?m)^> \*\*Extraction note:\*\*.*\n(?:>.*\n)*", lambda m: "\n" * m.group(0).count("\n"), evidence)
md_lines = evidence.split("\n")
mw, ml = [], []          # paper.md tokens and the line each comes from
for _k, _line in enumerate(md_lines):
    _t = norm(strip_md(_line))
    mw += _t; ml += [_k] * len(_t)
vocab = set(mw)
word_count.update(mw)
md_flat = " ".join(re.sub(r"[^\w\s-]", " ", plain(evidence)).lower().split())
hyphen_count.update(f"{a}-{b}".lower() for a, b in re.findall(r"(\w+)-(\w+)", plain(evidence)))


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
            if y and should_join(plain(m.group(1)), y.group(0)):
                if k > 0:  # the next block itself is handled by the line-end rule in norm()
                    lines[-1] = lines[-1].rstrip()[:m.start()] + m.group(1) + y.group(0)
                    page_blocks[p2][b2][0] = first[y.end():]
                    joins.append(f"p{p + 1}: {m.group(1)}- … {y.group(0)} (p{p2 + 1})")
                break
    return joins


page_blocks = [[["".join(s["text"] for k, s in enumerate(l["spans"]) if (bi, li, k) not in _marks.get(pno, ()))
                 for li, l in enumerate(b["lines"])]
                for bi, b in enumerate(page.get_text("dict")["blocks"]) if b["type"] == 0]
               for pno, page in enumerate(_doc)]
split_joins = join_split_words(page_blocks)


def _url_join(m):
    """A URL broken across lines, unless the next line is something else (the next footnote's URL)."""
    joined = m.group(1) + m.group(2)
    return joined if all(w in vocab for w in re.findall(r"[a-z0-9]+", plain(joined).lower())) else m.group(0)


# PDF route: running headers/footers the layout model found, and table header rows printed again on a continuation
# page (given once in paper.md), are excluded; each is listed in the report
FURNITURE = {"repeated table header": "table header row repeated on a continuation page (listed in the report)"}
FURNITURE_DEFAULT = "page header/footer (layout model; listed in the report)"
furniture_seen = []
pages, excluded = [], Counter()
for pno, blocks in enumerate(page_blocks, 1):
    t = "".join("\n".join(lines) + "\n" for lines in blocks)
    for fu in (x for x in man.get("furniture", []) if x["page"] == pno):
        rx = r"\s*".join(re.escape(w) for w in re.findall(r"\S", re.sub(r"\[\^[^\]]*\]:?\s*", "", fu["text"])))
        # whole words only (a footer "7" is not the 7 in "37000"); footers are printed last, headers first
        hits = list(re.finditer(r"(?<![A-Za-z0-9])" + rx + r"(?![A-Za-z0-9])", t)) if rx else []
        hit = (hits[-1] if fu["kind"] == "page-footer" else hits[0]) if hits else None
        if hit:
            excluded[FURNITURE.get(fu["kind"], FURNITURE_DEFAULT)] += len(re.findall(r"[a-z0-9]+", hit.group(0).lower()))
            t = t[:hit.start()] + " " + t[hit.end():]
        furniture_seen.append((pno, fu["kind"], fu["text"], bool(hit)))
    t = re.sub(r"(?m)^\s*\d{1,3}\s*$", "", t)            # page numbers
    t = re.sub(r"(https?://\S+)\n(\S+)", _url_join, t)
    for m in UNKNOWN_WORD.finditer(t):
        excluded[UNKNOWN_RULE] += len(norm(m.group(0)))
    t = UNKNOWN_WORD.sub(" ", t)
    for name, rx in EXCLUDE:
        for m in re.finditer(rx, t):
            excluded[name] += len(re.findall(r"[a-z0-9]+", m.group(0).lower()))
        t = re.sub(rx, " ", t)
    pages.append(t)
pdf = "\n".join(pages)
pw, pg = [], []
for p, t in enumerate(pages, 1):
    toks = norm(t, vocab)
    pw += toks; pg += [p] * len(toks)
N = 8
gram_pos = defaultdict(list)
for i in range(len(mw) - N + 1):
    gram_pos[tuple(mw[i:i + N])].append(i)
status = [None] * len(pw)
for i in range(len(pw) - N + 1):
    if tuple(pw[i:i + N]) in gram_pos:
        for k in range(i, i + N):
            status[k] = "exact"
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


MATHCH = re.compile("[_^{}∈ℝℕℤΣ∑∏√×·∀∃≤≥≠→←↦∞∂∇⊤⊥\u0370-\u03ff\U0001d400-\U0001d7ff]")


def math_variants(a, b):
    """Other tokenizations of the inline math in the paper.md lines holding tokens [a, b): the PDF may print
    a script joined (rdmodel), split (w q i) or with no spaces (qiki). Only math spans are added."""
    if b <= a:
        return Counter()
    bag = Counter()
    for line in md_lines[ml[a]: ml[b - 1] + 1]:
        group, has = [], False
        for ch in line.split() + [None]:
            if ch is not None and (MATHCH.search(ch) or len(ch.strip(".,;:()")) <= 2):
                group.append(ch); has = has or bool(MATHCH.search(ch))
                continue
            if has:
                bag += both(" ".join(group))
            group, has = [], False
    return bag


def local_window(i, j):
    """Output tokens between the 8-grams that bracket PDF run [i, j)."""
    if i < N or j + N > len(pw):
        return None
    lefts = [s + N for s in gram_pos.get(tuple(pw[i - N:i]), [])]
    rights = gram_pos.get(tuple(pw[j:j + N]), [])
    cap = 6 * (j - i) + 600
    best = min(((r - l, l, r) for l in lefts for r in rights if 0 <= r - l <= cap), default=None)
    if not best:
        return None
    win = free_bag(best[1], best[2], i, j) | math_variants(best[1], best[2])
    for sup_first, sub_first in stacked:
        if not (sup_first - win):
            win |= win + sub_first
    return win


def split_window(i, j):
    """A run cut by a page, column or footnote break: its words continue the output right after the PDF
    text before it, and/or lead up to the output of the PDF text after it (footnotes sit at the end of
    paper.md). When those two contexts sit next to each other in paper.md, nothing was moved, so the run
    is missing text, not a break: None. Returns the bag of the two short stretches, or None."""
    lefts = [s + N for s in gram_pos.get(tuple(pw[i - N:i]), [])][:5] if i >= N else []
    rights = gram_pos.get(tuple(pw[j:j + N]), [])[:5] if j + N <= len(pw) else []
    cap = 6 * (j - i) + 600
    if any(0 <= r - l <= cap for l in lefts for r in rights) or not (lefts or rights):
        return None
    k = (j - i) + 20
    halves_l = [free_bag(l, l + k, i, j) | math_variants(l, min(l + k, len(mw))) for l in lefts] or [Counter()]
    halves_r = [free_bag(r - k, r, i, j) | math_variants(max(0, r - k), r) for r in rights] or [Counter()]
    need = Counter(pw[i:j])
    return min((a + b for a in halves_l for b in halves_r), key=lambda bag: sum((need - bag).values()))

def section(start, stops):
    lines = md.split("\n")
    a = next((k for k, l in enumerate(lines) if l.startswith(start)), None)
    if a is None:
        return ""
    # a figure or table ends at the next "**Figure N.**" / "**Table N.**" the assembler writes, not at an agent's
    # "**Figure N: title**" line inside a transcription
    obj = lambda l, s: re.match(r"\*\*(Figure|Table) [^*\n]*?\.\*\*", l) if s in ("**Figure ", "**Table ") else True
    b = next((k for k in range(a + 1, len(lines)) if any(lines[k].startswith(s) and obj(lines[k], s) for s in stops)),
             len(lines))
    return "\n".join(lines[a:b])


def both(t):
    """Scripts may extract joined (rv) or split (r v), and math prints no spaces (λ_u u_v → λuuv)."""
    return (Counter(norm(strip_md(t))) | Counter(norm(t)) | Counter(norm(re.sub(r"[ \t·]+", "", strip_md(t))))
            | Counter(norm(re.sub(r"[_^{}]", "", t))))                # QK^T → QKT, as the PDF prints it


def tex_tokens(tex):
    tex = re.sub(r"\\multi(?:column|row)\{[^}]*\}\{[^}]*\}", " ", tex)  # span and alignment arguments
    tex = re.sub(r"\\sum\b", " P ", tex)
    tex = re.sub(r"\\ell\b", "l", tex)                       # ℓ, which NFKC maps to l
    tex = re.sub(r"\\(?:[a-zA-Z]+)", " ", tex).replace("{", "").replace("}", "")
    joined = re.sub(r"(\w)[_^](\w+)", r"\1\2", tex)
    return Counter(norm(joined)) | Counter(norm(tex)) | Counter(norm(re.sub(r"\s+", "", joined)))


objects = defaultdict(list)   # page -> [(kind, name, source bag, output bag)]
# A display's output may split or join words differently from the print (\arg\max renders "arg max", the PDF prints
# "argmax"); a word the display prints is accounted for when it occurs in the display's output with spaces removed.
eq_joined = {}                # id(output bag) -> the display's output as one run of normalized tokens


def eq_output(text):
    bag = both(text)
    eq_joined[id(bag)] = "".join(norm(strip_md(text)))
    return bag
def float_page(obj, bag):
    """Labelled floats have an .aux page; otherwise use the PDF page that shares the most words with the object."""
    if obj.get("page"):
        return int(obj["page"])
    return max(range(1, len(pages) + 1), key=lambda k: sum((Counter(norm(pages[k - 1])) & bag).values()))


for f in man["figures"]:
    src = Counter()
    drawn = [f"{f['id']}.pdf"] if f.get("drawn_in_tex") and f.get("id") and not f.get("sources") else []
    for s in (f.get("sources") or ([f["source_file"]] if f.get("source_file") else [])) + drawn:
        cj = P / "work/charts" / f"{pathlib.Path(s).stem}.json"
        src += Counter(norm(" ".join(b["text"] for b in json.loads(cj.read_text())["text_blocks"]))) if cj.exists() else Counter()
    if f.get("pgfplots"):
        pj = json.dumps(f["pgfplots"], ensure_ascii=False)
        src += tex_tokens(pj) | Counter(norm(pj))
        # pgfplots prints tick labels with a thousands separator: 1000 -> "1,000"
        src += Counter(norm(" ".join(f"{int(n):,}" for n in re.findall(r"(?<![\d.])\d{4,}(?![\d.])", pj))))
    title = f"Figure {f['number']}" if f["number"] else "Figure (unnumbered)"
    src += tex_tokens(f"{title}: " + f["caption"]) + Counter(norm(f.get("source_text", "")))
    out = section(f"**{title}.**", ["## ", "**Figure ", "**Table "])
    fj = O / "figures" / f"{f.get('id', 'fig' + str(f['number']))}.json"
    out += fj.read_text() if fj.exists() else ""
    objects[float_page(f, src)].append(("figure", title, src, Counter(norm(strip_md(out)))))
for t in man["tables"]:
    tid = t.get("id") or f"table{int(t['number']):02d}"
    csvf = O / "tables" / f"{tid}.csv"
    title = (f"Table {t['number']}" + (f", part {t['part']}" if t.get("part") else "")) if t["number"] else "Table (unnumbered)"
    out = section(f"**{title}.**", ["## ", "**Figure ", "**Table ", "*Data:"]) + (csvf.read_text() if csvf.exists() else "")
    src = (tex_tokens(t.get("tabular", "")) + tex_tokens(f"{title}: " + t.get("caption", ""))
           + Counter(norm(t.get("source_text", ""))))
    for tpg in ([int(p) for p in t["pages"]] if t.get("pages") else [float_page(t, src)]):   # PDF route: continued tables
        objects[tpg].append(("table", title, src, Counter(norm(strip_md(out)))))
eq_blocks = re.findall(r"```text\n(.*?)```", md, re.S)
header = md[:md.find("\n## ")]
if man.get("route") == "pdf":
    front_bag = Counter(norm(man["title_block"].get("source_text", "")))
else:
    tex_src = (P / "raw/src" / man.get("main_tex", "main.tex")).read_text()
    front_bag = tex_tokens(tex_src[tex_src.find("\\title"):tex_src.find("\\maketitle")])
objects[1].append(("front matter", "title block", front_bag, Counter(norm(strip_md(header)))))
# PDF route: the reference list is an object too (an OCR layer can store a list's labels as one column block)
ref_part = O / "parts/references.md"
if man.get("references_source"):
    # The list's words in paper.md are body text too, matched in place where they can be. Only the ones no exact
    # 8-gram covers are left for this object, and every credit uses them up: the surviving copy of a journal name
    # printed in two entries cannot stand in for the deleted one.
    _rl = ref_part.read_text().strip("\n").split("\n") if ref_part.exists() else []
    _r0 = next((k for k, l in enumerate(md_lines) if _rl and l == _rl[0]), None)
    _rlines = set(range(_r0, _r0 + len(_rl))) if _r0 is not None else set(range(len(md_lines)))
    _cov = [False] * len(mw)
    for s in range(len(mw) - N + 1):
        if tuple(mw[s:s + N]) in pdf_gram_pos:
            for k in range(s, s + N):
                _cov[k] = True
    ref_out = Counter(mw[k] for k in range(len(mw)) if ml[k] in _rlines and not _cov[k])
    for rpg, rtext in man["references_source"].items():
        objects[int(rpg)].append(("references", "reference list", Counter(norm(rtext)), ref_out))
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
_dict_pages = [page.get_text("dict")["blocks"] for page in _doc]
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
    for b in _bl:
        if b["type"] != 0 or len(b["lines"]) < 2 or b["bbox"][2] - b["bbox"][0] < 0.3 * W_:
            continue
        spans = [s for l in b["lines"] for s in l["spans"]]
        n_all = sum(len(s["text"].strip()) for s in spans)
        if n_all and sum(len(s["text"].strip()) for s in spans if abs(s["size"] - BODY_SIZE) <= 0.3) >= 0.8 * n_all:
            chunks.append(" ".join(norm("\n".join("".join(s["text"] for s in l["spans"]) for l in b["lines"]), vocab)))
    prose_text[pno] = " " + " | ".join(chunks) + " "


def in_prose(i, j):
    """The run and the 3 words before or after it sit in one body paragraph (a run at a paragraph's start or end has
    context on one side only)."""
    t = prose_text.get(pg[i], "")
    return f" {' '.join(pw[max(0, i - 3):j])} " in t or f" {' '.join(pw[i:j + 3])} " in t

unaccounted = []
for i, j in runs:
    need = Counter(pw[i:j])
    win = local_window(i, j)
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
    prose_run = j - i >= 2 and in_prose(i, j)
    # a copy of a repeated passage whose other copy matched: the reference list's bag would count the surviving copy's
    # words a second time (figures legitimately print a sentence or the title again, so they keep their credit)
    repeat_run = any(k in repeat_tok for k in range(i, j))
    for kind, name, src, out in objects.get(pg[i], []) + (objects.get(pg[j - 1], []) if pg[j - 1] != pg[i] else []):
        if (prose_run and kind in ("figure", "table", "equation")) or (repeat_run and kind == "references"):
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
            if kind == "references":
                out[w] -= c
    for p in dict.fromkeys((pg[i], pg[j - 1])):
        take = min(left["z"], brace_glyphs[p])
        if take > 0:
            credit["brace glyph"] += take; left["z"] -= take; brace_glyphs[p] -= take
    left = +left
    for kind, bag in (("reordered", win), ("break", brk)):
        if bag is not None:
            take = left & bag
            credit[kind] += sum(take.values())
            left -= take
    # assign statuses token by token, in the order the credits were earned
    pool = [k for k, n in credit.items() for _ in range(n)]
    rest = Counter(left)
    for k in range(i, j):
        if rest[pw[k]] > 0:
            rest[pw[k]] -= 1; status[k] = None
        else:
            status[k] = pool.pop(0) if pool else "reordered"
    if left:
        diag = ("in-place window: " + ("found" if win is not None else "none (no bracketing 8-grams within reach)")
                + "; objects on page: " + (", ".join(n for _, n, _, _ in objects.get(pg[i], [])) or "none"))
        unaccounted.append((pg[i], " ".join(pw[i:j]), dict(left), " ".join(pw[max(0, i - 8):i]), " ".join(pw[j:j + 8]), diag))

tot = len(pw) + sum(excluded.values())
cnt = Counter(s or "unaccounted" for s in status)
labels_ = [("exact", "exact 8-gram match"), ("reordered", "same words, reordered in place"),
           ("break", "same words, split at a page, column or footnote break"),
           ("brace glyph", "\\underbrace/\\overbrace pieces, which extract as \"z\""),
           ("figure", "figure text → transcription / figure JSON"), ("table", "table text → Markdown table / CSV"),
           ("equation", "equation glyphs → equation block"), ("front matter", "title block → header"),
           ("unaccounted", "unaccounted")]
acc = (tot - cnt["unaccounted"]) / tot
report += ["## 1. Text accounting", "",
           f"- PDF words: {tot} (of which {sum(excluded.values())} excluded by rule); paper.md words used as evidence: {len(mw)} "
           "(overview, figure transcriptions, extraction explanations and extraction notes not counted)",
           f"- Footnote/affiliation marks dropped from the PDF text before matching: {n_marks} (raised digits/symbols in "
           "the text font, and note numbers that start footnote lines); paper.md's `[^N]` marks are dropped too",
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
    why = "no TeX source" if (P / "raw/no_tex_source").exists() else "PAPER_ROUTE=pdf"
    head = [f"Route: PDF text layer ({why}). {('Text layer: ' + man['ocr'] + '. ') if man.get('ocr') else ''}"
            f"Equation LaTeX engine: {man.get('equation_engine')}."]
    gr = man.get("glyph_repair") or {}
    if gr.get("unmapped"):
        head.append(f"Text layer: `work/text.pdf`, the PDF with characters added for {gr['unmapped']} glyphs its text layer "
                    f"maps to none ({gr['labelled_exact']} by exact outline match with a full copy of the font, "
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
    report += [f"- p{p} ({k}): `{t[:120]}`" + ("" if ok else " NOT FOUND") for p, k, t, ok in furniture_seen]
report += ["", f"Unaccounted runs ({len(unaccounted)}):", ""]
for p, run, left, before, after, diag in unaccounted:
    report.append(f"- p{p}: …{before} **`{run[:300]}`** {after}… — missing: {left} ({diag})")
if unaccounted:
    failures.append("unaccounted text")

# ---------- 2. numbers ----------
report += ["", "## 2. Numbers", ""]
pdf_n = unicodedata.normalize("NFKC", pdf)
pdf_nums = Counter(re.findall(r"\d+(?:\.\d+)?", pdf_n))
out_n = unicodedata.normalize("NFKC", md + sidecars)     # both sides: superscript digits (10⁻¹³⁵) are digits
_joined = re.sub(r"(\d)\^\{?(\d+)", r"\1\2", out_n)        # 10^{18} prints as 1018
md_nums = set(re.findall(r"\d+(?:\.\d+)?", out_n)) | set(re.findall(r"\d+", out_n)) | set(re.findall(r"\d+", _joined))
miss = sorted((n for n in pdf_nums if n not in md_nums), key=lambda s: (len(s), s))
report.append(f"- distinct numeric tokens in PDF: {len(pdf_nums)}; missing from output: {len(miss)}")
if miss:
    failures.append("missing numbers")
for n in miss:
    ctx = re.search(r".{0,50}(?<![\d.])" + re.escape(n) + r"(?![\d.]).{0,50}", pdf_n.replace("\n", " "))
    report.append(f"  - `{n}` — context: `{ctx.group(0).strip() if ctx else '?'}`")
report += ["", "## 3. Structure", ""]
checks = {
    "figures": (len(re.findall(r"^\*\*Figure (?:S?\d+|\(unnumbered\))\.\*\*", md, re.M)), len(man["figures"])),
    "tables": (len(re.findall(r"^\*\*Table (?:S?\d+(?:, part \w+)?|\(unnumbered\))\.\*\*", md, re.M)), len(man["tables"])),
    "numbered equations": (len(set(re.findall(r"\((\d+)\)\s*$", "\n".join(re.findall(r"```text\n(.*?)```", md, re.S)), re.M))),
                           len({n for e in man["equations"] for n in (e.get("numbers") or ([e["number"]] if e["number"] else []))})),
    "unnumbered equations": (len(set(re.findall(r"(?m)^\*\*Unnumbered equation \((eq\d+)\)", md))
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
# code blocks blanked line for line, so match positions keep paper.md's line numbers
body_no_code = re.sub(r"```.*?```", lambda m: "\n" * m.group().count("\n"), md, flags=re.S)
leftovers = {"placeholders": re.findall(r"ZZ[A-Z]+\d*ZZ", md), "latex commands": re.findall(r"\\[A-Za-z]{2,}", body_no_code),
             "unresolved refs": re.findall(r"\?\?|UNRESOLVED", md),
             # converter debris: pandoc's empty-group separator, symbol names left as words in superscripts
             "html comments": re.findall(r"<!--.*?-->", body_no_code, re.S),
             "symbol names as superscripts": re.findall(r"\^\{\\?(?:dag|ddag|dagger|ddagger|circ|prime|star|ast|S|P)\}",
                                                        body_no_code)}


def where(pos):
    """paper.md line of a position and the heading or object it sits under (explanation bullets are scanned too)."""
    head = re.findall(r"(?m)^(?:#+ .+|\*\*(?:Figure|Table|Eq\.|Unnumbered equation)[^*]*\*\*)", md[:pos])
    return f"line {md.count(chr(10), 0, pos) + 1}" + (f", under {head[-1].strip('#* ')[:60]}" if head else "")


for k, v in leftovers.items():
    report.append(f"- leftover {k}: {len(v)} {sorted(set(v))[:15]}")
    if k == "latex commands" and v:
        report += [f"  - `{m.group()}` ({where(m.start())})" for m in re.finditer(r"\\[A-Za-z]{2,}", body_no_code)][:20]
    if v:
        failures.append(k)
cited = set(re.findall(r"\(([^()]*?\d{4}[a-z]?)\)", md))
labels = {b["label"] for b in man["bibliography"]}
used = {l for l in labels if l in md}
report.append(f"- bibliography entries cited in text: {len(used)}/{len(labels)}")

# ---------- 3b. slim view and index ----------
report += ["", "## 3b. Slim view and index", ""]
slim_f, idx_f = O / "paper.slim.md", O / "index.json"
if slim_f.exists() and idx_f.exists():
    slim = slim_f.read_text()
    expanded = re.sub(r"(?m)^> \*\*Slim view:\*\* .*?→ `(parts/[\w.]+\.md)`.*$",
                      lambda m: (O / m.group(1)).read_text().rstrip("\n"), slim)
    same = expanded == md
    report.append(f"- expanding every pointer in paper.slim.md reproduces paper.md exactly: {'OK' if same else 'FAIL'}")
    if not same:
        failures.append("slim view expansion")
    idx = json.loads(idx_f.read_text())
    lines = md.split("\n")
    bad = [s["title"] for s in idx["sections"] if not lines[s["line_start"] - 1].lstrip("#").strip() == s["title"]]
    bad += [f"{o['kind']} {o['number'] or o.get('id')}" for o in idx["objects"]
            if not re.match(r"\*\*(Figure|Table|Eq\.) \(?" + o["number"] + r"\b" if o["number"]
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
mrep, mfail = meaning.run(P, O, man)
failures += mfail

report += ["", "## 4. Claim re-computation", ""]
cf = P / "agent/claims.json"
SAFE = {"abs": abs, "min": min, "max": max, "round": round, "sum": sum, "sqrt": __import__("math").sqrt,
        "log": __import__("math").log, "exp": __import__("math").exp}
OPS_ = {"==": None, "<": float.__lt__, ">": float.__gt__, "<=": float.__le__, ">=": float.__ge__}
if not cf.exists():
    report.append("- none (no `agent/claims.json`)")
else:
    for c in json.loads(cf.read_text()):
        # a claim may state several values ("27.6 vs 25.1"): stated is then a list, paired with a list of expressions
        # (or one expression returning a list); op and tol are one value or one per stated value
        many = isinstance(c["stated"], list)
        stated = c["stated"] if many else [c["stated"]]
        try:
            if isinstance(c["expr"], list):
                vals = [float(eval(e, {"__builtins__": {}}, dict(SAFE))) for e in c["expr"]]
            else:
                v = eval(c["expr"], {"__builtins__": {}}, dict(SAFE))
                vals = [float(x) for x in v] if many and isinstance(v, (list, tuple)) else [float(v)]
            if len(vals) != len(stated):
                raise ValueError(f"{len(vals)} recomputed values for {len(stated)} stated values")
        except Exception as ex:
            report.append(f"- ERROR {c['claim']} — `{c['expr']}`: {type(ex).__name__}: {ex}")
            failures.append("claims"); continue
        each = lambda key, dflt: (c[key] if isinstance(c.get(key), list) else [c.get(key, dflt)] * len(stated))
        ops, tols = each("op", "=="), each("tol", 0.005)
        holds = all(abs(v - float(s)) <= t if o == "==" else OPS_[o](v, float(s)) for v, s, o, t in zip(vals, stated, ops, tols))
        if c.get("expect", "match") == "mismatch":   # a known inconsistency in the paper, written up in overview.md
            tag = "PAPER" if not holds else "STALE"
        else:
            tag = "OK" if holds else "DIFF"
        st = ", ".join(f"{o if o != '==' else ''}{s}" for s, o in zip(stated, ops))
        rc = ", ".join(f"{v:.4f}" for v in vals)
        report.append(f"- {tag} {c['claim']} — stated {f'[{st}]' if many else st}, recomputed {f'[{rc}]' if many else rc} ({c['where']})")
        if tag in ("DIFF", "STALE"):
            failures.append("claims")
report += mrep
warnings = list(meaning.WARNINGS)
mf = P / "work/missing_agent_files.json"
if mf.exists() and json.loads(mf.read_text()):
    warnings.insert(0, f"agent files not written yet: {json.loads(mf.read_text())} (the run can pass without them, "
                       f"but the extraction is not finished; see the README's agent-file table)")
head = [f"**Verdict: {'PASS' if not failures else 'FAIL'}**" + (f" (failures: {', '.join(failures)})" if failures else
        " (every check below that can fail the run passed)"), ""]
if warnings:
    head += ["**Warnings** (do not fail the run):", ""] + [f"- {w}" for w in warnings] + [""]
report[2:2] = head
(O / "validation_report.md").write_text("\n".join(report) + "\n")
print("\n".join(head))
print("\n".join(l for l in report if re.match(r"- (PDF words|Exact 8-gram|Accounted for|Unaccounted)", l)))
print("failures:", failures)
sys.exit(1 if failures else 0)
