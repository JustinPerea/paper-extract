"""What works in our finished Markdown files as HTML or as a link, by pandoc's reading of GitHub's Markdown.

safetext.py writes the files. This is the judge, and none of it is our own reading of Markdown: pandoc makes a syntax tree, and only what we write ourselves may be in it. We write no HTML and
no pictures. A link has to show the address it leads to, or its address has to be in the list of the converter (work/links.json)."""
import errno
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.parse

import guard
import safetext

SECONDS = 120
MAX_RSS_BYTES = 1 << 30
SAMPLE_SECONDS = 0.05
EXIT_GRACE_SECONDS = 0.1
REAP_SECONDS = 0.5
INCOMPLETE = "Markdown check incomplete for "
_UNREAD = "a file that pandoc cannot judge"
_SHOWS = re.compile(r"(?i)^(?:https?://|ftp://|mailto:)")
_plain = lambda t: urllib.parse.unquote(_SHOWS.sub("", t))          # pandoc writes %C3%A9 where the text has an é


def _said(x):
    """The words of a part of the tree."""
    if isinstance(x, list):
        return "".join(map(_said, x))
    if not isinstance(x, dict):
        return ""
    kind, c = x.get("t"), x.get("c")
    return c if kind == "Str" else " " if kind in ("Space", "SoftBreak", "LineBreak") else c[1] if kind in ("Code", "Math") else "" if kind == "Note" else _said(c)


class _Stopped(RuntimeError):
    """Only fixed messages may go into a report we could not check."""


def _resident_sizes(root, psutil):
    yield root.memory_info().rss
    for child in root.children(recursive=True):
        try:
            used = child.memory_info().rss
            if child.is_running():          # discard the sample if the PID has changed hands
                yield used
        except psutil.NoSuchProcess:
            continue


def _watch(p, psutil, terminating):
    deadline = time.monotonic() + SECONDS
    root = psutil.Process(p.pid)
    while not terminating() and root.status() != psutil.STATUS_ZOMBIE:
        start = time.monotonic()
        if start >= deadline:
            raise subprocess.TimeoutExpired(p.args, SECONDS)
        total = 0
        for rss in _resident_sizes(root, psutil):
            if not isinstance(rss, int) or rss < 0:
                raise _Stopped("the Pandoc memory monitor returned an invalid reading")
            total += rss
            if total >= MAX_RSS_BYTES:
                raise _Stopped("Pandoc reached its memory limit")
        time.sleep(max(0, min(start + SAMPLE_SECONDS, deadline) - time.monotonic()))


