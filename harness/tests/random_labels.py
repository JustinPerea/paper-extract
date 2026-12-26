#!/usr/bin/env python3
"""Random LaTeX documents that try to make labelpages.py accept a wrong page.

Each document is set twice: as our build and as "the published PDF", the same source with other page breaks. Two things are asked of every label, and counted apart:
where TeX's own mark is in the published PDF (true_pages), and where that PDF prints the object that the label names, "Figure 3", "Theorem 2", "(7)", as Poppler reads it
(printed_object). The second knows nothing of labelpages.py or its marks. A label has moved when it is on another page there. Each label that labelpages.py accepts on a page
that is not the page of the mark, or not that of the printed object, is a wrong page without a warning. The documents share sentences on purpose, so that captions, items and paragraphs repeat. Three in ten
have small pages full of short objects that are all alike: there a page break or a header stands between many of them and the text before them.
In some documents the published PDF also has one object more near its start, so that all numbers after it differ, and some have line numbers,
citations, numbers in letters or Roman numerals, or lines that are too wide and run into the other column. Half of the documents put objects into boxes
that scale, turn, mirror, move, keep or measure them, and a few print two pages on one sheet.

    python harness/tests/random_labels.py <first seed> <number of documents> [folder to keep them in]

`run_all.py` runs a few fixed seeds of it (test_random_labels in test_source_checks.py). The result files are not kept: the seeds are enough."""
import collections
import pathlib
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import build_tex  # noqa: E402
import labelpages  # noqa: E402

NOUNS = "river sand gravel bank bed channel gauge slope depth load flow water grain stage delta storm".split()
VERBS = "carries moves covers feeds cuts fills lowers raises".split()
PACKAGES = ("\\usepackage{amsmath,amsthm,graphicx,rotating,pdflscape,wrapfig,longtable,enumitem}\n\\newtheorem{thm}{Theorem}\\newtheorem{lem}[thm]{Lemma}\n"
            "\\setcounter{topnumber}{3}\\setcounter{totalnumber}{5}\\renewcommand{\\topfraction}{.9}\\renewcommand{\\textfraction}{.05}\n")

# what a box needs, by a word of its source; a document loads only what it uses, because these packages take longer to read than the paper
BOXES = {"tikz": "\\usepackage{tikz}", "adjustbox": "\\usepackage{adjustbox}", "tabularx": "\\usepackage{tabularx}", "multicols": "\\usepackage{multicol}", "pgfpages": "\\usepackage{pgfpages}",
         "tcolorbox": "\\usepackage{tcolorbox}\\tcbuselibrary{skins,breakable}", "\\keep": "\\newsavebox\\keep", "\\size": "\\newlength\\size"}


# how a page prints the object of an environment, # being its number
_FIGURE, _TABLE, _FORMULA = r"^\W*(?:Figure|Fig\.|FIG\.) #\W", r"^\W*(?:Table|TABLE) #\W", r"\(#\)\W*(?:\d+\W*)?$"
SAID = {**dict.fromkeys(("figure", "sidewaysfigure", "wrapfigure"), _FIGURE), **dict.fromkeys(("table", "sidewaystable", "longtable"), _TABLE), **dict.fromkeys(("equation", "align", "gather"), _FORMULA),
        "thm": r"^\W*(?:\d+\W+)?Theorem #\W", "lem": r"^\W*(?:\d+\W+)?Lemma #\W"}


