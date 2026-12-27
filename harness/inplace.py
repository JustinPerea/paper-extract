"""The text of paper.md against the PDF, place by place: the same words in the same order between the same neighbours.

The accounting in validate.py asks whether every printed word is somewhere in the right window. It cannot say that two words changed places, that a word is gone whose twin stands a few words
on, or that a passage was copied to another paragraph. Here every three words that follow each other in a line of paper.md have to follow each other in the PDF. Where they do not, the words
between the nearest three that do, on each side, are compared with what the PDF prints between the same six words. When the PDF does not have both near each other (a page or a float lies
between them) or the words belong to a formula with raised or lowered parts, which print in many orders, the place is left alone and counted."""
import bisect
import difflib
import functools
import itertools
import os
import re
from collections import Counter, defaultdict

G = 3
_SAME = {"fig": "figure", "figs": "figures", "eq": "equation", "eqs": "equations", "sec": "section", "tab": "table"}


def _same(a, b, other=None):
    """Whether two stretches of words are the same when only spaces, a label's short form or the raised number of a reference differ. other: the word that paper.md has for one that the
    text layer gives incompletely, or with the mark of a note."""
    a, b = [_SAME.get(w, w) for w in a], [_SAME.get(w, w) for w in b]
    if other and len(a) == len(b):
        a = [y if x != y and y in other.get(x, ()) else x for x, y in zip(a, b)]
    if "".join(a) == "".join(b):
        return True
    return len(a) == len(b) and all(x == y or x.isalpha() and re.fullmatch(re.escape(x) + r"\d{1,3}", y) or y.isalpha() and re.fullmatch(re.escape(y) + r"\d{1,3}", x) for x, y in zip(a, b))


def _names(u, v):
    """Two names that differ in their lowered part only: bertbase and bertlarge."""
    return u.isalpha() and v.isalpha() and len(os.path.commonprefix([u, v])) > 2


_PLAIN = re.compile(r"[A-Za-z]{2,}[.,;]?\s*")


def words_before(texts, words):
    """How many of words(line) stand before each of these pieces of a line, and in the whole line. words() reads a script as one with its letter, so it gets what stands before the
    piece: not all of the line for every piece, but from the last place where nothing is open, between two plain words with every bracket closed."""
    before, base, done, depth = [0], 0, 0, 0
    quote = "> " if texts and texts[0].startswith(">") else ""          # words() reads a quoted line in its own way
    for k in range(1, len(texts) + 1):
        before.append(done + len(words((quote if base else "") + "".join(texts[base:k]))))
        depth += sum((c in "{[(") - (c in "}])") for c in texts[k - 1])
        # a line without such a place is cut anyway after 200 pieces: one word may then count as two
        if k < len(texts) and (depth == 0 and _PLAIN.fullmatch(texts[k - 1]) and _PLAIN.fullmatch(texts[k]) or k - base > 200):
            base, done, depth = k, before[-1], 0
    return before


def pieces(line, words):
    """A line's words, cut after = and < too, so that the 0.1 of P_{drop}=0.1 is no script, and words_before() of them."""
    starts = [0, *(m.end() for m in re.finditer(r"\s+|[=<>≤≥≈](?=[^\s=])", line))]
    texts = [line[x:y] for x, y in zip(starts, [*starts[1:], None])]
    return texts, words_before(texts, words)


def _windows(ws, need, n, starts):
    """Of the places `starts`, in order, those where the next n words are the words of `need` in some order. The count goes along with the window."""
    out, last, off = [], None, None
    for y in starts:
        if y < 0 or y + n > len(ws):
            continue
        if last is not None and y == last + 1:
            for w, d in ((ws[last], 1), (ws[last + n], -1)):
                off[w] += d
                if not off[w]:
                    del off[w]
        else:
            off = Counter(need)
            off.subtract(ws[y:y + n])
            off = Counter({w: c for w, c in off.items() if c})
        last = y
        if not off:
            out.append(y)
    return out


