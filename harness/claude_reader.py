#!/usr/bin/env python3
"""A crop_read.py reader that runs Claude via the Claude Code CLI (Claude subscription login, read-only).

crop_read.py passes the prompt as the last argument, in the packet directory. The prompt names its image files
by absolute path; this wrapper verifies every image path stays inside cwd and runs Claude under the OS
sandbox (read-only against the packet directory, host secrets denied).
usage: PAPER_EXTRACT_READER='<python> harness/claude_reader.py [--model sonnet]'
"""
import pathlib
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sandbox as sb_mod  # noqa: E402


def _extract_confined_images(prompt: str, cwd_root: pathlib.Path) -> list[str]:
    """Validate that every image path named in the prompt lives inside `cwd_root`."""
    confined = []
    for p in dict.fromkeys(re.findall(r"(/\S+?\.(?:png|jpe?g))", prompt, re.I)):
        rp = pathlib.Path(p).resolve()
        if not rp.is_relative_to(cwd_root):
            raise ValueError(f"image path escapes packet directory {cwd_root}: {p}")
        if rp.is_file():
            confined.append(str(rp))
    return confined


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    model = None
    if "--model" in args:
        i = args.index("--model")
        model = args[i + 1]
        del args[i : i + 2]
    prompt = args[-1]
    cwd_root = pathlib.Path.cwd().resolve()
    try:
        _extract_confined_images(prompt, cwd_root)
    except ValueError as ex:
        sys.stderr.write(f"claude_reader: {ex}\n")
        sys.exit(2)

    exe = shutil.which("claude") or str(pathlib.Path.home() / ".local/bin/claude")
    cmd = [exe, "-p", "--allowed-tools", "Read"]
    if model:
        cmd += ["--model", model]
    with tempfile.TemporaryDirectory(prefix="pe_creader_") as td:
        wrapped, _ = sb_mod.wrap_command(
            cmd,
            mode="reader",
            packet_dir=cwd_root,
            tmp_dir=pathlib.Path(td),
            cli_name="claude",
        )
        r = sb_mod.run(wrapped, input=prompt, capture_output=True, text=True, timeout=300, env=sb_mod.agent_env(["claude"]))
    if r.returncode != 0 or not r.stdout.strip():
        sys.stderr.write(r.stderr[-2000:] or r.stdout[-2000:])
        sys.exit(r.returncode or 1)
    if r.stderr:
        sys.stderr.write(r.stderr[-4000:])
    sys.stdout.write(r.stdout)


if __name__ == "__main__":
    main()
