#!/usr/bin/env python3
"""Stage 1b: compile the arXiv TeX source so prepare_tex.py can read .aux/.bbl.

The .aux file gives ground-truth numbers for sections, figures, tables and equations, and the
.bbl file gives formatted references and author-year labels. Compiling ourselves is more
reliable than re-implementing LaTeX numbering or natbib/biblatex formatting.

Supports pdflatex, xelatex, and lualatex (auto-detected from magic comments / packages, with
automatic retry on fontspec/XeTeX/LuaTeX errors) as well as bibtex and biber (biblatex).
Copies raw/src to <paper_dir>/build, runs engine -> bibtex/biber -> engine x2, then compares
the page count with raw/paper.pdf. LaTeX may not start programs, so EPS figures are converted to PDF
before it runs (convert_eps). Skips work if build/<stem>.aux already exists unless --force.
usage: build_tex.py <paper_dir> [--force]
"""
import json, os, pathlib, re, shutil, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sandbox as sb_mod  # noqa: E402

TEX_TIMEOUT = 120
EPS_TIMEOUT = 60
# The whole command: file names of the paper never reach it, because Ghostscript runs an output name such as "|cmd".
EPS_COMMAND = ["gs", "-dSAFER", "-P-", "-dBATCH", "-dNOPAUSE", "-q", "-dEPSCrop", "-dAutoRotatePages=/None", "-sDEVICE=pdfwrite",
               "-sOutputFile=out.pdf", "in.eps"]
_SAFE_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TEXMFHOME", "TEXMFVAR", "TEXMFCACHE", "TEXMFCONFIG")


def _tex_env(openin_mode="p", tmp_dir=None, texmf_var=None):
    """Scrubbed environment that disables shell-escape and confines TeX/BibTeX/Biber file I/O."""
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    if tmp_dir is not None:
        env["TMPDIR"] = str(tmp_dir)
    if texmf_var is not None:
        env["TEXMFVAR"] = str(texmf_var)
        env["TEXMFCACHE"] = str(texmf_var)
    env["openin_any"] = openin_mode
    env["openout_any"] = "p"
    env["shell_escape"] = "f"
    env["shell_escape_commands"] = ""
    return env


def _seed_luatex_cache(texmf_var: pathlib.Path):
    """Copy existing read-only luatex font-name cache into the sandboxed TEXMFVAR to avoid a multi-second rebuild."""
    dst = texmf_var / "luatex-cache"
    if dst.exists():
        return
    home = pathlib.Path.home()
    candidates = sorted(
        list(home.glob("Library/texlive/*/texmf-var/luatex-cache"))
        + list(home.glob(".texlive*/texmf-var/luatex-cache")),
        reverse=True,
    )
    for src in candidates:
        if src.is_dir():
            try:
                shutil.copytree(src, dst, dirs_exist_ok=True)
                return
            except OSError:
                continue


def convert_eps(folder, backend):
    """Convert every EPS figure below `folder` to the PDF that pdfLaTeX looks for (x.eps -> x-eps-converted-to.pdf).

    Each one is copied to a fixed name in an empty temporary folder and converted there by one fixed Ghostscript command, inside
    the same sandbox as LaTeX when there is one. Returns {file: why it was not converted}."""
    failed = {}
    for eps in sorted(f for f in folder.rglob("*") if f.suffix.lower() == ".eps" and f.is_file()):
        pdf = eps.with_name(eps.stem + "-eps-converted-to.pdf")
        if pdf.exists():     # shipped with the source
            continue
        name = str(eps.relative_to(folder))
        if not shutil.which("gs"):
            failed[name] = "Ghostscript (gs) is not installed"
            continue
        with tempfile.TemporaryDirectory(prefix="pe_eps_") as td:
            tmp = pathlib.Path(td).resolve()
            shutil.copyfile(eps, tmp / "in.eps")
            cmd, _ = sb_mod.wrap_command(EPS_COMMAND, mode="tex", requested=backend, build_dir=tmp, tmp_dir=tmp, allow_network=False)
            try:
                r = subprocess.run(cmd, cwd=tmp, env=_tex_env(tmp_dir=tmp), capture_output=True, text=True, errors="replace",
                                   stdin=subprocess.DEVNULL, timeout=EPS_TIMEOUT)
            except subprocess.TimeoutExpired:
                failed[name] = f"Ghostscript took over {EPS_TIMEOUT} seconds"
                continue
            out = tmp / "out.pdf"
            if r.returncode or not out.is_file() or out.is_symlink() or not out.stat().st_size:
                said = " ".join((r.stdout + r.stderr).split())
                failed[name] = f"Ghostscript stopped (exit {r.returncode}): {said[:160]}"
                continue
            shutil.copyfile(out, pdf)
    return failed


