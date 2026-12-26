"""Scanned papers: where the text is OCR, and the repairs an agent makes to it from the page images.

The text checks can only compare paper.md with the PDF's text. On a scan that text is itself a machine reading, so
agreement says nothing about the printed page. The OCR text stays the baseline for those checks (work/paper_ocr.md);
what an agent read from the page images replaces parts of it, and every replacement is listed with the OCR text it
replaced (out/ocr_repairs.json). validate.py rebuilds paper.md from the two, so nothing else can differ.
"""
import json
import re

import pymupdf

from safetext import settle
from tablecheck import markdown_tables


def _covered_by_image(page):
    """Drawing order number of the last opaque image over nearly the whole page; text drawn before it cannot be seen."""
    boxes = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info() if not i.get("has-mask")]
    last = -1
    for k, (kind, box) in enumerate(page.get_bboxlog()):
        r = pymupdf.Rect(box)
        if kind == "fill-image" and abs(r & page.rect) >= 0.8 * abs(page.rect) and any(abs(r & b) >= 0.95 * abs(r) for b in boxes):
            last = k
    return last


def hidden_text_pages(doc):
    """1-based pages whose text is mostly invisible: an OCR layer is drawn unpainted over the page image, or under it."""
    pages = []
    for page in doc:
        under = _covered_by_image(page)
        hidden = total = 0
        for span in page.get_texttrace():
            n = sum(1 for ch in span["chars"] if chr(ch[0]).strip())
            total += n
            hidden += n if span["type"] == 3 or span["seqno"] < under else 0
        if total and hidden >= 0.5 * total:
            pages.append(page.number + 1)
    return pages


def is_scan(doc):
    return len(hidden_text_pages(doc)) >= 0.5 * max(1, len(doc))


def load_list(path, keys):
    """(entries, problems) of an agent JSON file holding a list of objects with these keys."""
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text())
    except ValueError as ex:
        return [], [f"agent/{path.name} is not valid JSON: {ex}"]
    if not isinstance(data, list):
        return [], [f"agent/{path.name} must be a JSON list"]
    good, problems = [], []
    for i, e in enumerate(data):
        if isinstance(e, dict) and all(isinstance(e.get(k), t) for k, t in keys.items()):
            good.append(e)
        else:
            problems.append(f"agent/{path.name}[{i}] needs {', '.join(f'{k} ({t.__name__})' for k, t in keys.items())}")
    return good, problems


def load_fixes(P):
    fixes, problems = load_list(P / "agent/ocr_fixes.json", {"page": int, "ocr": str, "printed": str})
    problems += [f"agent/ocr_fixes.json: an entry for page {f['page']} has an empty \"ocr\" text" for f in fixes if not f["ocr"]]
    counted = lambda f: type(f.get("count", 1)) is int and f.get("count", 1) > 0
    problems += [f"agent/ocr_fixes.json: the \"count\" of {f['ocr'][:60]!r} must be a whole number above 0" for f in fixes
                 if f["ocr"] and not counted(f)]
    return [{**f, "printed": settle(f["printed"])} for f in fixes if f["ocr"] and counted(f)], problems


def apply_fixes(text, fixes, used=None):
    """The OCR text with each fix applied in file order; used counts how often each one matched."""
    for i, f in enumerate(fixes):
        n = text.count(f["ocr"])
        if n:
            text = text.replace(f["ocr"], f["printed"]).strip()
            if used is not None:
                used[i] = used.get(i, 0) + n
    return text


def unused_fixes(fixes, used):
    """Fixes that did not match the OCR text as often as they say (once, unless they give a count)."""
    return [f"agent/ocr_fixes.json: {f['ocr'][:60]!r} (page {f['page']}) occurs {used.get(i, 0)} times in the OCR text, "
            f"expected {f.get('count', 1)}" for i, f in enumerate(fixes) if used.get(i, 0) != f.get("count", 1)]


def table_rows(text):
    """Rows of the one pipe table in agent/tables/<id>.md, padded to equal width; None when there is not exactly one."""
    tables = markdown_tables(text)
    if len(tables) != 1:
        return None
    width = max(len(r) for r in tables[0])
    return [r + [""] * (width - len(r)) for r in tables[0]]


