"""Convert LaTeX math (and small bits of LaTeX text) into readable Unicode plain text.

Designed for inline math and table cells. Output keeps `_`/`^` for sub/superscripts,
dropping braces when the argument is a single token, e.g. `y_v^(b)`, `y_{i,q}`.
"""
import re, unicodedata

SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "ell": "ℓ",
    "ldots": "…", "dots": "…", "cdots": "⋯", "cdot": "·", "times": "×", "in": "∈",
    "notin": "∉", "subseteq": "⊆", "subset": "⊂", "cup": "∪", "cap": "∩", "leq": "≤",
    "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "approx": "≈", "sim": "~", "infty": "∞", "emptyset": "∅", "varnothing": "∅", "dag": "†", "dagger": "†", "ddag": "‡", "ddagger": "‡",
    "rightarrow": "→", "to": "→", "leftarrow": "←", "Rightarrow": "⇒", "mapsto": "↦",
    "sum": "Σ", "prod": "Π", "dagger": "†", "star": "⋆", "top": "⊤", "bullet": "•", "pm": "±",
    "log": "log", "exp": "exp", "max": "max", "min": "min", "arg": "arg", "lim": "lim",
    "quad": "   ", "qquad": "    ", ",": " ", ";": " ", ":": " ", "!": "", " ": " ",
    "{": "{", "}": "}", "%": "%", "_": "_", "&": "&", "#": "#", "$": "$",
    "left": "", "right": "", "bigl": "", "bigr": "", "Bigl": "", "Bigr": "", "big": "",
    "Big": "", "bigg": "", "Bigg": "", "biggl": "", "biggr": "", "Biggl": "", "Biggr": "",
    "nonumber": "", "displaystyle": "", "lbrace": "{", "rbrace": "}",
    "mid": "|", "vert": "|", "prime": "′", "partial": "∂", "nabla": "∇", "forall": "∀",
    "exists": "∃", "neg": "¬", "land": "∧", "lor": "∨", "propto": "∝",
    "succ": "≻", "prec": "≺", "succeq": "⪰", "preceq": "⪯",
    "langle": "⟨", "rangle": "⟩", "colon": ":", "|": "‖", "Vert": "‖", "lVert": "‖", "rVert": "‖",
    "lvert": "|", "rvert": "|",
}
STYLE_PASSTHRU = {"mathrm", "text", "textrm", "operatorname", "mathit", "textit", "mathsf",
                  "texttt", "textnormal", "mbox", "emph", "textsf", "boldsymbol", "bm", "textsc", "textup",
                  "hbox", "mathnormal", "textmd"}
BOLD = {"mathbf", "textbf"}
SCRIPT = {c: s for c, s in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
          "𝒜ℬ𝒞𝒟ℰℱ𝒢ℋℐ𝒥𝒦ℒℳ𝒩𝒪𝒫𝒬ℛ𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵")}
