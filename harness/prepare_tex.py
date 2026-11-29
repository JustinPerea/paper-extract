#!/usr/bin/env python3
"""Stage 2: prepare LaTeX for pandoc and pull non-prose objects into a manifest.

Inputs : <paper_dir>/raw/src (arXiv source), <paper_dir>/build (compiled .aux/.bbl)
Outputs: <paper_dir>/work/body.tex      prose with citations/refs resolved and placeholders
         <paper_dir>/work/manifest.json figures, tables, equations, prompts, labels, citations,
                                        bibliography, abstract, source comments
"""
import json, re, sys, pathlib
from texmath import find_group, cell_to_text, find_main

P = pathlib.Path(sys.argv[1]).resolve()
SRC, BUILD, WORK = P / "raw/src", P / "build", P / "work"
WORK.mkdir(exist_ok=True)

main_name = find_main(SRC)
stem = pathlib.Path(main_name).stem


# ---------- comments ----------
def strip_comments(tex):
    kept, comments, block, block_start = [], [], [], None
    for n, line in enumerate(tex.split("\n"), 1):
        m = re.search(r"(?<!\\)%", line)
        if m:
            body, com = line[:m.start()], line[m.start() + 1:]
            if body.strip() == "" and com.strip():
                if block_start is None:
                    block_start = n
                block.append(com)
            elif block:
                comments.append({"start_line": block_start, "text": "\n".join(block)})
                block, block_start = [], None
            if body.strip() == "":
                if not com.strip() and not block:
                    kept.append("")
                elif body == "" and com.strip() == "":
                    kept.append("")
                # whole-line comment: drop line entirely so paragraphs are not split
                continue
            kept.append(body)
        else:
            if block:
                comments.append({"start_line": block_start, "text": "\n".join(block)})
                block, block_start = [], None
            kept.append(line)
    if block:
        comments.append({"start_line": block_start, "text": "\n".join(block)})
    return "\n".join(kept), comments


# ---------- multi-file sources: inline \input / \include after stripping each file's comments ----------
comments = []


def load(name, depth=0):
    f = SRC / name
    if not f.is_file():
        f = SRC / (name + ".tex")
    if not f.is_file() or depth > 20:
        print(f"WARNING missing input file {name}")
        return ""
    text, com = strip_comments(f.read_text(errors="ignore"))
    rel = str(f.relative_to(SRC))
    comments.extend({"file": rel, **c} for c in com)
    return re.sub(r"\\(?:input|include)\s*\{([^}]+)\}", lambda m: load(m.group(1).strip(), depth + 1), text)


tex = load(main_name)


# ---------- macros ----------
def collect_macros(text, package=False):
    """name -> (number of args, body, default for an optional first arg or None).

    From .sty files only new user-level macros are taken: redefinitions and @-internals (\\maketitle and
    friends) are class/package machinery, not paper notation."""
    macros = {}
    for m in re.finditer(r"\\(re|provide)?newcommand\*?\s*\{?\\([A-Za-z]+)\}?\s*(?:\[(\d)\])?\s*(\[[^\]]*\])?\s*\{", text):
        body, _ = find_group(text, m.end() - 1)
        if package and (m.group(1) == "re" or "@" in body):
            continue
        body = body.replace("\\xspace", "")  # the source keeps its own spaces once the macro is substituted
        macros[m.group(2)] = (int(m.group(3) or 0), body, m.group(4)[1:-1] if m.group(4) else None)
    for m in re.finditer(r"\\def\\([A-Za-z]+)\s*\{", text):
        if package and "@" in find_group(text, m.end() - 1)[0]:
            continue
        macros.setdefault(m.group(1), (0, find_group(text, m.end() - 1)[0], None))
    for m in re.finditer(r"\\DeclareMathOperator(\*?)\s*\{\\([A-Za-z]+)\}\s*\{", text):
        op = find_group(text, m.end() - 1)[0]
        macros[m.group(2)] = (0, "\\operatorname" + m.group(1) + "{" + op + "}", None)
    return macros


