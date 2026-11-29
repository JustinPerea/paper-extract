#!/usr/bin/env python3
"""Grade reading-test answers against PDF-grounded gold answers.

usage: grade.py <paper_dir> [--set <name>] <condition>=<answers.json> [<condition>=<answers.json> ...]
Reads <paper_dir>/qa[/<name>]/questions.json (gold) and optional review.json in the same directory, which holds
hand verdicts for answers the rules cannot decide: {"<condition>": {"<qid>": {"verdict": "correct|wrong",
"why": "..."}}}. Writes <paper_dir>/qa/results.json and results.md.
Automatic verdicts: correct, wrong, not_found, review (needs a hand verdict).
"""
import json, pathlib, re, sys, unicodedata
from collections import Counter, defaultdict

P = pathlib.Path(sys.argv[1]).resolve()
ARGS = sys.argv[2:]
QA = P / "qa"
if ARGS[:1] == ["--set"]:
    QA, ARGS = QA / ARGS[1], ARGS[2:]
Q = {q["id"]: q for q in json.loads((QA / "questions.json").read_text())}
review_f = QA / "review.json"
REVIEW = json.loads(review_f.read_text()) if review_f.exists() else {}
MULT = {"k": 1e3, "m": 1e6, "b": 1e9}


def norm(s):
    s = unicodedata.normalize("NFKC", str(s)).lower().replace("−", "-").replace("’", "'")
    s = re.sub(r"[_*`\"“”]", "", s)
    s = re.sub(r"[^\w.%/+\-√() ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def quantity(s):
    """'64.3K tokens' → 64300.0; None unless the string is one number with an optional unit."""
    m = re.fullmatch(r"[+]?(-?[\d,]*\.?\d+)\s*([kmb%x×]|million|percent|hours?|h|min|minutes|tokens|cases|pp)?"
                     r"(?: tokens| hours| percent)?", norm(s))
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    u = (m.group(2) or "").lower()
    if u == "pp":                                   # percentage points → fraction
        return v / 100
    return v * (MULT.get(u, 1e6 if u == "million" else 1))


def items(s):
    parts = re.split(r";|,| and | or ", str(s))
    parts = [re.sub(r"^[^=]{1,12}=\s*", "", x) for x in parts]          # "λs = 0.2" → "0.2"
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
        # "EO (Event Ordering)" names the same item as "EO": also compare without parentheticals
        variants = [items(a), items(re.sub(r"\s*\([^)]*\)", "", a))]
        ordered = "order matters" in (q.get("notes") or "").lower()
        for g in golds:
            want = items(g)
            if any((got == want) if ordered else (Counter(got) == Counter(want)) for got in variants):
                return "correct"
        got = variants[0]
        return "review" if set(got) & set(items(q["answer"])) else "wrong"
    gq = quantity(q["answer"])
    aq = quantity(a)
    if gq is not None and aq is None:
        nums = re.findall(r"-?[\d,]*\.?\d+\s*[kmKM]?\b", a)
        aq = quantity(nums[0]) if len(nums) == 1 else None
    if gq is not None and aq is not None:
        tol = q.get("tolerance") or 0
        if q["id"] == "q42":  # gold stored as text with a unit; the question set says ±0.05M
            tol = 0.05e6
        return "correct" if abs(aq - gq) <= tol + 1e-9 * max(1, abs(gq)) else "wrong"
    na = norm(a)
    for g in golds:
        ng = norm(g)
        if na == ng or (ng in na and len(na) <= 3 * len(ng) + 25):
            return "correct"
    return "review"


def main():
    conds = dict(x.split("=", 1) for x in ARGS)
    results = {}
    for cond, path in conds.items():
        ans = {a["id"]: a for a in json.loads(pathlib.Path(path).read_text())}
        rows = []
        for qid, q in Q.items():
            a = ans.get(qid, {}).get("answer", "")
            v = auto(q, a)
            hand = REVIEW.get(cond, {}).get(qid)
            if hand:
                v = hand["verdict"]
            rows.append({"id": qid, "category": q["category"], "gold": q["answer"], "answer": a, "verdict": v,
                         "auto": auto(q, a), "why": hand["why"] if hand else "", "where": ans.get(qid, {}).get("where", "")})
        results[cond] = rows
    (QA / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n")
    cats = sorted({q["category"] for q in Q.values()}, key=lambda c: list(dict.fromkeys(q["category"] for q in Q.values())).index(c))
    out = ["# Reading test results", "", f"{len(Q)} questions written from the PDF only (`questions.json`). "
           "Each condition was answered by a separate agent that could read only its own files.", "",
           "| Category | n | " + " | ".join(results) + " |", "|---|---:|" + "---:|" * len(results)]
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
    print("\n".join(out[:len(cats) + 10]))


main()