def detect_engine(main_src):
    """Choose pdflatex, xelatex, or lualatex from TeX magic comments or Unicode/font packages."""
    m = re.search(r"^\s*%\s*!TEX\s+(?:TS-)?program\s*=\s*(pdflatex|xelatex|lualatex)\b", main_src[:1024], re.I | re.M)
    if m and shutil.which(m.group(1).lower()):
        return m.group(1).lower()
    # Strip commented lines before inspecting \usepackage
    active = re.sub(r"(?m)(?<!\\)%.*$", "", main_src)
    if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:luacode|luatexbase|luatextra)\b", active) and shutil.which("lualatex"):
        return "lualatex"
    if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:fontspec|unicode-math|xeCJK|polyglossia|xltxtra|xunicode)\b", active):
        if shutil.which("xelatex"):
            return "xelatex"
        if shutil.which("lualatex"):
            return "lualatex"
    return "pdflatex"


def _uses_biblatex(main_src):
    active = re.sub(r"(?m)(?<!\\)%.*$", "", main_src)
    return bool(re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\bbiblatex\b|\\addbibresource\b|\\printbibliography\b", active))


def main(paper_dir, force=False):
    P = pathlib.Path(paper_dir).resolve()
    SRC, BUILD = P / "raw/src", P / "build"

    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    from texmath import find_main

    main_name = find_main(SRC)
    main_rel = pathlib.Path(main_name)
    if main_rel.is_absolute() or ".." in main_rel.parts or main_name.startswith("-"):
        sys.exit(f"unsafe main TeX path: {main_name!r}")
    stem = main_rel.stem

    if (BUILD / f"{stem}.aux").exists() and not force:
        print(f"build exists ({BUILD}); use --force to rebuild")
        return 0
    if BUILD.exists():
        shutil.rmtree(BUILD)
    shutil.copytree(SRC, BUILD, symlinks=True)
    # Remove any symlink inside BUILD that points outside BUILD before invoking TeX
    build_root = BUILD.resolve()
    for p in list(BUILD.rglob("*")):
        if p.is_symlink():
            try:
                if not p.resolve().is_relative_to(build_root):
                    p.unlink()
            except OSError:
                p.unlink()
    if not (BUILD / main_rel).resolve().is_relative_to(build_root):
        sys.exit(f"main TeX file escapes build dir: {main_name!r}")

    sb_backend = sb_mod.resolve_backend()

    with tempfile.TemporaryDirectory(prefix="pe_tex_") as td_tmp:
        tex_tmp = pathlib.Path(td_tmp).resolve()
        texmf_var = tex_tmp / "texmf-var"
        texmf_var.mkdir(parents=True, exist_ok=True)

        def run(cmd, log, timeout=TEX_TIMEOUT):
            is_lua = bool(cmd and pathlib.Path(cmd[0]).name == "lualatex")
            if is_lua:
                if sb_backend == "none":
                    (BUILD / log).write_text("refusing lualatex without an active OS sandbox (openin_any=p breaks luaotfload)\n")
                    return 125
                _seed_luatex_cache(texmf_var)
                cmd_env = _tex_env(openin_mode="r", tmp_dir=tex_tmp, texmf_var=texmf_var)
            else:
                cmd_env = _tex_env(openin_mode="p", tmp_dir=tex_tmp)
            wrapped, _ = sb_mod.wrap_command(
                cmd,
                mode="tex",
                requested=sb_backend,
                build_dir=BUILD,
                tmp_dir=tex_tmp,
                allow_network=False,
            )
            try:
                r = subprocess.run(wrapped, cwd=BUILD, env=cmd_env, capture_output=True, text=True,
                                   errors="replace", stdin=subprocess.DEVNULL, timeout=timeout)
                (BUILD / log).write_text(r.stdout + r.stderr)
                return r.returncode
            except subprocess.TimeoutExpired as ex:
                out = (ex.stdout or "") + (ex.stderr or "")
                if isinstance(out, bytes):
                    out = out.decode("utf-8", "replace")
                (BUILD / log).write_text(out + f"\n[TIMEOUT after {timeout}s]\n")
                return 124

        main_src = (BUILD / main_rel).read_text(errors="ignore")
        engine = detect_engine(main_src)
        if engine == "lualatex" and sb_backend == "none":
            engine = "xelatex" if shutil.which("xelatex") else "lualatex"
        is_biblatex = _uses_biblatex(main_src)

        bibs = [b.strip() for m in re.finditer(r"^[^%\n]*\\(?:bibliography|addbibresource)\{([^}]*)\}", main_src, re.M)
                for b in m.group(1).split(",") if b.strip()]
        def _bib_inside(b):
            p = BUILD / (b if b.endswith(".bib") else b + ".bib")
            return p.resolve().is_relative_to(build_root) and p.is_file()
        have_bib = bool(bibs) and all(_bib_inside(b) for b in bibs)

        def _bbl_entries(f):
            t = f.read_text(errors="ignore")
            return t.count("\\bibitem") + t.count("\\entry{")

        shipped = sorted(BUILD.glob("*.bbl"), key=lambda f: -_bbl_entries(f))
        use_shipped = bool(bibs) and not have_bib and bool(shipped) and _bbl_entries(shipped[0]) > 0
        if use_shipped and shipped[0].name != f"{stem}.bbl":
            # arXiv sources often ship the .bbl under the .bib's name, sometimes next to a stale empty <main>.bbl
            shutil.copy(shipped[0], BUILD / f"{stem}.bbl")

        def compile_cmd(eng):
            return [eng, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "--", main_name]

        eps_failed = convert_eps(BUILD, sb_backend)
        for name, why in eps_failed.items():
            print(f"WARNING: EPS figure {name!r} not converted: {why}")

        codes = [run(compile_cmd(engine), "l1.log")]
        # If pdflatex failed because an included package/class requires XeTeX or LuaTeX, retry automatically
        if codes[0] != 0 and engine == "pdflatex":
            log1 = (BUILD / "l1.log").read_text(errors="ignore")
            retry_eng = None
            if re.search(r"LuaTeX is required|requires LuaTeX", log1, re.I) and shutil.which("lualatex") and sb_backend != "none":
                retry_eng = "lualatex"
            elif re.search(r"fontspec|XeTeX is required|requires XeTeX|XeTeX or LuaTeX", log1, re.I):
                retry_eng = "xelatex" if shutil.which("xelatex") else ("lualatex" if shutil.which("lualatex") and sb_backend != "none" else None)
            if retry_eng:
                engine = retry_eng
                codes = [run(compile_cmd(engine), "l1.log")]

        aux = (BUILD / f"{stem}.aux").read_text(errors="ignore") if (BUILD / f"{stem}.aux").exists() else ""
        bib_mode = "shipped .bbl" if use_shipped else "inline/none"
        bcf = BUILD / f"{stem}.bcf"
        if (is_biblatex or bcf.exists()) and not use_shipped:
            if bcf.exists() and shutil.which("biber"):
                brc = run(["biber", stem], "b.log")
                codes.append(brc)
                if brc == 0:
                    bib_mode = "biber"
                elif shipped and _bbl_entries(shipped[0]) > 0:
                    shutil.copy(shipped[0], BUILD / f"{stem}.bbl")
                    bib_mode = "shipped .bbl"
                    print("WARNING: biber failed (see build/b.log); using shipped .bbl")
                else:
                    print(f"WARNING: biber failed (exit {brc}; see build/b.log)")
                    bib_mode = "biber-failed"
            elif "\\bibdata" in aux:
                codes.append(run(["bibtex", stem], "b.log"))
                bib_mode = "bibtex"
        elif "\\bibdata" in aux and not use_shipped:
            codes.append(run(["bibtex", stem], "b.log"))
            bib_mode = "bibtex"

        codes += [run(compile_cmd(engine), "l2.log"), run(compile_cmd(engine), "l3.log")]

    pdf = BUILD / f"{stem}.pdf"
    if not pdf.exists():
        sys.exit(f"compile failed (engine={engine}, exit codes {codes}); see {BUILD}/l1.log"
                 + "".join(f"; EPS figure {name!r} not converted: {why}" for name, why in list(eps_failed.items())[:2]))

    def pages(path):
        if not path.exists():
            return None
        out = subprocess.run(["pdfinfo", "--", str(path)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Pages:\s+(\d+)", out)
        return int(m.group(1)) if m else None

    ours, theirs = pages(pdf), pages(P / "raw/paper.pdf")
    undefined = len(re.findall(r"undefined", (BUILD / f"{stem}.log").read_text(errors="ignore")))
    print(json.dumps({"main": main_name, "engine": engine, "bibliography": bib_mode,
                      "exit_codes": codes, "pages_built": ours, "pages_arxiv": theirs, "undefined_warnings": undefined}))
    if theirs is not None and ours != theirs:
        print("WARNING: page count differs from the arXiv PDF; numbering may still be fine, "
              "but check that the build used the same packages/fonts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], force="--force" in sys.argv[2:]))