def remove_definitions(text):
    """Drop macro/environment definitions with brace matching (bodies may span lines)."""
    head = re.compile(r"\\(?:(?:re|provide)?newcommand\*?\s*(?:\{\\[A-Za-z@]+\}|\\[A-Za-z@]+)\s*(?:\[\d\])?\s*(?:\[[^\]]*\])?"
                      r"|def\s*\\[A-Za-z@]+[^{]*"
                      r"|(?:re)?newenvironment\*?\s*\{[^}]*\}\s*(?:\[\d\])?\s*(?:\[[^\]]*\])?"
                      r"|DeclareMathOperator\*?\s*\{\\[A-Za-z]+\}"
                      r"|newtheorem\*?\s*\{[^}]*\}\s*(?:\[[^\]]*\])?"
                      r"|newcolumntype\s*\{[^}]*\}\s*(?:\[\d\])?)\s*\{")
    out, pos = [], 0
    while (m := head.search(text, pos)):
        _, end = find_group(text, m.end() - 1)
        if m.group(0).startswith("\\renewenvironment") or m.group(0).startswith("\\newenvironment"):
            j = end
            while j < len(text) and text[j] in " \t\n":
                j += 1
            if j < len(text) and text[j] == "{":
                _, end = find_group(text, j)
        tail = re.match(r"[ \t]*(?:\[[^\]]*\])?[ \t]*\n?", text[end:])  # \newtheorem{x}{X}[section] and the line end
        out.append(text[pos:m.start()])
        pos = end + (tail.end() if tail else 0)
    out.append(text[pos:])
    text = "".join(out)
    return re.sub(r"\\let\s*\\[A-Za-z@]+\s*=?\s*\\[A-Za-z@]+|\\makeat(?:letter|other)\b", "", text)


macros = {}
for sty in SRC.glob("*.sty"):
    macros.update(collect_macros(sty.read_text(errors="ignore"), package=True))
macros.update(collect_macros(tex))
def simple_environments(text):
    """Zero-argument \\newenvironment{name}{begin}{end} definitions (theorem-like wrappers, proof sketches)."""
    envs = {}
    for m in re.finditer(r"\\(?:re)?newenvironment\*?\s*\{(\w+)\}\s*\{", text):
        begin, j = find_group(text, m.end() - 1)
        while j < len(text) and text[j] in " \t\n":
            j += 1
        if j < len(text) and text[j] == "{" and "@" not in begin:
            envs[m.group(1)] = (begin, find_group(text, j)[0])
    return envs

user_envs = simple_environments(tex)
theorems = {m.group(1): m.group(2) for m in re.finditer(r"\\newtheorem\*?\{(\w+)\}(?:\[\w+\])?\{([^}]*)\}", tex)}
tex = remove_definitions(tex)
for name in sorted(macros, key=len, reverse=True):
    nargs, body, _ = macros[name]
    if nargs == 0:
        pat = re.compile(r"\\" + name + r"(?![A-Za-z])(\{\})?")
        tex = pat.sub(body.rstrip("~").replace("\\", "\\\\"), tex)
# CVPR/ICCV styles end \eg, \vs, \etal with \onedot: a period unless one follows (its @-body is never collected)
if "onedot" not in macros:
    tex = re.sub(r"\\onedot(?![A-Za-z])(\{\})?(\.)?", ".", tex)


def expand_arg_macros(text):
    """Substitute macros that take arguments (\\name{a}{b} -> body with #1, #2)."""
    for name in sorted((n for n in macros if macros[n][0] > 0), key=len, reverse=True):
        nargs, body, default = macros[name]
        pat, pos, guard = re.compile(r"\\" + name + r"(?![A-Za-z])"), 0, 0
        while (m := pat.search(text, pos)) and guard < 20000:
            guard += 1
            i, args = m.end(), []
            if default is not None:
                j = i
                while j < len(text) and text[j] in " \t":
                    j += 1
                if j < len(text) and text[j] == "[":
                    close = text.index("]", j)
                    args.append(text[j + 1:close])
                    i = close + 1
                else:
                    args.append(default)
            while len(args) < nargs:
                j = i
                while j < len(text) and text[j] in " \t\n" and text[j:j + 2] != "\n\n":
                    j += 1
                if j < len(text) and text[j] == "{":
                    a, i = find_group(text, j)
                    args.append(a)
                elif j < len(text) and text[j] == "\\":
                    cw = re.match(r"\\([A-Za-z]+|.)", text[j:])
                    args.append(cw.group(0))
                    i = j + len(cw.group(0))
                elif j < len(text) and not text[j].isspace() and text[j] not in "}[]":
                    args.append(text[j])
                    i = j + 1
                else:
                    break
            if len(args) < nargs:  # the definition itself, or a malformed use
                pos = m.end()
                continue
            rep = body
            for k, a in enumerate(args, 1):
                rep = rep.replace(f"#{k}", a)
            text = text[:m.start()] + rep + text[i:]
            pos = m.start()
    return text


# ---------- aux: labels and citations ----------
aux = (BUILD / f"{stem}.aux").read_text(errors="ignore")
labels = {}
for m in re.finditer(r"\\newlabel\{([^}]*)\}\{\{([^}]*)\}\{([^}]*)\}", aux):
    if not m.group(1).endswith("@cref"):
        labels[m.group(1)] = {"number": m.group(2), "page": m.group(3)}
# hyperref anchors ("table.caption.3", "section.2") say what kind of object a label points to
# .aux pages are printed page numbers, which restart in many appendices; the anchor's named destination
# in the compiled PDF gives the physical page.
try:
    import pymupdf
    _dests = pymupdf.open(BUILD / f"{stem}.pdf").resolve_names()
