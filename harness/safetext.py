r"""Text of a paper in our Markdown files. A paper can be written by anybody, and what it says must not become HTML or a link of ours in a file that somebody trusts.

Two steps. The second alone keeps the files safe; the first keeps what the paper prints readable, above all its own backslashes:

1. esc() is for text as the paper prints it, at the place where it enters our Markdown. It looks at the text only, never at a backslash that stands before a character: such a
   backslash is the paper's own, and gets one too. What our own text puts behind it, only settle() can see. rich() is esc() for our own reading of LaTeX, which marks bold text and code; link(), code() and fence() write the rest.
2. settle() writes a whole document again before it goes to a file (views.py, report()). It does not look for what is dangerous. It knows the few things that we write: fences at the
   margin, code between backticks on one line, footnote marks, addresses in <>, and links to addresses of a list. Everything else comes out as text. So a block that somebody adds
   later, or an agent's file, needs no thought. It changes nothing in what it wrote itself.

judge.py then reads the finished files with pandoc, which is not our code, and says what still works in them.

What stays as the paper has it: one star, _ and ~, which can only make text italic or strike it out, because formulas are full of them ("x_{i}^*")."""
import re
import unicodedata

PUNCTUATION = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"          # what a backslash in Markdown can stand before
_SCHEME = r"(?:https?|ftp)://"
ADDRESS = rf"(?:{_SCHEME}[A-Za-z0-9\-._~:/?#@!$&'()*+,;=%\[\]]+|mailto:[A-Za-z0-9.!#$%&'*+/=?^_{{|}}~-]+@[A-Za-z0-9.-]+)"
_ADDRESS = re.compile(ADDRESS)
_IN_ANGLES = re.compile(rf"<(?:{ADDRESS}|[A-Za-z0-9.!#$%&'*+/=?^_{{|}}~-]+@[A-Za-z0-9.-]+)>")
_LINK = re.compile(r"\[((?:[^\[\]\\]|\\.)*)\]\(([^()\s]+)\)")
_NOTE = re.compile(r"\[\^([\w-]+)\]")
# What can follow a < that opens something: a closing tag, a comment or declaration, the name of a tag, or an address. "i<I_j", "0<f_C<1" and "a < b" open nothing in any reader of
# Markdown. A name with a space behind it needs a > further on, "i<j and k>l", or stands at the beginning of a line
_OPENS = re.compile(r"<(?=[/!?]|[A-Za-z][A-Za-z0-9-]*[/>]|[A-Za-z][A-Za-z0-9+.-]*:|[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@)")
_NAMED = re.compile(r"<[A-Za-z][A-Za-z0-9-]*(?:\s|\Z)")


def _tag_bounds(s, begins, closes):
    """Find the first nonspace on the line and the last > once for all the < signs in this piece."""
    if "<" not in s:
        return -1, -1
    first = len(s) - len(s.lstrip()) if begins else -1          # only the first cell can begin the line
    last_close = len(s) if closes else s.rfind(">")          # a later cell or line can close the tag
    return first, last_close


def _opens(s, k, first, last_close):
    """Whether the < at s[k] opens something."""
    if _OPENS.match(s, k):
        return True
    if not _NAMED.match(s, k):
        return False
    if k == first:
        return True
    if k >= last_close:
        return False
    m = re.compile("[<>\"']").search(s, k + 1)          # outside quotation marks no tag has another < in it
    # ... unless it stands in an address: there it is written as &lt;, and stops nothing
    stopped = m and m[0] == "<" and not _HAS_ADDRESS.search(s, k, m.start())
    return not stopped


_EMOJI = re.compile(r":(?:[a-z][a-z0-9_+-]*|[+-]1|100|1234):")          # GitHub shows ":boat:" as a picture
_HAS_ADDRESS = re.compile(r"(?:://|www\.|@|mailto:|xmpp:)", re.I)
_ADDRESS_AT_END = re.compile(_HAS_ADDRESS.pattern + r"\S*\Z", re.I)
_ENTITY = re.compile(r"&(?=#\d{1,7};|#[xX][0-9A-Fa-f]{1,6};|[A-Za-z][A-Za-z0-9]*;)")

