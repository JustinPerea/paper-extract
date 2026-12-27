"""Figure source files and coordinates typed directly in the LaTeX."""
import json, pathlib, re
from collections import Counter, defaultdict


def preview_angle(f, i):
    """Signed TeX degrees for this inclusion. Older quarter_turns say nothing about direction."""
    angles = f.get("preview_angles") or []
    if (isinstance(angles, list) and len(angles) == len(f["sources"]) and i in (f.get("quarter_turns") or [])
            and angles[i] in (-90, 90)):
        return angles[i]
    return 0


def turned_figure_pages(figures, pages):
    """Find unlabeled, turned drawings by their whole numbered caption in the published PDF."""
    from labelpages import letters
    candidates = [f for f in figures if not any(f.get(k) for k in ("page", "label", "label_beside", "labels_nearby", "parent"))
                  and len(f.get("sources") or []) == 1 and preview_angle(f, 0) and f.get("number") and f.get("caption")]
    if not candidates:
        return {}
    numbers = Counter(f.get("number") for f in figures)
    captions = Counter(letters(f.get("caption") or "") for f in figures)
    # Require a caption heading at a line start. A mention in prose, a figure number
    # by itself or a match that ends partway through a longer line cannot locate it.
    head = re.compile(r"(?i)^\s*fig(?:ure)?\.?\s*(\d+)\b\s*(?:[:|–—-]|\.(?!\w)|$)")
    starts, texts, ends = defaultdict(list), [], []
    for p, page in enumerate(pages):
        lines, boundaries, pos = [], set(), 0
        # The caption label and its number can be set on separate lines of the same page.
        page = re.sub(r"(?im)^([ \t]*fig(?:ure)?\.?)[ \t]*\n(?=[ \t]*\d)", r"\1 ", page)
        for line in page.splitlines():
            if m := head.match(line):
                starts[m[1]].append((p, pos + len(letters(m[0]))))
            lines.append(letters(line))
            pos += len(lines[-1])
            boundaries.add(pos)
        texts.append("".join(lines))
        ends.append(boundaries)
    printed = "\n".join(texts)
    found = {}
    for f in candidates:
        number, words = f["number"], letters(f["caption"])
        if numbers[number] != 1 or captions[words] != 1 or len(starts[number]) != 1:
            continue
        p, start = starts[number][0]
        if (len(words) >= 12 and any(c.isalpha() for c in words) and start + len(words) in ends[p]
                and texts[p].startswith(words, start) and printed.count(words) == 1):
            found[f["id"]] = str(p + 1)
    return found


PGFPLOTS_SOURCE = "pgfplots coordinates in the LaTeX"
PGFPLOTS_INTRO = "Data points copied exactly from the figure's pgfplots source (the values typed in the LaTeX, not read off the image):"


def pgfplots_warning(pg):
    """The table shares one pair of axis labels and shows only one y per series and literal x."""
    risks = []
    if pg.get("n_axes", 1) > 1:
        risks.append("The figure has multiple axes. The shared axis labels may be wrong for a series. Check its panel.")
    if any(len({x for x, y in s["points"]}) < len(s["points"]) for s in pg["series"]):
        risks.append("For repeated x values within a series, the Markdown table shows only the first y.")
    return "Unverified pgfplots table. " + " ".join(risks) if risks else ""


def pgfplots_note(warning, fid, curated=False):
    """Only the generated sidecar necessarily has the full point lists."""
    source = "the LaTeX source" if curated else f"`figures/{fid}.json`"
    return f"> **Extraction note:** {warning} See {source} for all typed pairs in source order."


def figure_source(P, name, src_root="raw/src"):
    """The file `name`, relative to the paper's LaTeX folder: inside that folder, or a page that prepare_tex.py cut out into work/pages. A link in the
    source, or "..", can lead to any file of the computer, so what a stage opens has to pass here."""
    P, root = pathlib.Path(P).resolve(), pathlib.Path(src_root)
    if root.is_absolute() or ".." in root.parts:
        return None
    try:
        path = (P / root / name).resolve()
    except (OSError, RuntimeError):
        return None
    inside = any(path.is_relative_to(folder.resolve()) and folder.resolve().is_relative_to(P) for folder in (P / root, P / "work/pages"))
    return path if inside and path.is_file() else None


def chart_stem(source):
    """The name under work/charts/ of what is measured in a figure file: its own name, unless that ends as one of our own files does (<figure>_raster.json and
    <figure>_reading.json hold the measurements in an image and the readings of a model): then something is added, so that neither writes over the other."""
    stem = pathlib.PurePosixPath(str(source)).stem
    return stem + "-drawing" if re.search(r"_(?:raster|reading)$", stem, re.I) else stem


def mark_stale(path, reason):
    """Write into a work file of an earlier run why this run could not measure its figure; whether there was such a file. Nothing in it is changed or deleted: what it holds may not be made again."""
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    path.write_text(json.dumps({**d, "stale": reason}, indent=1, ensure_ascii=False))
    return True