except Exception:
    _dests = {}
for m in re.finditer(r"\\newlabel\{([^}]*)\}.*\{(([A-Za-z]+)\.[^{}]*)\}\{[^{}]*\}\}\s*$", aux, re.M):
    if m.group(1) in labels:
        lab = labels[m.group(1)]
        lab["kind"] = m.group(3)
        lab["printed_page"] = lab["page"]
        if m.group(2) in _dests:
            lab["page"] = str(_dests[m.group(2)]["page"] + 1)
cites = {}
for m in re.finditer(r"\\bibcite\{([^}]*)\}\{\{(\d+)\}\{(.*?)\}\{\{(.*?)\}\}", aux):
    year = re.sub(r"[{}]", "", m.group(3))
    label = m.group(4).replace("~", " ").replace("{", "").replace("}", "")
    if label.strip():
        cites[m.group(1)] = {"n": int(m.group(2)), "year": year, "label": label, "style": "author-year"}
for m in re.finditer(r"\\bibcite\{([^}]*)\}\{\{?([^{}]+)\}?", aux):
    if m.group(1) not in cites:  # plain/numeric styles: \bibcite{key}{12}, natbib numeric: {{12}{}{{}}{{}}}
        n = m.group(2).strip()
        cites[m.group(1)] = {"n": int(n) if n.isdigit() else n, "year": "", "label": n, "style": "numeric"}
natbib_opts = ",".join(x for tup in re.findall(r"\\PassOptionsToPackage\{([^}]*)\}\{natbib\}|\\usepackage\[([^\]]*)\]\{natbib\}"
                                               r"|\\setcitestyle\{([^}]*)\}", tex) for x in tup if x)
if re.search(r"\bnumbers\b|\bsuper\b", natbib_opts):  # natbib still writes author-year labels to the .aux
    for c in cites.values():
        c["style"] = "numeric"
sort_cites, compress_cites = "sort" in natbib_opts, "compress" in natbib_opts
style = "numeric" if cites and all(c["style"] == "numeric" for c in cites.values()) else "author-year"


def cite_text(keys, cmd, notes):
    ks = [k.strip() for k in keys.split(",") if k.strip()]
    pre, post = (notes + [None, None])[:2] if len(notes) == 2 else (None, notes[0] if notes else None)
    if style == "numeric" or (ks and all(cites.get(k, {}).get("style") == "numeric" for k in ks)):
        known = [cites[k] for k in ks if k in cites]
        named = lambda c: c["label"] if c["label"] != str(c["n"]) else None
        if cmd == "author" and all(named(c) for c in known):
            return ", ".join(named(c) for c in known)
        if cmd == "t" and all(named(c) for c in known):
            return "; ".join(f"{named(c)} [{c['n']}]" for c in known)
        nums = [cites[k]["n"] if k in cites else f"UNRESOLVED CITATION {k}" for k in ks]
        if sort_cites and all(isinstance(n, int) for n in nums):
            nums = sorted(nums)
        if compress_cites and all(isinstance(n, int) for n in nums):
            runs = []
            for n in nums:
                if runs and n == runs[-1][-1] + 1:
                    runs[-1].append(n)
                else:
                    runs.append([n])
            nums = [f"{r[0]}–{r[-1]}" if len(r) >= 3 else ", ".join(map(str, r)) for r in runs]
        return "[" + (f"{pre} " if pre else "") + ", ".join(map(str, nums)) + (f", {post}" if post else "") + "]"
    parts = []
    for k in ks:
        c = cites.get(k)
        if not c:
            parts.append(f"[UNRESOLVED CITATION {k}]")
        elif cmd in ("t", "author"):
            parts.append(c["label"] + ("" if cmd == "author" else f" ({c['year']})"))
        elif cmd == "year":
            parts.append(c["year"])
        else:
            parts.append(f"{c['label']}, {c['year']}")
    body = ("; " if cmd != "author" else ", ").join(parts)
    if cmd in ("t", "author", "year", "alp"):
        return body + (f", {post}" if post and cmd == "alp" else "")
    return "(" + (f"{pre} " if pre else "") + body + (f", {post}" if post else "") + ")"


def cite_sub(m):
    cmd = {"": "p", "p": "p", "t": "t", "author": "author", "year": "year", "alp": "alp", "alt": "t",
           "yearpar": "year"}.get(m.group(2), "p")
    notes = [n for n in re.findall(r"\[([^\]]*)\]", m.group(3) or "")]
    return (" " if m.group(1) else "") + cite_text(m.group(4), cmd, notes)


