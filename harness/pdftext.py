"""PDF text-layer helpers shared by validate.py and the PDF route (assemble_pdf.py)."""
import re
import unicodedata
from collections import Counter, defaultdict

# Math fonts: TeX (Computer/Latin Modern, AMS, txfonts) and Word/OpenType math (Cambria Math, STIX, XITS).
MATHFONT = re.compile(r"^(CMMI|CMSY|CMEX|MSAM|MSBM|CMBSY|LMMathItalic|LMMathSymbols|rsfs|eufm|stmary|txsy|txmi"
                      r"|CambriaMath|Cambria-Math|STIXMath|STIXTwoMath|XITSMath|LatinModernMath)", re.I)


_ACCENTS = {"\u00b4": "\u0301", "\u00a8": "\u0308", "\u02c6": "\u0302", "\u02dc": "\u0303", "\u00af": "\u0304", "\u02d8": "\u0306", "\u02c7": "\u030c", "\u00b8": "\u0327",
            "\u02da": "\u030a", "\u02d9": "\u0307", "\u02dd": "\u030b", "\u02db": "\u0328", "`": "\u0300"}


def compose_accents(text):
    """Letters with their accents: TeX's older fonts draw the accent as a character of its own before the letter (J¨org, Ili´c, Beno\u02c6\u0131t)."""
    def one(m):
        letter = {"\u0131": "i", "\u0237": "j"}.get(m.group(2), m.group(2))
        c = unicodedata.normalize("NFC", letter + _ACCENTS[m.group(1)])
        return c if len(c) == 1 else m.group(0)
    text = re.sub(r"([\u00b4\u00a8\u02c6\u02dc\u00af\u02d8\u02c7\u00b8\u02da\u02d9\u02dd\u02db]) ?([A-Za-z\u0131\u0237])", one, text)
    return re.sub(r"(?<=[A-Za-z])(`)([aeiouAEIOU\u0131])", one, text)


def footnote_marks(doc):
    """Footnote/affiliation marks: raised digits or symbols in the text font, note numbers that start a small-font
    line in the lower part of a page, and raised note letters after a mark or at the start of a note. Math superscripts (math fonts, or after a digit) are kept.
    Returns {page index: {(block, line, span)}} in page.get_text("dict") numbering."""
    sizes = Counter()
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    sizes[round(s["size"], 1)] += len(s["text"])
    if not sizes:
        return {}
    body = sizes.most_common(1)[0][0]
    small_start = lambda sp, s: (0.5 * body <= s["size"] <= 0.75 * body and len(sp) > 1
                                 and re.fullmatch(r"\d{1,3}", s["text"].strip()))
    # a page listing many numbered affiliations (each line starts with its small raised number, anywhere on the page)
    starts = [sum(1 for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
                  if l["spans"] and small_start(l["spans"], l["spans"][0])) for page in doc]
    affil = set()
    for pno, n in enumerate(starts):
        if n >= 8 or (n >= 3 and pno - 1 in affil):   # the list's last few entries on the next page
            affil.add(pno)
    marks = {}
    for pno, page in enumerate(doc):
        for bi, b in enumerate(page.get_text("dict")["blocks"]):
            for li, l in enumerate(b.get("lines", [])):
                sp = l["spans"]
                for k, s in enumerate(sp):
                    prev = sp[k - 1] if k else None
                    nxt = sp[k + 1] if k + 1 < len(sp) else None
                    # a note letter, set small and high: after an author's affiliation mark ("Lake,1,a") and
                    # before the note it keys ("a Data editor"), where the text layer runs it into the word
                    if (re.fullmatch(r",?[a-z]", s["text"].strip()) and s["size"] <= 0.75 * body
                            and not MATHFONT.match(s["font"])):
                        line = max(sp, key=lambda x: x["size"])
                        high = s["bbox"][3] < line["bbox"][3] - 0.15 * line["size"]
                        if high and ((k and (bi, li, k - 1) in marks.get(pno, ()))
                                     or (k == 0 and nxt is not None and (s["bbox"][1] > 0.5 * page.rect.height or pno in affil))):
                            marks.setdefault(pno, set()).add((bi, li, k))
                        continue
                    # one mark, or an author's list of them: 81,35,64
                    if (not re.fullmatch(r"[\d∗*†‡§¶,]{1,5}|\d{1,3}(?:,\s?(?:\d{1,3}|[∗*†‡§¶]))+,?", s["text"].strip()) or s["size"] >= 0.85 * body
                            or MATHFONT.match(s["font"])):
                        continue
                    # R² = 0.94: a raised digit between a one-letter variable and a relation is an exponent
                    power = (prev is not None and nxt is not None and re.search(r"(?:^|\W)[A-Za-z]$", prev["text"])
                             and re.match(r"\s*[=<>≈≤≥]", nxt["text"]))
                    raised = (s["flags"] & 1 and prev is not None and not re.search(r"\d$", prev["text"])
                              and not MATHFONT.match(prev["font"]) and not power)
                    affil_p1 = (pno == 0 and k == 0 and nxt is not None
                                and s["size"] < 0.85 * nxt["size"] and s["bbox"][3] < nxt["bbox"][3]
                                and 0.45 * body <= s["size"] <= 0.75 * body
                                and re.fullmatch(r"\d{1,2}", s["text"].strip())
                                and bool(nxt["text"].lstrip()[:1].isupper()))
                    note_start = (k == 0 and 0.5 * body <= s["size"] <= 0.75 * body and k + 1 < len(sp)
                                  and (s["bbox"][1] > 0.5 * page.rect.height or pno in affil
                                       # on a page of a small format printed on a large sheet: a line in the size of a note that starts with a raised number
                                       or nxt is not None and nxt["size"] < 0.95 * body and s["size"] <= 0.75 * nxt["size"] and s["bbox"][3] < nxt["bbox"][3] - 0.2 * nxt["size"]
                                       and re.fullmatch(r"\d{1,3}", s["text"].strip()) and nxt["text"].lstrip()[:1].isupper()))
                    if raised or note_start or affil_p1:
                        marks.setdefault(pno, set()).add((bi, li, k))
                _whole_lists(sp, bi, li, marks.setdefault(pno, set()))
    footnote_marks.affiliation_pages = affil
    return marks


