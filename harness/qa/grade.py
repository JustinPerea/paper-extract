#!/usr/bin/env python3
"""Grade reading-test answers against PDF-grounded gold answers.

usage: grade.py <paper_dir> [--set <name>] <condition>=<answers.json> [<condition>=<answers.json> ...]
Reads <paper_dir>/qa[/<name>]/questions.json (gold) and optional review.json in the same directory, which holds
hand verdicts for answers the rules cannot decide: {"<condition>": {"<qid>": {"verdict": "correct|wrong",
"why": "..."}}}. Writes <paper_dir>/qa[/<name>]/results.json and results.md.
Automatic verdicts: correct, wrong, not_found, review (needs a hand verdict).
"""
import json
import pathlib
import re
import sys
import unicodedata
from collections import Counter

_SUP_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
MULT = {
    "k": 1e3, "thousand": 1e3,
    "m": 1e6, "million": 1e6,
    "b": 1e9, "billion": 1e9,
    "t": 1e12, "trillion": 1e12,
}
_UNIT_WORDS = (
    r"million\s+(?:jpy|usd|eur|gbp|yen|dollars?|rmb)"
    r"|m\s+(?:jpy|usd|eur|gbp|rmb)"
    r"|100k\s+rmb"
    r"|percentage\s+points?"
    r"|pp(?:\s+of\s+gdp)?"
    r"|percent(?:age)?|%"
    r"|pf-days|deg\^?2|ev/c\^?2|cm\^?2/g|g/cm\^?2|cm\^?-2"
    r"|km/s|m/s|ms|us|μs|ns|secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|yrs?|years?|ma|ga|s|h|d"
    r"|px|pixels?|pts?|mm|cm|km|au|pc|mpc|ghz|mhz|khz|thz|hz|tb|gb|mb|kb|ppm"
    r"|jpy|usd|eur|gbp|yen|dollars?|rmb"
    r"|tokens?|cases?|params?|parameters?|points?|layers?|steps?|epochs?|iterations?|documents?|families|samples?|models?|times|fold"
    r"|test\s+error|validation\s+error|error|win\s+rate"
    r"|[x×]"
)
_QUAL_RE = re.compile(r"^(?:(?:approximately|about|around|roughly|nearly|circa)\b|approx\.?(?=\s|$)|[~≈∼])\s*", re.I)
_NEG_HEDGE_RE = re.compile(r"\b(?:not|no|never|neither|rather than|instead of|or|either|versus|vs)\b", re.I)


def _replace_sup(s):
    return re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+", lambda m: "^" + m.group(0).translate(_SUP_MAP), s)