tex = re.sub(r"(~?)\\cite(p|t|author|year|alp|alt|yearpar|)\*?((?:\[[^\]]*\]){0,2})\{([^}]*)\}", cite_sub, tex)
KIND_NAMES = {"section": "Section", "subsection": "Section", "subsubsection": "Section", "appendix": "Appendix",
              "table": "Table", "figure": "Figure", "equation": "Equation", "theorem": "Theorem", "lemma": "Lemma",
              "proposition": "Proposition", "corollary": "Corollary", "definition": "Definition", "algorithm": "Algorithm"}


def ref_sub(m):
    cmd, out = m.group(1), []
    for k in [k.strip() for k in m.group(2).split(",")]:
        lab = labels.get(k)
        if not lab:
            out.append("??")
            continue
        v = lab.get("printed_page", lab["page"]) if cmd == "pageref" else lab["number"]
        if cmd == "eqref":
            v = f"({v})"
        elif cmd in ("autoref", "cref", "Cref") and lab.get("kind") in KIND_NAMES:
            v = f"{KIND_NAMES[lab['kind']]} {v}"
        out.append(v)
    return ", ".join(out)


tex = re.sub(r"\\(ref|eqref|pageref|autoref|cref|Cref)\*?\{([^}]*)\}", ref_sub, tex)

# ---------- bibliography from .bbl (or an inline thebibliography) ----------
bbl_f = BUILD / f"{stem}.bbl"
bbl = bbl_f.read_text(errors="ignore") if bbl_f.exists() else ""
if "\\bibitem" not in bbl:
    m = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", tex, re.S)
    bbl = m.group(0) if m else ""
bib = []
for m in re.finditer(r"\\bibitem(?:\[(.*?)\])?\s*\{([^}]*)\}(.*?)(?=\\bibitem|\\end\{thebibliography\})", bbl, re.S):
    key, body = m.group(2), m.group(3)
    # natbib prints the a/b year suffix only in author-year mode
    body = re.sub(r"\\natexlab\{([^}]*)\}", "" if cites.get(key, {}).get("style") == "numeric" else r"\1", body)
    body = re.sub(r"\\doi\{([^}]*)\}", r"doi: \1", body)
    body = re.sub(r"\\url\{([^}]*)\}", r"\1", body)
    hrefs = re.findall(r"\\href\s*\{([^}]*)\}", body)
    body = re.sub(r"\\href\s*\{[^}]*\}\s*", "", body)          # \href{url}{text} prints only the text
    printed = [cell_to_text(b, bold_markdown=False).strip() for b in body.split("\\newblock")]
    printed = [b for b in printed if b] or [""]
    blocks = [b.replace("URL ", "").strip() for b in printed]
    c = cites.get(key, {})
    urls = list(dict.fromkeys(re.findall(r"https?://\S+", " ".join(blocks)) + hrefs))
    label = str(c.get("n")) if c.get("style") == "numeric" else f"{c.get('label')}, {c.get('year')}"
    bib.append({"key": key, "label": label, "number": c.get("n"),
                "authors": blocks[0].rstrip("."), "title": blocks[1].rstrip(".") if len(blocks) > 1 else "",
                "venue": " ".join(blocks[2:]), "urls": [u.rstrip(".,") for u in urls],
                "printed": printed})

# ---------- document body ----------
FNSYMBOL = ["∗", "†", "‡", "§", "¶", "‖", "∗∗", "††", "‡‡"]   # LaTeX \fnsymbol, used for title-block notes
SUPERSCRIPT = str.maketrans("0123456789,", "⁰¹²³⁴⁵⁶⁷⁸⁹,")


def _title_tex(raw):
    """Title-block markup the table/cell converter does not know: links, superscript marks, font switches."""
    raw = re.sub(r"\\href\s*\{[^{}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", raw)
    raw = re.sub(r"\\(?:nolinkurl|url|textnormal|textrm|textmd|textup)\s*\{([^{}]*)\}", r"\1", raw)
    raw = re.sub(r"\\textsuperscript\s*\{([^{}]*)\}",
                 lambda m: m.group(1).translate(SUPERSCRIPT) if re.fullmatch(r"[\d,]+", m.group(1)) else m.group(1), raw)
    raw = re.sub(r"\\(?:bfseries|mdseries|normalfont|rmfamily|itshape|upshape|tiny|scriptsize|footnotesize|small|"
                 r"normalsize|large|Large|LARGE|huge|Huge)(?![A-Za-z])\s*", "", raw)
    raw = re.sub(r"\\footnotemark\s*\[(\d+)\]", lambda m: FNSYMBOL[(int(m.group(1)) - 1) % len(FNSYMBOL)], raw)
    raw = re.sub(r"\\(?:quad|qquad)(?![A-Za-z])|\\ ", " ", raw)
    # kerns between marks print no space ("Lake\footnotemark[1] \hspace{2mm}\thanks{..}" is "Lake∗†")
    raw = re.sub(r"(?<=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])(?:\s*(?:\\[,;:!]|\\hspace\*?\{[^{}]*\}))*\s*(?=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])", "", raw)
    raw = re.sub(r"(?<=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])(?:\s*\\[,;:!])+\s*", "", raw)
    # a source line break is a space in TeX; only \\ and \And break author lines
    return re.sub(r"[ \t]*\n(?![ \t]*\n)[ \t]*", " ", raw)


