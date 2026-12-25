"""What works in our finished Markdown files as HTML or as a link, by pandoc's reading of GitHub's Markdown.

safetext.py writes the files. This is the judge, and none of it is our own reading of Markdown: pandoc makes a syntax tree, and only what we write ourselves may be in it. We write no HTML and
no pictures. A link has to show the address it leads to, or its address has to be in the list of the converter (work/links.json)."""
import json
import re
import shutil
import subprocess
import urllib.parse

import safetext

SECONDS = 120
_SHOWS = re.compile(r"(?i)^(?:https?://|ftp://|mailto:)")
_plain = lambda t: urllib.parse.unquote(_SHOWS.sub("", t))          # pandoc writes %C3%A9 where the text has an é


def _said(x):
    """The words of a part of the tree."""
    if isinstance(x, list):
        return "".join(map(_said, x))
    if not isinstance(x, dict):
        return ""
    kind, c = x.get("t"), x.get("c")
    return c if kind == "Str" else " " if kind in ("Space", "SoftBreak", "LineBreak") else c[1] if kind in ("Code", "Math") else "" if kind == "Note" else _said(c)


def tree(md):
    """pandoc's syntax tree of this Markdown, or None without pandoc."""
    if not shutil.which("pandoc"):
        return None
    cp = subprocess.run(["pandoc", "--sandbox", "-f", "gfm", "-t", "json"], input=md, capture_output=True, text=True, timeout=SECONDS)
    if cp.returncode:
        raise RuntimeError(f"pandoc cannot read the file: {cp.stderr.strip()[:200]}")
    return json.loads(cp.stdout)["blocks"]


def works(md, links=(), addresses=True):
    """[(what it is, the text of it)] of everything in this Markdown that we did not write; None without pandoc. links: addresses that a link with other words may have; addresses:
    whether an address that is printed may be a link to itself."""
    found = [("a character that nobody sees", hex(ord(c))) for c in dict.fromkeys(md) if c != "\n" and safetext.clean(c) != c]
    try:
        todo = [tree(md)]
    except (RuntimeError, subprocess.TimeoutExpired, ValueError, RecursionError) as ex:
        return [*found, ("a file that pandoc cannot judge", f"{type(ex).__name__}: {ex}"[:200])]
    if todo == [None]:
        return None
    while todo:
        x = todo.pop()
        if isinstance(x, list):
            todo += x[::-1]
            continue
        if not isinstance(x, dict):
            continue
        kind, c = x.get("t"), x.get("c")
        if kind in ("RawInline", "RawBlock"):
            found.append(("HTML", c[1]))
        elif kind == "Image":
            found.append(("a picture", c[2][0]))
        elif kind == "Link":
            shown, (address, title) = "".join(_said(c[1]).split()), c[2]
            itself = _SHOWS.match(address) and _plain(address) in (_plain(shown), "doi.org/" + shown, "arxiv.org/abs/" + shown)          # the number of a DOI says where it leads
            if title or not (address in links and _SHOWS.match(address) or addresses and itself):
                found.append(("a link", f"{shown} -> {address}"))
        todo += [v for v in x.values() if isinstance(v, (dict, list))]
    return found
