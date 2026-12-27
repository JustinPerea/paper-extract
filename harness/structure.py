"""What belongs together in paper.md: a caption and its figure or table, a heading and its place, a reference and its key. The words of two captions that were exchanged are all printed, so
only their place tells."""
import re
import unicodedata
from collections import Counter

import inplace
import signs

CAPTION = re.compile(r"\*\*(Figure|Table) ([^*\n]+?)(?:, part [^*\n]+)?\.\*\*")


def floats(md_lines, note_lines=()):
    """[{line, kind, number, ids, body, notes}] of each caption in paper.md, with what stands below it up to the next caption, heading or paragraph of the text."""
    out, now = [], None
    for n, l in enumerate(md_lines):
        s = l.strip()
        if m := CAPTION.match(s):
            if (part := re.search(r"\d([a-z])$", m.group(2).strip())) and (own := re.match(r"\s*\(([a-z])\)", s[m.end():])) and own.group(1) != part.group(1):
                now = {"line": n, "wrong": f"the title of part ({own.group(1)}) stands at part {m.group(2).strip()}"}
            now = {**({"wrong": now["wrong"]} if now and now.get("line") == n else {}), "line": n, "kind": m.group(1), "number": m.group(2).strip(), "ids": [], "body": [], "notes": [], "next": []}
            out.append(now)
        elif s.startswith("#"):
            now = None
        elif now is not None:
            now["ids"] += re.findall(r"`?(?:figures|tables)/((?:fig|table|unnumbered)[\w.-]*?)(?:_\d+)?\.(?:png|jpe?g|csv)", s) if s.lstrip("*").startswith(("Image", "Data")) else []
            if s.startswith("|"):
                now["body"].append(n)
            elif re.match(r"\*?(?:Table )?notes?\b", s, re.I) or n in note_lines and len(s.split()) > 5 and s[0] not in "*!`>":
                now["notes"].append(n)
            elif now["body"] and not now["next"] and s and s[0] not in "*!`>[":
                now["next"].append(n)          # the paragraph behind a table: its note without the word "Note", or the text
    return out


def captions(blocks, man, place):
    """Captions that stand at another figure or table: [(line, what is wrong)]. place(lines): where the PDF prints the words of these lines (their middle), or None."""
    bad = []
    number = {x["id"]: str(x.get("number") or "") for k in ("figures", "tables") for x in man.get(k) or []}
    known = Counter(number.values())
    for i, b in enumerate(blocks):
        if b.get("wrong"):
            bad.append((b["line"], b["wrong"]))
        said = b["number"].replace("(", "").strip()
        for f in b["ids"][:1]:
            if number.get(f) and number[f] != said and known[said]:
                bad.append((b["line"], f"the caption of {b['kind']} {said} stands at the file of {b['kind']} {number[f]}"))
        if b["kind"] == "Table" and not b["body"] and not b["ids"] and i + 1 < len(blocks) and any(t.get("number") == said for t in man.get("tables") or []) \
                and any(o["kind"] == "Table" and o["body"] and not o is b for o in blocks[i + 1:i + 2]):
            bad.append((b["line"], f"the caption of Table {said} has no table behind it"))
    # two bodies, or two notes, that are each nearer to the other one's caption
    for part in ("body", "notes", "next"):
        at = [(b, place([b["line"]] if part != "next" else b["body"]), place(b[part])) for b in blocks if b[part]]
        at = [x for x in at if x[1] is not None and x[2] is not None]
        for i, (b, c, p) in enumerate(at):
            for d, e, q in at[i + 1:]:
                if b["kind"] == d["kind"] and abs(p - e) < abs(p - c) and abs(q - c) < abs(q - e):
                    bad.append((b["line"], f"what stands below {b['kind']} {b['number']} is printed at {d['kind']} {d['number']}, and the other way round"))
        # of tables, also when a caption is too short to tell: what stands below them in the order of the PDF
        known = [(b["line"], p) for b, p in ((b, place(b[part])) for b in blocks if b["kind"] == "Table" and b[part] and part != "next") if p is not None]
        if len(known) > 1:
            said = {b["line"]: b["number"] for b in blocks}
            bad += [(n, f"what stands below Table {said[n]} is out of the PDF's order") for n in in_order(known) if n not in {x for x, _ in bad}]
    return bad


def in_order(items):
    """Of these [(line, place in the PDF)] the lines that are out of the PDF's order."""
    items = [x for x in items if x[1] is not None]
    return [items[i][0] for i in inplace.out_of_order([p for _, p in items])]