def repair_blocks(blocks, ocr_of, fixes, expand):
    """(published blocks, OCR blocks, repairs) of a paper. ocr_of: {block: (kind, id, page, the OCR text's version)} for
    the tables and equations an agent read from the page; everything else changes only where a fix matches the paper's own
    text. Each repaired OCR text carries a mark, which place_repairs turns into its offset."""
    published, ocr, repairs = [], [], []

    def repair(kind, was, new, **about):
        repairs.append({"kind": kind, **about, "ocr": was, "published": expand(new)})
        return f"\x01{len(repairs) - 1}\x02{was}"

    def fix_text(x):
        new = apply_fixes(x, fixes)
        return (new, repair("text", x, new)) if new != x else (x, x)

    for x in blocks:
        # of a figure or table block, the first line is the printed caption; what follows is the harness's or the agent's
        caption, gap, body = x.partition("\n\n") if x.startswith(("**Figure ", "**Table ")) else ("", "", x)
        new, old = fix_text(caption)
        if x in ocr_of:
            kind, oid, page, was = ocr_of[x]
            old += gap + repair(kind, was.removeprefix(caption + gap), body, id=oid, page=page)
            new += gap + body
        elif caption or x.startswith(("**Eq. ", "**Unnumbered equation ", "ZZPART")):
            old, new = old + gap + body, new + gap + body
        else:
            new, old = fix_text(x)
        published.append(new)
        ocr.append(old)
    return published, ocr, repairs


def place_repairs(marked, repairs):
    """The OCR text without the marks of repair_blocks, and each repair's offset in it ("at")."""
    text, *rest = re.split(r"\x01(\d+)\x02", marked)
    for k, following in zip(rest[::2], rest[1::2]):
        repairs[int(k)]["at"] = len(text)
        text += following
    return text


def check_repairs(P, ocr_md, published):
    """(report lines, problems): rebuild paper.md from the OCR text and the listed repairs."""
    from views import links_of
    path = P / "out/ocr_repairs.json"
    repairs = json.loads(path.read_text()) if path.exists() else []
    fixes, problems = load_fixes(P)
    used, pos, built, lines = {}, 0, "", []
    for r in repairs:
        at = r.get("at", -1)
        if at < pos or not ocr_md.startswith(r["ocr"], at):
            problems.append(f"repair of {r.get('id') or r['kind']}: its OCR text is not at its place in work/paper_ocr.md")
            continue
        built += ocr_md[pos:at] + r["published"]
        pos = at + len(r["ocr"])
        if r["kind"] == "text":
            if apply_fixes(r["ocr"], fixes, used) != r["published"]:
                problems.append(f"a paragraph differs from the OCR text by more than agent/ocr_fixes.json lists: {r['published'][:80]!r}")
        else:
            f = P / "agent" / f"{r['kind']}s" / f"{r['id']}.md"
            if not f.exists() or settle(f.read_text().strip(), links_of(P)) not in r["published"]:
                problems.append(f"{r['id']}: the published {r['kind']} is not agent/{r['kind']}s/{r['id']}.md")
    blank = lambda s: re.sub(r"\n{3,}", "\n\n", s)      # a paragraph a fix empties leaves its blank lines
    if blank(built + ocr_md[pos:]) != blank(published):
        problems.append("paper.md is not the OCR text plus the listed repairs")
    problems += unused_fixes(fixes, used)
    n = {k: sum(r["kind"] == k for r in repairs) for k in ("table", "equation")}
    lines.append(f"- repairs read from the page images: {len(fixes)} text fix{'' if len(fixes) == 1 else 'es'}, {n['table']} "
                 f"table{'' if n['table'] == 1 else 's'}, {n['equation']} equation{'' if n['equation'] == 1 else 's'}; paper.md equals the OCR text plus "
                 f"these repairs: {'OK' if not problems else 'FAIL'}")
    lines += [f"  - FAIL: {p}" for p in problems]
    show = lambda t: re.sub(r"\s*\n\s*", " ¶ ", t)[:100]
    lines += [f"  - p{f['page']}: `{show(f['ocr'])}` → `{show(f['printed'])}`" + (f" (×{f['count']})" if f.get("count", 1) != 1 else "")
              + (f": {f['why']}" if f.get("why") else "") for f in fixes]
    return lines, problems
