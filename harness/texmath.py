"""Convert LaTeX math (and small bits of LaTeX text) into readable Unicode plain text.

Designed for inline math and table cells. Output keeps `_`/`^` for sub/superscripts,
dropping braces when the argument is a single token, e.g. `y_v^(b)`, `y_{i,q}`.
"""
import re, unicodedata

import symbols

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
    "ast": "∗", "circ": "∘", "odot": "⊙", "gg": "≫", "ll": "≪", "gtrsim": "≳", "lesssim": "≲", "simeq": "≃",
    "equiv": "≡", "implies": "⟹", "int": "∫", "iint": "∬", "oint": "∮", "ln": "ln", "hdots": "…",
    "vdots": "⋮", "ddots": "⋱", "iddots": "⋰", "adots": "⋰",
    "varphi": "φ", "vartheta": "ϑ", "varpi": "ϖ", "varrho": "ϱ", "varsigma": "ς", "varkappa": "ϰ",
    "iota": "ι", "upsilon": "υ", "omicron": "ο", "Xi": "Ξ", "Upsilon": "Υ",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "uparrow": "↑", "downarrow": "↓", "Uparrow": "⇑", "Downarrow": "⇓", "updownarrow": "↕",
    "longrightarrow": "⟶", "longleftarrow": "⟵", "Longrightarrow": "⟹", "Longleftarrow": "⟸",
    "Leftarrow": "⇐", "leftrightarrow": "↔", "Leftrightarrow": "⇔", "longleftrightarrow": "⟷",
    "iff": "⟺", "hookrightarrow": "↪", "nearrow": "↗", "searrow": "↘", "rightleftharpoons": "⇌",
    "longmapsto": "⟼", "gets": "←",
    "setminus": "∖", "backslash": "\\", "wedge": "∧", "vee": "∨", "oplus": "⊕", "otimes": "⊗", "ominus": "⊖",
    "perp": "⊥", "bot": "⊥", "parallel": "∥", "angle": "∠", "hbar": "ℏ", "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ",
    "supset": "⊃", "supseteq": "⊇", "subsetneq": "⊊", "ni": "∋", "cong": "≅", "ne": "≠", "leqslant": "⩽",
    "geqslant": "⩾", "lnot": "¬", "triangle": "△", "square": "□", "Box": "□", "diamond": "⋄", "bigcup": "⋃",
    "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂", "coprod": "∐", "amalg": "⨿", "wp": "℘", "imath": "ı",
    "jmath": "ȷ", "flat": "♭", "sharp": "♯", "natural": "♮", "models": "⊨", "vdash": "⊢", "dashv": "⊣",
    "asymp": "≍", "doteq": "≐", "lessgtr": "≶", "nless": "≮", "ngtr": "≯", "nleq": "≰", "ngeq": "≱",
    "approxeq": "≊", "sqsubseteq": "⊑", "sqsupseteq": "⊒", "lhd": "⊲", "rhd": "⊳", "unlhd": "⊴", "unrhd": "⊵",
    "therefore": "∴", "because": "∵", "checkmark": "✓", "S": "§", "P": "¶", "copyright": "©", "pounds": "£",
    "textbackslash": "\\", "textasciitilde": "~", "textless": "<", "textgreater": ">", "textbar": "|",
}
FUNC_NAMES = {"log", "ln", "exp", "max", "min", "arg", "lim", "sin", "cos", "tan", "cot", "sec", "csc", "sinh",
              "cosh", "tanh", "coth", "arcsin", "arccos", "arctan", "det", "dim", "ker", "deg", "gcd", "inf", "sup",
              "Pr", "hom", "lg", "liminf", "limsup"}