def _whole_lists(sp, bi, li, found):
    """A list of marks set in math, $^{69,56}$ or $^{72A,72C}$, comes in pieces. Numbers only: all of it is a mark. With letters (72A is a part of institute 72, b a note)
    all of it is kept, because paper.md prints it too; before, 72 went and a lone A stayed."""
    k = 0
    while k < len(sp):
        if (bi, li, k) not in found or not k or not re.fullmatch(r"\d{1,3}", sp[k]["text"].strip()):
            k += 1
            continue
        j = k + 1
        while j < len(sp) and abs(sp[j]["size"] - sp[k]["size"]) < 0.3 and abs(sp[j]["bbox"][3] - sp[k]["bbox"][3]) < 0.3 * sp[k]["size"] and re.fullmatch(r"[\dA-Za-z,∗*†‡§¶ ]{1,6}", sp[j]["text"]):
            j += 1
        said = "".join(s["text"] for s in sp[k:j]).replace(" ", "")
        places = {(bi, li, n) for n in range(k, j)}
        if re.fullmatch(r"\d{1,3}(?:,(?:\d{1,3}|[∗*†‡§¶]))+,?", said):
            found |= places
        elif re.fullmatch(r"\d{1,3}[A-Z]?(?:,(?:\d{1,3}[A-Z]?|[a-z]|[∗*†‡§¶]))*,?", said) and any(MATHFONT.match(s["font"]) and re.search("[A-Za-z]", s["text"]) for s in sp[k:j]):
            found -= places
        k = j


def mark_boxes(doc, marks):
    """The same marks as {page index: [(x0, y0, x1, y1, text)]}, for code that walks spans by position."""
    out = {}
    for pno, keys in marks.items():
        blocks = doc[pno].get_text("dict")["blocks"]
        for bi, li, k in keys:
            s = blocks[bi]["lines"][li]["spans"][k]
            out.setdefault(pno, []).append((*s["bbox"], s["text"].strip()))
    return out

def _respace(chars, size):
    """A span's text from its characters. Some PDFs store a run of words with no space characters at all, only
    wider gaps ("surveyandrepairandinspection"): in a long space-less span, a gap of 7% of the font size or
    more between two characters is a word space."""
    text = "".join(c["c"] for c in chars)
    if len(text) < 20 or " " in text or "\u00a0" in text:
        return text
    cut = [k for k in range(1, len(chars)) if chars[k]["bbox"][0] - chars[k - 1]["bbox"][2] > 0.07 * size]
    if len(cut) < 2:
        return text
    out, last = [], 0
    for k in cut:
        out.append(text[last:k]); last = k
    out.append(text[last:])
    return " ".join(out)


