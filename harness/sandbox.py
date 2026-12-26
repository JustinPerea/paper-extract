#!/usr/bin/env python3
"""OS-level subprocess sandboxing for untrusted TeX builds, vision readers, and decompose workers.

Supports:
  - macOS Seatbelt (`sandbox-exec`, zero-setup default on Darwin)
  - Docker (`--sandbox docker`, for Linux/CI or explicit container isolation)
  - `none` (explicit opt-out; emits a warning when requested for untrusted runs)

Modes:
  - `tex`:    network disabled; write confined to `build_dir` + per-run `tmp_dir`; reads denied on `$HOME`
              (except TeX Live/Fonts caches) and sensitive `/etc` files.
  - `reader`: read-only against `packet_dir`; writes confined to `tmp_dir` + the active CLI's state dir;
              reads denied on sensitive `$HOME` dirs (`~/.ssh`, `~/.aws`, documents, project directories, etc.)
              except `packet_dir`, `harness/`, and the active Python venv.
  - `worker`: writes confined to `paper_dir/agent` + `tmp_dir` + the active CLI's state dir (`paper_dir/raw`,
              `paper_dir/work`, `paper_dir/out`, and `harness/` are kernel write-denied); reads denied on
              sensitive `$HOME` dirs and sibling projects outside `paper_dir`.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
VALID_MODES = ("auto", "seatbelt", "docker", "none")

_SENSITIVE_HOME_SUBS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".config",
    ".env",
    "Documents",
    "Desktop",
    "Downloads",
    "Developer",
)

_CLI_STATE_PATHS = {
    "droid": (".factory",),
    "claude": (".claude", ".claude.json"),
    "codex": (".codex",),
}


# The environment of an agent or a chart reader. It reads a paper that anybody can have written, so it gets the names it needs and no others: not the key for
# `extract`, and nothing else that happens to be set in the user's shell. harness/README.md explains the list.
_BASE_NAMES = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TMPDIR", "TZ",
               "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
               "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
_BASE_PREFIXES = ("LC_", "PAPER_EXTRACT_")
_SIGN_IN_NAMES = {          # from each program's documentation, December 2026
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN",
               "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_USE_MANTLE"),
    "codex": ("CODEX_HOME", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "CODEX_CA_CERTIFICATE"),
    "droid": ("FACTORY_API_KEY",),
}
_DOCKER_NAMES = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH")      # for the docker program; they do not enter the container


def _agents_in(cmd) -> set[str]:
    """Which of the agents we know a command starts: the program itself, or our own reader for it behind a Python (`python .../claude_reader.py`). The other words of a
    command say nothing: a paper's folder can be called "claude"."""
    words = [str(t) for t in cmd or ()]
    if not words:
        return set()
    program = pathlib.PurePath(words[0]).name
    if program in _SIGN_IN_NAMES:
        return {program}
    if re.fullmatch(r"python[\d.]*", program):
        script = next((w for w in words[1:] if not re.fullmatch(r"-[BEIOPSsu]+", w)), "")
        return {name for name in _SIGN_IN_NAMES if script and os.path.realpath(script) == str(HARNESS_DIR / f"{name}_reader.py")}
    return set()


def agent_env(*commands, base=None, **own) -> dict:
    """The environment for these commands: what a program needs to start, our own settings, what the agents in them need to sign in, and the names in
    PAPER_EXTRACT_AGENT_ENV. `own` is added as it is."""
    base = os.environ if base is None else base
    names = set(_BASE_NAMES) | {n for cmd in commands for agent in _agents_in(cmd) for n in _SIGN_IN_NAMES[agent]}
    names |= {n for n in base.get("PAPER_EXTRACT_AGENT_ENV", "").replace(",", " ").split()}
    try:
        names |= set(_DOCKER_NAMES) if resolve_backend() == "docker" else set()
    except (RuntimeError, ValueError):
        pass                    # wrap_command() says what is wrong with the sandbox
    return {k: v for k, v in base.items() if k in names or k.startswith(_BASE_PREFIXES)} | own


def images_in(prompt: str) -> list[str]:
    """The image files a chart prompt names: `Image 1, ...: figure.png` in the folder where the reader starts, or full paths."""
    return list(dict.fromkeys(re.findall(r"(?m)^Image[^\n]*: ([^\s/]+\.(?:png|jpe?g))$", prompt, re.I) + re.findall(r"(/\S+?\.(?:png|jpe?g))", prompt, re.I)))


