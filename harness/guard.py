"""A check that breaks or takes too long ends with a report that says FAIL.

A paper can be written by anybody. Whatever is in it, `validate.py` leaves a verdict: it starts itself a second time, waits for that program, and writes the report when the program ends without
one. The program may use so many seconds of the processor and no more. What other programs use does not count, so a busy computer changes little."""
import contextlib
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time

import safetext

INSIDE = "--inside-the-guard"
CHECKS_PENDING = "a later validation check did not finish"
STOPPED = 3                     # exit code of validate.py when the check did not get to its end. 1: it did, and the paper failed
SECONDS = (180, 10, 1800)       # for a paper, for each of its pages, and at most. The slowest of the 20 test papers took 53 seconds by the clock, with other work on the computer
BY_THE_CLOCK = 3600             # for a check that waits for something instead of working


def seconds(pages=0):
    own = os.environ.get("PAPER_EXTRACT_CHECK_SECONDS", "")
    return max(1, int(own)) if re.fullmatch(r"\d{1,6}", own) else min(SECONDS[0] + SECONDS[1] * pages, SECONDS[2])


class TookTooLong(BaseException):
    """No Exception: a check that goes on after an error of its own must not go on after this one."""


def limit(pages=0):
    """Set the time limit of this program. The first signal ends the check where it is, and its error says where that was. A check that goes on is ended five seconds later by a
    timer: Linux would kill it at the hard limit, macOS only warns."""
    import resource
    n = seconds(pages)

    def stop(*_):
        raise TookTooLong(f"the check took more than {n} seconds of computing time")
    signal.signal(signal.SIGXCPU, stop)
    most = resource.getrlimit(resource.RLIMIT_CPU)[1]
    resource.setrlimit(resource.RLIMIT_CPU, (n if most == resource.RLIM_INFINITY else min(n, most), most))
    signal.signal(signal.SIGPROF, signal.SIG_DFL)          # what it does by itself: it ends the program
    signal.setitimer(signal.ITIMER_PROF, max(0.1, n + 5 - time.process_time()))


@contextlib.contextmanager
def defer_termination():
    """Remember the first cancellation until the child is reaped. Leave ignored and custom handlers alone."""
    pending, previous = None, {}

    def request(sig, _frame):
        nonlocal pending
        pending = pending or sig

    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
                handler = signal.getsignal(sig)
                if handler == signal.SIG_DFL or (sig == signal.SIGINT and handler is signal.default_int_handler):
                    previous[sig] = signal.signal(sig, request)
        yield lambda: pending
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if pending is not None:
            signal.raise_signal(pending)


def kill_descendants(p):
    """Last resort while we still own the unreaped child. psutil checks identities before signaling."""
    if p.returncode is not None or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        return
    try:
        import psutil
    except ImportError:          # a validator without the monitor cannot have started Pandoc
        return
    with contextlib.suppress(psutil.Error, OSError):
        for child in reversed(psutil.Process(p.pid).children(recursive=True)):
            with contextlib.suppress(psutil.Error, OSError):
                child.kill()