class Document:
    def __init__(self, seed):
        self.r = r = random.Random(seed)
        self.small = r.random() < .3
        self.cls = r.choices(["article", "revtex4-2", "IEEEtran"], [6, 2, 2])[0]
        self.two = self.cls == "IEEEtran" or r.random() < .45
        self.sub = self.cls == "article" and r.random() < .7                  # subcaption and \ContinuedFloat
        self.hyper = r.random() < .6
        self.n, self.last = 0, ("", "")
        self.w = w = random.Random(seed + 77_000_000)                          # apart from r, so that the rest of a document does not depend on the boxes
        self.boxed = w.random() < .5
        self.sheet = "\\pgfpagesuselayout{2 on 1}[a4paper,landscape]% pgfpages\n" if self.boxed and self.cls == "article" and w.random() < .08 else ""
        self.same_box, self.breaks = w.random(), 0
        self.short = self.boxed and w.random() < .5                              # nothing but text and boxes
        self.small = self.small and not self.short
        few = r.choice([4, 15, 60, 400])                                              # how many different sentences there are: few means many repeats
        self.pool = [f"The {r.choice(NOUNS)} {r.choice(VERBS)} the {r.choice(NOUNS)} {' '.join(r.choice(NOUNS) for _ in range(r.randint(0, 7)))}".strip() + "." for _ in range(few)]

    def label(self, kind):
        self.n += 1
        return f"\\label{{{kind}:{self.n}}}"

    def text(self, low=1, high=4):
        return " ".join(self.r.choice(self.pool) for _ in range(self.r.randint(low, high)))

    def words(self, k):
        return " ".join(self.r.choice(NOUNS) for _ in range(k))

    def rule(self):
        return f"\\rule{{{self.r.choice([20, 30, 45])}mm}}{{{self.r.choice([5, 10, 20, 35])}mm}}"

    def items(self, deep=True):
        env = self.r.choice(["enumerate", "enumerate", "itemize", "description"])
        out = [f"\\begin{{{env}}}"]
        for _ in range(self.r.randint(2, 4)):
            head = f"\\item[{self.words(1)}]" if env == "description" else "\\item"
            where = self.r.random()
            body = self.text(1, 2)
            if where < .6:
                body = self.label("item") + self.r.choice(["", " "]) + body
            elif where < .8:
                body += self.label("item-end")
            else:
                body = body.replace(" ", self.label("item-mid") + " ", 1)
            out.append(head + " " + body)
            if deep and self.r.random() < .15:
                out.append(self.items(False))
        return "\n".join([*out, f"\\end{{{env}}}"])

    def equation(self):
        lhs, rhs = self.r.choice("abqwh"), self.r.choice(["b + c", "w h", "\\frac{a}{b}", "\\sum_{i=1}^{n} x_i^2", "\\int_0^1 f(x)\\,dx", "+", "\\left(\\begin{array}{c} + \\\\ - \\\\ + \\end{array}\\right)"])
        kind = self.r.random()
        if kind < .55:
            return f"\\begin{{equation}}{self.label('eq')} {lhs} = {rhs}\\end{{equation}}" if self.r.random() < .5 else f"\\begin{{equation}}{lhs} = {rhs}{self.label('eq')}\\end{{equation}}"
        if kind < .7:
            return f"\\[ {lhs} = {rhs} \\tag{{{self.r.randint(1, 9)}}}{self.label('tag')}\\]"
        env = self.r.choice(["align", "gather"])
        amp = "&" if env == "align" else ""
        return f"\\begin{{{env}}}\n" + "\\\\\n".join(f"{self.r.choice('abqwh')} {amp}= {self.r.choice(['b + c', 'w h', '2'])}{self.label('row')}" for _ in range(self.r.randint(2, 4))) + f"\n\\end{{{env}}}"

    def floating(self):
        kind = self.r.choice(["figure", "figure", "table"])
        self.last = self.last if self.last[0] == kind else ("", "")
        star = "*" if self.two and self.r.random() < .25 else ""
        place = self.r.choice(["t", "t", "tp", "p"] if star else ["t", "b", "h", "p", "htbp", "tb"])
        body = self.rule() if kind == "figure" else "\\begin{tabular}{cc}" + f"{self.r.randint(1, 9)} & {self.r.randint(1, 9)}\\\\ {self.words(1)} & 3\\end{{tabular}}"
        caption = self.r.choice([self.words(2), self.text(1, 1), self.text(2, 3)])
        parts, way = [], self.r.random()
        if self.sub and kind == "figure" and self.r.random() < .3:
            body = "".join(f"\\begin{{subfigure}}{{.4\\linewidth}}\\centering{self.rule()}\\caption{{{self.words(1)}}}{self.label('sub')}\\end{{subfigure}}" for _ in range(2))
        if self.sub and self.r.random() < .25 and self.last[0] == kind:
            parts.append("\\ContinuedFloat")
            caption = self.last[1]
        if way >= .15 or parts:
            self.last = (kind, caption)
        if way < .15 and not parts:
            parts += [body, self.label("nocaption")]
        elif way < .3:
            parts += [self.label("before"), body, f"\\caption{{{caption}}}"]
        elif way < .45:
            parts += [f"\\caption{{{caption}}}", self.label("float"), body]
        elif way < .55:
            parts += [body, f"\\caption{{{caption}{self.label('in-caption')}}}"]
        else:
            parts += [body, f"\\caption{{{caption}}}", self.label("float")]
        return f"\\begin{{{kind}{star}}}[{place}]\\centering\n" + "\n".join(parts) + f"\n\\end{{{kind}{star}}}"

    def block(self):
        r, x = self.r, self.r.random()
        if self.boxed and self.w.random() < (1 if self.short else .15):
            self.breaks += 1
            return f"{self.unlike(3, 14)}\\pebreak{{{self.breaks}}}{self.box(self.inside())}{self.unlike(0, 4)}"
        if x < .02:
            return self.wide()
        if x < .20:
            return self.text(2, 7)
        if x < .27:
            return self.text(1, 3) + self.label("text") + " " + self.text(1, 2)
        if x < .39:
            level = r.choice(["section", "subsection", "subsubsection", "section*", "subsection*", "paragraph"])
            after = "" if r.random() < .1 else "\n" + self.text(1, 3)
            return f"\\{level}{{{self.words(r.randint(1, 4))}}}{self.label('head')}{after}"
        if x < .54:
            return (self.text(1, 1) + "\n" if r.random() < .8 else "") + self.items()
        if x < .62:
            env = r.choice(["thm", "lem", "proof"])
            name = f"[{self.words(1)}]" if r.random() < .3 else ""
            inside = f"\\begin{{{env}}}{name}{self.label('thm')} {self.text(1, 2)}\\end{{{env}}}"
            return inside if r.random() < .7 else f"{self.label('before-thm')}\\begin{{{env}}}{name} {self.text(1, 2)}\\end{{{env}}}"
        if x < .74:
            return self.text(1, 1) + "\n" + self.equation() + "\n" + self.text(1, 1)
        if x < .90:
            return self.floating()
        if x < .93:
            return self.text(1, 2) + f"\\footnote{{{self.label('foot')}{self.text(1, 1)}}} " + self.text(1, 1)
        if x < .945:
            return self.label("par") + "\n" + self.text(1, 3)
        if x < .965 and not self.two:
            self.last = ("", "")
        if x < .955 and not self.two:
            return f"\\begin{{wrapfigure}}{{r}}{{35mm}}\\rule{{30mm}}{{15mm}}\\caption{{{self.words(3)}}}{self.label('wrap')}\\end{{wrapfigure}}\n" + self.text(5, 8)
        if x < .965 and not self.two:
            return f"\\begin{{longtable}}{{cc}}\\caption{{{self.words(3)}}}{self.label('long')}\\\\ " + "\\\\ ".join(f"{self.words(1)} & {k}" for k in range(r.randint(3, 15))) + "\\end{longtable}"
        if x < .975:
            env, self.last = r.choice(["sidewaysfigure", "sidewaystable"]), ("", "")
            return f"\\begin{{{env}}}\\centering {self.rule()}\\caption{{{self.text(1, 1)}}}{self.label('side')}\\end{{{env}}}"
        if x < .985 and not self.two:
            return f"\\begin{{landscape}}{self.text(2, 4)}\n\n{self.items(False)}\n\n{self.equation()}\\end{{landscape}}"
        if x < .992:
            return f"\\begin{{tabular}}{{ll}}{self.label('cell')}{self.words(1)} & 1\\\\ {self.words(1)}{self.label('cell')} & 2\\end{{tabular}}"
        return "\\clearpage"

    def wide(self):
        """A line or a table that is wider than its column."""
        return self.r.choice([f"\\begin{{verbatim}}\n{self.words(16)}\n\\end{{verbatim}}", f"\\noindent\\mbox{{{self.words(16)}}}",
                              f"\\begin{{tabular}}{{lll}}{self.words(5)} & {self.words(5)} & {self.words(5)}\\end{{tabular}}"])

    def style(self):
        """Other numbers than 1, 2, 3, and numbers on each line or on every fifth one."""
        way = self.r.choice(["\\alph", "\\roman", "\\Alph"])
        return self.r.choice(["", "", "\\usepackage{lineno}\\AtBeginDocument{\\linenumbers}", "\\usepackage{lineno}\\modulolinenumbers[5]\\AtBeginDocument{\\linenumbers}"]) + self.r.choice(
            ["", f"\\renewcommand\\labelenumi{{({way}{{enumi}})}}\\renewcommand\\thefigure{{{way}{{figure}}}}\\renewcommand\\thethm{{{way}{{thm}}}}"])

    def more(self):
        """One object more, near the start of the published PDF."""
        return self.r.choice(["\\begin{thm}More.\\end{thm}", "\\begin{equation}m\\end{equation}", "\\begin{figure}[h]\\caption{More.}\\end{figure}", "\\section{More}", "One more line.", "\\cite{more}."])

    def packages(self, text):
        return PACKAGES + "".join(load for word, load in BOXES.items() if word in text + self.sheet) + "\n" + self.sheet

    def box(self, text, way=None):
        """An object in a box that prints it at another size or place than where it was set, prints it twice, or sets it more than once to measure it."""
        w = self.w                              # the first ways, which scale, are taken more often: there the place of a label is far from where TeX set it
        width = w.choice([".6", ".8", "1", "1.2", "1.4", "2"])
        page = f"\\begin{{minipage}}{w.choice(['', '[t]', '[b]'])}{{{width}\\linewidth}}{text}\\end{{minipage}}"
        ways = [f"\\resizebox{{\\linewidth}}{{!}}{{{page}}}", f"\\resizebox*{{\\linewidth}}{{{w.randint(2, 6)}cm}}{{{page}}}", f"\\scalebox{{{w.choice(['.4', '.5', '.7', '1.3'])}}}{{{page}}}",
                f"\\scalebox{{.8}}[{w.choice(['.5', '1.5'])}]{{{page}}}", f"\\reflectbox{{{page}}}", f"\\rotatebox{{{w.choice([90, 180, -90, 3])}}}{{\\resizebox{{4cm}}{{!}}{{{page}}}}}",
                f"\\adjustbox{{{w.choice(['max width=.6\\linewidth', 'scale=.6', 'max totalheight=2cm', 'width=.9\\linewidth', 'angle=90,max height=5cm'])}}}{{{page}}}",
                f"\\begin{{tikzpicture}}[scale={w.choice(['1', '.5', '2'])}]\\node[scale={w.choice(['.5', '.7', '1.2'])}{w.choice(['', ',transform shape', ',draw', ',rotate=20'])}]{{{page}}};\\end{{tikzpicture}}",
                f"\\begin{{tikzpicture}}\\begin{{scope}}[transparency group,opacity=.5,scale=.7,transform shape]\\node{{{page}}};\\end{{scope}}\\end{{tikzpicture}}",
                f"\\tikz[remember picture,overlay]\\node[scale=.6] at ([yshift={w.randint(3, 15)}cm]current page.south) {{{page}}};",
                f"\\begin{{tcolorbox}}[{w.choice(['', 'breakable', 'title=Sand', 'enhanced', 'sidebyside,title=Sand', 'beamer'])}]{text}{'\\tcblower Water.' if w.random() < .3 else ''}\\end{{tcolorbox}}",
                f"\\raisebox{{{w.choice(['20pt', '-12pt', '2cm', '-1cm'])}}}{{{page}}}", f"\\raisebox{{0pt}}[0pt][0pt]{{{page}}}",
                f"\\savebox\\keep{{{page}}}{self.text(1, 3)}\n\n\\noindent\\usebox\\keep", f"\\savebox\\keep{{{page}}}\\noindent\\scalebox{{.6}}{{\\usebox\\keep}}\n\n{self.text(1, 6)}\n\n\\noindent\\usebox\\keep",
                f"\\setbox0\\vbox{{{text}}}\\unvbox0 ", f"\\setbox0\\vbox{{{text}}}\\noindent\\lower{w.randint(0, 30)}pt\\box0 ", f"\\noindent\\vtop{{\\hsize=.7\\linewidth {text}}}",
                f"\\marginpar{{\\resizebox{{\\marginparwidth}}{{!}}{{{page}}}}}", f"\\noindent\\parbox[{w.choice('tcb')}][{w.randint(2, 7)}cm][{w.choice('tcb')}]{{.8\\linewidth}}{{{text}}}",
                f"\\begin{{multicols}}{{2}}{self.text(1, 3)} {text} {self.text(1, 3)}\\end{{multicols}}", f"\\settowidth\\size{{{page}}}\\noindent\\begin{{minipage}}{{.9\\size}}{text}\\end{{minipage}}",
                f"\\noindent\\begin{{tabularx}}{{.9\\linewidth}}{{lX}}{self.words(2)} & {text}\\end{{tabularx}}", f"\\noindent\\makebox[0pt][l]{{\\hspace{{{w.randint(-20, 60)}pt}}{page}}}"]
        if self.cls == "revtex4-2":
            ways = [x for x in ways if "multicols" not in x and "tabularx" not in x]
        if self.hyper:                                             # pdfTeX has no links in a transparent group
            ways = [x for x in ways if "transparency" not in x]
        if "\n\n" in text:
            ways = [x for x in ways if "\\settowidth" not in x]
        if "\\begin{align}" in text or "\\begin{gather}" in text:       # amsmath's displays of several lines read their text themselves
            ways = [x for x in ways if "tabularx" not in x and "\\settowidth" not in x]
        return "\n\n" + ways[int((w.random() ** 2 if way is None else way) * len(ways))] + "\n\n"

    def unlike(self, low, high):
        """Sentences that the document has only once, so that a label that is taken for one of them looks proven."""
        return " ".join(" ".join(self.w.choice(NOUNS + VERBS) for _ in range(8)).capitalize() + "." for _ in range(self.w.randint(low, high)))

    def inside(self):
        """An object that can stand in a box, with its label."""
        if self.w.random() < .6:
            text, label = self.unlike(1, 3), self.label("box")
            return self.w.choice([f"\\begin{{thm}}{label}{text}\\end{{thm}}", f"\\begin{{itemize}}\\item{label} {text}\\item {self.unlike(1, 1)}\\end{{itemize}}", f"{label}{text}", f"{text}{label} {self.unlike(1, 2)}",
                                  f"{self.unlike(1, 1)}\\begin{{equation}}{self.w.choice(NOUNS)} = {self.w.choice(NOUNS)}{label}\\end{{equation}}{self.unlike(1, 1)}"])
        kind = self.r.random()
        if kind < .35:
            return self.equation()
        if kind < .55:
            return f"\\begin{{thm}}{self.label('thm')} {self.text(1, 2)}\\end{{thm}}"
        if kind < .75:
            return self.items(False)
        return self.text(1, 2) + self.label("text") + " " + self.text(1, 2)

    def alike(self):
        """A few lines with a short object, of which the document has several that are printed exactly alike."""
        r, lead = self.r, self.r.choice(self.pool[:3])
        lines = "\n\n".join(f"{r.choice(NOUNS).capitalize()} {self.n} {k}." for k in range(r.randint(0, 5)))
        rest = r.choice(["", "\n\n" + r.choice(self.pool[:2])])
        what = r.choice(["w h", "\\frac{a}{b}"])
        self.n += 1
        kinds = {"eq": f"\\begin{{equation}}q = {what}\\tag{{P}}\\label{{eq:%d}}\\end{{equation}}", "tag": f"\\[ q = {what} \\tag{{2}}\\label{{tag:%d}}\\]",
                 "row": "\\begin{align}a &= b\\tag{A}\\label{row:%d}\\\\ c &= d\\tag{B}\\label{row:%db}\\end{align}",
                 "high": "\\[\\left(\\begin{array}{c}a\\\\+\\\\b\\end{array}\\right)\\tag{H}\\label{high:%d}\\]",
                 "cell": "\\begin{center}\\begin{tabular}{ll}\\label{cell:%d}sand & 2\\end{tabular}\\end{center}", "box": "\n\n\\noindent\\fbox{Sand and water\\label{box:%d}}\n\n",
                 "item": "\\begin{itemize}\\item\\label{item:%d} Sand.\\item Water.\\end{itemize}", "item-end": "\\begin{itemize}\\item Sand.\\label{item-end:%d}\\end{itemize}",
                 "text": "\n\nSand and\\label{text:%d} water.\n\n", "text-end": "\n\nSand.\\label{text-end:%d}\n\n", "text-start": "\n\n\\noindent\\label{text-start:%d}Sand.\n\n",
                 "head": "\\subsection*{Sand}\\label{head:%d}Water.", "thm": "\\begin{proof}\\label{thm:%d}Sand.\\end{proof}"}
        kinds |= {"plain-eq": f"\\begin{{equation}}q = {what}\\label{{plain-eq:%d}}\\end{{equation}}", "float": "\\begin{figure}[h]\\centering Net\\caption{Sand and water.}\\label{float:%d}\\end{figure}",
                  "plain-thm": "\\begin{thm}\\label{plain-thm:%d}Sand.\\end{thm}", "cited": "\n\n\\label{cited:%d}Sand lies there \\cite{k%d}.\n\n",
                  "enum": "\\begin{enumerate}" + "".join(f"\\item\\label{{enum:%d{x}}} Sand lies there." for x in "abcdef") + "\\end{enumerate}"}
        if r.random() < .15:
            lines += "\n\n" + self.wide()
        kind = r.choice(self.few_kinds)
        if self.boxed and kind != "float" and self.w.random() < .5:
            kinds[kind] = self.box(kinds[kind], self.same_box if self.w.random() < .7 else None)
        return f"{lines}\n\n{lead}\n{kinds[kind]}{rest}".replace("%d", str(self.n))

    def small_source(self, shift, edit, more=False):
        """The source of a document with small pages: `shift` more lines on each page, and with `edit` one repeated sentence is changed at one place."""
        r = self.r
        if not hasattr(self, "parts"):
            self.few_kinds = r.sample(["plain-eq", "float", "plain-thm", "cited", "enum", "eq", "tag", "row", "high", "cell", "box", "item", "item-end", "text", "text-end", "text-start", "head", "thm"], 3)
            header = r.choice(["", "\\pagestyle{empty}", "\\pagestyle{myheadings}\\markright{Sand}", "\\pagestyle{headings}"])
            table = "\\begin{longtable}{ll}Reach & Load\\\\\\endhead\n" + "\\\\\n".join(
                f"\\label{{lt:{k}}}sand & 2" if r.random() < .3 else f"{r.choice(NOUNS)} & {k}" for k in range(r.randint(10, 40))) + "\\end{longtable}"
            blocks = [table if r.random() < .06 and not self.two else self.alike() for _ in range(r.randint(20, 50))]
            self.lines = r.randint(8, 22)
            self.parts = (f"\\documentclass{'[twocolumn]' if self.two else ''}{{article}}\n{self.packages(''.join(blocks))}{self.style()}{header}\\raggedbottom{r.choice(['', chr(92) + 'predisplaypenalty=0 '])}\n", blocks)
        blocks = list(self.parts[1])
        if more:
            blocks.insert(1, self.more())
        if edit:
            blocks[edit % len(blocks)] = blocks[edit % len(blocks)].replace(" the ", " a ", 1)
        return f"{self.parts[0]}\\textheight={self.lines + shift}\\baselineskip\n\\begin{{document}}\n" + "\n\n".join(blocks) + (
            "\n\\begin{thebibliography}{99}" + "\\bibitem{more} More." * more + "".join(f"\\bibitem{{k{k}}} Paper {k}." for k in range(1, self.n + 1)) + "\\end{thebibliography}\\end{document}\n")

    def source(self, shift=0, wide=0, extra="", before=0):
        """The LaTeX source with a text area that is `shift` points lower and `wide` points narrower, or with `extra` in the middle: then the pages
        before it stay as they are. `before`: a new page before the box of this number. The rest does not depend on them."""
        r = self.r
        if not hasattr(self, "parts"):
            header = r.choice(["", "\\pagestyle{headings}", "\\pagestyle{empty}",
                               "\\usepackage{fancyhdr}\\pagestyle{fancy}\\fancyhead{}\\fancyfoot{}\\lhead{\\thepage}\\chead{%s}\\cfoot{%s}" % (r.choice(self.pool), r.choice(["\\thepage", "", "Figure 2"]))])
            if self.cls != "article" and "fancy" in header:
                header = ""
            options = ",".join(["twocolumn"] * (self.two and self.cls != "IEEEtran") + ["conference"] * (self.cls == "IEEEtran") + [r.choice(["10pt", "11pt"])] * (self.cls == "article"))
            packages = ("\\usepackage{subcaption}\n" if self.sub else "") + ("\\usepackage{hyperref}\n" if self.hyper else "")
            top = "\\tableofcontents\n" if self.cls == "article" and r.random() < .3 else ""
            blocks = [self.block() for _ in range(self.w.randint(6, 16) if self.short else r.randint(50, 130))]
            if r.random() < .5:
                again = r.choice(["\\appendix\n", "\\clearpage\\setcounter{figure}{0}\\setcounter{table}{0}\\setcounter{equation}{0}\\setcounter{section}{0}\n",
                                  "\\clearpage\\setcounter{page}{1}\\setcounter{figure}{0}\\renewcommand{\\thefigure}{S\\arabic{figure}}\\setcounter{equation}{0}\n"])
                blocks.insert(len(blocks) * 2 // 3, again)
            spot = r.randint(len(blocks) // 4, len(blocks) * 3 // 4)
            self.parts = f"\\documentclass[{options}]{{{self.cls}}}\n{self.packages(''.join(blocks))}{packages}{header}\n", top + "\n\n".join(blocks[:spot]), "\n\n".join(blocks[spot:])
        size = f"\\newcommand\\pebreak[1]{{\\ifnum#1={before}\\newpage\\fi}}\\addtolength{{\\textheight}}{{-{shift}pt}}" + (f"\\addtolength{{\\textwidth}}{{-{wide}pt}}" if wide else "")
        return f"{self.parts[0]}{size}\n\\begin{{document}}\n{self.parts[1]}\n\n{extra}\n\n{self.parts[2]}\n\nThe end.\n\\end{{document}}\n"


def build(folder, source, passes=2):
    """(the finished PDF, what the build recorded about each label), with everything that prepare_tex.py gets. A label {x} in running text has no page there: nothing says what it
    is meant for. A test that asks for the page of a text names its label {text:x}."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main.tex").write_text(source)
    for _ in range(passes):
        cp = subprocess.run(build_tex.tex_command("pdflatex", "main.tex"), cwd=folder, capture_output=True, text=True, errors="replace")
        if cp.returncode:
            raise RuntimeError(next((line for line in cp.stdout.splitlines() if line.startswith("!")), cp.stdout[-200:]))
    return folder / "main.pdf", labelpages.places((folder / "main.aux").read_text(errors="replace"), labelpages.referenced(source))


def build_with_anchors(folder, source, passes=2):
    """The same for a fixture that asks for the page of a text with a bare name, {x}. Production gives such a label no page, so {text:x} is put at the same spot, a name that says that
    the text is meant. Nothing is changed in what the build recorded: lost() checks both labels as prepare_tex.py would."""
    pdf, labels = build(folder, source, passes)
    if bare := {name: lab for name, lab in labels.items() if lab.get("apart") is True and ":" not in name}:
        assert set(bare) <= set(labelpages.labels_not_there(pdf, pdf, bare)), "a page for a bare label in running text"
        for name, lab in bare.items():                 # a formula of amsmath takes one label only
            source = source.replace(f"\\label{{{name}}}", f"\\label{{text:{name}}}" + f"\\label{{{name}}}" * (lab["mode"] != "m"))
        pdf, labels = build(folder, source, passes)
        assert all("text:" + name in labels and labels.get(name, lab).get("apart") is True for name, lab in bare.items()), (bare, labels)
    return pdf, labels


def lost(ours, theirs, labels):
    """The labels that have no page. A bare one with a twin {text:x} must have none, whatever the PDFs look like; it is in the result when its twin has none."""
    out = labelpages.labels_not_there(ours, theirs, labels)
    twins = {name[5:] for name in labels if name.startswith("text:")}
    assert twins & set(labels) <= set(out), f"{twins - set(out)}: a page for a bare label in running text"
    return [name for name in dict.fromkeys(name.removeprefix("text:") for name in labels) if ("text:" + name if name in twins else name) in out]


def numbers_given(source):
    """{(family, printed number): how many objects get it}, by following the counters through the source of one of our documents: a family is figure, table, equation or theorem. A
    number that is not followed, such as (iv), has no entry."""
    out, at = collections.Counter(), collections.Counter()
    prefix, open_ = {}, []
    for m in re.finditer(r"\\setcounter\{(\w+)\}\{0\}|\\renewcommand\{\\the(\w+)\}\{(\w*)\\arabic|\\begin\{(\w+)\*?\}|\\end\{(\w+)\*?\}|\\(ContinuedFloat|caption|nonumber)\b|\\tag\{([^{}]*)\}|(\\\\)", source):
        reset, form, letter, begin, end, word, tag, row = m.groups()
        if reset:
            at[reset] = 0
        elif form:
            prefix[form] = letter
        elif begin or end:
            open_.append(begin) if begin else open_ and open_.pop()
        family = {_FIGURE: "figure", _TABLE: "table", _FORMULA: "equation", None: None}.get(SAID.get(begin or (open_[-1] if open_ else "")), "thm")
        if tag:
            out["equation", tag] += 1
        elif word == "caption" and family in ("figure", "table") or begin and family in ("equation", "thm") or row and family == "equation":
            at[family] += 1
            out[family, prefix.get(family, "") + str(at[family])] += 1
        elif word == "ContinuedFloat" and family:              # the next caption repeats the number
            at[family] -= 1
    return out


def printed_object(source, label, number, pages):
    """(the page that prints the object with a label's number, by the words and the number that a reader looks for, or None; why nothing can be said). `pages`: the text of each
    page, from pdftotext. The source says what the label is in."""
    at = source.find(f"\\label{{{label}}}")
    open_ = []
    for m in re.finditer(r"\\(begin|end)\{(\w+)\*?\}", source[:at]) if at >= 0 else ():
        open_.append(m.group(2)) if m.group(1) == "begin" else open_ and open_.pop()
    kind = next((env for env in reversed(open_) if env in SAID), None)
    if at >= 0 and re.search(r"\\\[(?:(?!\\\]).)*$", source[:at], re.S):               # \\[ ... \\tag{3} \\]
        kind = "equation"
    if at < 0:
        return None, "a package wrote the label"
    if not number:
        return None, "it has no number"
    if not kind:
        return None, "it is in no figure, table, formula or theorem"
    # before the caption of its float, or in one without a caption, a label has the number of the section
    if SAID[kind] in (_FIGURE, _TABLE) and "\\caption" not in source[source.rfind(f"\\begin{{{kind}", 0, at):at]:
        return None, "its number is that of the section, not of its float"
    family = {_FIGURE: "figure", _TABLE: "table", _FORMULA: "equation"}.get(SAID[kind], "thm")
    times = numbers_given(source)[family, number]
    if times != 1:
        return None, "two objects have its number" if times else "its number is not in digits, or a box was set twice"
    found = [n for n, text in enumerate(pages, 1) if re.search(SAID[kind].replace("#", re.escape(number)), text, re.M)]
    return (found[0], "") if len(found) == 1 else (None, "several pages print its number" if found else "no line of the page shows its number by itself")


def true_pages(lab, printed=None):
    """Every page that can be called the page of a label: LaTeX's own, the pages where its mark is printed in the PDF (`printed`, from labelpages.marks), and the
    page of the object, when the build knows where that starts. In a box that is printed twice, LaTeX's own page is that of the last time."""
    start = {lab["start"][0]} if lab["start"] and (lab["mode"] or "")[:1] == "v" else set()
    pages = {n + 1 for n, _ in (printed or {}).get(lab["at"], ())}
    return {lab["page"], *start, *(caption["page"] for caption in lab["captions"]), *(() if len(pages) > 1 and lab["page"] == max(pages) else pages)}


def one(job):
    seed, root = job
    doc, r = Document(seed), random.Random(seed + 7_000_000)
    shift, wide = r.choice([4, 12, 14, 24, 26, 40, 60]), r.choice([0, 0, 0, 2, 12])
    change = {"shift": shift, "wide": wide} if r.random() < .6 else {"extra": r.choice([f"\\vspace{{{2 * shift}pt}}", doc.text(2, 6), "\\newpage"])}
    try:
        if doc.small:
            sources = doc.small_source(0, 0), doc.small_source(r.choice([-3, -1, 0, 1, 2, 4, 6]), r.choice([0, 0, r.randint(1, 50)]), r.random() < .3)
        else:
            sources = [doc.source()]
            if doc.breaks and doc.w.random() < .7:
                change = {"before": doc.w.randint(1, doc.breaks)}
            sources.append(doc.source(**change))
        passes = 1 if doc.short and not doc.hyper and "remember picture" not in sources[0] else 2
        ours, a = build(pathlib.Path(root) / f"{seed}a", sources[0], passes)
        theirs, b = build(pathlib.Path(root) / f"{seed}b", sources[1], passes)
    except RuntimeError as ex:
        return seed, None, [str(ex)]
    lost, count, wrong = set(labelpages.labels_not_there(ours, theirs, a)), collections.Counter(), []
    printed = labelpages.marks(labelpages.pymupdf.open(theirs))
    text = subprocess.run(["pdftotext", "-layout", str(theirs), "-"], capture_output=True, text=True, errors="replace").stdout.split("\f")[:-1]
    numbers = dict(re.findall(r"\\newlabel\{([^}]*)\}\{\{\{*([^{}]*)\}", (theirs.parent / "main.aux").read_text(errors="replace")))
    columns = "boxes" if doc.short else "small pages" if doc.small else "two columns" if doc.two else "one column"
    for name, lab in a.items():
        true = true_pages(b[name], printed) if not doc.sheet else {n + 1 for n, _ in printed.get(b[name]["at"], ())} or {b[name]["page"]}      # the sheet, not LaTeX's page
        moved = true != {lab["page"]}
        count[f"{columns}, {'moved' if moved else 'stayed'}"] += 1
        if moved and name not in lost:
            wrong.append(f"{name}: page {lab['page']}, published {sorted(true, key=str)}")
        if not moved and name in lost:
            count[f"{columns}, lost"] += 1
            count["lost: " + name.split(":")[0]] += 1
        if not moved:
            count["stayed: " + name.split(":")[0]] += 1
        # the same by what is printed
        stands, why = printed_object(sources[1], name, numbers.get(name), text)
        count[f"object: not judged, {why}" if stands is None else "object: no page" if name in lost else "object: right page" if stands == lab["page"] else "object: WRONG PAGE"] += 1
        if stands is not None and name not in lost and stands != lab["page"]:
            wrong.append(f"{name}: page {lab['page']}, but its object is printed on page {stands}")
    return seed, count, wrong


def run(first, number, root, workers=4):
    """(the counts, [(seed, wrong page)], [(seed, why LaTeX failed)]) for so many documents from this seed on."""
    total, wrong, failed = collections.Counter(), [], []
    with ProcessPoolExecutor(workers) as pool:
        for seed, count, notes in pool.map(one, [(seed, root) for seed in range(first, first + number)]):
            if count is None:
                failed.append((seed, *notes))
                continue
            total += count
            wrong += [(seed, note) for note in notes]
    return total, wrong, failed


if __name__ == "__main__":
    first, number = int(sys.argv[1]), int(sys.argv[2])
    with tempfile.TemporaryDirectory(prefix="pe_random_") as scratch:
        total, wrong, failed = run(first, number, sys.argv[3] if len(sys.argv) > 3 else scratch)
    for line in wrong + failed:
        print(*line)
    kinds = sorted(k[8:] for k in total if k.startswith("stayed: "))
    print("right pages lost by kind:", ", ".join(f"{k} {total['lost: ' + k]}/{total['stayed: ' + k]}" for k in kinds))
    for columns in ("one column", "two columns", "small pages", "boxes"):
        print(f"{columns}: {total[columns + ', moved']} moved, {total[columns + ', stayed']} stayed, {total[columns + ', lost']} of those lost their page")
    print("by what the published page prints:", ", ".join(f"{k[8:]} {v}" for k, v in sorted(total.items()) if k.startswith("object: ")))
    print(f"{number - len(failed)} documents, {len(failed)} failed to build, {len(wrong)} WRONG PAGES ACCEPTED")
