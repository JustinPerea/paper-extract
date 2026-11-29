"""PDF text-layer helpers shared by validate.py and the PDF route (assemble_pdf.py)."""
import re
from collections import Counter

# Math fonts: TeX (Computer/Latin Modern, AMS, txfonts) and Word/OpenType math (Cambria Math, STIX, XITS).
MATHFONT = re.compile(r"^(CMMI|CMSY|CMEX|MSAM|MSBM|CMBSY|LMMathItalic|LMMathSymbols|rsfs|eufm|stmary|txsy|txmi"
                      r"|CambriaMath|Cambria-Math|STIXMath|STIXTwoMath|XITSMath|LatinModernMath)", re.I)


def footnote_marks(doc):
    """Footnote/affiliation marks: raised digits or symbols in the text font, and note numbers that start a
    small-font line in the lower part of a page. Math superscripts (math fonts, or after a digit) are kept.
    Returns {page index: {(block, line, span)}} in page.get_text("dict") numbering."""
    sizes = Counter()
    for page in doc:
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    sizes[round(s["size"], 1)] += len(s["text"])
    body = sizes.most_common(1)[0][0]
    marks = {}
    for pno, page in enumerate(doc):
        for bi, b in enumerate(page.get_text("dict")["blocks"]):
            for li, l in enumerate(b.get("lines", [])):
                sp = l["spans"]
                for k, s in enumerate(sp):
                    if (not re.fullmatch(r"[\d∗*†‡§¶,]{1,5}", s["text"].strip()) or s["size"] >= 0.85 * body
                            or MATHFONT.match(s["font"])):
                        continue
                    prev = sp[k - 1] if k else None
                    nxt = sp[k + 1] if k + 1 < len(sp) else None
                    # R² = 0.94: a raised digit between a one-letter variable and a relation is an exponent
                    power = (prev is not None and nxt is not None and re.search(r"(?:^|\W)[A-Za-z]$", prev["text"])
                             and re.match(r"\s*[=<>≈≤≥]", nxt["text"]))
                    raised = (s["flags"] & 1 and prev is not None and not re.search(r"\d$", prev["text"])
                              and not MATHFONT.match(prev["font"]) and not power)
                    note_start = (k == 0 and 0.5 * body <= s["size"] <= 0.75 * body and k + 1 < len(sp)
                                  and s["bbox"][1] > 0.5 * page.rect.height)
                    if raised or note_start:
                        marks.setdefault(pno, set()).add((bi, li, k))
    return marks


def mark_boxes(doc, marks):
    """The same marks as {page index: [(x0, y0, x1, y1, text)]}, for code that walks spans by position."""
    out = {}
    for pno, keys in marks.items():
        blocks = doc[pno].get_text("dict")["blocks"]
        for bi, li, k in keys:
            s = blocks[bi]["lines"][li]["spans"][k]
            out.setdefault(pno, []).append((*s["bbox"], s["text"].strip()))
    return out
