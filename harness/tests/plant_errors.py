#!/usr/bin/env python3
"""Measure which errors a passing run hides: plant one error in a copy of a finished paper, run validate.py, repeat.

usage: plant_errors.py [papers ...] [--n 10] [--workers 6] [--out results.json]

Every published view is changed the same way (paper.md, the slim view, the part file, the CSV), so only a check that compares
with the PDF, the drawing or agent/ can notice. An error is caught when the run fails. For a number in an agent's note it is
"listed" when the report's section 4b names it. The random choices depend only on the paper, the error and its index, so two runs
plant the same errors as long as the bundles are the same. Each paper needs its raw/ and work/.
"""
import argparse, ast, csv, io, json, os, pathlib, random, re, shutil, subprocess, sys, tempfile, time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
from corpus import papers_root  # noqa: E402
from tablecheck import split_row  # noqa: E402

# the checks of Round 40 were tuned on the first six papers, not on the others
TUNED = ["1512.03385", "2305.18290", "2611.34624", "1602.03837", "2611.32139", "hubble-1929"]
OTHERS = ["1706.03762", "1810.04805", "2611.31334", "2611.34234", "2611.32084", "2612.07908"]
SRC = papers_root()
# these compare the published views with each other; an error planted in all of them at once does not go through them
IGNORE = {"index ranges", "slim view expansion"}
ANT = [("increase", "decrease"), ("increases", "decreases"), ("higher", "lower"), ("more", "less"), ("larger", "smaller"), ("positive", "negative"),
       ("better", "worse"), ("before", "after"), ("maximum", "minimum"), ("above", "below"), ("with", "without"), ("largest", "smallest"),
       ("high", "low"), ("large", "small"), ("strong", "weak"), ("first", "last"), ("same", "different"), ("greater", "smaller"), ("improve", "degrade"),
       ("easier", "harder"), ("deeper", "shallower"), ("upper", "lower"), ("always", "never"), ("most", "least")]
ANT = dict(ANT) | {b: a for a, b in ANT}


def new_digit(rng, num):
    """The number with one digit changed (never to a leading zero)."""
    pos = [i for i, c in enumerate(num) if c.isdigit()]
    i = rng.choice(pos)
    choices = [d for d in "0123456789" if d != num[i] and not (d == "0" and i == pos[0] and len(pos) > 1)]
    return num[:i] + rng.choice(choices) + num[i + 1:]


def prose(P):
    """(main, appendix) prose lines of paper.md: paper text, not an agent's, a table, code or a list of references."""
    agent = {l.strip() for f in (P / "agent").rglob("*.md") for l in f.read_text().splitlines()}
    main, app, code, sect, seen_refs = [], [], False, None, False
    for l in (P / "out/paper.md").read_text().splitlines():
        if l.startswith("```"):
            code = not code
            continue
        if l.startswith("## "):
            sect = "refs" if re.match(r"## (?:References|Bibliography)", l) else "about" if "About this file" in l else "text"
            seen_refs |= sect == "refs"
        if code or sect in (None, "refs", "about") or l.strip() in agent or len(l) < 120 or not re.match(r"[A-Z(]", l) \
                or re.match(r"(?:Image|Data|Printed|Table notes)", l):
            continue
        (app if seen_refs else main).append(l)
    return main, app


def published(P, old, new, extra=()):
    files = [P / "out/paper.md", P / "out/paper.slim.md", *(P / "out/parts").glob("*.md"), *extra]
    return [(f, old, new) for f in files if f.exists() and old in f.read_text()]