def _sbpl_quote(path_str: str) -> str:
    return path_str.replace("\\", "\\\\").replace('"', '\\"')


def _resolve_unique(paths) -> list[str]:
    out = []
    seen = set()
    for p in paths or ():
        if not p:
            continue
        rp = str(pathlib.Path(p).expanduser().resolve())
        if rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def _extra_deny_reads() -> list[str]:
    raw = os.environ.get("PAPER_EXTRACT_SANDBOX_DENY_READ", "")
    if not raw:
        return []
    return [p for p in raw.split(os.pathsep) if p.strip()]


def resolve_backend(requested: str | None = None) -> str:
    """Resolve sandbox backend: 'seatbelt', 'docker', or 'none'."""
    mode = (requested or os.environ.get("PAPER_EXTRACT_SANDBOX") or "auto").strip().lower()
    if mode not in VALID_MODES:
        raise ValueError(f"invalid sandbox mode {mode!r}; expected one of {VALID_MODES}")
    if mode == "none":
        return "none"
    if mode == "seatbelt":
        if sys.platform == "darwin" and pathlib.Path("/usr/bin/sandbox-exec").exists():
            return "seatbelt"
        raise RuntimeError("seatbelt sandbox requested, but /usr/bin/sandbox-exec is unavailable on this host")
    if mode == "docker":
        if shutil.which("docker"):
            return "docker"
        raise RuntimeError("docker sandbox requested, but `docker` binary was not found on PATH")
    # mode == "auto"
    if sys.platform == "darwin" and pathlib.Path("/usr/bin/sandbox-exec").exists():
        return "seatbelt"
    if os.environ.get("PAPER_EXTRACT_DOCKER_IMAGE") and shutil.which("docker"):
        return "docker"
    return "none"


def build_seatbelt_profile(
    *,
    rw_dirs=(),
    rw_literals=(),
    ro_dirs=(),
    deny_read_dirs=(),
    deny_read_literals=(),
    allow_network: bool = True,
) -> str:
    """Construct a macOS Seatbelt SBPL profile string.

    In SBPL, the last matching rule takes precedence, so broad denials precede explicit allowlists.
    """
    lines = ["(version 1)", "(allow default)"]
    if not allow_network:
        lines.append("(deny network*)")

    lines.append("(deny file-write*)")
    write_rules = ['(literal "/dev/null")', '(subpath "/dev/fd")', '(literal "/dev/tty")']
    for d in _resolve_unique(rw_dirs):
        write_rules.append(f'(subpath "{_sbpl_quote(d)}")')
    for f in _resolve_unique(rw_literals):
        write_rules.append(f'(literal "{_sbpl_quote(f)}")')
    lines.append("(allow file-write* " + " ".join(write_rules) + ")")

    deny_rules = []
    for d in _resolve_unique(deny_read_dirs):
        deny_rules.append(f'(subpath "{_sbpl_quote(d)}")')
    for f in _resolve_unique(deny_read_literals):
        deny_rules.append(f'(literal "{_sbpl_quote(f)}")')
    if deny_rules:
        lines.append("(deny file-read-data " + " ".join(deny_rules) + ")")

    allow_read_rules = []
    for d in _resolve_unique(list(ro_dirs) + list(rw_dirs)):
        allow_read_rules.append(f'(subpath "{_sbpl_quote(d)}")')
    for f in _resolve_unique(rw_literals):
        allow_read_rules.append(f'(literal "{_sbpl_quote(f)}")')
    if allow_read_rules:
        lines.append("(allow file-read-data " + " ".join(allow_read_rules) + ")")

    return "\n".join(lines) + "\n"


def _cli_state_rules(cli_name: str | None) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    home = pathlib.Path.home().resolve()
    dirs, lits = [], []
    for rel in _CLI_STATE_PATHS.get((cli_name or "").lower(), ()):
        p = home / rel
        if p.is_file() or rel.endswith(".json"):
            lits.append(p)
            # Atomic rename temp files for the client settings are handled in its own folder when possible;
            # keep literal for the config file itself.
        else:
            dirs.append(p)
    return dirs, lits


def _venv_roots() -> list[pathlib.Path]:
    roots = [HARNESS_DIR, pathlib.Path(sys.prefix).resolve()]
    if getattr(sys, "base_prefix", None):
        roots.append(pathlib.Path(sys.base_prefix).resolve())
    return roots


