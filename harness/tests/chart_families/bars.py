"""Independent rectangular marks, distribution summaries and color grids."""

from matplotlib import colormaps
from matplotlib.colors import to_hex

FAMILIES = ("bar", "grouped", "stacked", "histogram", "box", "heatmap")
PALETTES = [
    ("#3973ac", "#d26a2b", "#268d72"),
    ("#333333", "#888888", "#cccccc"),
    ("#6f4c9b", "#11a579", "#e68310"),
]


def _bars(ax, family, rng, record, colors):
    n = rng.randint(3, 7)
    m = 1 if family == "bar" else rng.randint(2, 3)
    stacked = family == "stacked"
    signed = not stacked and rng.random() < .25
    repeat = m > 1 and rng.random() < .2
    categories = rng.choice([True, False])
    scale = rng.choice([.01, .1, 1, 10])
    width = rng.choice([.6, .8, .9]) / (1 if stacked else m)
    labels = [chr(65 + i) if categories else str(i) for i in range(n)]
    bottoms = [0.] * n
    for j in range(m):
        series = ("Train", "Test", "Holdout")[j]
        color = colors[0] if repeat else colors[j]
        offset = 0 if stacked else (j - (m - 1) / 2) * width
        xs = [i + offset for i in range(n)]
        ys = [rng.randint(5, 49) * scale for _ in xs]
        if signed:
            ys[rng.randrange(n)] *= -1
        ax.bar(xs, ys, width, bottom=bottoms, color=color, label=series,
               hatch=("", "//", "xx")[j] if repeat else "",
               edgecolor="black" if repeat else "white", linewidth=.45)
        for i, (x, value, base) in enumerate(zip(xs, ys, bottoms)):
            record(ax, series, x, base + value, role="bar", value=value,
                   base=base, width=width, color=color, label=labels[i], group=i)
            if stacked:
                bottoms[i] += value
    ax.set_xticks(range(n), labels)
    ax.set_xlabel("Cohort" if categories else "Round")
    ax.set_ylabel("Change" if signed else "Latency (ms)")
    if m > 1:
        ax.margins(y=.25)
        ax.legend(loc="upper center", ncol=m, fontsize=8, frameon=False)
    return dict(series=m, signed=signed, repeated_color=repeat,
                categorical=categories, scale=scale, width=width)


def _histogram(ax, rng, record, color):
    n = rng.randint(5, 12)
    step = rng.choice([.25, 1, 5])
    edges = [rng.choice([0, -n // 2]) * step]
    uneven = rng.random() < .35
    for _ in range(n):
        edges.append(edges[-1] + step * (rng.choice([1, 2]) if uneven else 1))
    counts = [1] * n
    for _ in range(rng.randint(60, 300)):
        k = int(rng.gauss(n / 2, n / 5))
        if 0 <= k < n:
            counts[k] += 1
    # Every observation in a bin has the same representative midpoint.
    centers = [(a + b) / 2 for a, b in zip(edges, edges[1:])]
    observations = [x for x, count in zip(centers, counts) for _ in range(count)]
    ax.hist(observations, bins=edges, color=color, edgecolor="white", linewidth=.5)
    for x, count, a, b in zip(centers, counts, edges, edges[1:]):
        record(ax, "Count", x, count, role="bar", value=count, base=0,
               left=a, right=b, width=b - a, color=color)
    ax.set(xlabel="Residual", ylabel="Count")
    return dict(bins=n, uneven=uneven, step=step)


def _box(ax, rng, record, color):
    n = rng.randint(2, 6)
    categories = rng.choice([True, False])
    width = rng.choice([.35, .6])
    stats = []
    for x in range(1, n + 1):
        label = chr(64 + x) if categories else str(x)
        median = rng.randint(15, 60)
        low, high = median - rng.randint(3, 8), median + rng.randint(3, 8)
        outliers = [high + 2 * (high - low)] if rng.random() < .4 else []
        summary = dict(whislo=low - rng.randint(2, 8), q1=low, med=median,
                       q3=high, whishi=high + rng.randint(2, 8))
        stats.append(dict(summary, label=label, fliers=outliers))
        for role, y in summary.items():
            record(ax, "Score", x, y, role=role, color=color, label=label, width=width)
        for y in outliers:
            record(ax, "Score", x, y, role="flier", color=color, label=label)
    ax.bxp(stats, widths=width, patch_artist=True, boxprops=dict(facecolor=color),
           medianprops=dict(color="white", linewidth=1.4),
           flierprops=dict(markeredgecolor=color))
    ax.set(xlabel="Sample", ylabel="Score")
    return dict(boxes=n, categorical=categories, width=width)


def _heatmap(ax, rng, record):
    ny, nx = rng.randint(3, 8), rng.randint(3, 8)
    cmap = colormaps[rng.choice(["viridis", "Blues", "magma"])]
    values = [[rng.randint(1, 99) / 100 for _ in range(nx)] for _ in range(ny)]
    ax.pcolormesh(values, vmin=0, vmax=1, cmap=cmap, shading="flat")
    scale = ax.figure.colorbar(ax.collections[-1], ax=ax, label="Accuracy")
    scale.solids.set_rasterized(False)
    ax.invert_yaxis()
    ax.set_xticks([i + .5 for i in range(nx)], [chr(65 + i) for i in range(nx)])
    ax.set_yticks([i + .5 for i in range(ny)], [str(i + 1) for i in range(ny)])
    ax.set(xlabel="Cohort", ylabel="Run")
    annotated = rng.choice([True, False])
    for i, row in enumerate(values):
        for j, value in enumerate(row):
            color = cmap(value)
            record(ax, "Accuracy", j + .5, i + .5, role="cell", value=value,
                   color=to_hex(color), label=chr(65 + j), row=i + 1)
            if annotated:
                ink = "white" if sum(color[:3]) < 1.5 else "black"
                ax.text(j + .5, i + .5, f"{value:.2f}", ha="center",
                        va="center", fontsize=7, color=ink)
    return dict(rows=ny, columns=nx, cmap=cmap.name, annotated=annotated)


def draw(fig, family, rng, record):
    ax = fig.add_subplot()
    colors = rng.choice(PALETTES)
    if family == "heatmap":
        return _heatmap(ax, rng, record)
    if family == "box":
        return _box(ax, rng, record, colors[0])
    if family == "histogram":
        return _histogram(ax, rng, record, colors[0])
    if family in ("bar", "grouped", "stacked"):
        return _bars(ax, family, rng, record, colors)
    raise ValueError(family)