def title_block(t):
    """Title, author lines and \\thanks notes as printed on page 1 (from the LaTeX, not the PDF)."""
    out, thanks = {}, []
    for cmd in ("title", "author"):
        m = re.search(r"\\" + cmd + r"\s*(?:\[[^\]]*\])?\s*\{", t)
        if not m:
            continue
        raw = find_group(t, m.end() - 1)[0]
        while (tm := re.search(r"\\thanks\s*\{", raw)):
            note, end = find_group(raw, tm.end() - 1)
            mark = FNSYMBOL[len(thanks) % len(FNSYMBOL)]
            thanks.append(f"{mark} {cell_to_text(_title_tex(note), bold_markdown=False)}")
            raw = raw[:tm.start()] + mark + raw[end:]
        raw = _title_tex(raw)
        raw = re.sub(r"\\(?:And|AND|and)\b", r"\n\n", raw)
        raw = re.sub(r"\\\\(?:\[[^\]]*\])?|\\newline\b", "\n", raw)
        lines = [cell_to_text(l, bold_markdown=False) for l in raw.split("\n")]
        out[cmd] = [l for l in lines if l] if cmd == "author" else " ".join(l for l in lines if l)
    out["thanks"] = thanks
    return out

doc = tex.split("\\begin{document}", 1)[1].split("\\end{document}", 1)[0]
doc = expand_arg_macros(doc)
def _amsthm(code):
    """amsthm's command forms: \\renewcommand{\\proofname}{X}\\proof ... \\endproof -> a proof environment titled X."""
    code = re.sub(r"\\renewcommand\{?\\proofname\}?\{([^}]*)\}\s*\\proof\b", r"\\begin{proof}[\1]", code)
    return re.sub(r"\\endproof\b", r"\\end{proof}", re.sub(r"\\proof\b", r"\\begin{proof}", code))


for _env, (_b, _e) in user_envs.items():
    _b, _e = _amsthm(_b), _amsthm(_e)
    if _env not in ("figure", "table", "abstract", "proof"):
        doc = doc.replace("\\begin{" + _env + "}", _b + " ").replace("\\end{" + _env + "}", " " + _e)
front = title_block(expand_arg_macros(tex.split("\\begin{document}", 1)[0]) + doc)
doc = re.sub(r"\\fontsize\{[^}]*\}\{[^}]*\}\s*(\\selectfont\b)?\s*|\\selectfont\b\s*", "", doc)
abstract = ""
m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", doc, re.S)
if m:
    abstract = cell_to_text(m.group(1).strip())
    doc = doc[:m.start()] + doc[m.end():]
doc = re.sub(r"\\maketitle|\\bibliographystyle\{[^}]*\}|\\setlength\{[^}]*\}\{[^}]*\}", "", doc)
doc = re.sub(r"\\bibliography\{[^}]*\}", "\n\nZZREFERENCESZZ\n\n", doc)
doc = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "\n\nZZREFERENCESZZ\n\n", doc, flags=re.S)

manifest = {"main_tex": main_name, "citation_style": style, "natbib_options": natbib_opts, "title_block": front, "labels": labels, "citations": cites,
            "bibliography": bib, "abstract": abstract, "source_comments": comments,
            "figures": [], "tables": [], "equations": [], "prompts": []}


def caption_label(env_body):
    caps = []
    for cm in re.finditer(r"\\caption\{", env_body):
        cap, end = find_group(env_body, cm.end() - 1)
        lm = re.search(r"\\label\{([^}]*)\}", env_body[end:end + 200])
        caps.append((cap, lm.group(1) if lm else None, cm.start()))
    return caps


def env_end(text, start, name):
    """Index of the \\end{name} that closes the environment whose body starts at `start` (nesting-aware)."""
    depth, pat = 1, re.compile(r"\\(begin|end)\{" + re.escape(name) + r"\}")
    for m in pat.finditer(text, start):
        depth += 1 if m.group(1) == "begin" else -1
        if depth == 0:
            return m.start()
    raise ValueError(f"unclosed {name}")


def replace_env(doc, envs, handler):
    pat = re.compile(r"\\begin\{(" + "|".join(re.escape(e) for e in envs) + r")\}")
    out, pos = [], 0
    while True:
        m = pat.search(doc, pos)
        if not m:
            out.append(doc[pos:])
            return "".join(out)
        env = m.group(1)
        end_tag = "\\end{" + env + "}"
        e = env_end(doc, m.end(), env)
        out.append(doc[pos:m.start()])
        out.append(handler(env, doc[m.end():e]))
        pos = e + len(end_tag)