# Characters that nobody sees: the controls of old terminals, marks that turn the direction of the text around ("Trojan Source"), and letters that only programs read. A line break
# other than \n is one for some readers and none for others
_BREAKS = re.compile("\r\n?|[\v\f\x1c-\x1e\x85\u2028\u2029]")
_UNSEEN = re.compile("[\x00-\x08\x0e-\x1b\x1f\x7f-\x84\x86-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff\ufff9-\ufffb\U000e0000-\U000e007f]")


def clean(t):
    """The text without characters that nobody sees, and with one kind of line break."""
    t = _UNSEEN.sub("", _BREAKS.sub("\n", str(t)))
    return t.encode("utf-8", "replace").decode("utf-8") if any("\ud800" <= c <= "\udfff" for c in t) else t


def code(t):
    """A piece of the paper's text as code on one line. A backtick inside would end it, so it becomes an apostrophe."""
    return "`" + (" ".join(clean(t).replace("`", "'").split()) or " ") + "`"


def _span(t):
    """Code with the characters it has, also backticks."""
    t = " ".join(t.split())
    if not t:
        return ""
    if "`" not in t:
        return f"`{t}`"
    runs = {len(r) for r in re.findall("`+", t)}
    n = next(n for n in range(1, len(t) + 2) if n not in runs)
    return f"{'`' * n} {t} {'`' * n}"


def fence(t, kind="text"):
    """A block that keeps every character and every line break. Its fence is longer than any in the text."""
    t = clean(t)
    marks = "`" * max(3, 1 + max((len(r) for r in re.findall(r"(?m)^ {0,3}(`{3,})", t)), default=0))
    return f"{marks}{kind}\n{t}\n{marks}"


def link(shown, address):
    """A link of ours. settle() lets it through when the address is in its list; an address that is no plain one stays text."""
    address = address.replace("(", "%28").replace(")", "%29")
    return f"[{esc(shown)}]({address})" if _ADDRESS.fullmatch(address) else esc(f"{shown} ({address})")


def esc(t, start=False, cell=False, marks=False, dollars=False):
    """Text of the paper as Markdown that shows this text. start: it can stand at the beginning of a line; cell: it goes into a table; marks: it has footnote marks of ours, [^3];
    dollars: code or more text follows, in which a formula that begins here could end."""
    out = []
    lines = clean(t).split("\n")
    last_close = max((n for n, line in enumerate(lines) if ">" in line), default=-1)          # a tag can go on over the end of a line
    targets = any(line.lstrip().startswith("[") for line in lines[:-1])          # the label of a link's target can too: "[a", "b]: address"
    for n, line in enumerate(lines):
        got = _line(line, marks, n < last_close, dollars, targets)
        if start or n:
            got = _START.sub(r"\1\\", got)
        out.append(got)
    text = "\n".join(out)
    return text.replace("|", "\\|") if cell else text


# at the beginning of a line these make a heading, a quotation (our own notes are quotations), a table, a line across the page, a fence, or the target of a link
_START = re.compile(r"^(\s*)(?=#{1,6}(?:\s|$)|>|\||[-=_*][-=_*\s]*$|:?-+:?\s*\||~~~|\[[^\]]*\]:)")


def _safe(c, address):
    """A character that would begin or end something. Inside a printed address a backslash does not protect it: the address takes the backslash into itself, and the character works."""
    return f"&#{ord(c)};" if address and c != "<" else "&lt;" if address else "\\" + c


def _in_address(s, k, address):
    """Whether the character behind s[k] can belong to a printed address: from https://, www. or the @ of an e-mail address to the
    next space. "mAP@.5" is none."""
    c = s[k]
    return not c.isspace() and (address or c == "@" and s[max(0, k - 1):k].strip() and s[k + 1:k + 2].isalnum() or c == ":" and (s.startswith("://", k) or s[max(0, k - 6):k].lower().endswith(("mailto", "xmpp"))) or c == "." and s[max(0, k - 3):k].lower() == "www")


def _line(s, marks, closes, dollars=False, targets=False):
    out, k, end, address = [], 0, len(s), False
    first, last_close = _tag_bounds(s, True, closes)
    bold = s.count("**") > 1          # "***q < 0.001" alone makes no bold text
    while k < end:
        c, after = s[k], s[k + 1:k + 2]
        if marks and c == "[" and (m := _NOTE.match(s, k)):
            out.append(m[0])
            k = m.end()
            continue
        special = c == "`" or c == "<" and _opens(s, k, first, last_close) or c == "]" and (after == "(" or after == ":" and targets) or not address and (
            c == "\\" and (not after or after in PUNCTUATION) or c == "&" and _ENTITY.match(s, k) or c == "[" and after == "^" or c == "!" and after == "["
            or c == "*" and bold and "*" in (after, s[k - 1:k]) or c == "$" and not after.isspace() and (dollars or after and s.find("$", k + 1) >= 0) or c == ":" and _EMOJI.match(s, k))
        out.append(_safe(c, address) if special else c)
        address = _in_address(s, k, address)
        k += 1
    return "".join(out)