def build_profile_for_mode(
    mode: str,
    *,
    paper_dir: pathlib.Path | None = None,
    build_dir: pathlib.Path | None = None,
    packet_dir: pathlib.Path | None = None,
    tmp_dir: pathlib.Path | None = None,
    cli_name: str | None = None,
    allow_network: bool | None = None,
) -> str:
    """Build a Seatbelt profile tailored to 'tex', 'reader', or 'worker'."""
    home = pathlib.Path.home().resolve()
    extra_denies = _extra_deny_reads()
    extra_deny_dirs = [p for p in extra_denies if pathlib.Path(p).is_dir()]
    extra_deny_lits = [p for p in extra_denies if not pathlib.Path(p).is_dir()]

    if mode == "tex":
        if build_dir is None:
            raise ValueError("build_dir is required for tex sandbox mode")
        rw = [build_dir]
        if tmp_dir:
            rw.append(tmp_dir)
        ro = [
            home / "Library/texlive",
            home / "Library/Fonts",
            home / ".texlive2024",
            home / ".texlive2025",
            home / ".texlive2026",
        ]
        return build_seatbelt_profile(
            rw_dirs=rw,
            ro_dirs=ro,
            deny_read_dirs=[home] + extra_deny_dirs,
            deny_read_literals=["/etc/hosts", "/private/etc/hosts", "/etc/passwd", "/private/etc/passwd"] + extra_deny_lits,
            allow_network=False if allow_network is None else allow_network,
        )

    if mode == "reader":
        if packet_dir is None:
            raise ValueError("packet_dir is required for reader sandbox mode")
        cli_dirs, cli_lits = _cli_state_rules(cli_name)
        rw = ([tmp_dir] if tmp_dir else []) + cli_dirs
        ro = [packet_dir] + _venv_roots()
        deny_dirs = [home / s for s in _SENSITIVE_HOME_SUBS if not (home / s).is_file()] + extra_deny_dirs
        deny_lits = (
            [home / s for s in _SENSITIVE_HOME_SUBS if (home / s).is_file()]
            + ["/etc/hosts", "/private/etc/hosts"]
            + extra_deny_lits
        )
        return build_seatbelt_profile(
            rw_dirs=rw,
            rw_literals=cli_lits,
            ro_dirs=ro,
            deny_read_dirs=deny_dirs,
            deny_read_literals=deny_lits,
            allow_network=True if allow_network is None else allow_network,
        )

    if mode == "worker":
        if paper_dir is None:
            raise ValueError("paper_dir is required for worker sandbox mode")
        P = pathlib.Path(paper_dir).resolve()
        agent_dir = P / "agent"
        agent_dir.mkdir(parents=True, exist_ok=True)
        cli_dirs, cli_lits = _cli_state_rules(cli_name)
        rw = [agent_dir] + ([tmp_dir] if tmp_dir else []) + cli_dirs
        ro = [P] + _venv_roots()
        deny_dirs = [home / s for s in _SENSITIVE_HOME_SUBS if not (home / s).is_file()] + extra_deny_dirs
        deny_lits = (
            [home / s for s in _SENSITIVE_HOME_SUBS if (home / s).is_file()]
            + ["/etc/hosts", "/private/etc/hosts"]
            + extra_deny_lits
        )
        net = (os.environ.get("PAPER_EXTRACT_WORKER_NO_NET") != "1") if allow_network is None else allow_network
        return build_seatbelt_profile(
            rw_dirs=rw,
            rw_literals=cli_lits,
            ro_dirs=ro,
            deny_read_dirs=deny_dirs,
            deny_read_literals=deny_lits,
            allow_network=net,
        )

    raise ValueError(f"unknown sandbox profile mode: {mode!r}")


# What build_tex.py sets for the TeX tools. A container does not have the environment of this process, so exactly these go in by name; anything
# else, such as an API key, stays out.
TEX_VARIABLES = ("openin_any", "openout_any", "shell_escape", "shell_escape_commands", "MKTEXPK", "MKTEXTFM", "MKTEXMF", "MKTEXFMT", "MKTEXTEX",
                 "MKOCP", "MKOFM", "TEXFORMATS", "TEXMFVAR", "TEXMFCACHE", "TMPDIR")


