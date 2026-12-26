"""Is the object that a label belongs to on the same page of the published PDF as in our own build?

Two PDFs of one paper can have as many pages and still break them at other places: the fonts, the date or a style file differ. So a page
number from our build holds for the published PDF only when the object is found there. A label's number or any text near it proves nothing.

1. Where the object starts comes from LaTeX, not from the look of the page: build_tex.py records the place of every label, the start of the
   paragraph after it, and the float it is in. The object's own text is
   - the caption of its float, for every label in a float;
   - the first line of the paragraph after the label, for an item, a theorem, a heading or a label between paragraphs;
   - the row of the formula or table that the label stands in;
   - the line of a label in running text, and the words on both sides of it.
   The place is a mark in our PDF that draws nothing (marks()), so it is where the text around it is, whatever scales or moves that text. A mark that is
   not there, is printed twice or stands in something turned or mirrored gives no place.
   A label in a long table also needs the caption on its page. The place of a label is not that of the object it names. A label at the end of a theorem, an
   item or a footnote needs the whole of it, from its start on, on the page, and one right after a float the caption of that float, also when it follows a heading.
   One in running text, or in a formula without a number, has the number of its section, so the heading has to be there. hyperref links it to what was numbered
   last; when that is a float, its caption has to be there too. No name proves any of this. Only a label named text: or line: to which the paper refers
   with nothing but \\pageref stands for its place alone, and a name such as fig: helps only for a label right beside a float.
2. The text is looked for in the whole of both PDFs, in letters of the same size. Both must print it equally often, and the published PDF only
   on the label's page. The two PDFs come from one source, so one of those copies is the object. If the text stands on another page too, or
   a copy is missing or new, the label is not proven: nothing tells the copies apart. The published PDF can also have one theorem more, so
   that our Theorem 3 is its Theorem 4. The same goes for the numbers of citations and lines. So all texts that differ from this one in their numbers
   alone must be the same in both PDFs.
   There both PDFs have to print the same from that text on: every sign in the same font, size and height, for up to 800 letters or until a page or column of one of
   them ends, and the line of the label has to look the same. So a theorem counts to its end, a table with its rows and x' is not x. A formula counts from its first
   letter, and a caption to its end.
   Of captions that are equal but for their number none is proven.
   What is printed right before the label has to pass the same way: LaTeX can break the page at the label and leave the label on either side.
3. An object without text of its own, such as a figure without a caption, or with text that is printed on several pages, is proven only when
   the two PDFs look the same from their first page to the page after the label's. (That the page before and the page after are the same is not
   enough: of several figures that look alike, each can stand one page later.) The pages are drawn and compared, because letters and outlines do not tell a sign, a
   colour or a picture from another one.

A right page can be lost this way, and the report names each such label. A wrong one should not get through.
4. Pages that look the same in both PDFs do not show whether two objects that look the same have changed pages. So the object of the label must be the only one of its
   kind in our PDF, by its text and number or, without text, by its picture."""
import collections
import functools
import re
import unicodedata

import numpy as np
import pymupdf

SP = 65781.76         # TeX's unit of length in one point of a PDF
BASELINE = 1.0        # points: letters of one line stand on one line, and the mark beside them differs by rounding only
ASIDE = 3.0           # points between a mark and the text it belongs to; the columns of a page are further apart
SIZE = 0.6            # points: the same text in letters of another size, such as a heading in the table of contents, is something else
LOOK = 3.0            # points between the places of the same thing in two PDFs that look the same
PIXEL = 130           # of 255: so much a pixel can differ from all pixels around the same place. In pages of the test papers that are the same it is up to 114, because a letter
                      # is drawn at quarters of a pixel; between two signs such as + and - it is 153 and more
BLOCK = 10            # of 255: and so much the mean of 16 x 16 pixels (up to 7 there), for pale colours
ON = 800              # letters: so far the text from a label on is compared, sign by sign
SECTIONS = r"part|chapter|(?:sub)*(?:section|paragraph|appendix)|app|note"          # the counters whose number a label in running text gets; REVTeX leaves that of a note behind
# how authors name labels: fig:map, eq-loss, tab_1
FLOATS = "figure", "table", "algorithm", "algocf", "lstlisting", "listing", "scheme", "plate"
KINDS = {"heading": "sec|section|ssec|sssec|subsec|subsection|subsubsec|subsubsection|app|appendix|chap|chapter|ch|par|paragraph", "float": "fig|figure|tab|table|tbl|alg|algo|algorithm|lst|listing|scheme|plate", "formula": "eq|eqn|equation", "text": "text|line",
         "statement": "thm|theorem|lem|lemma|prop|proposition|cor|corollary|def|definition|claim|conj|conjecture|rem|remark|obs|observation|ass|assumption|item|it"}
SHIFT = 3             # points: so much further a line or drawing of a formula can stand, with other spaces or a larger index
LONG = 30             # letters: of a longer line only the first part counts, because the published PDF may end the line, and the page, earlier


def letters(text):
    """Letters and digits alone: two builds put different spaces, hyphens, capitals and symbols into the text of one line."""
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalnum())