IMG_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".eps")
graphics_dirs = [d for g in re.findall(r"\\graphicspath\{((?:\{[^}]*\})+)\}", tex) for d in re.findall(r"\{([^}]*)\}", g)]


def resolve_image(name):
    for d in graphics_dirs + [""]:
        base = SRC / d / name.strip()
        for c in ([base] if base.suffix.lower() in IMG_EXT else []) + [base.with_name(base.name + e) for e in IMG_EXT]:
            if c.is_file():
                return str(c.relative_to(SRC))
    return None


def pgfplots(body):
    """Exact plotted data typed into a pgfplots axis (coordinates lists)."""
    axis = {}
    for key in ("title", "xlabel", "ylabel"):
        am = re.search(r"[,\[\s]" + key + r"\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|[^,\]\n]*)", body)
        if am:
            axis[key] = cell_to_text(am.group(1).strip().strip("{}").strip(), bold_markdown=False)
    series = []
    for sm in re.finditer(r"\\addplot\+?(?:\[[^\]]*\])?\s*(?:plot\s*)?coordinates\s*\{(.*?)\}\s*;(.*?)(?=\\addplot|\\end\{axis\})", body, re.S):
        pts = [[a.strip(), b.strip()] for a, b in re.findall(r"\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)", sm.group(1))]
        lm = re.search(r"\\addlegendentry\{", sm.group(2))
        legend = cell_to_text(find_group(sm.group(2), lm.end() - 1)[0], bold_markdown=False) if lm else None
        series.append({"legend": legend, "points": pts})
    return {"axis": axis, "series": series} if series else None


unnumbered = {"fig": 0, "table": 0}
float_counter = {"fig": 0, "table": 0}


def float_number(kind, cap, lab):
    """LaTeX numbers every \\caption in source order; the .aux confirms the labelled ones."""
    if cap is None:
        return None
    num = labels.get(lab, {}).get("number") if lab else None
    if num and num.isdigit():
        float_counter[kind] = int(num)
        return num
    if num:
        return num
    float_counter[kind] += 1
    return str(float_counter[kind])


def float_id(kind, num):
    if num and num.isdigit():
        return f"fig{num}" if kind == "fig" else f"table{int(num):02d}"
    unnumbered[kind] += 1
    return f"{kind}U{unnumbered[kind]}"


def fig_handler(env, body):
    imgs = [(im.start(), im.group(1)) for im in re.finditer(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]*)\}", body)]
    caps = caption_label(body) or [(None, None, len(body))]
    plot = pgfplots(body) if "\\begin{tikzpicture}" in body else None
    ph = []
    for k, (cap, lab, at) in enumerate(caps):
        # an image belongs to the first caption after it; images after the last caption go to the last one
        lo = caps[k - 1][2] if k else -1
        mine = [resolve_image(n) or n for pos, n in imgs if lo < pos < at or (k == len(caps) - 1 and pos > at)]
        num = float_number("fig", cap, lab)
        fid = float_id("fig", num)
        manifest["figures"].append({"id": fid, "number": num, "label": lab, "caption": cell_to_text(cap or ""),
                                    "source_file": mine[0] if mine else None, "sources": mine,
                                    "drawn_in_tex": "tikz" if "\\begin{tikzpicture}" in body else None,
                                    "pgfplots": plot, "page": labels.get(lab, {}).get("page") if lab else None})
        ph.append(f"\n\nZZFIGURE{fid}ZZ\n\n")
    return "".join(ph)


def top_level_tabulars(body):
    out, pos = [], 0
    pat = re.compile(r"\\begin\{(tabularx|tabular\*|tabular|longtable)\}")
    while (m := pat.search(body, pos)):
        e = env_end(body, m.end(), m.group(1))
        out.append((m, e))
        pos = e
    return out


def table_handler(env, body):
    caps = caption_label(body)
    tabs = top_level_tabulars(body)
    if not tabs:  # e.g. a table float holding an image: leave it to pandoc
        return "\n\n" + body + "\n\n"
    ph, num_shared = [], None
    for k, (tm, e) in enumerate(tabs):
        if len(caps) == len(tabs):
            cap, lab, part = caps[k][0], caps[k][1], ""
        elif caps:
            cap, lab, part = (caps[0][0], caps[0][1], "" if k == 0 else chr(97 + k))
        else:
            cap, lab, part = None, None, ""
        num = float_number("table", cap, lab) if not part else num_shared
        num_shared = num
        tid = float_id("table", num) + part if not part else f"table{int(num):02d}{part}" if num and num.isdigit() else float_id("table", None)
        i = tm.end()
        if tm.group(1) in ("tabularx", "tabular*"):
            _, i = find_group(body, body.index("{", i))
        while body[i:].lstrip().startswith("["):
            i = body.index("]", i) + 1
        spec, i = find_group(body, body.index("{", i))
        manifest["tables"].append({"id": tid, "number": num, "part": part or None, "label": lab,
                                   "caption": cell_to_text(cap) if cap else "", "col_spec": spec,
                                   "tabular": body[i:e], "page": labels.get(lab, {}).get("page") if lab else None})
        ph.append(f"\n\nZZTABLE{tid}ZZ\n\n")
    return "".join(ph)