def most_alike(ws, need, n):
    """(how many of the words of `need`, - the place): the first stretch of n words that has the most of them. The count goes along with the window."""
    has = Counter(ws[:n])
    score = sum((need & has).values())
    best = (score, 0)
    for k in range(1, len(ws) - n + 1):
        gone, new = ws[k - 1], ws[k + n - 1]
        if gone != new:
            score -= has[gone] <= need[gone]
            has[gone] -= 1
            has[new] += 1
            score += has[new] <= need[new]
        best = max(best, (score, -k))
    return best


def _cut_words(pw, mw, found, lo, hi, printed, in_text, hyphen):
    """A word of the PDF that paper.md writes as two ("in dependent", "with out"), or two that it writes as one ("notconnect"). The text layer itself runs words together, so
    a word counts as one when paper.md has it whole elsewhere, and as two when the PDF never prints it whole."""
    ours, starts = mw[lo:hi], lambda ws: {sum(map(len, ws[:k])): k for k in range(len(ws) + 1)}
    for x, y in found:
        theirs = pw[x:y]
        if "".join(theirs) != "".join(ours) or theirs == ours:
            continue
        a, b = starts(theirs), starts(ours)
        for whole, parts, cuts, uncut in ((theirs, ours, b, a), (ours, theirs, a, b)):
            for at, k in uncut.items():
                if k < len(whole) and len(whole[k]) >= 5 and whole[k].isalpha() and at in cuts and at + len(whole[k]) in cuts:
                    piece = parts[cuts[at]:cuts[at + len(whole[k])]]
                    if len(piece) == 2 and not hyphen(*piece) and all(p.isalpha() and len(p) > 1 for p in piece) and (
                            in_text[whole[k]] > 0 if whole is theirs else printed[whole[k]] == 0 and all(len(p) > 2 and (printed[p] > 1 or "not" in piece) for p in piece)):
                        return x, y, lo, hi
    return None


def copied(pw, mw, spans, raw=""):
    """Passages of eight words or more that paper.md's text has more often than the PDF prints them: [(place in mw, end)]."""
    n = 8
    prints, has = Counter(tuple(pw[k:k + n]) for k in range(len(pw) - n + 1)), Counter()
    places = [(k, tuple(mw[k:k + n])) for s, e in spans for k in range(s, e - n + 1)]
    for _, g in places:
        has[g] += 1
    fours, own_fours = Counter(zip(pw, pw[1:], pw[2:], pw[3:])), Counter(tuple(mw[k:k + 4]) for s, e in spans for k in range(s, e - 3))
    out, last, raw, together = [], -1, raw.replace(" ", ""), "".join(pw)
    times = functools.lru_cache(maxsize=None)(lambda t: max(raw.count(t), together.count(t)))          # a text that says the same again and again asks for it every time
    for k, g in places:
        # a page's foot can cut one of the printed copies in two: nearly all of its pieces have to be rarer in the PDF
        if 0 < prints[g] < has[g] and sum(fours[g[i:i + 4]] < own_fours[g[i:i + 4]] for i in range(n - 3)) >= n - 4 and times("".join(g)) < has[g] and sum(any(c.isalpha() for c in w) and len(w) > 2 for w in g) >= 4 \
                and not any(len(w) == 1 and w.isalpha() and w != "a" for w in g) and not re.fullmatch(r"(?:19|20)\d\d[a-z]?", g[-1]):          # no formula, and no long name with its year
            if out and k <= last + 1:
                out[-1] = (out[-1][0], k + n)
            else:
                out.append((k, k + n))
            last = k
    return out