def reference_keys(lines, norm, printed):
    """Entries of the reference list whose key names another work, or that stand there twice: [(line, what is wrong)]. lines: [(line, text)]; printed(entry): how often the PDF
    prints these words."""
    bad, seen = [], {}
    for n, l in lines:
        m = re.match(r"- (?:\*\*)?\[([^\]]+)\](?:\*\*)?\s+(.{20,})", l)
        if not m:
            continue
        entry = norm(m.group(2))
        key = [w for w in norm(m.group(1)) if len(w) > 2 and w not in ("and", "others")]
        joined = "".join(entry)
        if any(c.isalpha() for c in m.group(1)) and re.search(r"(?:19|20)\d\d", m.group(1)) and len(key) > 1 and entry and not joined.startswith("2"):
            absent = [w for w in key if re.sub(r"(?<=\d{4})[a-z]$", "", w) not in joined]
            if absent:
                bad.append((n, f"the key [{m.group(1)}] does not fit its entry"))
        if (first := seen.setdefault(joined, n)) != n and printed(joined) < 2:
            bad.append((n, f"the same entry as in line {first + 1}"))
    return bad


def own_words(folder, norm):
    """Every three words in a row of the sentences that this program writes itself into paper.md, read from its own code, so that the list never lags behind it."""
    import ast
    out = set()
    for f in sorted(folder.glob("*.py")):
        if f.name in ("validate.py", "plain_words.py", "cli.py", "signs.py", "inplace.py", "structure.py", "meaning.py", "agentnums.py", "extract_table.py"):
            continue          # these write no text into paper.md
        for x in ast.walk(ast.parse(f.read_text())):
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and len(x.value) > 12:
                w = norm(x.value)
                out |= set(zip(w, w[1:], w[2:]))
    return out


def foreign(lines, grams, joined, norm):
    """Sentences in these [(line, text)] that neither the PDF nor this program has: [(line, sentence)]. They stand where no other check reads: in a block of code, a quotation, or before the
    first heading. grams: every three words in a row that are known."""
    bad = []
    for n, l in lines:
        if re.search(r"\\[A-Za-z]", l) and not re.search(r"(?:\b[a-z]{2,}\s+){4}", l):          # a formula in LaTeX
            continue
        l = re.sub(r"^\W*\*\*[^*]{3,60}:\*\*|\brow (?:\d+|\"[^\"]*\"): \"[^\"]*\" spans [^;]*? through [^;]*", " ", l)          # our labels, and our list of merged cells
        l = re.sub(r"(?:^|(?<=· ))(?:title|[xy]-axis): ", "", l)
        quoted = re.findall(r"\"([^\"]*)\"", l)
        l = re.sub(r"\"[^\"]*\"", " ", l) + "".join(f" ; {q}" for q in quoted)
        l = re.sub(r"<(?:https?|mailto)[^>]*>|\(page \d+ of the PDF[^)]*\)|`[\w./-]+\.(?:png|csv|json|pdf|jsonl|md)`|https?://\S+", " ", l)
        for t in re.split(r"(?<=[.!?])\s+|[;·]|\s—\s", l):
            w = norm(t)
            if sum(len(x) > 1 and x.isalpha() for x in w) < 4 or sum(len(x) > 2 and x.isalpha() for x in w) < 3:
                continue
            g = list(zip(w, w[1:], w[2:]))
            if l.startswith("- ") and any(len(x) == 1 for x in w):          # letters of a drawing between the words of a list: half of the pairs of words have to be known
                pairs, words = {p for x in grams for p in (x[:2], x[1:])}, [x for x in w if len(x) > 1]
                if sum(p in pairs for p in zip(words, words[1:])) * 2 >= len(words) - 1:
                    continue
            if sum(x in grams for x in g) < 0.34 * len(g) and "".join(w) not in joined:
                bad.append((n, t.strip()))
    return bad


def moved_floats(blocks):
    """Of the figures and of the tables those that stand behind one with a higher number: [(line, what is wrong)]. A PDF prints them in order; the caller leaves out a paper that does not."""
    bad = []
    for kind in ("Figure", "Table"):
        mine = [b for b in blocks if b["kind"] == kind and b["number"].isdigit()]
        bad += [(mine[i]["line"], f"{kind} {mine[i]['number']} is out of order") for i in inplace.out_of_order([int(b["number"]) + 0.001 * i for i, b in enumerate(mine)])]
    return bad


