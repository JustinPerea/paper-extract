"""What a test needs: a program or system the computer must have, or a corpus paper. A test that lacks it is skipped, named with the
reason at the end of the run, and the run does not end with ALL TESTS PASSED.

Git holds a paper's results but not its raw/, build/ and most of work/, so in a fresh
checkout a test that needs those is skipped, and works once the missing files are supplied."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from corpus import papers_root  # noqa: E402

PAPERS = papers_root(pathlib.Path(__file__).resolve().parent.parent.parent)
SKIPPED = []     # (what was skipped, paper): its sources are not here
CANNOT_RUN = []  # (what was skipped, reason): this computer cannot run it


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


def can_run(ok, what, reason):
    """True when `ok`; otherwise records that this computer cannot run the test `what`, and why."""
    if not ok:
        CANNOT_RUN.append((what, reason))
        print(f"  SKIPPED  {what}: {reason}")
    return bool(ok)


def summary():
    """The last lines of a run: whether everything ran, what did not and why, and how to run it."""
    n = len(SKIPPED) + len(CANNOT_RUN)
    if not n:
        return "ALL TESTS PASSED"
    lines = [f"EVERY TEST THAT RAN PASSED, {n} SKIPPED"] + [f"  SKIPPED  {what}: {reason}" for what, reason in CANNOT_RUN]
    if SKIPPED:
        ids = sorted({pid for _, pid in SKIPPED})
        lines += [f"  SKIPPED  {len(SKIPPED)} that need the sources of {', '.join(ids)}, which are not in this checkout. To run them:",
                  f"           python {PAPERS.parent / 'restore_sources.py'} --rebuild {' '.join(ids)}"]
    return "\n".join(lines)