def compare(pw, mw, spans, formula, raw="", hyphen=lambda x, y: False, other=None):
    """(differences, places compared, places left alone). spans: [(first, end)] of the lines of the paper's own text in mw; formula(a, b): whether these words of mw belong to a formula
    with scripts; raw: the PDF's words before any mark or number was left out, as one string; hyphen(x, y): whether paper.md writes x-y. A difference is (place in pw, end, place in mw, end)."""
    at = defaultdict(list)
    for k in range(len(pw) - G + 1):
        at[tuple(pw[k:k + G])].append(k)
    printed, in_text, where = Counter(pw), Counter(mw), defaultdict(list)
    for k, w in enumerate(pw):
        where[w].append(k)
    differ, compared, alone, ours_all = [], 0, 0, f" {' '.join(mw)} "
    in_raw, in_ours = (functools.lru_cache(maxsize=None)(lambda ws, t=t: f" {' '.join(ws)} " in t) for t in (raw, ours_all))

    # A phrase that the paper repeats M times stands at M places of paper.md and at M of the PDF. What is said about a place depends on its words and on the word on each side alone,
    # so of places that are the same there only the first is kept, and what was found for some words is kept too.
    def once(stretches):
        kept = {}
        for x, y in stretches:
            kept.setdefault((x == 0, y == len(pw), *pw[max(0, x - 1):y + 1]), (x, y))
        return list(kept.values())

    @functools.lru_cache(maxsize=None)
    def between(first, last, n):
        """The stretches of the PDF from the words `first` to the words `last`, of n words or up to three more or less."""
        return once((x, y + G) for x in at.get(first, ()) for y in range(max(x + 1, x + n - G - 3), min(x + n - G + 3, len(pw) - G) + 1) if tuple(pw[y:y + G]) == last)

    @functools.lru_cache(maxsize=None)
    def beside(words_, n, behind):
        """The stretches of n words that begin with these words, or end with them."""
        return once((x, x + n) if behind else (x + G - n, x + G) for x in at.get(words_, ()) if (x + n <= len(pw) if behind else x + G - n >= 0))

    @functools.lru_cache(maxsize=None)
    def by_words(words_, n, behind):
        """Those stretches by the words in them, in any order."""
        out = defaultdict(list)
        for x, y in beside(words_, n, behind):
            out[tuple(sorted(pw[x:y]))].append((x, y))
        return out
    for s, e in spans:
        good = [tuple(mw[k:k + G]) in at for k in range(s, e - G + 1)]
        k = 0
        while k < len(good):
            if good[k]:
                k += 1
                continue
            j = k
            while j < len(good) and not good[j]:
                j += 1
            a, b = (s + k - 1 if k else None), (s + j + G if j < len(good) else None)          # the span with its three words on each side
            lo, hi = s if a is None else a, e if b is None else b
            ours, k = mw[lo:hi], j
            if a is None and b is None:          # a short line, such as an entry of the reference list: its words in another order
                while lo < hi - 1 and mw[lo].isdigit():
                    lo += 1
                ours, n = mw[lo:hi], hi - lo
                need = Counter(ours)
                near = [(y, y + n) for w in [min(need, key=lambda w: printed[w])]
                        for y in _windows(pw, need, n, sorted(set(itertools.chain.from_iterable(range(max(0, z - n + 1), z + 1) for z in where.get(w, ())[:50]))))] if n >= 4 else []
                if n < 4 or not near or any(_same(pw[x:y], ours, other) for x, y in near) or formula(lo, hi):
                    alone += 1
                else:
                    differ.append((*near[0], lo, hi))
                continue
            scripts = formula(lo, hi)
            n, found = hi - lo, []
            if a is not None and b is not None:
                # "d is the" next to the place can match another "d is the": then the words a little further on
                for more in range(9):
                    for x0, y0 in dict.fromkeys(((a, b + more), (a - more, b), (a - more, b + more))):
                        if x0 >= s and y0 <= e and not found:
                            n = y0 - x0
                            found = between(tuple(mw[x0:x0 + G]), tuple(mw[y0 - G:y0]), n)
                            if more:          # further away only when all but a number or two single letters are the same, or the same words stand in another order
                                found = [(x, y) for x, y in found if y - x == n and (sum((2 + u.isalpha() if len(u) > 2 or len(v) > 2 else 1) if u != v else 0 for u, v in zip(pw[x:y], mw[x0:y0])) <= 2 or Counter(pw[x:y]) == Counter(mw[x0:y0]))]
                            if found:
                                lo, hi, ours = x0, y0, mw[x0:y0]
                    if found:
                        break
                scripts = formula(lo, hi)
            elif a is not None:
                found = beside(tuple(mw[a:a + G]), n, True)
            else:
                found = beside(tuple(mw[b - G:b]), n, False)
            # the first or the last words of a paragraph: the same words in another order, up to twenty of them
            def edge(x0, y0):
                behind = y0 == e
                return by_words(tuple(mw[x0:x0 + G] if behind else mw[y0 - G:y0]), y0 - x0, behind).get(tuple(sorted(mw[x0:y0])), [])
            if not any(_same(pw[x:y], ours, other) or Counter(pw[x:y]) == Counter(ours) for x, y in found) and (not found or a is None or b is None):
                for more in range(9):
                    for x0, y0 in ((s, (e if b is None else b) + more), ((s if a is None else a) - more, e)):
                        if s <= x0 and y0 <= e and G < y0 - x0 <= 20 and (better := edge(x0, y0)):
                            found, lo, hi, ours = better, x0, y0, mw[x0:y0]
                            break
                    else:
                        continue
                    break
            if not found:
                alone += 1
                continue
            n = hi - lo
            scripts = formula(lo, hi)
            compared += 1
            if any(_same(pw[x:y], ours, other) for x, y in found) or in_raw(tuple(ours)):
                if not scripts and (cut := _cut_words(pw, mw, found, lo, hi, printed, in_text, hyphen)):
                    differ.append(cut)
                continue
            if a is None or b is None:          # with neighbours on one side only: the same words in another order, one word more or one less, or nothing can be said
                same = [(x, y) for x, y in found if Counter(pw[x:y]) == Counter(ours) or scripts and y - x == n > G
                        and [_names(u, v) for u, v in zip(pw[x:y], ours) if u != v] == [True]]
                if not same and not scripts and n > G:
                    for x, y in found:
                        less, more = ((x + 1, y), (x - 1, y)) if a is None else ((x, y - 1), (x, y + 1))
                        if any(ours[:i] + ours[i + 1:] == pw[less[0]:less[1]] for i in range(1, n - 1) if len(ours[i]) > 1):
                            same = [less]
                        elif 0 <= more[0] and more[1] <= len(pw) and any(pw[more[0]:more[0] + i] + pw[more[0] + i + 1:more[1]] == ours for i in range(1, n) if len(pw[more[0] + i]) > 1):
                            same = [more]
                        # "extracted on 1 November 226" at the end, where the PDF has a number too, but never this one
                        elif [u == v for u, v in zip(pw[x:y], ours)].count(False) == 1 and all(u == v or u.isdigit() and v.isdigit() and len(u) > 1 for u, v in zip(pw[x:y], ours)):
                            same = [(x, y)]
                        if same:
                            break
                found = same
                if not found:
                    alone += 1
                    continue
            if scripts:          # beside raised and lowered parts: another order of the other words, or one other number or name (BERT_{BASE} for BERT_{LARGE})
                found = [(x, y) for x, y in found if y - x == n and (Counter(pw[x:y]) == Counter(ours) or [u.isdigit() and v.isdigit() for u, v in zip(pw[x:y], ours) if u != v] == [True]
                                                                     or [_names(u, v) for u, v in zip(pw[x:y], ours) if u != v] == [True])
                         and (Counter(pw[x:y]) != Counter(ours) and [u.isalpha() for u, v in zip(pw[x:y], ours) if u != v] == [True] or not any(formula(lo + i, lo + i + 1) for i in range(n) if pw[x + i] != ours[i]))]
                if not found:
                    alone += 1
                    continue
            x, y = min(found, key=lambda f: sum(((Counter(pw[f[0]:f[1]]) - Counter(ours)) + (Counter(ours) - Counter(pw[f[0]:f[1]]))).values()))
            theirs = pw[x:y]
            # what differs, with one word on each side
            i = next((i for i, (u, v) in enumerate(zip(theirs, ours)) if u != v), min(len(theirs), len(ours)))
            t = next((t for t, (u, v) in enumerate(zip(theirs[::-1], ours[::-1])) if u != v), 0)
            t = min(t, len(theirs) - i, len(ours) - i)
            core_t, core_o = theirs[max(0, i - 1):len(theirs) - t + 1], ours[max(0, i - 1):len(ours) - t + 1]
            # a number that only paper.md has can be one that was taken for the mark of a note: one word on each side is enough then
            near = 1 if i + t >= len(theirs) and all(w.isdigit() for w in ours[i:len(ours) - t]) else 2
            if in_raw(tuple(ours[max(0, i - near):len(ours) - t + near])):
                continue
            here, there = Counter(core_o), Counter(core_t)
            only = (there - here) + (here - there)
            # pieces of a formula, which the accounting looks after: only their order says something here
            one_letter = len(core_t) == len(core_o) and 1 <= sum(u != v for u, v in zip(core_t, core_o)) <= 2 and a is not None and b is not None and not scripts
            if only and not one_letter and not any(re.search("[a-z]{3}", w) for w in only) and any(len(w) == 1 and w.isalpha() and w != "a" for w in core_t[1:-1] + core_o[1:-1]) or "braced" in ours:
                alone += 1
                continue
            # a note or a label that the PDF prints between two words of the text, and paper.md in its own place
            extra = theirs[i:len(theirs) - t]
            if len(extra) > 1 and i + t >= len(ours) and in_ours(tuple(extra)):
                alone += 1
                continue
            differ.append((x, y, lo, hi))
    return differ, compared, alone


