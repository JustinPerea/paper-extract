"""What a test needs: a program or system the computer must have, or a corpus paper. A test that lacks it is skipped, named with the
reason at the end of the run, and the run does not end with ALL TESTS PASSED.

Git holds a paper's results but not its raw/, build/ and most of work/, so in a fresh
checkout a test that needs those is skipped, and works once the missing files are supplied."""
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from corpus import papers_root  # noqa: E402

PAPERS = papers_root(pathlib.Path(__file__).resolve().parent.parent.parent)
SKIPPED = []     # (what was skipped, paper): its sources are not here
CANNOT_RUN = []  # (what was skipped, reason): this computer cannot run it
FAILED = []      # (test, what went wrong): it stopped there, and what comes later in the same test did not run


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


def attempt(test, *args):
    """Run one test. A failure is printed and recorded, and the tests after it still run. True when it passed."""
    env, cwd = dict(os.environ), os.getcwd()
    try:
        test(*args)
        return True
    except Skip:
        raise
    except (Exception, SystemExit) as ex:      # SystemExit: a stage of the harness that a test calls ends its run this way
        traceback.print_exc(file=sys.stdout)
        FAILED.append((test.__name__, " ".join(f"{type(ex).__name__}: {ex}".split())[:300]))
        print(f"  FAILED  {test.__name__}")
        os.environ.clear()
        os.environ.update(env)
        os.chdir(cwd)
        return False


def summary():
    """The last lines of a run: what failed, whether everything ran, what did not and why, and how to run it."""
    n = len(SKIPPED) + len(CANNOT_RUN)
    if not n and not FAILED:
        return "ALL TESTS PASSED"
    lines = [f"{len(FAILED)} FAILED, {n} SKIPPED" if FAILED else f"EVERY TEST THAT RAN PASSED, {n} SKIPPED"]
    lines += [f"  FAILED  {test}: {why}" for test, why in FAILED] + [f"  SKIPPED  {what}: {reason}" for what, reason in CANNOT_RUN]
    if SKIPPED:
        ids = sorted({pid for _, pid in SKIPPED})
        lines += [f"  SKIPPED  {len(SKIPPED)} that need the sources of {', '.join(ids)}, which are not in this checkout. To run them:",
                  f"           python {PAPERS.parent / 'restore_sources.py'} --rebuild {' '.join(ids)}"]
    return "\n".join(lines)