SYMBOLS.update({f: f for f in FUNC_NAMES})
SYMBOLS.update({name: char for name, char in symbols.SYMBOLS.items() if name not in SYMBOLS})
SYMBOLS.update({"bmod": " mod ", "mod": " mod ", **{name: "" for name in ("bigm", "Bigm", "biggm", "Biggm", "middle", "mathstrut", "nobreak", "mathsurround")}})
SYMBOLS.update({"liminf": "lim inf", "limsup": "lim sup"})
FRAKTUR = {c: chr(0x1D504 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")}
FRAKTUR.update({"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"})
FRAKTUR.update({c: chr(0x1D51E + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")})
STRIKE = {"cancel", "bcancel", "xcancel", "sout", "cancelto"}
UNKNOWN_COMMANDS = set()   # commands tex_to_text had no rule for (written as their name); callers may report them
STYLE_PASSTHRU = {"mathrm", "text", "textrm", "operatorname", "mathit", "textit", "mathsf",
                  "texttt", "textnormal", "mbox", "emph", "textsf", "boldsymbol", "bm", "textsc", "textup",
                  "hbox", "mathnormal", "textmd", "ensuremath", "mathtt", "pmb", "bold", "mathsl", "mathup", "mathbfit", "mathbfsf", "operatornamewithlimits",
                  "lefteqn", "intertext", "shortintertext", "symbf", "symrm", "symit", "symup", "textsl",
                  # spacing classes, which print only their argument: \mathord{\sim} is ∼
                  "mathord", "mathop", "mathbin", "mathrel", "mathopen", "mathclose", "mathpunct", "mathinner"}
# \baselineskip=11pt, \parindent 0pt: settings of the page that print nothing, though pandoc and the text-mode reader
# would keep the "=11pt"
_LENGTH = r"[-+]?[\d.]+\s*(?:pt|em|ex|cm|mm|in|pc|bp|sp|fil+)(?![A-Za-z])"
PAGE_SETTING = re.compile(r"(?<![\d.])\\(?:baselineskip|parindent|parskip|lineskip|leftskip|rightskip|topskip|hangindent|hsize|textwidth|tabcolsep"
                          rf"|arraycolsep|(?:above|below)displayskip)\s*(?:=?\s*{_LENGTH}(?:\s*(?:plus|minus)\s*{_LENGTH})*|=\s*[-+]?[\d.]*\\[A-Za-z]+)[ \t]*")
PAGE_SETTING = re.compile(PAGE_SETTING.pattern + r"|\\(?:looseness|hyphenpenalty|exhyphenpenalty|tolerance|pretolerance|clubpenalty|widowpenalty|displaywidowpenalty"
                          r"|interlinepenalty|binoppenalty|relpenalty|brokenpenalty|penalty)\s*=?\s*-?\d+[ \t]*"
                          rf"|\\(?:emergencystretch|spaceskip|xspaceskip|parfillskip|fboxsep|fboxrule|columnsep|textheight|topsep|itemsep|parsep|partopsep)\s*=?\s*{_LENGTH}"
                          rf"(?:\s*(?:plus|minus)\s*{_LENGTH})*[ \t]*")
# \hskip 1em plus 1fil: a space; \vskip 2ex, \kern-2pt: nothing that is seen
# TeX takes the two letters of the unit and goes on, also in "\kern0ptHarborage"
_GLUE_LENGTH = r"[-+]?\s*[\d.]+\s*(?:pt|em|ex|cm|mm|in|pc|bp|sp|mu|fil+(?![A-Za-z]))"
GLUE = re.compile(rf"\\(hskip|vskip|kern|mskip|mkern)\s*({_GLUE_LENGTH}|\\[A-Za-z]+)(?:\s*(?:plus|minus)\s*{_LENGTH})*[ \t]*")
BOLD = {"mathbf", "textbf"}
SCRIPT = {c: s for c, s in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
          "𝒜ℬ𝒞𝒟ℰℱ𝒢ℋℐ𝒥𝒦ℒℳ𝒩𝒪𝒫𝒬ℛ𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵")}
BB = {c: s for c, s in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "𝔸𝔹ℂ𝔻𝔼𝔽𝔾ℍ𝕀𝕁𝕂𝕃𝕄ℕ𝕆ℙℚℝ𝕊𝕋𝕌𝕍𝕎𝕏𝕐ℤ")}
BB["1"] = "𝟙"
BOLD_MAP = {c: chr(0x1D41A + i) for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
BOLD_MAP.update({c: chr(0x1D400 + i) for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ")})
ACCENT = {"bar": "\u0304", "overline": "\u0305", "hat": "\u0302", "widehat": "\u0302",
          "tilde": "\u0303", "widetilde": "\u0303", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308", "dddot": "\u20db", "acute": "\u0301", "grave": "\u0300",
          "Hat": "\u0302", "Tilde": "\u0303", "Bar": "\u0304", "Vec": "\u20d7", "Dot": "\u0307", "Ddot": "\u0308", "Check": "\u030c", "Breve": "\u0306",
          "breve": "\u0306", "check": "\u030c", "widecheck": "\u030c", "mathring": "\u030a", "overrightarrow": "\u20d7", "overleftarrow": "\u20d6"}


TEXT_ACCENTS = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303", "=": "\u0304",
                ".": "\u0307", "c": "\u0327", "v": "\u030c", "H": "\u030b", "u": "\u0306", "r": "\u030a",
                "k": "\u0328"}
TEXT_LETTERS = {"i": "ı", "j": "ȷ", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "ss": "ß", "ae": "æ", "AE": "Æ",
                "oe": "œ", "OE": "Œ", "aa": "å", "AA": "Å"}
DROP_NOARG = {"small", "tiny", "scriptsize", "footnotesize", "normalsize", "large", "Large", "LARGE", "huge", "Huge",
              "xspace", "selectfont", "bf", "it", "rm", "tt", "sc", "sf", "em", "centering", "raggedright",
              "raggedleft", "arraybackslash", "hfill", "vfill", "noindent", "par", "relax", "protect", "null",
              "strut", "cal", "smallskip", "medskip", "bigskip", "newline", "linebreak", "allowbreak", "nobreak", "unboldmath",
              "limits", "nolimits", "scriptstyle", "textstyle", "scriptscriptstyle", "sl", "bfseries", "mdseries", "itshape",
              "slshape", "scshape", "upshape", "rmfamily", "sffamily", "ttfamily", "normalfont", "boldmath", "smaller", "larger",
              "leavevmode", "indent", "hfil", "break", "nolinebreak", "newpage", "clearpage", "ignorespaces", "unskip"}
DROP_ARGS = {"tag": 1, "vspace": 1, "hspace": 1, "vskip": 0, "label": 1, "fontsize": 2, "phantom": 1, "hphantom": 1,
             "vphantom": 1, "rule": 2}


# Commands that print nothing, by the arguments they take ("[]" may be missing), and boxes and links that print only the argument after those.
# A command in neither list, and with no rule below, keeps its name in the text, and the validator then fails the run: that is how a symbol without a
# rule is noticed. So a command belongs here only when it really prints nothing.
NO_PRINT = {"addlinespace": "[]", "setcounter": "{}{}", "addtocounter": "{}{}", "stepcounter": "{}", "refstepcounter": "{}", "setlength": "{}{}",
            "addtolength": "{}{}", "includegraphics": "*[][]{}", "pagestyle": "{}", "thispagestyle": "{}", "definecolor": "{}{}{}", "colorlet": "{}{}",
            "phantomsection": "", "pdfbookmark": "[]{}{}", "index": "{}", "hypertarget": "{}", "hypersetup": "{}", "captionsetup": "[]{}", "bgroup": "", "egroup": "",
            "begingroup": "", "endgroup": "", "hss": "", "vss": "", "vfil": "", "hfilneg": "", "allowdisplaybreaks": "[]", "pagebreak": "[]", "nopagebreak": "[]",
            "cleardoublepage": "", "samepage": "", "sloppy": "", "fussy": "", "singlespacing": "", "onehalfspacing": "", "doublespacing": "", "frenchspacing": "",
            "nonfrenchspacing": "", "flushbottom": "", "raggedbottom": "", "maketitle": "", "bigbreak": "", "medbreak": "", "smallbreak": "", "goodbreak": "",
            "filbreak": "", "nocite": "{}", "balance": "", "looseness": "", "linespread": "{}", "bibliographystyle": "{}", "vspace": "*{}", "enlargethispage": "*{}",
            "expandafter": "", "ignorespacesafterend": "", "nobreakdash": "", "hyphenation": "{}", "markboth": "{}{}", "markright": "{}", "selectlanguage": "{}",
            "normalcolor": "", "leftline": "", "rightline": "", "centerline": "", "hline": "", "toprule": "[]", "midrule": "[]", "bottomrule": "[]", "cline": "{}",
            "cmidrule": "[](){}", "rowcolor": "[]{}[][]", "cellcolor": "[]{}", "columncolor": "[]{}[][]", "rowcolors": "[]{}{}{}", "arrayrulecolor": "[]{}", "sethlcolor": "{}", "setulcolor": "{}", "setstcolor": "{}", "soulregister": "{}{}", "setul": "{}{}", "thanksref": "{}",
            "corref": "{}", "fnref": "{}", "tnoteref": "{}", "footnotesize": "", "color": "[]{}", "pagecolor": "[]{}", "hfuzz": "", "vfuzz": "", "DeclareGraphicsExtensions": "{}", "urlstyle": "{}", "titlelabel": "{}", "setlist": "[]{}", "captionsetup": "[]{}", "footnotesep": "", "rmdefault": "", "textfloatsep": "", "href@noop": "{}"}
PRINTS_LAST = {"raisebox": "{}[][]", "rlap": "", "llap": "", "clap": "", "smash": "[]", "mathrlap": "", "bibnamefont": "", "bibfnamefont": "", "citenamefont": "", "bibinfo": "{}", "bibfield": "{}", "eprint": "", "Eprint": "{}", "enquote": "", "mathllap": "", "mathclap": "", "textcolor": "[]{}", "colorbox": "[]{}",
               "fcolorbox": "[]{}[]{}", "scalebox": "{}[]", "resizebox": "*{}{}", "rotatebox": "[]{}", "parbox": "[][][]{}", "makebox": "[][]", "framebox": "[][]", "href": "[]{}",
               "hyperref": "[]", "hyperlink": "{}", "adjustbox": "{}", "pbox": "[]{}", "foreignlanguage": "{}", "IEEEauthorblockN": "", "IEEEauthorblockA": "",
               "IEEEmembership": "", "nohyphens": "", "uppercase": "", "lowercase": "", "MakeLowercase": "", "url": "", "path": "", "protect": "", "boxed": "",
               "underline": "", "uline": "", "ul": "", "hl": "", "st": "", "so": "", "caps": "", "fbox": "", "textls": "[]", "orcidlink": "", "textlf": "", "textln": "", "textmdf": "",
               "textsl": "", "textscale": "{}", "textulc": "", "scalerel": "*"}
SPACES = {"enskip", "enspace", "thinspace", "medspace", "thickspace", "nobreakspace", "space", "quad", "qquad", "textvisiblespace", "hfill", "hfil"}


INFIX = {"over": "\\frac{%s}{%s}", "choose": "\\binom{%s}{%s}", "atop": "\\substack{%s\\\\ %s}"}


def infix_fractions(t):
    """Plain TeX's {a \\over b}, {n \\choose k} and {a \\atop b} as \\frac{a}{b}, \\binom{n}{k} and \\substack{a\\\\ b}. Each half runs to the brace, the \\left or
    \\right, the cell or the formula that encloses the command."""
    stop = r"\\left(?![A-Za-z])\s*(?:\\[A-Za-z]+|\\.|.)|\\right(?![A-Za-z])|\\begin\s*\{[^{}]*\}(?:\{[^{}]*\})?|\\end\s*\{|\\\\|\\cr(?![A-Za-z])|\\label\s*\{[^{}]*\}|\\[\[\]()]|\\.|[{}$&]"
    t = re.sub(r"\\(?:over|atop)withdelims\s*(\\?.)\s*(\\?.)", lambda m: "\\choose " if m.group(1) + m.group(2) == "()" else "\\over ", t)
    pos = 0
    while (m := re.compile(r"\\(over|choose|atop)(?![A-Za-z])").search(t, pos)):
        depth, a, b = 0, None, None
        before = list(re.finditer(stop, t[max(0, m.start() - 3000):m.start()], re.S))
        for x in reversed(before):
            s = x.group(0)
            if s == "}" or s.startswith("\\right"):
                depth += 1
            elif s == "{" or s.startswith("\\left"):
                if not depth:
                    a = x.end()
                    break
                depth -= 1
            elif not depth and (s in ("$", "&", "\\\\", "\\[", "\\(") or s.startswith(("\\begin", "\\cr", "\\label"))):
                a = x.end()
                break
        depth = 0
        for x in re.compile(stop, re.S).finditer(t, m.end(), min(len(t), m.end() + 3000)):
            s = x.group(0)
            if s == "{" or s.startswith("\\left"):
                depth += 1
            elif s == "}" or s.startswith("\\right"):
                if not depth:
                    b = x.start()
                    break
                depth -= 1
            elif not depth and (s in ("$", "&", "\\\\", "\\]", "\\)") or s.startswith(("\\end", "\\cr", "\\label"))):
                b = x.start()
                break
        if a is None or b is None:
            pos = m.end()
            continue
        a += max(0, m.start() - 3000)
        t = t[:a] + INFIX[m.group(1)] % (t[a:m.start()].strip(), t[m.end():b].strip()) + t[b:]
        pos = a
    return t


# theorems that a journal class defines itself, by the names those classes use
CLASS_THEOREMS = {"thm": "Theorem", "theorem": "Theorem", "cor": "Corollary", "corollary": "Corollary", "lem": "Lemma", "lemma": "Lemma", "claim": "Claim", "axiom": "Axiom",
                  "conj": "Conjecture", "conjecture": "Conjecture", "fact": "Fact", "hypo": "Hypothesis", "hypothesis": "Hypothesis", "assum": "Assumption", "assumption": "Assumption",
                  "prop": "Proposition", "proposition": "Proposition", "crit": "Criterion", "defn": "Definition", "definition": "Definition", "exmp": "Example", "example": "Example",
                  "rem": "Remark", "remark": "Remark", "prob": "Problem", "problem": "Problem", "prin": "Principle", "question": "Question", "exercise": "Exercise",
                  "property": "Property", "observation": "Observation", "note": "Note", "case": "Case", "solution": "Solution"}


def _skip_ws(s, i):
    while i < len(s) and s[i] in " \t\n":
        i += 1
    return i


def skip_args(s, i, signature):
    """The place after a command's arguments. signature: {} needed, [] and () and * may be missing."""
    for kind in re.findall(r"\*|\[\]|\{\}|\(\)", signature):
        j = _skip_ws(s, i) if kind != "*" else i
        if kind == "*":
            i += s.startswith("*", i)
        elif kind == "{}":
            if j < len(s):
                _, i = _read_arg(s, j)
        elif s.startswith(kind[0], j):
            end, depth = j + 1, 0
            while end < len(s) and (s[end] != kind[1] or depth):
                depth += {"{": 1, "}": -1}.get(s[end], 0)
                end += 1
            i = end + 1
    return i


ENV_ARGS = {"tabular": "[]{}", "tabular*": "{}[]{}", "tabularx": "{}[]{}", "array": "[]{}", "minipage": "[][][]{}", "adjustbox": "{}", "spacing": "{}", "multicols": "{}",
            "itemize": "[]", "enumerate": "[]", "tablenotes": "[]", "threeparttable": "[]"}


def gap(length):
    """What a horizontal space of this length prints: nothing when it is zero, negative or thinner than a fifth of a letter."""
    m = re.match(r"\s*(-?[\d.]*)\s*([a-z]{2})?", length)
    size = float(m.group(1)) if m and re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", m.group(1)) else 0.0 if length.strip().startswith("-") else 1.0
    return " " if size * {"em": 1, "ex": .5, "pt": .1, "mm": .28, "cm": 2.8, "in": 7, "bp": .1, "mu": .06}.get(m.group(2) or "em", 1) >= 0.2 else ""


EXTENSIBLE_ARROWS = {"xrightarrow": "→", "xleftarrow": "←", "xleftrightarrow": "↔", "xRightarrow": "⇒", "xLeftarrow": "⇐", "xmapsto": "↦"}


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


def _read_arg(s, i):
    """Read one macro argument: a {group} or a single token. Returns (raw, next_index)."""
    i = _skip_ws(s, i)
    if i >= len(s):
        return "", i
    if s[i] == "{":
        try:
            return find_group(s, i)
        except ValueError:              # a brace that is never closed: the rest is its group, as far as there is one
            return s[i + 1:], len(s)
    if s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+|.)", s[i:], re.S)
        return (m.group(0), i + len(m.group(0))) if m else ("", i + 1)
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


PHYSICS = {"dd", "dv", "pdv", "fdv", "qty", "pqty", "bqty", "Bqty", "vqty", "abs", "norm", "order", "comm", "acomm", "anticommutator", "commutator", "bra", "ket", "braket", "ip", "ketbra", "dyad",
           "expval", "ev", "mel", "matrixel", "vb", "va", "vu", "vectorbold", "eval", "grad", "curl", "laplacian", "cross", "vdot", "tr", "Tr", "rank", "erf", "Res",
           "Bra", "Ket", "Braket", "set", "Set", "SI", "si", "qty", "unit", "num"}
_AROUND = {"abs": "||", "vqty": "||", "norm": "‖‖", "pqty": "()", "bqty": "[]", "Bqty": "{}", "set": "{}", "Set": "{}", "comm": "[]", "commutator": "[]", "acomm": "{}", "anticommutator": "{}",
           "bra": "⟨|", "Bra": "⟨|", "ket": "|⟩", "Ket": "|⟩", "Braket": "⟨⟩"}


def _physics(name, s, i):
    """The physics, braket and siunitx packages: (text, place after the arguments), or None when the command is not used in one of their ways."""
    star = s.startswith("*", i)
    i, args, power = i + star, [], ""
    want = {"dv": 2, "pdv": 3, "fdv": 2, "comm": 2, "commutator": 2, "acomm": 2, "anticommutator": 2, "braket": 2, "ip": 2, "ketbra": 2, "dyad": 2, "expval": 2, "ev": 2, "mel": 3,
            "matrixel": 3, "SI": 2, "eval": 1}.get(name, 1)
    if (j := _skip_ws(s, i)) < len(s) and s[j] == "[" and name in ("dv", "pdv", "fdv", "SI", "si", "num", "unit", "qty"):
        end = skip_args(s, j, "[]")
        power, i = s[j + 1:end - 1] if name in ("dv", "pdv", "fdv") else "", end
    while len(args) < want and (j := _skip_ws(s, i)) < len(s) and s[j] == "{":
        a, i = find_group(s, j)
        args.append(tex_to_text(a).strip())
    if name in ("dv", "pdv", "fdv") and args:
        d = {"dv": "d", "pdv": "∂", "fdv": "δ"}[name]
        up = "^" + _wrap_script(tex_to_text(power)) if power else ""
        over, under = ("", args[0]) if len(args) == 1 else (args[0], args[1])
        if len(args) == 3:
            return f"{d}^2{over}/({d}{under} {d}{args[2]})", i
        return f"{d}{up}{over}/{d}{under}{up}", i
    if name == "dd":
        return "d" + (args[0] if args else ""), i
    if name in ("vb", "vectorbold", "va", "vu") and args:
        return "".join(BOLD_MAP.get(c, c) for c in args[0]) + {"va": "\u20d7", "vu": "\u0302"}.get(name, ""), i
    if name in _AROUND and args:
        a = _AROUND[name]
        return a[0] + ", ".join(args) + a[1], i
    if name == "order" and args:
        return f"𝒪({args[0]})", i
    if name in ("braket", "ip") and args:
        return f"⟨{'|'.join(args)}⟩", i
    if name in ("ketbra", "dyad") and args:
        return f"|{args[0]}⟩⟨{args[-1]}|", i
    if name in ("expval", "ev") and args:
        return f"⟨{args[0]}⟩" if len(args) == 1 else f"⟨{args[1]}|{args[0]}|{args[1]}⟩", i
    if name in ("mel", "matrixel") and len(args) == 3:
        return f"⟨{args[0]}|{args[1]}|{args[2]}⟩", i
    if name in ("grad", "curl", "laplacian", "cross", "vdot"):
        return {"grad": "∇", "curl": "∇×", "laplacian": "∇²", "cross": "×", "vdot": "·"}[name] + (args[0] if args else ""), i
    if name in ("tr", "Tr", "rank", "erf", "Res"):
        return {"tr": "tr", "Tr": "Tr"}.get(name, name) + (args[0] if args else " "), i
    if name in ("SI", "si", "num", "unit") or name == "qty" and len(args) == 1:
        return " ".join(args), i
    return ("(" + args[0] + ")", i) if name == "qty" and args else None


def circled(m):
    c = m.group(1)
    return "⓪①②③④⑤⑥⑦⑧⑨"[int(c)] if c.isdigit() else chr((0x24D0 if c.islower() else 0x24B6) + ord(c.lower()) - 97)


DING = {"33": "✁", "34": "✂", "41": "✉", "43": "✋", "45": "✍", "46": "✎", "51": "✓", "52": "✔", "53": "✕", "54": "✖", "55": "✗", "56": "✘", "72": "★", "73": "✩", "108": "●", "109": "❍",
        "110": "■", "111": "❏", "115": "▲", "116": "▼", "117": "◆", "118": "❖", "119": "◗", "213": "→", "220": "➜", "228": "➤", "229": "➥", "232": "➨",
        **{str(171 + k): chr(0x245F + k) for k in range(1, 11)}, **{str(181 + k): chr(0x2775 + k) for k in range(1, 11)}, **{str(191 + k): chr(0x277F + k) for k in range(1, 11)},
        **{str(201 + k): chr(0x2789 + k) for k in range(1, 11)}}


def as_formulas(s):
    """\\ensuremath{x} outside a formula is $x$, and x inside one."""
    out, pos, inside = [], 0, False
    for m in re.finditer(r"\\\\|\\\$|\$\$?|\\[()\[\]]|\\ensuremath\s*(?=\{)", s):
        if m.start() < pos:
            continue
        if m.group(0).startswith("$"):
            inside = not inside
        elif m.group(0) in ("\\(", "\\[", "\\)", "\\]"):
            inside = m.group(0) in ("\\(", "\\[")
        elif m.group(0).startswith("\\ensuremath"):
            try:
                a, end = find_group(s, m.end())
            except ValueError:
                continue
            out += [s[pos:m.start()], a if inside else f"${a}$"]
            pos = end
    return "".join(out) + s[pos:]


def circles(s):
    s = re.sub(r"\\ding\s*\{(\d+)\}", lambda m: DING.get(m.group(1), m.group(0)), s)
    return re.sub(r"\\textcircled\s*(?:\{\s*(?:\\(?:scriptsize|small|footnotesize)(?![A-Za-z])\s*)?([A-Za-z\d])\s*\}|([A-Za-z\d]))", lambda m: circled(re.match("(.)", m.group(1) or m.group(2))), s)


def tex_to_text(s):
    s = circles(s)
    s = GLUE.sub(" ", PAGE_SETTING.sub("", re.sub(r"\\penalty-?\d+\s*", "", s)))
    # {\cal S} and \cal{S} are \mathcal{S}: 𝒮 and S can name different things in one paper
    s = re.sub(r"\{\s*\\cal\s*([A-Z])\s*\}|\\cal\s*(?:\{\s*([A-Z])\s*\}|([A-Z])(?![A-Za-z]))",
               lambda m: "\\mathcal{" + (m[1] or m[2] or m[3]) + "}", s)
    if not re.search(r"\\(?:text|mbox|hbox|begin)", s):
        s = re.sub(r"(?<=\d)[ \t]+(?=\d)", "", s)      # math mode prints no spaces: $2 2$ is 22
    s = re.sub(r"\\\\\*?\s*\[[^\]]*\]", r"\\\\", s)   # \\[2mm], \\*[2mm]: drop the spacing argument of a line break
    s = re.sub(r"\\\\\*", r"\\\\", s)
    out, i = [], 0
    operators = set()       # places in out that hold an operator name (log, max, \operatorname{rank})
    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", s[i:], re.S)
            if not m:  # lone trailing backslash
                i += 1
                continue
            name = m.group(1)
            i += len(m.group(0))
            if name in ("frac", "dfrac", "tfrac", "cfrac", "sfrac", "nicefrac"):
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                ta, tb = tex_to_text(a).strip(), tex_to_text(b).strip()
                pa = ta if re.fullmatch(r"[\w.]+", ta) else f"({ta})"
                atomic = re.fullmatch(r"[\w.]+", tb) or (tb.startswith("√(") and tb.endswith(")") and tb.count("(") == tb.count(")") and tb.find(")") == len(tb) - 1 - (tb.count(")") - 1))
                pb = tb if atomic else f"({tb})"
                # an operator name takes the whole fraction as its argument: \log_2\!\frac{a}{b} is log_2(a/b), not log_2 a / b
                before = next((k for k in range(len(out) - 1, -1, -1) if out[k].strip() and out[k][0] not in "_^"), None)
                out.append(f"({pa}/{pb})" if before in operators else f"{pa}/{pb}")
            elif name in ("binom", "dbinom", "tbinom"):
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                out.append(f"C({tex_to_text(a).strip()}, {tex_to_text(b).strip()})")
            elif name in ("underset", "overset", "stackrel"):     # \underset{a}{b}: b with a set below (printed like b_a)
                a, i = _read_arg(s, i)
                b, i = _read_arg(s, i)
                out.append(tex_to_text(b).strip() + ("_" if name == "underset" else "^") + _wrap_script(tex_to_text(a).strip()))
            elif name in EXTENSIBLE_ARROWS:                       # \xrightarrow[below]{above}
                low = re.compile(r"\s*\[([^\]]*)\]").match(s, i)
                i = low.end() if low else i
                a, i = _read_arg(s, i)
                scripts = [("^", tex_to_text(a).strip()), ("_", tex_to_text(low.group(1)).strip() if low else "")]
                out.append(EXTENSIBLE_ARROWS[name] + "".join(mark + _wrap_script(x) for mark, x in scripts if x))
            elif name == "sqrt":
                while i < len(s) and s[i] in " \t":
                    i += 1
                root = None
                if i < len(s) and s[i] == "[":
                    end_opt = s.find("]", i)
                    if end_opt != -1:
                        root = tex_to_text(s[i + 1:end_opt]).strip()
                        i = end_opt + 1
                a, i = _read_arg(s, i)
                body = tex_to_text(a).strip()
                if root == "3":
                    out.append(f"∛({body})")
                elif root == "4":
                    out.append(f"∜({body})")
                elif root:
                    out.append(f"^{_wrap_script(root)}√({body})")
                else:
                    out.append(f"√({body})")
            elif name in ("mathcal", "mathscr"):
                a, i = _read_arg(s, i)
                out.append("".join(SCRIPT.get(ch, ch) for ch in tex_to_text(a)))
            elif name == "not":                        # \not\in: the next symbol, struck through
                a, i = _read_arg(s, i)
                t = tex_to_text(a).strip()
                one = unicodedata.normalize("NFC", t[:1] + "\u0338")
                out.append((one if t else "") + t[1:])
            elif name in ("mathbb", "Bbb", "mathds", "mathbbm", "mathbbmss"):
                a, i = _read_arg(s, i)
                out.append("".join(BB.get(ch, ch) for ch in tex_to_text(a)))
            elif name in BOLD:
                a, i = _read_arg(s, i)
                out.append("".join(BOLD_MAP.get(ch, ch) for ch in tex_to_text(a)))
            elif name in ACCENT:
                a, i = _read_arg(s, i)
                t = tex_to_text(a)
                # a single letter with scripts (\widehat{Y_t}) takes the accent on its base: Ŷ_t
                # (an already accented letter, \tilde{\bar\beta}, is one letter too: its marks stay with it)
                one = re.fullmatch(r"\w[\u0300-\u036f\u20d0-\u20ff]*(?:[_^](?:\{[^{}]*\}|\w)(?:[_^](?:\{[^{}]*\}|\w))?)?", t)
                k = len(re.match(r"\w[\u0300-\u036f\u20d0-\u20ff]*", t).group(0)) if one else 0
                # over more than one letter the accent stands after the brackets: \\overline{AB} is (AB)̅, \\widehat{f+g} is (f+g)̂
                out.append(t[:k] + ACCENT[name] + t[k:] if one else f"({t.strip()}){ACCENT[name]}")
            elif name == "operatorname":
                a, i = _read_arg(s, i + s.startswith("*", i))
                if out and re.search(r"\w$", out[-1]):
                    out.append(" ")
                operators.add(len(out))
                out.append(tex_to_text(a))
            elif name in STYLE_PASSTHRU:
                a, i = _read_arg(s, i)
                out.append(tex_to_text(a))
            elif name in ("mathfrak", "frak"):
                a, i = _read_arg(s, i)
                out.append("".join(FRAKTUR.get(ch, ch) for ch in tex_to_text(a)))
            elif name in STRIKE:                       # a struck-through term: kept, and marked as struck
                if name == "cancelto":
                    to, i = _read_arg(s, i)
                a, i = _read_arg(s, i)
                if out and re.search(r"\w$", out[-1]):
                    out.append(" ")
                out.append(f"cancel({tex_to_text(a).strip()})" + (f"→{tex_to_text(to).strip()}" if name == "cancelto" else ""))
            elif name in ("pmod", "pod"):              # a \\equiv b \\pmod{3} prints a ≡ b (mod 3)
                a, i = _read_arg(s, i)
                out.append(f" ({'mod ' if name == 'pmod' else ''}{tex_to_text(a).strip()})")
            elif name == "substack":                   # \substack{a\\ b}: stacked limits, one row each
                a, i = _read_arg(s, i)
                out.append(tex_to_text(a).strip())
            elif name in ("multicolumn", "multirow"):  # \multicolumn{n}{spec}{X}, \multirow[v]{n}[b]{w}[f]{X}: X
                for _ in range(2):
                    j = _skip_ws(s, i)
                    while j < len(s) and s[j] == "[":
                        j = _skip_ws(s, s.index("]", j) + 1)
                    _, i = _read_arg(s, j)
                j = _skip_ws(s, i)
                while j < len(s) and s[j] == "[":
                    j = _skip_ws(s, s.index("]", j) + 1)
                a, i = _read_arg(s, j)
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
            elif name in PHYSICS and (made := _physics(name, s, i)):
                t, i = made
                out.append(t)
            elif name in PRINTS_LAST:
                a, i = _read_arg(s, skip_args(s, i, PRINTS_LAST[name]))
                out.append(tex_to_text(a))
            elif name in SPACES and name not in SYMBOLS:
                out.append(" ")
            elif name in NO_PRINT:
                i = skip_args(s, i, NO_PRINT[name])
            elif name in DROP_NOARG:
                pass
            elif name in DROP_ARGS:
                i += s.startswith("*", i)          # \hspace*{...}
                for _ in range(DROP_ARGS[name]):
                    _, i = _read_arg(s, i)
            elif name in ("\\", "tabularnewline"):
                out.append("; ")
            elif name in SYMBOLS:
                if name in FUNC_NAMES and out and re.search(r"\w$", out[-1]):
                    out.append(" ")
                if name in FUNC_NAMES:
                    operators.add(len(out))
                out.append(SYMBOLS[name])
                if name in FUNC_NAMES and i < len(s) and s[i] not in "_^({[\\":
                    out.append(" ")
            else:
                # no rule: the name is kept as a word of its own, never glued to its neighbours ("lfloor xrfloor")
                if re.fullmatch(r"[A-Za-z]+", name):
                    UNKNOWN_COMMANDS.add(name)
                    if out and re.search(r"\w$", out[-1]):
                        out.append(" ")
                    out.append(name)
                    if i < len(s) and (s[i].isalnum() or s[i] == "{"):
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
            a, i = _read_arg(s, i)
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
    text, operator = "", False          # operator: the text ends with an operator name, or its scripts
    for k, piece in enumerate(out):
        if operator and piece[:1].isalnum():
            text += " "                 # \log\bar{C}, \log_2\alpha
        text += piece
        if piece:
            operator = k in operators or operator and piece[0] in "_^"
    # a line break in the source is a space; only a row break ("; ") may keep the line break after it
    text = re.sub(r"(?<![;\s])[ \t]*\n\s*", " ", text)
    text = re.sub(r"[ \t]{2,}", lambda m: m.group(0) if len(m.group(0)) >= 3 else " ", text)
    return text


_SMALL = {"sub": str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋"), "super": str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")}


def small_script(t, kind):
    """A lowered or raised piece of text: CO₂, 1^{st}, a note mark as itself."""
    if re.fullmatch(r"[\d+-]+", t):
        return t.translate(_SMALL[kind])
    return t if not t or re.fullmatch(r"[∗*†‡§¶‖,]+", t) else ("_" if kind == "sub" else "^") + "{" + t + "}"


def cell_to_text(s, bold_markdown=True):
    """Convert a LaTeX text-mode snippet (table cell, caption) to plain text with inline math converted."""
    s = as_formulas(circles(s))
    s = PAGE_SETTING.sub("", re.sub(r"\\penalty-?\d+\s*|\\footnotemark(?:\[[^\]]*\])?", "", s))
    s = GLUE.sub(lambda m: "" if m.group(1) == "vskip" else gap(m.group(2)), s)
    res, i = [], 0
    while i < len(s):
        if s[i] == "$":
            # Only an odd run of preceding backslashes escapes $ (\$); \\$ is a line break followed by math mode
            bs = 0
            while i - 1 - bs >= 0 and s[i - 1 - bs] == "\\":
                bs += 1
            if bs % 2 == 0:
                is_disp = s.startswith("$$", i)
                delim = "$$" if is_disp else "$"
                j = i + len(delim)
                while j < len(s):
                    if s.startswith(delim, j):
                        jbs = 0
                        while j - 1 - jbs >= 0 and s[j - 1 - jbs] == "\\":
                            jbs += 1
                        if jbs % 2 == 0:
                            break
                    j += 1
                if j < len(s):
                    res.append(tex_to_text(s[i + len(delim):j]))
                    i = j + len(delim)
                    continue
        if s.startswith("---", i):
            res.append("—"); i += 3; continue
        if s.startswith("--", i):
            res.append("–"); i += 2; continue
        if s.startswith("``", i) or s.startswith("''", i):
            res.append('"'); i += 2; continue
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
        script = re.match(r"\\text(sub|super)script(?![A-Za-z])\s*", s[i:])
        if script:
            a, i = _read_arg(s, i + len(script.group(0)))
            res.append(small_script(cell_to_text(a, False), script.group(1)))
            continue
        cmd = re.match(r"\\([A-Za-z]+)(?:\*|(?![A-Za-z]))\s*", s[i:])
        cname = cmd.group(1) if cmd else None
        if cmd and cname == "hspace":
            a, i = _read_arg(s, i + len(cmd.group(0)))
            res.append(gap(a))
            continue
        if cmd and cname in ("begin", "end"):     # an environment inside a cell or a title: its content without its settings
            env, i = _read_arg(s, i + len(cmd.group(0)))
            if cname == "begin" and env in ENV_ARGS:
                i = skip_args(s, i, ENV_ARGS[env])
            res.append(" ")
            continue
        if cmd and cname in SPACES:
            res.append(" ")
            i += len(cmd.group(0))
            continue
        if cmd and cname in NO_PRINT:
            i = skip_args(s, i + len(cmd.group(1)) + 1, NO_PRINT[cname])
            continue
        if cmd and cname in PRINTS_LAST:
            a, i = _read_arg(s, skip_args(s, i + len(cmd.group(1)) + 1, PRINTS_LAST[cname]))
            res.append(cell_to_text(a, bold_markdown))
            continue
        if cmd and cname in DROP_ARGS:
            i += len(cmd.group(0))
            for _ in range(DROP_ARGS[cname]):
                _, i = _read_arg(s, i)
            continue
        if cmd and cname in DROP_NOARG:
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
            elif name == "textcolor":
                while i < len(s) and s[i] in " \t":
                    i += 1
                if i < len(s) and s[i] == "[":
                    end_opt = s.find("]", i)
                    if end_opt != -1:
                        i = end_opt + 1
                _, i = _read_arg(s, i)
                a, i = _read_arg(s, i)
                res.append(cell_to_text(a, bold_markdown))
            elif name in ("emph", "textit", "textsc", "textrm", "mbox", "shortstack", "makecell", "textsf", "textsl", "textmd",
                          "textup", "textnormal", "underline", "uline", "hbox", "fbox", "ensuremath"):
                if name in ("shortstack", "makecell"):
                    while i < len(s) and s[i] in " \t":
                        i += 1
                    if i < len(s) and s[i] == "[":
                        end_opt = s.find("]", i)
                        if end_opt != -1:
                            i = end_opt + 1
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
        res.append(" " if s[i] in "~\n" else "'" if s[i] == "`" else s[i])          # `word' prints as a word in single quotation marks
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
    src = pathlib.Path(src).resolve()
    readme = src / "00README.json"
    if readme.exists():
        for s in json.loads(readme.read_text()).get("sources", []):
            fn = s.get("filename") or ""
            if s.get("usage", "toplevel") == "toplevel" and fn.endswith(".tex"):
                cand = (src / fn).resolve()
                if cand.is_relative_to(src) and cand.is_file():
                    return cand.relative_to(src).as_posix()
    tops = [f for f in sorted(src.glob("*.tex"))
            if f.resolve().is_relative_to(src)
            and re.search(r"^[^%\n]*\\documentclass", f.read_text(errors="ignore"), re.M)
            and "\\begin{document}" in f.read_text(errors="ignore")]
    return (tops[0] if tops else sorted(src.glob("*.tex"))[0]).name
