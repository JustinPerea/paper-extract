"""Where a figure file named in the manifest is, or None when the name leads out of the paper's own folders."""
import json, pathlib, re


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
