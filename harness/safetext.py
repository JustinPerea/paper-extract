"""Text of a paper in our own Markdown files: a paper can be written by anybody, and what it says must not become HTML or a link of ours in a report that somebody trusts."""
import re


def code(t):
    """A piece of the paper's text as code on one line. A backtick inside would end it, so it becomes an apostrophe."""
    return "`" + " ".join(str(t).replace("`", "'").split()) + "`"


def _runs(line):
    """The line in pieces: (text, whether it is code). A run of backticks without a partner is text."""
    out, at, k = [], 0, 0
    while k < len(line):
        if line[k] == "\\":
            k += 2
            continue
        if line[k] != "`":
            k += 1
            continue
        n = k
        while n < len(line) and line[n] == "`":
            n += 1
        end = next((m.start() for m in re.finditer(r"`+", line[n:]) if len(m.group()) == n - k), None)
        if end is None:
            k = n
            continue
        end += n + n - k
        out += [(line[at:k], False), (line[k:end], True)]
        at = k = end
    return [*out, (line[at:], False)]


def harmless(text):
    """A whole report, in which no HTML and no link works. Everything we write goes through this last, whatever it quotes; our reports have no HTML and no links of their own."""
    def safe(t):
        t = re.sub(r"<(?=[A-Za-z/!?])", "&lt;", t)
        t = re.sub(r"(?<!\\)`", "&#96;", t)
        t = re.sub(r"\](?=\s*[(\[:])", "&#93;", t)
        return re.sub(r"(?i)\b(https?|ftp|mailto|xmpp|www)(:|\.)", lambda m: m.group(1) + f"&#{ord(m.group(2))};", t)
    return "\n".join("".join(t if is_code else safe(t) for t, is_code in _runs(l)) for l in text.split("\n"))


# what Markdown reads as HTML: an opening or closing tag with its attributes, a comment, a declaration. "a < b" and "i<j, k" are none
_TAG = re.compile(r"(?<!\\)<(?=[A-Za-z][A-Za-z0-9-]*(?:\s+[A-Za-z_:][\w:.-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*\s*/?>|/[A-Za-z][A-Za-z0-9-]*\s*>"
                  r"|!--|\?|![A-Za-z]|!\[CDATA\[)")
# at the start of a line some names open HTML without the closing sign
_TAG_LINE = re.compile(r"(?m)^([ >\t]*(?:[-*+]|\d+[.)])?[ \t]*)<(?=/?[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$))")


def no_html(md):
    r"""paper.md's text with every tag escaped (\<img ...>), outside code. A paper that prints "<EOS>" keeps it, where a reader of Markdown would drop it as an unknown tag."""
    out, fence = [], None
    for line in md.split("\n"):
        m = re.match(r"[ >\t]*(`{3,}|~{3,})", line)
        if fence:
            fence = None if m and m.group(1).startswith(fence) and not line.strip(" >\t`~") else fence
            out.append(line)
        elif m:
            fence = m.group(1)
            out.append(line)
        elif line.startswith("    "):
            out.append(line if not out or not out[-1].strip() or out[-1].startswith("    ") else _no_tags(line))
        else:
            out.append(_no_tags(line))
    # a tag can go on over the end of a line
    return "\n".join(out)


def _no_tags(line):
    line = _TAG_LINE.sub(r"\1\\<", line)
    return "".join(t if is_code else re.sub(r"(?<!\\)<(?=/?[A-Za-z][\w-]*$)", r"\\<", _TAG.sub(r"\\<", t)) for t, is_code in _runs(line))


def no_links(t):
    """Text that is no Markdown yet, with brackets that make no link: \\](."""
    return re.sub(r"(?<!\\)\](?=\s*[(\[:])", r"\\]", t)
