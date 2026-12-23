"""Corpus papers the tests use. Git holds a paper's results but not its raw/, build/ and most of work/, so in a fresh
checkout a test that needs those is skipped, listed at the end of the run, and works once the missing files are supplied."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from corpus import papers_root  # noqa: E402

PAPERS = papers_root(pathlib.Path(__file__).resolve().parent.parent.parent)
SKIPPED = []     # (what was skipped, paper)


class Skip(Exception):
    """Raised inside a test whose paper has no restored sources; the runner records it and goes on."""


def restored(pid):
    return (PAPERS / pid / "raw/paper.pdf").exists() and (PAPERS / pid / "work/manifest.json").exists()


def has_sources(pid, what):
    """True when the paper's sources are here; otherwise records that `what` was skipped."""
    if restored(pid):
        return True
    SKIPPED.append((what, pid))
    print(f"  SKIPPED  {what}: {pid} has no raw/ or work/ in this checkout")
    return False


def summary():
    """The last line of a run: whether everything ran, and how to run what did not."""
    if not SKIPPED:
        return "ALL TESTS PASSED"
    ids = sorted({pid for _, pid in SKIPPED})
    return (f"EVERY TEST THAT RAN PASSED, {len(SKIPPED)} SKIPPED: the sources of {', '.join(ids)} are not in this checkout.\n"
            f"To run them: python {PAPERS.parent / 'restore_sources.py'} --rebuild {' '.join(ids)}")
