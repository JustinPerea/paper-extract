"""The words drawn in a figure: which of the blocks that chart_points.py read belong to the figure (assemble.py), and what the drawing itself prints (validate.py).

work/charts/<name>.json is the program's own reading, so it proves nothing by itself. printed_words() opens the drawing again: the area of the paper's page from which a figure drawn in the LaTeX was
cut, or the figure's own file."""
import json
import pathlib
import re
import unicodedata
from collections import Counter

import pymupdf
from figsource import chart_stem


def flat(t):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", t)).lower()


def readings(P, f):
    """[(source or None, the saved reading)] of the figure f, in the order of its files."""
    out = []
    for s in (f.get("sources") or [None]):
        p = P / "work/charts" / f"{chart_stem(s) if s else f['id']}.json"
        if p.exists():
            try:
                out.append((s, json.loads(p.read_text())))
            except ValueError:
                continue
    return out


def _cut_off(b, size):
    """Whether a quarter of a block or more stands outside the cut area: the end of a paragraph above the figure, whose lower halves reach into it."""
    x0, y0, x1, y1 = b["bbox"]
    inside = max(0, min(x1, size[0]) - max(x0, 0)) * max(0, min(y1, size[1]) - max(y0, 0))
    return inside < 0.75 * max((x1 - x0) * (y1 - y0), 1e-6)


def _lines_near(P, where, below=60):
    """The lines that the page prints outside the cut area, up to this far below it and beside it."""
    try:
        page = pymupdf.open(P / where["pdf"])[where["page"] - 1]
    except (OSError, RuntimeError, IndexError):          # check() says that the drawing could not be read
        return []
    area = pymupdf.Rect(where["bbox_pt"])
    near = pymupdf.Rect(area.x0 - 5, area.y0, area.x1 + 5, area.y1 + below)
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            r = pymupdf.Rect(l["bbox"])
            if r.intersects(near) and (r & area).get_area() < 0.5 * max(r.get_area(), 1e-6):
                out.append(flat("".join(s["text"] for s in l["spans"])))
    return out


def kept(P, man, f, data):
    """The blocks of this reading that are words of the drawing. Left out: the edge of a neighbouring paragraph, and the caption of a part, "(a) North", which is published as the caption of
    Figure 1a. A caption is left out once, the lowest of equal blocks, and only when it does not stand outside the area: the same words drawn inside the part as well stay."""
    blocks = [b for b in data.get("text_blocks") or [] if b["text"].strip()]
    where = data.get("crop_of")
    if not where:
        return blocks
    blocks = [b for b in blocks if not _cut_off(b, data["page_size_pt"])]
    captions = Counter(flat(g["caption"]) for g in man["figures"] if g.get("caption") and f.get("number")
                       and re.fullmatch(re.escape(str(f["number"])) + "[a-z]", str(g.get("number") or "")))
    if captions:
        outside = Counter(_lines_near(P, where))
        for text, n in captions.items():
            same = sorted((b for b in blocks if flat(b["text"]) == text), key=lambda b: -b["bbox"][3])
            gone = {id(b) for b in same[:max(0, n - outside[text])]}
            blocks = [b for b in blocks if id(b) not in gone]
    return blocks


def shown(b):
    return b.get("text_marked", b["text"]).replace("\n", " ")


def printed_words(P, man, source, data):
    """Counter of the words that the drawing prints, read again from the page or from the figure's own file; None when neither is there."""
    from chart_points import _numbers_apart
    where = data.get("crop_of")
    try:
        if where:
            page, area = pymupdf.open(P / where["pdf"])[where["page"] - 1], pymupdf.Rect(where["bbox_pt"])
            words = [w for w in page.get_text("words") if (pymupdf.Rect(w[:4]) & area).get_area() >= 0.6 * max(pymupdf.Rect(w[:4]).get_area(), 1e-6)]
        else:
            from meaning import _fig_pdf
            file = next((p for p in (_fig_pdf(P, man, source), P / "work/pages" / f"{pathlib.Path(source).stem}.pdf") if p.exists() and p.suffix.lower() == ".pdf"), None)
            if file is None:
                return None
            page = pymupdf.open(file)[0]
            words = page.get_text("words")
        # Apply the tick boundaries to the reopened drawing, independently of the saved reading.
        words = [t for w in _numbers_apart(page, words) for t in w[4].split()]
    except (OSError, ValueError, RuntimeError, IndexError):
        return None
    return Counter(words)


def printed_lines(P):
    """How often each line, as flat text, stands in the whole PDF."""
    return Counter(t for page in pymupdf.open(P / "raw/paper.pdf") for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) if (t := flat("".join(s["text"] for s in l["spans"]))))


def typed_twice(P, man, f, paragraph):
    """Whether this paragraph, which the LaTeX has right behind the figure's place, is what the figure itself shows ("Lake" typed in the figure): the drawing has it, and the PDF has no other line
    like it."""
    want, own = flat(paragraph), Counter()
    for _, data in readings(P, f):
        if data.get("crop_of"):
            own.update(flat(l) for b in kept(P, man, f, data) for l in b["text"].split("\n"))
    return bool(want) and own[want] > 0 and printed_lines(P)[want] <= own[want]