def make(P, kind, rng):
    """One planted error as (edits [(file, old, new)], description, wrong number or None); None when the paper has no place for it."""
    main, app = prose(P)
    if kind in ("delete word", "replace word", "insert not", "delete not", "opposite word", "change digit", "delete sentence", "appendix sentence"):
        for _ in range(400):
            l = rng.choice(app if kind == "appendix sentence" else main) if (app if kind == "appendix sentence" else main) else None
            if l is None:
                return None
            ws = [m for m in re.finditer(r"(?<![\w^_{\\/.-])[A-Za-z]{4,}(?![\w^_}/-])", l)]
            if kind == "delete word" and ws:
                m = rng.choice(ws); new = l[:m.start()].rstrip() + l[m.end():]; what = m.group()
            elif kind == "replace word" and ws:
                vocab = sorted({w for x in main for w in re.findall(r"\b[a-z]{4,}\b", x)})
                m = rng.choice(ws); w = rng.choice([v for v in vocab if v != m.group().lower()])
                new = l[:m.start()] + w + l[m.end():]; what = f"{m.group()} -> {w}"
            elif kind == "insert not":
                ms = list(re.finditer(r"\b(?:is|are|was|were|can|does|do|will|has|have)\b(?! not)", l))
                if not ms: continue
                m = rng.choice(ms); new = l[:m.end()] + " not" + l[m.end():]; what = l[max(0, m.start() - 20):m.end() + 20]
            elif kind == "delete not":
                ms = list(re.finditer(r" not\b", l))
                if not ms: continue
                m = rng.choice(ms); new = l[:m.start()] + l[m.end():]; what = l[max(0, m.start() - 20):m.end() + 20]
            elif kind == "opposite word":
                ms = [m for m in ws if m.group() in ANT]
                if not ms: continue
                m = rng.choice(ms); new = l[:m.start()] + ANT[m.group()] + l[m.end():]; what = f"{m.group()} -> {ANT[m.group()]}"
            elif kind == "change digit":
                ms = list(re.finditer(r"(?<![\w.\[^_])\d+(?:\.\d+)?(?![\w\]])", l))
                if not ms: continue
                m = rng.choice(ms); d = new_digit(rng, m.group()); new = l[:m.start()] + d + l[m.end():]; what = f"{m.group()} -> {d}"
            elif kind == "delete sentence":
                ms = [m for m in re.finditer(r"(?<=[.!?] )[A-Z][^.!?]{40,300}[.!?](?= |$)", l)]
                if not ms: continue
                m = rng.choice(ms); new = l[:m.start()].rstrip() + l[m.end():]; what = m.group()[:60]
            else:
                s = rng.choice(["Further unrelated trials never confirmed these invented findings.", "This result does not hold for smaller models in our tests.",
                                "Annotators were not paid and rejected most of the samples."])
                new = l + " " + s; what = s
            if new != l:
                return published(P, l, new), what, None
        return None
    if kind == "swap cells":
        for _ in range(200):
            f = rng.choice(sorted((P / "out/tables").glob("*.csv")))
            rows = list(csv.reader(open(f, newline="")))
            cells = [(r, c) for r in range(1, len(rows)) for c in range(1, len(rows[r])) if re.fullmatch(r"[-+−]?\s?\d+(?:\.\d+)?%?", rows[r][c].strip())]
            if len(cells) < 2: continue
            (r1, c1), (r2, c2) = rng.sample(cells, 2)
            a, b = rows[r1][c1], rows[r2][c2]
            if a.strip(" +-−%") == b.strip(" +-−%"): continue
            part = P / "out/parts" / f"{f.stem}.md"
            lines = [i for i, l in enumerate(part.read_text().split("\n")) if l.startswith("|") and not re.fullmatch(r"[|\s:-]+", l)]
            if len(lines) != len(rows): continue
            text = part.read_text(); L = text.split("\n")
            t1, t2 = split_row(L[lines[r1]]), split_row(L[lines[r2]]) if r2 != r1 else None
            row2 = t1 if r2 == r1 else t2
            if len(t1) != len(rows[r1]) or len(row2) != len(rows[r2]): continue
            t1[c1], row2[c2] = row2[c2], t1[c1]
            L[lines[r1]] = "| " + " | ".join(t1) + " |"
            if r2 != r1: L[lines[r2]] = "| " + " | ".join(row2) + " |"
            old_block, new_block = "\n".join(text.split("\n")[lines[0]:lines[-1] + 1]), "\n".join(L[lines[0]:lines[-1] + 1])
            rows[r1][c1], rows[r2][c2] = b, a
            buf = io.StringIO(); csv.writer(buf).writerows(rows)
            edits = published(P, old_block, new_block)
            if not any(e[0].name == "paper.md" for e in edits): continue
            return edits + [(f, None, buf.getvalue())], f"{f.name} r{r1}c{c1} {a} <-> r{r2}c{c2} {b}", None
        return None
    if kind.startswith("equation"):
        eq = sorted((P / "agent/equations").glob("*.md"))
        for _ in range(300):
            if not eq: return None
            f = rng.choice(eq)
            m = re.search(r"```(?:text)?\n(.*?)```", f.read_text(), re.S)
            if not m: continue
            for l in [rng.choice([x for x in m.group(1).split("\n") if x.strip()] or [""])]:
                ms = list(re.finditer(r"[A-Za-zα-ωΑ-Ω0-9+−=<>≤≥]", l))
                if len(ms) < 4: continue
                k = rng.choice(ms); c = k.group()
                n = {"+": "−", "−": "+", "=": "≠", "<": ">", ">": "<", "≤": "≥", "≥": "≤"}.get(c) or (new_digit(rng, c) if c.isdigit() else rng.choice([x for x in "abcdxyzkqμσθ" if x != c]))
                new = l[:k.start()] + n + l[k.end():]
                edits = published(P, l, new, [f] if "agent" in kind else [])
                if any(e[0].name == "paper.md" for e in edits):
                    return edits, f"{f.stem}: {c} -> {n} in {l[:60]}", None
        return None
    sub = {"figure note number": "figures", "overview decimal": "overview.md", "overview integer": "overview.md"}[kind]
    fs = sorted((P / "agent/figures").glob("*.md")) if sub == "figures" else [P / "agent/overview.md"]
    pat = r"(?<![\w.\[^_/#-])\d+\.\d+(?![\w./\]])" if "decimal" in kind else r"(?<![\w.\[^_/#-])\d{2,}(?![\w./\]-])" if "integer" in kind \
        else r"(?<![\w.\[^_/#-])\d+(?:\.\d+)?(?![\w./\]])"
    for _ in range(300):
        if not fs: return None
        f = rng.choice(fs)
        lines = [l for l in f.read_text().split("\n") if re.search(pat, re.sub(r"`[^`]*`|https?://\S+", lambda m: "x" * len(m.group()), l))]
        if not lines: continue
        l = rng.choice(lines)
        m = rng.choice(list(re.finditer(pat, re.sub(r"`[^`]*`|https?://\S+", lambda m: "x" * len(m.group()), l))))
        d = new_digit(rng, m.group())
        new = l[:m.start()] + d + l[m.end():]
        return published(P, l, new, [f]), f"{f.name}: {m.group()} -> {d} in {l[max(0, m.start() - 30):m.end() + 20]}", (f.relative_to(P / "agent").as_posix(), d)
    return None