BB = {c: s for c, s in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "𝔸𝔹ℂ𝔻𝔼𝔽𝔾ℍ𝕀𝕁𝕂𝕃𝕄ℕ𝕆ℙℚℝ𝕊𝕋𝕌𝕍𝕎𝕏𝕐ℤ")}
BOLD_MAP = {c: chr(0x1D41A + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
BOLD_MAP.update({c: chr(0x1D400 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
ACCENT = {"bar": "\u0304", "overline": "\u0305", "hat": "\u0302", "widehat": "\u0302",
          "tilde": "\u0303", "widetilde": "\u0303", "vec": "\u20d7", "dot": "\u0307"}


TEXT_ACCENTS = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303", "=": "\u0304",
                ".": "\u0307", "c": "\u0327", "v": "\u030c", "H": "\u030b", "u": "\u0306", "r": "\u030a",
                "k": "\u0328"}
TEXT_LETTERS = {"i": "ı", "j": "ȷ", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "ss": "ß", "ae": "æ", "AE": "Æ",
                "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å"}
DROP_NOARG = {"small", "tiny", "scriptsize", "footnotesize", "normalsize", "large", "Large", "LARGE", "huge", "Huge",
              "xspace", "selectfont", "bf", "it", "rm", "tt", "sc", "sf", "em", "centering", "raggedright",
              "raggedleft", "arraybackslash", "hfill", "vfill", "noindent", "par", "relax", "protect", "null",
              "strut", "smallskip", "medskip", "bigskip", "newline", "linebreak", "allowbreak", "nobreak", "unboldmath"}
DROP_ARGS = {"vspace": 1, "hspace": 1, "vskip": 0, "label": 1, "fontsize": 2, "phantom": 1, "hphantom": 1,
             "vphantom": 1, "rule": 2, "color": 1}


def find_group(s, i):
    """Given s[i] == '{', return (content, index_after_closing_brace)."""
    assert s[i] == "{", (s[i:i + 30])
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise ValueError("unbalanced braces near: " + s[i:i + 60])


def _skip_ws(s, i):
    while i < len(s) and s[i] in " \t\n":
        i += 1
    return i


def _read_arg(s, i):
    """Read one macro argument: a {group} or a single token. Returns (raw, next_index)."""
    i = _skip_ws(s, i)
    if i >= len(s):
        return "", i
    if s[i] == "{":
        return find_group(s, i)
    if s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[i:])
        return m.group(0), i + len(m.group(0))
    return s[i], i + 1


def _wrap_script(text):
    t = text.strip()
    if re.fullmatch(r"-?[\w′★⋆†∗*]", t) or re.fullmatch(r"-?\d+", t) or re.fullmatch(r"\w", t):
        return t
    if t.startswith("(") and t.endswith(")") and t.count("(") == 1:
        return t
    if len(t) == 1:
        return t
    return "{" + t + "}"


def tex_to_text(s):
    s = re.sub(r"\\penalty-?\d+\s*", "", s)
    s = re.sub(r"\\\\\s*\[[^\]]*\]", r"\\\\", s)   # \\[2mm]: drop the spacing argument of a line break
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:], re.S)
            if not m:  # lone trailing backslash
                i += 1
                continue
            name = m.group(1)
            i += len(m.group(0))
            if name in ("frac", "dfrac", "tfrac"):
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                ta, tb = tex_to_text(a).strip(), tex_to_text(b).strip()
                pa = ta if re.fullmatch(r"[\w.]+", ta) else f"({ta})"
                atomic = re.fullmatch(r"[\w.]+", tb) or (tb.startswith("√(") and tb.endswith(")") and tb.count("(") == tb.count(")") and tb.find(")") == len(tb) - 1 - (tb.count(")") - 1))
                pb = tb if atomic else f"({tb})"
                out.append(f"{pa}/{pb}")
            elif name in ("underset", "overset"):     # \underset{a}{b}: b with a set below (printed like b_a)
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                out.append(tex_to_text(b).strip() + ("_" if name == "underset" else "^") + _wrap_script(tex_to_text(a).strip()))
            elif name == "sqrt":
                a, i = _read_arg(s, i)
                out.append(f"√({tex_to_text(a).strip()})")
            elif name in ("mathcal", "mathscr"):
                a, i = _read_arg(s, i)
                out.append("".join(SCRIPT.get(ch, ch) for ch in tex_to_text(a)))
            elif name == "mathbb":
                a, i = _read_arg(s, i)
                out.append("".join(BB.get(ch, ch) for ch in tex_to_text(a)))
            elif name in BOLD:
                a, i = _read_arg(s, i)
                out.append("".join(BOLD_MAP.get(ch, ch) for ch in tex_to_text(a)))
            elif name in ACCENT:
                a, i = _read_arg(s, i)
                t = tex_to_text(a)
                out.append(t + ACCENT[name] if len(t) == 1 else f"{name}({t})")
            elif name in STYLE_PASSTHRU:
                a, i = _read_arg(s, i)
                out.append(tex_to_text(a))
            elif name in ("underbrace", "overbrace"):
                a, i = _read_arg(s, i)
                body = tex_to_text(a).strip()
                j = _skip_ws(s, i)
                if j < len(s) and s[j] == ("_" if name == "underbrace" else "^"):
                    lab, i = _read_arg(s, j + 1)
                    if re.fullmatch(r"\\[A-Za-z]+", lab) and lab[1:] in STYLE_PASSTHRU:
                        arg, i = _read_arg(s, i)
                        lab = lab + "{" + arg + "}"
                    where = "below" if name == "underbrace" else "above"
                    out.append(f"({body}) [braced {where}: {tex_to_text(lab).strip()}]")
                else:
                    out.append(f"({body})")
            elif name == "begin" or name == "end":
                env, i = _read_arg(s, i)
                if name == "begin" and env.rstrip("*") in ("array", "tabular", "subarray"):
                    while i < len(s) and s[i] == "[":
                        i = s.index("]", i) + 1
                    _, i = _read_arg(s, i)  # column spec
            elif name in DROP_NOARG:
                pass
            elif name in DROP_ARGS:
                for _ in range(DROP_ARGS[name]):
                    _, i = _read_arg(s, i)
            elif name == "\\":
                out.append("; ")
            elif name in SYMBOLS:
                if name in ("log", "exp", "max", "min", "arg", "lim") and out and re.search(r"\w$", out[-1]):
                    out.append(" ")
                out.append(SYMBOLS[name])
                if name in ("log", "exp", "max", "min", "arg", "lim") and i < len(s) and s[i] not in "_^({[\\":
                    out.append(" ")
            else:
                out.append(name)
        elif c == "$":  # math shift inside \text{...} within math
            i += 1
        elif c in "^_":
            a, i = _read_arg(s, i + 1)
            if re.fullmatch(r"\\[A-Za-z]+", a) and a[1:] in STYLE_PASSTHRU | BOLD | {"mathcal", "mathbb", "mathscr"}:
                arg, i = _read_arg(s, i)  # x_\text{ref}: the style command takes the next group
                a = a + "{" + arg + "}"
            t = tex_to_text(a).strip()
            out.append(t if c == "^" and t in ("†", "★", "⋆", "∗", "*", "′") else c + _wrap_script(t))
        elif c == "{":
            a, i = find_group(s, i)
            out.append(tex_to_text(a))
        elif c == "}":
            i += 1
        elif c == "~":
            out.append(" ")
            i += 1
        elif c == "&":
            out.append(" ")
            i += 1
        else:
            out.append(c)
            i += 1
    text = "".join(out)
    text = re.sub(r"[ \t]{2,}", lambda m: m.group(0) if len(m.group(0)) >= 3 else " ", text)
    return text


def cell_to_text(s, bold_markdown=True):
    """Convert a LaTeX text-mode snippet (table cell, caption) to plain text with inline math converted."""
    s = re.sub(r"\\penalty-?\d+\s*|\\footnotemark(?:\[[^\]]*\])?", "", s)
    s = s.replace("---", "—").replace("--", "–").replace("``", '"').replace("''", '"')
    res, i = [], 0
    while i < len(s):
        if s[i] == "$" and (i == 0 or s[i - 1] != "\\"):
            j = s.index("$", i + 1)
            res.append(tex_to_text(s[i + 1:j]))
            i = j + 1
            continue
        if s.startswith("\\boldmath", i):  # bold for the rest of the cell
            inner = cell_to_text(s[i + 9:], bold_markdown)
            res.append(f"**{inner}**" if bold_markdown and inner.strip() else inner)
            break
        if s.startswith("\\textbf", i):
            a, i = _read_arg(s, i + 7)
            inner = cell_to_text(a, bold_markdown)
            res.append(f"**{inner}**" if bold_markdown and inner.strip() else inner)
            continue
        if s.startswith("\\texttt", i) or s.startswith("\\nolinkurl", i):
            n = 7 if s.startswith("\\texttt", i) else 10
            a, i = _read_arg(s, i + n)
            inner = cell_to_text(a, bold_markdown).replace("\\_", "_")
            res.append(f"`{inner}`" if bold_markdown else inner)
            continue
        if s.startswith("\\url", i):
            a, i = _read_arg(s, i + 4)
            res.append(a)
            continue
        if s.startswith("\\footnote", i) and not s.startswith("\\footnotesize", i) and not s.startswith("\\footnotemark", i):
            j = i + len("\\footnote")
            while j < len(s) and s[j] == "[":
                j = s.index("]", j) + 1
            a, i = _read_arg(s, j)
            res.append(f" [footnote: {cell_to_text(a, bold_markdown)}]")
            continue
        if s.startswith("\\(", i) and "\\)" in s[i + 2:]:
            j = s.index("\\)", i + 2)
            res.append(tex_to_text(s[i + 2:j]))
            i = j + 2
            continue
        acc = re.match(r"\\([\"'`^~=.]|[cvHurk](?![A-Za-z]))\s*", s[i:])
        if acc:
            a, i = _read_arg(s, i + len(acc.group(0)))
            base = cell_to_text(a, bold_markdown) or " "
            res.append(unicodedata.normalize("NFC", base[0] + TEXT_ACCENTS[acc.group(1)] + base[1:]))
            continue
        let = re.match(r"\\(ss|ae|AE|oe|OE|aa|AA|[ijoOlL])(?![A-Za-z])\s*", s[i:])
        if let:
            res.append(TEXT_LETTERS[let.group(1)])
            i += len(let.group(0))
            continue
        cmd = re.match(r"\\([A-Za-z]+)\b\s*", s[i:])
        if cmd and cmd.group(1) in DROP_ARGS:
            i += len(cmd.group(0))
            for _ in range(DROP_ARGS[cmd.group(1)]):
                _, i = _read_arg(s, i)
            continue
        if cmd and cmd.group(1) in DROP_NOARG:
            i += len(cmd.group(0))
            continue
        if s[i] == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:], re.S)
            if not m:  # lone trailing backslash
                i += 1
                continue
            name = m.group(1)
            i += len(m.group(0))
            if name in ("_", "%", "&", "#", "$", "{", "}"):
                res.append(name)
            elif name in ("raggedright", "centering", "arraybackslash", "small", "footnotesize",
                          "scriptsize", "normalsize", "hfill", "noindent", "par", "relax"):
                pass
            elif name in ("emph", "textit", "textsc", "textrm", "mbox"):
                a, i = _read_arg(s, i)
                res.append(cell_to_text(a, bold_markdown))
            elif name == "\\":
                res.append(" ")
            elif name in SYMBOLS:
                res.append(SYMBOLS[name])
            else:
                res.append(name)
            continue
        if s[i] in "{}":
            i += 1
            continue
        res.append(" " if s[i] in "~\n" else s[i])
        i += 1
    return re.sub(r"\s+", " ", "".join(res)).strip()


