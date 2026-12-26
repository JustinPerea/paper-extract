"""Text and numbers that stand where no other check reads."""
import re
import unicodedata
from collections import Counter

import signs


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
        quoted = re.findall(r"\"([^\"]*)\"", l)
        l = re.sub(r"\"[^\"]*\"", " ", l) + "".join(f" ; {q}" for q in quoted)
        l = re.sub(r"<(?:https?|mailto)[^>]*>|\(page \d+ of the PDF[^)]*\)|`[\w./-]+\.(?:png|csv|json|pdf|jsonl|md)`|https?://\S+", " ", l)
        for t in re.split(r"(?<=[.!?])\s+|[;·]|\s—\s", l):
            w = norm(t)
            if sum(len(x) > 1 and x.isalpha() for x in w) < 4 or sum(len(x) > 2 and x.isalpha() for x in w) < 3:
                continue
            g = list(zip(w, w[1:], w[2:]))
            if sum(x in grams for x in g) < 0.34 * len(g) and "".join(w) not in joined:
                bad.append((n, t.strip()))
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