def _group_kill_failed(p, error):
    """Only an exited leader and an absent group make a failed signal harmless."""
    # On macOS psutil can report a zombie or lose the PID before waitpid has an exit status.
    if p.poll() is None and error.errno in (errno.EPERM, errno.ESRCH):
        try:
            p.wait(timeout=EXIT_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    if p.returncode is None:
        guard.kill_descendants(p)
        try:
            p.kill()
        except OSError as ex:
            error = ex
    elif isinstance(error, ProcessLookupError):
        return
    elif error.errno == errno.EPERM:
        # The leader has been reaped and its ID could be reused. Signal 0
        # sends nothing. Only ESRCH confirms the group is gone.
        try:
            os.killpg(p.pid, 0)
        except OSError as probe:
            if probe.errno == errno.ESRCH:
                return
    raise _Stopped("the Pandoc memory monitor could not stop the process group") from error


def _stop_and_reap(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError as ex:
        _group_kill_failed(p, ex)
    finally:
        # Even a refused direct kill must not leave the validator waiting forever.
        if p.returncode is None:
            try:
                p.wait(timeout=REAP_SECONDS)
            except (OSError, subprocess.TimeoutExpired) as ex:
                raise _Stopped("the Pandoc memory monitor could not confirm that Pandoc stopped") from ex


def _run(cmd, psutil, **streams):
    # The unreaped leader reserves the group ID, even when its children outlive it.
    # SIG_IGN or a separate reaper could release it before our cleanup.
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise _Stopped("the memory monitor cannot track Pandoc safely")
    problem = None
    with guard.defer_termination() as terminating:
        p = subprocess.Popen(cmd, start_new_session=True, **streams)
        try:
            _watch(p, psutil, terminating)
        except (_Stopped, subprocess.TimeoutExpired):
            raise
        except Exception as ex:
            problem = ex
        finally:
            _stop_and_reap(p)
    # A quick successful read may have ended between two process queries.
    if problem is not None and (p.returncode or not isinstance(problem, psutil.NoSuchProcess)):
        raise _Stopped("the Pandoc memory monitor failed") from problem
    return p.returncode


def tree(md):
    """pandoc's syntax tree of this Markdown, or None without pandoc."""
    if not shutil.which("pandoc"):
        return None
    try:
        import psutil
    except Exception as ex:
        raise _Stopped("the Pandoc memory monitor could not start") from ex
    cmd = ["pandoc", "--sandbox", "-f", "gfm", "-t", "json"]
    # Private, unlinked files let both output streams fill independently of
    # stdin. No pipe can block the sampler and there are no I/O threads to join.
    with tempfile.TemporaryFile("w+", encoding="utf-8") as src, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        src.write(md)
        src.seek(0)
        if _run(cmd, psutil, stdin=src, stdout=out, stderr=err):
            err.seek(0)
            raise RuntimeError(f"pandoc cannot read the file: {err.read(200).decode(errors='replace').strip()}")
        out.seek(0)
        blocks = json.load(out)["blocks"]
        if not isinstance(blocks, list):
            raise ValueError("invalid pandoc blocks")
        return blocks


def check(name, md, links=(), addresses=True):
    """Return actual findings separately from an incomplete read, including any earlier character findings."""
    found = works(md, links, addresses)
    if found and found[-1][0] == _UNREAD:
        return found[:-1], f"{INCOMPLETE}{name} because {found[-1][1]}"
    return found, None


def works(md, links=(), addresses=True):
    """[(what it is, the text of it)] of everything in this Markdown that we did not write; None without pandoc. links: addresses that a link with other words may have; addresses:
    whether an address that is printed may be a link to itself."""
    found = [("a character that nobody sees", hex(ord(c))) for c in dict.fromkeys(md) if c != "\n" and safetext.clean(c) != c]
    try:
        todo = [tree(md)]
    except _Stopped as ex:
        return [*found, (_UNREAD, str(ex))]
    except subprocess.TimeoutExpired:
        return [*found, (_UNREAD, f"Pandoc did not finish within {SECONDS} seconds")]
    except OSError:
        return [*found, (_UNREAD, "Pandoc could not be started or its files could not be read")]
    except (RuntimeError, ValueError, KeyError, TypeError):
        return [*found, (_UNREAD, "Pandoc could not read the file")]
    if todo == [None]:
        return None
    while todo:
        x = todo.pop()
        if isinstance(x, list):
            todo += x[::-1]
            continue
        if not isinstance(x, dict):
            continue
        kind, c = x.get("t"), x.get("c")
        if kind in ("RawInline", "RawBlock"):
            found.append(("HTML", c[1]))
        elif kind == "Image":
            found.append(("a picture", c[2][0]))
        elif kind == "Link":
            shown, (address, title) = "".join(_said(c[1]).split()), c[2]
            itself = _SHOWS.match(address) and _plain(address) in (_plain(shown), "doi.org/" + shown, "arxiv.org/abs/" + shown)          # the number of a DOI says where it leads
            if title or not (address in links and _SHOWS.match(address) or addresses and itself):
                found.append(("a link", f"{shown} -> {address}"))
        todo += [v for v in x.values() if isinstance(v, (dict, list))]
    return found
