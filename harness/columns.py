"""The reading order of a page in two columns. The layout model cuts such a page into horizontal bands where both columns happen to have a gap, and reads each band from left to right:
the heading of the right column comes between a heading of the left column and its text. Columns are read from top to bottom here, but only where the PDF supports it."""


def column_order(boxes, width, cuts=()):
    """Indices of these boxes (x0, y0, x1, y1) of a page in two columns: down the left one, then down the right one. What goes over both columns cuts the page in two parts, and so do
    the given heights: a row of authors stands above the columns. None when the page does not have two columns."""
    if len(boxes) < 4:
        return None
    best = None
    for g in range(int(0.4 * width), int(0.6 * width)):          # the gutter: the place near the middle that the fewest boxes cross
        across = [k for k, b in enumerate(boxes) if b[0] < g - 1 and b[2] > g + 1]
        if best is None or len(across) < len(best[1]):
            best = (g, across)
    g, across = best
    left = {k for k, b in enumerate(boxes) if b[2] <= g + 1}
    right = {k for k in range(len(boxes)) if k not in left and k not in across}
    if min(sum(boxes[k][2] - boxes[k][0] > 0.25 * width for k in side) for side in (left, right)) < 2:
        return None
    order, todo, top = [], left | right, lambda k: boxes[k][1]
    for y, cut in [*sorted([(top(k), k) for k in across] + [(y, None) for y in cuts], key=lambda c: c[0]), (float("inf"), None)]:
        band = [k for k in todo if (boxes[k][1] + boxes[k][3]) / 2 < y]
        todo -= set(band)
        order += sorted((k for k in band if k in left), key=top) + sorted((k for k in band if k in right), key=top) + ([] if cut is None else [cut])
    return order


def reading_order(boxes, width, lines):
    """The column order of these boxes, when the PDF stores its text (lines: the boxes of its lines, in the order of the file) much more nearly in that order than in the given one;
    else the given order. Most programs write a column from top to bottom, so the file is a witness of its own."""
    given = list(range(len(boxes)))
    order = column_order(boxes, width)
    if order is None:
        return given
    stored = [next((i for i, l in enumerate(lines) if b[0] - 2 <= (l[0] + l[2]) / 2 <= b[2] + 2 and b[1] - 2 <= (l[1] + l[3]) / 2 <= b[3] + 2), None) for b in boxes]

    def wrong(o):
        s = [stored[k] for k in o if stored[k] is not None]
        return sum(a > b for i, a in enumerate(s) for b in s[i + 1:])
    cuts, gaps = [], sorted({b[3] + 0.5 for b in boxes if not any(o[1] < b[3] + 0.5 < o[3] for o in boxes)})          # heights that no box crosses
    while gaps and wrong(order):
        better = min((column_order(boxes, width, cuts + [y]) for y in gaps), key=wrong)
        if wrong(better) >= wrong(order):
            break
        order = better
        cuts.append(next(y for y in gaps if column_order(boxes, width, cuts + [y]) == better))
    return order if 3 * wrong(order) < wrong(given) else given