class Printed:
    """The letters of a PDF in the order in which it prints them, with the page, place and size of each."""

    def __init__(self, path):
        self.pdf = pymupdf.open(path)
        # at: [page, where it starts along the line, where the line is, size, direction, is it the first of a line, and where it ends, with the
        # points and brackets after it, its place in self.all, its font, its own width]
        self.text, self.at, self.pages, self.marks = "", [], [], None
        self.lists, self.boxes, self.pictures, self.logs = {}, {}, {}, {}
        self.found = {}            # what alike() found
        self.signs = []            # of each page: every character with its colour, not only letters
        self.all = []              # every character that is no space, as (character, page, where its line is, its left and right end, its size); a hyphen at the end of a line is left out
        out = []
        for n, page in enumerate(self.pdf):
            first = len(out)
            self.signs.append([])
            for block in page.get_text("rawdict")["blocks"]:
                for line in block.get("lines", ()):
                    c, s = line["dir"]
                    # arXiv prints this up the margin of the first page of the published PDF only
                    if n == 0 and abs(s) > 0.9 and re.match(r"arXiv:\S+v\d", "".join(char["c"] for span in line["spans"] for char in span["chars"])):
                        continue
                    fresh = True
                    if self.all and self.all[-1][0] in "-\u00ad\u2010":
                        self.all.pop()
                    for span in line["spans"]:
                        font = span["font"].split("+")[-1]
                        for char, after in zip(span["chars"], [*span["chars"][1:], None]):
                            space = char["c"].isspace() and char["c"] >= " "           # a code below that is a sign: the piece of a tall | is a form feed in cmex10
                            if space and after and c == 1 and after["origin"][0] - char["origin"][0] < .1 * span["size"] < char["bbox"][2] - char["bbox"][0]:
                                space = False                      # the stroke of \\l, which has the code of a space in the fonts of plain TeX: the l is printed over it
                            if not space:
                                self.signs[-1].append((char["c"], span["color"]))
                                self.all.append((char["c"], n, char["origin"][1] * c - char["origin"][0] * s, char["bbox"][0], char["bbox"][2], span["size"]))
                            x, y = char["origin"]
                            edge = max(char["bbox"][0] * c + char["bbox"][1] * s, char["bbox"][2] * c + char["bbox"][3] * s)
                            for letter in letters(char["c"]):
                                out.append(letter)
                                self.at.append([n, x * c + y * s, y * c - x * s, span["size"], (round(c, 2), round(s, 2)), fresh, edge, len(self.all) - 1, font, edge - x * c - y * s])
                                fresh = False
                            if not letters(char["c"]) and not fresh and not space:
                                self.at[-1][6] = edge
            self.pages.append((first, len(out)))
        self.text = "".join(out)
        self.body = collections.Counter(a[8] for a in self.at).most_common(1)[0][0] if self.at else ""         # the font of the running text

    def printed(self, mark):
        """[(page, matrix)] of each time our build printed a mark on paper, not beside it."""
        if self.marks is None:
            self.marks = marks(self.pdf)
        size = [page.cropbox for page in self.pdf] if self.marks.get(mark) else ()
        return [(n, m) for n, m in self.marks.get(mark, ()) if -1 <= m[4] <= size[n].width + 1 and -1 <= m[5] <= size[n].height + 1]

    def point(self, n, mark):
        """Where our build put a mark, as (along the line, across it, how many times larger than normal). None when nobody can say: it is not on page n, it is
        printed more than once, as in a box that is used twice, once perhaps beside the paper, or it stands in something turned or mirrored."""
        found = self.printed(mark)
        if len(found) != 1 or found[0][0] != n or len(self.marks[mark]) > 1:                  # a second time beside the paper counts
            return None
        a, b, c, d, u, v = found[0][1]
        return (u, v, a) if a > 0 > d and abs(b) + abs(c) < 0.001 * a else None

    def beside(self, mark):
        """The line of letters closest to a mark, in whatever direction it runs, as [(first, last + 1)]: for a mark in something turned, where point() gives nothing."""
        if len(found := self.printed(mark)) != 1 or not (page := range(*self.pages[found[0][0]])):
            return []
        u, v = found[0][1][4:]
        k = min(page, key=lambda k: abs(self.at[k][1] * self.at[k][4][0] - self.at[k][2] * self.at[k][4][1] - u) + abs(self.at[k][1] * self.at[k][4][1] + self.at[k][2] * self.at[k][4][0] - v))
        on = lambda m: m in page and self.at[m][4] == self.at[k][4] and abs(self.at[m][2] - self.at[k][2]) <= BASELINE
        first, last = k, k + 1
        while on(first - 1):
            first -= 1
        while on(last):
            last += 1
        return [(first, last)]

    def rows(self, n, point, width):
        """The line at a point, or the closest ones above and below it, for a label between two lines, which stands at the left edge of its box: no further right than the
        `width` of the float."""
        if on := self.row(n, point):
            return [on]
        u, v, scale = point
        out = []
        for low, high in ((v - 12 * scale, v), (v, v + 17 * scale)):          # the text before and after a float is further away
            near = [k for k in range(*self.pages[n]) if self.at[k][4] == (1, 0) and low <= self.at[k][2] <= high and u - ASIDE <= self.at[k][1] <= u + width]
            if near:
                k = min(near, key=lambda k: abs(self.at[k][2] - v))
                out.append(self.row(n, (self.at[k][1], self.at[k][2], scale)))
        return [row for row in out if row]

    def right_after(self, k, mark):
        """Whether a mark that stands in something turned is at the line of letter k or right below it: that of a caption that ends with this letter."""
        for page, matrix in self.printed(mark):
            c, s = self.at[k][4]
            if page == self.at[k][0] and abs(matrix[5] * c - matrix[4] * s - self.at[k][2]) < 1.6 * self.at[k][3]:
                return True
        return False

    def row(self, n, point, starts=False):
        """The letters printed in one go on the line at a point of page n: (the first, the one after the last, the first after the point), or None. With
        `starts`, a paragraph starts at the point: its text goes on right of it, and an indented line begins only there."""
        if not point:
            return None
        first, last = self.pages[n]
        u, v, scale = point
        aside, indent = ASIDE * scale, 40 * scale
        on = [k for k in range(first, last) if self.at[k][4] == (1, 0) and abs(self.at[k][2] - v) <= BASELINE]
        pieces = []
        for k in on:          # what stands between two letters of a line in print order is above or below them: an index, a fraction
            if pieces and all(abs(self.at[m][2] - v) < 30 for m in range(pieces[-1][-1], k)) and k - pieces[-1][-1] < 60 and self.at[k][1] > self.at[pieces[-1][-1]][1] - ASIDE:
                pieces[-1].append(k)
            else:
                pieces.append([k])
        near, spans = [], []
        for piece in pieces:
            left, right = min(self.at[k][1] for k in piece), max(self.at[k][6] for k in piece)
            if left - (indent if starts else aside) <= u <= right + (-1 if starts else aside):
                if starts and left < u - indent:           # a paragraph starts at the point: this is a line of the other column that runs into this one
                    return None
                spans.append((left, right))
                near.append((max(left - u, u - right, 0), piece[0], piece[-1] + 1, next((k for k in piece if self.at[k][1] >= u - 0.5), piece[-1] + 1)))
        # two texts are printed over each other: a line or a table of the other column that is too wide. Nothing tells which one is the object's own
        return min(near)[1:] if near and not any(p[0] < q[1] and q[0] < p[1] for k, p in enumerate(spans) for q in spans[:k]) else None

    def step(self, k):
        """How far letter k stands from the letter printed before it: along the line, and across it."""
        return self.at[k][1] - self.at[k - 1][1], self.at[k][2] - self.at[k - 1][2]

    def whole(self, start, end):
        """The letters start to end - 1 with all signs between them, before the first and after the last one: x' is not x, and a - b is not a + b."""
        def beside(i, k):
            return 0 <= i < len(self.all) and not letters(self.all[i][0]) and self.all[i][1] == self.at[k][0] and abs(self.all[i][2] - self.at[k][2]) < 8

        first, last = self.at[start][7], self.at[end - 1][7]
        while beside(first - 1, start):
            first -= 1
        while beside(last + 1, end - 1):
            last += 1
        return unicodedata.normalize("NFKD", "".join(sign[0] for sign in self.all[first:last + 1]))          # a ligature is its letters

    def formula(self, start, first):
        """Where the formula begins that ends at letter `start`: after the last words of running text before it, not before letter `first`."""
        words = 0
        for k in range(start - 1, first - 1, -1):
            words = words + 1 if self.at[k][8] == self.body and self.text[k].isalpha() else 0
            if words == 12:
                return k + 12
        return first

    def copies(self, text, size):
        """[(its pages, all its signs, its first letter)] of every copy of `text` whose first letter has this size; a copy that goes on over a page break counts for both pages."""
        out, k = [], self.text.find(text)
        while k >= 0:
            if abs(self.at[k][3] - size) <= SIZE:
                out.append(({self.at[k][0], self.at[k + len(text) - 1][0]}, self.whole(k, k + len(text)), k))
            k = self.text.find(text, k + 1)
        return out

    def alike(self, text, size, own=(0, 0), caption=False):
        """Every copy of `text` with any number in the place of each number in it, in the order of the document. A number is `own`, the object's own one as
        (start, end), which can be a letter or a Roman numeral, and all digits, such as those of citations and line numbers, with a letter after the year
        of a citation. Digits may also be missing: some papers number every fifth line. Nothing when there is no number. A `caption` starts its line, and
        "Figure 4" in a sentence is none."""
        spans = sorted([own] * (own[1] > 0) + [m.span() for part in ((0, own[0]), (own[1], len(text))) for m in re.compile(r"\d+").finditer(text, *part)])
        if not spans or sum(end - start for start, end in spans) == len(text):
            return []
        tail, has_own = len(text), False          # where the numbers at the end begin: an index and the number of the formula can follow each other
        while spans and spans[-1][1] == tail:
            has_own, tail = has_own or spans[-1] == own, spans.pop()[0]
        pattern, last = "", 0
        for start, end in spans:
            year = (start, end) != own and end - start == 4 and end < tail
            most = max(6, end - start + 2)
            pattern += f"{re.escape(text[last:start])}({r'[^\W_]{1,6}?' if (start, end) == own else rf'\d{{0,{most}}}?[^\W_]?' if year else rf'\d{{0,{most}}}?'})"
            last = end + (year and text[end].isalpha())
        pattern, out = pattern + re.escape(text[last:tail]), []
        at_start = spans and not spans[0][0]
        # a long list asks the same for each of its items
        asked = pattern, len(text) - tail, has_own, bool(at_start) and spans[0] == own, round(size, 1), caption
        if asked in self.found:
            return self.found[asked]
        self.found[asked] = out
        for m in re.finditer(f"(?=({pattern}))", self.text):
            first, last_one = m.start(1), m.end(1)
            # the object's own number at the start or at the end is all that stands there on its line; of other numbers only the digits count, and the
            # number of a line is printed after the line, but left of it
            if at_start:
                if any(not self._one_line(k, k + 1) for k in range(first, m.end(2) - (spans[0] != own))):         # digits can be an index, below what follows
                    continue
                while first and self._one_line(first - 1, first) and (spans[0] == own or self.text[first - 1].isdigit()):
                    first -= 1
            while tail < len(text) and last_one < len(self.at) and (has_own or self.text[last_one].isdigit()) and (
                    last_one == m.end(1) and not has_own or self._one_line(last_one - 1, last_one)
                    or last_one - m.end(1) < len(text) - tail and self._right_of(last_one - 1, last_one)):
                last_one += 1
            if abs(self.at[m.start()][3] - size) <= SIZE and first == m.start(1) and (self.at[first][5] or not caption):
                out.append(self.text[first:last_one])
        return out

    def _right_of(self, k, m):
        """Whether letter m stands on the same page as k and not further left, on whatever line: the number of a formula after an index, or an index below
        another one."""
        return self.at[k][0] == self.at[m][0] and self.at[k][4] == self.at[m][4] and self.at[k][1] - 10 < self.at[m][1]

    def _one_line(self, k, m):
        """Whether two letters stand on one line of one page, the second one to the right."""
        if m >= len(self.at):
            return False
        p, q = self.at[k], self.at[m]
        return p[0] == q[0] and p[4] == q[4] and abs(p[2] - q[2]) <= BASELINE and p[1] <= q[1]

    def captioned(self, number, words):
        """The first letters of all captions with this number and text. In a list of tables the number starts the line, without the name of the object."""
        return [m.start() for m in re.finditer(re.escape(number + words[:20]), self.text) if not self.at[m.start()][5]]

    def edge(self, k):
        """Whether the running text ends before letter k: a new page or column, something turned, or a float, a footnote or the foot of the page after a wide gap."""
        if not 0 < k < len(self.at):
            return True
        p, q = self.at[k - 1], self.at[k]
        low = 2 if self.pages[q[0]][1] - k <= 4 else 4.5             # what is left of the page is its number
        return p[0] != q[0] or p[4] != q[4] or not -2 * p[3] < q[2] - p[2] < low * p[3]

    def drawn(self, start, end, text=False):
        """Where the letters start to end - 1 are drawn: the page, the place of the first letter, and a box around it with room for accents, lines and frames, less in
        running `text`, whose next lines are close. `text` is None for the number of a formula without letters, which is left of it. Nothing when they do not stand on one page from left to right."""
        at = self.at[start:end]
        if any(a[0] != at[0][0] or a[4] != (1, 0) for a in at):
            return None
        u, v = at[0][1], at[0][2]
        up, down = (.9, .3) if text else (1.1, .45)
        box = min(a[1] for a in at) - (5 if text is not None else 300), min(a[2] - up * a[3] for a in at), max(a[6] for a in at) + 5, max(a[2] + down * a[3] for a in at)
        return at[0][0], u, v, tuple(round(x) for x in (box[0] - u, box[1] - v, box[2] - u, box[3] - v))

    def figure_of(self, start, end):
        """(what drawn() gives, the boxes of all lines and drawings that hang together with the letters start to end - 1): the rules of a matrix, a frame, a sketch. What is
        nearer than a space in the text belongs to it, and letters above and below only where lines of text are never so close, but not the number to the right, which starts at letter `end`."""
        if not (place := self.drawn(start, end)):
            return None, []
        n, _, line, _ = place
        letters_at = self.at[start:end]
        area = min(a[1] for a in letters_at), line - .7 * letters_at[0][3], max(a[1] + a[9] for a in letters_at), line
        right = self.at[end][1] - 6 if end < len(self.at) and self._one_line(end - 1, end) else 1e9
        left, more, own = [box for box in self.drawings(n) if box[2] - box[0] < 400 and box[2] < right], True, set()
        while more:
            more = [box for box in left if box[0] < area[2] + 9 and box[2] > area[0] - 9 and box[1] < area[3] + box[4] and box[3] > area[1] - box[4]]
            own.update(more)
            left = [box for box in left if box not in more]
            area = min([area[0], *(b[0] for b in more)]), min([area[1], *(b[1] for b in more)]), max([area[2], *(b[2] for b in more)]), max([area[3], *(b[3] for b in more)])
        return place, [box for box in self.boxes[n] if box[4] == 3 and box in own]

    def drawings(self, n):
        """The boxes of all that page n shows, each with the distance at which another one hangs together with it: 3 points for lines, drawings and pictures, 1 for letters."""
        if n not in self.boxes:
            self.boxes[n] = [(*box, 3) for _, *box in self.log(n)] + [(x0, v - .75 * size, x1, v + .2 * size, 1) for _, m, v, x0, x1, size in self.all if m == n]
        return self.boxes[n]

    def log(self, n):
        """The kind and box of each picture, line and area that page n draws, in the order of the page."""
        if n not in self.logs:
            self.logs[n] = [(kind, *box) for kind, box in self.pdf[n].get_bboxlog() if "text" not in kind]
        return self.logs[n]

    def picture(self, n, left, right, v):
        """The box of the pictures and drawings of page n within 100 points above or below the height v, between left and right, with all that touches them; None when there is none."""
        if n not in self.pictures:                 # a scatter plot can have 100,000 of them
            x = np.array([box for box in self.drawings(n) if box[4] == 3], float).reshape(-1, 5)
            x = x[(x[:, 2] - x[:, 0] < 560) & (x[:, 3] - x[:, 1] < 760)]
            self.pictures[n] = x, *np.unique(np.round(x[:, :4]), axis=0, return_inverse=True)      # points at the same place count once
        every, x, which = self.pictures[n]
        area = None
        near = (x[:, 0] < right) & (x[:, 2] > left) & (x[:, 1] < v + 100) & (x[:, 3] > v - 100)
        while near.any():
            grown = *x[near, :2].min(axis=0), *x[near, 2:4].max(axis=0)
            if grown == area:
                break
            area = grown
            near |= (x[:, 0] < area[2] + 6) & (x[:, 2] > area[0] - 6) & (x[:, 1] < area[3] + 6) & (x[:, 3] > area[1] - 6)
        if not area:
            return None
        every = every[near[which.reshape(-1)]]
        return *map(float, every[:, :2].min(axis=0)), *map(float, every[:, 2:4].max(axis=0))

    def signs_at(self, k):
        """The signs between letter k and the one before it, each with its height over the letter whose line is nearer: f* has its star above, f_* below."""
        p, q = self.at[k - 1] if k else None, self.at[k] if k < len(self.at) else None
        out = []
        for sign, n, v, *_ in self.all[p[7] + 1 if p else 0:q[7] if q else len(self.all)]:
            out.append((sign, min((v - x[2] for x in (p, q) if x and x[0] == n and abs(v - x[2]) < 20), key=abs, default=None)))
        return out

    def pixels(self, n, u, v, box):
        z = 300 / 72                       # a line is thinner than a pixel of 150 dpi
        if n not in self.lists:            # what the page draws, read once
            self.lists[n] = self.pdf[n].get_displaylist(annots=0)
        p = self.lists[n].get_pixmap(matrix=pymupdf.Matrix(z, 0, 0, z, -u * z, -v * z), clip=pymupdf.Rect(u + box[0], v + box[1], u + box[2], v + box[3]), colorspace=pymupdf.csRGB)
        a = np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, 3).astype(np.int16)
        if n == 0:
            a[:, :max(0, round((50 - u - box[0]) * z))] = 0          # arXiv's stamp up the margin of the first page
        return a

    def look(self, n):
        """What page n shows: the places of its letters, and the boxes of its pictures, lines and areas."""
        first, last = self.pages[n]
        return ([a[1:3] for a in self.at[first:last]],
                sorted(self.log(n)))