if __name__ == "__main__":
    tests = [
        r"\bar{x}^{(i)} = \alpha x_i + \beta",
        r"d = \lambda\log(1+r) + \frac{u}{\sqrt{m}}",
        r"\mathcal{S} = \bigl((t_j,\mathbf{v}_j)\bigr)_{j=0}^{m}",
        r"z_{a,b}(t)\in[0,1]", r"[-12{,}350, -10{,}250]", r"p<10^{-4}",
        r"\mathcal{A}_i\subseteq\mathcal{A}", r"8\times", r"x_i^{\mathrm{avg}}",
        r"\bigg[\underbrace{\sigma(x)}_\text{higher weight} - \overbrace{a+b}^{f(r)}\bigg]",
    ]
    for t in tests:
        print(t, "  =>  ", tex_to_text(t))
    print(cell_to_text(r"L6$^\star$ & \myMethod{}$^{\dagger}$ $<0.1$K $+313/-15$ $cp\theta$ \textbf{0.916} --"))


def find_main(src):
    """Name of the top-level .tex file in an arXiv source directory."""
    import json, pathlib
    src = pathlib.Path(src)
    readme = src / "00README.json"
    if readme.exists():
        for s in json.loads(readme.read_text()).get("sources", []):
            if s.get("usage", "toplevel") == "toplevel" and s["filename"].endswith(".tex"):
                return s["filename"]
    tops = [f for f in sorted(src.glob("*.tex"))
            if re.search(r"^[^%\n]*\\documentclass", f.read_text(errors="ignore"), re.M)
            and "\\begin{document}" in f.read_text(errors="ignore")]
    return (tops[0] if tops else sorted(src.glob("*.tex"))[0]).name