eq_counter = [0]
NESTED_MATH = r"\\begin\{(cases|array|matrix|pmatrix|bmatrix|vmatrix|aligned|split|gathered|subarray|smallmatrix)\}.*?\\end\{\1\}"


def eq_handler(env, body):
    lab = re.search(r"\\label\{([^}]*)\}", body)
    base = env.rstrip("*")
    if env.endswith("*"):
        rows_numbered = []
    elif base in ("equation", "multline"):
        rows_numbered = [True]
    else:  # align, gather, eqnarray, flalign: one number per row unless \nonumber / \notag
        flat = re.sub(NESTED_MATH, "", body, flags=re.S)
        rows = [r for r in re.split(r"\\\\(?:\[[^\]]*\])?", flat) if r.strip()]
        rows_numbered = [not re.search(r"\\(nonumber|notag)\b", r) for r in rows]
    nums = []
    for r in rows_numbered:
        if r:
            eq_counter[0] += 1
            nums.append(str(eq_counter[0]))
    tags = re.findall(r"\\tag\*?\{([^}]*)\}", body)
    if tags:
        nums = tags
    num = ", ".join(nums) if nums else None
    if lab and lab.group(1) in labels and labels[lab.group(1)]["number"] not in nums:
        print(f"WARNING equation numbering mismatch {lab.group(1)}: computed {num}, aux {labels[lab.group(1)]['number']}")
    latex = re.sub(r"\\label\{[^}]*\}", "", body).strip()
    idx = len(manifest["equations"]) + 1
    manifest["equations"].append({"id": f"eq{idx}", "number": num, "numbers": nums,
                                  "label": lab.group(1) if lab else None, "env": env, "latex": latex})
    return f"\n\nZZEQUATION{idx}ZZ\n\n"


def prompt_handler(env, body):
    title, i = find_group(body, body.index("{"))
    content = body[i:]
    listings = []

    def keep_listing(m):
        listings.append(m.group(1).strip("\n"))
        return f"\nLISTING{len(listings) - 1}\n"
    content = re.sub(r"\\begin\{lstlisting\}(?:\[[^\]]*\])?(.*?)\\end\{lstlisting\}", keep_listing, content, flags=re.S)
    paras = [p for p in re.split(r"\n\s*\n", content) if p.strip()]
    out = []
    for p in paras:
        lines = [cell_to_text(l, bold_markdown=False) for l in re.split(r"\\\\", p)]
        out.append("\n".join(l for l in lines if l))
    text = "\n\n".join(out)
    for k, l in enumerate(listings):
        text = text.replace(f"LISTING{k}", l)
    idx = len(manifest["prompts"]) + 1
    manifest["prompts"].append({"id": f"prompt{idx}", "title": cell_to_text(title, False), "text": text})
    return f"\n\nZZPROMPT{idx}ZZ\n\n"


thm_counter = {}


def theorem_handler(env, body):
    if env == "proof":
        opt = re.match(r"\s*\[([^\]]*)\]", body)
        head = opt.group(1) if opt else "Proof"
        body = body[opt.end():] if opt else body
        return f"\n\n\\textit{{{head}.}} {body.strip()} ∎\n\n"
    opt = re.match(r"\s*\[([^\]]*)\]", body)
    body = body[opt.end():] if opt else body
    lab = re.search(r"\\label\{([^}]*)\}", body)
    thm_counter[env] = thm_counter.get(env, 0) + 1
    num = labels.get(lab.group(1), {}).get("number") if lab else None
    num = num or str(thm_counter[env])
    name = f" ({opt.group(1)})" if opt else ""
    return f"\n\n\\textbf{{{theorems[env]} {num}{name}.}} {body.strip()}\n\n"


doc = replace_env(doc, ["figure*", "figure", "wrapfigure"], fig_handler)
doc = replace_env(doc, ["table*", "table", "wraptable"], table_handler)