def rich(t, start=False, cell=False):
    """esc() for text that cell_to_text() has read: **bold** and `code` in it are ours. Should the paper print such marks itself, they make bold text or code and nothing else."""
    out, at, s = [], 0, clean(t)
    for m in re.finditer(r"\*\*(?=\S)([^*`\n]+?)(?<=\S)\*\*|`([^`\n]+)`", s):
        if m[2] and (_ADDRESS_AT_END.search(s[max(at, m.start() - 2000):m.start()]) or s[max(0, m.start() - 1):m.start()].strip() and _HAS_ADDRESS.search(m[2])):
            continue          # an address takes the backtick beside it into itself
        out += [s[at:m.start()], (m[1], m[2])]
        at = m.end()
    out.append(s[at:])
    text = "".join(esc(x, start=start and not n, dollars=len(out) > 1) if isinstance(x, str) else f"**{esc(x[0], dollars=True)}**" if x[0] else _span(x[1]) for n, x in enumerate(out))
    return text.replace("|", "\\|") if cell else text


def esc_with_addresses(t):
    """esc(), with each address in <>: it leads where it says."""
    out, at = [], 0
    for m in re.finditer(r"https?://\S+?(?=[.,]?(?:\s|$))", t):
        if _ADDRESS.fullmatch(m[0]):
            out += [esc(t[at:m.start()]), f"<{m[0]}>"]
            at = m.end()
    return "".join(out) + esc(t[at:])


def unescaped(t):
    """What a reader of the Markdown sees of a text without code: the text without the backslashes that only protect a character."""
    return re.sub(rf"\\([{re.escape(PUNCTUATION)}])", r"\1", t)