def _wrap_docker(cmd: list[str], *, mode: str, cwd: pathlib.Path, rw_dirs, ro_dirs, allow_network: bool, variables: dict | None = None) -> list[str]:
    image = os.environ.get("PAPER_EXTRACT_DOCKER_IMAGE", "paper-extract:latest")
    docker_cmd = [
        "docker", "run", "--rm", "-i",
        "--name", f"paper-extract-{uuid.uuid4().hex}",       # so that run() can stop it
        "--entrypoint", "",       # our image starts paper-extract, which would take the command for an argument
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "-w", str(cwd.resolve()),
    ]
    if not allow_network:
        docker_cmd += ["--network=none"]
    if mode == "tex":
        # the files belong to the user who runs this, not to the user of the image; a home folder that every user may write to
        docker_cmd += ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]
        docker_cmd += [part for name in TEX_VARIABLES if name in (variables or {}) for part in ("-e", f"{name}={variables[name]}")]
    mounted = set()
    for d in _resolve_unique(rw_dirs):
        docker_cmd += ["-v", f"{d}:{d}:rw"]
        mounted.add(d)
    for d in _resolve_unique(ro_dirs):
        if d not in mounted:
            docker_cmd += ["-v", f"{d}:{d}:ro"]
            mounted.add(d)
    docker_cmd.append(image)
    docker_cmd.extend(cmd)
    return docker_cmd


def wrap_command(
    cmd: list[str],
    *,
    mode: str,
    requested: str | None = None,
    paper_dir: pathlib.Path | None = None,
    build_dir: pathlib.Path | None = None,
    packet_dir: pathlib.Path | None = None,
    tmp_dir: pathlib.Path | None = None,
    cli_name: str | None = None,
    allow_network: bool | None = None,
    env: dict | None = None,
) -> tuple[list[str], str]:
    """Return `(wrapped_cmd, active_backend)` for running `cmd` under the resolved OS sandbox. `env` is the environment of a TeX tool: a container gets
    the TeX settings in it by name."""
    backend = resolve_backend(requested)
    if backend == "none":
        return list(cmd), "none"
    if backend == "seatbelt":
        profile = build_profile_for_mode(
            mode,
            paper_dir=paper_dir,
            build_dir=build_dir,
            packet_dir=packet_dir,
            tmp_dir=tmp_dir,
            cli_name=cli_name,
            allow_network=allow_network,
        )
        return ["/usr/bin/sandbox-exec", "-p", profile, *cmd], "seatbelt"
    if backend == "docker":
        if mode == "tex":
            cwd = pathlib.Path(build_dir).resolve()
            rw = [build_dir] + ([tmp_dir] if tmp_dir else [])
            ro = []
            net = False if allow_network is None else allow_network
        elif mode == "reader":
            cwd = pathlib.Path(packet_dir).resolve()
            rw = [tmp_dir] if tmp_dir else []
            ro = [packet_dir, HARNESS_DIR]
            net = True if allow_network is None else allow_network
        else:
            P = pathlib.Path(paper_dir).resolve()
            (P / "agent").mkdir(parents=True, exist_ok=True)
            cwd = P
            rw = [P / "agent"] + ([tmp_dir] if tmp_dir else [])
            ro = [P / "raw", P / "work", P / "out", HARNESS_DIR]
            net = (os.environ.get("PAPER_EXTRACT_WORKER_NO_NET") != "1") if allow_network is None else allow_network
        return _wrap_docker(cmd, mode=mode, cwd=cwd, rw_dirs=rw, ro_dirs=ro, allow_network=net, variables=env), "docker"
    return list(cmd), "none"


def stop_container(cmd, env=None):
    """Stop and remove the container that `cmd`, a command of wrap_command(), started. Any other command needs nothing."""
    if [str(c) for c in cmd[:2]] != ["docker", "run"] or "--name" not in cmd:
        return
    name = cmd[cmd.index("--name") + 1]
    try:
        r = subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)
        said = "" if r.returncode == 0 or "No such container" in r.stderr else r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as ex:
        said = str(ex)
    if said:
        print(f"WARNING: the container {name} may still run; stop it with `docker rm -f {name}` ({said[:200]})", file=sys.stderr)


def run(cmd, **options):
    """subprocess.run() for a command of wrap_command(). At a time limit, or when the user stops the run, Python ends only the `docker` program; the container
    belongs to Docker and would go on, so it is stopped here."""
    try:
        return subprocess.run(cmd, **options)
    except BaseException:
        stop_container(cmd, options.get("env"))
        raise


def make_sandbox_tmpdir(prefix: str = "pe_sb_") -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix=prefix)
