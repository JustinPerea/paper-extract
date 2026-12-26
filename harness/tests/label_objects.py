#!/usr/bin/env python3
"""Does a label get the page of the object that it names? Random documents in which every object has words of its own and the object of every label is known beforehand.

Labels stand in their object, right after it, before it, at its end, pages after its start, and in the text or in a formula of the section or proof that belongs to it, under names that
say what is meant and under names that do not. The truth is the page on which the published PDF prints the words of the object, as Poppler reads them. TeX's marks, LaTeX's own
\\pageref and labelpages.py have no part in it. Each label ends in one of four ways: the right page, a WRONG page, no page with its name in the warning, or no page WITHOUT a word.

    python harness/tests/label_objects.py <first seed> <number of documents> [--cli]

With --cli every document goes through build_tex.py and prepare_tex.py like a paper, and the names are read from the warning they print; without it labelpages.py is asked directly, with
the same records. The two must agree (test_objects_of_labels in test_source_checks.py)."""
import collections
import json
import pathlib
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1]), str(pathlib.Path(__file__).resolve().parent)]
import labelpages  # noqa: E402
import random_labels  # noqa: E402

HARNESS = pathlib.Path(__file__).resolve().parents[1]
SYLLABLES = "ba ce di fo gu la me ni po ru sa te vi zo ka le mi no pu ra se ti vo".split()


class Writer:
    def __init__(self, seed):
        self.r, self.n, self.objects = random.Random(seed), 0, {}

    def sentence(self, words=9):
        """A sentence of invented words, which no other sentence has."""
        return " ".join("".join(self.r.choices(SYLLABLES, k=3)) for _ in range(words)).capitalize() + "."

    def text(self, low, high):
        return " ".join(self.sentence() for _ in range(self.r.randint(low, high)))

    def label(self, names, *objects):
        """A label with one of these kinds of name, "" for none. The page is right when it prints the first words of all its objects."""
        self.n += 1
        kind = self.r.choice(names)
        name = f"{kind}:{self.n}" if kind else "".join(self.r.choices("abcdefghijk", k=2)) + str(self.n)
        self.objects[name] = [" ".join(x.split()[:3]) for x in objects]
        return f"\\label{{{name}}}"

    def block(self):
        """Some text with one object and its label."""
        r, own, words, title = self.r, self.sentence(), self.text(1, 2), self.sentence(3)[:-1]
        figure = lambda inside="": f"\\begin{{{env}}}[{r.choice(['t', 't', 'b', 'h', 'p', 'tb'])}]\\centering\\rule{{4cm}}{{{r.choice([1, 2, 4])}cm}}\\caption{{{own}}}{inside}\\end{{{env}}}"
        env = r.choice(["figure", "figure", "table"])
        short = "fig" if env == "figure" else "tab"
        any_name = ["", "", "odd", "flow", short, "text", "sec", "thm"]
        section = f"\\subsection{{{title}}}"
        inline = lambda lab: r.choice([f"$h{lab}$", f"\\(h{lab}\\)", lab, f"\\[h{lab}\\]", f"\\mbox{{h{lab}}}"])
        long = lambda: f"{own} {self.text(1, 4)}\n\n{self.text(0, 6)}"
        theorem = lambda body: f"\\begin{{{r.choice(['thm', 'lem'])}}}{body}\\end{{THM}}"
        items = lambda body: f"\\begin{{enumerate}}\\item {self.sentence()}\\item{body}\\item {self.sentence()}\\end{{enumerate}}"
        ways = {
            "in a float": lambda: figure(self.label([short, "", "odd"], own)) + "\n\n" + words,
            "after a float": lambda: figure() + r.choice(["", "\n"]) + self.label(any_name, own) + "\n\n" + words,
            "after a heading and a float": lambda: section + "\n" + figure() + self.label(any_name, own, title) + "\n\n" + words,
            "before a float": lambda: self.label([short], own) + "\n" + figure() + "\n\n" + words,
            "after a heading": lambda: section + self.label(["sec", "", "sub"], title) + "\n" + words,
            "in the text of a section": lambda: section + "\n" + self.text(2, 12) + "\n\n" + self.sentence()[:-1] + " " + inline(self.label(["sec", "sub", "", "ssec"], title)) + " " + words,
            "at the start of a theorem": lambda: theorem(self.label(["thm", "", "lem"], own) + long()),
            "at the end of a theorem": lambda: theorem(long() + self.label(["thm", "", "lem"], own)),
            "in the proof": lambda: theorem(own) + "\\begin{proof}" + self.text(1, 9) + "\n\n" + self.sentence()[:-1] + " " + inline(self.label(["thm", "", "lem"], own)) + ".\\end{proof}",
            "at the start of an item": lambda: items(self.label(["it", "", "step"], own) + " " + long()),
            "at the end of an item": lambda: items(" " + long() + self.label(["it", "", "step"], own)),
            "at the end of a footnote": lambda: words + f"\\footnote{{{own} {self.text(0, 3)}{self.label(['fn', ''], own)}}} {self.sentence()}",
            "of a formula": lambda: words + f"\\begin{{equation}}\\mathrm{{{(w := self.sentence(3)[:-1]).replace(' ', '\\ ')}}}{r.choice(['', '\\tag{X' + str(self.n) + '}'])}{self.label(['eq', ''], w)}\\end{{equation}}{self.sentence()}",
            "after a group of formulas": lambda: words + f"\n\n\\begin{{subequations}}\\begin{{align}}\\mathrm{{{(w := self.sentence(3)[:-1]).replace(' ', '\\ ')}}}\\\\ {'b\\\\ ' * r.randint(1, 9)}c\\end{{align}}{self.label(['eq', ''], w)}\\end{{subequations}}{self.sentence()}",
            "of a place in the text": lambda: words + "\n\n" + self.label(["text", "line"], own) + own + " " + self.sentence(),
        }
        way = r.choice(list(ways))
        body = ways[way]()
        if "THM" in body:
            body = body.replace("{THM}", "{" + re.search(r"\\begin\{(thm|lem)\}", body)[1] + "}")
        self.where[list(self.objects)[-1]] = way
        return self.text(1, 5) + "\n\n" + body

    def document(self):
        """(the text before the page height, the text after it)."""
        self.where = {}
        hyper = self.r.choice(["", "\\usepackage{hyperref}"])
        body = "\n\n".join(self.block() for _ in range(self.r.randint(8, 16)))
        return (f"\\documentclass{self.r.choice(['', '', '[twocolumn]'])}{{article}}\\usepackage{{amsmath,amsthm}}{hyper}\\allowdisplaybreaks\\raggedbottom"
                "\\newtheorem{thm}{Theorem}\\newtheorem{lem}[thm]{Lemma}\\setlength\\textheight{", "pt}\\begin{document}\n" + body + "\n\nThe end.\n\\end{document}\n")


