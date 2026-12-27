#!/usr/bin/env python3
"""Stage 2: prepare LaTeX for pandoc and pull non-prose objects into a manifest.

Inputs : <paper_dir>/raw/src (arXiv source), <paper_dir>/build (compiled .aux/.bbl)
Outputs: <paper_dir>/work/body.tex      prose with citations/refs resolved and placeholders
         <paper_dir>/work/manifest.json figures, tables, equations, prompts, labels, citations,
                                        bibliography, abstract, source comments
"""
import json, os, re, shutil, subprocess, sys, pathlib, unicodedata
import acronyms, units
from collections import Counter
from build_tex import BUILD_VERSION
from figsource import figure_source, turned_figure_pages
from labelpages import labels_not_there, labels_said, places, referenced, same_float
from views import address_lines, title_text, venue_lines
from texmath import infix_fractions, SYMBOLS as SYMBOL_NAMES, CLASS_THEOREMS, DROP_ARGS, DROP_NOARG, GLUE, NO_PRINT, PAGE_SETTING, PRINTS_LAST, skip_args, find_group, cell_to_text, find_main

P = pathlib.Path(sys.argv[1]).resolve()
SRC, BUILD, WORK = P / "raw/src", P / "build", P / "work"
WORK.mkdir(exist_ok=True)

main_name = find_main(SRC)
stem = pathlib.Path(main_name).stem


# ---------- comments ----------
VERBATIM = r"(?:verbatim|Verbatim|BVerbatim|LVerbatim|SaveVerbatim|lstlisting|minted|alltt|filecontents)"


def strip_comments(tex):
    kept, comments, block, block_start = [], [], [], None
    verbatim = None             # inside a code environment % is a character
    for n, line in enumerate(tex.split("\n"), 1):
        if verbatim:
            kept.append(line)
            verbatim = None if f"\\end{{{verbatim}}}" in line else verbatim
            continue
        if (v := re.match(r"[^%]*\\begin\{(" + VERBATIM + r"\*?)\}", line)) and f"\\end{{{v.group(1)}}}" not in line:
            verbatim = v.group(1)
            kept.append(line)
            continue
        m = re.search(r"(?:^|[^\\])(?:\\\\)*(%)", line)
        if m:
            body, com = line[:m.start(1)], line[m.start(1) + 1:]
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


SRC_ROOT = SRC.resolve()


def _safe_under(root, cand):
    try:
        r = cand.resolve()
        return r if r.is_relative_to(root) else None
    except (OSError, ValueError):          # ValueError: a NUL byte in the name
        return None


INPUTENC = {"latin1": "latin-1", "ansinew": "cp1252", "cp1252": "cp1252", "latin9": "iso8859-15", "latin2": "iso8859-2", "cp1250": "cp1250", "latin5": "iso8859-9",
            "applemac": "mac-roman", "cp1251": "cp1251", "koi8-r": "koi8-r", "cp850": "cp850", "cp437": "cp437"}


def read_tex(path):
    """A source file in its own encoding: UTF-8 when it is that, else the one its \\inputenc names, else the one of Windows. Dropping the letters that
    are no UTF-8 would lose every accent of an older paper."""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for source in (raw, *(f.read_bytes() for f in SRC.glob("*.tex") if _safe_under(SRC_ROOT, f) and f.is_file())):
        if m := re.search(rb"\\usepackage\s*\[([^\]]*)\]\s*\{inputenc\}", source):
            for name in m.group(1).decode("latin-1").split(","):
                if name.strip() in INPUTENC:
                    return raw.decode(INPUTENC[name.strip()], "replace")
    return raw.decode("cp1252", "replace")


def load(name, depth=0):
    f = _safe_under(SRC_ROOT, SRC / name)
    if not (f and f.is_file()):
        f = _safe_under(SRC_ROOT, SRC / (name + ".tex"))
    if not (f and f.is_file()) or depth > 20:
        print(f"WARNING missing or unsafe input file {name}")
        return ""
    text, com = strip_comments(read_tex(f).replace("\r\n", "\n").replace("\r", "\n"))
    rel = str(f.relative_to(SRC_ROOT))
    comments.extend({"file": rel, **c} for c in com)
    return re.sub(r"\\(?:input|include)\s*\{([^}]+)\}|\\input\s+([\w./+-]+)", lambda m: load((m.group(1) or m.group(2)).strip(), depth + 1), text)


def left_out(t):
    """The text without what LaTeX skips: \\iffalse ... \\fi and the comment environment."""
    t = re.sub(r"\\begin\s*\{comment\}.*?\\end\s*\{comment\}", "", t, flags=re.S)
    while (m := re.search(r"\\iffalse(?![A-Za-z])|\\if0(?=\s)", t)):
        depth, end, other = 1, len(t), None
        for x in re.compile(r"\\(if(?!f\b|thenelse|defined\b|stre|blank|NoValue|Value)[A-Za-z@]*|else|fi)(?![A-Za-z@])").finditer(t, m.end()):
            if x.group(1) == "else":
                other = x.end() if depth == 1 else other
            else:
                depth += -1 if x.group(1) == "fi" else 1
            if depth == 0:
                end = x
                break
        if isinstance(end, int):
            break           # never closed: LaTeX would skip the rest, or the \\iffalse is part of a definition
        t = t[:m.start()] + (t[other:end.start()] if other else "") + t[end.end():]
    return t


tex = left_out(re.sub(r"\\protect(?![A-Za-z])[ \t]*", "", load(main_name)))
# some editors break the line between a command and its argument: \\cite%<newline>{key}
tex = re.sub(r"(\\[A-Za-z]+\*?)[ \t]*\n[ \t]*(?=[\[{])", r"\1", tex)
tex = re.sub(r"(\\(?:(?:paren|text|auto)?[Cc]ite[a-zA-Z]*|ref|eqref|pageref|autoref|[Cc]ref|label|begin|end)\*?)[ \t]+(?=[\[{])", r"\1", tex)
_used = referenced(tex)


tex = units.to_formula(tex)
tex = acronyms.written_out(tex)
tex = re.sub(r"(\\[A-Za-z]+)(#\d)", r"\1 \2", tex)          # {\\it#1}: the command ends before the argument, also when that starts with a letter
tex = re.sub(r"\\bibAnnote(?:File\s*\{[^{}]*\}|\s*\{[^{}]*\}\s*\{[^{}]*\})", "", tex)          # a reader's own notes, in files that no paper brings
tex = re.sub(r"\\kwd\s*(?:\[[^\[\]]*\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*(?=(\\kwd)?)", lambda m: m.group(1) + (", " if m.group(2) else " "), tex)          # imsart
if re.search(r"\\def\\Bbb\s*#1", tex):          # blackboard letters that a paper of the 1990s loads itself
    tex = re.sub(r"\\def\\Bbb\s*#1\s*\{(?:[^{}]|\{[^{}]*\})*\}", "", tex).replace("\\Bbb", "\\mathbb")
if re.search(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^}]*\bgensymb\b[^}]*\}", tex):
    tex = re.sub(r"\\celsius(?![A-Za-z])(?:\{\})?[ \t]*", r"\\ensuremath{{}^\\circ}C", re.sub(r"\\degree(?![A-Za-z])(?:\{\})?[ \t]*", r"\\ensuremath{{}^\\circ}", tex))


def figures_by_another_name(t):
    """A picture with \\captionof{figure} in an environment of the paper's own or in a minipage is a figure with a caption."""
    pos = 0
    while (m := re.compile(r"\\captionof\s*\{figure\}").search(t, pos)):
        pos, open_ = m.end(), []
        for b in re.finditer(r"\\(begin|end)\s*\{([^{}]+)\}", t[:m.start()]):
            if b.group(1) == "begin":
                open_.append(b)
            elif open_ and open_[-1].group(2) == b.group(2):
                open_.pop()
        inside = [b for b in open_ if b.group(2) != "document"]
        if any(b.group(2).rstrip("*") in ("figure", "table", "wrapfigure", "wraptable", "SCfigure", "figwindow") for b in inside):
            continue
        around = next((b for b in inside if b.group(2) in ("center", "minipage", "centering") or re.search(r"\\newenvironment\*?\s*\{" + re.escape(b.group(2)) + r"\}", t)
                       or b.group(2) in ("Figure", "figurehere", "nofloat")), None)
        if around is None:
            continue
        end = t.find(f"\\end{{{around.group(2)}}}", m.end())
        inner = t[around.end():end]
        if end < 0 or "\\includegraphics" not in inner or len(re.findall(r"\\captionof\s*\{", inner)) != 1 or "\\section" in inner:
            continue
        inner = re.sub(r"^\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}", "", inner) if around.group(2) == "minipage" else inner
        new = "\\begin{figure}" + re.sub(r"\\captionof\s*\{figure\}", r"\\caption", inner) + "\\end{figure}"
        t = t[:around.start()] + new + t[end + len(f"\\end{{{around.group(2)}}}"):]
        pos = around.start() + len(new)
    return t


tex = figures_by_another_name(tex)


def boxes_in_text(t):
    """\\mbox{$\\gamma$-rays} in the text keeps its words on one line; pandoc drops a box that has a formula in it. In a formula the box stays."""
    pos = 0
    while (m := re.compile(r"\\mbox\s*\{").search(t, pos)):
        pos = m.end()
        try:
            inner, end = find_group(t, m.end() - 1)
        except ValueError:
            continue
        start = max(t.rfind("\n\n", 0, m.start()), t.rfind("\\begin{", 0, m.start()), 0)
        before = t[start:m.start()]
        if "$" in inner and len(re.findall(r"(?<!\\)\$", before)) % 2 == 0 and before.count("\\[") == before.count("\\]") and before.count("\\(") == before.count("\\)") \
                and not re.match(r"\\begin\{(?:equation|align|alignat|gather|multline|eqnarray|flalign|math|displaymath|array|cases|aligned|split|[a-z]*matrix)\*?\}", before):
            t, pos = t[:m.start()] + inner + t[end:], m.start()
    return t


tex = boxes_in_text(tex)
if re.search(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^}]*\bdoi\b[^}]*\}", tex):          # the package prints its word before the number
    tex = re.sub(r"\\doi\s*\{([^{}]*)\}", r"doi:\1", tex)
while (_m := re.search(r"(?<![\\$])\$\s*(?=\\footnote\s*\{)", tex)):          # baseline$\\footnote{...}$
    _e = find_group(tex, tex.index("{", _m.end()))[1]
    if not (_d := re.compile(r"\s*\$").match(tex, _e)):
        break
    tex = tex[:_m.start()] + tex[_m.end():_e] + tex[_d.end():]
tex = re.sub(r"\\tnote\s*\{([^{}]*)\}", r"\\textsuperscript{\1}", tex)          # threeparttable
_LGR = dict(zip("abgdezhjiklmnxoprstufqywABGDEZHJIKLMNXOPRSTUFQYW", "αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"))
tex = re.sub(r"\\textgreek\s*\{([A-Za-z ]{1,60})\}", lambda m: "".join(_LGR.get(c, c) for c in m.group(1)), tex)          # letters of babel's Greek encoding
tex = re.sub(r"\\def\s+(?=\\)", r"\\def", tex)
if (_m := re.search(r"\\newcommand\*?\s*\{\\lyxmathsym\}\s*\[1\]\s*(?=\{)", tex)):          # LyX: the sign, in a formula and outside
    tex = re.sub(r"\\lyxmathsym(?![A-Za-z])", "", tex[:_m.start()] + tex[find_group(tex, _m.end())[1]:])
# a command of the paper that only starts a supplement: \\newcommand{\\beginsupplement}{\\setcounter{figure}{0}\\renewcommand{\\thefigure}{S\\arabic{figure}}}
for _m in reversed(list(re.finditer(r"\\(?:newcommand|providecommand)\*?\s*\{?\\([A-Za-z]+)\}?\s*(?=\{)", tex))):
    try:
        _body, _e = find_group(tex, _m.end())
    except ValueError:
        continue
    if re.search(r"\\renewcommand\*?\s*\{?\\the[a-z]+", _body) and re.fullmatch(r"(?:\s|%[^\n]*\n|\\(?:setcounter|renewcommand|clearpage|newpage|appendix|makeatletter|makeatother|thispagestyle|pagestyle|pagenumbering|\w+)\*?|[{}\[\]0-9A-Za-z.\-@])*", _body):
        _rest = re.sub(r"\\" + _m.group(1) + r"(?![A-Za-z])(?:\{\})?", lambda m: _body, tex[_e:])
        tex = tex[:_m.start()] + _rest
tex = re.sub(r"\\/", "", tex)                               # italic correction prints nothing: {\\em Econometrica\\/}
tex = re.sub(r"\\includegraphics\*", r"\\includegraphics", tex)
tex = re.sub(r"\\noalign\s*\{[^{}]*\}|\\setstretch\s*\{[^{}]*\}|\\setstretch\s*[\d.]+", "", tex)            # space between lines
tex = re.sub(r"\\(?:global|long|outer)\s*(?=\\(?:global|long|outer|def|let|gdef|edef)(?![A-Za-z]))", "", tex)
tex = re.sub(r"\\textsuperscript\s*\{\s*\\(texttrademark|textregistered|textcopyright)\s*(?:\{\})?\s*\}", r"\\\1{}", tex)          # it is raised already
# the appendix package's environment, and IEEE's \\appendices, start the appendix as \\appendix does
tex = re.sub(r"\\begin\s*\{(?:appendices|appendix)\}(?:\s*\[[^\]]*\])?|\\appendices(?![A-Za-z])", r"\\appendix ", tex)
tex = re.sub(r"\\end\s*\{(?:appendices|appendix)\}", "", tex)
tex = re.sub(r"\\(begin|end)\s*\{pf(\*?)\}", r"\\\1{proof}", tex) if not re.search(r"\\new(?:environment|theorem)\*?\s*\{pf\*?\}", tex) else tex          # Elsevier's name for a proof
# a large first letter: \\IEEEPARstart{D}{evelopment} is one word
tex = re.sub(r"\\(?:IEEEPARstart|PARstart|lettrine|dropcap|drop)\s*(?:\[[^\]]*\])?\s*\{([^{}]{1,3})\}\s*\{([^{}]*)\}", r"\1\2", tex)
# IOP's class has its own reference lists: \\numrefs{1} \\item ... \\endnumrefs, and \\refs without numbers
tex = re.sub(r"\\numrefs\s*(?:\{\d+\})?(.*?)\\endnumrefs", lambda m: "\\begin{thebibliography}{99}" + "".join(
    f"\n\\bibitem{{iop{k}}} {t.strip()}\n" for k, t in enumerate(re.split(r"\\item(?![A-Za-z])", m.group(1))[1:], 1)) + "\\end{thebibliography}", tex, flags=re.S)
tex = re.sub(r"\\refs(?![A-Za-z])(.*?)\\endrefs", lambda m: "\\section*{References}\n" + re.sub(r"\\item(?![A-Za-z])", "\n\n", m.group(1)), tex, flags=re.S)
tex = infix_fractions(tex)


def roman(n):
    out = ""
    for v, r in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + r, n - v
    return out


tex = re.sub(r"\\romannumeral\s*(\d{1,4})\s?", lambda m: roman(int(m.group(1))), tex)
# \\def\\sym#1{\\ifmmode^{#1}\\else\\(^{#1}\\)\\fi}, which Stata writes above its tables: the same in a formula and in text
tex = re.sub(r"\\ifmmode(?![A-Za-z])\s*((?:(?!\\if[a-z]|\\fi(?![A-Za-z])).)*?)\\else(?![A-Za-z])(?:(?!\\if[a-z]).)*?\\fi(?![A-Za-z])", r"\\ensuremath{\1}", tex, flags=re.S)


tex = re.sub(r"(\\[Cc]ite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2})\{\{([^{}]*)\}\}", r"\1{\2}", tex)          # \\cite{{key}}


def _group(text, i):
    """find_group for text that need not be sound: a brace that is never closed gives nothing."""
    try:
        return find_group(text, i)
    except ValueError:
        return "", i + 1


while (m := re.search(r"\\texorpdfstring\s*(?=\{)", tex)):          # {what the page prints}{what the bookmark says}
    _said, _k = _group(tex, m.end())
    _k += len(tex[_k:]) - len(tex[_k:].lstrip())
    tex = tex[:m.start()] + "{" + _said + "}" + tex[_group(tex, _k)[1] if tex[_k:_k + 1] == "{" else _k:]