def run(script, paper):
    """Run the check of a paper in a program of its own; its exit code, or STOPPED with a report about that."""
    P = pathlib.Path(paper).resolve()
    report = P / "out/validation_report.md"
    report.unlink(missing_ok=True)          # after a crash there must be no report of the last run
    cmd = [sys.executable, *(["-B"] if sys.dont_write_bytecode else []), str(script), str(paper), INSIDE]
    sys.stdout.flush()
    kept = []

    def show():
        for line in p.stderr:
            sys.stderr.write(safetext.clean(line))          # an error can quote the paper, also the characters that steer a terminal
            kept.append(line)
            del kept[:-400]

    def cancel(sig=signal.SIGINT):
        # Let validate.py reap Pandoc in its private session before forcing an exit.
        p.send_signal(sig)
        try:
            return p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            kill_descendants(p)
            p.kill()
            return p.wait()

    with defer_termination() as terminating:
        reader = threading.Thread(target=show, daemon=True)
        most = max(BY_THE_CLOCK, 4 * seconds())
        p = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, errors="replace")
        try:
            reader.start()
            deadline = time.monotonic() + most
            while not terminating():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    rc = cancel()
                    kept.append(f"TookTooLong: the check did not end within {most} seconds\n")
                    break
                try:
                    rc = p.wait(timeout=min(0.25, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            else:
                rc = cancel(terminating())
        except BaseException:
            cancel()
            raise
        finally:
            if reader.ident is not None:
                reader.join(timeout=5)
    if report.exists():
        if rc and rc != STOPPED:
            with report.open(errors="replace") as saved:
                header = "".join(saved.readline() for _ in range(3))
            if CHECKS_PENDING in header:          # the validator saved a Markdown stop before the later error
                print(safetext.clean(header))
                return STOPPED
        return rc
    if rc == -signal.SIGPROF:
        kept.append("TookTooLong: the check took more computing time than it may, and did not stop by itself\n")
    elif rc == -signal.SIGKILL and "TookTooLong" not in "".join(kept):
        kept.append("the system stopped the check: it used too much memory, or took too long\n")
    try:
        route = json.loads((P / "work/manifest.json").read_text()).get("route") or "tex"
    except (OSError, ValueError, AttributeError):
        route = "tex"
    stopped_report(P, "6 validate", rc, "".join(kept), route, True)
    print("**Verdict: FAIL** (failures: stage 6 validate stopped)\nfailures: ['stage 6 validate stopped']")
    return STOPPED


def stage_error(rc, out):
    """(last line a stopped stage printed, whether it is a fault in our code rather than a message to the user)."""
    lines = [l.strip() for l in (out or "").strip().splitlines() if l.strip()]
    crashed = any(l.startswith("Traceback (most recent call last)") for l in lines) or rc < 0
    return (lines[-1][:300] if lines else f"no message, exit code {rc}"), crashed


def stopped_report(P, label, rc, out, route, had_paper):
    """A stage without which there is no checked paper.md stopped: write the verdict and what to do into out/validation_report.md."""
    out = safetext.clean(out or "")
    error, crashed = stage_error(rc, out)
    log = P / "work/stage_error.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(out or f"exit code {rc}, no message\n")
    text = P / "out/paper.md"
    if label == "6 validate":
        state = "`paper.md` was written, but nothing in it has been checked against the PDF. Do not rely on it."
    elif had_paper and text.exists():
        state = "The `paper.md` in this folder is from an earlier run and does not belong to this one."
    else:
        state = "There is no finished `paper.md`."
    todo = []
    if "TookTooLong" in error or "took too long" in error:
        todo.append("The check has a time limit, because a paper can be made to hold it up. A very long paper can need more: put `PAPER_EXTRACT_CHECK_SECONDS=7200` in front of the "
                    "command. If the paper is short, please report it with its id and the error line above; `work/stage_error.log` has the full message.")
    elif crashed:
        todo.append("This is a fault in paper-extract, not in your PDF or your set-up. Please report it with the paper's id and the error line above; "
                    "`work/stage_error.log` has the full message.")
        if route == "tex":
            todo.append("Until it is fixed, `paper-extract run <paper> --route pdf` reads the paper from its PDF instead of its LaTeX.")
        elif label == "1c OCR check":
            todo.append("Until it is fixed, `--ocr off` skips this stage. A page that is only an image then has no text.")
    else:
        todo.append("The line above says what is missing. After that, run the same command again: finished steps are kept.")
        if route == "tex" and label in ("1b build TeX", "2 prepare TeX"):
            todo.append("Or leave out `--route tex`: the paper is then read from its PDF when its LaTeX does not build.")
    failure = f"stage {label} stopped"
    (P / "out").mkdir(parents=True, exist_ok=True)
    (P / "out/validation_report.md").write_text(safetext.harmless("\n".join([
        "# Validation report", "", f"**Verdict: FAIL** (failures: {failure})", "", f"The run stopped in stage {label}. {state}", "",
        f"- Error: {safetext.code(error)}", *(f"- {t}" for t in todo), ""])))
    print(f"\nThe run stopped in stage {label}: {error}\n{state}\n" + "\n".join(todo), file=sys.stderr)