_LIST = "Text printed inside the figure, machine-extracted"


def lists(lines):
    """[(the figure's label, line of the caption, [(line, text)])] of every list of drawn words in paper.md. The program writes the list without an empty line in it: a point behind one is text."""
    out, label, at, now = [], "Figure (unnumbered)", 0, None
    for n, l in enumerate(lines):
        if m := re.match(r"\*\*(Figure [^*\n]+?)\.\*\*", l):
            label, at, now = m.group(1), n, None
        elif l.startswith(_LIST):
            now = []
            out.append((label, at, now))
        elif now is not None and l.startswith("- "):
            now.append((n, l[2:].strip()))
        elif l.strip() and not l.startswith("Panel ") or not l.strip() and now:
            now = None
    return out


def _words(t):
    return Counter(x for w in t.split() if (x := flat(w)))


def check(P, man, lines, written=lambda t: t):
    """Every list of drawn words in paper.md against its own figure, line by line and each printed word once: ([(line, figure, text, why)] of what does not belong there, [(line of the
    caption, figure, text)] of what is gone, [figures whose drawing could not be read again]). written(text): how the program writes a text into paper.md.

    A word that stands in the caption, in another figure or in the text is no evidence: the list has to be what the program read from this drawing, and that has to be printed in it."""
    odd, gone, unread, used = [], [], [], Counter()
    pdf = P / (man.get("text_pdf") or "raw/paper.pdf")          # with the letters that glyphs.py has read from their shape
    plain = lambda t: re.sub(r"\\(?=[<>*_|])", "", t)
    letters = flat("".join(page.get_text() for page in pymupdf.open(P / "raw/paper.pdf"))) if any(f.get("source_text") for f in man["figures"]) else ""
    for label, at, items in lists(lines):
        name = lambda f: f"Figure {f['number']}" if f.get("number") else "Figure (unnumbered)"
        mine = [f for f in man["figures"] if name(f) == label]
        if not mine:
            odd += [(n, label, t, "paper.md has a list of drawn words for a figure that the paper does not have") for n, t in items]
            continue
        items = [(n, re.sub(r"\\(?=[<>*_|])", "", t)) for n, t in items]
        got = Counter(t for _, t in items)

        def wanted(f):
            if man.get("route") == "pdf":
                return Counter(plain(written(" ".join(l.split()))) for l in (f.get("source_text") or "").split("\n"))
            typed = [f"around the panels (typed in the LaTeX): {f['source_text']}"] if f.get("source_text") else []
            return Counter(plain(written(t)).strip() for t in typed + [shown(b) for _, d in readings(P, f) for b in kept(P, man, f, d)])
        # several figures without a number: the one whose words fit best, each once
        f = max((x for x in mine if not used[x["id"]]), key=lambda x: sum((wanted(x) & got).values()), default=mine[0])
        used[f["id"]] += 1
        want = wanted(f)
        left = want.copy()
        for n, t in items:
            if left[t] > 0:
                left[t] -= 1
            else:
                odd.append((n, label, t, "stands there more often than in the drawing" if want[t] else "is not in the drawing"))
        if man.get("route") != "pdf":
            gone += [(at, label, t) for t in left.elements()]
        # and what the program read, against the drawing itself
        if man.get("route") == "pdf":
            page, box = str(f.get("page") or ""), f.get("bbox")
            if not page.isdigit() or not box:
                unread.append(label)
                continue
            area = pymupdf.Rect(box) + (-3, -3, 3, 3)
            # letters that glyphs.py has read from their shape are not in the text layer: only a to z and digits are compared
            simple = lambda words: Counter(y for x, k in words.items() for _ in range(k) if (y := re.sub(r"[^a-z0-9]", "", x)))
            printed = simple(_words(" ".join(w[4] for w in pymupdf.open(pdf)[int(page) - 1].get_text("words") if pymupdf.Rect(w[:4]).intersects(area))))
            for n, t in items:
                if strange := simple(_words(t)) - printed:
                    odd.append((n, label, t, f"is not printed there: {' '.join(strange)}"))
                printed -= simple(_words(t))
            continue
        if f.get("source_text"):          # labels typed around the panels stand on the page one by one, in any order
            if strange := [w for w in re.findall(r"[^\W\d_]{3,}", f["source_text"]) if flat(w) not in letters]:
                odd.append((next((n for n, t in items if t.startswith("around the panels")), at), label, f["source_text"], f"is typed in the LaTeX, but the PDF does not print {' '.join(strange)}"))
        for s, d in readings(P, f):
            blocks = kept(P, man, f, d)
            printed = printed_words(P, man, s, d)
            if printed is None:
                unread += [label] if blocks else []
                continue
            for b in blocks:
                words = Counter(b["text"].split())
                if strange := words - printed:
                    odd.append((next((n for n, t in items if t == plain(written(shown(b))).strip()), at), label, shown(b), f"was read by the program, but the drawing does not print {' '.join(strange)}"))
                printed -= words
    return odd, gone, list(dict.fromkeys(unread))