_NUMBER = rb"[-+]?(?:\d++\.?+\d*+|\.\d++)"
# What matters in the drawing commands of a page. Texts and pictures inside them are matched first, so that nothing in them passes for a command
_COMMANDS = re.compile(rb"\((?:[^()\\]|\\.|\((?:[^()\\]|\\.|\([^()]*\))*\))*\)|<[0-9A-Fa-f\s]*>|%[^\r\n]*|(?<!\S)BI\s.*?\sID\s.*?\sEI(?!\S)"
                       rb"|(?<!\S)(?P<cm>(?:" + _NUMBER + rb"\s++){6})cm(?!\S)|(?<!\S)(?P<q>[qQ])(?!\S)|/(?P<form>[^\s/()<>\[\]{}%]+)\s+Do(?!\S)|/PE(?P<mark>\d+)\s+MP(?!\S)", re.S)


def marks(pdf):
    """{number: [(page, matrix)]} of the marks that build_tex.py had LaTeX put into our PDF. The matrix is the one that is in force there, after everything that
    scales, turns or mirrors the text around the mark; its last two numbers are the place on the page."""
    found, holds = {}, {}

    def forms(owner):
        kind, value = pdf.xref_get_key(owner, "Resources/XObject")
        return [int(x) for x in re.findall(r"(\d+) \d+ R", pdf.xref_object(int(value.split()[0])) if kind == "xref" else value)]

    def marked(owner, content):
        """Whether a page or drawing holds a mark, itself or in a drawing inside it. An included figure holds none, and can be long."""
        if owner not in holds:
            holds[owner] = b"/PE" in content
            holds[owner] = holds[owner] or any(marked(x, pdf.xref_stream(x) or b"") for x in forms(owner) if pdf.xref_get_key(x, "Subtype")[1] == "/Form")
        return holds[owner]

    def read(content, matrix, owner, n, depth):
        if not marked(owner, content):
            return
        saved = []
        for m in _COMMANDS.finditer(content):
            if m["cm"]:
                matrix = pymupdf.Matrix(*map(float, m["cm"].split())) * matrix
            elif m["q"] == b"q":
                saved.append(matrix)
            elif m["q"]:
                matrix = saved.pop() if saved else matrix
            elif m["mark"]:
                found.setdefault(int(m["mark"]), []).append((n, tuple(matrix)))
            elif m["form"] and depth < 12:         # a drawing kept apart, such as a transparent group: it can hold marks, and can be used more than once
                form = pdf.xref_get_key(owner, "Resources/XObject/" + m["form"].decode("latin-1"))
                form = int(form[1].split()[0]) if form[0] == "xref" else 0
                if form and pdf.xref_get_key(form, "Subtype")[1] == "/Form":
                    own = [float(x) for x in re.findall(r"[-+.\d]+", pdf.xref_get_key(form, "Matrix")[1])]
                    read(pdf.xref_stream(form) or b"", (pymupdf.Matrix(*own) if len(own) == 6 else pymupdf.Matrix(1, 1)) * matrix, form, n, depth + 1)

    for n, page in enumerate(pdf):
        read(page.read_contents(), page.transformation_matrix, page.xref, n, 0)
    return found