def moved_marks(md_lines, marked, norm, skip=(), raw=""):
    """Marks of notes, [^2], that stand behind another word than the raised number in the PDF: [(line, what is wrong)]. marked: the pages with ^{...} for what is raised."""
    text = [" ".join(norm(re.sub(r"\[\^\w+\]", lambda m: " markofnote" + m.group()[2:-1] + " ", l))) if n not in skip else "" for n, l in enumerate(md_lines)]
    behind = {}
    for t in marked:
        for m in re.finditer(r"([^\W\d_]+\W{1,3}[^\W\d_]{2,})[^\w\s^]*\s?\^\{\s*(\d+)\s*\}", t):
            behind.setdefault(m.group(2), set()).add(" ".join(norm(m.group(1))))
    bad = []
    for n, l in enumerate(text):
        for m in re.finditer(r"(\S+ \S+) markofnote(\d+)\b", l):
            words = behind.get(m.group(2), ())
            if any(f" {m.group(1)}{gap}{m.group(2)} " in raw for gap in ("", " ")):
                continue
            if len(words) == 1 and (right := next(iter(words))) != m.group(1) and " " in right:
                # the words that carry the mark in the PDF stand near by without it
                near = " \n ".join(text[max(0, n - 6):n + 7])
                if len(re.findall(rf"\b{re.escape(right)}\b", near)) == 1 and not re.search(rf"\b{re.escape(right)} markofnote", near):
                    bad.append((n, f"the mark of note {m.group(2)} stands behind {m.group(1)!r}, the PDF prints it behind {right!r}"))
    return bad


def _flat(t):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", signs.markdown(t.translate(signs._UP).translate(signs._DOWN))).lower())


def numbers_nowhere(lines, printed):
    """Numbers of two or more digits, also inside a formula, that the PDF prints neither behind the four letters before them nor before the four letters behind them: [(line, text)]."""
    said = Counter(m for _, l in lines for m in re.findall(r"(?<![\w.])\d[\d.]*\d(?!\w)", signs.markdown(l)))
    plain, printed, bad = signs._plain(printed.translate(signs._UP).translate(signs._DOWN)).lower(), _flat(printed), []
    for n, l in lines:
        t = signs.markdown(re.sub(r"\[\^\w+\]|\((?:pages? \d+|see )[^)]*\)|Printed label: .*|[Pp]rinted across pages \d+\W\d+|\brow (?:\d+|\"[^\"]*\"): .*? spans .*? through .*|\*\*Eqs?\. [^*]*\*\*", " ", l)).translate(signs._UP).translate(signs._DOWN)
        for m in re.finditer(r"(?<![\w.])\d[\d.]*\d(?!\w)", t):
            before, number, behind = _flat(t[max(0, m.start() - 30):m.start()])[-4:], re.sub(r"\D", "", m.group()), _flat(t[m.end():m.end() + 30])[:4]
            if re.search(r"[\^_]\{?[-+−±]?\s?$", t[:m.start()]) or len(before) < 3 and len(behind) < 3:          # a script: signs.py compares those
                continue
            if before + number in printed or number + behind in printed:
                continue
            if len(re.findall(r"\b[^\W\d_]{3,}\b", l)) < 8 and said[m.group()] <= len(re.findall(rf"(?<![\d.]){re.escape(m.group())}(?![\d])", plain)):          # a formula on its own line; the PDF has the number as often, so at most it stands elsewhere
                continue
            n0 = rf"(?<![\d.]){re.escape(m.group())}(?!\d)"          # scripts and lines can print in another order: then one letter beside it does
            if not (before and re.search(re.escape(before[-1]) + r"[^\w.]*" + n0, plain) or behind and re.search(n0 + r"[^\w.]*" + re.escape(behind[0]), plain)):
                bad.append((n, " ".join(t[max(0, m.start() - 30):m.end() + 20].split())))
    return bad


def own_vocabulary(folder):
    """The words of the sentences that this program writes into paper.md, read from its own code."""
    import ast
    out = set()
    for f in sorted(folder.glob("*.py")):
        if f.name in ("validate.py", "plain_words.py", "cli.py", "signs.py", "inplace.py", "structure.py", "passages.py", "meaning.py", "agentnums.py", "extract_table.py"):
            continue
        for x in ast.walk(ast.parse(f.read_text())):
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and " " in x.value:
                out |= set(re.findall(r"[a-z]+", x.value.lower()))
    return out


def payloads(lines, vocabulary, page, norm):
    """What stands behind a label of this program, "Data:" or "**Extraction note:**", and is neither its own words nor the paper's: [(line, text)]. lines: [(line, text)] without the lines of
    an agent's file. A label alone excuses nothing."""
    bad = []
    for n, l in lines:
        l = re.sub(r"`[^`]*`|<https?:[^>]*>|\]\([^)]*\)|https?://\S+", " ", l)
        for t in re.split(r"(?<=[.!?:;])\s+|[;·|]|\s—\s", l):
            w = norm(t)
            strange = [x for x in w if len(x) > 2 and x.isalpha() and x not in vocabulary and x.removesuffix("s") not in vocabulary]
            if strange and not page.count("".join(w)):
                bad.append((n, t.strip()))
    return bad