def listed(P):
    d = json.loads((P / "work/agent_numbers.json").read_text())
    return Counter((f, r["number"]) for k in ("one_digit_off", "untraced") for f, rs in d[k].items() for r in rs)


def run(job):
    pid, kind, k = job
    D = WORK / f"{pid}.{kind.replace(' ', '_').replace('+', '')}.{k}"
    try:
        # a clone on macOS (no extra disk space); not a symlinked raw/, which the harness refuses
        subprocess.run(["cp", *(["-c"] if sys.platform == "darwin" else []), "-R", str(SRC / pid), str(D)], check=True)
        tmp = D / "tmp"; tmp.mkdir()
        what, num = "control", None
        if kind != "control":
            made = make(D, kind, random.Random(f"{pid}/{kind}/{k}"))
            if made is None or not made[0]:
                return None
            for f, old, new in made[0]:
                f.write_text(new if old is None else f.read_text().replace(old, new, 1))
            what, num = made[1], made[2]
        env = dict(os.environ, TMPDIR=str(tmp), TIKTOKEN_CACHE_DIR=TIKTOKEN)
        cp = subprocess.run([sys.executable, "-B", str(HARNESS / "validate.py"), str(D)], capture_output=True, text=True, env=env)
        last = next((l for l in reversed(cp.stdout.splitlines()) if l.startswith("failures:")), None)
        fails = set(ast.literal_eval(last.split(":", 1)[1].strip())) - IGNORE if last else {"crash: " + cp.stderr[-200:]}
        res = {"paper": pid, "kind": kind, "k": k, "what": what, "fails": sorted(fails)}
        if num:
            res["listed"] = any(f == num[0] and re.match(r"[-+−]?" + re.escape(num[1]) + r"(?![\d.]*\d)", re.sub(r"(?<=\d),(?=\d{3})", "", n)) and c > base[pid][(f, n)]
                                for (f, n), c in listed(D).items())
        elif kind == "control":
            base[pid] = listed(D)
        return res
    except Exception as ex:
        return {"paper": pid, "kind": kind, "k": k, "what": f"SCRIPT ERROR {type(ex).__name__}: {ex}", "fails": []}
    finally:
        shutil.rmtree(D, ignore_errors=True)


KINDS = ["delete word", "replace word", "insert not", "delete not", "opposite word", "change digit", "delete sentence", "appendix sentence", "swap cells",
         "equation, published only", "equation, agent file too", "figure note number", "overview decimal", "overview integer"]
base = {}
WORK = None
TIKTOKEN = os.environ.get("TIKTOKEN_CACHE_DIR") or os.path.join(tempfile.gettempdir(), "data-gym-cache")


def main():
    global WORK
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("papers", nargs="*", default=TUNED + OTHERS)
    ap.add_argument("--n", type=int, default=10, help="errors of each kind per paper")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=pathlib.Path, help="write every planted error and its result here")
    a = ap.parse_args()
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="plant_errors.") as tmp, ThreadPoolExecutor(a.workers) as ex:
        WORK = pathlib.Path(tmp).resolve()
        done = list(ex.map(run, [(p, "control", 0) for p in a.papers]))
        for r in done:
            print(f"unchanged copy of {r['paper']}: {r['fails'] or 'passes'}", flush=True)
        done += [r for r in ex.map(run, [(p, k, i) for k in KINDS for p in a.papers for i in range(a.n)]) if r]
    if a.out:
        a.out.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in done) + "\n]\n")
    tot = defaultdict(lambda: [0, 0, 0])
    for r in done[len(a.papers):]:
        t = tot[r["kind"]]
        t[0] += 1
        t[1] += bool(r["fails"])
        t[2] += bool(r["fails"] or r.get("listed"))
    print(f"{time.time() - t0:.0f}s\n\n| Planted error | Run fails | Fails or listed |\n|---|---:|---:|")
    for k in KINDS:
        n, failed, seen = tot[k]
        print(f"| {k} | {failed}/{n} | {seen}/{n} |")
    broken = [r for r in done if r["what"].startswith("SCRIPT ERROR")] + [r for r in done if r["kind"] == "control" and r["fails"]]
    if broken:
        sys.exit(f"not measured: {broken}")


if __name__ == "__main__":
    main()