# The fonts of the mathabx package keep their symbols at the places of letters, and the PDF calls them by those letters: f(x) = 0 extracts as "fpxq “ 0" and
# [0, 1) as "r0, 1q". What each place draws is fixed by the package.
MATHABX = re.compile(r"(?:TeX-)?math(?P<kind>[abcxu])\d+$")
_MATHA = dict(zip("pqrstu{|}“P´ˆ`ăďěąĎXÑÞ¨Ý‰˚z˘8HYQñ@Rxy˝ĂD^_»„”–«1BKJ‚‹Œÿ", "()[]{}/|‖=∈−×+<≤≥>⊆∩→ · ≠∗∖±∞∅∪∋⇒∀∉⟨⟩∘⊂∃∧∨≃∼≡≅≈′∂⊥⊤•⋆⊂↛"))
_MATHX = {"ř": "∑", "ş": "∫", "ś": "∏", "Ť": "⋃", "Ş": "⋂", "À": "⨁", "Â": "⨂", "ť": "∏", "Ů": "⊔", "ť": "⋃"}


def _mathabx(kind, text):
    if kind == "x":         # tall brackets and accents in pieces, and the large operators
        return "".join(_MATHX.get(c, " ") for c in text)
    if kind == "a":
        return "".join(_MATHA.get(c, c) for c in text)
    return text.replace("t", "{").replace("u", "}") if kind == "b" else text


# Greek letters that TeX's math italic extracts as other characters: \\epsilon as an o with a hook, \\varrho and \\varpi as accents
_MATH_ITALIC = str.maketrans({"\u01eb": "\u03f5", "\u033a": "\u03f1", "\u031f": "\u03d6"})


