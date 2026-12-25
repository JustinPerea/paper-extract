"""siunitx, SIunits and units: \\SI{300}{\\kelvin}, \\num{1e-3}, \\SIrange{1}{5}{\\nano\\metre}, \\unit[3]{cm} as the formula that they print.

to_formula(text) puts "\\ensuremath{300\\,\\mathrm{K}}" in the place of each command, which the rest of the harness reads as any other formula."""
import re
from texmath import find_group

PREFIX = dict(zip("quecto ronto yocto zepto atto femto pico nano micro milli centi deci deca deka hecto kilo mega giga tera peta exa zetta yotta".split(),
                  ["q", "r", "y", "z", "a", "f", "p", "n", "\\mu ", "m", "c", "d", "da", "da", "h", "k", "M", "G", "T", "P", "E", "Z", "Y"]))
UNIT = {**{k: v for k, v in (x.split(":") for x in (
    "meter:m metre:m second:s gram:g kilogram:kg kelvin:K ampere:A mole:mol candela:cd hertz:Hz newton:N pascal:Pa joule:J watt:W coulomb:C volt:V farad:F siemens:S weber:Wb "
    "tesla:T henry:H electronvolt:eV minute:min hour:h day:d liter:L litre:L bar:bar barn:b becquerel:Bq gray:Gy sievert:Sv lumen:lm lux:lx dalton:Da atomicmassunit:u byte:B bit:bit "
    "decibel:dB bel:B neper:Np steradian:sr radian:rad tonne:t hectare:ha astronomicalunit:au parsec:pc katal:kat mmHg:mmHg knot:kn gauss:G "
    "kg:kg mg:mg ug:\\mu|g ng:ng m:m km:km cm:cm mm:mm um:\\mu|m nm:nm pm:pm dm:dm s:s ms:ms us:\\mu|s ns:ns ps:ps fs:fs g:g K:K eV:eV meV:meV keV:keV MeV:MeV GeV:GeV TeV:TeV "
    "Hz:Hz kHz:kHz MHz:MHz GHz:GHz THz:THz mHz:mHz V:V mV:mV kV:kV uV:\\mu|V W:W mW:mW kW:kW uW:\\mu|W nW:nW MW:MW GW:GW Pa:Pa kPa:kPa MPa:MPa GPa:GPa J:J kJ:kJ mJ:mJ uJ:\\mu|J N:N mN:mN "
    "kN:kN A:A mA:mA uA:\\mu|A nA:nA kA:kA L:L mL:mL uL:\\mu|L l:l ml:ml ul:\\mu|l mol:mol mmol:mmol umol:\\mu|mol nmol:nmol kmol:kmol F:F pF:pF nF:nF uF:\\mu|F dB:dB h:h min:min T:T mT:mT "
    "C:C kWh:kWh GB:GB MB:MB kB:kB").split())},
    "ohm": "\\Omega ", "celsius": "°C", "degreeCelsius": "°C", "degree": "°", "percent": "\\%", "angstrom": "\\AA ", "cdot": "\\cdot ", "times": "\\times ", "arcminute": "'", "arcsecond": "''", "micron": "\\mu m",
    "kohm": "k\\Omega ", "Mohm": "M\\Omega ", "kiloohm": "k\\Omega ", "megohm": "M\\Omega ", "permille": "‰"}
UNIT = {k: v.replace("|", " ") for k, v in UNIT.items()}


def _number(n):
    n = n.strip().replace(" ", "")
    if "\\" in n and not re.search(r"\\(?:pm|times)", n):
        return n
    n = re.sub(r"\+-|\\pm", r"\\pm ", n).replace("--", "-")
    m = re.fullmatch(r"([-+<>~]*)([\d.,]*(?:\([\d.]+\)|\\pm [\d.,]+)?)(?:[eEdD]([-+]?\d+))?", n)
    if not m:
        return n
    group = lambda d: re.sub(r"(?<=\d)(?=(?:\d{3})+$)", r"\\,", d) if len(d) >= 5 else d
    whole = re.sub(r"(?<![\d.,])\d+", lambda x: group(x.group()), m.group(2))
    whole = re.sub(r"(?<=[.,])\d{5,}", lambda x: re.sub(r"(?<=\d)(?=(?<=^\d{3})|(?<=^\d{6})|(?<=^\d{9}))(?!$)", r"\\,", x.group()), whole) if re.search(r"[.,]\d{5,}", whole) else whole
    power = f"10^{{{m.group(3).lstrip('+')}}}" if m.group(3) else ""
    return m.group(1) + (whole + "\\times " if whole and power else whole) + power


