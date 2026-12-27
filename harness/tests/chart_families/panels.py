"""Small multiples and axes occupying part or all of another axis."""

FAMILIES = ("broken", "twin", "inset", "shared", "multiple")
COLORS = ("#246aa5", "#bd462d", "#2e8266", "#68419a")


def _limits(rng, *, positive=False):
    span = rng.choice([1, 2, 10, 20, 40, 100, 200])
    start = span * rng.choice([0, 1, 2] if positive else [-1, -0.5, 0, 0, 1, 2])
    return start, start + span


def _ticks(pair):
    lo, hi = pair
    return [lo + (hi - lo) * i / 4 for i in range(5)]


def draw(fig, family, rng, record):
    """Plot from axis-local samples. Split axes record each sample only once."""
    x, y = _limits(rng, positive=True), _limits(rng)
    mark = rng.choice(["o", "s", "^", None])
    dashed = rng.choice([False, True])
    grid = rng.choice([True, False])
    style = {"marker": mark, "dashed": dashed, "grid": grid}

    def panel(ax, xlim, ylim, index, *, count=None, ceiling=0.92):
        col = COLORS[index]
        label = "ABCD"[index]
        ax.set(xlim=xlim, ylim=ylim, xticks=_ticks(xlim), yticks=_ticks(ylim))
        ax.tick_params(labelsize=7, length=3, pad=2)
        if grid and (family != "twin" or index == 0):
            ax.grid(True, linewidth=0.4, color="#dddddd")
        n = count or rng.randint(4, 13)
        xs = [xlim[0] + (xlim[1] - xlim[0]) * (0.05 + 0.9*i/(n-1)) for i in range(n)]
        ys = [ylim[0] + (ylim[1] - ylim[0]) * rng.uniform(0.08, ceiling) for _ in xs]
        ax.plot(xs, ys, label=label, color=col, marker=mark, markersize=3,
                linewidth=1.2, linestyle="--" if dashed and index % 2 else "-")
        for a, b in zip(xs, ys):
            record(ax, label, a, b, color=col)

    # Leave space for the outermost tick labels and for colored twin labels.
    fig.subplots_adjust(left=0.13, bottom=0.13, top=0.91, right=0.87,
                        hspace=0.55, wspace=0.45)
    if family == "twin":
        ax = fig.add_subplot()
        right = ax.twinx()
        # Make it impossible to confuse the two value ranges by coincidence.
        upper = y[1] + rng.choice([100, 500])
        panel(ax, x, y, 0)
        panel(right, x, (upper, upper + rng.choice([40, 200, 400])), 1)
        for i, a in enumerate((ax, right)):
            a.tick_params(axis="y", colors=COLORS[i])
            a.set_ylabel(("Rate", "Time (s)")[i], color=COLORS[i], fontsize=8)
    elif family == "inset":
        ax = fig.add_subplot()
        # The upper portion of the main plot is empty, including under the inset.
        panel(ax, x, y, 0, ceiling=0.42)
        left = rng.choice([0.15, 0.48])
        small = ax.inset_axes([left, 0.58, 0.46, 0.35])
        panel(small, _limits(rng, positive=True), _limits(rng), 1, count=rng.randint(4, 7))
        small.tick_params(labelsize=5, length=2, pad=3)
        style["left"] = left
    elif family == "broken":
        dim = style["break"] = rng.choice(["x", "y"])
        gap = rng.choice([2, 5, 10])
        lo, hi = x if dim == "x" else y
        start = hi + gap * (hi - lo)
        far = start, start + (hi - lo)
        if dim == "x":
            a, b = fig.subplots(1, 2, sharey=True, gridspec_kw={"wspace": 0.18})
            panel(a, x, y, 0)
            panel(b, far, y, 0)
            a.spines.right.set_visible(False)
            b.spines.left.set_visible(False)
            b.tick_params(left=False)
        else:
            b, a = fig.subplots(2, 1, sharex=True, gridspec_kw={"hspace": 0.15})
            panel(a, x, y, 0)
            panel(b, x, far, 0)
            a.spines.top.set_visible(False)
            b.spines.bottom.set_visible(False)
            b.tick_params(bottom=False)
        for axis, edge in ((a, 1), (b, 0)):
            for side in (0, 1):
                cx, cy = (edge, side) if dim == "x" else (side, edge)
                axis.plot([cx - 0.014, cx + 0.014], [cy - 0.014, cy + 0.014],
                          transform=axis.transAxes, clip_on=False, color="black", lw=1)
    elif family in ("shared", "multiple"):
        shared = family == "shared"
        rows, cols = rng.choice([(1, 2), (2, 1), (2, 2)])
        sx, sy = shared and rows > 1, shared and cols > 1
        axes = fig.subplots(rows, cols, sharex=sx, sharey=sy,
                            gridspec_kw={"hspace": 0.35 if sx else 0.55,
                                         "wspace": 0.18 if sy else 0.45})
        style.update(rows=rows, cols=cols, sharex=sx, sharey=sy)
        for i, ax in enumerate(axes.flat):
            panel(ax, x if sx else _limits(rng, positive=True),
                  y if sy else _limits(rng), i)
            ax.set_title(f"({'abcd'[i]})", loc="left", fontsize=8, pad=2)
    else:
        raise ValueError(family)
    return style