def float_caption_notes(doc):
    """LaTeX prints only the mark of a \\footnote inside a float caption and loses its text; a \\footnotetext after
    the float prints the text under that number. The note moves onto the float's placeholder line so pandoc numbers
    it in reading order, and assemble.py puts the reference where the mark was in the caption."""
    entries = {e["id"]: e for e in manifest["figures"] + manifest["tables"]}
    for m in list(re.finditer(r"ZZ(?:FIGURE|TABLE)(\w+?)ZZ", doc))[::-1]:
        e = entries.get(m.group(1))
        cap = (e or {}).get("caption", "")
        if cap.count(" [footnote: ") != 1:
            continue
        nxt = re.search(r"\\footnotetext\s*(?:\[[^\]]*\])?\s*\{|\\footnote\b|ZZ(?:FIGURE|TABLE)", doc[m.end():])
        if not nxt or not nxt.group(0).startswith("\\footnotetext"):
            continue
        start = m.end() + nxt.start()
        note, end = find_group(doc, m.end() + nxt.end() - 1)
        doc = doc[:m.end()] + "\\footnote{" + note + "}" + doc[m.end():start] + doc[end:]
        i, depth = cap.index(" [footnote: "), 0
        for j in range(i + 1, len(cap)):
            depth += {"[": 1, "]": -1}.get(cap[j], 0)
            if depth == 0:
                break
        e["caption"], e["caption_mark_after"] = cap[:i] + cap[j + 1:], cap[:i]
    return doc


doc = float_caption_notes(doc)
if theorems:
    doc = replace_env(doc, sorted(theorems, key=len, reverse=True), theorem_handler)
doc = replace_env(doc, ["proof"], theorem_handler)
doc = replace_env(doc, ["equation*", "equation", "align*", "align", "multline*", "multline", "gather*", "gather",
                        "eqnarray*", "eqnarray", "flalign*", "flalign"], eq_handler)
doc = replace_env(doc, ["promptbox"], prompt_handler)


# ---------- enumerate with custom \arabic* labels -> itemize with explicit labels ----------
def relabel_enumerate(doc):
    out, pos = [], 0
    pat = re.compile(r"\\begin\{enumerate\}\[([^\]]*label=[^\]]*)\]")
    while True:
        m = pat.search(doc, pos)
        if not m:
            out.append(doc[pos:])
            return "".join(out)
        opts = m.group(1)
        lm = re.search(r"label=(\\textbf\{.*?\}|[^,]*)(?=,|$)", opts)
        tmpl = lm.group(1)
        e = doc.index("\\end{enumerate}", m.end())
        body = doc[m.end():e]
        parts = re.split(r"\\item\b", body)
        new = parts[0] + "".join(f"\\item {tmpl.replace(chr(92) + 'arabic*', str(k))} {p}" for k, p in enumerate(parts[1:], 1))
        out.append(doc[pos:m.start()] + "\\begin{itemize}" + new + "\\end{itemize}")
        pos = e + len("\\end{enumerate}")


doc = relabel_enumerate(doc)
doc = re.sub(r"\\begin\{enumerate\}\[[^\]]*\]", r"\\begin{enumerate}", doc)

# ---------- section numbering (verified against aux) ----------
counters, appendix = [0, 0, 0], False
out, pos = [], 0
for m in re.finditer(r"\\appendix\b|\\(section|subsection|subsubsection)(\*?)\{", doc):
    out.append(doc[pos:m.start()])
    if m.group(0).startswith("\\appendix"):
        appendix, counters = True, [0, 0, 0]
        pos = m.end()
        continue
    title, end = find_group(doc, m.end() - 1)
    level = ["section", "subsection", "subsubsection"].index(m.group(1))
    if m.group(2) == "*":
        out.append(f"\\{m.group(1)}*{{{title}}}")
    else:
        counters[level] += 1
        for k in range(level + 1, 3):
            counters[k] = 0
        first = chr(64 + counters[0]) if appendix else str(counters[0])
        num = ".".join([first] + [str(c) for c in counters[1:level + 1]])
        lab = re.match(r"\s*\\label\{([^}]*)\}", doc[end:])
        if lab and labels.get(lab.group(1), {}).get("number") not in (None, num):
            print(f"WARNING section numbering mismatch {lab.group(1)}: computed {num}, aux {labels[lab.group(1)]['number']}")
        out.append(f"\\{m.group(1)}*{{{num} {title}}}")
    pos = end
out.append(doc[pos:])
doc = "".join(out)

doc = re.sub(r"\\label\{[^}]*\}", "", doc)
doc = re.sub(r"\\noindent\s*\$\\bullet\$\s*", "\n\nZZBULLETZZ ", doc)
doc = re.sub(r"\\noindent\s*", "", doc)
doc = doc.replace("~", " ")

(WORK / "body.tex").write_text(doc)
(WORK / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
print(f"main={main_name} citation_style={style} figures={len(manifest['figures'])} tables={len(manifest['tables'])} "
      f"equations={len(manifest['equations'])} prompts={len(manifest['prompts'])} citations={len(cites)} bib={len(bib)} "
      f"comments={len(comments)} labels={len(labels)}")
unres = re.findall(r"UNRESOLVED CITATION \S+|\?\?", doc)
print("unresolved:", unres)