def norm(s):
    s = _replace_sup(str(s))
    s = unicodedata.normalize("NFKC", s).lower()
    s = s.replace("−", "-").replace("–", "-").replace("—", "-").replace("’", "'").replace("′", "'")
    s = s.replace("->", " ").replace("→", " ").replace("·", " ").replace("×", "x")
    s = re.sub(r"_\{([^}]+)\}", r"_\1", s)
    s = re.sub(r"\^\{([^}]+)\}", r"^\1", s)
    s = re.sub(r"\\times\b", "x", s)
    s = re.sub(r"[_*`\"“”]", "", s)
    s = re.sub(r"[^\w.%/+\-√()^|<> ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def _strip_prose_parens(s):
    """Strip parenthetical clarifications preceded by whitespace, preserving math calls like sqrt(...) and / (...)."""
    prev = None
    out = str(s)
    while prev != out:
        prev = out
        out = re.sub(r"(?<=[^\s+\-*/^=({\[])\s+\([^()]*\)", "", out)
    return out.strip()


def _parse_quantity(s):
    """Parse a single quantity into (float_value, unit_kind), or None.

    unit_kind is one of: 'num', 'pct', 'pp', 'curr_m'.
    """
    raw = _replace_sup(str(s)).strip()
    raw = unicodedata.normalize("NFKC", raw).replace("−", "-").replace("–", "-").replace("—", "-")
    raw = re.sub(r"[_*`\"“”]", "", raw).strip().rstrip(".,;:")
    raw = _QUAL_RE.sub("", raw).strip()
    raw = re.sub(r"^([+-]?)\s*[$€£¥]\s*", r"\1", raw)
    # Trailing parenthetical clarification on a single quantity, e.g. "86% (85.7%)"
    m_paren = re.match(r"^([^()]+?)\s+\([^()]*\)\s*$", raw)
    if m_paren:
        head = _parse_quantity(m_paren.group(1))
        if head is not None:
            return head
    low = raw.lower()
    # Scientific notation: 2.83 x 10^9, 10^-3
    m_sci = re.fullmatch(
        rf"[+]?(?:(-?[\d,]*\.?\d+)\s*[x×*]\s*)?10\s*\^\s*([+-]?\d+)\s*(?:({_UNIT_WORDS})(?:\s+(?:{_UNIT_WORDS}))?)?",
        low,
    )
    if m_sci:
        base = float(m_sci.group(1).replace(",", "")) if m_sci.group(1) else 1.0
        exp = int(m_sci.group(2))
        u = (m_sci.group(3) or "").strip()
        uk = "pp" if u.startswith("pp") or "percentage point" in u else ("pct" if u in ("%", "percent", "percentage") else "num")
        return (base * (10.0 ** exp), uk)
    m_e = re.fullmatch(
        rf"[+]?(-?[\d,]*\.?\d+e[+-]?\d+)\s*(?:({_UNIT_WORDS})(?:\s+(?:{_UNIT_WORDS}))?)?",
        low,
    )
    if m_e:
        v = float(m_e.group(1).replace(",", ""))
        u = (m_e.group(2) or "").strip()
        uk = "pp" if u.startswith("pp") or "percentage point" in u else ("pct" if u in ("%", "percent", "percentage") else "num")
        return (v, uk)
    m = re.fullmatch(
        rf"[+]?(-?[\d,]*\.?\d+)\s*(?:(million\s+(?:jpy|usd|eur|gbp|yen|dollars?|rmb)|m\s+(?:jpy|usd|eur|gbp|rmb)|100k\s+rmb)|"
        rf"(thousand|million|billion|trillion|[kmbt](?=\s|$|[^a-z]))?\s*"
        rf"(?:(?:-\s*)?({_UNIT_WORDS})(?:\s+(?:{_UNIT_WORDS}))?)?)",
        low,
    )
    if not m:
        return None
    num_s = m.group(1).replace(",", "")
    if num_s in ("", "-", ".", "-."):
        return None
    v = float(num_s)
    curr_scale = (m.group(2) or "").strip()
    scale = (m.group(3) or "").strip()
    unit = (m.group(4) or "").strip()
    if curr_scale:
        return (v, "curr_m")
    if scale in MULT:
        v *= MULT[scale]
    if unit.startswith("pp") or "percentage point" in unit or unit in ("point", "points"):
        return (v, "pp")
    if unit in ("%", "percent", "percentage"):
        return (v, "pct")
    return (v, "num")


def quantity(s):
    """'64.3K tokens' -> 64300.0; '~108' -> 108.0; '86% (85.7%)' -> 86.0; None unless one quantity."""
    res = _parse_quantity(s)
    return res[0] if res is not None else None


def _leading_quantity(a):
    """Extract a leading quantity from '<qty> (<explanation>)' or a short 'expr = <qty>' without range/hedging."""
    res = _parse_quantity(a)
    if res is not None:
        return res
    s = str(a).strip()
    # 1. Leading quantity followed by a prose parenthetical clarification
    m = re.match(r"^([^();.]+?)\s+\(", s)
    if m:
        head = m.group(1).strip().rstrip(",;:")
        if not re.search(r"\d\s*[-–—]\s*\d|\b(?:or|to|between|vs\.?|versus)\b", head, re.I):
            q = _parse_quantity(head)
            if q is not None:
                return q
    # 2. Leading quantity followed by sentence/semicolon/comma elaboration
    m2 = re.match(r"^([^.;]+?)(?:\.\s+|\s*;\s*|,\s+)", s)
    if m2:
        head = _strip_prose_parens(m2.group(1)).strip().rstrip(",:")
        if head and not re.search(r"\d\s*[-–—]\s*\d|\b(?:or|to|between|vs\.?|versus)\b", head, re.I):
            q = _parse_quantity(head)
            if q is not None:
                return q
    # 3. Single short arithmetic clause ending in '= <qty>' or '≈ <qty>'
    if ". " not in s and len(s) <= 80:
        m_eq = re.search(r"[=≈]\s*([^=≈();]+?)\s*(?:\([^()]*\))?\.?$", s)
        if m_eq:
            rhs = m_eq.group(1).strip()
            if not re.search(r"\d\s*[-–—]\s*\d|\b(?:or|to|between|vs\.?|versus)\b", rhs, re.I):
                q = _parse_quantity(rhs)
                if q is not None:
                    return q
    return None


def _qty_match(a_pair, g_pair, tol):
    aq, au = a_pair
    gq, gu = g_pair
    eps = 1e-9 * max(1.0, abs(gq))
    if abs(aq - gq) <= tol + eps:
        return True
    # Fraction <-> percent/pp conversion when one side is explicit pct/pp and the other is a fraction in [-1, 1]
    if au in ("pct", "pp") and gu == "num" and abs(gq) <= 1.0:
        if abs(aq / 100.0 - gq) <= tol + eps:
            return True
    if gu in ("pct", "pp") and au == "num" and abs(aq) <= 1.0:
        if abs(aq * 100.0 - gq) <= tol + eps:
            return True
    return False


def _math_compact(s):
    s = norm(s)
    return re.sub(r"\s*([=+\-*/^|(),<>])\s*", r"\1", s)


def _first_clause_noparen(a):
    parts = re.split(r"\.\s+|:\s+|;\s+|\s+—\s+", str(a).strip(), maxsplit=1)
    head = _strip_prose_parens(parts[0]).strip().rstrip(",;:")
    return norm(head)


def items(s, strip_colon=False):
    parts = re.split(r";|,| and | or ", str(s))
    parts = [re.sub(r"^[^=]{1,12}=\s*", "", x) for x in parts]  # "λs = 0.2" -> "0.2"
    if strip_colon:
        parts = [re.sub(r"^[^:]{1,40}:\s*", "", x) for x in parts]
    return [re.sub(r"[\s_()]", "", norm(x)) for x in parts if norm(x)]


def auto(q, ans):
    a = str(ans).strip()
    unanswerable = norm(q["answer"]) == "not found"
    if not a or "not found" in a.lower():
        return "correct" if unanswerable and a else "not_found"
    if unanswerable:
        return "wrong"
    golds = [q["answer"]] + q.get("accept", [])
    if q["answer_type"] == "list":
        # "EO (Event Ordering)" names the same item as "EO": also compare without prose parentheticals
        variants = [items(a), items(_strip_prose_parens(a))]
        ordered = "order matters" in (q.get("notes") or "").lower()
        for g in golds:
            want = items(g)
            cands = list(variants)
            if ":" not in str(g):
                cands.append(items(a, strip_colon=True))
                cands.append(items(_strip_prose_parens(a), strip_colon=True))
            if any((got == want) if ordered else (Counter(got) == Counter(want)) for got in cands):
                return "correct"
        got = variants[0]
        return "review" if set(got) & set(items(q["answer"])) else "wrong"

    # Guard multi-part directional questions (e.g. "above or below") before parenthetical stripping
    q_low = (q.get("question") or "").lower()
    if "above or below" in q_low:
        acc_low = " ".join(str(x).lower() for x in golds)
        a_low = a.lower()
        if ("above" in acc_low and "below" in a_low and "above" not in a_low) or (
            "below" in acc_low and "above" in a_low and "below" not in a_low
        ):
            return "wrong"

    na = norm(a)
    na_noparen = norm(_strip_prose_parens(a))
    na_first = _first_clause_noparen(a)
    for g in golds:
        ng = norm(g)
        ng_np = norm(_strip_prose_parens(g))
        if not ng:
            continue
        if na == ng or (na_noparen and (na_noparen == ng or (ng_np and na_noparen == ng_np))):
            return "correct"
        if na_first and (na_first == ng or (ng_np and na_first == ng_np)) and (
            not _NEG_HEDGE_RE.search(na_first) or _NEG_HEDGE_RE.search(ng)
        ):
            return "correct"

    # Numeric path: apply q["tolerance"] only around primary gold; require exact match on numeric accept[]
    # (prevents tolerance stacking like 0.40 matching accept 0.42 when gold is 0.425 ± 0.02).
    primary_gp = _parse_quantity(q["answer"])
    if primary_gp is not None or q["answer_type"] == "number":
        acc_pairs = [gp for g in q.get("accept", []) if (gp := _parse_quantity(g)) is not None]
        if primary_gp is not None or acc_pairs:
            tol = q.get("tolerance") or 0
            ap = _leading_quantity(a)
            if ap is None and not re.search(r"\b(?:or|between|vs\.?|versus)\b", a, re.I):
                nums = re.findall(r"-?[\d,]*\.?\d+\s*[kmKM]?\b", _strip_prose_parens(a))
                ap = _parse_quantity(nums[0]) if len(nums) == 1 else None
            if ap is not None:
                matched = primary_gp is not None and _qty_match(ap, primary_gp, tol)
                if not matched:
                    for gp in acc_pairs:
                        # If an accept entry is a 100x pct/pp form of a fractional gold (e.g. '7%' / '25 points' for 0.07 / 0.25),
                        # require an explicit pct/pp unit on the answer so unitless '7' or '25' cannot false-pass.
                        if (
                            primary_gp is not None
                            and gp[1] in ("pct", "pp")
                            and primary_gp[1] == "num"
                            and abs(primary_gp[0]) <= 1.0
                            and abs(gp[0] / 100.0 - primary_gp[0]) <= tol + 1e-9
                            and ap[1] not in ("pct", "pp")
                        ):
                            continue
                        if _qty_match(ap, gp, 0 if primary_gp is not None else tol):
                            matched = True
                            break
                return "correct" if matched else "wrong"

    # Compact math equivalence (whitespace-insensitive around operators, redundant outer parens on negated term)
    has_math_op = lambda s: bool(re.search(r"[=/^|<>]", s))
    a_math = _math_compact(a)
    a_math_np = _math_compact(_strip_prose_parens(a))
    for g in golds:
        ng = norm(g)
        if ng and has_math_op(ng) and has_math_op(na):
            gm = _math_compact(g)
            gm2 = re.sub(r"-\(([^()+]+)\)", r"-\1", gm)
            for am in (a_math, a_math_np):
                if am and (am == gm or re.sub(r"-\(([^()+]+)\)", r"-\1", am) == gm2):
                    return "correct"

    # Tightened word-boundary containment: require boundaries, reject negation/hedging,
    # reject foil-only parenthetical hits, and never substring-match bare numbers.
    all_gold_nums = set(re.findall(r"\d+(?:\.\d+)?", " ".join(norm(g) for g in golds)))
    for g in golds:
        ng = norm(g)
        if not ng or len(ng) < 2:
            continue
        if re.fullmatch(r"-?[\d,.]+", ng):
            continue
        wb_pat = re.compile(r"(?<![a-z0-9.])" + re.escape(ng) + r"(?![a-z0-9.])")
        for cand in (na_first, na_noparen, na):
            if not cand or len(cand) > 3 * len(ng) + 25:
                continue
            if cand is na and na_noparen and not wb_pat.search(na_noparen):
                continue
            if not wb_pat.search(cand):
                continue
            if _NEG_HEDGE_RE.search(cand) and not _NEG_HEDGE_RE.search(ng):
                continue
            c_nums = set(re.findall(r"\d+(?:\.\d+)?", cand))
            if all_gold_nums and (c_nums - all_gold_nums):
                continue
            return "correct"
    return "review"


def grade_set(paper_dir, cond_paths, set_name=None):
    P = pathlib.Path(paper_dir).resolve()
    QA = P / "qa" / set_name if set_name else P / "qa"
    Q = {q["id"]: q for q in json.loads((QA / "questions.json").read_text())}
    review_f = QA / "review.json"
    REVIEW = json.loads(review_f.read_text()) if review_f.exists() else {}

    results = {}
    for cond, path in cond_paths.items():
        ans = {a["id"]: a for a in json.loads(pathlib.Path(path).read_text())}
        rows = []
        for qid, q in Q.items():
            a = ans.get(qid, {}).get("answer", "")
            av = auto(q, a)
            hand = REVIEW.get(cond, {}).get(qid)
            v = hand["verdict"] if hand else av
            rows.append({
                "id": qid,
                "category": q["category"],
                "gold": q["answer"],
                "answer": a,
                "verdict": v,
                "auto": av,
                "why": hand["why"] if hand else "",
                "where": ans.get(qid, {}).get("where", ""),
            })
        results[cond] = rows
    (QA / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n")
    cats = sorted(
        {q["category"] for q in Q.values()},
        key=lambda c: list(dict.fromkeys(q["category"] for q in Q.values())).index(c),
    )
    out = [
        "# Reading test results",
        "",
        f"{len(Q)} questions written from the PDF only (`questions.json`). "
        "Each condition was answered by a separate agent that could read only its own files.",
        "",
        "| Category | n | " + " | ".join(results) + " |",
        "|---|---:|" + "---:|" * len(results),
    ]
    for c in cats + ["all"]:
        ids = [k for k, q in Q.items() if c == "all" or q["category"] == c]
        cells = [f"{sum(r['verdict'] == 'correct' for r in rows if r['id'] in ids)}/{len(ids)}" for rows in results.values()]
        out.append(f"| {'**all**' if c == 'all' else c} | {len(ids)} | " + " | ".join(f"**{x}**" if c == "all" else x for x in cells) + " |")
    pending = {c: [r["id"] for r in rows if r["verdict"] == "review"] for c, rows in results.items()}
    out += ["", "Unresolved (need a hand verdict in review.json): " + json.dumps({c: v for c, v in pending.items() if v}), ""]
    for cond, rows in results.items():
        out += [f"## {cond}: answers not marked correct", "", "| id | category | gold | answer | verdict | note |", "|---|---|---|---|---|---|"]
        for r in rows:
            if r["verdict"] != "correct":
                cell = lambda s: str(s).replace("|", "/").replace("\n", " ")[:120]
                out.append(f"| {r['id']} | {r['category']} | {cell(r['gold'])} | {cell(r['answer'])} | {r['verdict']} | {cell(r['why'])} |")
        out.append("")
    (QA / "results.md").write_text("\n".join(out))
    return "\n".join(out[:len(cats) + 10])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    paper_dir = argv[0]
    args = argv[1:]
    set_name = None
    if args[:1] == ["--set"]:
        set_name, args = args[1], args[2:]
    conds = dict(x.split("=", 1) for x in args)
    print(grade_set(paper_dir, conds, set_name=set_name))


if __name__ == "__main__":
    main()