def _spots(text, number):
    """Where the object's own number can be in its text: at the start, also after the name of the object, or at the end. A letter such as the H of
    Theorem H can be in its name as well, so every place counts. (0, 0) stands for none."""
    size = len(number)
    return [(0, 0), *((k, k + size) for k in range(len(text) - size + 1) if size and size < len(text) and text.startswith(number, k) and (k <= 25 or k == len(text) - size))]


def _same_picture(ours, theirs, n):
    """Whether page n is drawn the same in both PDFs. Letters and the boxes of pictures do not show a sign, a font, a line style or what a picture shows, and a
    page with A ∪ B can change places with one with A ∩ B."""
    drawn = []
    for text in (ours, theirs):
        p = text.pdf[n].get_pixmap(dpi=150, colorspace=pymupdf.csRGB, annots=False)
        a = np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, 3)[:p.h // 16 * 16, :p.w // 16 * 16].astype(np.int16)
        if n == 0:
            a[:, :104] = 0                 # 50 points: arXiv's stamp up the margin of the first page
        drawn.append(a)
    return _same_pixels(*drawn)


def _same_pixels(a, b):
    """Whether two pictures show the same, with room for a letter that stands a fraction of a pixel further."""
    if a.shape != b.shape:
        return False
    h, w = a.shape[0] // 16 * 16, a.shape[1] // 16 * 16
    if abs((a - b)[:h, :w].reshape(h // 16, 16, w // 16, 16, 3).mean(axis=(1, 3))).max(initial=0) > BLOCK:
        return False
    if abs(a - b).max(initial=0) <= PIXEL:
        return True

    def around(x, most):                   # the darkest or brightest of a pixel and its eight neighbours
        x = np.pad(x, ((1, 1), (1, 1), (0, 0)), mode="edge")
        x = most(most(x[:-2], x[1:-1]), x[2:])
        return most(most(x[:, :-2], x[:, 1:-1]), x[:, 2:])

    return all((x - around(y, np.maximum)).max() <= PIXEL and (around(y, np.minimum) - x).max() <= PIXEL for x, y in ((a, b), (b, a)))


def _near(p, q):
    return all(abs(x - y) <= LOOK for x, y in zip(p, q))


PLACE_COMMANDS = "pageref|vpageref|cpageref|Cpageref|pagerefrange|vpagerefrange|cpagerefrange|Cpagerefrange"          # they print the page of the label itself


def referenced(tex):
    """The labels that the paper refers to by number, name or link. A label that no command but \\pageref names can only mark a place."""
    out = set()
    for m in re.finditer(r"\\([A-Za-z@]+)\*?\s*((?:\[[^\[\]]*\]\s*)*)\{([^{}]*)\}", tex):
        if not re.fullmatch(rf"label|{PLACE_COMMANDS}", m.group(1)):
            out.update(key.strip() for key in m.group(3).split(","))
            if m.group(1) == "hyperref":
                out.update(re.findall(r"[^\[\]]+", m.group(2)))
    return out


def places(aux, used=(), floats=None):
    """{label: what build_tex.py recorded about it in the .aux files}: its page, its place, where the paragraph after it starts, the captions of its float, and what else
    has to be on its page. `used`: the labels that referenced() finds in the paper. `floats` is filled with {number of a float: its captions}."""
    page, starts, captions, before, begins, out = None, {}, {}, {}, {}, {}
    lines, open_caption, long_table = aux.splitlines(), None, None
    links = "% paper-extract links" in lines
    float_of = {anchor: number for number, anchor in re.findall(r"^% paper-extract float: (\d+) (\S+)$", aux, re.M)}          # where a link to a float goes
    for k, line in enumerate(lines):
        if m := re.match(r"% paper-extract (?:page: (\d+)|part$)", line):
            page = int(m.group(1)) if m.group(1) else None
        elif m := re.match(r"% paper-extract text: (\d+) (\d+)$", line):
            starts[m.group(2)] = (page, int(m.group(1)))
        elif m := re.match(r"% paper-extract begins: (\d+)$", line):
            begins[m.group(1)] = page
        elif m := re.match(r"% paper-extract before: (\d+) (\w+)$", line):
            before[int(m.group(1))] = m.group(2)
        elif m := re.match(r"% paper-extract caption: (\d+) ([hv]) (\d+) (\d+) (\w+) ?(.*)$", line):
            open_caption = {"page": page, "from": (int(m.group(1)), m.group(2)), "to": None, "width": int(m.group(3)) / SP,
                            "float": m.group(4), "names": (m.group(6), m.group(5)), "number": None, "words": ""}
            captions.setdefault(m.group(4), []).append(open_caption)
        elif open_caption and not open_caption["number"] and (m := re.match(r"\\@writefile\{\w+\}\{\\contentsline \{\w+\}\{\\numberline \{([^{}]*)\}(.*)", line)):
            # LaTeX's entry for the list of figures comes right after the caption, with its number and text
            open_caption["number"], open_caption["words"] = m.group(1), _plain(m.group(2))
        elif m := re.match(r"\\@writefile\{(?!toc)\w+\}\{\\contentsline \{\w+\}\{\\numberline \{([^{}]*)\}(.*)", line):
            long_table = letters(m.group(1)), _plain(m.group(2))          # a caption outside a float, such as that of a longtable, which can go on over pages
        elif (m := re.match(r"\\newlabel\{([^}]*)\}", line)) and not m.group(1).endswith("@cref"):
            at = k and re.match(r"% paper-extract at: (\d+) (\w+) (\d+) (\d+)(?: after (\d+))?(?: from (\d+))?(?: of (\S*?))?(?: headed (\d+))?( own)?$", lines[k - 1])
            number = re.match(r"\{\{((?:[^{}]|\{[^{}]*\})*)\}", line[m.end():])
            out[m.group(1)] = {"page": page, "at": at and int(at.group(1)), "mode": at and at.group(2), "next": at and at.group(3),
                               "number": _plain(number.group(1)) if number else "", "float": at and at.group(4) != "0" and at.group(4), "after": at and at.group(5), "from": at and at.group(6), "of": at and at.group(7), "headed": at and at.group(8),
                               "own": bool(at and at.group(9)), "anchor": (re.search(r"\{([^{}]*)\}\{[^{}]*\}\}\s*$", line) or [""] * 2)[1]}
            if long_table and not out[m.group(1)]["float"] and not re.fullmatch(SECTIONS, out[m.group(1)]["of"] or "") and out[m.group(1)]["number"] == long_table[0]:
                out[m.group(1)]["long_table"] = long_table
            if open_caption and out[m.group(1)]["float"] == open_caption["float"]:
                open_caption["to"] = (out[m.group(1)]["at"], out[m.group(1)]["mode"][0])
                if not open_caption["number"]:        # some classes write no such entry; the first label after the caption has its number
                    open_caption["number"] = number.group(1) if (number := re.match(r"\\newlabel\{[^}]*\}\{\{([^{}]*)\}", line)) else ""
                open_caption = None
    if floats is not None:
        floats.update(captions)
    for name, lab in out.items():
        lab["start"] = starts.get(lab.pop("next"))
        lab["captions"] = captions.get(lab["float"], [])
        # The place of a label is not what a reference to it leads to. LaTeX gives a label the number of the object it is in, or of the section, whose heading can be pages before.
        # hyperref links it to what was numbered last, which can be a figure on another page. So its page is given only when all of these are on it. The name of the label proves
        # none of them: it can only say that the label marks a place in the text, when the paper refers to it with nothing but \pageref, or which of two objects is not meant
        after, follows, of, headed, own, anchor = lab.pop("after"), before.get(lab["at"]), lab.pop("of") or "", lab.pop("headed"), lab.pop("own"), lab.pop("anchor")
        origin, kind = lab.pop("from"), next((kind for kind, names in KINDS.items() if re.match(rf"(?:{names})s?(?![a-z])", name.lower())), "")
        lab["headed"], inline, lab["mode"] = headed is not None, lab["mode"] == "mi", "m" if lab["mode"] == "mi" else lab["mode"]
        if not lab["at"]:                                      # not recorded, so nobody knows what it is next to
            lab["apart"] = "unrecorded"
            continue
        # a formula has a number of its own when its counter or \tag says so; of a number that the paper made itself in the text nobody knows what it belongs to
        formula = "equation" in of or own and lab["mode"] in ("m", "hi")
        inherited = bool(re.fullmatch(SECTIONS, of or "section")) and not formula

        def floats(*near):
            """What has to be proven of the floats next to the label: for each one of its captions, which are checked like a label in them."""
            return [[{"page": lab["page"], "at": c["from"][0], "mode": c["from"][1], "number": c["number"], "float": f, "start": None, "captions": [c]} for c in captions.get(f, [])] for f in near if f]

        def begin(mark):
            """The object that the label's number belongs to, which has to be on the page of the label as well: all of it to the label, and of a section its heading."""
            what = {"heading": True} if inherited else {"to": lab["at"]}
            return [{"page": lab["page"], "at": int(mark), "mode": "h", "number": lab["number"], "float": False, "start": None, "captions": [], **what}] if begins.get(mark) == lab["page"] else None

        if lab["float"]:
            # before the caption of its float, or without one, a label has the number of the section too
            if inherited and lab["number"] and origin is not None and kind != "float":
                lab["object"] = begin(origin)
            continue
        linked = float_of.get(anchor)
        place = kind == "text" and name not in used            # a place in the text, and nothing refers to it as an object
        if place:
            near = [after, follows if lab["mode"] == "v" else None]
        elif kind == "float" and inherited and (after or follows):
            near, origin = [after, follows], None              # named after the float that it stands next to
        else:
            near = [after, follows if inherited and lab["mode"] == "v" and headed is None or kind == "float" and not formula and of not in FLOATS else None, linked]
            if inherited and headed is None and (own or kind in ("float", "formula", "statement") or origin is None) or inline and not inherited and "equation" in of:
                lab["apart"] = True                            # a number of a section under the name of something else, one that the paper made itself, or none
            elif links and not linked and (link := anchor.split(".")[0].rstrip("*")) in FLOATS and link != of:
                lab["apart"] = "linked"                        # a figure without a float, such as a wrapped one: nobody recorded where it went
            if headed is not None:                             # a heading stands right before its label, and is compared there, unless a float comes between
                origin = headed if after else None
            elif formula and origin != "0":                    # a formula has its number at the label
                origin = None
        lab["next_to"] = [f for f in dict.fromkeys((after, follows)) if f in near and f]          # for the object itself, which can have no label
        if near := floats(*dict.fromkeys(near)):              # (this leaves near empty when there is none)
            lab["figure"] = near
        # not at the start of its object, and named after another kind: behind a formula in an item, or in a list inside a theorem
        if origin is not None and not inherited and (kind in ("formula", "heading") and not formula or kind == "float" and of not in FLOATS and not near or kind == "statement" and re.fullmatch(
                "enum[iv]+|footnote|mpfootnote", of) and not re.match("it", name.lower())):
            lab["apart"] = True
        if origin is not None and not place and "long_table" not in lab:
            lab["object"] = begin(origin)
    return out


def same_float(objects, floats):
    """For each figure or table of the source, [(number, caption)] in their order, the number of the float that LaTeX made of it, or the list of those it can be. `floats`: the captions
    that places() found. Two objects can be printed with one number, such as S1 in two supplements. Then their order and their captions have to agree."""
    captions = sorted(((int(f), k, letters(c["number"] or ""), c["words"]) for f, all_ in floats.items() for k, c in enumerate(all_)))
    out = [[] for _ in objects]
    for number in {letters(number) for number, _ in objects}:
        mine = [(i, letters(caption)) for i, (n, caption) in enumerate(objects) if letters(n) == number]
        made = [(str(f), words) for f, _, n, words in captions if n == number]
        alike = lambda a, b: not a or not b or a[:12] == b[:12] or a.startswith(b) or b.startswith(a)
        if len(mine) == len(made) and (len(mine) == 1 or all(alike(a, b) for (_, a), (_, b) in zip(mine, made))):
            for (i, _), (f, _) in zip(mine, made):
                out[i] = f
            continue
        for i, words in mine:                   # one of them is missing on one side: only a caption that no other one is like tells which
            fits = [f for f, other in made if words and other and alike(words, other)]
            alone = len(fits) == 1 and sum(bool(a) and alike(a, dict(made)[fits[0]]) for _, a in mine) == 1
            out[i] = fits[0] if alone else [f for f, _ in made]
    return out


def _plain(tex):
    """The letters of a caption in the list of figures, without its commands."""
    return letters(re.sub(r"\\[A-Za-z@]+\s?|\$[^$]*\$?.*", "", tex.split(r"}}{")[0]))


def _first(text, start, end):
    """The part of a line that the published PDF cannot have broken over two pages, unless its lines are much shorter."""
    return start, start + max(LONG, (end - start) * 4 // 5) if end - start > LONG else end


def _caption(text, caption):
    """The first line of a caption on its page of our PDF, or None when it is not certain which line that is. It starts with the name and number of the
    float, and it goes on with its text or stands between the places where LaTeX began it and where the next label is."""
    number = letters(caption["number"] or "")
    page, found = caption["page"] - 1, []
    first, last = text.pages[page]

    ends = [(*(text.point(page, mark) or (None, None, None)), way) for mark, way in filter(None, (caption["from"], caption["to"]))]

    def beside(k, u, v, scale, way):         # a point in a line is at its end, any other one at the left edge of the column
        width = caption["width"] * scale
        return u - width - ASIDE <= text.at[k][1] <= u + ASIDE if way == "h" else u - ASIDE <= text.at[k][1] <= u + width + ASIDE

    def between(k):
        if any(end[0] is None for end in ends):
            return False
        top = ends[0][1]
        bottom = ends[1][1] + ASIDE if len(ends) > 1 else top + 60 * ends[0][2]
        return top < text.at[k][2] <= bottom and all(beside(k, *end) for end in ends)

    for k in (k for k in range(first, last) if text.at[k][5] and number):
        for title in {letters(name) for name in caption["names"] if "\\" not in name}:
            after = k + len(title + number)
            if text.text.startswith(title + number, k):
                end = next((m for m in range(k, last) if abs(text.at[m][2] - text.at[k][2]) > BASELINE), last)
                found.append((k, end, bool(caption["words"]) and text.text.startswith(caption["words"][:12], after)))
                break
    found = [line for line in found if line[2]] or [line for line in found if between(line[0])]
    if len(found) != 1:
        return None
    start, end = found[0][:2]
    # to its end: as far as lines follow each other closely

    def beside_it(m):                        # the caption of the figure beside this one, on the same line or nearly
        return text.at[m][1] - text.all[text.at[m][7] - 1][4] > 1.5 * text.at[start][3]

    if stop := next((m for m in range(start + 1, end) if beside_it(m)), None):
        return start, stop
    while end < last and not beside_it(end) and text.at[end][4] == text.at[start][4] and abs(text.at[end][2] - text.at[end - 1][2]) < 1.6 * text.at[start][3] and text.at[end][3] <= text.at[start][3] + SIZE:
        end += 1
    return start, end


def _own_text(text, lab):
    """The stretches of our PDF that all have to be on the label's page, as [(start, end)], the object's own line first; [] when the object has no text of its own, and None
    when it is not on the label's page in our own PDF."""
    page = lab["page"] - 1
    if lab["float"]:
        spots = [spot for caption in lab["captions"] if caption["page"] == lab["page"] and (spot := _caption(text, caption))]
        return spots[:1]                                         # a float is never broken, so one of its captions is enough
    if not lab["mode"] or lab["mode"] == "x":                    # x: in a wrapped figure, whose caption LaTeX does not tell us
        return []
    if lab["mode"] == "v" and lab["start"] and lab["start"][0] != lab["page"]:
        return None
    if not (at := text.point(page, lab["at"])):
        return []
    first, last = text.pages[page]
    line = lab["mode"] != "v" and text.row(page, at, starts="heading" in lab or "to" in lab)
    # The line of the label has to pass by itself. More of the text around it has to pass as well, but that proves nothing alone: a page break or a
    # running header changes it at one copy of the line, and then another copy looks like the only one
    whole = []
    if line and "heading" in lab:
        return [_first(text, *line[:2])]
    if line and "to" in lab:                                     # a theorem or an item from its start to the label at its end; nothing before it belongs to it
        if 0 < line[2] - line[0] <= 6:
            lab["marker"] = text.text[line[0]:line[2]]
        end = text.row(page, text.point(page, lab["to"]))
        return [(line[0], end[1] if end and end[1] > line[1] else _first(text, *line[:2])[1])]
    if line and lab["mode"] == "h":
        here, own, whole = line[2], (line[2], min(line[2] + LONG, last)), [line[:2]]
    elif line:
        # the row of a formula or table. The number of a high formula can be alone on its line: the formula is what is printed right before it
        return [line[:2], (max(min(line[0], line[1] - LONG, text.formula(line[0], first)), first), line[1])]
    elif lab["mode"] == "h" or not lab["start"]:
        return []
    else:                                                        # between two paragraphs, or in a box such as a tcolorbox
        line = text.row(page, text.point(page, lab["start"][1]), starts=True)
        if not line:
            return []
        here, own, v = line[0], _first(text, *line[:2]), at[1]
        if here == first or text.at[here - 1][2] > v + 5:        # something else is printed between the label and its paragraph
            return []
    # LaTeX can break a line or a page at the label and leave the label on either side. So what is printed before the label has to be on the page too
    if lab["mode"] != "h" and 0 < line[2] - line[0] <= 6:        # the marker of an item, which can be another one than the number LaTeX refers to: (f), not 6
        lab["marker"] = text.text[line[0]:line[2]]
    return whole + [part for part in (own, (max(here - 2 * LONG, first), here)) if part[0] < part[1]]


def _same_look(ours, theirs, n):
    """Whether page n shows the same things at the same places in both PDFs."""
    if n >= len(ours.pages) or n >= len(theirs.pages):
        return n >= len(ours.pages) and n >= len(theirs.pages)
    (at_a, boxes_a), (at_b, boxes_b) = ours.look(n), theirs.look(n)
    return ours.signs[n] == theirs.signs[n] and all(map(_near, at_a, at_b)) and len(boxes_a) == len(boxes_b) and all(p[0] == q[0] and _near(p[1:], q[1:]) for p, q in zip(boxes_a, boxes_b)) \
        and _same_picture(ours, theirs, n)


def _kind(font):
    """A font without its size: CMMI7 and CMMI8 are both CMMI."""
    return re.sub(r"\d", "", font)


def _fonts(ours, theirs):
    """{font of our PDF that the published one does not have: the font in which that prints the same text}, from samples that both print once. When two kinds of
    our fonts become the same one there, only the more common kind has it, because the others cannot be told from that."""
    known = {at[8] for at in theirs.at}
    if known >= {at[8] for at in ours.at}:
        return {}
    seen = collections.defaultdict(collections.Counter)
    for k in range(0, len(ours.text) - LONG, 150):
        text = ours.text[k:k + LONG]
        m = theirs.text.find(text)
        if m >= 0 and ours.text.find(text) == k and theirs.text.find(text, m + 1) < 0 and ours.text.find(text, k + 1) < 0:
            for i in range(LONG):
                seen[ours.at[k + i][8]][theirs.at[m + i][8]] += 1
    new = {font: found.most_common(1)[0] for font, found in seen.items() if font not in known}
    most = collections.defaultdict(collections.Counter)
    for font, (other, often) in new.items():
        most[other][_kind(font)] += often
    return {font: other if most[other].most_common(1)[0][0] == _kind(font) else "" for font, (other, _) in new.items()}


def _same_cells(ours, theirs, start, end, k, text=False):
    """Whether both PDFs draw each of these letters alike, one by one, with what is drawn over and under its middle: an accent, an overline, the bar of a fraction."""
    for i in range(end - start):
        p, q = ours.at[start + i], theirs.at[k + i]
        if not text and _kind(p[8]) != _kind(q[8]):
            return False
        if p[4] == q[4] == (1, 0) and abs(p[3] - q[3]) <= .1 and _kind(p[8]) == _kind(q[8]):
            wide, up, down = p[9], *((.9, .3) if text else (1.1, .45))
            box = round(.2 * wide, 1), -up * p[3], round(.8 * wide, 1), down * p[3]
            # a letter of another width is part of a ligature in one of them
            if wide > 2 and abs(wide - q[9]) < .1 and not _same_pixels(ours.pixels(p[0], p[1], p[2], box), theirs.pixels(q[0], q[1], q[2], box)):
                return False
    return True


def _same_drawing(ours, theirs, start, end, k, text):
    """Whether both PDFs draw these letters alike, with their fonts, colours, accents and the lines around them. A line of running `text` can have wider spaces in
    one of them, and a formula other ones with another version of a font; then the letters are compared one by one. So are those of a whole formula ("each"), whose rows
    can stand a little closer."""
    if text == "each":
        return _same_cells(ours, theirs, start, end, k)
    if text is False and not _same_figure(ours, theirs, start, end, k):
        return False
    if any(abs(ours.step(start + i)[0] - theirs.step(k + i)[0]) > .3 or abs(ours.at[start + i][3] - theirs.at[k + i][3]) > .1 for i in range(1, min(end - start, len(theirs.at) - k))):
        return _same_cells(ours, theirs, start, end, k, text)
    a, b = ours.drawn(start, end, text), theirs.drawn(k, k + end - start, text)
    if not a or not b or any(abs(x - y) > 2 for x, y in zip(a[3], b[3])):
        return False
    return _same_pixels(ours.pixels(*a), theirs.pixels(*b[:3], a[3]))


def _same_figure(ours, theirs, start, end, k):
    """Whether each line and drawing that hangs together with these letters of a formula looks the same in both PDFs, at the same place. Its letters and signs are compared elsewhere."""
    (a, lines), (b, others) = ours.figure_of(start, end), theirs.figure_of(k, k + end - start)
    if not a or not b or len(lines) != len(others):
        return False
    for p, q in zip(lines, others):
        if any(abs(x - y) > SHIFT for x, y in zip((p[0] - a[1], p[1] - a[2], p[2] - a[1], p[3] - a[2]), (q[0] - b[1], q[1] - b[2], q[2] - b[1], q[3] - b[2]))):
            return False
        box = -1, -1, round(p[2] - p[0]) + 1, round(p[3] - p[1]) + 1
        if not _same_pixels(ours.pixels(a[0], p[0], p[1], box), theirs.pixels(b[0], q[0], q[1], box)):
            return False
    return True


def _same_letters(ours, theirs, fonts, start, end, k, on, look=()):
    """Whether both PDFs print the same from our letter `start` and from letter k of the published one: letters, signs, fonts, sizes and heights, to our letter `end` and
    then `on` letters more, `look`: what has to look the same as well, as [(first letter, last letter, is it running text)], as long as the running text goes on in both. Theorems, tables and formulas can start alike, or differ in an index alone."""
    if any(not _same_drawing(ours, theirs, a, b, k + a - start, text) for a, b, text in look):
        return False
    for i in range(end - start + on):
        a, b = start + i, k + i
        if i >= end - start and (ours.edge(a) or theirs.edge(b)):
            return True
        if b >= len(theirs.at):
            return False
        if ours.text[a] != theirs.text[b]:
            # Another word further on: another version of TeX or of a package can print "Appendix B" as "Section B". When two objects changed places, what our
            # PDF prints there stands elsewhere in the published one
            return i >= end - start + LONG and not any(ours.text[a - before:a + after] in theirs.text for before, after in ((LONG, 1), (12, 12), (0, LONG)))
        p, q = ours.at[a], theirs.at[b]
        x, y = ours.all[p[7]][0], theirs.all[q[7]][0]
        # one PDF can have a ligature for two letters, and call small capitals capitals; those have the font and width of the letters of the other
        if x != y and len(letters(x)) == len(letters(y)) == 1 and not (p[8] == q[8] and x.casefold() == y.casefold() and abs(p[9] - q[9]) < 0.02 * p[3]):
            return False
        if _kind(fonts.get(p[8], p[8])) != _kind(q[8]) or abs(p[3] - q[3]) > 1:                # an index can be a little larger in another version of a font package
            return False
        if i and not ours.edge(a) and not theirs.edge(b):
            (u, v), (s, t) = ours.step(a), theirs.step(b)
            gaps = [(step - pdf.at[m - 1][9]) / pdf.at[m][3] for step, pdf, m in ((u, ours, a), (s, theirs, b))]
            if abs(v) < 1 and abs(t) < 1 and min(gaps) > -1 and min(gaps) < .05 and max(gaps) > .2 and ours.at[a][7] == ours.at[a - 1][7] + 1:     # one word there, two here
                return False
            if u > -5 and s > -5 and abs(v) < 20 and abs(t) < 20 and abs(v - t) > 2:         # not at the end of a line
                return False
            between = ours.signs_at(a), theirs.signs_at(b)
            for signs in between:
                if (u < 0 or s < 0) and signs and signs[-1][0] in "-\u00ad\u2010":          # cut-off can end a line in one of them, where its hyphen is left out
                    signs.pop()
            if [sign for sign, _ in between[0]] != [sign for sign, _ in between[1]] or any(
                    None not in (high, low) and abs(high - low) > 2 for (_, high), (_, low) in zip(*between)):
                return False
    return True


def _on_page_too(ours, theirs, fonts, start, end, n, point):
    """Whether page n of the published PDF prints these letters as often as ours, and somewhere just as here, with the picture that is next to `point`, the label's."""
    here, there = ([k for pages, _, k in pdf.copies(ours.text[start:end], ours.at[start][3]) if pages == {n}] for pdf in (ours, theirs))
    return len(here) == len(there) and any(_same_letters(ours, theirs, fonts, start, end, k, 0) and _same_beside(ours, theirs, start, end, k, point) for k in there)


def _same_beside(ours, theirs, start, end, k, point):
    """Whether the picture next to `point` in our PDF is also at the same distance from letter k in the published one, where letter `start` is in ours."""
    (n, x, y), (m, u, v) = ours.at[start][:3], theirs.at[k][:3]
    left, right = min(point[0], x) - 10, max(point[0], ours.at[end - 1][6]) + 10
    a, b = ours.picture(n, left, right, point[1]), theirs.picture(m, left + u - x, right + u - x, point[1] + v - y)
    if not a or not b:
        return a == b
    size = -1, -1, round(a[2] - a[0]) + 1, round(a[3] - a[1]) + 1
    return abs(a[2] - a[0] - b[2] + b[0]) < 2 and abs(a[3] - a[1] - b[3] + b[1]) < 2 and _same_pixels(ours.pixels(n, *a[:2], size), theirs.pixels(m, *b[:2], size))


def _no_other(ours, theirs, text, size, spot, caption, item=False):
    """Whether the texts that differ from this one in numbers alone are the same in both PDFs, in the same order, with this one among them. Of captions there must
    be no other: figures with equal captions differ in what they show, and only their numbers tell them apart. The same goes for theorems
    whose first lines are equal. A caption of a number alone is like the start of
    every other one, so there no other line may hold only that."""
    here, there = (pdf.alike(text, size, spot, bool(caption)) for pdf in (ours, theirs))
    if here != there:
        return False
    if not spot[1] and (text.isdigit() or not re.search(r"\d", text)):          # no number in it
        return True
    name, rest = re.escape(text[:spot[0]]), re.escape(text[spot[1]:])
    others = [x for x in here if re.match(name + r"[^\W_]{1,6}?" + rest, x)]          # equal but for their own number
    if caption and not rest:
        others = [x for x in here if re.fullmatch(name + (r"\d+" if text[spot[0]:].isdigit() else r"[^\W_]{1,4}"), x)]
    named = 0 < spot[0] and spot[1] < len(text) and not item          # Theorem 3 ..., not an item 3 or a formula (3)
    return any(x.startswith(text) for x in here) and not ((caption or named) and spot[1] and len(others) > 1)


def _one_of_its_kind(text, lab, own):
    """Whether no other page of our PDF prints something that looks like the label's object. Two objects that look the same can have changed pages, and then the pages still
    look the same: nobody who sees the PDF can tell which one the label belongs to."""
    n = lab["page"] - 1
    point = text.point(n, lab["at"])
    # its own line, or the whole formula when nothing but its number is on that; of a label in running text the words on either side
    parts = own if lab["mode"] == "h" and not lab["float"] else own[:1]
    if parts and lab["mode"] in ("m", "hi") and text.text[slice(*parts[0])] == lab["number"]:
        parts = [(text.formula(parts[0][0], text.pages[n][0]), parts[0][1])]
    if point and not parts and (not lab["float"] or not text.picture(n, point[0] - 100, point[0] + 100, point[1])):       # what is printed next to it, such as the caption of a wrapped figure
        on = [k for k in range(*text.pages[n]) if text.at[k][4] == (1, 0) and abs(text.at[k][2] - point[1]) <= BASELINE]
        parts = [(on[0], on[-1] + 1)] if on and lab["mode"] == "m" else [row[:2] for row in text.rows(n, point, 60)]          # the formula, far left of a number without letters
    if lab.get("headed") and own and own[0][0] > text.pages[n][0]:               # the heading itself: all that is printed right before in letters of one size
        end = first = own[0][0]
        while first > text.pages[n][0] and abs(text.at[first - 1][3] - text.at[end - 1][3]) < .1:
            first -= 1
        parts = [(first, end)]
    if not point and not parts:
        parts = text.beside(lab["at"])
    for start, end in parts:
        copies = [k for _, _, k in text.copies(text.text[start:end], text.at[start][3]) if text.at[k][0] != n and not (       # (16) is not (1)
            (m := k + end - start) < len(text.at) and text.text[end - 1].isdigit() and text.text[m].isdigit() and text._one_line(m - 1, m))]
        if not copies or text.at[start][4] == (1, 0) and not any(_same_drawing(text, text, start, end, k, True) for k in copies):
            return True
    if parts or not point or not (box := text.picture(n, point[0] - 100, point[0] + 100, point[1])):
        return False
    size = -1, -1, round(box[2] - box[0]) + 1, round(box[3] - box[1]) + 1
    drawn = text.pixels(n, *box[:2], size)
    for m in range(len(text.pages)):
        near = {tuple(round(x, 1) for x in other) for v in range(50, int(text.pdf[m].rect.height), 100) if m != n and (other := text.picture(m, 0, text.pdf[m].rect.width, v))}
        if any(abs(o[2] - o[0] - box[2] + box[0]) < 1 and abs(o[3] - o[1] - box[3] + box[1]) < 1 and _same_pixels(drawn, text.pixels(m, *o[:2], size)) for o in near):
            return False
    return True


def labels_not_there(ours, theirs, labels):
    """The labels whose object is not proven to be on their page of the published PDF. `labels` is what places() gives."""
    ours, theirs = Printed(ours), Printed(theirs)
    same = 0                    # so many pages from the first on look the same
    looks = functools.cache(lambda n: _same_look(ours, theirs, n))
    while same < len(ours.pages) and looks(same):
        same += 1
    fonts = _fonts(ours, theirs)

    def proven(lab):
        n = lab["page"] and lab["page"] - 1
        # LaTeX's number of the page is not that of the sheet when several of its pages are printed on one: the mark has to be on the page as well
        there = lab["page"] and n < len(ours.pages) and any(page == n for page, _ in ours.printed(lab["at"]))
        own = _own_text(ours, lab) if there else None
        if own is None:
            return False
        if same > n and looks(n + 1):
            return _one_of_its_kind(ours, lab, own)
        # The published PDF can print another word in a caption. Then its first line has to be there, and the rest as above
        rest = 0
        if lab["float"] and own and not theirs.copies(ours.text[slice(*own[0])], ours.at[own[0][0]][3]):
            line = _first(ours, own[0][0], next((k for k in range(own[0][0] + 1, own[0][1]) if abs(ours.at[k][2] - ours.at[own[0][0]][2]) > BASELINE), own[0][1]))
            own, rest = [line], own[0][1] - line[1]
        # a caption has its own number, which a label before it does not know, and an item its marker
        number = next((letters(c["number"] or "") for c in lab["captions"] if c["page"] == lab["page"]), lab.get("marker") or lab["number"])
        # The numbers are compared in the object's own line only: in more text a page break stands at other places of the two PDFs. When its number is
        # alone on its line, the formula before it counts
        line = own and own[len(own) > 1 and ours.text[slice(*own[0])] == number]
        for start, end in own:
            what = ours.text[start:end], ours.at[start][3]
            here, there = (pdf.copies(*what) for pdf in (ours, theirs))
            # The object's line has to look the same. The number of a formula can stand a little further away and is compared as text; when it is alone on its
            # line, the formula before it counts
            look = []
            if (start, end) == line and not lab["float"] and (lab["mode"] in ("m", "hi") or not fonts):
                a, b = start if line == own[0] else max(start, ours.formula(end - 1, 0)), end - len(number) * (len(number) < end - start and what[0].endswith(number))
                if a < b and what[0] != number:
                    # of several lines each one by itself: the space between two paragraphs can be a little wider
                    cuts = [a, *(k for k in range(a + 1, b) if "to" in lab and ours.at[k][5] and abs(ours.step(k)[1]) > BASELINE), b]
                    look += [(first, last, lab["mode"] not in ("m", "hi")) for first, last in zip(cuts, cuts[1:])]
                if ours.text[slice(*own[0])] == number:           # what is left of a number that is alone on its line, also when it has no letters
                    look.append((end - len(number), end, None))
            if lab["mode"] in ("m", "hi") and not lab["float"] and (a := max(start, ours.formula(end - 1, 0))) < (b := end - len(number) * what[0].endswith(number)):
                look.append((a, b, "each"))
            on = rest if lab["float"] else ON if (start, end) == own[0] else 0
            # what is printed right before the label's text, a heading or the end of a paragraph, has to be right before it there too, letter by letter
            before = next((a for a, b in own if b == start), start) if (start, end) == own[0] and not lab["float"] else start
            heading = [(row[0], start, True) for row in [ours.row(n, (ours.at[start - 1][1], ours.at[start - 1][2], 1))] if row] if before < start and lab["mode"] == "v" and (
                lab["number"]) else []
            if heading and ours.text[heading[0][0]:start].startswith(letters(lab["number"])):
                look += heading
            if len(here) != len(there) or any(pages != {n} for pages, _, _ in there) or (
                    (start, end) == line and not all(_no_other(ours, theirs, *what, spot, lab["float"], "marker" in lab) for spot in _spots(what[0], number))) or (
                    not any(_same_letters(ours, theirs, fonts, start, end, k, on, look) and (before == start or k >= start - before and _same_letters(
                        ours, theirs, fonts, before, start, k - start + before, 1)) for _, _, k in there)):
                own = []
                break
        # In a float the caption is there. A label on a row, a line or a panel of it has a text of its own, which has to be there as well, as often as in ours
        if own and lab["float"]:
            at = ours.point(n, lab["at"])
            rows = ours.rows(n, at, max([60, *(c["width"] for c in lab["captions"])])) if at else ()
            # what both print letter by letter, above, is there also when its lines break elsewhere
            inside = [row for row in rows if own[0][0] <= row[0] < row[1] <= own[0][1]]
            if not all(_on_page_too(ours, theirs, fonts, *row[:2], n, at) for row in rows if row not in inside) or not at and not ours.right_after(own[0][1] + rest - 1, lab["at"]):
                own = []
        # The label of a long table can be in its last row, pages after its caption. The page is that of the table only when the caption is there too
        if own and (caption := lab.get("long_table")):
            here, there = (pdf.captioned(*caption) for pdf in (ours, theirs))
            if not caption[1] or not here or [ours.at[k][0] for k in here] != [theirs.at[k][0] for k in there] or {theirs.at[k][0] for k in there} != {n}:
                own = []
        return bool(own)

    # a label next to a figure can be meant for it: one of its captions has to be on that page as well, in both PDFs. So has the start of a theorem that the label ends
    return [name for name, lab in labels.items() if "apart" in lab or not proven(lab) or not all(any(map(proven, figure)) for figure in lab.get("figure", ())) or not all(
        map(proven, lab.get("object", ()) or [{"page": None}] * ("object" in lab)))]


REASONS = (("not_recorded", "our build did not record where it stands: a package wrote it"),
           ("not_at_object", "not at the object it is named after, or in running text, where its number is that of the section"),
           ("linked_elsewhere", "a link to it goes to a figure or table whose place our build did not record"),
           ("beside_figure", "the text at the label, or the figure or table that it stands next to or that a link to it goes to, could not be confirmed on the same page of the published PDF"),
           ("begins_elsewhere", "the section, theorem, item or other object that its number belongs to begins before the label, and the PDF was not confirmed to print both on one page"),
           ("not_confirmed", "the text at the label could not be confirmed on the same page of the published PDF"), (None, "LaTeX recorded no certain page"))


def why_no_page(record):
    """{label: why its page is not known}. `record` is `labels_without_page` of the manifest."""
    return {name: record.get("why") or next(reason for kind, reason in REASONS if kind is None or name in record.get(kind, ())) for name in record["labels"]}


def labels_said(record):
    """The warning about labels without a page. `record` is `labels_without_page` of the manifest. It names every label, with the reason when they do not all have the same."""
    said = f"the page in the PDF is not known for {len(record['labels'])} of {record['of']} labels"
    if record.get("why"):
        return f"{said}, because {record['why']}. None was guessed: {', '.join(record['labels'])}"
    groups = collections.defaultdict(list)
    for name, reason in why_no_page(record).items():
        groups[reason].append(name)
    return f"{said}. None was guessed: {'; '.join(f'{', '.join(names)} ({reason})' for reason, names in sorted(groups.items(), key=lambda group: [r for _, r in REASONS].index(group[0])))}"
