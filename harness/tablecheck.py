"""Check published tables cell by cell: Markdown against CSV, and each row's numbers against the printed page.

Counting numbers cannot see two swapped cells, because the same numbers are still there. Here the numbers of a row must
also occur on the page in the same order, read either in the PDF's stored order or line by line across the page, and
each matched number must sit under its own column.
"""
import csv
import re
import statistics
import unicodedata

import safetext

NUM = re.compile(r"\d+(?:\.\d+)?|(?<![\d.])\.\d+")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
WORD = re.compile(r"[^\W\d_]+|\d+")      # H₂O is h, 2, o: the page prints its lowered 2 as a run of its own
_SUP = {c: d for c, d in zip("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")}


def _plain(text):
    text = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^" + "".join(_SUP[c] for c in m.group()), str(text))
    text = unicodedata.normalize("NFKC", text)
    return THOUSANDS.sub("", text.replace("−", "-").replace("–", "-").replace("—", "-"))


def cell_numbers(cell):
    """The numbers a cell prints, unsigned, with exponents as numbers of their own: 9.6·10^18 → 9.6, 10, 18."""
    return NUM.findall(_plain(cell))


def split_row(line):
    """The cells of one Markdown table row, as a reader sees them: without the backslashes that protect a character. An escaped | does not end a cell, also between backticks."""
    cells, cur, i = [], "", 0
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    while i < len(body):
        c = body[i]
        if c == "\\" and body[i + 1:i + 2] and body[i + 1] in safetext.PUNCTUATION:
            cur += body[i + 1]; i += 2
            continue
        if c == "|":
            cells.append(cur.strip()); cur = ""
        else:
            cur += c
        i += 1
    if cur.strip():
        cells.append(cur.strip())
    return cells


def markdown_tables(text):
    """Every pipe table in the text, as lists of rows (the --- separator row left out)."""
    tables, cur = [], []
    for line in text.split("\n") + [""]:
        if line.startswith("|"):
            if not (re.fullmatch(r"[|\s:\-]+", line) and "-" in line):
                cur.append(split_row(line))
        elif cur:
            tables.append(cur); cur = []
    return tables


def _cell_key(cell):
    text = re.sub(r"<br\s*/?>", " ", str(cell))
    text = re.sub(r"\\([\\`*_{}\[\]()#+.!|<>~$-])", r"\1", text)
    return " ".join(re.sub(r"\*\*|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)|`", "", text).split())


def cell_differences(csv_rows, md_rows):
    """Cells whose text differs between a CSV and its Markdown table: [(row, column, csv, markdown)]."""
    out = []
    for r in range(max(len(csv_rows), len(md_rows))):
        a = csv_rows[r] if r < len(csv_rows) else None
        b = md_rows[r] if r < len(md_rows) else None
        if a is None or b is None:
            out.append((r, None, a, b))
            continue
        for c in range(max(len(a), len(b))):
            x, y = (a[c] if c < len(a) else ""), (b[c] if c < len(b) else "")
            if _cell_key(x) != _cell_key(y):
                out.append((r, c, x, y))
    return out


