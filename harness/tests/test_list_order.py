"""Tests of the order of sentences in lists whose items carry printed marks: iv., b., 4. Every document here is our own, and each case runs the whole validate.py.

On its own: .venv/bin/python harness/tests/test_list_order.py [part of a test's name ...], or python -m unittest harness/tests/test_list_order.py
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HARNESS = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HARNESS), str(HARNESS / "tests")]
from needs import FAILED, SKIPPED, Skip, attempt, summary  # noqa: E402
from test_first_run import FILLER, PY, _paragraph, pdf_paper  # noqa: E402

INTRO = "The crews agreed on two simple rules before the season."
KEEP = "Keep the boats close to the harbour wall."
LAMP = "Check every lamp before the evening tide."          # with its mark eight words, as many as a heading may have
WHERE = "Where these habits hold the crews come home safely each night."
LATER = "Later that year the town built a second pier."
SAID = "order of sentences"


def paper(td, name, *lines):
    """A PDF that prints these lines below a heading and a paragraph, converted by a plain run. A line can be (text, size). The check starts at the first heading behind the title."""
    page = [(72, 80, "Boats in the Harbour", 18), (72, 120, "1 Counting", 14), *_paragraph(150, FILLER.split())]
    y = page[-1][1]
    for line in lines:
        text, size = line if isinstance(line, tuple) else (line, 10)
        y += 30
        page.append((72, y, text, size))
    P, _, md, _ = pdf_paper(td, [page], name=name)
    return P, md


def objections(P, md, name):
    """What the check of the order of sentences says of a copy of this paper with this paper.md: [(end of a sentence, what the PDF prints behind it)], or None when it passes."""
    C = P.parent / f"{P.name}_{name}"
    shutil.copytree(P, C, symlinks=True)
    (C / "out/paper.md").write_text(md)
    cp = subprocess.run([PY, "-B", str(HARNESS / "validate.py"), str(C)], capture_output=True, text=True)
    assert cp.returncode in (0, 1), (cp.returncode, cp.stderr)
    out = cp.stdout
    failed = re.search(r"(?m)^failures: (.*)", out)
    assert "**Verdict:" in out, out
    said = re.findall(r"  - L\d+: behind `… (.*?)` the PDF prints `(.*?) …`", (C / "out/validation_report.md").read_text())
    assert bool(said) == bool(failed and SAID in failed[1]), (failed and failed[1], said)
    return said or None


def exchanged(md, a, b):
    assert md.count(a) == md.count(b) == 1, (a, b, md)
    return md.replace(a, "\0").replace(b, a).replace("\0", b)


def check(td, cases):
    """cases: {name: (lines of the PDF, the two texts to exchange)}. As converted each passes, and with the two exchanged each fails."""
    def one(name):
        lines, a, b = cases[name]
        P, md = paper(td, name, *lines)
        wrong = []
        if said := objections(P, md, "right"):
            wrong.append(f"{name}: the right order fails: {said}")
        if not objections(P, exchanged(md, a, b), "exchanged"):
            wrong.append(f"{name}: the exchanged sentences pass")
        return wrong
    wrong = [w for name in cases for w in one(name)]
    assert not wrong, wrong


def rules(first, second, *between):
    return (INTRO, f"{first} {KEEP}", f"{second} {LAMP}", *between, WHERE, LATER), KEEP, LAMP


def test_roman_and_arabic_marks(td):
    """Two items of a list in the printed order pass, and with their sentences exchanged behind the marks they fail: with iv. and v. as with 4. and 5."""
    check(td, {"roman": rules("iv.", "v."), "arabic": rules("4.", "5.")})


def test_other_marks(td):
    """The same with whole items exchanged, with capital Roman numbers, with letters, and with a heading behind the list that starts with a Roman number itself."""
    check(td, {"whole_items": (rules("iv.", "v.")[0], f"iv. {KEEP}", f"v. {LAMP}"), "capitals": rules("IV.", "V."), "letters": rules("a.", "b."),
               "heading_behind": rules("iv.", "v.", ("IV. Results", 14))})


def test_parenthesized_marks(td):
    """Parentheses keep the mark attached to the sentence. Compare the words behind it, including in a swap."""
    check(td, {"roman_pair": rules("(iv)", "(v)"), "roman_close": rules("iv)", "v)"),
               "letters_pair": rules("(a)", "(b)"), "numbers_close": rules("4)", "5)")})


def test_escaped_marks(td):
    """A period escaped for Markdown represents the same printed marker."""
    lines, a, b = rules("iv.", "v.")
    P, md = paper(td, "escaped", *lines)
    marked = md.replace("iv. " + KEEP, "iv\\. " + KEEP).replace("v. " + LAMP, "v\\. " + LAMP)
    assert "iv\\. " + KEEP in marked and "v\\. " + LAMP in marked
    assert not objections(P, marked, "right")
    assert objections(P, exchanged(marked, a, b), "swap")


def test_a_marker_in_another_list_does_not_change_a_heading(td):
    """Skipping A or I at the start of an unrelated short line would point to the later sentence with those same words."""
    cases = {}
    for letter, words in (("a", "Light guides the boats to shore"), ("i", "Count the boats at the pier")):
        lines = (f"{letter}. Record the cargo at the start of every journey.", INTRO, f"{letter.upper()} {words.lower()}", WHERE, words + ".", LATER)
        cases[letter + "_word"] = lines, WHERE, words + "."
    check(td, cases)


def test_two_items_can_have_the_same_ending(td):
    """When the last five words repeat, identify the body at its printed marker even if the markers stayed put in a swap."""
    a = "Count the boats before the tide goes out."
    b = "Check the lamps before the tide goes out."
    pairs = {"roman": ("(iv)", "(v)"), "arabic": ("4)", "5)"), "roman_period": ("iv.", "v."), "arabic_period": ("4.", "5.")}
    check(td, {name: ((INTRO, f"{first} {a}", f"{second} {b}"), a, b) for name, (first, second) in pairs.items()})


def test_item_words_can_repeat_a_label(td):
    """A short label with the same words as an item does not put the item before the intervening sentence."""
    words = "Boats at the old pier"
    check(td, {name: ((INTRO, words, WHERE, f"{mark} {words}.", LATER), WHERE, f"{mark} {words}.")
               for name, mark in (("echo", "(iv)"), ("echo_dot", "iv."))})


def test_last_item_after_a_heading(td):
    """The last two items still have a known order with a heading between them and no sentence after them."""
    a, b = "(iv) " + KEEP, "(v) " + LAMP
    check(td, {"heading_end": ((INTRO, a, ("Results", 14), b), a, b)})


def test_short_labels_are_still_skipped(td):
    """A heading, also one that starts with a Roman number, and a short line are no sentences: the next sentence stands behind them."""
    check(td, {"heading": ((INTRO, KEEP, ("Results", 14), LAMP, WHERE, LATER), KEEP, LAMP),
               "roman_heading": ((INTRO, KEEP, ("IV. Results", 14), LAMP, WHERE, LATER), KEEP, LAMP),
               "short_line": ((INTRO, KEEP, "Boats at the old pier", LAMP, WHERE, LATER), KEEP, LAMP)})


def test_letters_that_are_no_marks(td):
    """The pronoun I, "v. the control group", "C. elegans" and the initial of a name, in a paper that also has a list with i., v. and c.: the right order passes, exchanged sentences fail."""
    marks = ("i. Ring the bell at noon on market days.", "v. Count all ropes on the quay each week.", "c. Paint the old mole in the early spring.")
    own = "I walked along the pier with both of the readers."
    versus = "The rowers with lamps v. the control group came home much earlier."
    worm = "C. elegans was found in the water below the pier."
    name = "J. C. Smith wrote the first list of the harbour boats."
    check(td, {"pronoun": ((INTRO, *marks, own, versus, WHERE, LATER), own, versus),
               "initial": ((INTRO, *marks, worm, name, WHERE, LATER), worm, name)})


TESTS = [f for name, f in list(globals().items()) if name.startswith("test_")]


def load_tests(loader, tests, pattern):
    """For python -m unittest: every test above with a folder of its own."""
    def case(t):
        def run():
            with tempfile.TemporaryDirectory(prefix="pe_list_") as td:
                t(pathlib.Path(td).resolve())
        return unittest.FunctionTestCase(run, description=t.__name__)
    return unittest.TestSuite(map(case, TESTS))


def main(only=()):
    for t in TESTS:
        if only and not any(o in t.__name__ for o in only):
            continue
        with tempfile.TemporaryDirectory(prefix="pe_list_") as td:
            try:
                passed = attempt(t, pathlib.Path(td).resolve())
            except Skip as ex:
                SKIPPED.append((t.__name__, str(ex)))
                print(f"  SKIPPED  {t.__name__}: {ex}")
                continue
        if passed:
            print(f"  ok  {t.__name__}: {' '.join((t.__doc__ or '').split())}")


if __name__ == "__main__":
    main(sys.argv[1:])
    print("\n" + summary())
    sys.exit(1 if FAILED else 0)
