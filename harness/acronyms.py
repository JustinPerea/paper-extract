"""The packages acronym, acro and glossaries: \\ac{GPU} prints "graphics processing unit (GPU)" the first time and "GPU" after that.

written_out(text) puts those words in the place of each command, in the order of the text, and takes the definitions out."""
import re
from texmath import find_group

_COMMAND = re.compile(r"\\(?:(?P<a>[Ii]?[Aa]c(?P<af>f|s|l|)(?P<ap>p|)|(?P<up>AC)(?P<uf>f|s|l|)(?P<upl>p|))|(?P<g>[Gg]ls|GLS)(?P<gp>pl|)|(?P<r>[Aa]cr)(?P<rf>short|long|full)(?P<rp>pl|))\*?\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}(?![{])")


def _optional(t, i):
    m = re.compile(r"\s*\[((?:[^\[\]{}]|\{[^{}]*\})*)\]").match(t, i)
    return (m.group(1), m.end()) if m else (None, i)


def _braced(t, i):
    m = re.compile(r"\s*\{").match(t, i)
    return find_group(t, m.end() - 1) if m else (None, i)


def _definitions(t):
    """({key: (short, long, plural of long)}, text without the definitions)."""
    found, pos = {}, 0
    pattern = re.compile(r"\\(acrodef|acro|newacro|newacronym|DeclareAcronym|acrodefplural|acroplural|newacroplural)(?![A-Za-z])\*?")
    plurals = {}
    while (m := pattern.search(t, pos)):
        kind, i = m.group(1), m.end()
        try:
            if kind == "newacronym":
                opts, i = _optional(t, i)
                key, i = _braced(t, i)
                short, i = _braced(t, i)
                long, i = _braced(t, i)
                if p := re.search(r"longplural\s*=\s*\{?([^{},]+)", opts or ""):
                    plurals[key] = p.group(1).strip()
            elif kind == "DeclareAcronym":
                key, i = _braced(t, i)
                body, i = _braced(t, i)
                value = lambda n: (v.group(1) or v.group(2) or "").strip() if (v := re.search(rf"(?:^|,)\s*{n}\s*=\s*(?:\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}|([^,{{}}]*))", body or "")) else None
                short, long = value("short"), value("long")
            else:
                key, i = _braced(t, i)
                short, i = _optional(t, i)
                long, i = _braced(t, i)
                if kind.endswith("plural"):
                    plurals[key], long = long, None
        except ValueError:
            key = long = None
        if key is None:
            pos = m.end()
            continue
        if long:
            found[key.strip()] = (short or key.strip(), long)
        if kind == "acro":           # an entry of the printed list of acronyms
            shown = f"\\item[{short or key}] {long}" if long else ""
            t = t[:m.start()] + shown + t[i:]
            pos = m.start() + len(shown)
        else:
            t = t[:m.start()] + t[i:]
            pos = m.start()
    return {k: (s, l, plurals.get(k) or l + "s") for k, (s, l) in found.items()}, t


def written_out(text):
    if not re.search(r"\\(?:acrodef|acro|newacro|newacronym|DeclareAcronym)(?![A-Za-z])", text) \
            or re.search(r"\\(?:(?:re)?newcommand|providecommand)\*?\s*\{?\\(?:ac|gls|acro|acrodef)(?![A-Za-z])|\\def\s*\\(?:ac|gls|acro|acrodef)(?![A-Za-z])", text):          # the paper's own
        return text
    known, text = _definitions(text)
    if not known:
        return text
    text = re.sub(r"\\begin\{acronym\}(?:\[[^\]]*\])?", r"\\begin{description}", text).replace("\\end{acronym}", "\\end{description}")
    used = set()

    def one(m):
        if m.group(0) == "\\acresetall" or m.group(0) == "\\glsresetall":
            used.clear()
            return ""
        c = _COMMAND.fullmatch(m.group(0))
        key = c.group(c.lastindex).strip()
        if key not in known:
            return m.group(0)
        short, long, longs = known[key]
        form = {"f": "full", "s": "short", "l": "long"}.get(c["af"] or c["uf"] or "", c["rf"] or "")
        many = bool(c["ap"] or c["upl"] or c["gp"] or c["rp"])
        if not form:
            form = "short" if key in used else "full"
            used.add(key)
        elif form == "full":
            used.add(key)
        name = c["a"] or c["g"] or c["r"] or c["up"]
        long = longs if many else long
        if name in ("Ac", "Gls", "Acr") or name.startswith("Ac"):
            long = long[:1].upper() + long[1:]
        short = f"{short}s" if many else short
        said = {"short": short, "long": long, "full": f"{long} ({short})"}[form]
        if name.lower().startswith("iac"):
            said = ("an " if re.match(r"[aeiouAEIOU]", said) else "a ") + said
        return said
    return re.sub(r"\\(?:acresetall|glsresetall)(?![A-Za-z])|" + re.sub(r"\?P<\w+>", "?:", _COMMAND.pattern), one, text)