def text_dict(page, **kw):
    """page.get_text("dict", ...) with word spaces restored where the PDF stores none (see _respace); the block,
    line and span numbering is unchanged."""
    d = page.get_text("rawdict", **kw)
    for b in d["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                s["text"] = _respace(s.pop("chars", []), s["size"])
                if m := MATHABX.search(s["font"]):
                    s["text"] = _mathabx(m["kind"], s["text"])
                elif MATHFONT.match(re.sub(r"^[A-Z]{6}\+", "", s["font"])):
                    s["text"] = s["text"].translate(_MATH_ITALIC)
    return d


def script_words(page):
    """page.get_text("words") with superscripts and subscripts marked: a run of smaller characters set higher than the
    full-size text it follows is ^{…}, set lower _{…}. A lower bound printed under an upper one (520 +130 over −170,
    stored as a separate line) joins the word it belongs to: 520^{+130}_{−170}. Same tuple layout as "words"."""
    spans = []
    # a minus sign a plotting library draws as a short filled bar (matplotlib's mathtext), not as a character
    dashes = []
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l" and abs(it[1].y - it[2].y) < 0.3:
                dashes.append((min(it[1].x, it[2].x), max(it[1].x, it[2].x), it[1].y))
            elif it[0] in ("re", "qu"):
                q = it[1] if it[0] == "re" else it[1].rect
                if q.height < 1.5 and q.width > 2 * q.height:
                    dashes.append((q.x0, q.x1, (q.y0 + q.y1) / 2))
    d = page.get_text("rawdict")
    for bi, b in enumerate(d["blocks"]):
        for li, l in enumerate(b.get("lines", [])):
            if l.get("dir", (1, 0))[1] != 0:
                spans += [(bi, li, s, "") for s in l["spans"]]
                continue
            for s in l["spans"]:
                spans.append((bi, li, s, None))
    full = [s for _, _, s, _ in spans]
    role = []
    for k, (bi, li, s, r) in enumerate(spans):
        minus = None
        if r is None:
            r = ""
            x0, y0, _, y1 = s["bbox"]
            base_at = lambda x: [o for o in full if o["size"] >= 1.15 * s["size"] and abs(o["bbox"][2] - x) < 1.5
                                 and "".join(c["c"] for c in o["chars"]).strip()
                                 and min(o["bbox"][3], y1) - max(o["bbox"][1], y0) > 0.4 * (y1 - y0)]
            base = base_at(x0)
            if not base:       # 10, a drawn minus, then the exponent: 10^{−8}
                for dx0, dx1, dy in dashes:
                    if abs(dx1 - x0) < 1.5 and y0 < dy < y1 and dx1 - dx0 < 1.2 * s["size"] and (base := base_at(dx0)):
                        minus = base
                        break
            prev = role[-1] if role else None
            if prev and prev[3] and abs(prev[2]["size"] - s["size"]) < 0.1 and abs(prev[2]["bbox"][2] - x0) < 1.5 \
                    and abs(prev[2]["bbox"][1] - y0) < 0.15 * s["size"]:
                r = prev[3]          # the next piece of the same script (+ then 160)
            elif base:
                o = max(base, key=lambda o: min(o["bbox"][3], y1) - max(o["bbox"][1], y0))
                if y1 < o["bbox"][3] - 0.15 * o["size"]:
                    r = "^"
                elif y0 > o["bbox"][1] + 0.25 * o["size"] and y1 > o["bbox"][3] - 0.05 * o["size"]:
                    r = "_"          # a subscript reaches down to the base's line or below it
            if r != "^":
                minus = None
        role.append((bi, li, s, r, minus))
    words, cur = [], None
    for bi, li, s, r, minus in role:
        for n, c in enumerate(s["chars"]):
            if c["c"].isspace():
                cur = None
                continue
            ch, joined = c["c"], False
            if n == 0 and minus:
                # the drawn minus bridges the gap to the base: the exponent joins the base's word
                o = max(minus, key=lambda o: o["bbox"][3] - o["bbox"][1])
                cur = next((w for w in reversed(words) if abs(w["bbox"][2] - o["bbox"][2]) < 1.5
                            and min(w["bbox"][3], o["bbox"][3]) - max(w["bbox"][1], o["bbox"][1]) > 0), None)
                joined, ch = cur is not None, "−" + ch
            if cur is None or (not joined and (cur["key"] != (bi, li) or c["bbox"][0] - cur["bbox"][2] > 0.15 * s["size"])):
                cur = {"key": (bi, li), "bbox": list(c["bbox"]), "runs": []}
                words.append(cur)
            if cur["runs"] and cur["runs"][-1][0] == r:
                cur["runs"][-1][1] += ch
            else:
                cur["runs"].append([r, ch, c["bbox"][0]])
            cur["bbox"] = [min(cur["bbox"][0], c["bbox"][0]), min(cur["bbox"][1], c["bbox"][1]),
                           max(cur["bbox"][2], c["bbox"][2]), max(cur["bbox"][3], c["bbox"][3])]
    # a word that starts with a lower script set directly under another word's final raised script (on its own
    # text line) is that word's lower bound: the two words are one
    for w in words:
        if w["runs"][0][0] != "_" or w.get("gone"):
            continue
        for o in words:
            if o is w or o.get("gone") or o["runs"][-1][0] != "^":
                continue
            if abs(o["runs"][-1][2] - w["bbox"][0]) < 1.5 and 0 < w["bbox"][1] - o["bbox"][1] < 1.5 * (o["bbox"][3] - o["bbox"][1]):
                o["runs"] += w["runs"]
                o["bbox"] = [min(o["bbox"][0], w["bbox"][0]), o["bbox"][1], max(o["bbox"][2], w["bbox"][2]), o["bbox"][3]]
                w["gone"] = True
                break
    # a script that the layout breaks at a wide glyph (mathtext sets "0" and ".050" apart) continues the script of the
    # word just before it: T^{−0} ^{.47} → T^{−0.47}
    p = None
    for w in words:
        if w.get("gone"):
            continue
        r, h = w["runs"][0][0], w["bbox"][3] - w["bbox"][1]
        if p is not None and r and p["runs"][-1][0] == r and w["key"][0] == p["key"][0] \
                and -0.5 < w["bbox"][0] - p["bbox"][2] < 0.3 * h and abs(w["bbox"][1] - p["bbox"][1]) < 0.3 * h:
            p["runs"][-1][1] += w["runs"][0][1]
            p["runs"] += w["runs"][1:]
            p["bbox"] = [p["bbox"][0], min(p["bbox"][1], w["bbox"][1]), w["bbox"][2], max(p["bbox"][3], w["bbox"][3])]
            w["gone"] = True
            continue
        p = w
    out, n = [], {}
    for w in words:
        if w.get("gone"):
            continue
        t = "".join(x if r == "" else f"{r}{{{x}}}" for r, x, _ in w["runs"])
        k = n[w["key"]] = n.get(w["key"], -1) + 1
        out.append((*w["bbox"], t, w["key"][0], w["key"][1], k))
    return out


def running_heads(doc):
    """Lines in the top or bottom page margin whose text (digits ignored) recurs on several pages: the class's
    running heads and feet ("Field notes, page 5 of 19", "Harbor survey, draft B"). A margin line on
    page 1 next to a line that shares three words with one of them is the first-page banner of the same class."""
    words = lambda t: re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", t).lower())
    edge = set()                    # (page, block, line) of the first and the last line of each page
    cand, counts = {}, {}           # counts: (page, block, line) -> how far a number alone in the margin beside the line is from the page's place in the file
    for pno, page in enumerate(doc):
        H = page.rect.height
        # the first and the last line of a page, also when they stand nearer to the text: small pages printed on a large sheet
        at = sorted((round(l["bbox"][1]), bi, li) for bi, b in enumerate(page.get_text("dict")["blocks"]) for li, l in enumerate(b.get("lines", []))
                    if abs(l.get("dir", (1, 0))[1]) < 0.1 and any(s["text"].strip() for s in l["spans"]))
        ends = {(pno, bi, li) for y, bi, li in at if y < 0.2 * H and y - at[0][0] < 3 or y > 0.8 * H and at[-1][0] - y < 3} if at else set()
        edge |= ends
        alone = [((l["bbox"][1] + l["bbox"][3]) / 2, int(t)) for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
                 if re.fullmatch(r"\d{1,4}", t := "".join(s["text"] for s in l["spans"]).strip()) and (l["bbox"][3] < 0.1 * H or l["bbox"][1] > 0.9 * H)]
        for bi, b in enumerate(text_dict(page)["blocks"]):
            for li, l in enumerate(b.get("lines", [])):
                y0, y1 = l["bbox"][1], l["bbox"][3]
                if y1 < 0.1 * H or y0 > 0.9 * H or (pno, bi, li) in ends:
                    t = " ".join("".join(s["text"] for s in l["spans"]).split())
                    if re.search(r"[A-Za-z]{2}", t):
                        cand[(pno, bi, li)] = (t, y0)
                        counts[(pno, bi, li)] = {n - pno for y, n in alone if abs(y - (y0 + y1) / 2) < 4}
                        if y1 < 0.1 * H and (own := re.match(r"(\d{1,4})(?!\d)|.*?\D(\d{1,4})$", t)):          # ... or in one piece with it
                            counts[(pno, bi, li)].add(int(own.group(1) or own.group(2)) - pno)
    key = lambda t: re.sub(r"[^\w#]", "", re.sub(r"\d+", "#", t.lower())) or t          # without its points and commas, which OCR reads now so, now so
    pages_of = defaultdict(set)
    for (pno, _, _), (t, _) in cand.items():
        pages_of[key(t)].add(pno)
    need = max(3, len(doc) // 4)
    heads = {k for k, v in cand.items() if len(pages_of[key(v[0])]) >= need}
    # a head that is one piece on this page and two on another: "TIDE LOG: J. LAKE", "TIDE LOG: J." "LAKE"
    row = defaultdict(str)
    for k in sorted(edge & set(cand)):
        row[k[0]] += key(cand[k][0])
    heads |= {k for k in edge & set(cand) if len(key(cand[k][0])) >= 6 and sum(key(cand[k][0]) in r for r in row.values()) >= need}
    # the title of a section beside the page number: it recurs only as long as the section is
    beside = Counter(shift for shifts in counts.values() for shift in shifts)
    heads |= {k for k, shifts in counts.items() if any(beside[s] >= max(3, len(doc) // 2) for s in shifts)}
    # what stands beside a head on the first or last line of its page belongs to it: "Field notes:-" beside "TIDE LOG: J. LAKE", as OCR read it on one page
    rows = {(p, round(cand[(p, bi, li)][1])) for p, bi, li in heads if (p, bi, li) in edge}
    heads |= {k for k, (t, y) in cand.items() if k in edge and any((k[0], round(y) + d) in rows for d in (-2, -1, 0, 1, 2))}
    grams = {tuple(g) for k in heads for w in [words(cand[k][0])] for g in zip(w, w[1:], w[2:])}
    banner = [k for k, (t, y) in cand.items() if k[0] == 0 and k not in heads
              and any(g in grams for w in [words(t)] for g in zip(w, w[1:], w[2:]))]
    for k in banner:
        y = cand[k][1]
        heads |= {k2 for k2, (t2, y2) in cand.items() if k2[0] == 0 and abs(y2 - y) < 15}
    return {k: cand[k][0] for k in heads}
