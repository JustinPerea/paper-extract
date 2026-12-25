"""Where a figure file named in the manifest is, or None when the name leads out of the paper's own folders."""
import pathlib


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
