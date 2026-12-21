"""Shared corpus-directory discovery for paper-extract.

Extracted paper bundles can live either inside a local `./papers/` directory
(gitignored in this repository) or in a local sibling
repository, or at any path specified by the `PAPER_EXTRACT_CORPUS` environment
variable.
"""
import os
import pathlib

DEFAULT_REPO = pathlib.Path(__file__).resolve().parent.parent


def papers_root(repo_root: pathlib.Path | None = None) -> pathlib.Path:
    """Resolve the extracted-papers corpus root for reading/validation/QA.

    Resolution order:
      1. If `repo_root` is an explicit non-default directory (e.g. a unit-test
         TemporaryDirectory), return `repo_root / "papers"` directly so tests
         stay isolated from host environment variables and sibling repos.
      2. `PAPER_EXTRACT_CORPUS` environment variable (uses `<path>/papers` if
         that subdirectory exists, otherwise `<path>`).
      3. `<repo_root>/papers` if it exists and is non-empty.
      4. the papers folder in a sibling checkout (or the sibling directory
         itself if paper bundles sit directly at its root).
      5. Fallback `<repo_root>/papers`.
    """
    root = pathlib.Path(repo_root).resolve() if repo_root is not None else DEFAULT_REPO
    local = root / "papers"
    if root != DEFAULT_REPO:
        return local
    env = os.environ.get("PAPER_EXTRACT_CORPUS", "").strip()
    if env:
        ep = pathlib.Path(env).expanduser().resolve()
        return ep / "papers" if (ep / "papers").is_dir() else ep
    if local.is_dir() and any(local.iterdir()):
        return local
    sibling = root.parent / "paper-extract-corpus"
    if (sibling / "papers").is_dir():
        return sibling / "papers"
    if sibling.is_dir() and any((p / "out").is_dir() for p in sibling.iterdir() if p.is_dir()):
        return sibling
    return local


def default_output_root(repo_root: pathlib.Path | None = None) -> pathlib.Path:
    """Default `--out` directory for `paper-extract run` / `decompose`.

    Uses `PAPER_EXTRACT_CORPUS` when explicitly set on the default repo;
    otherwise defaults to `<repo_root>/papers` (gitignored) so ad-hoc runs do
    not dirty a sibling checkout unexpectedly.
    """
    root = pathlib.Path(repo_root).resolve() if repo_root is not None else DEFAULT_REPO
    if root == DEFAULT_REPO:
        env = os.environ.get("PAPER_EXTRACT_CORPUS", "").strip()
        if env:
            ep = pathlib.Path(env).expanduser().resolve()
            return ep / "papers" if (ep / "papers").is_dir() else ep
    return root / "papers"