def printed_on(pages, words):
    """The page that prints these words, or None when a page break or a line number is in them."""
    found = [n for n, text in enumerate(pages, 1) if labelpages.letters(words) in text]
    return found[0] if len(found) == 1 else None


def one(job):
    """{(way, what a label got): how many}, the wrong and unexplained ones, and {label: its page, or None and whether it is named}."""
    seed, root, cli = job
    w = Writer(seed)
    before, after = w.document()
    height = w.r.randint(300, 560)
    other = height - w.r.choice([1, 12, 13, 24, 36, 60, 90])
    folder = pathlib.Path(root) / str(seed)
    try:
        ours, labels = random_labels.build(folder / "build", f"{before}{height}{after}")
        theirs, _ = random_labels.build(folder / "published", f"{before}{other}{after}")
    except RuntimeError as ex:
        return seed, None, [str(ex)], {}
    pages = [labelpages.letters(x) for x in subprocess.run(["pdftotext", str(theirs), "-"], capture_output=True, text=True).stdout.split("\f")[:-1]]
    if cli:
        P = folder / "paper"
        (P / "raw/src").mkdir(parents=True)
        (P / "raw/src/main.tex").write_text(f"{before}{height}{after}")
        (P / "raw/paper.pdf").write_bytes(theirs.read_bytes())
        for stage in ("build_tex.py", "prepare_tex.py"):
            cp = subprocess.run([sys.executable, "-B", str(HARNESS / stage), str(P)], capture_output=True, text=True)
            assert cp.returncode == 0, cp.stdout + cp.stderr
        got = {k: v["page"] and int(v["page"]) for k, v in json.loads((P / "work/manifest.json").read_text())["labels"].items()}
        said = next((line for line in cp.stdout.splitlines() if line.startswith("WARNING: the page in the PDF")), "")
        named = {k for k in got if re.search(rf"(?<![\w:]){re.escape(k)}(?![\w:])", said)}
    else:                 # with another number of pages, prepare_tex.py gives no label a page
        lost = set(labelpages.labels_not_there(ours, theirs, labels)) if len(pages) == len(labelpages.pymupdf.open(ours)) else set(labels)
        got, named = {k: None if k in lost else lab["page"] for k, lab in labels.items()}, lost
    count, bad = collections.Counter(), []
    for name, objects in w.objects.items():
        there = [printed_on(pages, words) for words in objects]
        page = got.get(name)
        how = ("no page, named" if name in named else "NO PAGE, NOT NAMED") if page is None else "not to be judged" if None in there else "right page" if set(there) == {page} else "WRONG PAGE"
        moved = labels[name]["page"] not in there
        count[w.where[name], how] += 1
        count["moved" if moved else "stayed", how] += 1
        if how.isupper():
            bad.append(f"{w.where[name]}, {name}: {how} {page}, its object is on {there}")
    return seed, count, bad, {name: (got.get(name), name in named) for name in w.objects}


def run(first, number, root, cli=False, workers=4):
    """(the counts, the wrong and unexplained labels, the documents that LaTeX does not build, {(seed, label): what it got})."""
    total, bad, failed, each = collections.Counter(), [], [], {}
    with ThreadPoolExecutor(workers) as pool:
        for seed, count, notes, got in pool.map(one, [(seed, root, cli) for seed in range(first, first + number)]):
            if count is None:
                failed.append((seed, *notes))
                continue
            total += count
            each |= {(seed, name): what for name, what in got.items()}
            bad += [(seed, note) for note in notes]
    return total, bad, failed, each


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pe_objects_") as scratch:
        total, bad, failed, _ = run(int(sys.argv[1]), int(sys.argv[2]), scratch, "--cli" in sys.argv)
    for line in bad + failed:
        print(*line)
    ends = "right page", "WRONG PAGE", "no page, named", "NO PAGE, NOT NAMED", "not to be judged"
    print(f"{'':30}" + "".join(f"{x:>20}" for x in ends))
    for way in sorted({way for way, _ in total}, key=lambda x: (x in ("moved", "stayed"), x)):
        print(f"{way:30}" + "".join(f"{total[way, x]:>20}" for x in ends))
    print(f"{int(sys.argv[2]) - len(failed)} documents, {len(failed)} failed to build, {len(bad)} WRONG OR UNEXPLAINED")