# keywords inside the abstract belong to the title block
for m in reversed(list(re.finditer(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", tex, re.S))):
    if k := re.search(r"\\keywords\s*(?=\{)", m.group(1)):
        _, _k = _group(m.group(1), k.end())
        tex = tex[:m.start()] + m.group(1)[k.start():_k] + "\n\\begin{abstract}" + m.group(1)[:k.start()] + m.group(1)[_k:] + "\\end{abstract}" + tex[m.end():]
# how titlesec sets headings; it can stand between two sections
while (m := re.search(r"\\(titleformat\*?|titlespacing\*?)(?![A-Za-z])", tex)):
    tex = tex[:m.start()] + tex[skip_args(tex, m.end(), {"titleformat": "{}[]{}{}{}{}[]", "titleformat*": "{}{}"}.get(m.group(1), "{}{}{}{}[]")):]
# ---------- what the page prints ----------
_printed_letters = None


def printed_letters():
    """The letters and digits of the published PDF in one run, to look up what it prints next to what."""
    global _printed_letters
    if _printed_letters is None:
        import pymupdf
        text = "\n".join(p.get_text() for p in pymupdf.open(P / "raw/paper.pdf")) if (P / "raw/paper.pdf").is_file() else ""
        for lig, said in (("ﬀ", "ff"), ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬃ", "ffi"), ("ﬄ", "ffl")):          # classi|fi|cation, one character in many PDFs
            text = text.replace(lig, said)
        _printed_letters = (_letters(text), text)
    return _printed_letters[0]


def printed_text():
    printed_letters()
    return _printed_letters[1]


def _letters(t):
    t = unicodedata.normalize("NFKD", t.replace("-\n", ""))
    return re.sub(r"[^a-z0-9]", "", t.lower())


_page_lines = [" ".join(l.split()) for l in printed_text().split("\n") if l.strip()]


if "\\today" in tex:         # the day on which arXiv's TeX made the PDF; ours would be another one
    _day = re.search(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+(?:19|20)\d\d\b", printed_text()[:6000])
    tex = re.sub(r"\\today(?![A-Za-z])(\{\})?", _day.group(0) if _day else "", tex)


SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
SUPERSCRIPT_CHARGE = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def _ce(m):
    """mhchem \\ce{H2O}, \\ce{H2+}, \\ce{Fe^{2+}} as printed: subscript counts and a raised charge. A digit belongs to the
    charge only after "^": \\ce{H2+} prints H₂⁺."""
    f = m.group(1).strip()
    mc = re.fullmatch(r"(.*?)((?:\^\{?\d*[+-]+\}?|[+-]+)?)", f)
    body, charge = mc.group(1), re.sub(r"[\^{}]", "", mc.group(2) or "")
    body = re.sub(r"(?<=[A-Za-z)\]])(\d+)", lambda d: d.group(1).translate(SUBSCRIPT_DIGITS), body)
    return body + charge.translate(SUPERSCRIPT_CHARGE)


tex = re.sub(r"\\ding\s*\{\d+\}", lambda m: cell_to_text(m.group(0), bold_markdown=False), tex)
tex = re.sub(r"\\textcircled\s*(?:\{[^{}]*\}|[A-Za-z\d])", lambda m: cell_to_text(m.group(0), bold_markdown=False), tex)
while (m := re.search(r"\\accentset\s*(?=\{)", tex)):         # an accent of the paper's own making: dots of a font of its choice
    _over, _k = _group(tex, m.end())
    _over = cell_to_text(re.sub(r"\\hspace\*?\s*\{[^{}]*\}", "", _over), bold_markdown=False).replace(" ", "")
    tex = tex[:m.start()] + ({".": "\\dot", "..": "\\ddot", "...": "\\dddot"}.get(_over) or f"\\overset{{{_over}}}") + tex[_k:]
tex = re.sub(r"\\ce\s*\{((?:[^{}]|\{[^{}]*\})*)\}", _ce, tex)
# AASTeX prints the label of these run-in paragraphs itself
for _cmd, _word in (("facility", "Facilit(?:y|ies)"), ("facilities", "Facilit(?:y|ies)"), ("software", "Software")):
    if (m := re.search(r"\\" + _cmd + r"\s*(?=\{)", tex)) and (_said := re.search(rf"(?m)^\s*({_word}):", printed_text())):
        _t, _end = _group(tex, m.end())
        tex = f"{tex[:m.start()]}\n\n\\textit{{{_said.group(1)}:}} {_t}\n\n{tex[_end:]}"
# Elsevier's old class: \\ack, and an environment of that name
if re.search(r"\\begin\{ack\}|\\ack(?![A-Za-z])", tex):
    _said = re.search(r"(?im)^\s*(?:\d+\.?\s*)?(acknowledge?ments?)\b", printed_text())
    tex = re.sub(r"\\begin\{ack\}|\\ack(?![A-Za-z])", lambda m: f"\\section*{{{_said.group(1)}}}\n" if _said else "", tex).replace("\\end{ack}", "")
_CLASS_AA = bool(re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{aa\}", tex))
# A&A's acknowledgements environment is a run-in paragraph; acmart's acks is an unnumbered section
_head = re.search(r"(?im)^\s*(?:[IVX]+\.\s*)?(acknowledge?ments?)\s*$", printed_text())
tex = re.sub(r"\\begin\{acknowledgements?\}", lambda m: "\\section*{" + _head.group(1).capitalize() + "}" if _head and not _CLASS_AA else "\\paragraph{Acknowledgements.}", tex)
tex = re.sub(r"\\end\{acknowledgements?\}", "", tex)
# AIP's class for proceedings: \\author{Name}{address={...}, altaddress={...}}, and an environment of its own for the thanks
if re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{aipproc\}", re.sub(r"(?m)(?<!\\)%.*$", "", tex)):
    tex = re.sub(r"\\(begin|end)\{theacknowledgments\}", r"\\\1{acknowledgments}", tex)
    _at = 0
    while (_m := re.compile(r"\\author\s*\{").search(tex, _at)):
        _name, _e = find_group(tex, _m.end() - 1)
        _at = _e
        if (_o := re.compile(r"\s*\{").match(tex, _e)):
            _keys, _end = find_group(tex, _o.end() - 1)
            _vals = [find_group(_keys, k.end() - 1)[0] for k in re.finditer(r"(?:^|,)\s*(?:address|altaddress|email|homepage|thanks)\s*=\s*\{", _keys)]
            _new = f"\\author{{{_name}" + "".join(r"\\ " + " ".join(v.split()) for v in _vals) + "}"
            tex = tex[:_m.start()] + _new + tex[_end:]
            _at = _m.start() + len(_new)
if re.search(r"\\begin\{acknowledgments\}|\\acknowledge?ments?(?![A-Za-z}])", tex):       # revtex prints the heading in some of its styles
    _head = re.search(r"(?im)^\s*(?:[IVX]+\.\s*)?(acknowledge?ments?)\s*$", printed_text())
    tex = re.sub(r"\\begin\{acknowledgments\}", lambda m: f"\\section*{{{_head.group(1).capitalize()}}}" if _head else "", tex).replace("\\end{acknowledgments}", "")
    tex = re.sub(r"\\acknowledge?ments?(?![A-Za-z}])(?:\{\})?", lambda m: f"\\section*{{{_head.group(1).capitalize()}}}" if _head else "", tex)
tex = re.sub(r"\\begin\{acks\}", r"\\section*{Acknowledgments}", tex)
tex = re.sub(r"\\end\{acks\}", "", tex)


# ---------- macros ----------
# a macro of a style file whose body builds boxes and lines is page machinery (\\And of a conference style ends a table and opens the next one), not notation
MACHINERY = re.compile(r"\\(?:[eb]group|hss|vss|hbox|vbox|vtop|halign|valign|noalign|vskip|hskip|vfil|hfil|strut|vrule|hrule|setbox|unhbox|unvbox|begin|end|ifx|ifnum|if|else|fi"
                       r"|parbox|raggedright|centering|global|gdef|xdef|edef|def|let|expandafter|csname|penalty|newpage|clearpage)(?![A-Za-z])")


STANDARD = {"footnote", "footnotetext", "footnotemark", "section", "subsection", "subsubsection", "paragraph", "chapter", "caption", "cite", "ref", "label", "item", "maketitle",
            "title", "author", "date", "thanks", "abstract", "bibitem", "bibliography", "appendix", "url", "href", "emph", "textbf", "textit"}


KNOWN_TO_LATEX = STANDARD | {"part", "subparagraph", "endabstract", "quote", "quotation", "thebibliography", "hyperref"}


# what reference lists provide for themselves and the code below reads by its name
PROVIDED = {"natexlab", "url", "urlprefix", "urlstyle", "href", "doi", "nolinkurl", "burlalt", "bibinfo", "bibfield", "bibnamefont", "bibfnamefont", "citenamefont", "enquote", "eprint",
            "etalchar", "newblock", "bysame", "selectlanguage", "providecommand", "BibitemOpen", "BibitemShut", "bibitemStop", "bibitemNoStop", "EOS", "showCODEN", "showISBNx",
            "showISBNxiii", "showISSN", "showLCCN", "shownote", "showarticletitle", "showURL", "showeprint"}


def if_undefined(text):
    """\\@ifundefined{name}{a}{b} of what LaTeX itself defines is b: a definition for another TeX is not what this paper uses."""
    out, pos = [], 0
    for m in re.finditer(r"\\@ifundefined\s*\{([A-Za-z]+)\}\s*(?=\{)", text):
        if m.start() < pos or m.group(1) not in KNOWN_TO_LATEX:
            continue
        _, end = _group(text, m.end())
        nxt = re.compile(r"[\s%]*(?=\{)").match(text, end)
        other, stop = _group(text, nxt.end()) if nxt else ("", end)
        out += [text[pos:m.start()], other]
        pos = stop
    return "".join(out) + text[pos:]


def collect_macros(text, package=False):
    """name -> (number of args, body, default for an optional first arg or None).

    From .sty files only new user-level macros are taken: redefinitions and @-internals (\\maketitle and
    friends) are class/package machinery, not paper notation."""
    macros, text = {}, if_undefined(text)
    # \\footnote or \\section written anew with TeX's conditionals is still a footnote or a section
    # and a symbol that a file defines anew by its place in a font (Scientific Workplace: \\def\\delta{{\\Greekmath 010E}}) is still that symbol
    ours = lambda name, body: (name in STANDARD | {"text", "binom", "tbinom", "dbinom", "frac", "tfrac", "dfrac", "overset", "underset", "cases", "eqref", "tag"} and re.search(r"\\(?:if[a-z]+|expandafter|@[a-z]+|[a-z]*@[a-z@]*)", body)
                               or name in SYMBOL_NAMES and re.search(r'\\mathchar(?![a-z])|\\[A-Za-z]*math\s*"?[0-9A-F]{4}', body))
    for m in re.finditer(r"\\(renew|provide|new)command\*?\s*\{?\\([A-Za-z]+)\}?\s*(?:\[(\d)\])?\s*(\[[^\]]*\])?\s*\{", text):
        body, _ = _group(text, m.end() - 1)
        if package and (m.group(1) == "renew" or "@" in body or MACHINERY.search(body)):
            continue
        if ours(m.group(2), body) or m.group(2) in DROP_NOARG:      # \\small set anew is still a size
            continue
        if m.group(1) == "provide" and (m.group(2) in macros or m.group(2) in KNOWN_TO_LATEX or m.group(2) in PROVIDED or m.group(2).startswith("BIB")
                                         or m.group(2) in ("keywords", "subjclass", "address", "email", "affiliation", "institute") and not re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{(?:article|report|book|scrartcl)\}", text)
                                         or re.search(r"@|\\csname|\\href\s*$|\\spaceskip|\\relax\s*$", body)):
            continue        # \\providecommand is for a TeX that does not have the command
        if re.fullmatch(r"label(?:enum|item)i{1,4}", m.group(2)):   # list labels: explicit_items reads them
            continue
        if re.fullmatch(r"\s*(?:\\@setfontsize\s*(?:\\\w+|\{[^{}]*\})\s*(?:\\@?\w+|\{[^{}]*\})\s*(?:\\@?\w+|\{[^{}]*\}|[\d.]+)|\\fontsize\s*\{[^{}]*\}\s*\{[^{}]*\}\s*(?:\\selectfont)?)\s*", body):
            body = ""           # a size of the paper's own
        if "\\sbox" in body or "\\setbox" in body:         # a wide bar made of boxes, or the like: what it prints is its last argument
            n = int(m.group(3) or 0)
            body = f"\\overline{{#{n}}}" if n and re.search(r"bar|overline", m.group(2) + body, re.I) else f"{{#{n}}}" if n else ""
        body = body.replace("\\xspace", "")  # the source keeps its own spaces once the macro is substituted
        macros[m.group(2)] = (int(m.group(3) or 0), body, m.group(4)[1:-1] if m.group(4) else None)
    for m in re.finditer(r"\\DeclareRobustCommand\*?\s*\{?\\([A-Za-z]+)\}?\s*(?:\[(\d)\])?\s*\{", text):
        body = _group(text, m.end() - 1)[0]
        if package and ("@" in body or MACHINERY.search(body)):
            continue
        macros[m.group(1)] = (int(m.group(2) or 0), body, None)
    for m in re.finditer(r"\\def\\([A-Za-z]+)\s*\{", text):
        if package and ("@" in (body := _group(text, m.end() - 1)[0]) or MACHINERY.search(body)):
            continue
        if ours(m.group(1), _group(text, m.end() - 1)[0]):
            continue
        macros.setdefault(m.group(1), (0, _group(text, m.end() - 1)[0], None))
    for m in re.finditer(r"\\(?:long\s*\\|[egx])?def\s*\\([A-Za-z]+)\s*((?:#\d\s*)+)\{", text):        # \\def\\norm#1{...}
        body, _ = _group(text, m.end() - 1)
        if not (package and ("@" in body or MACHINERY.search(body))) and not ours(m.group(1), body):
            macros.setdefault(m.group(1), (m.group(2).count("#"), body, None))
    for m in re.finditer(r"\\DeclareMathOperator(\*?)\s*\{\\([A-Za-z]+)\}\s*\{", text):
        op = _group(text, m.end() - 1)[0]
        macros[m.group(2)] = (0, "\\operatorname" + m.group(1) + "{" + op + "}", None)
    return macros


def remove_definitions(text):
    """Drop macro/environment definitions with brace matching (bodies may span lines)."""
    # list labels set in the body (\renewcommand{\labelenumi}{..} inside an enumerate) are kept for explicit_items
    head = re.compile(r"\\(?:(?:renew|provide|new)command\*?\s*(?!\{?\\label(?:enum|item)i{1,4}\b)(?:\{\\[A-Za-z@]+\}|\\[A-Za-z@]+)\s*(?:\[\d\])?\s*(?:\[[^\]]*\])?"
                      r"|def\s*\\[A-Za-z@]+[^{]*"
                      r"|(?:re)?newenvironment\*?\s*\{[^}]*\}\s*(?:\[\d\])?\s*(?:\[[^\]]*\])?"
                      r"|DeclareMathOperator\*?\s*\{\\[A-Za-z]+\}"
                      r"|newtheorem\*?\s*\{[^}]*\}\s*(?:\[[^\]]*\])?"
                      r"|newcolumntype\s*\{[^}]*\}\s*(?:\[\d\])?)\s*\{")
    out, pos = [], 0
    while (m := head.search(text, pos)):
        _, end = _group(text, m.end() - 1)
        if m.group(0).startswith("\\renewenvironment") or m.group(0).startswith("\\newenvironment"):
            j = end
            while j < len(text) and text[j] in " \t\n":
                j += 1
            if j < len(text) and text[j] == "{":
                _, end = _group(text, j)
        tail = re.match(r"[ \t]*(?:\[[^\]]*\])?[ \t]*\n?", text[end:])  # \newtheorem{x}{X}[section] and the line end
        out.append(text[pos:m.start()])
        pos = end + (tail.end() if tail else 0)
    out.append(text[pos:])
    text = "".join(out)
    return re.sub(r"\\let\s*\\[A-Za-z@]+\s*=?\s*\\[A-Za-z@]+|\\makeat(?:letter|other)\b", "", text)


_DEFINES = re.compile(r"\\(?:(?:re)?newcommand\*?\s*\{?\\([A-Za-z]+)\}?\s*(?:\[\d\])?\s*(?:\[[^\]]*\])?|def\s*\\([A-Za-z]+))\s*\{")


def group_end(text, pos):
    """Where the brace group or environment that holds pos ends (the end of the text at the top level)."""
    depth = 0
    for m in re.compile(r"\\(?:begin(?:group)?|end(?:group)?)(?![A-Za-z])|\\.|[{}]", re.S).finditer(text, pos):
        tok = m.group()
        if tok == "{" or tok.startswith("\\begin"):
            depth += 1
        elif tok == "}" or tok.startswith("\\end"):
            depth -= 1
            if depth < 0:
                return m.start()
    return len(text)


def split_redefinitions(text):
    """A macro defined again in the document body has its new meaning from there to the end of the group. The later
    definition and the uses it covers get a name of their own, because everything below holds one meaning per name."""
    start, first, again = text.find("\\begin{document}"), {}, []
    for m in _DEFINES.finditer(text):
        name = m.group(1) or m.group(2)
        try:
            body, end = find_group(text, m.end() - 1)
        except ValueError:
            continue
        # counters' printed forms and list labels are read by name further down
        if name in first and body != first[name] and m.start() > start >= 0 and not re.match(r"the|label", name):
            again.append((m.start(), end, name))
        first.setdefault(name, body)
    for k, (a, end, name) in reversed(list(enumerate(again))):
        stop = group_end(text, end)
        new = f"{name}redef{chr(97 + k % 26) * (1 + k // 26)}"
        scope = re.sub(r"\\" + name + r"(?![A-Za-z])", lambda m: "\\" + new, text[a:stop])
        text = text[:a] + scope + text[stop:]
    return text


tex = split_redefinitions(tex)
_tex_as_read = tex
macros = {}
for sty in sorted(SRC.rglob("*.sty"), key=lambda f: (len(f.parts), f.name))[:60]:         # \\usepackage{macros/species} too
    if not (_safe_under(SRC_ROOT, sty) and sty.is_file()):
        continue
    macros.update(collect_macros(strip_comments(read_tex(sty))[0], package=True))
KNOWN_JOURNALS = {"prl", "pra", "prb", "prc", "prd", "pre", "rmp", "apl", "apj", "apjl", "apjs", "aj", "aap", "aaps", "mnras", "araa", "nat", "pasp", "pasj", "jcap", "physrep", "ssr", "icarus",
                  "aplett", "grl", "jgr", "solphys", "planss", "aapr", "apss", "baas", "ao", "gca", "nphysa", "physscr", "na", "nar", "pasa", "memras", "qjras", "sovast"}
_cls = re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", tex)
if _cls and re.match(r"revtex|aastex|mnras|mn2e|aa$|emulateapj|elsart", _cls.group(1)):
    # journal names that these classes define for reference lists
    for _n, _j in {"prl": "Phys. Rev. Lett.", "pra": "Phys. Rev. A", "prb": "Phys. Rev. B", "prc": "Phys. Rev. C", "prd": "Phys. Rev. D", "pre": "Phys. Rev. E", "rmp": "Rev. Mod. Phys.",
                   "apl": "Appl. Phys. Lett.", **({} if _cls.group(1).startswith("revtex") else {
                       "apj": "ApJ", "apjl": "ApJ", "apjs": "ApJS", "aj": "AJ", "aap": "A&A", "aaps": "A&AS", "mnras": "MNRAS", "araa": "ARA&A", "nat": "Nature", "pasp": "PASP",
                       "pasj": "PASJ", "jcap": "J. Cosmology Astropart. Phys.", "physrep": "Phys. Rep.", "ssr": "Space Sci. Rev.", "icarus": "Icarus", "aplett": "Astrophys. Lett."})}.items():
        macros.setdefault(_n, (0, _j.replace("&", r"\&"), None))
def tex_file(name):
    """The text of a file of the TeX distribution, or "". The name comes from the paper: it has to look like the name of a file, never like an option, and kpsewhich makes no files."""
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", name) or ".." in name or not shutil.which("kpsewhich"):
        return ""
    try:
        found = subprocess.run(["kpsewhich", "--no-mktex=tex", "--format=tex", "--", name], cwd="/", capture_output=True, text=True, timeout=30).stdout.strip()
        return pathlib.Path(found).read_text(errors="replace") if found else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""


# the journal names of the class that the paper was built with, whichever version that is: \\newcommand\\apjl{\\ref@jnl{ApJL}}
JOURNALS = {}
if _cls:
    _name = _cls.group(1).strip()
    _own_class = _safe_under(SRC_ROOT, SRC / f"{_name}.cls")
    _text = _own_class.read_text(errors="replace") if _own_class and _own_class.is_file() else tex_file(f"{_name}.cls")
    if _name.startswith("revtex4"):           # REVTeX keeps them in a file for each society
        _society = "aip" if re.search(r"\\documentclass\s*\[[^\]]*\baip\b", tex) else "aps"
        _text += "\n" + tex_file(f"{_society}{_name[6:] if '-' in _name else '4-1'}.rtx")
    for m in re.finditer(r"\\(?:(?:renew|provide|new)command\*?|def)\s*\{?\\([a-z]+)\}?\s*\{\s*(?:\\(?:ref@jnl|jnl@style)\s*)?\{?([A-Z][^{}@]*)\}", _text):
        if (_t := m.group(2).strip()) and re.fullmatch(r"(?:[A-Za-z.,&/() ~]|\\&|\\ )+", _t) and (m.group(1) in KNOWN_JOURNALS or "ref@jnl" in m.group(0) or "jnl@style" in m.group(0)):
            JOURNALS[m.group(1)] = (0, _t.replace("~", " ").replace("\\ ", " "), None)
macros.update(JOURNALS)
PAPER_MACROS = {**{k: v for k, v in macros.items() if k in KNOWN_JOURNALS or k in JOURNALS}, **collect_macros(tex)}
macros.update(PAPER_MACROS)
# astronomy's plain-TeX "less/greater than about" macros (\halign boxes) print as ≲ and ≳
for _n, _sym in (("la", "\\lesssim"), ("ga", "\\gtrsim"), ("lsim", "\\lesssim"), ("gsim", "\\gtrsim")):
    if _n in macros and re.search(r"\\(?:halign|lower|raise|vcenter|offinterlineskip)", macros[_n][1]):
        macros[_n] = (0, _sym, None)
def simple_environments(text):
    """Zero-argument \\newenvironment{name}{begin}{end} definitions (theorem-like wrappers, proof sketches)."""
    envs = {}
    for m in re.finditer(r"\\(?:re)?newenvironment\*?\s*\{(\w+)\}\s*\{", text):
        begin, j = _group(text, m.end() - 1)
        while j < len(text) and text[j] in " \t\n":
            j += 1
        if j < len(text) and text[j] == "{" and "@" not in begin:
            envs[m.group(1)] = (begin, _group(text, j)[0])
    return envs

user_envs = simple_environments(tex)


def environments_with_arguments(text):
    """\\newenvironment{notes}[1][Note]{\\textit{#1:} }{}: what it prints before and after its content is put in its place. A proof keeps its own rule."""
    for m in list(re.finditer(r"\\(?:re)?newenvironment\*?\s*\{(\w+)\}\s*\[(\d)\]\s*(?:(?=\[)(\[(?:[^\[\]{}]|\{[^{}]*\})*\]))?\s*(?=\{)", text)):
        name, n = m.group(1), int(m.group(2))
        begin, k = _group(text, m.end())
        k = re.compile(r"[\s%]*").match(text, k).end()
        end = _group(text, k)[0] if text[k:k + 1] == "{" else ""
        if name == "proof" or "@" in begin or name in ("figure", "table", "abstract"):
            continue
        body_at = max(text.find("\\begin{document}"), 0)
        head, body, pos = text[:body_at], text[body_at:], 0
        while (u := re.compile(r"\\begin\{" + name + r"\}").search(body, pos)):
            i, args = u.end(), []
            if m.group(3):
                o = re.compile(r"\s*\[((?:[^\[\]{}]|\{[^{}]*\})*)\]").match(body, i)
                args.append(o.group(1) if o else m.group(3)[1:-1])
                i = o.end() if o else i
            while len(args) < n and (o := re.compile(r"\s*(?=\{)").match(body, i)):
                a, i = _group(body, o.end())
                args.append(a)
            said = re.sub(r"(\\[A-Za-z]+)?#(\d)", lambda x: (x.group(1) + " " if x.group(1) else "") + (args[int(x.group(2)) - 1] if int(x.group(2)) <= len(args) else ""), begin)
            body = body[:u.start()] + said + body[i:]
            pos = u.start() + len(said)
        text = head + body.replace(f"\\end{{{name}}}", end)
    return text


tex = environments_with_arguments(tex)
AUTOREF_WORDS = {m.group(1): m.group(2).strip() for m in re.finditer(
    r"\\(?:newcommand|renewcommand|providecommand|def)\*?\s*\{?\\([A-Za-z@]+)autorefname\}?\s*\{([^{}]*)\}", tex)}
theorems, theorem_count = {}, {}       # name -> printed word; name -> (counter it steps, section or chapter its numbers start with, or None; unnumbered: None)
for m in re.finditer(r"\\newtheorem(\*?)\s*\{([\w*-]+)\}\s*(?:\[([\w*-]+)\])?\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*(?:\[(\w+)\])?", tex):
    # LyX writes the word as \\protect\\theoremname, which its babel or the paper defines
    theorems[m.group(2)] = re.sub(r"\\([A-Za-z]+)name(?![A-Za-z])", lambda n: macros[n.group(1) + "name"][1] if macros.get(n.group(1) + "name", (1,))[0] == 0 else n.group(1).capitalize(), m.group(4)).strip()
    shared = theorem_count.get(m.group(3) or "", None)
    theorem_count[m.group(2)] = None if m.group(1) else shared or (m.group(3) or m.group(2), m.group(5))
# those of the class itself: the page says which number each one carries
for _env in set(re.findall(r"\\begin\s*\{(\w+)\}", tex)) & set(CLASS_THEOREMS):
    if _env not in theorems and not re.search(r"\\(?:re)?newenvironment\*?\s*\{" + _env + r"\}", tex) and re.search(CLASS_THEOREMS[_env] + r"\s+[A-Z]?\.?\d", printed_text(), re.I):
        theorems[_env], theorem_count[_env] = CLASS_THEOREMS[_env], ("thm" if "thm" in tex and re.search(r"\\begin\s*\{thm\}", tex) else _env, None)


def float_schemes(t):
    """\\renewcommand{\\thefigure}{S\\arabic{figure}} and \\setcounter{figure}{0} in the text become marks that float_number() reads: a figure without a label
    after them is Figure S1."""
    head = max(t.find("\\begin{document}"), 0)
    out, pos = [t[:head]], head
    for m in re.compile(r"\\(?:renewcommand\*?\s*\{?\\the(figure|table)\}?|def\\the(figure|table))\s*(?=\{)|\\setcounter\s*\{(figure|table)\}\s*\{(-?\d+)\}").finditer(t, head):
        if m.start() < pos:
            continue
        kind, end = m.group(1) or m.group(2) or m.group(3), m.end()
        if m.group(3):
            said = f"count={m.group(4)}"
        else:
            body, end = find_group(t, m.end())
            body = re.sub(r"\\(?:arabic|@arabic|number)\s*(?:\{\s*" + kind + r"\s*\}|\\c@" + kind + ")", "#", re.sub(r"\\(?:text(?:normal|rm)?|mbox)\s*\{([^{}]*)\}", r"\1", body)).strip()
            if not re.fullmatch(r"[A-Za-z0-9 .\-]*#", body):
                continue
            said = f"form={body}"
        out += [t[pos:m.start()], f"\\zzfloats{{{'fig' if kind == 'figure' else 'table'}:{said}}}"]
        pos = end
    return "".join(out) + t[pos:]


tex = float_schemes(tex)
tex = remove_definitions(tex)


def after_command(text, at, body):
    """The body of a macro used at `at`, kept apart from a command it follows: \\partial\\Vs is \\partial V_s, not \\partialV_s."""
    return " " + body if body[:1].isalpha() and re.search(r"\\[A-Za-z]+$", text[max(0, at - 40):at]) else body


for _ in range(3):              # a macro can use one with a longer name
    _before = tex
    for name in sorted(macros, key=len, reverse=True):
        nargs, body, _ = macros[name]
        if nargs == 0 and "\\" + name in tex:
            if _before is not tex and re.search(r"\\" + name + r"(?![A-Za-z])", body):
                continue        # \\let\\old\\x \\def\\x{\\old ...}: once is enough
            pat = re.compile(r"\\" + name + r"(?![A-Za-z])(\{\})?")
            tex = pat.sub(lambda m, b=body.rstrip("~"): after_command(m.string, m.start(), b), tex)
    if tex == _before:
        break
# CVPR/ICCV styles end \eg, \vs, \etal with \onedot: a period unless one follows (its @-body is never collected)
if "onedot" not in macros:
    tex = re.sub(r"\\onedot(?![A-Za-z])(\{\})?(\.)?", ".", tex)


def expand_arg_macros(text, macros=macros):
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
            rep = re.sub(r"#([1-9])", lambda pm: args[int(pm.group(1)) - 1] if int(pm.group(1)) <= len(args) else pm.group(0), body)
            text = text[:m.start()] + after_command(text, m.start(), rep) + text[i:]
            pos = m.start()
    return text


# ---------- aux: labels and citations ----------
def _is_from_build(path):
    """Whether this is a file that the build left, and no link out of build/. A second name (a hard link) can lead out of it too."""
    return bool(_safe_under(BUILD.resolve(), path)) and path.is_file() and path.stat().st_nlink == 1


def _from_build(name):
    """The text of a file that the build left, or ""."""
    return read_tex(BUILD / name) if _is_from_build(BUILD / name) else ""


def _aux_text(name, seen=()):
    """An .aux file with the .aux files of its \\include'd parts in their places, each between two lines that say so. LaTeX writes a part's
    pages into the part's own file. A file without them is left over from an earlier build, because \\includeonly leaves the part out now."""
    if name in seen:
        return ""
    return re.sub(r"^\\@input\{([^{}]*)\}[ \t]*$", lambda m: f"% paper-extract part\n{_aux_text(m.group(1), (*seen, name))}\n% paper-extract part", _from_build(name), flags=re.M)


_built = json.loads(_from_build("paper_extract.json") or "{}")
if _built.get("version") != BUILD_VERSION:
    sys.exit(f"build/ was made by another version of build_tex.py ({_built.get('version', 'an old one without a number')}; this is {BUILD_VERSION}), so page "
             f"numbers and missing figures would be wrong. Make it again: python {pathlib.Path(__file__).with_name('build_tex.py')} {P}")
aux = _aux_text(f"{stem}.aux")
if not aux:
    sys.exit(f"build/{stem}.aux is missing, empty, a link out of build/ or a file with a second name: run build_tex.py --force")
labels = {}
# \newlabel{key}{{number}{page}...}; a \tag'd number is braced once more ({{{HAM1}}{5}...}), and a number can have a colour ({\textcolor{red}{2}})
for m in re.finditer(r"\\newlabel\{([^}]*)\}(?=\{\{)", aux):
    if m.group(1).endswith("@cref"):
        continue
    fields = _group(aux, m.end())[0]
    number, k = _group(fields, 0)
    page = _group(fields, k)[0] if fields[k:k + 1] == "{" else ""
    if re.search(r"\\caption@xref", number):      # a label in a float before its caption, which names nothing
        number = ""
    _title = _group(fields, _group(fields, k)[1])[0] if fields[k:k + 1] == "{" and fields[_group(fields, k)[1]:_group(fields, k)[1] + 1] == "{" else ""
    labels[m.group(1)] = {"number": cell_to_text(number, bold_markdown=False) if re.search(r"[\\{$]", number) else number, "page": page, **({"title": _title} if _title and "\\nameref" in tex else {})}
# a label defined twice points wherever LaTeX last put it; it cannot confirm a number
for _k, _c in Counter(re.findall(r"\\newlabel\{([^}]*)\}", aux)).items():
    if _c > 1 and _k in labels:
        labels[_k]["duplicate"] = True
# .aux pages are printed page numbers, which restart in many appendices. The build writes a line before the labels of each page with the
# number of that page in the PDF and its printed number. A label without such a line, or with another printed number, has no certain page:
# it gets None, and later stages look for the page that prints it. (The target of a hyperref link is no substitute: LaTeX keeps only the
# first of two targets with one name, and the target of a heading can stay on the page before it.)
_shipped = [(m.start(), m.group(1), m.group(2)) for m in re.finditer(r"^% paper-extract (?:page: (\d+) printed (.*)|part)$", aux, re.M)]
_last_page = next((s[1] for s in reversed(_shipped) if s[1]), None)
no_pages = None
if not _last_page:
    no_pages = "the LaTeX build did not record its pages"
elif int(_last_page) != _built.get("pages_built"):
    no_pages = f"the build recorded {_last_page} pages and its PDF has {_built.get('pages_built')}"
elif _built.get("pages_arxiv") not in (None, _built.get("pages_built")):
    no_pages = f"our build has {_built['pages_built']} pages and the published PDF has {_built['pages_arxiv']}"
for m in re.finditer(r"\\newlabel\{([^}]*)\}(.*)$", aux, re.M):
    lab = labels.get(m.group(1))
    if lab is None:
        continue
    lab["printed_page"] = printed = lab.get("printed_page", lab["page"])
    at = next((s for s in reversed(_shipped) if s[0] < m.start()), None)
    # the second part of a label is its printed page, which can hold braces and spaces of its own: {{number}{\textbf  {2}}...}
    same = at and at[1] and re.match(r"\{\{(?:[^{}]|\{[^{}]*\})*\}\{" + re.escape("".join(at[2].split())) + r"\}", "".join(m.group(2).split()))
    lab["page"] = at[1] if same and not no_pages else None
    # hyperref anchors ("table.caption.3", "section.2") say what kind of object a label points to
    if kind := re.search(r"\{([A-Za-z@]+)\.[^{}]*\}\{[^{}]*\}\}\s*$", m.group(2)):
        lab["kind"] = kind.group(1)
# as many pages do not prove the same page breaks: the published page must print the label's object
_not_there, _placed, _floats = [], {}, {}
if (P / "raw/paper.pdf").is_file():
    _placed = {k: place for k, place in places(aux, _used, _floats).items() if labels.get(k, {}).get("page")}
    _not_there = labels_not_there(BUILD / f"{stem}.pdf", P / "raw/paper.pdf", _placed) if _is_from_build(BUILD / f"{stem}.pdf") else list(_placed)
    for k in _not_there:
        labels[k]["page"] = None
_unsure = sorted(k for k, lab in labels.items() if lab["page"] is None)
_no_page = {"labels": _unsure, "of": len(labels), **({"why": no_pages} if no_pages else {}), **({"not_confirmed": sorted(_not_there)} if _not_there else {}),
            **{kind: names for kind, mark, value in (("not_recorded", "apart", "unrecorded"), ("not_at_object", "apart", True), ("linked_elsewhere", "apart", "linked"), ("begins_elsewhere", "object", None), ("beside_figure", "figure", None))
               if (names := sorted(k for k in _not_there if mark in _placed[k] and value in (None, _placed[k][mark])))}}
if _unsure:
    print(f"WARNING: {labels_said(_no_page)}")
# cleveref writes \newlabel{key@cref}{{[type][...]...}...}, giving the exact counter type for custom boxes/theorems
for m in re.finditer(r"\\newlabel\{([^}]*)@cref\}\{\{\[([^\]]+)\]", aux):
    if m.group(1) in labels:
        labels[m.group(1)]["cref_type"] = m.group(2)
cites = {}
for m in re.finditer(r"\\bibcite\{([^}]*)\}\{", aux):
    key = m.group(1).removesuffix(":anon")            # the rmaa class writes each key twice
    raw, _ = find_group(aux, m.end() - 1)
    # the styles of ACL conferences before 2020: \\bibcite{key}{\\protect \\citename {Coecke et al., }2010}
    # and those of IJCAI and AAAI: \\citeauthoryear {Boella \\bgroup \\em  et al.\\egroup }{2018}
    raw = re.sub(r"\\bgroup\s*\\(?:em|it)(?![A-Za-z])\s*|\\egroup\s*", "", raw)
    if acl := re.search(r"\\citename\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*(\d{4}[a-z]?)", raw) or re.search(r"\\citeauthoryear\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*\{(\d{4}[a-z]?)\}", raw):
        cites[key] = {"n": len(cites) + 1, "year": acl.group(2), "label": cell_to_text(acl.group(1).replace("~", " "), bold_markdown=False).strip(" ,"), "style": "author-year"}
        continue
    # natbib author-year format: {{num}{year}{{short_author}}{{long_author}}}
    if raw.startswith("{"):
        p = 0
        fields = []
        while p < len(raw) and len(fields) < 4:
            while p < len(raw) and raw[p] in " \t\n":
                p += 1
            if p < len(raw) and raw[p] == "{":
                grp, p = find_group(raw, p)
                fields.append(grp)
            else:
                break
        if len(fields) >= 3 and fields[0].strip().isdigit() and fields[2].startswith("{"):
            short_raw, _ = find_group(fields[2], 0)
            year = re.sub(r"[{}]", "", fields[1]).strip()
            label = cell_to_text(short_raw.replace("~", " "), bold_markdown=False).strip()
            if label:
                cites[key] = {"n": int(fields[0].strip()), "year": year, "label": label, "style": "author-year"}
                if len(fields) > 3 and (_long := cell_to_text((_group(fields[3], 0)[0] if fields[3].startswith("{") else fields[3]).replace("~", " "), bold_markdown=False).strip()):
                    cites[key]["long"] = _long
                continue
    # plain/numeric styles: \bibcite{key}{12}, natbib numeric: {{12}{}{{}}{{}}}
    n = find_group(raw, 0)[0] if raw.startswith("{") and find_group(raw, 0)[1] == len(raw.rstrip()) else raw       # {A Company Inc.}, 1999 is one label
    # alpha styles: RWC{\etalchar{+}}19 or RWC{$^{+}$}19 prints RWC+19
    n = re.sub(r"\\etalchar\s*\{([^{}]*)\}", r"\1", n)
    n = re.sub(r"\$\^\{?([^{}$]*)\}?\$", r"\1", n).replace("{", "").replace("}", "").strip()
    cites[key] = {"n": int(n) if n.isdigit() else n, "year": "", "label": n, "style": "numeric"}
_DOC_CLS_M = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", tex)
_CLASS_OPTS = (_DOC_CLS_M.group(1) or "") if _DOC_CLS_M else ""
_CLASS = _DOC_CLS_M.group(2) if _DOC_CLS_M else ""
natbib_opts = ",".join(x for tup in re.findall(r"\\PassOptionsToPackage\{([^}]*)\}\{natbib\}|\\usepackage\[([^\]]*)\]\{natbib\}"
                                               r"|\\setcitestyle\{([^}]*)\}", tex) for x in tup if x)
_acmart_numeric = (_CLASS == "acmart"
                   and not re.search(r"\bauthoryear\b", _CLASS_OPTS)
                   and not re.search(r"\\citestyle\{acmauthoryear\}", tex))
if re.search(r"\bnumbers\b|\bsuper\b", natbib_opts) or _acmart_numeric:  # natbib still writes author-year labels to the .aux
    for c in cites.values():
        c["style"] = "numeric"
for m in re.finditer(r"\\harvardcite\s*(?=\{)", aux):         # the harvard package: {key}{all names}{short}{year}
    _f, _k = [], m.end()
    while len(_f) < 4 and aux[_k:_k + 1] == "{":
        _a, _k = _group(aux, _k)
        _f.append(_a)
    if len(_f) == 4 and _f[0] not in cites:
        cites[_f[0]] = {"n": len(cites) + 1, "year": _f[3].strip(), "label": cell_to_text(_f[2], bold_markdown=False).strip(), "long": cell_to_text(_f[1], bold_markdown=False).strip(),
                        "style": "author-year"}
if "\\harvardcite" in aux:
    tex = re.sub(r"\\citeasnoun(?![A-Za-z])", r"\\citet", re.sub(r"\\citename(?![A-Za-z])", r"\\citeauthor", tex))
    tex = re.sub(r"\\possessivecite\s*\{([^{}]*)\}", r"\\citeauthor{\1}'s (\\citeyear{\1})", tex)
    tex = re.sub(r"\\citeaffixed\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\\citep[\2][]{\1}", tex)
sort_cites = "sort" in natbib_opts or _acmart_numeric
compress_cites = "compress" in natbib_opts or _acmart_numeric
style = "numeric" if cites and all(c["style"] == "numeric" for c in cites.values()) else "author-year"


def _year_separator():
    """What natbib prints between two years of one author: ", ", or the last argument of \\bibpunct or yysep=... of the paper or its style."""
    places = [tex, *(f.read_text(errors="ignore") for f in SRC.glob("*.sty") if _safe_under(SRC_ROOT, f) and f.is_file())]
    for t in places:
        for m in reversed(list(re.finditer(r"(?m)^[^%\n]*?(?:\\bibpunct(?:\[[^\]]*\])?((?:\{[^{}]*\}){6})|yysep\s*=\s*\{([^{}]*)\})", t))):
            sep = re.findall(r"\{([^{}]*)\}", m.group(1))[5] if m.group(1) else m.group(2)
            return (sep.strip() or ",") + " "
    return ", "


YEAR_SEP = _year_separator()


if style == "author-year" and len(cites) >= 3:
    # some classes (revtex with a numeric journal style) write names and years to the .aux and print numbers: the page decides
    _named = [_letters(cell_to_text(str(c["label"]), False)) + str(c["year"])[:4] for c in cites.values() if c.get("label") and c.get("year")]
    if _named and sum(n in printed_letters() for n in _named) < 0.1 * len(_named):
        style = "numeric"
        for c in cites.values():
            c["style"] = "numeric"
        if _CLASS.startswith("revtex"):
            sort_cites = compress_cites = True


def ranges_printed():
    """Whether a list of three or more numbers in a row is printed as a range, [2-5], or in full, [2,3,4,5]; None when the page has neither."""
    page, votes = re.sub(r"\s+", "", printed_text()).replace("−", "-").replace("–", "-"), [0, 0]
    for keys in re.findall(r"\\cite[a-z]*\*?\s*(?:\[[^\]]*\])*\{([^{}]*,[^{}]*,[^{}]*)\}", tex):
        nums = sorted(int(cites[k.strip()]["n"]) for k in keys.split(",") if str(cites.get(k.strip(), {}).get("n", "")).isdigit())
        if len(nums) >= 3 and nums == list(range(nums[0], nums[-1] + 1)):
            votes[0] += f"{nums[0]}-{nums[-1]}" in page
            votes[1] += ",".join(map(str, nums)) in page
    return votes[0] > votes[1] if votes[0] != votes[1] else None


if style == "numeric" and (_ranges := ranges_printed()) is not None:
    compress_cites, sort_cites = _ranges, sort_cites or _ranges


def tex_label(c):
    """A citation's label (plain text) as TeX source: a bare & would split the table cell it is cited in."""
    return re.sub(r"(?<!\\)([&%#_$])", r"\\\1", str(c["label"]))


def _name_year_separator():
    """Between name and year in brackets: a comma, or only a space (harvard, some economics journals), as the page prints it most often."""
    page, votes = re.sub(r"\s+", "", printed_text()), Counter()
    for c in cites.values():
        name = re.sub(r"\s+", "", str(c.get("label") or ""))
        if name and c.get("year"):
            votes[", "] += f"{name},{c['year']}" in page
            votes[" "] += f"{name}{c['year']}" in page
    return " " if votes[" "] > votes[", "] else ", "


NAME_YEAR_SEP = _name_year_separator()


def cite_text(keys, cmd, notes):
    if cmd in ("num", "yearpar"):
        inner = cite_text(keys, "p" if cmd == "num" else "year", notes)
        return re.sub(r"^\[(.*)\]$", r"\1", inner) if cmd == "num" else f"({inner})"
    ks = [k.strip() for k in keys.split(",") if k.strip()]
    pre, post = (notes + [None, None])[:2] if len(notes) == 2 else (None, notes[0] if notes else None)
    if style == "numeric" or (ks and all(cites.get(k, {}).get("style") == "numeric" for k in ks)):
        known = [cites[k] for k in ks if k in cites]
        named = lambda c: tex_label(c) if c["label"] != str(c["n"]) else None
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
    if sort_cites and len(ks) > 1 and all(k in cites and isinstance(cites[k].get("n"), int) for k in ks):
        ks = sorted(ks, key=lambda k: cites[k]["n"])
    if cmd not in ("author", "year") and len(ks) > 1 and all(k in cites for k in ks) and len({cites[k]["label"] for k in ks}) < len(ks) and not each_with_its_name([cites[k] for k in ks]):
        # natbib prints an author once for several years in a row: Smith et al., 2023a,b
        grouped = []
        for k in ks:
            c = cites[k]
            if grouped and grouped[-1][0] == tex_label(c):
                grouped[-1][1].append(c["year"])
            else:
                grouped.append((tex_label(c), [c["year"]]))
        parts = []
        for lab, yrs in grouped:
            y_out = []
            for y in yrs:
                if y_out and len(y) == 5 and len(y_out[-1]) >= 5 and y[:4] == y_out[-1][:4] and y[4].isalpha():
                    y_out[-1] = f"{y_out[-1]},{y[4]}"
                else:
                    y_out.append(y)
            parts.append(f"{lab} ({YEAR_SEP.join(y_out)})" if cmd == "t" else f"{lab}, {YEAR_SEP.join(y_out)}")
    else:
        parts = []
        for k in ks:
            c = cites.get(k)
            if not c:
                parts.append(f"[UNRESOLVED CITATION {k}]")
            elif cmd in ("t", "author"):
                parts.append(tex_label(c) + ("" if cmd == "author" else f" ({c['year']})"))
            elif cmd == "year":
                parts.append(c["year"])
            else:
                parts.append(f"{tex_label(c)}{NAME_YEAR_SEP}{c['year']}")
    body = ("; " if cmd != "author" else ", ").join(parts)
    if cmd == "t" and (pre or post) and body.endswith(")"):           # Lee (2009, page 7), Lee (see 2009)
        at = body.rindex("(") + 1
        body = body[:at] + (f"{pre} " if pre else "") + body[at:-1] + (f", {post}" if post else "") + ")"
    if cmd in ("t", "author", "year", "alp"):
        return body + (f", {post}" if post and cmd == "alp" else "")
    return "(" + (f"{pre} " if pre else "") + body + (f", {post}" if post else "") + ")"


# If biblatex was used, .aux has \abx@aux@cite instead of \bibcite; pre-populate cites from biblatex .bbl entries
_bbl_pre = _from_build(f"{stem}.bbl")
if "\\entry{" in _bbl_pre:           # biblatex's own spaces and signs in names and pages
    _bbl_pre = re.sub(r"\\bib(?:namedelim[a-z]|initdelim)(?![A-Za-z])\s*", " ", _bbl_pre)
    _bbl_pre = re.sub(r"\\bibinitperiod(?![A-Za-z])\s*", ".", re.sub(r"\\bib(?:range|daterange)dash(?![A-Za-z])\s*", "–", re.sub(r"\\bibinithyphendelim(?![A-Za-z])\s*", ".-", _bbl_pre)))
_biblatex_entries = []
if not cites and "\\entry{" in _bbl_pre:
    _is_num_bl = bool(re.search(r"\\usepackage\[[^\]]*style=(?:numeric|ieee|nature|science)", tex))
    _pos_bl = 0
    while (em := re.search(r"\\entry\{([^}]*)\}\{([^}]*)\}", _bbl_pre[_pos_bl:])):
        ekey = em.group(1)
        ebody_start = _pos_bl + em.end()
        ebody_end = _bbl_pre.find("\\endentry", ebody_start)
        if ebody_end == -1:
            break
        ebody = _bbl_pre[ebody_start:ebody_end]
        _pos_bl = ebody_end + len("\\endentry")
        # Extract authors from \name{author}{N}{}{...} (family={X}, given={Y})
        families = re.findall(r"family=\{((?:[^{}]|\{[^{}]*\})*)\}", ebody)
        givens = re.findall(r"given=\{((?:[^{}]|\{[^{}]*\})*)\}", ebody)
        def _bl_field(name):
            fm = re.search(r"\\field\{" + name + r"\}\s*\{", ebody)
            return cell_to_text(find_group(ebody, fm.end() - 1)[0], bold_markdown=False).strip() if fm else ""
        def _bl_verb(name):
            vm = re.search(r"\\verb\{" + name + r"\}\s*\n([^\n]+)", ebody)
            return vm.group(1).strip() if vm else ""
        title = _bl_field("title")
        year = _bl_field("year") or _bl_field("date")[:4]
        journal = _bl_field("journaltitle") or _bl_field("booktitle")
        vol, num_f, pgs = _bl_field("volume"), _bl_field("number"), _bl_field("pages")
        doi_v, url_v = _bl_verb("doi"), _bl_verb("url")
        auth_pairs = [f"{cell_to_text(g, False)} {cell_to_text(f, False)}".strip() for f, g in zip(families, givens)] or [cell_to_text(f, False) for f in families]
        authors = ", ".join(auth_pairs)
        short = (cell_to_text(families[0], False) + (" et al." if len(families) > 2 else f" and {cell_to_text(families[1], False)}" if len(families) == 2 else "")) if families else ekey
        n_idx = len(_biblatex_entries) + 1
        cites[ekey] = {"n": n_idx, "year": year, "label": str(n_idx) if _is_num_bl else short,
                       "style": "numeric" if _is_num_bl else "author-year"}
        venue_parts = [p for p in (journal, f"{vol}({num_f})" if vol and num_f else vol, pgs, f"({year})" if year else "", f"doi:{doi_v}" if doi_v else "", url_v) if p]
        printed = [p for p in (authors, title, " ".join(venue_parts)) if p]
        _biblatex_entries.append({
            "key": ekey, "label": str(n_idx) if _is_num_bl else f"{short}, {year}", "number": n_idx,
            "authors": authors, "title": title, "venue": " ".join(venue_parts),
            "urls": [u for u in (url_v, f"https://doi.org/{doi_v}" if doi_v else "") if u],
            "printed": printed,
        })
    style = "numeric" if cites and all(c["style"] == "numeric" for c in cites.values()) else "author-year"


def each_with_its_name(cs):
    """Whether the page repeats an author at every year of one citation: (Lee et al., 1991; Lee et al., 1999)."""
    for a, b in zip(cs, cs[1:]):
        if a["label"] == b["label"]:
            name = _letters(tex_label(a))
            return f"{name}{a['year']}{name}{b['year']}" in printed_letters() and f"{name}{a['year']}{b['year']}" not in printed_letters()
    return False


def cite_sub(m):
    pre_cmd, post_cmd = m.group(2) or "", m.group(3) or ""
    if pre_cmd in ("paren", "auto", "foot", "full", "online", "short") and not post_cmd.startswith("A"):
        cmd = "p"
    elif pre_cmd == "text":
        cmd = "t"
    else:
        cmd = {"": "p" if m.group(4) or pre_cmd else PLAIN_CITE, "p": "p", "t": "t", "author": "author", "year": "year", "alp": "alp", "alt": "t",
               "yearpar": "yearpar", "num": "num", "N": "t", "A": "t", "NP": "alp", "year*": "year"}.get(post_cmd, "p")
    notes = [_CITE.sub(cite_sub, n) for n in re.findall(r"\[([^\]]*)\]", m.group(4) or "")]           # a note can cite another paper
    keys = [k.strip() for k in m.group(5).split(",")]
    # \\citet* prints all authors, and so does the first citation of a paper with natbib's longnamesfirst
    full = [k for k in keys if cites.get(k, {}).get("long") and ("*" in m.group(0)[:m.start(4) - m.start()] or "longnamesfirst" in natbib_opts and k not in _cited)]
    _cited.update(keys)
    short = {k: cites[k]["label"] for k in full}
    for k in full:
        cites[k]["label"] = cites[k]["long"]
    said = cite_text(m.group(5), cmd, notes)
    for k, label in short.items():
        cites[k]["label"] = label
    return (" " if m.group(1) else "") + said


_cited = set()
_CITE = re.compile(r"(~?)\\(paren|text|auto|foot|full|online|short|[Pp]aren|)[Cc]ite(p|t|author|yearpar|year|alp|alt|num|NP|N|A|)(?![A-Za-z])\*?((?:\[[^\]]*\]){0,2})\{([^}]*)\}")


def plain_cite():
    """What a plain \\cite prints in an author-year paper, "Lee (2009)" or "(Lee, 2009)": packages and classes differ, so the published page says, by what
    stands there after the words before the command."""
    plain = lambda t: re.sub(r"[^a-z0-9()]", "", unicodedata.normalize("NFKD", t.replace("-\n", "")).lower())
    page, votes = plain(printed_text()), {"t": 0, "p": 0}
    for m in _CITE.finditer(tex):
        if not (m.group(2) or m.group(3) or m.group(4)):
            c = cites.get(m.group(5).split(",")[0].strip()) or {}
            name, year = plain(str(c.get("label") or "")), plain(str(c.get("year") or ""))
            before = plain(re.sub(r"\\[A-Za-z@]+\*?|[{}$~()]", " ", tex[max(0, m.start() - 80):m.start()].split("}")[-1]))[-14:]
            if name and year and len(before) >= 6:
                votes["t"] += f"{before}{name}({year}" in page
                votes["p"] += f"{before}({name}{year}" in page
    return "t" if votes["t"] > votes["p"] else "p"


if "\\citename" in aux:          # ACL's \\newcite{x} is Coecke et al. (2010), and its \\shortcite{x} is (2010)
    tex = re.sub(r"\\newcite(?![A-Za-z])", r"\\citet", re.sub(r"\\shortcite(?![A-Za-z])", r"\\citeyearpar", tex))
PLAIN_CITE = plain_cite() if style != "numeric" else "p"
tex = _CITE.sub(cite_sub, tex)
KIND_NAMES = {"section": "Section", "subsection": "Section", "subsubsection": "Section", "appendix": "Appendix",
              "table": "Table", "figure": "Figure", "equation": "Equation", "theorem": "Theorem", "lemma": "Lemma",
              "proposition": "Proposition", "corollary": "Corollary", "definition": "Definition", "algorithm": "Algorithm"}

# \\autoref takes its words from \\<counter>autorefname; hyperref names a line of an algorithm after a counter with an @ in it
KIND_NAMES.update(AUTOREF_WORDS)

# cleveref defaults + preamble \crefname/\Crefname overrides
_pre_cref = tex.split("\\begin{document}", 1)[0] if "\\begin{document}" in tex else ""
_cref_opts = set(re.findall(r"[A-Za-z]+", " ".join(re.findall(r"\\usepackage\s*\[([^\]]*)\]\s*\{cleveref\}", _pre_cref))))
_cref_noabbrev = "noabbrev" in _cref_opts
_cref_cap = ("capitalize" in _cref_opts) or ("capitalise" in _cref_opts)
# cleveref's own English names. An appendix is a type of its own; a subsection takes the name of its section.
_CREF_NAMES = {"section": ("section", "sections"), "subsection": ("section", "sections"), "subsubsection": ("section", "sections"), "chapter": ("chapter", "chapters"),
               "part": ("part", "parts"), "page": ("page", "pages"), "footnote": ("footnote", "footnotes"), "enumi": ("item", "items"), "enumii": ("item", "items"),
               "appendix": ("appendix", "appendices"), "subappendix": ("appendix", "appendices"), "subsubappendix": ("appendix", "appendices"),
               "table": ("table", "tables"), "subtable": ("table", "tables"), "figure": ("figure", "figures"), "subfigure": ("figure", "figures"),
               "equation": ("equation", "equations"), "subequation": ("equation", "equations"), "corollary": ("corollary", "corollaries"),
               **{k: (k, k + "s") for k in ("theorem", "lemma", "proposition", "definition", "algorithm", "result", "example", "remark", "note", "listing", "line")}}
_capital = lambda pair: tuple(w[0].upper() + w[1:] for w in pair)
CREF_UPPER = {k: _capital(v) for k, v in _CREF_NAMES.items()}
CREF_LOWER = dict(_CREF_NAMES)
if not _cref_noabbrev:
    CREF_LOWER.update({"figure": ("fig.", "figs."), "subfigure": ("fig.", "figs."), "equation": ("eq.", "eqs."), "subequation": ("eq.", "eqs.")})
if _cref_cap:
    CREF_LOWER = {k: (s[0].upper() + s[1:], p[0].upper() + p[1:]) for k, (s, p) in CREF_LOWER.items()}
for _cm in re.finditer(r"\\(crefname|Crefname)\{([^}]*)\}\{([^}]*)\}\{([^}]*)\}", _pre_cref):
    (CREF_UPPER if _cm.group(1) == "Crefname" else CREF_LOWER)[_cm.group(2).strip()] = (
        cell_to_text(_cm.group(3), bold_markdown=False).strip(),
        cell_to_text(_cm.group(4), bold_markdown=False).strip(),
    )


def _join_and(items, last=" and "):
    """cleveref: A and B; A, B and C for numbers; A, B, and C (last=", and ") for groups of them."""
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + last + items[-1]


def _cref_numbers(nums):
    """The numbers of one kind in order, three or more in a row as a range: Tables 10 to 13."""
    key = lambda n: [(1, int(x), "") if x.isdigit() else (0, 0, x) for x in re.findall(r"\d+|[A-Za-z]+", n)]
    runs = []
    for n in sorted(dict.fromkeys(nums), key=key):
        k, p = key(n), key(runs[-1][-1]) if runs else None
        if p and len(k) == len(p) and k[:-1] == p[:-1] and k[-1][0] == p[-1][0] == 1 and k[-1][1] == p[-1][1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    return [x for r in runs for x in ([f"{r[0]} to {r[-1]}"] if len(r) > 2 else r)]


def cref_type(lab):
    """What cleveref calls a label's object. Its older and newer versions name a section of the appendix differently, so the page decides."""
    kind = lab.get("cref_type") or lab.get("kind")
    if kind in ("section", "subsection", "subsubsection", "appendix", "subappendix", "subsubappendix") and re.match(r"[A-Z](?:\.|$)", lab["number"]):
        said = {w.lower() for w in re.findall(r"(?i)\b(appendix|section)[\s~]+" + re.escape(lab["number"]) + r"(?![\w.]*\w)", printed_text())}
        kind = "appendix" if said == {"appendix"} else "section" if said == {"section"} else kind
    return kind


def ref_sub(m):
    cmd = m.group(1)
    keys = [k.strip() for k in m.group(2).split(",")] if m.group(2).strip() not in labels else [m.group(2).strip()]     # a comma can be part of the name
    if cmd in ("cref", "Cref"):
        table = CREF_UPPER if cmd == "Cref" else CREF_LOWER
        groups = {}
        for k in keys:
            lab = labels.get(k)
            ctype = cref_type(lab) if lab else None
            groups.setdefault(ctype, []).append((f"({lab['number']})" if ctype == "equation" else lab["number"]) if lab else "??")
        parts = []
        for ctype, nums in groups.items():
            n = _join_and(_cref_numbers(nums))
            parts.append(f"{table[ctype][len(nums) > 1]} {n}" if ctype in table else n)
        return _join_and(parts, ", and ")
    out = []
    for k in keys:
        lab = labels.get(k)
        if not lab:
            out.append("??")
            continue
        v = lab.get("printed_page", lab["page"]) if cmd == "pageref" else lab["number"]
        if cmd == "eqref":
            v = f"({v})"
        elif cmd == "autoref" and (kind := lab.get("kind")) in KIND_NAMES:
            v = f"{KIND_NAMES[kind]} {v}"
        out.append(v)
    return ", ".join(out)


# \\nameref prints the heading or the caption that a label stands in
tex = re.sub(r"\\[Nn]ameref\*?\s*\{([^{}]*)\}", lambda m: labels.get(m.group(1).strip(), {}).get("title") or m.group(0), tex)


def crefrange_sub(m):
    a, b = labels.get(m.group(2).strip()), labels.get(m.group(3).strip())
    if not a or not b:
        return "??"
    names = (CREF_UPPER if m.group(1) == "C" else CREF_LOWER).get(a.get("cref_type") or a.get("kind"))
    return (names[1] + " " if names else "") + f"{a['number']} to {b['number']}"


def theorem_printed(word, body, opt):
    """The number the page prints between the theorem's word and its first words, or None."""
    first = _letters(cell_to_text(re.sub(r"\\label\{[^}]*\}|ZZ\w+ZZ.*", " ", (opt + " " if opt else "") + body[:300], flags=re.S), bold_markdown=False))[:14]
    if len(first) < 10:
        return None
    found = {m.group(1) for m in re.finditer(re.escape(cell_to_text(word, False)) + r"\s+((?:[A-Z]\.?)?\d+(?:\.\d+)*)", printed_text())
             if _letters(printed_text()[m.end():m.end() + 120]).startswith(first[:12])}
    return found.pop() if len(found) == 1 else None


def optional(body):
    """(the text of an optional argument that starts the body, the rest). It can hold brackets of its own: [Moor and Quay [61]]."""
    k = len(body) - len(body.lstrip())
    if body[k:k + 1] != "[":
        return None, body
    depth = 0
    for i in range(k, len(body)):
        if body[i] == "\\":
            continue
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(body[i], 0)
        if depth == 0:
            return body[k + 1:i], body[i + 1:]
    return None, body


theorem_queue = {}


def labels_from_page():
    """The numbers of labelled theorems and equations as the page has them. A class that is not installed counts in its own way (Theorem 2.3, where a
    stand-in counts Theorem 3), and every reference to them follows."""
    for m in re.finditer(r"\\begin\s*\{(\w+)\}", tex):
        if m.group(1) in theorems and theorem_count.get(m.group(1)) is not None:
            opt, body = optional(tex[m.end():m.end() + 900])
            lab = re.match(r"\s*\\label\{([^}]*)\}", body)
            if lab and lab.group(1) in labels and (said := theorem_printed(theorems[m.group(1)], body, opt)) and said != labels[lab.group(1)]["number"]:
                labels[lab.group(1)]["number"] = said
    if not _built.get("stood_in"):
        return
    # as many Lemma n.m at the start of a line as the LaTeX has lemmas: they are the same ones, in the same order
    for word in set(theorems.values()):
        said = re.findall(r"(?m)^" + re.escape(cell_to_text(word, False)) + r"\s+([A-Z\d]+(?:\.\d+)+)\.?\s+(?=[A-Z(\[])", printed_text())
        here = [m for m in re.finditer(r"\\begin\s*\{(\w+)\}", tex) if theorems.get(m.group(1)) == word and theorem_count.get(m.group(1)) is not None]
        if said and len(said) == len(here):
            theorem_queue[word] = list(said)
            for m, n in zip(here, said):
                lab = re.match(r"\s*\\label\{([^}]*)\}", optional(tex[m.end():m.end() + 900])[1])
                if lab and lab.group(1) in labels:
                    labels[lab.group(1)]["number"] = n
    printed = [m.group(1) for l in _page_lines if (m := re.fullmatch(r"\((\d+(?:\.\d+)+)\)", l))]
    ours = [k for k, v in labels.items() if v.get("kind") == "equation" and v["number"].isdigit()]
    if printed and ours and max(int(labels[k]["number"]) for k in ours) <= len(printed) == len(set(printed)):
        for k in ours:
            labels[k]["number"] = printed[int(labels[k]["number"]) - 1]


labels_from_page()
def references_resolved(t):
    t = re.sub(r"\\(c|C)refrange\*?\{([^}]*)\}\{([^}]*)\}", crefrange_sub, t)
    t = re.sub(r"\\labelcref\*?\{([^}]*)\}", lambda m: _join_and(_cref_numbers([labels.get(k.strip(), {}).get("number", "??") for k in m.group(1).split(",")])), t)
    t = re.sub(r"\\(ref|eqref|pageref|autoref|cref|Cref)\*?\{([^}]*)\}", ref_sub, t)
    return t


tex = references_resolved(tex)

# ---------- bibliography from .bbl (or an inline thebibliography) ----------
def _expand_bbl_cmd(s, cmd, nargs=1, keep=1):
    """Expand brace-matched .bbl tagging macros (\\bibfield{k}{v} -> v, \\showISSN{v} -> '', etc.)."""
    pat = re.compile(r"\\" + cmd + r"(?![A-Za-z])")
    out, pos = [], 0
    while (m := pat.search(s, pos)):
        i, args = m.end(), []
        while len(args) < nargs:
            while i < len(s) and s[i] in " \t\n":
                i += 1
            if i < len(s) and s[i] == "{":
                a, i = find_group(s, i)
                args.append(a)
            else:
                break
        if len(args) < nargs:
            out.append(s[pos:m.end()])
            pos = m.end()
            continue
        out.append(s[pos:m.start()] + (args[keep - 1] if keep else ""))
        pos = i
    out.append(s[pos:])
    return "".join(out)


bbl = re.sub(r"\\ifmmode(?![A-Za-z])(?:(?!\\if[a-z]).)*?\\else(?![A-Za-z])\s*((?:(?!\\if[a-z]).)*?)\\fi(?![A-Za-z])(?:\{\})?", r"\1", _bbl_pre, flags=re.S)          # APS: \\ifmmode \\check{c}\\else \\v{c}\\fi
# Strip BibTeX %\n line-wrap continuations (including inside wrapped \url{...}),
# then strip TeX % comments outside \url/\nolinkurl/\href so percent-encoded URLs (%20) survive.
bbl = re.sub(r"(?m)^[ \t]*%.*\r?\n", "", bbl)            # whole lines first: INSPIRE's "%%CITATION = ...;%%" would swallow the entry below it
bbl = re.sub(r"(?<!\\)%\r?\n[ \t]*", "", bbl)
bbl = re.sub(
    r"(\\(?:url|nolinkurl|href)\s*\{[^{}]*\})|(?<!\\)%[^\n]*\n[ \t]*",
    lambda m: m.group(1) if m.group(1) is not None else "",
    bbl,
)
# econ.bst / harvard: \harvarditem[short]{long}{year}{key} starts an entry as \bibitem{key} does
bbl = re.sub(r"\\harvarditem\s*(?:\[[^\]]*\])?\s*\{(?:[^{}]|\{[^{}]*\})*\}\s*\{[^{}]*\}\s*\{([^{}]*)\}", r"\\bibitem{\1}", bbl)
bbl = re.sub(r"\\bysame\b\s*", "——— ", bbl)
bbl = re.sub(r"\\urlstyle\{[^}]*\}\s*", "", bbl)
bbl = re.sub(r"\\nolinkurl\{([^}]*)\}", r"\1", bbl)


def bib_entries(t):
    """(start, label or None, key, end of the head) of each \\bibitem[label]{key}, whatever braces the label holds."""
    out = []
    for m in re.finditer(r"\\bibitem(?![A-Za-z])\s*", t):
        i, label = m.end(), None
        if t[i:i + 1] == "[":
            depth = 0
            for j in range(i, len(t)):
                depth += {"{": 1, "}": -1}.get(t[j], 0) if t[j - 1] != "\\" else 0
                if t[j] == "]" and depth == 0:
                    break
            label, i = t[i + 1:j], j + 1
        k = re.compile(r"\s*\{([^{}\\#]+)\}").match(t, i)
        if k:
            out.append((m.start(), label, k.group(1), k.end()))
    return out


if not bib_entries(bbl):          # the paper lists its references itself; revtex writes a .bbl without entries then
    m = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", tex, re.S)
    bbl = m.group(0) if m else ""
# journal abbreviations (\apj, \mnras) are the paper's own zero-argument macros
BBL_STRUCTURE = {"newblock", "bibitem", "etalchar", "bibinfo", "bibfield", "bibnamefont", "bibfnamefont",
                 "citenamefont", "url", "doi", "showarticletitle", "shownote", "showURL", "showeprint"}
for _name in sorted((n for n in PAPER_MACROS if PAPER_MACROS[n][0] == 0 and n not in BBL_STRUCTURE), key=len, reverse=True):
    bbl = re.sub(r"\\" + _name + r"(?![A-Za-z])(\{\})?", macros[_name][1].replace("\\", "\\\\"), bbl)
# Springer's styles define the marks of a reference in the .bbl itself (\\bauthor{\\bsnm{Moor}, \\binits{A.}}), and what they do is print their argument
if (_own := {k: v for k, v in {**{k: v for k, v in PAPER_MACROS.items() if v[0]}, **collect_macros(bbl)}.items() if k not in BBL_STRUCTURE and re.search(r"\\" + k + r"(?![A-Za-z])", bbl)}):
    _entries = bbl[_first[0][0]:] if (_first := bib_entries(bbl)) else bbl       # not \\bibitemStop, which revtex defines before them
    _entries = re.sub(r"\\(?:begin|end)\{(?:barticle|bbook|bchapter|botherref|binproceedings|btechreport|bmisc|bunpublished|bphdthesis|bmastersthesis|bproceedings)\}|\\endbibitem", "", _entries)
    _entries = expand_arg_macros(_entries, {k: v for k, v in _own.items() if v[0]})
    for _name in sorted((k for k, v in _own.items() if not v[0]), key=len, reverse=True):
        _entries = re.sub(r"\\" + _name + r"(?![A-Za-z])(\{\})?", lambda m: _own[_name][1], _entries)
    bbl = _entries
# backref: the pages citing each entry, printed after it
backrefs = {}
_brf = _from_build(f"{stem}.brf")
if _brf and re.search(r"\\usepackage\[[^\]]*\b(?:hyperpageref|pagebackref)\b[^\]]*\]\{(?:backref|hyperref)\}", tex):
    for bm in re.finditer(r"\\backcite\s*\{([^}]*)\}\{\{([^{}]*)\}", _brf):
        for k in bm.group(1).split(","):
            lst = backrefs.setdefault(k.strip(), [])
            if bm.group(2) not in lst:
                lst.append(bm.group(2))
bib = []
_heads = bib_entries(bbl)
for _i, (_, _label, key, _from) in enumerate(_heads):
    body = re.split(r"\\end\{thebibliography\}", bbl[_from:_heads[_i + 1][0] if _i + 1 < len(_heads) else len(bbl)])[0]
    # ACM-Reference-Format.bst macros: \urldef\tempurl\url{...}\showURL{\tempurl}, \bibfield, \bibinfo, \show*
    if _u := re.search(r"\\urldef\s*\{?\\tempurl\}?\s*\\url\s*(?=\{)", body):          # \\urldef\\tempurl\\url{address} ... \\showURL{Retrieved ... from \\tempurl}
        _a, _k = _group(body, _u.end())
        body = body[:_u.start()] + re.sub(r"\\tempurl(?![A-Za-z])", lambda m: _a, body[_k:])
    body = re.sub(r"\\urldef\\tempurl\s*", "", body)
    body = re.sub(r"\\showURL\s*\{\s*\\tempurl\s*\}", "", body)
    body = re.sub(r"\\showeprint\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}",
                  lambda em: f"{em.group(1) or 'arXiv'}:{em.group(2)}", body)
    for _sup in ("showCODEN", "showISBNx", "showISBNxiii", "showISSN", "showLCCN"):
        body = _expand_bbl_cmd(body, _sup, nargs=1, keep=0)
    for _two in ("bibfield", "bibinfo"):
        body = _expand_bbl_cmd(body, _two, nargs=2, keep=2)
    for _one in ("showarticletitle", "shownote", "showURL"):
        body = _expand_bbl_cmd(body, _one, nargs=1, keep=1)
    # natbib prints the a/b year suffix only in author-year mode
    body = re.sub(r"\\natexlab\{([^}]*)\}", "" if cites.get(key, {}).get("style") == "numeric" else r"\1", body)
    body = re.sub(r"\\doi\{([^}]*)\}", r"doi: \1", body)
    body = re.sub(r"\\BIB(?:entry\w+|decl)(?![A-Za-z])", "", re.sub(r"\\BIBforeignlanguage\s*\{[^{}]*\}", "", body))          # IEEE's spacing and language switches
    # revtex: marks around an entry, and links given by their address and their text
    body = re.sub(r"\\BibitemShut\s*\{NoStop\}", ".", re.sub(r"\\BibitemOpen(?![A-Za-z])|\\BibitemShut\s*\{Stop\}|\\bibitem(?:No)?Stop(?![A-Za-z])|\\EOS(?![A-Za-z])", "", body))
    body = re.sub(r"\\(?:Eprint|eprint|href@noop|Doi)\s*(\{[^{}]*\})\s*(?=\{)", r"\\href\1", body)
    body = re.sub(r"\\burlalt\s*\{([^}]*)\}\s*\{[^}]*\}", r"\1", body)
    body = re.sub(r"\\(?:newline|linebreak)(?![A-Za-z])\s*", " ", body)
    body = re.sub(r"\\urlprefix\b\s*", "URL ", body)
    body = re.sub(r"\\etalchar\s*\{([^{}]*)\}", r"\1", body)
    body = re.sub(r"\\url\{([^}]*)\}", lambda u: u.group(1).replace("~", "\\textasciitilde{}"), body)
    hrefs = re.findall(r"\\href\s*\{([^}]*)\}", body)
    body = re.sub(r"\\href\s*\{[^}]*\}\s*", "", body)          # \href{url}{text} prints only the text
    printed = [cell_to_text(b, bold_markdown=False).strip() for b in body.split("\\newblock")]
    printed = [b for b in printed if b] or [""]
    if backrefs.get(key):
        printed[-1] += " " + ", ".join(backrefs[key])
    blocks = [b.replace("URL ", "").strip() for b in printed]
    c = dict(cites.get(key, {})) or ({"n": len(bib) + 1, "style": "numeric"} if _label is None else {})
    if c.get("style") == "numeric" and _label is None:
        c["n"] = len(bib) + 1      # thebibliography counts its items; a key used twice still prints two numbers
    urls = list(dict.fromkeys(re.findall(r"https?://\S+", " ".join(blocks)) + hrefs))
    label = str(c.get("n")) if c.get("style") == "numeric" else f"{c.get('label')}, {c.get('year')}"
    bib.append({"key": key, "label": label, "number": c.get("n"),
                "authors": blocks[0].rstrip("."), "title": blocks[1].rstrip(".") if len(blocks) > 1 else "",
                "venue": " ".join(blocks[2:]), "urls": [u.rstrip(".,") for u in urls],
                "printed": printed})


def as_the_page_prints(entries):
    """biblatex writes the reference list from data: the style decides about initials, "et al." and the order. With numbers before the entries, each entry is
    taken from the PDF when the page has its title there; the others stay as they are composed from the data."""
    if not entries or not all(e["label"].isdigit() for e in entries):
        return entries
    starts = [k for k, l in enumerate(_page_lines) if re.fullmatch(r"(?i)(?:\d+\.?\s+)?(?:references|bibliography|literature cited|works cited)", l)]
    if not starts:
        return entries
    lines, at, found = _page_lines[starts[-1] + 1:], [], 0
    for k, l in enumerate(lines):
        if re.match(rf"(?:\[{found + 1}\]|{found + 1}\.)(?:\s|$)", l):
            at.append(k)
            found += 1
    words = {w.lower() for e in entries for t in e["printed"] for w in re.findall(r"[^\W\d_]+", t)}
    for n, e in enumerate(entries[:found]):
        end = at[n + 1] if n + 1 < found else min(len(lines), at[n] + 12)
        text = re.sub(r"^(?:\[\d+\]|\d+\.)\s*", "", "\n".join(l for l in lines[at[n]:end] if not re.fullmatch(r"\d{1,3}", l)))
        text = re.sub(r"(\w+)-\n([a-z]+)", lambda m: m.group(1) + m.group(2) if (m.group(1) + m.group(2)).lower() in words or f"{m.group(1)}{m.group(2)}".isalpha() and m.group(1).lower() not in words else f"{m.group(1)}-{m.group(2)}", text)
        text = unicodedata.normalize("NFC", re.sub(r"([\u2013/])\n", r"\1", text)).replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\ufb00", "ff").replace("\ufb03", "ffi").replace("\ufb04", "ffl")
        text = " ".join(text.split())
        said = re.search(r"\W+".join(re.escape(w) for w in re.findall(r"\w+", e["title"])), text, re.I) if e["title"] else None
        family = re.split(r"[\s,]+", e["authors"].split(",")[0].strip())[-1]
        year = re.search(r"\d{4}", e["venue"])
        if not said and not (family and year and family in text and year.group(0) in text and n + 1 < found):          # some styles leave the title of a chapter out
            continue
        if not said:
            e["printed"] = [text]
            continue
        if n + 1 == found:            # nothing marks the end of the last one: it ends with what its data ends with
            last = max((m.end() for t in re.findall(r"\w+", e["venue"]) for m in re.finditer(rf"\b{re.escape(t)}\b[).]*", text)), default=0)
            if last <= said.end():
                continue
            text = text[:last]
        stop = said.end() + len(re.match(r"[.,?!”\"]*", text[said.end():]).group(0))
        e["printed"] = [x for x in (text[:said.start()].strip(), text[said.start():stop], text[stop:].strip()) if x] if said.start() else [text]
    return entries


if not bib and _biblatex_entries:
    bib = as_the_page_prints(_biblatex_entries)

# what the page calls the list, with its number: "5. References", "Bibliography"
_called = [m for l in _page_lines if (m := re.fullmatch(r"(?i)(?:(\d+|[IVX]+)\.?\s+)?(references(?: and notes)?|bibliography|literature cited|works cited|r\u00e9f\u00e9rences|literatur)", l))]
references_heading = " ".join(x for x in (_called[-1].group(1), _called[-1].group(2).capitalize()) if x) if _called else "References"

# ---------- document body ----------
def conditions(d):
    """\\ifthenelse{\\isempty{x}}{a}{b}, \\ifthenelse{\\equal{x}{y}}{a}{b}, \\ifstrempty and \\IfNoValueTF of the paper's own macros, once their arguments are in place."""
    pos = 0
    while (m := re.compile(r"\\(ifthenelse|ifstrempty|ifblank|IfNoValueTF|IfValueTF)\s*(?=\{)").search(d, pos)):
        args, i = [], m.end()
        while len(args) < 3 and i < len(d) and d[i] == "{":
            try:
                a, i = find_group(d, i)
            except ValueError:
                break
            args.append(a)
            i = next((k for k in range(i, len(d)) if d[k] not in " \t\n%"), len(d)) if len(args) < 3 else i
        if len(args) < 3:
            pos = m.end()
            continue
        c = args[0].strip()
        if m.group(1) != "ifthenelse":
            true = not c or c == "-NoValue-"
            true = not true if m.group(1) == "IfValueTF" else true
        elif (e := re.fullmatch(r"(\\not\s*)?\\(?:isempty|equal)\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\})?", c)):
            true = (e.group(2).strip() == (e.group(3) or "").strip()) != bool(e.group(1))
        else:
            pos = m.end()
            continue
        d = d[:m.start()] + (args[1] if true else args[2]) + d[i:]
        pos = m.start()
    return d


FNSYMBOL = ["∗", "†", "‡", "§", "¶", "‖", "∗∗", "††", "‡‡"]   # LaTeX \fnsymbol, used for title-block notes
SUPERSCRIPT = str.maketrans("0123456789,", "⁰¹²³⁴⁵⁶⁷⁸⁹,")


def _title_tex(raw):
    """Title-block markup the table/cell converter does not know: links, superscript marks, font switches."""
    raw = re.sub(r"\\href\s*\{[^{}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", raw)
    raw = re.sub(r"\\(?:nolinkurl|url|textnormal|textrm|textmd|textup)\s*\{([^{}]*)\}", r"\1", raw)
    # acmart \affiliation sub-fields (\institution, \department, \city, \state, \country, \postcode, \streetaddress)
    for _af in ("institution", "department", "streetaddress", "city", "state", "postcode", "country"):
        raw = re.sub(r"\\" + _af + r"\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r" \1, ", raw)
    raw = re.sub(r",\s*,", ",", raw)
    raw = re.sub(r"\\corresponding\b", "∗", raw)
    raw = re.sub(r"\\(?:bfseries|mdseries|normalfont|rmfamily|itshape|upshape|tiny|scriptsize|footnotesize|small|"
                 r"normalsize|large|Large|LARGE|huge|Huge|rm|bf|it|sf)(?![A-Za-z])\s*", "", raw)
    raw = re.sub(r"\\textsuperscript\s*\{([^{}]*)\}",
                 lambda m: m.group(1).translate(SUPERSCRIPT) if re.fullmatch(r"[\d,]+", m.group(1)) else m.group(1), raw)
    raw = re.sub(r"\\footnotemark\s*\[(\d+)\]", lambda m: FNSYMBOL[(int(m.group(1)) - 1) % len(FNSYMBOL)], raw)
    raw = re.sub(r"\\inst\s*\{([^{}]*)\}", lambda m: m.group(1).translate(SUPERSCRIPT), raw)     # A&A affiliation marks
    raw = re.sub(r"\\(?:begin|end)\{(?:center|flushleft|flushright)\}|\\vskip\s*-?[\d.]+\s*\w+", " ", raw)
    raw = re.sub(r"\\(?:quad|qquad)(?![A-Za-z])|(?<!\\)\\ ", " ", raw)     # not the "\\ " of a line break
    # kerns between marks print no space ("Lake\footnotemark[1] \hspace{2mm}\thanks{..}" is "Lake∗†")
    raw = re.sub(r"(?<=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])(?:\s*(?:\\[,;:!]|\\hspace\*?\{[^{}]*\}))*\s*(?=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])", "", raw)
    raw = re.sub(r"(?<=[∗†‡§¶‖⁰¹²³⁴⁵⁶⁷⁸⁹])(?:\s*\\[,;:!])+\s*", "", raw)
    # a source line break is a space in TeX; only \\ and \And break author lines
    return re.sub(r"[ \t]*\n(?![ \t]*\n)[ \t]*", " ", raw)


def _depth(s, pos):
    """Brace depth at pos (escaped braces ignored)."""
    d = 0
    for m in re.finditer(r"(?<!\\)[{}]", s[:pos]):
        d += 1 if m.group(0) == "{" else -1
    return d


def title_block(t):
    """Title, author lines and \\thanks notes as printed on page 1 (from the LaTeX, not the PDF)."""
    out, thanks = {}, []
    has_corresponding = False
    for cmd in ("title", "author", "date"):
        m = re.search(r"\\" + cmd + r"\s*(?:\[[^\]]*\])?\s*\{", t)
        if not m:
            continue
        raw = find_group(t, m.end() - 1)[0]
        raw = re.sub(r"\\footnote(?=\s*(?:\[[^\]]*\])?\s*\{)", r"\\thanks", raw)          # a note on an author prints the same way
        if cmd == "date" and re.fullmatch(r"\s*\\today\s*|\s*", raw):
            continue
        if cmd == "author" and re.search(r"\\(?:affiliation|affil)\s*(?:\[[^\]]*\])?\s*\{", t):
            # revtex/acmart (\affiliation) and authblk (\affil): collect all author/affiliation/email lines as one block
            end_tb = min([k for k in (t.find("\\maketitle"), t.find("\\begin{abstract}")) if k > 0] or [len(t)])
            # include \author/\affil in preamble even when \begin{abstract} precedes \begin{document}
            end_tb = max(end_tb, t.find("\\maketitle") if t.find("\\maketitle") > 0 else 0) or len(t)
            raw = "\\\\".join(find_group(t, am.end() - 1)[0] for am in re.finditer(
                r"\\(?:author|affiliation|altaffiliation|affil|email)\s*(?:\[[^\]]*\])?\s*\{", t[:end_tb]))
        if cmd == "author" and re.search(r"\\corresponding\b", raw):
            has_corresponding = True
        while (tm := re.search(r"\\thanks\s*\{", raw)):
            note, end = find_group(raw, tm.end() - 1)
            mark = FNSYMBOL[len(thanks) % len(FNSYMBOL)]
            thanks.append(f"{mark} {cell_to_text(_title_tex(note), bold_markdown=False)}")
            raw = raw[:tm.start()] + mark + raw[end:]
        raw = _title_tex(raw)
        raw = re.sub(r"\\(?:And|AND|and)\b", r"\n\n", raw)
        # a break inside a group (\textbf{A \\ B}) cannot split the group into two lines: it is a space there
        raw = re.sub(r"\\\\(?:\[[^\]]*\])?|\\newline\b",
                     lambda m: "\n" if _depth(raw, m.start()) == 0 else " ", raw)
        lines = [cell_to_text(l, bold_markdown=False).strip(" ,") for l in raw.split("\n")]
        out[cmd] = [l for l in lines if l] if cmd == "author" else " ".join(l for l in lines if l)
    for cmd in ("institute", "affiliations", "keywords", "correspondingauthor"):     # A&A / AAAI / class front matter
        m = re.search(r"\\" + cmd + r"\s*\{", t)
        if m:
            raw_v = re.sub(r"\\and\b", ";", find_group(t, m.end() - 1)[0])
            raw_v = re.sub(r"\\\\(?:\[[^\]]*\])?", "; ", raw_v)
            if cmd == "institute" and (_said := re.search(r"(?mi)^\W*(e-?mail:)", printed_text())):       # Springer's \\email prints its label
                raw_v = re.sub(r"\\email\s*(?=\{)", _said.group(1) + " ", raw_v)
            val = cell_to_text(_title_tex(raw_v), bold_markdown=False).strip(" ;,")
            key_out = "institute" if cmd == "affiliations" else cmd
            if val and not out.get(key_out):
                out[key_out] = val
    if (day := re.search(r"\((Dated: [^()\n]{5,30})\)", printed_text())):         # REVTeX prints its own words, and for \\today the day on which the PDF was made
        out["date"] = day.group(1)
    if (m := re.search(r"\\pacs\s*\{", t)) and (lab := re.search(r"PACS(?: numbers?| codes?)?:?", printed_text())):          # printed only with an option of the class
        out["pacs"] = f"{lab.group(0)} " + cell_to_text(find_group(t, m.end() - 1)[0], bold_markdown=False).strip(" ;,")
    # unnumbered title-page footnote right after \maketitle (remove_definitions strips \let\thefootnote\relax)
    if (mk := re.search(r"\\maketitle\b", t)):
        after_mk = t[mk.end():mk.end() + 400]
        after_mk = re.split(r"\\(?:section|chapter|begin\{abstract\})", after_mk, maxsplit=1)[0]
        if (fnm := re.search(r"(?:\\let\s*\\thefootnote\s*\\relax\s*)?\\footnotetext\s*(?:\[[^\]]*\])?\s*\{", after_mk)):
            fn_raw, _ = find_group(after_mk, fnm.end() - 1)
            fn_txt = cell_to_text(_title_tex(fn_raw), bold_markdown=False).strip()
            if fn_txt:
                thanks.append(fn_txt)
    if has_corresponding:
        thanks.append("∗ Corresponding author.")
    out["thanks"] = thanks
    if out.get("date") and _letters(out["date"]) not in printed_letters():          # a class can leave it out
        out.pop("date")
    if out.get("keywords") and (lab := re.search(r"(?im)^\W*(key\s?words(?:\s+and\s+phrases)?|index\s+terms)\b", printed_text())):
        out["keywords_label"] = " ".join(lab.group(1).split())
    return out

doc = tex.split("\\begin{document}", 1)[1].split("\\end{document}", 1)[0]
doc = conditions(expand_arg_macros(doc))
# references and citations in the paper's own commands: \\newcommand{\\figref}[1]{Figure \\ref{#1}}
doc = references_resolved(_CITE.sub(cite_sub, doc))


def own_counters(t):
    """The counters that a paper makes itself (\\newcounter{cases}, \\refstepcounter{cases}, \\thecases), counted from its first page to its last."""
    names = {m.group(1): m.group(2) for m in re.finditer(r"\\newcounter\s*\{(\w+)\}\s*(?:\[(\w+)\])?", _tex_as_read)}
    names = {n: within for n, within in names.items() if re.search(r"\\(?:ref)?stepcounter\s*\{" + n + r"\}|\\addtocounter\s*\{" + n + r"\}", t)}
    if not names:
        return t
    value = dict.fromkeys(names, 0)
    show = {"arabic": str, "roman": roman, "Roman": lambda k: roman(k).upper(), "alph": lambda k: chr(96 + k) if 0 < k < 27 else "", "Alph": lambda k: chr(64 + k) if 0 < k < 27 else ""}
    any_ = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))

    def one(m):
        if m.group(1):
            for n, within in names.items():
                value[n] = 0 if within == m.group(1) else value[n]
            return m.group(0)
        if m.group(2):
            n = m.group(3)
            value[n] = {"setcounter": lambda: int(m.group(4) or 0), "addtocounter": lambda: value[n] + int(m.group(4) or 0)}.get(m.group(2), lambda: value[n] + 1)()
            for x, within in names.items():
                value[x] = 0 if within == n and "step" in m.group(2) else value[x]
            return ""
        return str(value[m.group(5)]) if m.group(5) else show[m.group(6)](value[m.group(7)])
    return re.sub(r"\\(section|subsection|chapter)\*?(?=\s*\{)|\\(setcounter|addtocounter|refstepcounter|stepcounter)\s*\{(" + any_ + r")\}(?:\s*\{(-?\d+)\})?"
                  r"|\\the(" + any_ + r")(?![A-Za-z])|\\(arabic|roman|Roman|alph|Alph)\s*\{(" + any_ + r")\}", one, t)


doc = re.sub(r"\\begin\{filecontents(\*?)\}.*?\\end\{filecontents\1\}", "", doc, flags=re.S)       # files the paper writes for its plots
# scaling boxes print their content (in headings too, where pandoc would drop it)
doc = re.sub(r"\\scalebox\s*\{[^{}]*\}(?:\[[^\]]*\])?|\\resizebox\*?\s*\{[^{}]*\}\s*\{[^{}]*\}", r"\\mbox", doc)
doc = re.sub(r"\\addstackgap(?:\[[^\]]*\])?", "", doc)
def _amsthm(code):
    """amsthm's command forms: \\renewcommand{\\proofname}{X}\\proof ... \\endproof -> a proof environment titled X."""
    code = re.sub(r"\\renewcommand\{?\\proofname\}?\{([^}]*)\}\s*\\proof\b", r"\\begin{proof}[\1]", code)
    return re.sub(r"\\endproof\b", r"\\end{proof}", re.sub(r"\\proof\b", r"\\begin{proof}", code))


for _env, (_b, _e) in user_envs.items():
    _b, _e = remove_definitions(_amsthm(_b)), remove_definitions(_amsthm(_e))          # a command that the environment defines is known already
    if _env not in ("figure", "table", "abstract", "proof"):
        doc = doc.replace("\\begin{" + _env + "}", _b + " ").replace("\\end{" + _env + "}", " " + _e)
doc = own_counters(doc)          # an environment can set its counter to 0 when it starts
preamble = expand_arg_macros(tex.split("\\begin{document}", 1)[0])


def _expand_tcolorboxes(code, pre):
    """Expand custom \\newtcolorbox environments that define a title={...} so pandoc preserves printed box titles."""
    defs = {}
    pos = 0
    pat = re.compile(r"\\newtcolorbox(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}\s*(?:\[(\d+)\])?\s*(?:\[([^\]]*)\])?\s*\{")
    while (m := pat.search(pre, pos)):
        name = m.group(1).strip()
        nargs = int(m.group(2)) if m.group(2) else 0
        has_opt = m.group(3) is not None
        opts_body, end = find_group(pre, m.end() - 1)
        pos = end
        tm = re.search(r"title\s*=\s*\{", opts_body)
        if tm:
            title_tpl, _ = find_group(opts_body, tm.end() - 1)
            defs[name] = (nargs, has_opt, title_tpl)
    if not defs:
        return code
    counters = Counter()
    for name, (nargs, has_opt, title_tpl) in defs.items():
        bpat = re.compile(r"\\begin\{" + re.escape(name) + r"\}")
        out, p = [], 0
        while (m := bpat.search(code, p)):
            out.append(code[p:m.start()])
            cur = m.end()
            while cur < len(code) and code[cur] in " \t\n":
                cur += 1
            opt_val = ""
            if has_opt and cur < len(code) and code[cur] == "[":
                # bracket-balanced optional argument (may contain nested braces like label={box:foo})
                depth, bdepth, j = 0, 0, cur + 1
                while j < len(code):
                    if code[j] == "\\":
                        j += 2
                        continue
                    if code[j] == "{":
                        bdepth += 1
                    elif code[j] == "}":
                        bdepth = max(0, bdepth - 1)
                    elif bdepth == 0:
                        if code[j] == "[":
                            depth += 1
                        elif code[j] == "]":
                            if depth == 0:
                                break
                            depth -= 1
                    j += 1
                opt_val = code[cur + 1:j]
                cur = j + 1
            req_n = max(0, nargs - (1 if has_opt else 0))
            args = [opt_val] if has_opt else []
            for _ in range(req_n):
                while cur < len(code) and code[cur] in " \t\n":
                    cur += 1
                if cur < len(code) and code[cur] == "{":
                    g, cur = find_group(code, cur)
                    args.append(g)
                else:
                    args.append("")
            depth_e, ep = 1, re.compile(r"\\(begin|end)\{" + re.escape(name) + r"\}")
            end_i = None
            for em in ep.finditer(code, cur):
                depth_e += 1 if em.group(1) == "begin" else -1
                if depth_e == 0:
                    end_i = em.start()
                    break
            if end_i is None:
                out.append(code[m.start():])
                p = len(code)
                break
            inner = code[cur:end_i]
            # resolve \thetcbcounter from label={...} in optional arg (or \label{...} inside), else sequential counter
            lm = re.search(r"label\s*=\s*(?:\{([^}]*)\}|([^,\]]+))", opt_val)
            lkey = (lm.group(1) or lm.group(2)).strip() if lm else None
            if not lkey and (lm2 := re.search(r"\\label\{([^}]*)\}", inner)):
                lkey = lm2.group(1).strip()
            counters[name] += 1
            num = labels[lkey]["number"] if (lkey and lkey in labels and not labels[lkey].get("duplicate")) else str(counters[name])
            title = re.sub(r"\\thetcbcounter\b", num, title_tpl)
            for idx, aval in enumerate(args, 1):
                title = title.replace(f"#{idx}", aval)
            out.append(f"\n\n\\noindent\\textbf{{{title.strip()}}}\n\n{inner.strip()}\n\n")
            p = end_i + len(f"\\end{{{name}}}")
        out.append(code[p:])
        code = "".join(out)
    return code


doc = _expand_tcolorboxes(doc, preamble)
front = title_block(preamble + doc)
doc = re.sub(r"\\fontsize\{[^}]*\}\{[^}]*\}\s*(\\selectfont\b)?\s*|\\selectfont\b\s*", "", doc)
doc = PAGE_SETTING.sub("", doc)
abstract = ""
typed_opening = False
m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", doc, re.S)
if m:
    abstract = cell_to_text(m.group(1).strip())
    # In a hand-set title page the authors and their notes are still in the body. Keep their
    # boundary with the abstract through Pandoc, including when no section follows it.
    typed_opening = (not front.get("title") and not front.get("author") and "\\maketitle" not in doc
                     and "ZZABSTRACTZZ" not in doc and bool(re.search(r"\\(?:begin\{center\}|centerline\b)", doc[:m.start()])))
    doc = doc[:m.start()] + ("\n\nZZABSTRACTZZ\n\n" if typed_opening else "") + doc[m.end():]
elif (m := re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", preamble, re.S)):
    # Classes such as googledeepmind, revtex, elsarticle, and acmart place abstract in the preamble before \begin{document}
    abstract = cell_to_text(m.group(1).strip())
elif (m := re.search(r"\\abstract\s*\{", doc)):
    # A&A: \abstract{context}{aims}{methods}{results}{conclusions}, printed with run-in labels
    parts, end = [], m.end() - 1
    while end < len(doc) and doc[end] == "{":
        g, end = find_group(doc, end)
        parts.append(cell_to_text(g.strip()))
        while end < len(doc) and doc[end] in " \t\n":
            end += 1
    names = ["Context", "Aims", "Methods", "Results", "Conclusions"] if len(parts) == 5 else [None] * len(parts)
    abstract = "\n\n".join((f"*{n}.* {p}" if n else p) for n, p in zip(names, parts) if p)
    doc = doc[:m.start()] + doc[end:]
# what stands between the title and the text is published in the title block, or as the notes that the PDF prints for it
for _cmd in ("address", "curraddr", "email", "urladdr", "subjclass", "dedicatory", "author", "title", "affiliation", "altaffiliation", "affil", "ead", "cortext", "fntext", "orcid",
             "titlerunning", "authorrunning", "shorttitle", "shortauthors", "pacs", "preprint", "received", "accepted", "revised", "published", "homepage", "collaboration", "noaffiliation"):
    while (_m := re.search(r"\\" + _cmd + r"\*?\s*(?:\[[^\]]*\]\s*)*\{", doc)):
        _inner, _e = _group(doc, _m.end() - 1)
        doc = doc[:_m.start()] + doc[_e:]
for _cmd in ("institute", "affiliations", "keywords", "date"):     # printed from the title block (front)
    if (_m := re.search(r"\\" + _cmd + r"\s*\{", doc)):
        doc = doc[:_m.start()] + doc[find_group(doc, _m.end() - 1)[1]:]


def _plain_letters(t):
    """The words of a text, without accents and case: what two versions of one line have in common."""
    t = unicodedata.normalize("NFKD", re.sub(r"[\u00b4\u00a8\u02c6\u02dc\u00af\u02d8\u02c7\u00b8\u02da\u02d9`]", "", t.replace("ı", "i")))
    return re.findall(r"[a-z]{2,}", "".join(c for c in t if not unicodedata.combining(c)).lower())


def front_lines(pdf, openings, known):
    """The lines the PDF prints before the abstract or, without one, before the text: the title and the author block. `openings` are the first words
    of the abstract and of the text; `known` words decide whether a word broken at a line end is one word. None when neither opening is found."""
    from pdftext import compose_accents, footnote_marks, text_dict
    import pymupdf
    pages = pymupdf.open(pdf)
    known = known | {w for o in openings for w in _plain_letters(o)}
    marks, lines = footnote_marks(pages), []
    for pno in range(min(3, len(pages))):
        for bi, b in enumerate(text_dict(pages[pno])["blocks"]):
            for li, l in enumerate(b.get("lines", [])):
                if abs(l.get("dir", (1, 0))[1]) > 0.1:          # arXiv's stamp in the margin
                    continue
                text = "".join(s["text"].strip().translate(SUPERSCRIPT) if (bi, li, k) in marks.get(pno, ()) else s["text"] for k, s in enumerate(l["spans"]))
                text = compose_accents(" ".join(text.split()))
                if lines and lines[-1].endswith("-") and (m := re.match(r"[a-z]+", text)) and (a := re.search(r"([A-Za-z]+)-$", lines[-1])) \
                        and (a.group(1) + m.group()).lower() in known:
                    lines[-1], text = lines[-1][:-1] + m.group(), text[m.end():].strip(" ,")
                if text:
                    lines.append(text)
    stream = [(w, n) for n, t in enumerate(lines) for w in _plain_letters(t)]
    words = [w for w, _ in stream]
    for opening in openings:
        want = _plain_letters(opening)[:6]
        at = next((k for k in range(len(words) - len(want) + 1) if words[k:k + len(want)] == want), None) if len(want) >= 4 else None
        if at is not None:
            before = lines[:stream[at][1]]
            # a list of contents stands between the title and the text and belongs to neither
            contents = next((n for n, t in enumerate(before) if n and re.fullmatch(r"(?i)\W*(?:table of )?contents\W*|\W*inhalt(?:sverzeichnis)?\W*|\W*table des matières\W*", t)), len(before))
            return [t for t in before[:contents] if not re.fullmatch(r"(?i)\W*(?:abstract|summary)\W*|\s*\d{1,3}\s*", t)]
    return None


def front_as_printed(front, openings, pdf):
    """The title block, from the PDF when the LaTeX one is not what the PDF prints. Every class has its own commands for authors and addresses, and a
    command without a rule here loses an address or leaves its name in the text. The PDF's own lines hold exactly what is printed."""
    texts = lambda f: [f.get("title") or "", *(f.get("author") or []), *(f.get(k) or "" for k in ("institute", "date", "pacs", "keywords", "keywords_label", "correspondingauthor")), *(f.get("thanks") or [])]
    ours = Counter(w for t in texts(front) for w in _plain_letters(t))
    lines = front_lines(pdf, openings, set(ours)) if pathlib.Path(pdf).is_file() else None
    if not lines or len(lines) > 400:
        return front
    printed = Counter(w for t in lines for w in _plain_letters(t))
    author = Counter(w for t in [front.get("title") or "", *(front.get("author") or [])] for w in _plain_letters(t))
    if not printed - ours and not set(author) - set(printed):
        return front
    out = {k: v for k, v in front.items() if k not in ("author", "institute", "date", "pacs", "keywords", "correspondingauthor", "thanks")}
    title = set(_plain_letters(front.get("title") or ""))
    if not title or title - set(printed):                 # the LaTeX title itself has something the page does not print
        meta = json.loads((P / "raw/metadata.json").read_text()) if (P / "raw/metadata.json").exists() else {}
        title = set(_plain_letters(meta.get("title") or ""))
        out["title"] = ""
    of_title = [n for n, t in enumerate(lines) if (w := _plain_letters(t)) and set(w) <= title]
    of_title = [n for k, n in enumerate(of_title) if n - k == of_title[0]]        # one run of lines
    if not out.get("title") and of_title:
        out["title"] = " ".join(lines[n] for n in of_title)
    elif not out.get("title"):
        out["title"] = meta.get("title") or ""
    out["author"] = [t for n, t in enumerate(lines) if n not in of_title]
    # the last lines before the abstract can be the keywords, which are no author's
    at = next((n for n, t in enumerate(out["author"]) if n and re.match(r"(?i)(?:key\s?words(?:\s+and\s+phrases)?|index\s+terms)\s*[.:\u2013\u2014-]\s*\S", t)), None)
    if at is not None and not any(re.match(r"(?i)\W*(?:PACS|MSC|JEL|received|dated|submitted|\d{4} mathematics)", t) for t in out["author"][at + 1:]):
        said = re.match(r"(?i)(key\s?words(?:\s+and\s+phrases)?|index\s+terms)\s*[.:\u2013\u2014-]\s*(.*)", " ".join(out["author"][at:]))
        out["keywords_label"], out["keywords"], out["author"] = said.group(1), said.group(2), out["author"][:at]
    # what the block above does not hold is printed elsewhere, as a note at the foot of the page: it stays
    out["thanks"] = [t for t in front.get("thanks") or [] if Counter(_plain_letters(t)) - printed]
    for k in ("institute", "date", "pacs", "keywords", "correspondingauthor"):
        if front.get(k) and not out.get(k) and Counter(_plain_letters(front[k])) - printed:
            out[k] = front[k]
    return {**out, "source": "pdf", "source_text": "\n".join(lines + out["thanks"] + [out[k] for k in ("institute", "date", "pacs", "keywords", "correspondingauthor") if out.get(k)])}


_opening = lambda t: " ".join(re.sub(r"\\[A-Za-z@]+\*?(?:\[[^\]]*\])?|[{}$~]", " ", t).split()[:40])
_first = re.search(r"\\(?:section|chapter)\*?\s*(?:\[[^\]]*\])?\{", doc)
front = front_as_printed(front, [abstract, _opening(" ".join([(_h := find_group(doc, _first.end() - 1))[0], doc[_h[1]:]])[:2000]) if _first else _opening(re.sub(r"^.*?\\maketitle", "", doc, flags=re.S)[:2000])],
                         P / "raw/paper.pdf")
DISPLAY_ENVS = ["equation*", "equation", "align*", "align", "multline*", "multline", "gather*", "gather",
                "eqnarray*", "eqnarray", "flalign*", "flalign"]
_MATH_OR_TEXT = re.compile(
    r"\\begin\{(" + "|".join(re.escape(e) for e in DISPLAY_ENVS + ["math", "displaymath", "alignat*", "alignat"]) + r")\}.*?\\end\{\1\}"
    r"|\\\\|\\\$|\$\$.*?\$\$|\$(?:\\.|[^$\\])+\$|\\\(.*?\\\)|\\\[.*?\\\]|(?P<text>\\text\s*\{)", re.S)


def _unwrap_prose_text(s):
    """Pandoc drops \\text{...} when authors write it outside math mode (prose); unwrap it there. Math keeps it:
    x_\\text{max} without its group is x_m followed by ax."""
    pos = 0
    while (m := _MATH_OR_TEXT.search(s, pos)):
        pos = m.end()
        if m.group("text"):
            try:
                inner, end = find_group(s, m.end() - 1)
            except ValueError:
                continue
            s = s[:m.start()] + inner + s[end:]
            pos = m.start()
    return s


doc = _unwrap_prose_text(doc)
TOCDEPTH = int((re.findall(r"\\setcounter\{tocdepth\}\{(-?\d)\}", tex) or ["3"])[-1])
TOC_LEVEL = {"part": 0, "chapter": 0, "section": 1, "subsection": 2, "subsubsection": 3, "paragraph": 4,
             "subparagraph": 5, "figure": 1, "table": 1}


def contents_list(ext, title):
    """\\tableofcontents and its kin as printed: the entries LaTeX wrote to the .toc/.lof/.lot file."""
    src, rows = _from_build(f"{stem}.{ext}"), []
    for cm in re.finditer(r"\\contentsline\s*\{(\w+)\}\{", src):
        if TOC_LEVEL.get(cm.group(1), 9) > (TOCDEPTH if ext == "toc" else 1):
            continue
        entry, end = find_group(src, cm.end() - 1)
        page = re.match(r"\{([^{}]*)\}", src[end:])
        entry = re.sub(r"\\numberline\s*\{([^{}]*)\}", r"\1 ", entry).replace("\\ignorespaces", "")
        rows.append(f"{entry.strip()} {page.group(1) if page else ''}".strip())
    return "\n\n\\textbf{" + title + "}\n\n" + "\n\n".join(rows) + "\n\n" if rows else ""


doc = re.sub(r"\\tableofcontents(?:\{\})?", lambda m: contents_list("toc", "Contents"), doc)
doc = re.sub(r"\\listoffigures(?:\{\})?", lambda m: contents_list("lof", "List of Figures"), doc)
doc = re.sub(r"\\listoftables(?:\{\})?", lambda m: contents_list("lot", "List of Tables"), doc)
doc = re.sub(r"\\appendixpage\b", "\n\n\\\\section*{Appendices}\n\n", doc)
doc = re.sub(r"\\addappheadtotoc\b", "", doc)
doc = re.sub(r"\\maketitle|\\bibliographystyle\{[^}]*\}|\\setlength\{[^}]*\}\{[^}]*\}", "", doc)
doc = re.sub(r"\\bibliography\{[^}]*\}|\\printbibliography(?:\[[^\]]*\])?", "\n\nZZREFERENCESZZ\n\n", doc)
doc = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "\n\nZZREFERENCESZZ\n\n", doc, flags=re.S)
while doc.count("ZZREFERENCESZZ") > 1:          # \\bibliography left in above a list that the paper writes itself: it is printed once
    doc = doc.replace("ZZREFERENCESZZ", "", 1)

def first_page_notes(body):
    """Lines that the class makes from commands in its own way and prints on page 1, between the abstract and the text or at the foot of the page: PACS numbers,
    a subject classification, e-mail addresses, a current address. Taken from the PDF when neither the title block nor the LaTeX of the text has them."""
    if not (P / "raw/paper.pdf").is_file():
        return []
    from pdftext import MATHFONT, compose_accents, footnote_marks, text_dict
    import pymupdf
    pdf = pymupdf.open(P / "raw/paper.pdf")
    page, marks = pdf[0], footnote_marks(pdf).get(0, ())
    plain = re.sub(r"\\[A-Za-z@]+\*?|[{}$~]", " ", body)
    known = _letters(plain) + _letters(cell_to_text(abstract, False)) + _letters(" ".join(x for v in front.values() for x in ([v] if isinstance(v, str) else v)))
    known += _letters(" ".join(" ".join(b["printed"]) for b in bib)) + _letters(" ".join(f["caption"] for f in manifest["figures"] + manifest["tables"]))
    sizes = Counter()
    lines = []
    for bi, b in enumerate(text_dict(page)["blocks"]):
        for li, l in enumerate(b.get("lines", [])):
            if abs(l.get("dir", (1, 0))[1]) > 0.1 or not l["spans"]:
                continue
            t = compose_accents(" ".join("".join(s["text"].translate(SUPERSCRIPT) if (bi, li, k) in marks else s["text"] for k, s in enumerate(l["spans"])).split()))
            sizes.update({round(max(s["size"] for s in l["spans"]), 1): len(t)})
            lines.append((bi, l["bbox"], round(max(s["size"] for s in l["spans"]), 1), t, any(MATHFONT.match(s["font"].split("+")[-1]) and re.search(r"[A-Za-z0-9]", s["text"]) for s in l["spans"])))
    if not lines:
        return []
    joined = []             # wide word spaces cut a line into pieces
    for bi, box, big, t, math in lines:
        if joined and joined[-1][0] == bi and abs(joined[-1][1][1] - box[1]) < 2 and box[0] > joined[-1][1][0]:
            old = joined[-1]
            joined[-1] = (bi, (old[1][0], old[1][1], box[2], box[3]), max(old[2], big), f"{old[3]} {t}", old[4] or math)
        else:
            joined.append((bi, box, big, t, math))
    size, out = sizes.most_common(1)[0][0], []
    for bi, box, big, t, math in joined:
        said = _letters(re.sub(r"^[⁰¹²³⁴⁵⁶⁷⁸⁹]+", "", t))          # the mark of a note
        small_foot = big < 0.95 * size and box[1] > 0.5 * page.rect.height
        labelled = re.match(r"(?i)\W*(?:(?:19|20)\d\d\s+)?(?:PACS|MSC|AMS|JEL|mathematics subject|key\s?words|electronic address|e-?mail|address|current address|url|\(?dated|doi|subject class|"
                            r"corresponding author|received)", t)
        new = len(said) >= 4 and said not in known and not (len(said) > 24 and any(said[k:k + 16] in known for k in range(0, len(said) - 15, 8)))
        # a line goes on with the note above it
        after = out and out[-1][0] == bi and abs(box[1] - out[-1][1]) < 2.2 * big
        if new and not math and (small_foot or labelled or after) and not re.match(r"arXiv:|\s*\d{1,3}\s*$", t):
            out.append((bi, box[3], t))
    notes, last = [], None
    for bi, y, t in out:
        if last == bi and notes:
            notes[-1] = notes[-1][:-1] + t if notes[-1].endswith("-") and t[:1].islower() else f"{notes[-1]} {t}"
        else:
            notes.append(t)
        last = bi
    return notes


manifest = {"references_heading": references_heading, "main_tex": main_name, "citation_style": style, "natbib_options": natbib_opts, "title_block": front, "labels": labels, "citations": cites,
            "bibliography": bib, "abstract": abstract, "source_comments": comments,
            "figures": [], "tables": [], "equations": [], "prompts": []}


def caption_label(env_body):
    caps = []
    # \caption[short]{long} or \captionof{table|figure}[short]{long}: only the long form is printed under the float
    for cm in re.finditer(r"\\(?:caption|captionof\s*\{(?:table|figure)\})\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{", env_body):
        cap, end = find_group(env_body, cm.end() - 1)
        lm = re.search(r"\\label\{([^}]*)\}", cap) or re.search(r"\\label\{([^}]*)\}", env_body[end:end + 200])
        cap = re.sub(r"\\label\{[^}]*\}", "", cap)
        caps.append((cap, lm.group(1) if lm else None, cm.start()))
    if len(caps) == 1 and caps[0][1] is None:
        # Single-caption float where \caption is at the top and \label is at the bottom after \end{tabular} (>200 chars)
        lm = re.search(r"\\label\{([^}]*)\}", env_body)
        if lm and lm.start() > caps[0][2]:          # a label before the caption names the section, not the figure
            caps[0] = (caps[0][0], lm.group(1), caps[0][2])
    return caps


def env_end(text, start, name):
    """Index of the \\end{name} that closes the environment whose body starts at `start` (nesting-aware)."""
    depth, pat = 1, re.compile(r"\\(begin|end)\{" + re.escape(name) + r"\}")
    for m in pat.finditer(text, start):
        depth += 1 if m.group(1) == "begin" else -1
        if depth == 0:
            return m.start()
    raise ValueError(f"unclosed {name}")


ENV_AT = None   # (document, offset) of the environment a handler is converting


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
        global ENV_AT
        ENV_AT = (doc, m.start())
        out.append(handler(env, doc[m.end():e]))
        pos = e + len(end_tag)


IMG_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".eps")
graphics_dirs = [d for g in re.findall(r"\\graphicspath\{((?:\{[^}]*\})+)\}", tex) for d in re.findall(r"\{([^}]*)\}", g)]


figure_file_problems = {}    # {name in the LaTeX: why no file was used: several that differ only in the case of letters, or a link out of raw/src}
LEADS_OUT = "it leads out of raw/src"


def _exact_case(path):
    """On a case-insensitive disk, resolve() can keep the spelling from the LaTeX even for an existing file."""
    folder = SRC_ROOT
    for part in path.relative_to(SRC_ROOT).parts:
        if part not in os.listdir(folder):
            return False
        folder /= part
    return True


def _any_case(path):
    """The files whose path below raw/src is `path` when the case of letters is ignored, as LaTeX and macOS find them."""
    parts = pathlib.Path(os.path.normpath(path.relative_to(SRC))).parts
    if ".." in parts:
        return []
    found = [SRC_ROOT]
    for part in parts:
        found = [e for d in found if _safe_under(SRC_ROOT, d) and d.is_dir() for e in sorted(d.iterdir()) if e.name.casefold() == part.casefold()]
    return [rc for f in found if (rc := _safe_under(SRC_ROOT, f)) and rc.is_file()]


def resolve_image(name):
    """The figure file `name` means, relative to raw/src. A file with exactly this name wins. If there is none, the case of letters is
    ignored; when several files then fit, none is picked, and the validator fails the run with their names."""
    tries = []
    for d in graphics_dirs + [""]:
        base = SRC / d / name.strip()
        tries += ([base] if base.suffix.lower() in IMG_EXT else []) + [base.with_name(base.name + e) for e in IMG_EXT]
    for c in tries:
        rc = _safe_under(SRC_ROOT, c)
        if rc and rc.is_file() and _exact_case(rc):
            return str(rc.relative_to(SRC_ROOT))
    for c in tries:
        fits = _any_case(c) if c.is_relative_to(SRC) else []
        if len(fits) > 1:
            figure_file_problems[name.strip()] = [str(f.relative_to(SRC_ROOT)) for f in fits]
            return None
        if fits:
            return str(fits[0].relative_to(SRC_ROOT))
    if any(c.is_symlink() or c.exists() for c in tries if c.is_relative_to(SRC) and ".." not in c.parts):
        figure_file_problems[name.strip()] = [LEADS_OUT]
    return None


def pgfplots(body):
    """Exact plotted data typed into a pgfplots axis (coordinates lists)."""
    axis = {}
    for key in ("title", "xlabel", "ylabel"):
        am = re.search(r"[,\[\s]" + key + r"\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|[^,\]\n]*)", body)
        if am:
            axis[key] = cell_to_text(re.sub(r"^\{(.*)\}$", r"\1", am.group(1).strip(), flags=re.S).strip(), bold_markdown=False)
    series = []
    for sm in re.finditer(r"\\addplot\+?(?:\[[^\]]*\])?\s*(?:plot\s*)?coordinates\s*\{([^{}]*)\}\s*(?:\\closedcycle\s*)?;(.*?)(?=\\addplot|\\end\{axis\})", body, re.S):
        pts = [[a.strip(), b.strip()] for a, b in re.findall(r"\(\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)", sm.group(1))]
        lm = re.search(r"\\addlegendentry\{", sm.group(2))
        legend = cell_to_text(find_group(sm.group(2), lm.end() - 1)[0], bold_markdown=False) if lm else None
        series.append({"legend": legend, "points": pts})
    if not series:
        return None
    out = {"axis": axis, "series": series}
    n_axes = len(re.findall(r"\\begin\{axis\}", body))
    if n_axes > 1:
        out["n_axes"] = n_axes
    if re.search(r"stack\s+plots\s*=|[xy]bar\s+stacked\b", body):
        out["stacked"] = True
    return out


unnumbered = {"fig": 0, "table": 0}
float_counter = {"fig": 0, "table": 0}
counts_set = set()          # the \\setcounter commands that float_number() has followed


def float_number(kind, cap, lab):
    """LaTeX numbers every \\caption in source order; the .aux confirms the labelled ones."""
    if cap is None:
        return None
    form = "#"
    for m in re.finditer(r"\\zzfloats\{" + kind + r":(count|form)=([^{}]*)\}", ENV_AT[0][:ENV_AT[1]]) if ENV_AT else []:
        form = m.group(2) if m.group(1) == "form" else form
        if m.group(1) == "count" and (id(ENV_AT[0]), m.start()) not in counts_set:
            counts_set.add((id(ENV_AT[0]), m.start()))
            float_counter[kind] = int(m.group(2))
    num = labels.get(lab, {}).get("number") if lab and not labels.get(lab, {}).get("duplicate") else None
    if num and num.isdigit():
        float_counter[kind] = int(num)
        return num
    if num:
        if form != "#" and num.startswith(form[:-1]) and num[len(form) - 1:].isdigit():
            float_counter[kind] = int(num[len(form) - 1:])
        return num
    float_counter[kind] += 1
    return form.replace("#", str(float_counter[kind]))


taken_ids = set()


def float_id(kind, num):
    if num and num.isdigit() and (name := f"fig{num}" if kind == "fig" else f"table{int(num):02d}") not in taken_ids:          # a supplement can count from 1 again
        taken_ids.add(name)
        return name
    unnumbered[kind] += 1
    return f"{kind}U{unnumbered[kind]}"


IMG_RX = r"\\includegraphics\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}"
_UNIT_BP = {"bp": 1, "pt": 72 / 72.27, "mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72, "": 1}


def image_fields(images):
    """Keep the signed preview angle per inclusion. The measurements still use the file as stored."""
    sources = [s for s, _ in images]
    turns, angles = [], [0] * len(images)
    for i, (source, options) in enumerate(images):
        if source.lower().endswith(".pdf"):
            angle = re.search(r"(?:^|,)\s*angle\s*=\s*([+-]?\d+(?:\.\d*)?)\s*(?=,|$)", options or "")
            if angle and float(angle[1]) % 180 == 90:
                turns.append(i)
                # The existing warning also covers cases where the direction is uncertain.
                # Only a single literal angle in degrees can turn a preview.
                if (len(re.findall(r"(?:^|,)\s*angle\s*=", options)) == 1 and not re.search(r"[{}]|(?:^|,)\s*units\s*=", options)
                        and re.fullmatch(r"[+-]?\d{1,5}(?:\.0*)?", angle[1]) and figure_source(P, source)):
                    angles[i] = 90 if float(angle[1]) % 360 == 90 else -90
    return {"source_file": sources[0] if sources else None, "sources": sources,
            **({"quarter_turns": turns} if turns else {}), **({"preview_angles": angles} if any(angles) else {})}


def image_source(im):
    """The figure file an \\includegraphics match shows, relative to raw/src. A page of a multi-page PDF
    (page=N) or a clipped part of one (trim=l b r t, clip) is copied into its own one-page PDF under work/pages, so
    every later stage (chart text, rendering, checks) sees the part that is printed, not the file's first page."""
    opt, name = im.group(1) or "", im.group(2)
    rel = resolve_image(name)
    if not rel:
        # Never propagate an escaping or absolute path from TeX source into manifest.json
        p = pathlib.Path(name.strip())
        return None if p.is_absolute() or ".." in p.parts or figure_file_problems.get(name.strip()) == [LEADS_OUT] else name.strip()
    if rel.lower().endswith((".eps", ".ps")):       # the build made a PDF of it, which later stages can draw and read
        made = BUILD / (os.path.splitext(rel)[0] + "-eps-converted-to.pdf")
        if not _is_from_build(made):
            return rel
        out = WORK / "pages" / (re.sub(r"[^\w.-]", "_", os.path.splitext(rel)[0]) + ".pdf")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(made.read_bytes())
        return os.path.relpath(out, SRC)
    if not rel.lower().endswith(".pdf"):
        return rel
    pm = re.search(r"(?:^|,)\s*page\s*=\s*(\d+)", opt)
    tm = re.search(r"(?:^|,)\s*trim\s*=\s*\{?([^,}]+)\}?", opt) if re.search(r"(?:^|,)\s*clip\b", opt) else None
    page = int(pm.group(1)) if pm else 1
    trim = None
    if tm:
        vals = re.findall(r"(-?[\d.]+)\s*(bp|pt|mm|cm|in)?", tm.group(1))
        if len(vals) == 4:
            trim = [float(v) * _UNIT_BP[u] for v, u in vals]
    if page == 1 and not trim:
        return rel
    import pymupdf
    doc = pymupdf.open(SRC / rel)
    if not 1 <= page <= len(doc):
        return rel
    key = pathlib.Path(rel).stem + (f"_p{page}" if page > 1 or len(doc) > 1 else "") \
        + ("_t" + "-".join(f"{v:g}" for v in trim) if trim else "")
    out = WORK / "pages" / f"{key}.pdf"
    if not out.exists():
        one = pymupdf.open()
        one.insert_pdf(doc, from_page=page - 1, to_page=page - 1)
        if trim and any(trim):
            r = one[0].rect
            l, b, rt, t = trim
            box = pymupdf.Rect(r.x0 + l, r.y0 + t, r.x1 - rt, r.y1 - b) & r
            if not box.is_empty:
                one[0].set_cropbox(box)
        out.parent.mkdir(parents=True, exist_ok=True)
        one.save(out)
    return os.path.relpath(out, SRC)
FLOAT_PARTS = ("subfigure", "subtable", "tikzpicture", "tabularx", "tabular*", "tabular", "longtable")


def float_notes(env, body):
    """Text a float prints besides its captions, images and tables (notes under a table or figure, source lines).
    Returned as LaTeX for the body converter; an empty string when nothing is left."""
    # placement: figure[ht], wrapfigure[lines]{r}{width}
    t = re.sub(r"^\s*(?:\[[^\]]*\])?" + (r"\s*\{[^{}]*\}\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}" if env.startswith("wrap") else ""), "", body)
    for envn in FLOAT_PARTS:
        while (m := re.search(r"\\begin\{" + re.escape(envn) + r"\}", t)):
            e = env_end(t, m.end(), envn)
            t = t[:m.start()] + " " + t[e + len("\\end{" + envn + "}"):]
    while (m := re.search(r"\\(?:caption|captionof\s*\{[^}]*\})\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{", t)):
        _, e = find_group(t, m.end() - 1)
        t = t[:m.start()] + " " + t[e:]
    t = re.sub(r"\\caption\*\s*\{", "{", t)                    # an unnumbered caption is printed text
    t = re.sub(IMG_RX + r"|\\label\{[^}]*\}|\\(?:[vh]space|vskip|hskip)\*?\s*(?:\{[^}]*\}|-?[\d.]+\s*[a-z]{2})", " ", t)
    t = re.sub(r"\\(?:resizebox\*?\s*\{[^{}]*\}\s*\{[^{}]*\}|scalebox\s*\{[^{}]*\}|adjustbox\s*\{[^{}]*\}|setlength\s*\{[^{}]*\}\s*\{[^{}]*\}"
               r"|renewcommand\s*\{?\\arraystretch\}?\s*\{[^{}]*\}|captionsetup\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
               r"|(?:provide|define)color\s*(?:\[[^\]]*\])?\{[^{}]*\}\s*\{[^{}]*\}\s*\{[^{}]*\}|colorlet\s*\{[^{}]*\}\s*\{[^{}]*\}"
               r"|mbox(?![A-Za-z]))", " ", t)
    t = re.sub(r"\\begin\{minipage\}(?:\s*\[[^\]]*\])*\s*\{[^{}]*\}|\\begin\{adjustbox\}\s*\{[^{}]*\}", " ", t)
    t = re.sub(r"\\(?:begin|end)\{(?:center|flushleft|flushright|minipage|threeparttable|tablenotes|adjustbox|footnotesize|small)\}(?:\s*\[[^\]]*\])*", " ", t)
    t = re.sub(r"\\item\s*\[([^\]]*)\]", r"\n\n\1 ", t)
    t = re.sub(r"\\item\b", "\n\n", t)
    t = re.sub(r"\\(?:centering|raggedright|raggedleft|noindent|footnotesize|small|scriptsize|tiny|normalsize|vfill|hfill|par"
               r"|medskip|smallskip|bigskip|newline|hline|toprule|midrule|bottomrule)(?![A-Za-z])|\\\\(?:\[[^\]]*\])?", " ", t)
    words = re.sub(r"\\[A-Za-z]+\*?|[{}\[\]]", " ", t)
    return f"\n\n{t.strip()}\n\n" if re.search(r"[A-Za-z]{2,}|\d", words) else ""


def subfloats(body, env):
    """\\subfigure[caption]{...} and \\subfloat[caption]{...} of the older packages, as the environments of the newer one; so is the subcaption
    package's \\subcaptionbox{caption}[width][place]{...}."""
    while (m := re.search(r"\\subcaptionbox\*?\s*(?=\{)", body)):
        cap, i = _group(body, m.end())
        i = _after_space(body, skip_args(body, _after_space(body, i), "[][]"))
        inner, end = _group(body, i)
        body = body[:m.start()] + f"\\begin{{{env}}}{inner}\\caption{{{cap}}}\\end{{{env}}}" + body[end:]
    pos = 0
    while (m := re.compile(r"\\(?:subfigure|subfloat|subtable)\s*(?=[\[{])").search(body, pos)):
        i, options = m.end(), []
        while i < len(body) and body[i] == "[":
            j = skip_args(body, i, "[]")
            options.append(body[i + 1:j - 1])
            i = _after_space(body, j)
        if i >= len(body) or body[i] != "{":
            pos = m.end()
            continue
        inner, end = find_group(body, i)
        cap = "\\caption{" + options[-1] + "}" if options and re.sub(r"\\label\{[^}]*\}|\s", "", options[-1]) else "".join(options)
        body = body[:m.start()] + f"\\begin{{{env}}}{inner}{cap}\\end{{{env}}}" + body[end:]
        pos = m.start() + 1
    return body


def _after_space(s, i):
    while i < len(s) and s[i] in " \t\n":
        i += 1
    return i


def subfigure_handler(body, subs):
    """A figure of subfigure environments: the figure (its caption and number) and one entry per subfigure with its
    own caption, number (2a from the .aux, or the figure's number and its letter) and images."""
    imgs = [(im.start(), (s, im.group(1))) for im in re.finditer(IMG_RX, body) if (s := image_source(im))]
    inside = lambda pos: any(a <= pos < b for a, b in subs)
    caps = caption_label(body)
    top = [c for c in caps if not inside(c[2])]
    plab = next((lm.group(1) for lm in reversed(list(re.finditer(r"\\label\{([^}]*)\}", body))) if not inside(lm.start())), None)
    plab = (top[0][1] if top and top[0][1] else plab)
    pcap = top[0][0] if top else None
    num = float_number("fig", pcap, plab) if pcap is not None else None
    fid = float_id("fig", num)
    mine = [n for pos, n in imgs if not inside(pos)]
    page = labels.get(plab, {}).get("page") if plab else None
    manifest["figures"].append({"id": fid, "number": num, "label": plab, "caption": cell_to_text(pcap or ""),
                                **image_fields(mine), "drawn_in_tex": None,
                                "pgfplots": None, "page": page})
    ph = [f"\n\nZZFIGURE{fid}ZZ\n\n"]
    for k, (a, b) in enumerate(subs):
        scap = next((c for c in caps if a <= c[2] < b), None)
        slab = (scap[1] if scap and scap[1] else None) or next((lm.group(1) for lm in re.finditer(r"\\label\{([^}]*)\}", body[a:b])), None)
        known = slab and not labels.get(slab, {}).get("duplicate") and labels.get(slab, {}).get("number")
        letter = chr(97 + k)
        snum = re.sub(r"[()\s]", "", labels[slab]["number"]) if known else (f"{num}{letter}" if num else None)
        sid = float_id("fig", None)
        smine = [n for pos, n in imgs if a <= pos < b]
        manifest["figures"].append({"id": sid, "number": snum, "label": slab, "parent": fid,
                                    "caption": f"({letter}) " + cell_to_text(scap[0] if scap else ""),
                                    **image_fields(smine),
                                    "drawn_in_tex": "tikz" if "\\begin{tikzpicture}" in body[a:b] else None, "pgfplots": None,
                                    "page": (labels.get(slab, {}).get("page") if known else None) or page})
        ph.append(f"\n\nZZFIGURE{sid}ZZ\n\n")
    return "".join(ph)


def float_tabular_text(body):
    """Plain text of the tabulars typed in a figure float (labels set beside or over the image): printed, but part
    of the figure rather than of a table."""
    parts = []
    for m, e in top_level_tabulars(body):
        t = re.sub(r"\\(?:begin|end)\{(?:subfigure|minipage)\*?\}(?:\s*\[[^\]]*\])*(?:\s*\{[^{}]*\})?|\\caption(?:\[[^\]]*\])?(?=\s*\{)", " ", body[m.end():e])
        if m.group(1) in ("tabularx", "tabular*") and t.lstrip().startswith("{"):
            _, k = find_group(t, t.index("{"))
            t = t[k:]
        # of a drawing typed in a cell, the words of its nodes; styles and settings print nothing
        t = re.sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", lambda p: " ".join(
            re.findall(r"\bnode\s*(?:\[[^\]]*\]\s*|\([^)]*\)\s*|at\s*\([^)]*\)\s*)*\{((?:[^{}]|\{[^{}]*\})*)\}", p.group(0))), t, flags=re.S)
        t = re.sub(r"\\tikzstyle\s*\{[^{}]*\}\s*[=+]+\s*\[[^\]]*\]|\\(?:lstset|tikzset)\s*\{(?:[^{}]|\{[^{}]*\})*\}", " ", t)
        t = re.sub(r"^\s*(?:\[[^\]]*\])?\s*", "", t)
        if t.startswith("{"):
            _, k = find_group(t, 0)                      # column spec
            t = t[k:]
        t = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})", " ", t)
        t = re.sub(IMG_RX + r"|\\(?:[vh]space|vskip|hskip)\*?\s*(?:\{[^}]*\}|-?[\d.]+\s*[a-z]{2})|\\vcenter\b", " ", t)
        t = re.sub(r"\\\\(?:\*?\s*\[[^\]]*\])?|&", " ", t)
        parts.append(" ".join(cell_to_text(t, bold_markdown=False).split()))
    return " ".join(p for p in parts if p)


def fig_handler(env, body):
    body = subfloats(body, "subfigure")
    # A figure float that also stacks a \captionof{table} + tabular inside it (e.g., to keep a figure and ablation table
    # together on one page): split out the table so both the figure and the table are extracted as first-class objects.
    extra_table = ""
    cm_tab = re.search(r"\\captionof\s*\{table\}\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{", body)
    if cm_tab and top_level_tabulars(body):
        cap_txt, cap_end = find_group(body, cm_tab.end() - 1)
        lm = re.match(r"\s*\\label\{([^}]*)\}", body[cap_end:])
        cap_slice_end = cap_end + (lm.end() if lm else 0)
        cap_chunk = body[cm_tab.start():cap_slice_end]
        tabs = top_level_tabulars(body)
        # Collect the tabular(s) paired with this \captionof{table}
        tab_spans = [(tm.start(), e + len("\\end{" + tm.group(1) + "}")) for tm, e in tabs]
        tab_chunks = [body[a:b] for a, b in tab_spans]
        # Remove the table spans and \captionof{table} from the figure body (from back to front)
        cuts = sorted(tab_spans + [(cm_tab.start(), cap_slice_end)], reverse=True)
        fig_body = body
        for a, b in cuts:
            fig_body = fig_body[:a] + "\n" + fig_body[b:]
        tab_body = "\n".join(tab_chunks) + "\n" + cap_chunk
        body = fig_body
        extra_table = table_handler("table", tab_body)
    n0 = len(manifest["figures"])
    subs = [(m.start(), env_end(body, m.end(), "subfigure")) for m in re.finditer(r"\\begin\{subfigure\}", body)]
    # nested subfigures are part of their outer one
    subs = [s for s in subs if not any(o[0] < s[0] and s[1] <= o[1] for o in subs if o != s)]
    out = (subfigure_handler(body, subs) if subs else plain_fig_handler(env, body)) + float_notes(env, body)
    typed = float_tabular_text(body)
    if typed:
        for f in manifest["figures"][n0:]:
            if not f.get("parent"):
                f["source_text"] = (f.get("source_text", "") + " " + typed).strip()
    return out + extra_table


def plain_fig_handler(env, body):
    imgs = [(im.start(), (s, im.group(1))) for im in re.finditer(IMG_RX, body) if (s := image_source(im))]
    caps = caption_label(body) or [(None, None, len(body))]
    plot = pgfplots(body) if "\\begin{tikzpicture}" in body else None
    ph = []
    for k, (cap, lab, at) in enumerate(caps):
        # an image belongs to the first caption after it; images after the last caption go to the last one
        lo = caps[k - 1][2] if k else -1
        mine = [n for pos, n in imgs if lo < pos < at or (k == len(caps) - 1 and pos > at)]
        num = float_number("fig", cap, lab)
        fid = float_id("fig", num)
        # a bare \footnotemark in a caption takes its text from a \footnotetext after the float (float_caption_notes)
        cap = re.sub(r"\\footnotemark(?![\[A-Za-z])", r"\\footnote{}", cap) if cap else cap
        manifest["figures"].append({"id": fid, "number": num, "label": lab, "caption": cell_to_text(cap or ""),
                                    **image_fields(mine),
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
    body = subfloats(body, "subtable")
    caps = caption_label(body)
    tabs = top_level_tabulars(body)
    if not tabs:  # e.g. a table float holding an image: leave it to pandoc
        return "\n\n" + body + "\n\n"
    ph, num_shared = [], None
    # subtable environments: each has a caption of its own, "(a) ...", and the table's caption stands outside them
    subs = [(m.start(), env_end(body, m.end(), "subtable")) for m in re.finditer(r"\\begin\{subtable\}", body)]
    inside = lambda pos: next((n for n, (a, b) in enumerate(subs) if a <= pos < b), None)
    whole = [c for c in caps if inside(c[2]) is None]
    in_subtables = bool(subs) and all(inside(tm.start()) is not None for tm, _ in tabs)
    for k, (tm, e) in enumerate(tabs):
        if in_subtables:
            n = inside(tm.start())
            own = next((c for c in caps if inside(c[2]) == n), None) if n not in [inside(x.start()) for x, _ in tabs[:k]] else None
            cap = f"({chr(97 + n)}) {own[0]}" if own else ""
            if k == 0 and whole:
                cap = f"{whole[0][0]} {cap}".strip()
            lab, part = (whole[0][1] if whole else None), "" if k == 0 else chr(97 + k)
            cap = cap if whole or k else cap or None
        elif len(caps) == len(tabs):
            cap, lab, part = caps[k][0], caps[k][1], ""
        elif caps:
            cap, lab, part = (caps[0][0], caps[0][1], "" if k == 0 else chr(97 + k))
        else:
            cap, lab, part = None, None, ""
        num = float_number("table", cap, lab) if not part else num_shared
        num_shared = num
        tid = float_id("table", num) if not part else name if num and num.isdigit() and (name := f"table{int(num):02d}{part}") not in taken_ids else float_id("table", None)
        taken_ids.add(tid)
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
    return "".join(ph) + float_notes(env, body)


eq_counter = [0]
eq_scope = [None]
NESTED_MATH = r"\\begin\{(cases|array|matrix|pmatrix|bmatrix|vmatrix|aligned|split|gathered|subarray|smallmatrix)\}.*?\\end\{\1\}"
# How equations are numbered, read from \numberwithin and from the numbers the .aux gives labelled equations:
# per section (1.4), per appendix (A1 in revtex, A.1 in aa), or one count through the paper.
_eq_labels = {k for m in re.finditer(r"\\begin\{(equation|align|gather|multline|eqnarray|flalign)\}(.*?)\\end\{\1\}", doc, re.S)
              for k in re.findall(r"\\label\{([^}]*)\}", m.group(2))}
_eq_aux = [labels[k]["number"] for k in _eq_labels if k in labels and not labels[k].get("duplicate")]
EQ_WITHIN = bool(re.search(r"\\numberwithin\s*\{equation\}\s*\{section\}", tex)) or (
    bool(_eq_aux) and all(re.fullmatch(r"[A-Z\d]+\.\d+", n) for n in _eq_aux))
# _CLASS was parsed above alongside natbib_opts
EQ_APP_SEP = ("." if any(re.fullmatch(r"[A-Z]\.\d+", n) for n in _eq_aux) else
              "" if any(re.fullmatch(r"[A-Z]\d+", n) for n in _eq_aux) else
              "" if _CLASS.startswith("revtex") else "." if _CLASS == "aa" else None)
_sec_marks = {}


def section_at(doc, pos):
    """(section number as printed, in appendix) at `pos` of doc, counting numbered \\section commands."""
    if id(doc) not in _sec_marks:
        marks, n, app = [], 0, False
        for m in re.finditer(r"\\appendix\b|\\section\s*(?:\[[^\]]*\])?\{", doc):
            if m.group(0).startswith("\\appendix"):
                app, n = True, 0
            else:
                n += 1
            marks.append((m.start(), chr(64 + n) if app and n else str(n), app))
        _sec_marks.clear()
        _sec_marks[id(doc)] = marks
    cur = ("0", False)
    for p, s, app in _sec_marks[id(doc)]:
        if p >= pos:
            break
        cur = (s, app)
    return cur


def eq_prefix(doc, pos):
    """Printed prefix of the next equation number and the scope its count restarts in."""
    sec, app = section_at(doc, pos)
    if app and EQ_APP_SEP is not None:
        return sec + EQ_APP_SEP, sec
    if EQ_WITHIN:
        return sec + ".", sec
    return "", None


eq_sub = [None, 0]          # the subequations that the last equation stood in, and its letters so far


def subequations_at(doc, pos):
    """Where the subequations around `pos` begin, or None."""
    b = doc.rfind("\\begin{subequations}", 0, pos)
    return b if b >= 0 and doc.find("\\end{subequations}", b, pos) < 0 else None


def eq_handler(env, body):
    lab = re.search(r"\\label\{([^}]*)\}", body)
    base = env.rstrip("*")
    if env.endswith("*"):
        rows_numbered = []
    elif base in ("equation", "multline"):
        rows_numbered = [True]
    else:  # align, gather, eqnarray, flalign: one number per row unless \nonumber / \notag
        flat = re.sub(NESTED_MATH, "x", body, flags=re.S)          # a row that holds only an aligned block is a row
        rows = [r for r in re.split(r"\\\\(?:\[[^\]]*\])?", flat) if r.strip()]
        rows_numbered = [not re.search(r"\\(nonumber|notag)\b", r) for r in rows]
    nums = []
    prefix, scope = eq_prefix(*ENV_AT) if ENV_AT else ("", None)
    if scope != eq_scope[0]:
        eq_scope[0], eq_counter[0] = scope, 0
    # equations in subequations count with letters after one number: (1a), (1b), (1c)
    sub = subequations_at(*ENV_AT) if ENV_AT else None
    if sub is not None and sub != eq_sub[0]:
        eq_counter[0] += 1
        eq_sub[1] = 0
    eq_sub[0] = sub
    tags = re.findall(r"\\tag\*?\{([^}]*)\}", body)
    if tags:  # a \tag replaces the number and does not step the counter
        nums = tags
    else:
        for r in rows_numbered:
            if r and sub is not None:
                eq_sub[1] += 1
                nums.append(f"{prefix}{eq_counter[0]}{chr(96 + eq_sub[1]) if eq_sub[1] <= 26 else '?'}")
            elif r:
                eq_counter[0] += 1
                nums.append(prefix + str(eq_counter[0]))
        aux_n = labels.get(lab.group(1), {}) if lab else {}
        if len(nums) == 1 and aux_n.get("number") and not aux_n.get("duplicate") and aux_n["number"] != nums[0]:
            # the .aux number is what LaTeX printed (a counter the scheme above does not model); follow it
            print(f"NOTE equation {lab.group(1)}: computed {nums[0]}, using aux {aux_n['number']}")
            nums = [aux_n["number"]]
            tail = re.search(r"(\d+)[a-z]?$", aux_n["number"])
            if tail and aux_n["number"].startswith(prefix):
                eq_counter[0] = int(tail.group(1))
    num = ", ".join(nums) if nums else None
    if lab and lab.group(1) in labels and labels[lab.group(1)]["number"] not in nums:
        print(f"WARNING equation numbering mismatch {lab.group(1)}: computed {num}, aux {labels[lab.group(1)]['number']}")
    latex = re.sub(r"\\label\{[^}]*\}", "", body).strip()
    idx = len(manifest["equations"]) + 1
    manifest["equations"].append({"id": f"eq{idx}", "number": num, "numbers": nums,
                                  "label": lab.group(1) if lab else None, "env": env, "latex": latex,
                                  **({"labels": _all} if len(_all := re.findall(r"\\label\{([^{}]*)\}", body)) > 1 else {})})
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
    if env in user_envs and re.search(r"\\renewenvironment\*?\s*\{" + env + r"\}", _tex_as_read):          # the paper's own proof or remark: its words, no number, and [...] in print
        return f"\n\n{user_envs[env][0]}{body.strip()} {re.sub(r'.rule *{[^{}]*} *{[^{}]*}', '∎', user_envs[env][1])}\n\n"
    if env == "proof":
        opt, body = optional(body)
        head = opt or "Proof"
        return f"\n\n\\textit{{{head}.}} {body.strip()} ∎\n\n"
    opt, body = optional(body)
    # the label of the theorem, not that of an equation or a list item in it
    outside = re.sub(r"\\begin\{((?:equation|align|alignat|gather|multline|eqnarray|flalign|subequations|enumerate|figure|table)\*?)\}.*?\\end\{\1\}", " ", body, flags=re.S)
    lab = next((m for m in re.finditer(r"\\label\{([^}]*)\}", outside) if labels.get(m.group(1), {}).get("kind") not in ("equation", "enumi", "Item")), None)
    name = f" ({opt})" if opt else ""
    if theorem_count.get(env) is None:          # \\newtheorem*
        return f"\n\n\\textbf{{{theorems[env]}{name}.}} {body.strip()}\n\n"
    counter, within = theorem_count[env]
    section = section_at(*ENV_AT)[0] if within in ("section", "subsection", "chapter") and ENV_AT else None
    was_in, n = thm_counter.get(counter, (section, 0))
    n = n + 1 if was_in == section else 1
    num = labels.get(lab.group(1), {}).get("number") if lab and not labels.get(lab.group(1), {}).get("duplicate") else None
    if num and (last := re.search(r"(\d+)$", num)):
        n = int(last.group(1))                  # what LaTeX counted; an environment of its own can have stepped the counter
    thm_counter[counter] = (section, n)
    num = theorem_queue[theorems[env]].pop(0) if theorem_queue.get(theorems[env]) else num or theorem_printed(theorems[env], body, opt) or (f"{section}.{n}" if section else str(n))
    if (last := re.search(r"(\d+)$", num)):
        thm_counter[counter] = (section, int(last.group(1)))
    return f"\n\n\\textbf{{{theorems[env]} {num}{name}.}} {body.strip()}\n\n"


def extract_captionof_tables(d):
    """Extract non-floating tables that pair \\captionof{table} with a tabular inside center/minipage or bare prose."""
    # Pass 1: center / minipage wrappers containing both \captionof{table} and a tabular
    for wrap in ("center", "minipage"):
        pat = re.compile(r"\\begin\{" + wrap + r"\}")
        out, pos = [], 0
        while (m := pat.search(d, pos)):
            e = env_end(d, m.end(), wrap)
            inner = d[m.end():e]
            if re.search(r"\\captionof\s*\{table\}", inner) and top_level_tabulars(inner):
                out.append(d[pos:m.start()] + table_handler("table", inner))
                pos = e + len("\\end{" + wrap + "}")
            else:
                out.append(d[pos:m.end()])
                pos = m.end()
        out.append(d[pos:])
        d = "".join(out)
    # Pass 2: bare \captionof{table} paired with a directly adjacent tabular (before or after)
    while (cm := re.search(r"\\captionof\s*\{table\}\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{", d)):
        _, cap_end = find_group(d, cm.end() - 1)
        lm = re.match(r"\s*\\label\{([^}]*)\}", d[cap_end:])
        c_end = cap_end + (lm.end() if lm else 0)
        # Prefer a tabular immediately before or immediately after the captionof
        after_tabs = top_level_tabulars(d[c_end:c_end + 25000])
        before_win_start = max(0, cm.start() - 25000)
        before_tabs = top_level_tabulars(d[before_win_start:cm.start()])
        picked = None
        if before_tabs:
            tm, te = before_tabs[-1]
            t_start = before_win_start + tm.start()
            t_end = before_win_start + te + len("\\end{" + tm.group(1) + "}")
            if cm.start() - t_end <= 800 and not re.search(r"\\(?:section|subsection|end\{)", d[t_end:cm.start()]):
                picked = (t_start, c_end)
        if not picked and after_tabs:
            tm, te = after_tabs[0]
            t_start = c_end + tm.start()
            t_end = c_end + te + len("\\end{" + tm.group(1) + "}")
            if tm.start() <= 800 and not re.search(r"\\(?:section|subsection)", d[c_end:t_start]):
                picked = (cm.start(), t_end)
        if not picked:
            break
        a, b = picked
        d = d[:a] + table_handler("table", d[a:b]) + d[b:]
    return d


alg_counter = [0]
NO_END_LINES = bool(re.search(r"\\usepackage\s*\[[^\]]*\bnoend\b[^\]]*\]\s*\{(?:algorithmic|algpseudocode|algorithmicx|algcompatible)\}|\\(?:algnotext|algtext\*)\s*\{End", tex))


ALGORITHM2E = bool(re.search(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^{}]*\balgorithm2e\b[^{}]*\}", _tex_as_read))


def algorithm_word(name, usual):
    """The word that the paper sets for a keyword: \\renewcommand{\\algorithmicrequire}{\\textbf{Input:}}."""
    m = re.search(r"\\(?:algre|re|new)(?:new)?command\*?\s*\{?\\algorithmic" + name + r"\}?\s*(?=\{)", _tex_as_read)
    said = cell_to_text(_group(_tex_as_read, m.end())[0], bold_markdown=False).strip() if m else ""
    return said if said and "\\" not in said else usual


def _render_algorithm2e(body):
    """algorithm2e's commands (\\For{a}{b}, \\eIf{a}{b}{c}, \\KwIn{a}, those that \\SetKw... makes) as one line for each printed line."""
    words, both = {"KwIn": "Input:", "KwOut": "Output:", "KwData": "Data:", "KwResult": "Result:"}, _tex_as_read + body
    for m in re.finditer(r"\\SetKw(?:InOut|Input)\s*\{(\w+)\}\s*(?=\{)", both):
        words[m.group(1)] = cell_to_text(_group(both, m.end())[0], bold_markdown=False).strip().rstrip(":") + ":"
    calls = {}
    for m in re.finditer(r"\\SetKw(Function|Data|ArraySty|)\s*\{(\w+)\}\s*(?=\{)", both):
        calls[m.group(2)] = (m.group(1), cell_to_text(_group(both, m.end())[0], bold_markdown=False).strip())
    blocks = {"For": ("for", "do"), "ForEach": ("foreach", "do"), "ForAll": ("forall", "do"), "While": ("while", "do"), "If": ("if", "then"), "uIf": ("if", "then"), "lIf": ("if", "then"),
              "ElseIf": ("else if", "then"), "uElseIf": ("else if", "then"), "lElseIf": ("else if", "then"), "lFor": ("for", "do"), "lForEach": ("foreach", "do"), "lWhile": ("while", "do"),
              "lForAll": ("forall", "do")}
    for m in re.finditer(r"\\SetKw(?:For|Prog)\s*\{(\w+)\}\s*\{([^{}]*)\}\s*\{([^{}]*)\}", both):
        blocks[m.group(1)] = (m.group(2).strip(), m.group(3).strip())
    semicolon = ";" if "\\DontPrintSemicolon" not in both else ""
    no_end = sum(l.strip() in ("end", "end if", "end for") or bool(re.fullmatch(r"\d+\s+end", l.strip())) for l in _page_lines) == 0
    body = re.sub(r"\\(?:SetKw\w*|SetAlgo\w*|SetAl\w*|SetNl\w*|SetVline|SetNoFillComment|SetInd|DontPrintSemicolon|LinesNumbered\w*|LinesNotNumbered|RestyleAlgo|IncMargin|DecMargin"
                  r"|SetSideCommentLeft|SetStartEndCondition|SetCommentSty|SetFuncSty|nllabel|label|small|footnotesize|SetArgSty|PrintSemicolon|BlankLine|Indp|Indm|nl)(?![A-Za-z])\s*(?:\{(?:[^{}]|\{[^{}]*\})*\}\s*)*", " ", body)
    body = re.sub(r"\\KwTo(?![A-Za-z])", r" \\textbf{to} ", body)
    numbered = bool(re.search(r"\\usepackage\s*\[[^\]]*\blinesnumbered(?!hidden)[^\]]*\]\s*\{algorithm2e\}|\\LinesNumbered(?!Hidden)", both))
    lines, heads = [], []

    def walk(t):
        pos, text = 0, []

        def flush(end=""):
            said = " ".join("".join(text).split())
            if said:
                lines.append(said + end)
            text.clear()

        def args(i, n):
            got = []
            while len(got) < n and (g := re.compile(r"\s*(?:\([^()]*\)\s*)?(?=\{)").match(t, i)):
                a, i = _group(t, g.end())
                got.append(a)
            return got + [""] * (n - len(got)), i

        for m in re.compile(r"\\([A-Za-z]+)\*?|\\;|\\\\|\n\s*\n").finditer(t):
            if m.start() < pos:
                continue
            name = m.group(1)
            if name and name not in {*words, *calls, *blocks, "eIf", "Else", "uElse", "lElse", "leIf", "Repeat", "lRepeat", "Begin", "Return", "KwRet", "tcp", "tcc", "tcpf", "tccf",
                                     "tcop", "tcoc", "Comment"}:
                continue
            text.append(t[pos:m.start()])
            pos = m.end()
            if not name:
                flush(semicolon if m.group(0) == "\\;" else "")
            elif name in words:
                flush()
                (a,), pos = args(pos, 1)
                (lines if lines else heads).append(f"\\textbf{{{words[name]}}} " + " ".join(re.sub(r"\\;|\\\\", " ", a).split()))
            elif name in ("Return", "KwRet"):
                (a,), pos = args(pos, 1)
                text.append(f"\\textbf{{return}} {a} ")
            elif name in ("tcp", "tcc", "tcpf", "tccf", "tcop", "tcoc", "Comment"):
                (a,), pos = args(pos, 1)
                text.append(f" // {a} " if name in ("tcp", "tcpf", "tcop", "Comment") else f" /* {a} */ ")
                flush()
            elif name in calls:
                kind, word = calls[name]
                (a,), after = args(pos, 1)
                text.append(f"{word}({a})" if kind == "Function" and after > pos else word)
                pos = after if kind == "Function" else pos
            elif name in ("Repeat", "lRepeat"):
                flush()
                (cond, inner), pos = args(pos, 2)
                lines.append("\\textbf{repeat}")
                walk(inner)
                lines.append(f"\\textbf{{until}} {cond}{semicolon}")
            elif name in ("eIf", "leIf"):
                flush()
                (cond, one, two), pos = args(pos, 3)
                lines.append(f"\\textbf{{if}} {cond} \\textbf{{then}}")
                walk(one)
                lines.append("\\textbf{else}")
                walk(two)
                if not no_end:
                    lines.append("\\textbf{end}")
            elif name in ("Begin", "Else", "uElse", "lElse"):
                flush()
                (inner,), pos = args(pos, 1)
                lines.append("\\textbf{" + ("begin" if name == "Begin" else "else") + "}")
                walk(inner)
                if name in ("Begin", "Else") and not no_end:
                    lines.append("\\textbf{end}")
            else:
                flush()
                (cond, inner), pos = args(pos, 2)
                a, b = blocks[name]
                lines.append(f"\\textbf{{{a}}} {cond} \\textbf{{{b}}}")
                walk(inner)
                if not no_end and not name.startswith(("u", "l")):
                    lines.append("\\textbf{end}")
        text.append(t[pos:])
        flush()

    walk(body)
    return "\n\n".join(heads + [f"{k}: {l}" if numbered else l for k, l in enumerate(lines, 1)])


def _render_algorithmic(body):
    """Convert algorithmic / algpseudocode markup into clean LaTeX lines so Pandoc preserves every step and math."""
    numbered = bool(re.match(r"\s*\[\s*1\s*\]", body))
    body = re.sub(r"^\s*\[[^\]]*\]\s*", "", body)
    # Tokenize on algorithmic control keywords
    KW = re.compile(
        r"\\(REQUIRE|ENSURE|STATE|FORALL|FOR|ENDFOR|WHILE|ENDWHILE|ELSIF|ELSE|IF|ENDIF|REPEAT|UNTIL|RETURN|PRINT"
        r"|Require|Ensure|State|ForAll|For|EndFor|While|EndWhile|ElsIf|Else|If|EndIf|Repeat|Until|Return|Print|Function|EndFunction|Procedure|EndProcedure|Loop|EndLoop)\b"
    )
    body = re.sub(r"\\Call\s*\{([^{}]*)\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1(\2)", body)
    body = re.sub(r"\\Comment(?:x)?\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r" ▷ \1", body)
    matches = list(KW.finditer(body))
    if not matches:
        return body.strip()
    lines, lineno, indent = [], 0, 0
    for idx, m in enumerate(matches):
        kw = m.group(1).upper()
        seg = body[m.end():matches[idx + 1].start() if idx + 1 < len(matches) else len(body)].strip()
        # Unwrap leading {arg} for block keywords (\FOR{...}, \IF{...}, \WHILE{...}, \UNTIL{...})
        arg = ""
        if kw in ("FOR", "FORALL", "WHILE", "IF", "ELSIF", "UNTIL") and seg.startswith("{"):
            arg, end_a = find_group(seg, 0)
            seg = seg[end_a:].strip()
        arg = re.sub(r"\\TO\b", r"\\textbf{to}", arg)
        arg = re.sub(r"\\DOWNTO\b", r"\\textbf{downto}", arg)
        seg = re.sub(r"\\COMMENT\s*\{((?:[^{}]|\{[^{}]*\})*)\}", r" // \1", seg, flags=re.I)
        if kw in ("ENDFOR", "ENDWHILE", "ENDIF", "UNTIL", "ELSE", "ELSIF"):
            indent = max(0, indent - 1)
        pad = ""
        if kw == "REQUIRE":
            lines.append(f"\\textbf{{{algorithm_word('require', 'Require:')}}} {seg}")
            continue
        if kw == "ENSURE":
            lines.append(f"\\textbf{{{algorithm_word('ensure', 'Ensure:')}}} {seg}")
            continue
        if NO_END_LINES and kw.startswith("END"):       # the paper prints no "end for" lines, and does not count them
            continue
        lineno += 1
        pfx = f"{lineno}: " if numbered else ""
        if kw == "STATE":
            txt = seg
        elif kw == "FOR":
            txt = f"\\textbf{{for}} {arg} \\textbf{{do}}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "FORALL":
            txt = f"\\textbf{{for all}} {arg} \\textbf{{do}}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "ENDFOR":
            txt = "\\textbf{end for}"
        elif kw == "WHILE":
            txt = f"\\textbf{{while}} {arg} \\textbf{{do}}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "ENDWHILE":
            txt = "\\textbf{end while}"
        elif kw == "IF":
            txt = f"\\textbf{{if}} {arg} \\textbf{{then}}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "ELSIF":
            txt = f"\\textbf{{else if}} {arg} \\textbf{{then}}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "ELSE":
            txt = "\\textbf{else}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "ENDIF":
            txt = "\\textbf{end if}"
        elif kw in ("FUNCTION", "PROCEDURE"):               # \\Function{Name}{arguments}
            args = []
            while seg.startswith("{") and len(args) < 2:
                a, end_a = _group(seg, 0)
                args.append(a)
                seg = seg[end_a:].strip()
            txt = f"\\textbf{{{kw.lower()}}} {args[0] if args else ''}" + (f"({args[1]})" if len(args) > 1 and args[1].strip() else "") + (f" {seg}" if seg else "")
            indent += 1
        elif kw in ("ENDFUNCTION", "ENDPROCEDURE", "ENDLOOP"):
            txt = f"\\textbf{{end {kw[3:].lower()}}}"
            indent = max(0, indent - 1)
        elif kw == "LOOP":
            txt = "\\textbf{loop}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "REPEAT":
            txt = "\\textbf{repeat}" + (f" {seg}" if seg else "")
            indent += 1
        elif kw == "UNTIL":
            txt = f"\\textbf{{until}} {arg}"
        elif kw == "RETURN":
            txt = f"\\textbf{{return}} {seg}"
        elif kw == "PRINT":
            txt = f"\\textbf{{print}} {seg}"
        else:
            txt = seg
        lines.append(f"{pad}{pfx}{txt}")
    return "\n\n".join(lines)


def algorithm_handler(env, body):
    caps = caption_label(body)
    cap, lab = (caps[0][0], caps[0][1]) if caps else (None, None)
    num = labels.get(lab, {}).get("number") if lab and not labels.get(lab, {}).get("duplicate") else None
    if num and num.isdigit():
        alg_counter[0] = int(num)
    elif not num:
        alg_counter[0] += 1
        num = str(alg_counter[0])
    head = f"\\textbf{{Algorithm {num}:}} {cap.strip()}" if cap else f"\\textbf{{Algorithm {num}.}}"
    am = re.search(r"\\begin\{algorithmic\}", body)
    if am:
        ae = env_end(body, am.end(), "algorithmic")
        algo_body = _render_algorithmic(body[am.end():ae])
    elif ALGORITHM2E:
        algo_body = _render_algorithm2e(float_notes(env, body).strip())
    elif re.search(r"\\begin\{(?:enumerate|itemize)\}", body):           # steps as a list keep their numbers
        algo_body = re.sub(r"^\s*\[[^\]]*\]", "", body)
        while (c := re.search(r"\\caption\s*(?:\[[^\]]*\])?\s*(?=\{)", algo_body)):
            algo_body = algo_body[:c.start()] + algo_body[_group(algo_body, c.end())[1]:]
        algo_body = re.sub(r"\\label\{[^{}]*\}|\\centering(?![A-Za-z])", "", algo_body).strip()
    else:
        algo_body = float_notes(env, body).strip()
    return f"\n\n{head}\n\n{algo_body}\n\n"


doc = replace_env(doc, ["figure*", "figure", "wrapfigure"], fig_handler)
def longtable_repeats(tab, num):
    """[(words, whether its first head prints them too)] of the head and foot LaTeX prints on every page a longtable
    runs over."""
    end = {k: m.start() for k in ("firsthead", "head", "foot") if (m := re.search(rf"\\end{k}\b", tab))}
    parts = [tab[end.get("firsthead", 0):end["head"]]] if "head" in end else []
    if "foot" in end and "\\endlastfoot" in tab:
        parts.append(tab[max(v for k, v in end.items() if k != "foot") if len(end) > 1 else 0:end["foot"]])

    def words(p):
        p = re.sub(r"\\caption\s*(?:\[[^\]]*\])?\s*(?=\{)", lambda m: f"Table {num} ", p)
        p = p.replace("\\tablename", "Table").replace("\\thetable", str(num))
        p = re.sub(r"\\end(?:first)?head\b|\\label\{[^}]*\}|\\multicolumn\s*\{[^}]*\}\s*\{[^}]*\}|\\(?:hline|toprule|midrule|bottomrule)\b"
                   r"|\\(?:cline|cmidrule)(?:\([^)]*\))?\{[^}]*\}", " ", p)
        cells = [cell_to_text(c) for c in re.split(r"\\\\(?:\*?\s*\[[^\]]*\])?|(?<!\\)&", p)]
        return " ".join(" ".join(cells).split())

    first = words(tab[:end.get("firsthead", end.get("head", 0))])
    return [[w, w in first] for w in map(words, parts) if w]


def longtable_handler(env, body):
    """Standalone \\begin{longtable}[pos]{colspec}...\\end{longtable} (not wrapped in \\begin{table})."""
    i = 0
    while body[i:].lstrip().startswith("["):
        i = body.index("]", i) + 1
    spec, i = find_group(body, body.index("{", i))
    tab = body[i:]
    whole_tab = tab
    # drop continuation header (\endfirsthead ... \endhead) and repeated footers (\endfoot ... \endlastfoot)
    first_head = None
    if "\\endfirsthead" in tab and "\\endhead" in tab:
        a = tab.index("\\endfirsthead")
        b = tab.index("\\endhead", a) + len("\\endhead")
        first_head, tab = tab[:a], tab[:a] + "\n" + tab[b:]
    elif "\\endhead" in tab:
        tab = tab.replace("\\endhead", "")
    if "\\endfoot" in tab and "\\endlastfoot" in tab:
        a = tab.index("\\endfoot")
        b = tab.index("\\endlastfoot", a) + len("\\endlastfoot")
        tab = tab[:a] + "\n" + tab[b:]
    else:
        tab = tab.replace("\\endfoot", "").replace("\\endlastfoot", "")
    # extract caption and label from the longtable header (usually before \toprule)
    caps = caption_label(first_head if first_head is not None else tab)
    cap, lab = (caps[0][0], caps[0][1]) if caps else (None, None)
    # strip \caption[...]{...}, \label{...}, and the trailing \\ on the caption row from the tabular rows
    def _strip_lt_caption(s):
        while (cm := re.search(r"\\caption\*?\s*(?:\[(?:[^\[\]]|\[[^\]]*\])*\])?\s*\{", s)):
            _, end_c = find_group(s, cm.end() - 1)
            tail = re.match(r"\s*(?:\\label\{[^}]*\}\s*)*(?:\\\\(?:\*?\s*\[[^\]]*\])?)?", s[end_c:])
            s = s[:cm.start()] + "\n" + s[end_c + (tail.end() if tail else 0):]
        return re.sub(r"\\label\{[^}]*\}", "", s)
    tab = _strip_lt_caption(tab)
    num = float_number("table", cap, lab)
    tid = float_id("table", num)
    manifest["tables"].append({"id": tid, "number": num, "part": None, "label": lab,
                               "caption": cell_to_text(cap) if cap else "", "col_spec": spec,
                               "tabular": tab, "page": labels.get(lab, {}).get("page") if lab else None,
                               "printed_again": longtable_repeats(whole_tab, num)})
    return f"\n\nZZTABLE{tid}ZZ\n\n"


doc = replace_env(doc, ["table*", "table", "wraptable", "sidewaystable*", "sidewaystable"], table_handler)
doc = replace_env(doc, ["longtable"], longtable_handler)
doc = re.sub(r"\\zzfloats\{[^{}]*\}", "", doc)
doc = extract_captionof_tables(doc)
doc = replace_env(doc, [e for e in ("algorithm*", "algorithm") if e not in theorems], algorithm_handler)          # \\newtheorem{algorithm}{Algorithm} is a theorem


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


def display_brackets(d):
    """\\[ ... \\] is an unnumbered display like equation*; inside a footnote it stays inline math."""
    out, pos = [], 0
    for fm in re.finditer(r"\\footnote\s*\{", d):
        if fm.start() < pos:
            continue
        try:
            note, end = find_group(d, fm.end() - 1)
        except ValueError:
            continue
        note = re.sub(r"(?<!\\)\\\[(.*?)(?<!\\)\\\]", lambda m: " $" + m.group(1).strip() + "$ ", note, flags=re.S)
        out.append(d[pos:fm.end() - 1] + "{" + note + "}")
        pos = end
    d = "".join(out) + d[pos:]
    return re.sub(r"(?<!\\)\\\[(.*?)(?<!\\)\\\]", lambda m: "\\begin{equation*}" + m.group(1) + "\\end{equation*}", d, flags=re.S)


doc = display_brackets(doc)


def words_between_rows(d):
    """\\intertext{and} between two rows of align: the rows before it, the words, and the rows after it."""
    while (m := re.search(r"\\(?:short)?intertext\s*\{", d)):
        words, end = find_group(d, m.end() - 1)
        env = next((b for b in reversed(list(re.finditer(r"\\begin\{((?:align|alignat|gather|flalign|equation|eqnarray)\*?)\}(?:\{\d+\})?", d[:m.start()])))
                    if d.find(f"\\end{{{b.group(1)}}}", b.end(), m.start()) < 0), None)
        if env is None:
            d = d[:m.start()] + words + d[end:]
            continue
        before = re.sub(r"(?:\\\\(?:\[[^\]]*\])?|\s)+$", "", d[:m.start()])
        after = d[end:]
        d = before + f"\\end{{{env.group(1)}}}\n\n{words}\n\n{env.group(0)}" + after
    return d


doc = words_between_rows(doc)
doc = replace_env(doc, DISPLAY_ENVS, eq_handler)
doc = replace_env(doc, ["promptbox"], prompt_handler)


def equation_numbers_as_printed():
    """The numbers of displayed equations in the order the page prints them, when there are as many as the LaTeX numbers and they are not the counted ones.
    A counter that a package or the paper steps in its own way is not in the .aux when the equation has no label."""
    ours = [n for e in manifest["equations"] for n in e["numbers"]]
    printed = [m.group(1) for l in _page_lines if (m := re.fullmatch(r"\(((?:[A-Z]{1,2}\.?)?\d+(?:\.\d+)*[a-z]?)\)", l))]
    if ours == printed or len(ours) != len(printed) or not ours or any("\\tag" in e["latex"] for e in manifest["equations"]):
        return
    at = iter(printed)
    for e in manifest["equations"]:
        e["numbers"] = [next(at) for _ in e["numbers"]]
        e["number"] = ", ".join(e["numbers"]) or None


equation_numbers_as_printed()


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
        lm = re.search(r"label=(\{(?:[^{}]|\{[^{}]*\})*\}|(?:[^,{}]|\{[^{}]*\})*)", opts)
        tmpl = lm.group(1).strip()
        tmpl = tmpl[1:-1] if tmpl.startswith("{") and tmpl.endswith("}") else tmpl
        shown = {"arabic": str, "alph": lambda k: chr(96 + k), "Alph": lambda k: chr(64 + k), "roman": roman, "Roman": lambda k: roman(k).upper()}
        start = int(s.group(1)) if (s := re.search(r"start=(\d+)", opts)) else 1
        e = doc.index("\\end{enumerate}", m.end())
        body = doc[m.end():e]
        parts = re.split(r"\\item\b", body)
        new = parts[0] + "".join(f"\\item {re.sub(r'.(arabic|alph|Alph|roman|Roman)[*]', lambda c: shown[c.group(1)](k), tmpl)} {p}" for k, p in enumerate(parts[1:], start))
        out.append(doc[pos:m.start()] + "\\begin{itemize}" + new + "\\end{itemize}")
        pos = e + len("\\end{enumerate}")


def lists_in_lists(doc):
    """LaTeX counts a list inside a numbered list with letters, (a) and (b), and one inside that with i. and ii. The marks are written out as the page prints them."""
    begins = re.compile(r"\\(begin|end)\{enumerate\}")
    styles = {2: ("(a)", "a)", "a."), 3: ("i.", "(i)", "i)")}
    seen = {d: next((s for s in all_ if any(l.startswith(s + " ") for l in _page_lines) and any(l.startswith(s.replace("a", "b").replace("i", "ii") + " ") for l in _page_lines)), None)
            for d, all_ in styles.items()}
    while True:                 # the innermost first: the depth of the others stays right
        open_, inner = [], []
        for m in begins.finditer(doc):
            if m.group(1) == "begin":
                open_.append(m)
            elif open_:
                b = open_.pop()
                if len(open_) + 1 in styles and seen[len(open_) + 1] and not doc[b.end():].lstrip().startswith("["):
                    inner.append((len(open_) + 1, b.start(), b.end(), m.start(), m.end()))
        if not inner:
            return doc
        depth, b0, b1, e0, e1 = max(inner)
        body, n, at, out, level = doc[b1:e0], 0, 0, [], 0
        for m in re.finditer(r"\\(begin|end)\{(?:enumerate|itemize|description|compactitem|compactenum)\}|\\item(?![A-Za-z])[ \t]*(\[)?", body):
            if m.group(1):
                level += 1 if m.group(1) == "begin" else -1
            elif level == 0 and not m.group(2):
                n += 1
                mark = seen[depth].replace("a", chr(96 + n)) if depth == 2 else seen[depth].replace("i", _roman(n))
                out.append(body[at:m.start()] + f"\\item {mark} ")
                at = m.end()
        doc = doc[:b0] + "\\begin{itemize}" + "".join(out) + body[at:] + "\\end{itemize}" + doc[e1:]


def enumerate_styles(doc):
    """The enumerate package's \\begin{enumerate}[(i)]: the option shows the label of the first item, with 1, i, I, a or A for the count."""
    count = {"1": str, "i": _roman, "I": lambda k: _roman(k).upper(), "a": lambda k: chr(96 + k), "A": lambda k: chr(64 + k)}
    pos = 0
    while (m := re.compile(r"\\begin\{enumerate\}\s*\[((?:[^\[\]=]|\{[^{}]*\})*)\]").search(doc, pos)):
        style = m.group(1)
        t = re.search(r"(?<![A-Za-z\\])([1iIaA])(?![A-Za-z])", re.sub(r"\{[^{}]*\}|\\[A-Za-z]+", lambda x: "#" * len(x.group()), style))
        end = env_end(doc, m.end(), "enumerate")
        if not t or t.group(1) == "1" and style.strip() in ("1.", "1"):
            pos = m.end()
            continue
        body, inner = doc[m.end():end], re.sub(r"\\begin\{(enumerate|itemize|description)\}.*?\\end\{\1\}", lambda x: " " * len(x.group(0)), doc[m.end():end], flags=re.S)
        out, last = [], 0
        for k, it in enumerate([x for x in re.finditer(r"\\item(?![A-Za-z])(\s*\[)?", inner)], 1):
            if not it.group(1):
                out.append(body[last:it.end()] + f"[{style[:t.start(1)]}{count[t.group(1)](k)}{style[t.end(1):]}]")
                last = it.end()
        doc = doc[:m.start()] + "\\begin{enumerate}" + "".join(out) + body[last:] + doc[end:]
        pos = m.start() + 10
    return doc




def _roman(n):
    out = ""
    for v, s in ((10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + s, n - v
    return out


LABELENUMI_RX = re.compile(r"\\renewcommand\{?\\labelenumi\}?\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}")
# a preamble \renewcommand{\labelenumi} sets the labels of every first-level enumerate
_pre_lab = LABELENUMI_RX.search(tex.split("\\begin{document}", 1)[0])
PREAMBLE_LABELENUMI = _pre_lab.group(0) if _pre_lab else ""


def itemize_labels(doc):
    """\\item[(i)] in an itemize list: pandoc drops the label, which the page prints in place of the bullet."""
    pos = 0
    while (m := re.compile(r"\\begin\{itemize\}").search(doc, pos)):
        try:
            end = env_end(doc, m.end(), "itemize")
        except ValueError:
            break
        body = doc[m.end():end]
        flat = re.sub(r"\\begin\{(enumerate|itemize|description)\}.*?\\end\{\1\}", lambda x: " " * len(x.group(0)), body, flags=re.S)
        for it in reversed(list(re.finditer(r"\\item\s*\[((?:[^\[\]{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\]", flat))):
            label = it.group(1).strip()
            body = body[:it.start()] + "\\item " + ("" if label in ("", "$\\bullet$", "--", "-", "\\textbullet", "$-$") else label + " ") + body[it.end():]
        doc = doc[:m.end()] + body + doc[end:]
        pos = m.end()
    return doc


def explicit_items(doc):
    """An enumerate whose labels the paper sets (\\renewcommand{\\labelenumi}{(\\roman{enumi})}, or \\item[x])
    -> itemize with the labels written out; pandoc would renumber them 1, 2, 3."""
    out, pos = [], 0
    while (m := re.search(r"\\begin\{enumerate\}", doc[pos:])):
        s = pos + m.start()
        e = env_end(doc, s + len(m.group(0)), "enumerate")
        body = doc[s + len(m.group(0)):e]
        inner = re.sub(r"\\begin\{(enumerate|itemize)\}.*?\\end\{\1\}", lambda x: " " * len(x.group(0)), body, flags=re.S)
        lab = LABELENUMI_RX.search(inner) or (PREAMBLE_LABELENUMI and LABELENUMI_RX.search(PREAMBLE_LABELENUMI))
        if not lab and not re.search(r"\\item\s*\[", inner):
            out.append(doc[pos:s + len(m.group(0))])
            pos = s + len(m.group(0))
            continue
        if lab and lab.string is inner:
            body = body[:lab.start()] + " " * (lab.end() - lab.start()) + body[lab.end():]
            inner = inner[:lab.start()] + " " * (lab.end() - lab.start()) + inner[lab.end():]
        cuts = [im.start() for im in re.finditer(r"\\item\b", inner)]
        parts = [body[:cuts[0]] if cuts else body] + [body[a:b] for a, b in zip(cuts, cuts[1:] + [len(body)])]
        items = []
        for k, p in enumerate(parts[1:], 1):
            p = p[len("\\item"):]
            om = re.match(r"\s*\[([^\]]*)\]", p)
            if om:
                label, p = om.group(1), p[om.end():]
            elif lab:
                label = (lab.group(1).replace("\\roman{enumi}", _roman(k)).replace("\\Roman{enumi}", _roman(k).upper())
                         .replace("\\arabic{enumi}", str(k)).replace("\\alph{enumi}", chr(96 + k)))
            else:
                label = f"{k}."
            items.append(f"\\item {label} {p}")
        out.append(doc[pos:s] + "\\begin{itemize}" + parts[0] + "".join(items) + "\\end{itemize}")
        pos = e + len("\\end{enumerate}")
    return "".join(out) + doc[pos:]


doc = itemize_labels(explicit_items(enumerate_styles(relabel_enumerate(lists_in_lists(doc)))))
doc = re.sub(r"\\begin\{(enumerate|itemize|description)\}\s*\[[^\]]*\]", r"\\begin{\1}", doc)
doc = re.sub(r"\\renewcommand\s*\{?\\label(?:enum|item)i{1,4}\}?\s*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}", "", doc)

# ---------- section numbering (verified against aux) ----------
_heading_from = [0]


def heading_number(title, num):
    """The number the page prints before a heading (IV., C., A.1, Appendix B), or None when the heading is not found on a line of its own. IEEE and other
    classes print other numbers than the ones that references to the section give. Headings are looked up in their order."""
    want = _letters(cell_to_text(title, bold_markdown=False))
    if len(want) < 4 or any(_letters(l) == _letters(num) + want for l in _page_lines):       # it prints the counted one
        return None
    depth = lambda n: (n.count("."), bool(re.search(r"[A-Z]", n)))
    for k in range(_heading_from[0], len(_page_lines)):
        # the number can stand on a line of its own, and a long heading runs over two or three
        for a, b in ((k, k + 1), (k, k + 2), (k, k + 3)):
            line = " ".join(_page_lines[a:b])
            m = re.match(r"((?:Appendix|APPENDIX)(?:\s+[A-Z])?|[IVXL]+\.?|[A-Z]\.?|(?:[A-Z]\.|\d+\.)*(?:\d+|[A-Z])\.?|\d+\))[\s:.—–-]+(\S.*)$", line)
            if m and _letters(m.group(2)) == want:
                said = m.group(1).rstrip(".")
                if re.fullmatch(r"\d+", said) and depth(num) != (0, False):      # a page number above the heading
                    continue
                _heading_from[0] = k + 1
                sep = line[m.end(1):m.start(2)].strip()[:1] if said.lower().startswith("app") else ""
                return said + (sep if sep in (":", ".") else "")
    return None


counters, appendix = [0, 0, 0], False
# the numbers LaTeX printed, in order, from the contents entries in the .aux (revtex prints I, II, A, B)
TOC = [e for e in re.findall(r"\\contentsline\s*\{(section|subsection|subsubsection)\}\s*\{\s*\\numberline\s*\{([^{}]*)\}", aux)
       if e[1].strip()]     # revtex writes \numberline{} for starred sections
_numbered = re.findall(r"\\(section|subsection|subsubsection)\{", doc)
if [lv for lv, _ in TOC] != _numbered:
    TOC = []        # \addcontentsline entries or a different depth: keep the computed numbers
APPENDIX_WORD = _CLASS.startswith("revtex") or _CLASS in ("aa", "amsart", "amsproc", "amsbook")     # "Appendix A: Title"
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
        if TOC:
            num = TOC.pop(0)[1].replace("\\,", "").strip()
        lab = re.match(r"\s*\\label\{([^}]*)\}", doc[end:])
        aux_num = labels.get(lab.group(1), {}).get("number", "").replace("\\,", "") if lab else ""
        if aux_num and not aux_num.endswith(num):     # revtex refers to subsection B of III as "III B"
            print(f"WARNING section numbering mismatch {lab.group(1)}: computed {num}, aux {aux_num}")
        said = heading_number(title, num)
        if said and said != num:
            num = said
            if num.lower().startswith("appendix"):
                out.append(f"\\{m.group(1)}*{{{num.capitalize() if num.isupper() and ' ' not in num else 'Appendix' + num[8:]} {title}}}")
                pos = end
                continue
        if appendix and level == 0 and APPENDIX_WORD:
            out.append(f"\\{m.group(1)}*{{Appendix {num}: {title}}}")
        else:
            out.append(f"\\{m.group(1)}*{{{num} {title}}}")
    pos = end
out.append(doc[pos:])
doc = "".join(out)

def footnote_texts(d):
    """\\footnotetext, which pandoc drops: its text goes to the \\footnotemark before it, or stays a note where it stands. Notes of the title
    block are published there."""
    while (m := re.search(r"\\footnotetext\s*(?:\[[^\]]*\])?\s*\{", d)):
        note, end = find_group(d, m.end() - 1)
        in_title = " ".join(cell_to_text(note, bold_markdown=False).split()) in " ".join(front.get("thanks") or [])
        before = [x for x in re.finditer(r"\\footnotemark(?![A-Za-z])\s*(?:\[[^\]]*\])?", d[:m.start()])]
        d = d[:m.start()] + ("" if in_title or before else f"\\footnote{{{note}}}") + d[end:]
        if before and not in_title:
            d = d[:before[0].start()] + f"\\footnote{{{note}}}" + d[before[0].end():]
    return re.sub(r"\\footnotemark(?![A-Za-z])\s*(?:\[[^\]]*\])?", "", d)


def boxes_and_rules(d):
    """TeX's own boxes and rules, which pandoc cannot read: a box keeps its content, and a frame of rules without a word (\\qed, \\square of older
    papers) is a square."""
    d = re.sub(r"\\[hv]rule(?![A-Za-z])(?:\s*(?:height|width|depth)\s*-?[\d.]+\s*\\?[A-Za-z]+)*", "\\\\ZZRULE ", d)
    pat = re.compile(r"\\(?:vbox|vtop|vcenter|hbox)(?![A-Za-z])\s*(?:(?:to|spread)\s*-?[\d.]*\s*\\?[A-Za-z]+\s*)?(?=\{)")
    pos = 0
    while (m := pat.search(d, pos)):
        try:
            inner, end = find_group(d, m.end())
        except ValueError:
            pos = m.end()
            continue
        words = re.sub(r"\\[A-Za-z]+(?:\s*\{[\d.]+\s*[a-z]{2}\})?|[^A-Za-z0-9]", "", inner)
        square = "\\ZZRULE" in inner and not words
        d = d[:m.start()] + ("□" if square else "{" + inner + "}") + d[end:]
        pos = m.start()
    return d.replace("\\ZZRULE ", "")


def styles_around_blocks(d):
    """\\emph{... \\begin{itemize} ...}: a style command around whole paragraphs or lists, which pandoc cannot read. The text stays, the style goes."""
    pos, pat = 0, re.compile(r"\\(?:emph|textit|textbf|textsl|textrm|textsf|textsc|underline)\s*(?=\{)")
    while (m := pat.search(d, pos)):
        try:
            inner, end = find_group(d, m.end())
        except ValueError:
            pos = m.end()
            continue
        if re.search(r"\\begin\s*\{|\\item(?![A-Za-z])|\n\s*\n|ZZ(?:FIGURE|TABLE|EQUATION)", inner):
            d = d[:m.start()] + inner + d[end:]
            pos = m.start()
        else:
            pos = m.end()
    return d


def groups_around_blocks(d):
    """A pair of braces around whole paragraphs, sections or figures ({\\color{blue} ...}), which pandoc would run together into one paragraph: the text stays."""
    opened, cut = [], []
    for m in re.finditer(r"\\.|[{}]", d, re.S):
        if m.group(0) == "{":
            before = d[max(0, m.start() - 60):m.start()].rstrip(" \t")
            opened.append((m.start(), not re.search(r"\\[A-Za-z@]+\*?$|[\]}^_=]$|\\.$", before)))
        elif m.group(0) == "}" and opened:
            a, bare = opened.pop()
            inner = d[a + 1:m.start()]
            if bare and re.search(r"\n\s*\n|\\(?:sub)*section\*?\s*\{|ZZ(?:FIGURE|TABLE|EQUATION)", inner):
                style = re.match(r"(?:\s*\\(?:it|bf|em|sl|sc|tt|sf|rm|itshape|bfseries|slshape|scshape|ttfamily|sffamily|rmfamily|color\s*\{[^{}]*\})(?![A-Za-z]))*", inner)
                cut += [(a, a + 1 + style.end()), (m.start(), m.end())]
    cut += [(a, a + 1) for a, bare in opened if bare]           # never closed: LaTeX only warns
    for a, b in sorted(cut, reverse=True):
        d = d[:a] + d[b:]
    return d


def unknown_commands(d):
    """Commands that pandoc has no rule for, which it would drop with their arguments. An argument that the PDF prints right there, after the words
    before the command, stays; the others go (a colour, a length). Nothing is added that the page does not print."""
    cp = subprocess.run(["pandoc", "--sandbox", "-f", "latex+raw_tex", "-t", "json"], input=d, capture_output=True, text=True)
    if cp.returncode:
        return d
    raw = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("t") in ("RawInline", "RawBlock") and x["c"][0] == "latex" and "{" in x["c"][1]:
                raw.append(x["c"][1].strip())
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(json.loads(cp.stdout))
    own_lines = {x for l in _page_lines if len(x := _letters(l)) >= 4}          # a heading with a command of its own
    pos, in_title = 0, _letters(" ".join(x for v in front.values() for x in ([v] if isinstance(v, str) else v)))     # published there
    for r in raw:
        at = d.find(r, pos)
        if at < 0:
            continue
        out, i = [], 0            # pandoc hands over several commands in a row as one piece
        while i < len(r):
            m = re.compile(r"\\([A-Za-z@]+)\*?").match(r, i)
            if not m:
                out.append(r[i])
                i += 1
                continue
            name, k, args = m.group(1), m.end(), []
            if name in ("begin", "end", "newcommand", "renewcommand", "def", "let"):
                out.append(r[i:])
                break
            while (o := re.compile(r"\s*(?:\[[^\]]*\]\s*)*(?=\{)").match(r, k)):
                try:
                    a, k = find_group(r, o.end())
                except ValueError:
                    break
                args.append(a)
            if name in NO_PRINT:                  # taken out with its own arguments only: pandoc would drop the group after them too
                i = skip_args(r, m.end(), NO_PRINT[name])
                continue
            if name in DROP_ARGS or name in DROP_NOARG or not args:
                keep = None                       # pandoc drops it, and that is right
            elif name in PRINTS_LAST:
                keep = args[-1:]
            else:
                before = d[max(0, at - 160):at] + "".join(out)
                before = _letters(cell_to_text(re.sub(r"\\[A-Za-z]+\*?", " ", before).replace("{", " ").replace("}", " "), bold_markdown=False))[-12:]
                said = lambda a: _letters(cell_to_text(a, bold_markdown=False)) if a.count("$") % 2 == 0 else ""
                keep = [a for a in args if said(a) and printed_letters().count(said(a)) > in_title.count(said(a)) and (
                    (before + said(a)) in printed_letters() or len(said(a)) >= 25 and said(a) in printed_letters() or said(a) in own_lines)]
            out.append(" ".join("{" + a + "}" for a in keep) if keep else "" if args else r[i:k])
            i = k
        new = "".join(out)
        d, pos = d[:at] + new + d[at + len(r):], at + len(new)
    return d


def _codes(t):
    """Elsevier's lists: \\sep between the entries, and the codes of a classification after \\MSC[2020] or \\PACS."""
    t = re.sub(r"\s*\\(MSC|PACS|JEL)(?![A-Za-z])\s*(?:\[([^\]]*)\])?\s*", lambda m: f"\n\n{m.group(2) + ' ' if m.group(2) else ''}{m.group(1)}: ", t.strip())
    return re.sub(r"\s*\\sep(?![A-Za-z])\s*", ", ", t)


def keyword_lists(d):
    """An environment for keywords, with the label its class prints before them (Keywords, Key words, Index Terms), taken from the PDF."""
    def one(m):
        lab = re.search(r"(?im)^\W*(key\s?words(?:\s+and\s+phrases)?|index\s+terms)\b\s*([:.—–-]*)", printed_text())
        return "\n\n" + (f"\\textbf{{{' '.join(lab.group(1).split())}{lab.group(2)}}} " if lab else "") + _codes(m.group(2)) + "\n\n"
    d = re.sub(r"\\begin\{(AMS|AM|MSC|MSCcodes|subclass)\}(.*?)\\end\{\1\}", lambda m: "\n\n" + (f"\\textbf{{{' '.join(s.group(1).split())}}} " if (
        s := re.search(r"(?im)^\W*((?:(?:19|20)\d\d\s+)?(?:AMS|Mathematics|MSC)\s*(?:subject)?\s*(?:classifications?|codes?)\W?)", printed_text())) else "") + m.group(2).strip() + "\n\n", d, flags=re.S)
    return re.sub(r"\\begin\{(keywords?|IEEEkeywords)\}(.*?)\\end\{\1\}", one, d, flags=re.S)


def listing_escapes(d):
    """LaTeX inside a listing, between the marks that escapeinside or escapechar sets: its text, not its commands."""
    m = re.search(r"escapeinside\s*=\s*(?:\{\{?([^{}]+)\}?\s*\{([^{}]+)\}\}?|\{?([^\s{},])([^\s{},])\}?)|escapechar\s*=\s*\{?([^\s{},])\}?", tex)
    if not m:
        return d
    a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4)) if m.group(3) else (m.group(5), m.group(5))
    inside = re.compile(re.escape(a) + r"(.*?)" + re.escape(b))
    plain = lambda c: re.sub(r"(?<=\S)  +", " ", cell_to_text(c.group(1), bold_markdown=False))
    return re.sub(r"(\\begin\{lstlisting\}(?:\[[^\]]*\])?)(.*?)(\\end\{lstlisting\})", lambda e: e.group(1) + inside.sub(plain, e.group(2)) + e.group(3), d, flags=re.S)


doc = listing_escapes(keyword_lists(footnote_texts(doc)))
doc = re.sub(r"\\label\{[^}]*\}", "", doc)
doc = re.sub(r"\\noindent\s*\$\\bullet\$\s*", "\n\nZZBULLETZZ ", doc)
doc = re.sub(r"\\noindent\s*", "", doc)
# spacing and page-break commands print nothing, but pandoc drops the brace group that follows them
# (\smallskip{\sf Case 1:} loses "Case 1:")
doc = re.sub(r"\\(?:small|med|big)(?:skip|break)(?![A-Za-z])|\\(?:goodbreak|filbreak|clearpage|newpage|pagebreak|indent|centering|raggedleft)"
             r"(?![A-Za-z])(?:\[\d\]|\[[^\]]*\])?[ \t]*", "", doc)
# ~ is a space, but not in code or an address: EC & ~B, example.org/~ada
doc = re.sub(r"(\\begin\{(" + VERBATIM[3:-1] + r")\*?\}.*?\\end\{\2\*?\}|\\(?:url|nolinkurl|path|href)\s*\{[^{}]*\}|\\(?:verb|lstinline)\*?(?:\[[^\]]*\])?([^\w\s*{\[])[^\n]*?\3)|~",
             lambda m: m.group(1) or " ", doc, flags=re.S)
doc = GLUE.sub(lambda m: "\n\n" if m.group(1) == "vskip" else " " if m.group(1) == "hskip" else "", doc)
doc = groups_around_blocks(styles_around_blocks(boxes_and_rules(doc)))
for _ in range(3):              # what is kept can hold such a command itself
    _before, doc = doc, unknown_commands(doc)
    if doc == _before:
        break

if (_notes := first_page_notes(doc)):
    front["page_notes"] = _notes
# a second address of an author is a note, on page 2 when the title page is full
for m in re.finditer(r"\\altaffiliation\s*(?:\[[^\]]*\])?\s*(?=\{)", tex):
    _t = " ".join(cell_to_text(_group(tex, m.end())[0], bold_markdown=False).split())
    if len(_letters(_t)) >= 8 and _letters(_t) in printed_letters() and _letters(_t) not in _letters(" ".join(x for v in front.values() for x in ([v] if isinstance(v, str) else v))):
        front.setdefault("thanks", []).append(_t)



def without_the_text(lines):
    """These lines of page 1 without those that the text or the list of references has too: some papers write their title page as text, and a permission above the title is a sentence of the text. A line
    goes only when paper.md has it below as often as the PDF prints it, so nothing is lost, and what the page prints twice stays twice."""
    signs = (_letters, lambda t: re.sub(r"[^a-z]", "", _letters(t)))          # also without digits: a mark behind a name is a command in the LaTeX
    plain, k, bare = lambda t: re.sub(r"\\[A-Za-z@]+\*?", " ", t), 0, ""
    while m := re.compile(r"\\(?:footnote|thanks|footnotetext)\s*(?:\[[^\]]*\])?\s*(?=\{)").search(doc, k):          # names that carry a note
        try:
            end = find_group(doc, m.end())[1]
        except ValueError:
            break
        bare, k = bare + doc[k:m.start()], end
    references = " | ".join(str(x) for b in bib for x in b.get("printed") or [])
    below, printed = [plain(doc) + " " + references, plain(bare + doc[k:]) + " " + references], printed_text()
    known = [([only(b) for b in below], only(printed), only) for only in signs]
    return [t for t in lines if not any(len(w := only(t)) >= 4 and max(b.count(w) for b in bodies) >= all_printed.count(w) > 0 for bodies, all_printed, only in known)]


def addresses_after_references():
    """AMS classes can print the authors' addresses after the bibliography. Require
    the address in the source as well as the page. A figure can follow the list too."""
    if not bib or "ZZREFERENCESZZ" not in doc or not (P / "raw/paper.pdf").is_file():
        return []
    addresses = []
    for m in re.finditer(r"\\(?:address|curraddr|email|urladdr)\s*(?:\[([^\]]*)\]\s*)?(?=\{)", tex):
        address, _ = _group(tex, m.end())
        addresses.append(cell_to_text(_title_tex(address.replace("\\\\", " ")), bold_markdown=False))
        if m[1]:
            addresses.append(cell_to_text(m[1], bold_markdown=False) + " " + addresses[-1])
    if not addresses:
        return []
    from pdftext import compose_accents, text_dict
    import pymupdf
    pdf = pymupdf.open(P / "raw/paper.pdf")
    in_bib = _letters(" ".join(" ".join(b["printed"]) for b in bib))
    last, seen = {}, False
    for pno in range(max(0, len(pdf) - 2), len(pdf)):
        for block in text_dict(pdf[pno])["blocks"]:
            for line in block.get("lines", []):
                sp = line["spans"]
                if not sp or abs(line.get("dir", (1, 0))[1]) > 0.1:
                    continue
                raised = len(sp) > 1 and re.fullmatch(r"\d{1,2}", sp[0]["text"].strip()) and sp[0]["size"] < 0.85 * sp[1]["size"]
                first = sp[0]["text"].strip().translate(SUPERSCRIPT) if raised else sp[0]["text"]
                t = compose_accents(" ".join((first + "".join(s["text"] for s in sp[1:])).split()))
                ref = _letters(re.sub(r"^\[\d+\]\s*", "", t))
                if len(ref) >= 8 and ref in in_bib:
                    seen, last = True, {}
                elif seen and pno and t:
                    last.setdefault(pno + 1, []).append(t)
    return [{"page": page, "lines": kept} for page, lines in last.items()
            if (matched := address_lines(lines, addresses)) and (kept := without_the_text(matched))]


def typed_title(body):
    """Promote just the opening group that matches the printed heading. Later lines,
    including a second centered line absent from the metadata, belong to the source."""
    opening, _, _ = body.partition("ZZABSTRACTZZ")
    group = re.match(r"\s*(?:\\begin\{flushright\}(.*?)\\end\{flushright\}\s*)?\\(begin\{center\}|centerline)\s*(?=\{)", opening, re.S)
    if not group or front.get("source") != "pdf" or not front.get("title"):
        return body
    try:
        raw, end = find_group(opening, group.end())
    except ValueError:
        return body
    if re.search(r"\\(?:footnote|thanks|footnotemark|label)\b", opening[:end]):
        return body
    plain = lambda t: title_text(cell_to_text(_title_tex(t), bold_markdown=False))
    heading = plain(raw.replace("\\\\", " "))
    before = [s for line in (group[1] or "").split("\\\\") if (s := plain(line))]
    printed = title_text(front["source_text"])
    start = " ".join([*before, heading])
    if heading != title_text(front["title"]) or not (printed + " ").startswith(start + " "):
        return body
    front["title_from_body"] = True
    if before:
        front["before_title"] = before
    if group[2] == "centerline":
        return body[end:]
    return "\\begin{center}\n" + re.sub(r"^\s*\\\\(?:\[[^\]]*\])?", "", body[end:])


if front.get("source") == "pdf" and front.get("author"):
    front["author"] = without_the_text(front["author"])
if front.get("page_notes"):
    front["page_notes"] = without_the_text(front["page_notes"])
# a note of the text that views.venue_lines() takes for a line of the class, because it says "published"
if (_margin := venue_lines(P / "raw/paper.pdf") if (P / "raw/paper.pdf").is_file() else []) and (_ours := [t for t in _margin if t not in without_the_text([t])]):
    front["margin_in_the_text"] = _ours
if _addresses := addresses_after_references():
    manifest["addresses_after_references"] = _addresses
if typed_opening:
    manifest["abstract_in_body"] = True
    if not (P / "agent/header.md").is_file():
        doc = typed_title(doc)
(WORK / "body.tex").write_text(doc)
if figure_file_problems:
    manifest["figure_file_problems"] = [f"{name}: {', '.join(files)}" for name, files in figure_file_problems.items()]
    print("WARNING figure files that were not used:", "; ".join(manifest["figure_file_problems"]))
if _unsure:
    manifest["labels_without_page"] = _no_page
# a label right after \\end{figure} or right before the figure is no label in it, but its page was given or refused by the caption of the figure. Two figures can be printed with
# one number, so the figure of the source and the float that LaTeX made of it are matched by their order and captions, not by the number alone
for _kind, _list in (("figure", manifest["figures"]), ("table", manifest["tables"])):
    _own = [x for x in _list if x.get("number") and not x.get("parent") and not x.get("part")]
    _made = {f: [c for c in captions if c["names"][1] == _kind] for f, captions in _floats.items()}
    for _obj, _float in zip(_own, same_float([(x["number"], x.get("caption") or "") for x in _own], _made)):
        _names = [k for k, place in _placed.items() if len(near := place.get("next_to", ())) == 1 and near[0] in ([_float] if isinstance(_float, str) else _float)]
        if _obj.get("label") or not _names:
            continue
        if isinstance(_float, str):
            _obj["label_beside"], _obj["page"] = _names[0], _obj.get("page") or next((labels[k]["page"] for k in _names if labels[k]["page"]), None)
        else:                                                       # nobody can tell which of these floats it is
            _obj["labels_nearby"] = _names
# Only after the label checks, and only from the published PDF. Leave refused labels alone.
if any(f.get("preview_angles") for f in manifest["figures"]) and (P / "raw/paper.pdf").is_file():
    import pymupdf
    with pymupdf.open(P / "raw/paper.pdf") as _original:
        _found = turned_figure_pages(manifest["figures"], (p.get_text() for p in _original))
    for _fig in manifest["figures"]:
        if _fig["id"] in _found:
            _fig["page"] = _found[_fig["id"]]
if _built.get("missing_from_tex"):
    manifest["missing_from_tex"] = _built["missing_from_tex"]
if _built.get("latex_error"):
    manifest["latex_error"] = _built["latex_error"]
if _built.get("pstricks"):
    manifest["pstricks"] = _built["pstricks"]
if _built.get("missing_figures"):
    manifest["missing_figures"] = _built["missing_figures"]
(WORK / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
print(f"main={main_name} citation_style={style} figures={len(manifest['figures'])} tables={len(manifest['tables'])} "
      f"equations={len(manifest['equations'])} prompts={len(manifest['prompts'])} citations={len(cites)} bib={len(bib)} "
      f"comments={len(comments)} labels={len(labels)}")
unres = re.findall(r"UNRESOLVED CITATION \S+|\?\?", doc)
print("unresolved:", unres)
