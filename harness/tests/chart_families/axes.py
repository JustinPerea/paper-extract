"""Axis stress cases. Values use the units printed on the complete axis."""
from math import log10

FAMILIES = ("log", "ticks", "offset", "reversed")


def draw(fig, family, rng, record):
    ax = fig.add_subplot()
    ax.set_xlabel("Training step")
    ax.set_ylabel("Residual")
    mode = family
    xmin, xmax, ymin, ymax = 0., 10., 0., 100.
    if family == "log":
        mode = rng.choice(["x", "y", "xy"])
        for dim in mode:
            low, high = rng.choice([(-3, 1), (0, 4), (-1, 2)])
            ticks = [10. ** i for i in range(low, high + 1)]
            getattr(ax, "set_" + dim + "scale")("log")
            if rng.getrandbits(1):
                getattr(ax, "set_" + dim + "ticks")(ticks, [f"{t:g}" for t in ticks])
            if dim == "x":
                xmin, xmax = ticks[0], ticks[-1]
            else:
                ymin, ymax = ticks[0], ticks[-1]
    elif family == "offset":
        mode = rng.choice(["large", "small", "plus", "minus"])
        unit = dict(large=1e6, small=1e-7, plus=1., minus=1.)[mode]
        offset = dict(plus=1e6, minus=-1e6).get(mode, 0.)
        ymin, ymax = offset, offset + 10 * unit
        ax.ticklabel_format(axis="y", style="sci", scilimits=(0, 0),
                            useOffset=True, useMathText=bool(rng.getrandbits(1)))
    elif family == "ticks":
        mode = rng.choice(["percent", "comma", "exp", "negative", "padded", "k", "rotated"])
        ymin, ymax, fmt = {
            "percent": (0., 100., lambda y: f"{y:.0f}%"),
            "comma": (0., 10000., lambda y: f"{y:,.0f}"),
            "exp": (0., 0.005, lambda y: f"{y:.0e}"),
            "negative": (-100., 0., lambda y: str(int(y)).replace("-", "−")),
            "padded": (0., 100., lambda y: f"{y:04.0f}"),
            "k": (0., 10000., lambda y: f"{y/1000:g}k"),
            "rotated": (0., 100., lambda y: f"{y:.1f}")
        }[mode]
        ticks = [ymin + i * (ymax - ymin) / 5 for i in range(6)]
        ax.set_yticks(ticks, [fmt(y) for y in ticks], rotation=35 if mode == "rotated" else 0)
    else:
        mode = rng.choice(["x", "y", "xy"])
    ax.set(xlim=(xmin, xmax), ylim=(ymin, ymax))
    if family == "reversed":
        for dim in mode:
            getattr(ax, "invert_" + dim + "axis")()
    if rng.getrandbits(1):
        ax.grid(color=".87", linewidth=.5, linestyle="--")

    def interp(a, b, u, dim):
        if family == "log" and dim in mode:
            return 10 ** (log10(a) + u * log10(b / a))
        return a + u * (b - a)

    n = rng.randint(4, 16)
    xs = [interp(xmin, xmax, (i + .5) / n, "x") for i in range(n)]
    ys = [interp(ymin, ymax, rng.uniform(.08, .92), "y") for _ in xs]
    color = rng.choice(["#25599a", "#a8303a", "#257660"])
    marker = rng.choice(["o", None, "^"])
    ax.plot(xs, ys, marker=marker, color=color, markersize=4)
    for x, y in zip(xs, ys):
        record(ax, "Residual", x, y, color=color)
    return dict(mode=mode, marker=marker)