def out_of_order(places):
    """Which of these places (one for each paragraph of paper.md, where the PDF prints it) are not in the longest run that goes up: the fewest paragraphs that would have to move."""
    tails, last, before = [], [], []
    for i, p in enumerate(places):
        j = bisect.bisect_left(tails, p)
        tails[j:j + 1], last[j:j + 1] = [p], [i]
        before.append(last[j - 1] if j else None)
    stay, i = set(), last[-1] if last else None
    while i is not None:
        stay.add(i)
        i = before[i]
    return [i for i in range(len(places)) if i not in stay]


def home(pw, at, ours):
    """The stretches of the PDF where this paragraph is printed, by the place that most of its three-word pieces agree on, the best three: [(start, end)]. Of two captions that say nearly the same it is
    the right one, where a single piece fits both."""
    votes = Counter()
    for i in range(len(ours) - G + 1):
        places = at.get(tuple(ours[i:i + G]), ())
        if len(places) <= 6:
            for p in places:
                votes[(p - i) // 12] += 1
    if not votes:
        return []
    score = lambda d: votes[d] + votes[d + 1]
    best = sorted(votes, key=score, reverse=True)
    out = []
    for d in best:
        if score(d) >= max(3, 0.3 * (len(ours) - G + 1), score(best[0]) - 4) and all(abs(d - o) > 1 for o in out):
            out.append(d)
    return [(max(0, d * 12 - 12), min(len(pw), d * 12 + 24 + len(ours) + 40)) for d in out[:3]]


def at_home(pw, mw, spans, formula, raw="", other=None, own_line=()):
    """Differences between each paragraph and the PDF at the place where it is printed: a word lost from one of two captions that are nearly the same, two entries of the reference list with
    each other's titles. compare() finds the pieces of such a text in its twin. [(place in pw, end, place in mw, end)]"""
    at = defaultdict(list)
    for k in range(len(pw) - G + 1):
        at[tuple(pw[k:k + G])].append(k)
    out, ours_all = [], f" {' '.join(mw)} "
    for s, e in spans:
        ours = mw[s:e]
        if f" {' '.join(ours)} " in raw:          # printed as it stands; of several paragraphs that are nearly the same, home() does not list each one
            continue
        if 8 <= len(ours) <= 1500 and (places := home(pw, at, ours)):
            # the place that has most of its words, and of two as good ones the one with fewer differences
            out += min((_at_one(pw, mw, s, e, lo, hi, formula, raw, ours_all, other, own_line) for lo, hi in places), key=lambda f: (-round(f[0], 1), len(f[1])))[1]
    return out


def _at_one(pw, mw, s, e, lo, hi, formula, raw, ours_all, other, own_line):
    """at_home() for one paragraph, mw[s:e], and one place, pw[lo:hi]: (the share of its words that stand there, the differences)."""
    out, ours, theirs = [], mw[s:e], pw[lo:hi]
    ops = difflib.SequenceMatcher(None, theirs, ours, autojunk=False).get_opcodes()
    equal = [n for n, o in enumerate(ops) if o[0] == "equal" and o[2] - o[1] >= 2]
    share = sum(ops[n][2] - ops[n][1] for n in equal) / len(ours)
    if share >= 0.5:
        for n in range(equal[0] + 1, equal[-1]):
            kind, a, b, c, d = ops[n]
            if kind == "equal" or ops[n - 1][2] - ops[n - 1][1] < 2 or ops[n + 1][2] - ops[n + 1][1] < 2:
                continue
            printed, said = theirs[a:b], ours[c:d]
            # where nearly the whole paragraph stands here, it does not help that another one has the other word
            if _same(theirs[a - 1:b + 1], ours[c - 1:d + 1], other) or (share < 0.88 or len(ours) < 12) and f" {' '.join(ours[max(0, c - 5):d + 5])} " in raw:
                continue
            words = printed and said and all(w.isalpha() and len(w) > 3 for w in printed + said)          # names, also with a lowered part
            letter = len(printed) == len(said) == 1 and a > 0 and all(len(w) > 2 and w.isalpha() for w in (theirs[a - 1],)) and all(len(w) == 1 and w.isalpha() for w in printed + said)
            if formula(s + c, s + d) and not words:
                continue
            if not said and " ".join(printed) in own_line:          # "Preprint.", alone on its line at the foot of a page
                continue
            if not any(len(w) > 2 and w.isalpha() for w in (theirs[a - 1], theirs[b])):          # "v if n" of a formula
                continue
            if not letter and (any(len(w) == 1 and w != "a" and not w.isdigit() for w in printed + said) or not any(re.search("[a-z]{2}", w) for w in printed + said)):
                continue          # a formula, or only a number: signs.py compares those
            if len(said) > 2 and any(f" {' '.join(t)} " in raw for t in (ours[c:d + 2], ours[max(0, c - 2):d])) and printed or len(printed) > 1 and not said and f" {' '.join(printed)} " in ours_all:
                continue          # the text goes on behind something that the PDF prints in between
            if not said and len(printed) > 2 or said and len(printed) > 3 * len(said) + 3:
                continue          # a note, a head or a figure that the PDF prints in the middle of the paragraph
            out.append((lo + a - 1, lo + b + 1, s + c - 1, s + d + 1))
    return share, out


_ITEM_NUMBER = r"(?i:[a-z]|[ivxl]+|[0-9]+)"
ITEM_START = re.compile(rf"^[ \t]*(?:[-*+] +)?(?:\({_ITEM_NUMBER}\)|{_ITEM_NUMBER}\\?[.)])\s+(?=[A-Z(\"“\[])", re.M)


def printed_items(pages, norm, pw, pg, places):
    """Word offsets of printed list marks. Match each mark and five words at just one position on that page.
    The PDF can put the marker on its own line. An article or a pronoun does not have the punctuation of a mark."""
    found = set()
    for page, text in enumerate(pages, 1):
        for mark in ITEM_START.finditer(text):
            lead = norm(text[mark.start():mark.end() + 160])[:6]
            if len(lead) == 6:
                here = [z for z in places.get(tuple(lead[:5]), ()) if pw[z:z + 6] == lead and pg[z] == pg[z + 5] == page]
                if len(here) == 1:
                    found.add(here[0])
    return found


def after_each(pw, sentences, labels=frozenset(), *, marks=frozenset(), items=frozenset()):
    """Which sentences the PDF can have right behind each one: {number: {numbers}}. A repeated ending must identify one sentence.
    A short heading in labels may precede a sentence. A printed marker at one of the word offsets in marks may precede the first
    sentence of a list item in items, including when two such sentences have been exchanged behind their markers."""
    at, starts, bodies = defaultdict(list), defaultdict(list), defaultdict(list)
    for k in range(len(pw) - 4):
        at[tuple(pw[k:k + 5])].append(k)
    for n, w in enumerate(sentences):
        starts[tuple(w[:5])].append(n)
        if n in items:
            bodies[tuple(w[1:6])].append(n)

    def begins(t, k, offset=0):
        # Compare up to twelve words of the sentence, with the marker in addition when it is present.
        part = sentences[t][offset:13 if t in items else 12]
        return pw[k + offset:k + offset + len(part)] == part

    out = {}
    for n, w in enumerate(sentences):
        ends = {k for k in at.get(tuple(w[-5:]), ())}
        if len(ends) > 1:          # "and a batch size of 32" ends several sentences: this one has more words before it
            m = min(len(w), 14)
            ends = {k for k in ends if pw[k + 5 - m:k + 5] == w[-m:]}
            if not ends and n in items and len(w) <= 14:
                # A swap can leave the item number behind. Require the whole body at a single printed marker.
                ends = {k for k in at[tuple(w[-5:])] if k + 5 - len(w) in marks and pw[k + 6 - len(w):k + 5] == w[1:]}
        if len(ends) != 1:
            continue
        z = ends.pop() + 5
        for skip in range(min(9, len(pw) - z)):
            if skip and tuple(pw[z:z + skip]) not in labels and not (skip == 1 and pw[z].isdigit()):
                continue
            k = z + skip
            m = [t for t in starts.get(tuple(pw[k:k + 5]), ()) if t != n and (t not in items or k in marks) and begins(t, k)]
            # The mark belongs to the item, even after a heading. Two items can trade text while their marks stay put.
            if not m and k in marks:
                m = [t for t in bodies.get(tuple(pw[k + 1:k + 6]), ()) if t != n and begins(t, k, 1)]
            if m:
                out[n] = set(m)
                break
    return out


def spliced(words, at, ours):
    """Whether this entry of the reference list is made of pieces of different entries: read from its start, the longest piece that the PDF has in one go, then the next one. Behind a piece
    the PDF goes on with the next, also behind the foot and the head of a page. at: every four words in a row -> their places in words."""
    k, last = 0, None
    pieces = []
    while k < len(ours):
        best = max(((next((n for n, (u, v) in enumerate(zip(words[p:p + len(ours)], ours[k:])) if u != v), min(len(words) - p, len(ours) - k)), p == last, -p) for p in at.get(tuple(ours[k:k + 4]), ())), default=None)
        if best is None:
            k, last = k + 1, None if last is None else last + 1
            continue
        n, _, p = best
        pieces.append((k, -p, n))
        k, last = k + n, -p + n
    return [(a[1] + a[2], b[1], b[0]) for a, b in zip(pieces, pieces[1:]) if a[2] >= 5 and b[2] >= 5 and not -3 <= b[1] - (a[1] + a[2]) <= 120]
