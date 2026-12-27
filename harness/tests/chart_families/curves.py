"""Generate measurements before drawing paths, symbols or error intervals."""
import math

FAMILIES = ("line", "scatter", "repeated", "overlap", "missing",
            "error_x", "error_y", "error_xy")
COLORS = ("#0072b2", "#d55e00", "#009e73", "#aa4499", "#333333")
NAMES = ("Control", "Treated", "Baseline")


def draw(fig, family, rng, record):
    ax = fig.add_subplot()
    n = rng.randint(6, 18)
    count = 2 if family in ("overlap", "repeated") else rng.choice((1, 1, 2, 3))
    colors = rng.sample(COLORS, count)
    if family == "repeated":
        colors[1] = colors[0]  # Dashes and symbols identify the two legend entries.
    start = rng.choice((-5, 0, 1, 10))
    dx = rng.choice((0.25, 1, 5))
    scale = rng.choice((0.1, 1, 10))
    jitter = family == "scatter" or rng.random() < 0.33
    xs = [start + dx * (i + (rng.uniform(-0.3, 0.3) if jitter else 0)) for i in range(n)]
    offset = rng.choice((-4, 0, 0, 2))
    data = []
    for j in range(count):
        phase = rng.uniform(-1, 1)
        slope = rng.uniform(-3, 3)
        noise = 1 if family == "scatter" else 0.25
        data.append([round(scale * (offset + 4 + j + slope * i / n
                                   + math.sin(phase + 7 * i / n) + rng.uniform(-noise, noise)), 6)
                     for i in range(n)])

    missing, overlap = [], []
    if family == "missing":
        first = rng.randint(2, n - 4)
        missing = list(range(first, first + rng.randint(1, 2)))
        for i in missing:
            data[0][i] = math.nan
    if family == "overlap":
        first = rng.randint(1, n // 2)
        overlap = list(range(first, rng.randint(first + 2, n - 1)))
        for i in overlap:
            data[1][i] = data[0][i]

    use_seaborn = family in ("line", "scatter") and rng.random() < 0.35
    if use_seaborn:
        import seaborn as sns
    grid = rng.choice((None, "both", "y"))
    if grid:
        ax.set_axisbelow(True)
        ax.grid(axis=grid, linewidth=0.5, color="#dadada")
    marks = rng.sample(("o", "s", "^", "D", "v"), count)
    if family in ("line", "missing", "overlap") and rng.random() < 0.5:
        marks = [""] * count
    cap = rng.choice((0, 2, 4))
    styles = []
    for j, ys in enumerate(data):
        opts = dict(label=NAMES[j], color=colors[j], marker=marks[j])
        style = ("-", "--", ":")[j]
        bounds = [{} for _ in ys]
        if family.startswith("error_"):
            intervals = {}
            for coord, values, unit in (("x", xs, dx), ("y", ys, scale)):
                if coord not in family.split("_")[1]:
                    continue
                factor = unit * (0.28 if coord == "x" else 0.65)
                low, high = [[factor * rng.uniform(0.3, 1) for _ in ys] for _ in range(2)]
                intervals[coord + "err"] = [low, high]
                for i, v in enumerate(values):
                    bounds[i][coord + "low"] = v - low[i]
                    bounds[i][coord + "high"] = v + high[i]
            style = rng.choice(("none", style))
            ax.errorbar(xs, ys, linestyle=style, capsize=cap,
                        markersize=4, elinewidth=0.9, **opts, **intervals)
        elif family == "scatter":
            style = "none"
            size = rng.choice((12, 25, 36))
            if use_seaborn:
                sns.scatterplot(ax=ax, x=xs, y=ys, s=size, **opts)
            else:
                ax.scatter(xs, ys, s=size, **opts)
        elif use_seaborn:
            sns.lineplot(x=xs, y=ys, ax=ax, estimator=None, errorbar=None,
                         linestyle=style, markersize=4, **opts)
        else:
            ax.plot(xs, ys, linestyle=style, markersize=4, **opts)
        styles.append(style)
        for x, y, interval in zip(xs, ys, bounds):
            if math.isfinite(y):
                record(ax, NAMES[j], x, y, color=colors[j], **interval)

    fig.subplots_adjust(bottom=0.18, left=0.18, right=0.96)
    if count > 1:
        fig.subplots_adjust(top=0.83)
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=count,
                  fontsize=8, frameon=False, columnspacing=1)
    ax.set(xlabel="Time (s)", ylabel="Response")
    return dict(library="seaborn" if use_seaborn else "matplotlib", grid=grid,
                missing=missing, overlap=overlap, markers=marks, styles=styles, jitter=jitter,
                capsize=cap if family.startswith("error_") else None)