# ---------- the whole document ----------
_FENCE = re.compile(r"(`{3,}|~{3,})[ \t]*[\w+.-]*[ \t]*")
_LEAD = re.compile(r"(?:[ \t]*(?:>|[-+*](?=[ \t]|$)|\d{1,9}[.)](?=[ \t]|$)))*[ \t]*")
_RULE = re.compile(r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*")          # the second line of a table


def settle(md, links=(), bare=True):
    """The document written again: what we write stays, everything else is text. links: the addresses that [text](address) may have; bare=False: no address is a link to
    itself."""
    lines, out, k = clean(md).split("\n"), [], 0
    table = False
    paragraph_end, last_close, dollars, targets = -1, -1, False, False
    while k < len(lines):
        line = lines[k]
        if m := _FENCE.fullmatch(line):
            # as CommonMark reads it: the same sign, at least as often, up to three spaces before it and nothing behind it. A fence that is never closed gets its end
            close = re.compile(rf" {{0,3}}{re.escape(m[1][0])}{{{len(m[1])},}}[ \t]*")
            e = next((n for n in range(k + 1, len(lines)) if close.fullmatch(lines[n])), None)
            out += lines[k:len(lines) if e is None else e + 1]
            if e is None:
                while len(out) > 1 and not out[-1]:
                    out.pop()
                out.append(m[1])
                out += [""] * md.endswith("\n")
            k, table = len(lines) if e is None else e + 1, False
            continue
        if k > paragraph_end:          # a formula between two $ takes the backticks inside it, also over the end of a line
            paragraph_end = next((n for n in range(k, len(lines)) if not lines[n].strip()), len(lines))
            said = "\n".join(lines[k:paragraph_end])
            dollars = said.count("$") > 1 or "$" in said and "`" in said
            # the target of a link stands at the beginning of a paragraph, "[label]: address"; the label can go over the end of a line
            last_close = max((n for n in range(k, paragraph_end) if ">" in lines[n]), default=-1)
            targets = any(l[len(_LEAD.match(l)[0]):].startswith("[") for l in lines[k:paragraph_end])
        lead = _LEAD.match(line)[0]
        rest = line[len(lead):]
        if rest.startswith("~~~"):
            rest = "\\" + rest
        if "|" in rest and not table and not rest.startswith("|") and _RULE.fullmatch(rest):
            rest = "\\" + rest          # it would make a table of the line before it, and cut the code in that line in two
        table = bool(rest) and (table or rest.startswith("|"))
        cells = _cells(rest) if table else [rest]
        # a line with | that is no table for the reader is one piece there: a tag or an address can go on over the |
        done, address, closing = [], False, max((n for n, c in enumerate(cells) if ">" in c), default=-1)
        for n, c in enumerate(cells):
            done.append(_inline(c, links, bare, dollars, targets, not n, k < last_close or n < closing, address))
            address = bare and bool(_ADDRESS_AT_END.search(c) or address and not re.search(r"\s", c))
        out.append(lead + "|".join(done))
        k += 1
    return "\n".join(out)


def _cells(row):
    """A row cut at each | that is not \\|. A table is cut before anything else in it is read, also in the middle of code."""
    out, at, k = [], 0, 0
    while k < len(row):
        if row[k] == "\\":
            k += 2
            continue
        if row[k] == "|":
            out.append(row[at:k])
            at = k + 1
        k += 1
    return [*out, row[at:]]


def _shows(shown, address):
    """Whether a link says where it leads: [10.1000/7](https://doi.org/10.1000/7)."""
    return re.sub(r"^https?://(?:(?:dx\.)?doi\.org/|arxiv\.org/abs/)?", "", address) == unescaped(shown)


def _inline(s, links, bare, dollars, targets=False, begins=True, closes=True, address=False):
    out, k, end = [], 0, len(s)
    first, last_close = _tag_bounds(s, begins, closes)
    alone = set()          # lengths of runs of backticks that have no partner further on
    while k < end:
        c, after = s[k], s[k + 1:k + 2]
        if c == "\\" and after and after in PUNCTUATION:
            out.append(_safe(after, True) if address and after in "<`[]!$" else s[k:k + 2])
            address = _in_address(s, k + 1, address)
            k += 2
        elif c == "`":
            n = re.compile("`+").match(s, k).end()
            e = None if n - k in alone else next((m.end() for m in re.compile("`+").finditer(s, n) if len(m[0]) == n - k), None)
            # an address takes what stands beside it into itself, also the beginning of code: https://e.example/`x`, and x`me@e.example`
            if e is None or address or k and not s[k - 1].isspace() and _HAS_ADDRESS.search(s, n, e):
                alone |= set() if e else {n - k}
                out.append(_safe("`", address) * (n - k))
                e = None
            else:
                out.append(s[k:e])
            k = e or n
        elif c == "<" and bare and (m := _IN_ANGLES.match(s, k)):
            out.append(m[0])
            k, address = m.end(), False
        elif c == "[" and (m := _NOTE.match(s, k)):
            out.append(f"[^{m[1]}" + (_safe("]", address) if s[m.end():m.end() + 1] == "(" else "]"))
            k = m.end()
        elif c == "[" and bare and (m := _LINK.match(s, k)) and _ADDRESS.fullmatch(m[2]) and (m[2] in links or _shows(m[1], m[2])):
            out.append(f"[{_inline(m[1], (), bare, dollars, targets)}]({m[2]})")
            k, address = m.end(), False
        else:
            special = (c == "<" and _opens(s, k, first, last_close) or c == "]" and (after == "(" or after == ":" and targets) or c == "!" and after == "[" or c == "$" and dollars and after and not after.isspace())
            was, address = address, _in_address(s, k, address)
            # in a report no address is a link: the sign that makes it one is written as an entity
            out.append(_safe(c, was) if special else f"&#{ord(c)};" if not bare and address and not was and c in ":.@" else c)
            address = address and bare
            k += 1
    return "".join(out)


def report(text):
    """A whole report, in which no HTML and no link works, whatever it quotes."""
    return settle(text, bare=False)


harmless = report


def known_addresses(*texts):
    """The addresses that these texts print."""
    out = set()
    for t in texts:
        for m in _ADDRESS.finditer(unicodedata.normalize("NFKC", t or "")):
            # the point of a sentence, or the number of the next reference, "[44]", can stand right behind one
            for a in (m[0], m[0].split("[")[0]):
                bare = a.rstrip(".,;:)]'")
                out |= {a, bare, bare.rstrip("/"), bare.rstrip("/") + "/"}
    return out