def _unit(u, declared, slash):
    """The unit's symbols: \\meter\\per\\second\\squared is m\\,s^{-2}, or m/s^2 with per-mode=symbol."""
    if "\\" not in u:
        parts = [f"\\mathrm{{{x}}}" for x in re.split(r"[.~]|\\,", re.sub(r"\^\{?(-?\d+)\}?", r"}^{\1}{", u)) if x]
        return "\\,".join(parts).replace("{}", "")
    out, per, power, prefix = [], False, None, ""
    for m in re.finditer(r"\\([A-Za-z]+)\s*(?:\{(-?[\d.]+)\})?|([^\\{}\s~.]+)|\\?[.,~]", u):
        name, arg, literal = m.group(1), m.group(2), m.group(3)
        if name == "per":
            per = True
        elif name in ("squared", "cubed", "tothe"):
            if out:
                p = {"squared": "2", "cubed": "3"}.get(name, arg or "1")
                out[-1][1] = p
        elif name in ("square", "cubic", "raiseto"):
            power = {"square": "2", "cubic": "3"}.get(name, arg or "1")
        elif name in PREFIX:
            prefix += PREFIX[name]
        elif name or literal:
            said = declared.get(name) or UNIT.get(name) if name else literal
            if name and said is None:
                said = name if name.islower() is False or len(name) < 4 else f"\\text{{{name}}}"
            if name and "\\" in said and name in declared:
                said = _unit(said, {k: v for k, v in declared.items() if k != name}, slash)
            out.append([prefix + said, power or "1", per])
            per, power, prefix = False, None, ""
    text = ""
    for k, (sym, p, below) in enumerate(out):
        sym = "".join(x if x.startswith("\\") else f"\\mathrm{{{x}}}" for x in re.findall(r"\\[A-Za-z]+\s?(?:\{(?:[^{}]|\{[^{}]*\})*\})?|\\[%,;:! ]|[^\\]+", sym))
        if below and not slash:
            p = f"-{p}"
        text += ("/" if below and slash else "\\," if k else "") + sym + (f"^{{{p}}}" if p != "1" else "")
    return text


def to_formula(t):
    if not re.search(r"\\(?:SI|si|num|qty|unit|ang|SIrange|qtyrange|numrange|numlist|SIlist)(?![A-Za-z])", t):
        return t
    packages = " ".join(re.findall(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}", t))
    if not re.search(r"\bsiunitx\b|\bSIunits\b|\bunits\b", packages):
        return t
    physics = re.search(r"\bphysics\b", packages) and not re.search(r"\bsiunitx\b", packages)
    declared = {}
    for m in re.finditer(r"\\DeclareSIUnit\s*(?:\[[^\]]*\])?\s*\{?\\([A-Za-z]+)\}?\s*(?=\{)", t):
        try:
            declared[m.group(1)] = find_group(t, m.end())[0]
        except ValueError:
            pass
    slash = bool(re.search(r"per-mode\s*=\s*(?:symbol|repeated-symbol)", t))
    head = max(t.find("\\begin{document}"), 0)
    out, pos = [t[:head]], head
    count = {"SI": 2, "si": 1, "num": 1, "qty": 2, "unit": 1, "ang": 1, "SIrange": 3, "qtyrange": 3, "numrange": 2, "numlist": 1, "SIlist": 2}
    for m in re.compile(r"\\(SIrange|qtyrange|numrange|numlist|SIlist|SI|si|num|qty|unit|ang)(?![A-Za-z])\s*(\[[^\]]*\])?\s*(?=\{)").finditer(t, head):
        name, option = m.group(1), m.group(2)
        if m.start() < pos or name == "qty" and physics:
            continue
        i, args = m.end(), []
        n = count[name]
        while len(args) < n and i < len(t) and t[i] == "{":
            try:
                a, i = find_group(t, i)
            except ValueError:
                break
            args.append(a)
            j = i
            while j < len(t) and t[j] in " \t":
                j += 1
            if len(args) < n and j < len(t) and t[j] == "{":
                i = j
            elif name == "unit" and len(args) == 1 and j < len(t) and t[j] == "{" and "SIunits" in packages:         # \unit{300}{\kelvin}
                a, i = find_group(t, j)
                args.append(a)
        if len(args) < n:
            continue
        u = lambda x: _unit(x, declared, slash or "per-mode=symbol" in (option or "").replace(" ", ""))
        near = lambda x: "" if x == "°" or x.startswith("'") else "\\,"
        with_unit = lambda v, x: _number(v) + near(u(x)) + u(x)
        if name in ("SI", "qty") or name == "unit" and len(args) == 2:
            said = with_unit(args[0], args[1])
        elif name == "unit" and option and "=" not in option:
            said = with_unit(option[1:-1], args[0])
        elif name in ("si", "unit"):
            inner = re.match(r"\s*\\num\s*\{([^{}]*)\}\s*(?:~|\\,|\\ )*\s*(.*)", args[0], re.S)          # \\si{\\num{360}~\\second}
            said = with_unit(inner.group(1), inner.group(2)) if inner else u(args[0])
        elif name == "num":
            said = _number(args[0])
        elif name == "ang":
            d = args[0].split(";") + ["", ""]
            said = "".join(_number(v) + s for v, s in zip(d, ("°", "'", "''")) if v.strip())
        elif name in ("SIrange", "qtyrange"):
            said = with_unit(args[0], args[2]) + "\\text{ to }" + with_unit(args[1], args[2])
        elif name == "numrange":
            said = _number(args[0]) + "\\text{ to }" + _number(args[1])
        else:
            vals = [_number(v) if name == "numlist" else with_unit(v, args[1]) for v in args[0].split(";")]
            said = ("\\text{, }".join(vals[:-1]) + ("\\text{ and }" if len(vals) == 2 else "\\text{, and }") if len(vals) > 1 else "") + vals[-1]
        out += [t[pos:m.start()], f"\\ensuremath{{{said}}}"]
        pos = i
    return "".join(out) + t[pos:]