class PageNumbers:
    """The numbers a page prints as (digits, box) lists: stored order, and line by line with raised exponents put
    back behind the number they belong to."""

    def __init__(self, page):
        self.number, spans = page.number, []
        for b in page.get_text("rawdict")["blocks"]:
            for l in b.get("lines", []):
                dx, dy = l.get("dir", (1, 0))
                for s in l["spans"]:
                    if s["chars"]:
                        spans.append((s, dx, dy))
        # a table set sideways is read along its own text direction
        turned = sum(len(s["chars"]) for s, dx, dy in spans if abs(dy) > 0.9)
        self.sideways = turned > 0.5 * sum(len(s["chars"]) for s, _, _ in spans) if spans else False
        chars, runs = [], []
        for s, dx, dy in spans:
            run = []
            for c in s["chars"]:
                x0, y0, x1, y1 = c["bbox"]
                ox, oy = c["origin"]
                if abs(dy) > 0.9:
                    x0, x1 = sorted((y0 * dy, y1 * dy)); oy = -ox * dy
                run.append({"c": c["c"], "x0": x0, "x1": x1, "y": oy, "size": s["size"], "raised": False})
            chars += run + [None]
            runs.append([c for c in run if c["c"].strip()])
        self._attach_scripts([r for r in runs if r])
        rows = []
        for c in sorted((c for c in chars if c and c["c"].strip()), key=lambda c: c["y"]):
            if rows and c["y"] - rows[-1][0]["y"] <= 0.25 * c["size"]:
                rows[-1].append(c)
            else:
                rows.append([c])
        visual = []
        for r in rows:
            visual += sorted(r, key=lambda c: c["x0"]) + [None]
        self.stored, self.visual = self._numbers(chars), self._numbers(visual)
        self.lines = [(r[0]["y"], r[0]["size"], self._words(sorted(r, key=lambda c: c["x0"]))) for r in rows]

    @staticmethod
    def _attach_scripts(runs):
        """Move each raised or lowered small run onto the baseline of the larger text that ends where the run starts."""
        ends = {}
        for run in runs:
            for c in run:
                ends.setdefault(int(c["x1"] // 4), []).append(c)
        for run in runs:
            first = run[0]
            best = None
            for k in range(int(first["x0"] // 4) - 2, int(first["x0"] // 4) + 2):
                for d in ends.get(k, ()):
                    gap, dy = first["x0"] - d["x1"], abs(d["y"] - first["y"])
                    if d["size"] > 1.15 * first["size"] and -0.15 * d["size"] <= gap <= 0.6 * first["size"] \
                            and 0.05 * d["size"] < dy <= 0.7 * d["size"] and (best is None or dy < best[0]):
                        best = (dy, d)
            if best:
                run_y = best[1]["y"]
                for c in run:
                    c["y"], c["raised"] = run_y, True

    @staticmethod
    def _words(chars):
        """[(word, x0, x1)] of one printed line, split where the letters leave a gap."""
        words, cur = [], []
        for c in chars + [None]:
            if c is None or (cur and (c["x0"] - cur[-1]["x1"] > 0.15 * max(c["size"], cur[-1]["size"]) or c["raised"] != cur[-1]["raised"])):
                if cur:
                    for m in WORD.finditer(_plain("".join(x["c"] for x in cur)).lower()):
                        words.append((m.group(), cur[0]["x0"], cur[-1]["x1"]))
                cur = []
            if c is not None:
                cur.append(c)
        return words

    def words_left_of(self, box):
        """[(word, x0)] printed on the same line as a number, to its left."""
        x0, _, y, _ = box
        return [(w, a) for ly, size, ws in self.lines if abs(ly - y) <= 0.3 * size for w, a, b in ws if b <= x0 + 1]

    def _numbers(self, chars):
        text, owner, prev = "", [], None
        for c in chars:
            if c is None:
                continue
            sup = c["c"] in _SUP
            if prev is not None and (abs(c["y"] - prev["y"]) > 0.25 * c["size"] or sup != (prev["c"] in _SUP)
                                     or c["raised"] != prev["raised"] or c["x0"] < prev["x0"] - 1
                                     or c["x0"] - prev["x1"] > 0.15 * max(c["size"], prev["size"])):
                text += " "; owner.append(None)
            t = _SUP[c["c"]] if sup else _plain(c["c"]) or " "
            text += t
            owner += [c] * len(t)
            prev = c
        out = []
        cleaned, keep = "", []
        for i, ch in enumerate(text):
            if ch == "," and text[i - 1:i].isdigit() and re.match(r"\d{3}(?!\d)", text[i + 1:i + 5]):
                continue
            cleaned += ch; keep.append(owner[i])
        for m in NUM.finditer(cleaned):
            cs = [c for c in keep[m.start():m.end()] if c]
            if cs:
                out.append((m.group(), (cs[0]["x0"], cs[-1]["x1"], cs[0]["y"], self.number)))
        return out


def _find(seq, want):
    n = len(want)
    return [i for i in range(len(seq) - n + 1) if seq[i][0] == want[0] and all(seq[i + k][0] == want[k] for k in range(1, n))]


def check_row(per_cell, streams):
    """How a row's numbers sit on the page: ("ok", boxes of each hit), ("order" or "value", numbers printed instead) or
    ("unmatched", None). per_cell: the numbers of each cell; streams: lists of (digits, box)."""
    want = [n for c in per_cell for n in c]
    starts = [sum(len(c) for c in per_cell[:k]) for k, c in enumerate(per_cell) if c]
    for seq in streams:
        # columns run left to right; a run that jumps back left has crossed into the next printed row
        hits = [i for i in _find(seq, want) if all(seq[i + a][1][0] < seq[i + b][1][0] for a, b in zip(starts, starts[1:]))]
        if hits:
            return "ok", [[seq[i + k][1] for k in range(len(want))] for i in hits]
    n, bag = len(want), sorted(want)
    groups = [tuple(c) for c in per_cell if c]
    for seq in streams:
        for i in range(len(seq) - n + 1):
            got = [seq[i + k][0] for k in range(n)]
            # the same cells in another order; a rotation of the whole row is a window that starts mid-row
            if sorted(got) == bag and _cells_permuted(got, groups) and (
                    len(groups) == 2 or not any(got == want[k:] + want[:k] for k in range(1, n))):
                return "order", got
    best = None
    if n >= 4:
        for seq in streams:
            for i in range(len(seq) - n + 1):
                got = [seq[i + k][0] for k in range(n)]
                same = sum(a == b for a, b in zip(got, want))
                if same >= max(3, n - 2) and (best is None or same > best[0]):
                    best = (same, got)
    return ("value", best[1]) if best else ("unmatched", None)


def _cells_permuted(got, groups):
    """Is `got` the cells' number groups in some order, each group kept together?"""
    left, i = list(groups), 0
    while i < len(got):
        g = next((g for g in sorted(left, key=len, reverse=True) if tuple(got[i:i + len(g)]) == g), None)
        if g is None:
            return False
        left.remove(g); i += len(g)
    return not left


def column_outliers(rows):
    """Cells printed under another column than the one they are published in. rows: [(row index, {column: box})]."""
    cols = {}
    for r, cells in rows:
        for c, box in cells.items():
            cols.setdefault(c, []).append((r, box))
    span = {c: (statistics.median(b[0] for _, b in v), statistics.median(b[1] for _, b in v)) for c, v in cols.items() if len(v) >= 3}
    out = []
    for c, v in cols.items():
        if c not in span:
            continue
        for r, (x0, x1, *_) in v:
            lo, hi = span[c]
            if x1 > lo - 2 and x0 < hi + 2:
                continue
            other = [k for k, (a, b) in span.items() if k != c and min(x1, b) - max(x0, a) > 0.6 * min(x1 - x0, b - a)]
            if other:
                out.append((r, c, other[0]))
    return out


def _label_words(row, first):
    return WORD.findall(" ".join(_plain(re.sub(r"[*`_^{}]", " ", c)) for c in row[:first]).lower())


def left_edge(rows, beside):
    """Where the table's labels start: beside a table in the right column, the same lines also print the left column's
    text. beside: [(row, its first numeric column, [(word, x0)] to the left of its numbers)]."""
    starts = [max(xs) for r, first, words in beside if (own := _label_words(rows[r], first)) and (xs := [x for w, x in words if w == own[0]])]
    return statistics.median(starts) - 5 if starts else float("-inf")


def label_mismatch(rows, r, first, printed):
    """The other row whose label is printed beside row r's numbers, or None. first: r's first numeric column."""
    label = lambda q: set(_label_words(rows[q], first))
    own, vocab = label(r), set().union(*(label(q) for q in range(len(rows))))
    beside = {w for w in printed if w in vocab}
    if not own or not beside or not any(re.search(r"[a-z]", w) for w in beside):
        return None
    score = lambda q: len(beside & label(q)) - 0.5 * len(label(q) - beside)
    best = max((q for q in range(len(rows)) if q != r and label(q) != own), key=score, default=None)
    return best if best is not None and beside <= label(best) and not beside <= own and score(best) > score(r) else None


def check_table(rows, pages, merged_rows=(), skip_header=1):
    """Check one table's body rows (lists of cells) against the PageNumbers of the pages that can hold it.

    wrong: rows the page prints with other numbers or in another order, or does not print although it prints the rest
    of the table. unmatched: rows of a table whose layout could not be lined up with the page."""
    res = {"rows": 0, "checked": 0, "unmatched": [], "wrong": [], "columns": []}
    streams = [s for p in pages for s in (p.stored, p.visual)]
    placed, labelled, by_number = [], [], {p.number: p for p in pages}
    for r, row in enumerate(rows):
        if r < skip_header:
            continue
        per_cell = [cell_numbers(c) for c in row]
        if sum(bool(c) for c in per_cell) < 2:
            continue
        res["rows"] += 1
        kind, got = check_row(per_cell, streams)
        if kind != "ok" and per_cell[0] and sum(bool(c) for c in per_cell[1:]) >= 2 and not re.match(r"[-+±~≈<>(*\s]*[\d.]", row[0]):
            # numbers inside a text label (a note mark, a wrapped name) can print apart from the row's values
            kind2, got2 = check_row([[]] + per_cell[1:], streams)
            if kind2 == "ok":
                kind, got, per_cell = kind2, got2, [[]] + per_cell[1:]
        if kind != "ok":
            # a value spanning several rows is repeated in each of them here but printed once, beside one of them
            near = [rows[q] for q in (r - 1, r + 1) if skip_header <= q < len(rows)]
            own = [[] if any(c < len(q) and q[c] == row[c] for q in near) else nums for c, nums in enumerate(per_cell)]
            if own != per_cell and sum(bool(c) for c in own) >= 2:
                kind2, got2 = check_row(own, streams)
                if kind2 == "ok":
                    kind, got, per_cell = kind2, got2, own
        if kind == "ok":
            res["checked"] += 1
            if len(got) == 1 and r not in merged_rows:
                k, boxes = 0, {}
                for c, nums in enumerate(per_cell):
                    if nums and re.match(r"[-+±~≈<>(*\s]*[\d.]", _plain(row[c])):
                        first, last = got[0][k], got[0][k + len(nums) - 1]
                        boxes[c] = (first[0], max(first[1], last[1]), *first[2:])
                    k += len(nums)
                placed.append((r, boxes))
                first = next((c for c in boxes if c > 0), None)
                if first is not None:
                    labelled.append((r, first, by_number[boxes[first][3]].words_left_of(boxes[first])))
        elif kind == "unmatched":
            res["unmatched"].append(r)
        else:
            res["wrong"].append((r, kind, [n for c in per_cell for n in c], got))
    edge = left_edge(rows, labelled)
    for r, first, beside in labelled:
        other = label_mismatch(rows, r, first, [w for w, x in beside if x >= edge])
        if other is not None:
            res["wrong"].append((r, "label", rows[r][:first], rows[other][:first]))
    if res["checked"] >= 3 and len(res["unmatched"]) <= max(2, 0.2 * res["rows"]):
        # the page can be read for the rest of the table, so a row it does not print is a wrong row
        res["wrong"] += [(r, "not found", [n for c in rows[r] for n in cell_numbers(c)], None) for r in res["unmatched"]]
        res["unmatched"] = []
    res["columns"] = column_outliers(placed)
    return res


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def _table_pages(t, n_pages):
    """The 1-based pages a table can print on: the ones the manifest names and the page after each."""
    named = [int(x) for x in [t.get("page")] + list(t.get("pages") or []) if str(x).isdigit()]
    return sorted({q for x in named for q in (x, x + 1) if 0 < q <= n_pages}) or list(range(1, n_pages + 1))


def run(O, man, doc, ocr=False):
    """(report lines, failures, warnings) for every published table. ocr: the page text is itself a machine reading of
    a scan, so a row that differs from it is something to look at on the image, not a proven error."""
    lines, failures, warnings = [], [], []
    tdir = O / "tables"
    paper_tables = markdown_tables((O / "paper.md").read_text())
    page_nums, no_csv, cell_bad, wrong, unmatched, columns = {}, [], [], [], [], []

    def on_pages(rows, pages, merged_rows):
        for q in pages:
            if q not in page_nums:
                page_nums[q] = PageNumbers(doc[q - 1])
        return check_table(rows, [page_nums[q] for q in pages], merged_rows)

    rows_n = checked = 0
    for t in man.get("tables", []):
        name = t.get("id")
        f = tdir / f"{name}.csv"
        if not f.exists():
            no_csv.append(name)
            continue
        rows = read_csv(f)
        part = O / "parts" / f"{name}.md"
        part_text = part.read_text() if part.exists() else ""
        for where, tabs in ((f"parts/{name}.md", markdown_tables(part_text)), ("paper.md", paper_tables)):
            diff = min((cell_differences(rows, m) for m in tabs), key=len, default=[(0, None, "table", "nothing")])
            cell_bad += [f"{f.name} row {r}" + (f", column {c + 1}" if c is not None else "") + f": CSV `{a}`, {where} `{b}`"
                         for r, c, a, b in diff[:5]]
        merged = re.search(r"\*Merged cells.*", part_text)
        merged_rows = {i for i, r in enumerate(rows) if merged and any(v and f'"{v}" spans' in merged.group() for v in r)}
        pages = _table_pages(t, len(doc))
        res = on_pages(rows, pages, merged_rows)
        for end, step in ((-1, 1), (0, -1)):        # a long table goes on for as many pages as print more of its rows
            while res["checked"] < res["rows"] and 0 < (q := pages[end] + step) <= len(doc):
                more = on_pages(rows, sorted([*pages, q]), merged_rows)
                if more["checked"] <= res["checked"]:
                    break
                pages, res = sorted([*pages, q]), more
        rows_n += res["rows"]; checked += res["checked"]
        for r, kind, want, got in res["wrong"]:
            what = {"order": "the page prints these numbers in another order", "value": "the page prints other numbers",
                    "label": "the page prints these numbers beside another label",
                    "not found": "the page prints no such row, though it prints the rest of the table"}[kind]
            if ocr:
                what = what.replace("the page prints", "the OCR text has")
            wrong.append(f"{f.name} row {r} (`{' | '.join(rows[r])[:90]}`): {what}" + (f" (`{' '.join(got)[:90]}`)" if got else ""))
        for r, c, k in res["columns"]:
            columns.append(f"{f.name} row {r}: `{rows[r][c]}` is published in column {c + 1} but printed under column {k + 1}")
        if res["unmatched"]:
            unmatched.append(f"{f.name} rows {', '.join(map(str, res['unmatched'][:8]))}")
    lines.append(f"- table cells, CSV against Markdown: {'OK' if not cell_bad else f'FAIL ({len(cell_bad)})'}")
    lines += [f"  - {b}" for b in cell_bad[:20]]
    if cell_bad:
        failures.append("table cells differ between CSV and Markdown")
    lines.append(f"- table rows found on the page with their numbers in the published order: {checked}/{rows_n}"
                 + (" (against OCR text)" if ocr else ""))
    lines += [f"  - {b}" for b in (wrong + columns)[:30]]
    if wrong or columns:
        if ocr:
            warnings.append(f"{len(wrong) + len(columns)} table row(s) differ from the OCR text (listed in section 2); check them on the page image")
        else:
            failures.append("table rows differ from the page")
    if unmatched:
        warnings.append(f"table rows not checked against the page, because their layout could not be lined up: {'; '.join(unmatched[:10])}")
    if no_csv:
        lines.append(f"- tables with no CSV: {', '.join(no_csv)}")
        warnings.append(f"{len(no_csv)} table(s) have no CSV and no cell check: {', '.join(no_csv)}")
    return lines, failures, warnings
