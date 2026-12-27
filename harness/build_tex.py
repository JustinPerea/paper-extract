#!/usr/bin/env python3
"""Stage 1b: compile the arXiv TeX source so prepare_tex.py can read .aux/.bbl.

The .aux file gives ground-truth numbers for sections, figures, tables and equations, and the
.bbl file gives formatted references and author-year labels. Compiling ourselves is more
reliable than re-implementing LaTeX numbering or natbib/biblatex formatting.

Supports pdflatex, xelatex, and lualatex (auto-detected from magic comments / packages, with
automatic retry on fontspec/XeTeX/LuaTeX errors) as well as bibtex and biber (biblatex).
Copies raw/src to <paper_dir>/build, runs engine -> bibtex/biber -> engine x2, then compares
the page count with raw/paper.pdf. EPS figures that LaTeX asked for and that are not in the finished PDF go into
build/paper_extract.json, and so do drawings in PostScript code that it leaves out; the validator fails the run with them. Skips work if build/ was made by this version of the
script, unless --force.

A paper must not be able to start a program:
- Shell escape is off, so \\write18, piped \\input and Lua's os.execute and io.popen do nothing.
- EPS figures are converted to PDF before LaTeX runs (convert_eps), by a fixed command that sees no name from the paper.
- XeLaTeX stops at its .xdv file. On its own it would pass the paper's file name through a shell to xdvipdfmx, and xdvipdfmx would
  start Ghostscript with the names of the figures, and also to calculate PSTricks drawings. We run xdvipdfmx ourselves, with a configuration
  that has no conversion command and with a PATH on which it finds no program (driver_command).
- LuaLaTeX and biber run only inside an OS sandbox. LuaLaTeX runs Lua code of the paper. Biber evaluates text of the paper as Perl:
  the replacements in \\DeclareSourcemap or a biber.conf, sort keys, the sorting locale and the type of a .bib file. That is too much
  to filter. Without a sandbox the .bbl file that comes with the paper is used, and a paper that asks for LuaLaTeX is tried with
  XeLaTeX first; when that fails it takes the PDF route.
- TeX's own scripts that make a missing font, format or input file (mktexpk, mktextfm, mktexmf, mktexfmt ...) are switched off. They
  read font sources from the paper's folder, and for some fonts they start Ghostscript without -dSAFER. A font that exists only as a
  bitmap borrows the shapes of cmr10 in our build (borrow_shapes). Its widths, and so the pages, stay as they are.
- The name of a font without a metric is looked up with kpsewhich, which makes nothing here: only a plain name, inside the same sandbox as
  LaTeX and in an empty folder (font_sources).
Known limits:
- Biber can start programs inside the OS sandbox. The sandbox limits what they can read and write, not that they start.
- Ghostscript itself reads the EPS files, and versions before 10.08.0 have known holes that let a crafted file run commands (see GS_FIXED).
- PSTricks drawings lose their lines and the place of their text, because nothing calculates them; the report says so.
usage: build_tex.py <paper_dir> [--force]
"""
import json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sandbox as sb_mod  # noqa: E402
from texmath import CLASS_THEOREMS  # noqa: E402

BUILD_VERSION = 16       # raise it when a build of the same source comes out differently, so that older ones are made again
TEX_TIMEOUT = 120
EPS_TIMEOUT = 60          # seconds for one EPS figure
EPS_TOTAL_TIMEOUT = 300   # and for all of a paper
LOOKUP_TIMEOUT = 30       # for kpsewhich, which only looks for files
# The whole command: file names of the paper never reach it, because Ghostscript runs an output name such as "|cmd".
EPS_COMMAND = ["gs", "-dSAFER", "-P-", "-dBATCH", "-dNOPAUSE", "-q", "-dEPSCrop", "-dAutoRotatePages=/None", "-sDEVICE=pdfwrite",
               "-sOutputFile=out.pdf", "in.eps"]
# Ghostscript before 10.08.0: a crafted EPS file can get past -dSAFER and run commands (CVE-2026-101258, CVE-2026-125396).
# Debian and Ubuntu put the fix into older versions; from their pages about these two flaws, read on 24 December 2026:
# https://security-tracker.debian.org/tracker/CVE-2026-101258 and https://ubuntu.com/security/CVE-2026-101258
GS_FIXED = (10, 8, 0)
GS_FIXED_PACKAGES = (("10.05.1~dfsg-1+deb13u", 3), ("10.0.0~dfsg-11+deb12u", 9),
                     ("10.07.1~dfsg-1ubuntu2.", 1), ("10.06.0~dfsg-3ubuntu1.", 2), ("10.02.1~dfsg1-0ubuntu7.", 10), ("9.55.0~dfsg1-0ubuntu5.", 15))
# What xdvipdfmx reads instead of TeX Live's dvipdfmx.cfg: the same settings without D, the command that converts figures.
DRIVER_CONFIG = "V 5\nf pdftex.map\nf kanjix.map\nf ckx.map\nf borrowed.map\n"
FIGURE_SUFFIXES = (".pdf", ".eps", ".ps", ".epsi", ".epsf", ".mps", ".png", ".jpg", ".jpeg", ".jp2", ".jpf", ".bmp", ".gif", ".tif", ".tiff", ".ai", ".svg",
                   ".eps.gz", ".ps.gz")
# TeX code that runs before the paper's own file, which stays as it is. It typesets nothing.
# 1. Every figure file that LaTeX places is named in the .aux file, in a comment.
# 2. Before each page is finished, its number in the PDF and its printed number go into the .aux file, in a comment. LaTeX writes the
#    labels of a page while it finishes that page, so the labels after such a line are on that page (prepare_tex.py reads them).
# 3. Each label writes its place on the page, right before its own line (labelpages.py reads it). This changes no line or page break,
#    because LaTeX already writes something at that spot.
# 4. XeLaTeX: the converted PDF takes the place of an EPS figure and keeps the size that LaTeX read from the EPS file.
TEX_SETUP = (r"\makeatletter"
             r"\def\pe@setfile#1#2#3{\ifGin@draft\else\if@filesw\immediate\write\@auxout{\@percentchar\space paper-extract figure: #3}\fi\fi"
             r"\pe@orgsetfile{#1}{#2}{#3}}"
             r"\AddToHook{shipout/before}{\if@filesw\begingroup\let\protect\noexpand\immediate\write\@auxout{\@percentchar\space "
             r"paper-extract page: \the\numexpr\ReadonlyShipoutCounter+1\relax\space printed \thepage}\endgroup\fi}"
             # The place of a label, a paragraph or a caption is a mark in the PDF, /PE<number> MP, which draws nothing. TeX's own record of a point
             # (\pdfsavepos) knows no \resizebox, \rotatebox or TikZ node; the mark is scaled and turned with the text around it, whatever does it
             r"\ifdefined\XeTeXversion\def\pe@draw#1{\special{pdf:content #1}}\else\ifdefined\pdfextension\def\pe@draw#1{\pdfextension literal origin{#1}}"
             r"\else\def\pe@draw#1{\ifnum\pdfoutput>\z@\pdfliteral{#1}\fi}\fi\fi"
             r"\newcount\pe@m\newcount\pe@n\newcount\pe@f\def\pe@float{0}\def\pe@after{0}\let\pe@wait=0\let\pe@shown=0\def\pe@new{}\def\pe@head{0}"
             r"\let\pe@display=0"
             # hyperref links a label to what was numbered last, wherever the label stands: after a float, that is the float, when it has a caption. (LaTeX notes the same
             # without hyperref, and links nothing)
             r"\def\pe@ended{\xdef\pe@after{\the\pe@f}\if@filesw\ifdefined\hyper@anchor\ifx\pe@href\@currentHref\else\immediate\write\@auxout{\@percentchar\space paper-extract float: \the\pe@f\space\@currentHref}\fi\fi\fi}"
             # headed: 2 from the command of a heading on, 3 inside it, 1 after it, until a paragraph begins. A heading that its paragraph follows on the same line begins with it
             # the last label outside a float with no paragraph since, unless it stands right after a heading: a float or a heading that follows can be what it is meant for
             r"\def\pe@last{}\let\pe@headed=0\def\pe@next#1{\ifx\pe@last\@empty\else\if@filesw\immediate\write\@auxout{\@percentchar\space paper-extract before: \pe@last\space#1}\fi\gdef\pe@last{}\fi}"
             r"\def\pe@infloat{\ifnum\pe@float=\z@\global\advance\pe@f\@ne\edef\pe@float{\the\pe@f}\global\let\pe@href\@currentHref\aftergroup\pe@ended\pe@next\pe@float\fi}"
             r"\def\pe@rec#1{\if@filesw\global\advance\pe@m\@ne\pe@draw{/PE\the\pe@m\space MP}\begingroup\edef\x{\write\@auxout{\@percentchar\space paper-extract #1}}\expandafter\endgroup\x\fi}"
             r"\AddToHook{label}{\pe@label}\def\pe@label{\pe@isformula\let\pe@x\@currentlabel\ifdefined\@currentcounter\ifx\@currentcounter\@empty\else\protected@edef\pe@x{\csname p@\@currentcounter\endcsname\csname the\@currentcounter\endcsname}\fi\fi\pe@rec{at: \the\pe@m\space\ifmmode m\ifinner\if0\pe@display i\fi\fi\else\ifhmode h\ifinner i\fi\else\@ifundefined{@captype}{v}{x}\fi\fi"
             # a label right after a figure, with no paragraph between, is often meant for the figure, which can float to another page
             r"\space\the\pe@n\space\pe@float\ifmmode\else\ifnum\pe@after>\z@\space after \pe@after\fi\fi\pe@from\ifdefined\@currentcounter\space of \@currentcounter\fi\if0\pe@headed\else\space headed \pe@head\fi\pe@own}\ifnum\pe@float=\z@\ifmmode\else\ifhmode\ifinner\pe@wants\fi\else\pe@wants\fi\if0\pe@headed\xdef\pe@last{\the\pe@m}\else\ifnum\pe@after>\z@\xdef\pe@last{\the\pe@m}\fi\fi\fi\fi}"
             # The counter can be that of the section while the label has a number of its own, from \tag or from breqn, which numbers its formulas itself
             r"\def\pe@own{\ifdefined\@currentcounter\ifcsname the\@currentcounter\endcsname\ifx\pe@x\@currentlabel\ifcsname eq@hasNumber\endcsname\ifx\eq@hasNumber\@True\space own\fi\fi\else\space own\fi\fi\fi}"
             # Where the object with the label's number begins: at the paragraph that began first after its counter was stepped. The label can stand at the end of a theorem, an
             # item or a footnote, pages later. 0: somewhere before the label in its paragraph. Nothing: the object begins right after the label, or it is a formula, which has its
             # number at the label. After the last formula of a group with one number (subequations) the group began somewhere before it
             r"\def\pe@at#1{\csname pe@at@#1\endcsname}\def\pe@from{\ifdefined\@currentcounter\if1\pe@formula\ifmmode\else\ifinner\else\if1\pe@shown\space from 0\fi\fi\fi\else"
             r"\ifcsname pe@at@\@currentcounter\endcsname\ifnum\pe@at\@currentcounter>\z@\space from \pe@at\@currentcounter\else"
             r"\ifnum\pe@at\@currentcounter=-2 \ifvmode\else\ifinner\else\space from 0\fi\fi\fi\fi\fi\fi\fi}"
             r"\def\pe@isformula{\let\pe@formula=0\ifdefined\@currentcounter\ifcsname pe@formula@\@currentcounter\endcsname\let\pe@formula=1\fi\fi}"
             r"\@for\pe@x:=equation,parentequation\do{\expandafter\let\csname pe@formula@\pe@x\endcsname=1}"
             # a counter is stepped (-1 between paragraphs, -2 in one): its object begins with the next paragraph. What is numbered after a heading comes between that and a label.
             r"\def\pe@step#1{\ifnum\pe@float=\z@\if1\pe@headed\global\let\pe@headed=0\fi\ifmmode\else\ifcsname pe@formula@#1\endcsname\ifinner\else\global\let\pe@shown=0\fi\else"
             r"\pe@pend{#1}{\ifhmode-2\else-1\fi}\fi\fi\fi}\def\pe@pend#1#2{\expandafter\xdef\csname pe@at@#1\endcsname{#2}\begingroup\edef\x{\noexpand\g@addto@macro\noexpand\pe@new{\noexpand\pe@do{#1}}}\expandafter\endgroup\x}"
             r"\def\pe@do#1{\expandafter\xdef\csname pe@at@#1\endcsname{\the\pe@m}}"
             r"\def\pe@begins{\ifx\pe@new\@empty\else\pe@rec{begins: \the\pe@m}\pe@new\gdef\pe@new{}\fi}"
             r"\def\pe@wants{\@ifundefined{@captype}{\global\let\pe@wait=1}{}}"
             r"\AddToHook{para/begin}{\ifnum\pe@float=\z@\gdef\pe@after{0}\gdef\pe@last{}\gdef\pe@head{0}\if2\pe@headed\if@noskipsec\global\let\pe@headed=0\else\global\let\pe@headed=3\g@addto@macro\pe@new{\xdef\pe@head{\the\pe@m}}\fi\else\global\let\pe@headed=0\fi\pe@hung\ifin@\else\pe@marks\fi\fi}"
             # wrapfig ends the paragraph on which it hangs its box, and begins it again. A mark before that would be a line of its own.
             # The indentation stays the last thing, because a heading or a theorem takes it away
             r"\def\pe@marks{\pe@begins\if1\pe@wait\pe@rec{text: \the\pe@m\space\the\pe@n}\global\let\pe@wait=0\global\advance\pe@n\@ne\fi}\def\pe@hung{\in@false\ifdefined\WF@box\ifvoid\WF@box\else\in@true\fi\fi}"
             r"\AddToHook{package/wrapfig/after}{\let\pe@floathand\WF@floathand\def\WF@floathand{\pe@floathand\ifnum\pe@float=\z@{\setbox\z@\lastbox\pe@marks\ifvoid\z@\else\box\z@\fi}\fi}}"
             r"\AddToHook{begindocument/end}{\if@filesw\ifdefined\hyper@anchor\immediate\write\@auxout{\@percentchar\space paper-extract links}\fi\fi\g@addto@macro\@floatboxreset{\pe@infloat}\let\pe@xfloat\@xfloat\def\@xfloat{\pe@infloat\pe@xfloat}"
             # REVTeX has a \label of its own, without LaTeX's hook, and amsmath keeps a copy of it for formulas. One label in a box that is thrown away shows whether the hook runs
             r"\def\pe@saw{\global\let\pe@seen=1}\let\pe@seen=0\begingroup\let\pe@label\pe@saw\setbox\z@\hbox{\label{pe}}\endgroup"
             r"\if0\pe@seen\let\pe@orglabel\label\protected\def\label{\pe@label\pe@orglabel}"
             r"\ifdefined\ltx@label\let\pe@ltxlabel\ltx@label\protected\def\ltx@label{\pe@label\pe@ltxlabel}\fi\fi"
             r"\let\pe@startsection\@startsection\def\@startsection{\global\let\pe@headed=2\gdef\pe@after{0}\pe@startsection}\g@addto@macro\@afterheading{\global\let\pe@headed=1}"
             # headers and footers are paragraphs of their own, which LaTeX can set between a label and its text
             r"\let\pe@output\@outputpage\def\@outputpage{\let\pe@saved\pe@float\def\pe@float{-1}\pe@output\let\pe@float\pe@saved}"
             r"\let\pe@caption\caption\protected\def\caption{\pe@mark\pe@caption}"
             r"\let\pe@stepcounter\stepcounter\def\stepcounter#1{\pe@step{#1}\pe@stepcounter{#1}}"
             r"\everydisplay\expandafter{\the\everydisplay\global\let\pe@shown=1\let\pe@display=1}}"
             r"\def\pe@mark{\ifnum\pe@float>\z@\ifx\@captype\@undefined\else\begingroup\let\protect\noexpand"
             r"\protected@edef\pe@name{\csname\@captype name\endcsname}"
             # a space before \caption stays the last thing of its line, where LaTeX drops it
             r"\ifhmode\skip@\lastskip\unskip\fi\pe@rec{caption: \the\pe@m\space\ifhmode h\else v\fi\space\number\hsize\space\pe@float\space\@captype\space\expandafter\strip@prefix\meaning\pe@name}"
             r"\ifhmode\hskip\skip@\fi\endgroup\fi\fi}"
             r"\AddToHook{package/graphics/after}{\let\pe@orgsetfile\Gin@setfile\let\Gin@setfile\pe@setfile}"
             r"\def\pe@eps#1{\edef\pe@pdf{\Gin@base-\ifx\Gin@ext\relax eps\else\expandafter\@gobble\Gin@ext\fi-converted-to.pdf}"
             r"\IfFileExists{\pe@pdf}{\pe@includeeps{\pe@pdf}}{\pe@includeeps{#1}}}"
             r"\AddToHook{package/graphics/after}{\ifdefined\XeTeXversion\let\pe@includeeps\Ginclude@eps\let\Ginclude@eps\pe@eps\fi}"
             r"\makeatother")
# pdfLaTeX and LuaLaTeX look for the converted PDF only when epstopdf-base is loaded. Drivers before April 2024 (pdftex.def v1.2c) load it
# only when LaTeX may start programs; without it LaTeX prints a box with the file name and reports no error. This loads it at the point
# and under the conditions of the newer drivers, and only for a paper with converted figures. A paper's own settings for the folder and
# name of the converted files are set back, because convert_eps does not follow them.
EPS_SETUP = (r"\makeatletter"
             r"\def\pe@loadeps{\@ifundefined{DoNotLoadEpstopdf}{\@ifpackageloaded{pst-pdf}{}{\@ifpackageloaded{pdftricks}{}{"
             r"\@ifpackageloaded{epstopdf-base}{}{\edef\Gin@extensions{\Gin@extensions,.eps}\RequirePackage{epstopdf-base}}"
             r"\@ifundefined{ETE@suffix}{}{\def\ETE@outdir{}\def\ETE@suffix{-\SourceExt-converted-to}}}}}{}}"
             r"\AddToHook{package/graphics/after}{\ifdefined\XeTeXversion\else\AtBeginDocument{\pe@loadeps}\fi}"
             r"\makeatother")
NO_FONT_TOOLS = {tool: "0" for tool in ("MKTEXPK", "MKTEXTFM", "MKTEXMF", "MKTEXFMT", "MKTEXTEX", "MKOCP", "MKOFM")}
# Where TeX looks for its compiled formats: TeX Live's own folders, never the folder it runs in (a paper can write there in the first pass)
TEXFORMATS = os.pathsep.join(f"${tree}/web2c{sub}" for tree in ("TEXMFSYSVAR", "TEXMFSYSCONFIG", "TEXMFLOCAL", "TEXMFDIST") for sub in ("/$engine", ""))
_SAFE_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TEXMFHOME", "TEXMFCONFIG")


def _tex_env(openin_mode="p", tmp_dir=None, texmf_var=None):
    """Scrubbed environment that disables shell-escape and confines TeX/BibTeX file I/O. (Biber does not follow openin_any and openout_any.)

    TeX's own caches go to `texmf_var`, by default a folder in `tmp_dir`, never to the user's TeX folder."""
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    if tmp_dir is not None:
        env["TMPDIR"] = str(tmp_dir)
        texmf_var = texmf_var or pathlib.Path(tmp_dir) / "texmf-var"
    if texmf_var is not None:
        env["TEXMFVAR"] = str(texmf_var)
        env["TEXMFCACHE"] = str(texmf_var)
    env["openin_any"] = openin_mode
    env["openout_any"] = "p"
    env["shell_escape"] = "f"
    env["shell_escape_commands"] = ""
    env.update(NO_FONT_TOOLS)
    env["TEXFORMATS"] = TEXFORMATS
    return env


def drop_outside_links(folder):
    """Remove every link below `folder` that leads out of it, every file that has a second name somewhere (a hard link) and everything that is
    no file, folder or link. A paper can bring the first kind, and biber or LuaLaTeX can make all of them. Each folder gets its owner's
    permissions back first: a closed folder cannot be searched, and a link in it would stay."""
    root = folder.resolve()
    folder.chmod(folder.stat().st_mode | 0o700)
    for here, folders, files in os.walk(folder):      # it lists a folder after this loop has opened it, and enters no link
        for p in (pathlib.Path(here) / name for name in folders + files):
            if p.is_symlink():
                try:
                    inside = p.resolve().is_relative_to(root)
                except (OSError, RuntimeError):
                    inside = False
                if not inside:
                    p.unlink()
            elif p.is_dir():
                p.chmod(p.stat().st_mode | 0o700)
            elif not p.is_file() or p.stat().st_nlink > 1:
                p.unlink()


def write_new(path, text):
    """Write a file of ours into the build folder. A link that stands there is replaced, never followed."""
    path.unlink(missing_ok=True)
    with open(path, "xb") as f:
        f.write(text if isinstance(text, bytes) else text.encode(errors="replace"))


def why_it_does_not_start(code, said):
    """What to say about an installed program whose --version call fails, or "" when it works."""
    first = next((l.strip() for l in said.splitlines() if l.strip()), "it prints nothing")
    return "" if code == 0 else f"it is installed but does not start (exit {code}: {first[:160]})"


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


def ghostscript_flaw(version, package=""):
    """What is wrong with this Ghostscript, or "". `version` is what gs --version prints, `package` its Debian or Ubuntu package version."""
    number = tuple(int(n) for n in re.findall(r"\d+", version)[:3])
    if number and number >= GS_FIXED:
        return ""
    for start, fix in GS_FIXED_PACKAGES:
        if package.startswith(start) and (m := re.match(r"\d+", package[len(start):])) and int(m.group()) >= fix:
            return ""
    return ("a crafted EPS figure can get past -dSAFER and run commands (CVE-2026-101258, CVE-2026-125396); update to "
            f"{'.'.join(f'{n:02d}' if i == 1 else str(n) for i, n in enumerate(GS_FIXED))} or to a package with the fix")


def missing_bitmap_font(log):
    """The font that stopped the engine or xdvipdfmx, because it exists only as a bitmap that nobody made, or ""."""
    log = log.replace("\n", "")       # TeX breaks its lines after 79 characters
    m = (re.search(r"\(file ([A-Za-z0-9-]+)\)(?: \(type 3\))?: font \1 at \d+ not found", log, re.I)
         or re.search(r'Font file name "([A-Za-z0-9-]+)" was assumed but failed to locate', log))
    return m.group(1) if m else ""


def font_sizes(font):
    """A font and its other usual sizes (bbm10: bbm5 to bbm17, ecrm1000: ecrm0500 to ecrm3583), so that one more pass is enough for all."""
    name, size = re.fullmatch(r"(.*?)(\d*)", font).groups()
    sizes = {1: range(5, 18), 2: range(5, 18), 4: ("0500", "0600", "0700", "0800", "0900", "1000", "1095", "1200", "1440", "1728",
                                                   "2074", "2488", "2986", "3583")}.get(len(size), ())
    return sorted({font, *(f"{name}{s}" for s in sizes)})


def borrow_shapes(fonts):
    """TeX code that gives these fonts the shapes of cmr10. A + entry never replaces one that TeX Live has."""
    entries = "".join(r"\pe@map{+%s CMR10 <cmr10.pfb}" % f for f in fonts)
    return (r"\makeatletter\ifdefined\pdfmapline\let\pe@map\pdfmapline\else\ifdefined\pdfextension\def\pe@map#1{\pdfextension mapline{#1}}"
            r"\else\def\pe@map#1{}\fi\fi" + entries + r"\makeatother") if fonts else ""


def tex_command(engine, main_name, has_eps=False, borrowed=(), go_on=False):
    """The command that compiles the paper's main file. It starts no other program; XeLaTeX leaves a .xdv file for driver_command. go_on: past errors in
    the paper's LaTeX, as arXiv does."""
    stop_at_xdv = ["-no-pdf"] if engine == "xelatex" else []
    return [engine, "-no-shell-escape", *stop_at_xdv, "-interaction=nonstopmode", *([] if go_on else ["-halt-on-error"]), f"-jobname={pathlib.Path(main_name).stem}",
            "--", TEX_SETUP + (EPS_SETUP if has_eps else "") + borrow_shapes(borrowed) + r"\input{" + main_name + "}"]


def driver_command(stem, folder, env, borrowed=(), backend="none"):
    """The command and environment that turn XeLaTeX's .xdv file into the PDF. `folder` is a new one that only this command uses.

    xdvipdfmx starts Ghostscript in two ways. The first is the conversion command of its configuration, which ours does not have. The
    configuration goes in through its search path: with openin_any=p, `xdvipdfmx -i <file>` refuses a file outside the paper's folder and goes
    on with the default one. The second is built in: for the calculations of a PSTricks drawing (\\special{PST: ...}) it runs `gs` through a shell.
    So it gets a PATH with one empty folder and finds no program there. It is itself started by its full path; in Docker the container looks it up."""
    folder = pathlib.Path(folder)
    (folder / "nothing").mkdir(exist_ok=True)
    (folder / "dvipdfmx.cfg").write_text(DRIVER_CONFIG)
    (folder / "borrowed.map").write_text("".join(f"{f} default cmr10.pfb\n" for f in borrowed))
    own = {"PATH": str(folder / "nothing"), "DVIPDFMXINPUTS": str(folder), "TEXFONTMAPS": f"{folder}{os.pathsep}"}
    options = ["-v", "-E", "-o", f"./{stem}.pdf", f"./{stem}.xdv"]
    if backend == "docker":     # the environment of this process does not reach the container
        find = 'x=$(command -v xdvipdfmx) && p=$1 && d=$2 && m=$3 && shift 3 && exec env "PATH=$p" "DVIPDFMXINPUTS=$d" "TEXFONTMAPS=$m" "$x" "$@"'
        return ["sh", "-c", find, "sh", *own.values(), *options], env
    return [shutil.which("xdvipdfmx", path=env.get("PATH")) or "xdvipdfmx", *options], {**env, **own}


PSTRICKS_LOST = ("this paper draws with PSTricks, and our build starts no program that could draw it. Lines and shapes are missing from the built PDF, "
                 "and text that PSTricks rotates or places stands at a wrong spot there, but no text is lost. Compare these drawings with raw/paper.pdf")


def draws_with_pstricks(xdv):
    """Whether XeLaTeX's output holds a PSTricks drawing, not only the settings that loading the package writes. The words are those for which
    xdvipdfmx would start Ghostscript."""
    return bool(re.search(rb"pst: |PST: [^\0]{0,2000}?(?:RotBegin|RotEnd|LPut|HPutPos|PutBegin|PutEnd|NewNode|InitNC|Glbx|NAngle|TMatrix|TextPathShow|"
                          rb"NewtonSolving|tx@LightThreeDDict|rotAngle)", xdv))


def unsafe_figure_names(folder):
    """Figure files whose name or folder holds a quote or a control character. No arXiv source has one: arXiv does not accept them."""
    return sorted(str(f.relative_to(folder)) for f in folder.rglob("*")
                  if f.name.lower().endswith(FIGURE_SUFFIXES) and re.search(r"""['"`\x00-\x1f\x7f-\x9f]""", str(f.relative_to(folder))))


def convert_eps(folder, backend):
    """Convert every EPS figure below `folder` to the PDF that the engines look for (x.eps -> x-eps-converted-to.pdf).

    Each one is copied to a fixed name in an empty temporary folder and converted there by one fixed Ghostscript command, inside
    the same sandbox as LaTeX when there is one. Returns {file: why it was not converted}."""
    failed = {}
    end = time.monotonic() + EPS_TOTAL_TIMEOUT
    for eps in sorted(f for f in folder.rglob("*") if f.suffix.lower() == ".eps" and f.is_file()):
        pdf = eps.with_name(f"{eps.stem}-{eps.suffix[1:]}-converted-to.pdf")
        if pdf.exists():     # shipped with the source
            continue
        name = str(eps.relative_to(folder))
        if not shutil.which("gs"):
            failed[name] = "Ghostscript (gs) is not installed"
            continue
        left = end - time.monotonic()
        if left <= 0:
            failed[name] = f"the EPS figures of this paper took over {EPS_TOTAL_TIMEOUT} seconds together"
            continue
        with tempfile.TemporaryDirectory(prefix="pe_eps_") as td:
            tmp = pathlib.Path(td).resolve()
            shutil.copyfile(eps, tmp / "in.eps")
            cmd, _ = sb_mod.wrap_command(EPS_COMMAND, mode="tex", requested=backend, build_dir=tmp, tmp_dir=tmp, allow_network=False, env=_tex_env(tmp_dir=tmp))
            try:
                r = sb_mod.run(cmd, cwd=tmp, env=_tex_env(tmp_dir=tmp), capture_output=True, text=True, errors="replace",
                               stdin=subprocess.DEVNULL, timeout=min(EPS_TIMEOUT, left))
            except subprocess.TimeoutExpired:
                failed[name] = (f"Ghostscript took over {EPS_TIMEOUT} seconds" if left > EPS_TIMEOUT else
                                f"the EPS figures of this paper took over {EPS_TOTAL_TIMEOUT} seconds together")
                continue
            out = tmp / "out.pdf"
            if r.returncode or not out.is_file() or out.is_symlink() or not out.stat().st_size:
                said = " ".join((r.stdout + r.stderr).split())
                failed[name] = f"Ghostscript stopped (exit {r.returncode}): {said[:160]}"
                continue
            shutil.copyfile(out, pdf)
    return failed


def uncommented(source):
    r"""LaTeX source without its comments. \% is a percent sign, but behind a line break, \\%, it starts a comment."""
    return re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1", source)


def ignored_figures(build, stem):
    r"""Figures placed with a PostScript command of dvips (\epsfbox, \psfig, \special{psfile=...}). pdfLaTeX and LuaLaTeX leave them out
    and only write a line into the log: pdfLaTeX with the start of the command, LuaLaTeX with nothing, so there the LaTeX source is read."""
    log = re.sub(r"(?m)^(.{79})\n", r"\1", (build / f"{stem}.log").read_text(errors="ignore"))      # TeX breaks its lines after 79 characters
    name = r"""("[^"\n]+"|'[^'\n]+'|[^\s,"'}]+)"""
    command = rf"(?:psfile\s*=\s*|ps:\s*(?:plotfile|epsfile)\s+|em:\s*graph\s+){name}"
    found = re.findall(rf"special ignored!?\s*<special>\s*{command}", log, re.I) + re.findall(r"special ignored!?\s*<special>\s*psfile=(\"[^\"\n]+\.\.\.)", log, re.I)
    if re.search(r"special ignored!(?!\s*<special>)", log):
        for f in sorted(build.rglob("*.tex")):
            source = uncommented(f.read_text(errors="ignore"))
            found += re.findall(rf"\\(?:epsfbox|epsffile|psfig)\s*(?:\[[^\]]*\])?\s*\{{\s*(?:file\s*=\s*|figure\s*=\s*)?{name}", source)
            found += [n for n in re.findall(command, source, re.I) if "#" not in n]
    names = set()
    for n in found:
        n = n.strip("\"'")
        if n.endswith("..."):       # pdfTeX prints the first 64 characters
            fits = [str(f.relative_to(build)) for f in build.rglob("*") if str(f.relative_to(build)).startswith(n[:-3]) and not f.name.endswith("-converted-to.pdf")]
            n = fits[0] if len(fits) == 1 else n
        names.add(n)
    return sorted(names)


# PostScript code in a \\special: after a quote it is a picture of its own; after "ps:" or "ps::" it draws only when it paints something (PSTricks and
# others use such commands also to load and set things). The words are the painting operators of the PostScript Language Reference, 8.1 and 8.2
PS_CODE = r'(?:"|ps:.*?\b(?:u?(?:eo)?fill|u?stroke|rectfill|rectstroke|shfill|image|imagemask|colorimage|[akcxy]?show|xyshow|widthshow|awidthshow|glyphshow|execform)\b)'


def specials(build):
    """What stands in the \\special{...} commands of the paper's own files, with the braces inside."""
    out = []
    for f in sorted(build.rglob("*")):
        if f.suffix.lower() not in (".tex", ".sty", ".cls", ".def", ".ltx", ".clo", ".inc") or not f.is_file():
            continue
        source = uncommented(f.read_text(errors="ignore"))
        for m in re.finditer(r"\\special\s*\{", source):
            depth, k = 1, m.end()
            while k < len(source) and depth:
                if source[k] == "\\":          # \{ and \} are no braces, and in \\} the second backslash is taken
                    k += 2
                    continue
                depth += {"{": 1, "}": -1}.get(source[k], 0)
                k += 1
            out.append(" ".join(source[m.end():k if depth else k - 1].split()))
    return out


HIDES = r"\\(?=[A-Za-z@])|#+\d"          # a macro, or the argument of one, stands for text that is not there to read


def _paints(command):
    """Whether the text of a \\special paints something: "yes", "no", or "may" when a macro of the paper in it can bring the word that does."""
    return "yes" if re.match(PS_CODE, command, re.S) else "may" if re.search(HIDES, command) else "no"


def raw_postscript(build, stem):
    """Drawings in PostScript code of the paper (\\special{" ...}, \\special{ps: ...}) that are not in the PDF: pdfLaTeX and LuaLaTeX leave them out, and xdvipdfmx
    after XeLaTeX draws only simple ones. (how many the logs show, how many more may be one), with 1 where they do not say. pdfLaTeX's log has the first 64 characters of each
    command, with its macros written out: what paints can come after them, so for a longer one the paper's files are read, where a macro can hide the word."""
    log = re.sub(r"(?m)^(.{79})\n", r"\1", (build / f"{stem}.log").read_text(errors="ignore"))      # TeX breaks its lines after 79 characters
    left_out, may, paints = 0, 0, None
    for m in re.finditer(r"special ignored!?\s*<special>\s*(.*)", log):
        said = " ".join(m.group(1).split())
        if re.match(PS_CODE, said):
            left_out += 1
        elif said.endswith("...") and said.startswith("ps:"):
            start = said[:-3].rstrip()
            if paints is None:          # (what stands before the first macro, the command, whether it paints)
                paints = [(re.split(HIDES, s)[0].rstrip(), s, _paints(s)) for s in specials(build)]
                paints = [x for x in paints if x[1].startswith("ps:") or x[0] != x[1] and "ps:".startswith(x[0])]
            same = {p for before, s, p in paints if s.startswith(start) or before != s and (start.startswith(before) or before.startswith(start))}
            same = same or {p for _, _, p in paints}          # written with commands, its start reads differently: any drawing can be this one
            left_out += "yes" in same
            may += "yes" not in same and "may" in same
    if not left_out + may and re.search(r"special ignored!(?!\s*<special>)", log):      # LuaLaTeX does not say what it ignored
        said = {_paints(s) for s in specials(build) if s.startswith(('"', "ps:", "\\"))}
        left_out, may = int("yes" in said), int("yes" not in said and "may" in said)
    driver = (build / "x.log").read_text(errors="ignore") if (build / "x.log").exists() else ""
    return left_out + driver.count("Interpreting PS code failed"), may


def missing_eps_figures(build, stem):
    """EPS figures that LaTeX placed, by the comments TEX_SETUP writes into the .aux files, and that are not in the finished PDF."""
    asked = {}
    for aux in build.rglob("*.aux"):
        for name in re.findall(r"^% paper-extract figure: (.+)$", aux.read_text(errors="ignore"), re.M):
            name = os.path.normpath(name.replace('"', ""))
            if m := re.fullmatch(r"(.+)-(eps)-converted-to\.pdf", name, re.I):
                asked[name] = f"{m.group(1)}.{m.group(2)}"
            elif m := re.fullmatch(r"(.+)\.(eps)", name, re.I):
                asked[f"{m.group(1)}-{m.group(2)}-converted-to.pdf"] = name
    if not asked:
        return []
    import pymupdf
    doc = pymupdf.open(build / f"{stem}.pdf")
    # pdfTeX and LuaTeX write the file name into the PDF, unless the paper switches that off, and into the log; xdvipdfmx writes its own log
    placed = {os.path.normpath(doc.xref_get_key(x, "PTEX.FileName")[1].replace('"', "")) for x in range(1, doc.xref_length())}
    log = (build / f"{stem}.log").read_text(errors="ignore").replace("\n", "").replace('"', "")
    driver = (build / "x.log").read_text(errors="ignore") if (build / "x.log").exists() else ""
    return sorted(source for pdf, source in asked.items()
                  if pdf not in placed and not any(f"<{lead}{pdf}{end}" in log for lead in ("", "./") for end in "> ")
                  and not any(f"(Image:{lead}{pdf}[" in driver for lead in ("", "./")))


def missing_from_tex(build):
    """What the logs say is neither in the paper's source nor in this computer's TeX installation: ["the package needspace.sty", ...]. LaTeX stops at the
    first package it does not find, so there can be more."""
    text = lambda name: (build / name).read_text(errors="ignore") if (build / name).is_file() else ""
    log = "\n".join(text(n) for n in ("l1.log", "l2.log", "l3.log"))
    joined = re.sub(r"(?<=.{79})\n", "", log)            # TeX breaks its lines after 79 characters
    kind = {"cls": "document class", "bbx": "biblatex style", "cbx": "biblatex style", "bst": "BibTeX style"}
    found = [f"the {kind.get(n.rsplit('.', 1)[-1], 'package')} {n}" for n in
             re.findall(r"File `([\w.+/-]+\.(?:sty|cls|clo|def|cfg|fd|ldf|bbx|cbx|lbx|code\.tex))'\s+not\s+found", joined)]
    found += [f"the TikZ library {n}" for n in re.findall(r"I did not find the tikz\s+library\s+'([\w.+-]+)'", joined)]
    found += [f"the font {n}" for n in re.findall(r"Font [^\n=]*=([\w-]+)(?=\s)[^\n]*?not\s+loadable:\s+Metric", joined)]
    found += [f"the BibTeX style {n}" for n in re.findall(r"I couldn't open style file ([\w.+-]+\.bst)", text("b.log"))]
    return list(dict.fromkeys(found))


# What stands in for a class or package that this computer's TeX does not have. Some are in no TeX distribution at all (svjour3, mn2e), and arXiv has
# them. Page breaks and looks are lost, but numbers, citations and the bibliography come out, and the text is compared with the published PDF anyway.
STAND_IN = r"""% written by paper-extract: this file is not in the TeX installation
\newcommand{\peprovide}[2][0]{\providecommand{#2}[#1]{}}
"""
STAND_IN_CLASS = STAND_IN + r"""\LoadClass{article}
\RequirePackage{graphicx}
\makeatletter
\long\def\pe@one#1{\ifdefined#1\else\long\def#1##1{##1}\fi}
\pe@one\institute \pe@one\address \pe@one\affiliation \pe@one\affil \pe@one\email \pe@one\inst \pe@one\keywords \pe@one\subclass \pe@one\titlerunning
\pe@one\authorrunning \pe@one\journalname \pe@one\abstracts \pe@one\subtitle \pe@one\offprints \pe@one\shorttitle \pe@one\shortauthors \pe@one\pacs \pe@one\altaffiltext
\providecommand{\newauthor}{\par}\providecommand{\and}{, }\providecommand{\acknowledgements}{}\providecommand{\endacknowledgements}{}
\newenvironment{peacknowledge}{\par}{\par}
% theorems of the class, on one counter; the paper may define any of them anew
\let\pe@newtheorem\newtheorem
\def\pe@clear#1{\expandafter\let\csname #1\endcsname\relax\expandafter\let\csname end#1\endcsname\relax}
\def\newtheorem{\@ifstar{\pe@theorem}{\pe@theorem}}
\def\pe@theorem#1{\pe@clear{#1}\pe@newtheorem{#1}}
PE_THEOREMS
\@ifundefined{acknowledgement}{\newenvironment{acknowledgement}{\par}{\par}}{}
\makeatother
""".replace("PE_THEOREMS", "\n".join(f"\\newtheorem{{{env}}}" + ("" if env == "thm" else "[thm]") + f"{{{word}}}" for env, word in CLASS_THEOREMS.items()))


def stand_ins(build, asked):
    """Write a stand-in for each class or package that the logs miss; returns the files written now."""
    made = []
    for name in missing_from_tex(build):
        file = name.rsplit(" ", 1)[-1]
        if re.fullmatch(r"[\w+-]+\.(?:sty|cls)", file) and file not in asked and not (build / file).exists():
            write_new(build / file, STAND_IN_CLASS if file.endswith(".cls") else STAND_IN)
            made.append(file)
    return made


def font_sources(fonts, backend):
    """For each font without a compiled metric: the name of a source file in this TeX that fits its name, "" when there is none, None when that is not known.

    A font's own source has its name (ecrm1095.mf). One source for all sizes has the name without the size (ecrm.mf), and that of the Cyrillic LH fonts, such as
    larm1095, the first two letters (lacodes.mf): TeX's own mktexmf goes by these names too. It shows that the file is there, not that the font can be made from it.
    The names come from the paper: only a plain one goes to kpsewhich, behind "--". It runs in the sandbox and environment of LaTeX, with the font makers off, and in an
    empty folder, where it finds no file of the paper. It is also asked for cmr10.tfm, which every TeX has: without that answer the lookup did not work."""
    fits = {}
    for font in fonts:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", font):
            lh = [f"{font[:2]}codes.mf"] if re.fullmatch(r"(?:l[abcd]|rx)[a-z]{2}\d{4}", font) else []
            fits[font] = list(dict.fromkeys([f"{font}.mf", *lh, *(f"{stem}.mf" for stem in [font.rstrip("0123456789")] if stem)]))
    if not fits:
        return dict.fromkeys(fonts)
    names = list(dict.fromkeys(["cmr10.tfm", *(name for own in fits.values() for name in own)]))
    try:
        with tempfile.TemporaryDirectory(prefix="pe_font_") as td:
            tmp = pathlib.Path(td).resolve()
            env = _tex_env(tmp_dir=tmp)
            cmd, _ = sb_mod.wrap_command(["kpsewhich", "--no-mktex=tfm", "--no-mktex=mf", "--", *names], mode="tex", requested=backend,
                                         build_dir=tmp, tmp_dir=tmp, allow_network=False, env=env)
            r = sb_mod.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, timeout=LOOKUP_TIMEOUT)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return dict.fromkeys(fonts)
    there = {pathlib.PurePath(line).name for line in r.stdout.splitlines()}
    if "cmr10.tfm" not in there or not 0 <= r.returncode <= len(names):          # its exit code is the number of names it did not find
        return dict.fromkeys(fonts)
    return {font: next((name for name in fits[font] if name in there), "") if font in fits else None for font in fonts}


def missing_said(names, backend):
    """Name the missing files. A possible font source cannot establish whether it would make the required metric."""
    names = names[:5]
    fonts = [n.removeprefix("the font ") for n in names if n.startswith("the font ")]
    sources = font_sources(fonts, backend) if fonts else {}
    said = []
    if lacks := [n for n in names if not n.startswith("the font ")]:
        file = lacks[0].rsplit(" ", 1)[-1]
        search = f"tikzlibrary{file}.code.tex" if "TikZ" in lacks[0] else file
        guess = f", often it is `tlmgr install {file.split('.')[0]}`" if file.endswith((".sty", ".cls")) else ""
        said.append(f"missing from this computer's TeX: {', '.join(lacks)}. Install the package that holds it: `tlmgr search --global --file /{search}` names it{guess}")

    def metrics(group):
        what = "metric" if len(group) == 1 else "metrics"
        return f"missing from this computer's TeX: the compiled {what} {', '.join(f'{font}.tfm' for font in group)}. "

    if absent := [f for f, s in sources.items() if s == ""]:
        said.append(metrics(absent) + f"No matching source was found. A package may be missing. Check with `tlmgr search --global --file /{absent[0]}.tfm`")
    if there := {f: s for f, s in sources.items() if s}:
        files = list(dict.fromkeys(there.values()))
        what = "a possible source" if len(files) == 1 else "possible sources"
        said.append(metrics(there) + f"TeX found {what} ({', '.join(files)}). The build keeps font makers off")
    if unknown := [f for f, s in sources.items() if s is None]:
        said.append(metrics(unknown) + "The available font sources could not be checked")
    return "; ".join(said)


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


def drop_names_of_ours(build, stem):
    """Remove files of the paper that have the name of something this build makes. A run that stops would leave them, and they would count as its result: the authors' own main.pdf
    and main.aux, or a paper_extract.json that says that all is done. Names are compared without case, because a Mac's disk does not tell A from a. A .bbl stays: the
    references of many papers are only there. An .aux that \\externaldocument reads stays too, unless it is that of the paper itself, and so does that of a part that \\includeonly
    leaves out: LaTeX itself takes the numbers of its labels from there."""
    ours = {f"{stem}{x}".lower() for x in (".pdf", ".aux", ".out", ".log", ".bcf", ".run.xml", ".blg", ".xdv")}
    ours |= {"paper_extract.json", "error.txt", "l1.log", "l2.log", "l3.log", "b.log", "bv.log", "x.log"}
    read = {pathlib.PurePath(m.group(1).strip()).name.lower() + ".aux" for f in build.rglob("*.tex") if f.is_file()
            for m in re.finditer(r"\\external(?:cite)?document\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]+)\}", uncommented(f.read_text(errors="ignore")))}
    sources = "\n".join(uncommented(f.read_text(errors="ignore")) for f in build.rglob("*.tex") if f.is_file())
    if only := re.findall(r"\\includeonly\s*\{([^{}]*)\}", sources):
        built = {x.strip() for part in only for x in part.split(",")}
        read |= {pathlib.PurePath(x).name.lower() + ".aux" for x in map(str.strip, re.findall(r"\\include\s*\{([^{}]*)\}", sources)) if x and x not in built}
    for p in sorted(build.rglob("*"), key=lambda p: -len(p.parts)):
        name = p.name.lower()
        if p.parent == build and name in ours or name.endswith(".aux") and name not in read:
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()


def main(paper_dir, force=False):
    P = pathlib.Path(paper_dir).resolve()
    SRC, BUILD = P / "raw/src", P / "build"

    sys.path.insert(0, str(pathlib.Path(__file__).parent))
    from texmath import find_main

    def stop(why):
        """End without a build. The reason also goes to a file, because the report of the PDF route quotes it."""
        BUILD.mkdir(exist_ok=True)
        write_new(BUILD / "error.txt", why + "\n")
        sys.exit(why)

    main_name = find_main(SRC)
    main_rel = pathlib.Path(main_name)
    if main_rel.is_absolute() or ".." in main_rel.parts or main_name.startswith("-") or main_rel.stem.startswith("-"):
        stop(f"unsafe main TeX path: {main_name!r}")
    if re.search(r"""[%#{}\\~^"'`|\x00-\x1f\x7f-\x9f]""", main_name):
        stop(f"the name of the main TeX file holds a quote, a control character or a character that TeX reads as a command: {main_name!r}")
    stem = main_rel.stem

    record = BUILD / "paper_extract.json"
    try:
        made = json.loads(record.read_text()) if record.is_file() and not record.is_symlink() else {}
    except (OSError, ValueError):
        made = {}
    made = made if isinstance(made, dict) else {}
    current = made.get("version") == BUILD_VERSION and not made.get("missing_from_tex")      # it may have been installed since
    if (BUILD / f"{stem}.aux").exists() and current and not force:
        print(f"build exists ({BUILD}); use --force to rebuild")
        return 0
    if BUILD.exists():
        shutil.rmtree(BUILD)
    if bad := unsafe_figure_names(SRC):
        stop(f"LaTeX was not run, because figure file names hold quotes or control characters ({len(bad)}): {', '.join(map(repr, bad[:3]))}")
    shutil.copytree(SRC, BUILD, symlinks=True)
    build_root = BUILD.resolve()
    drop_outside_links(BUILD)
    for p in list(BUILD.rglob("*")):
        # TeX would load the paper's pdflatex.fmt instead of its own (see TEXFORMATS), and a paper's .xdv file is no output of ours
        if p.suffix.lower() in (".fmt", ".xdv") and not p.is_dir():
            p.unlink()
    drop_names_of_ours(BUILD, stem)
    if not (BUILD / main_rel).resolve().is_relative_to(build_root):
        stop(f"main TeX file escapes build dir: {main_name!r}")

    sb_backend = sb_mod.resolve_backend()

    with tempfile.TemporaryDirectory(prefix="pe_tex_") as td_tmp:
        tex_tmp = pathlib.Path(td_tmp).resolve()
        texmf_var = tex_tmp / "texmf-var"
        texmf_var.mkdir(parents=True, exist_ok=True)

        def run(cmd, log, timeout=TEX_TIMEOUT, env=None):
            """Run one tool in the build folder and keep what it printed in `log`. Links out of the folder that it made are removed."""
            code, said = run_tool(cmd, timeout, env)
            drop_outside_links(BUILD)
            write_new(BUILD / log, said)
            return code

        def run_tool(cmd, timeout, env):
            is_lua = bool(cmd and pathlib.Path(cmd[0]).name == "lualatex")
            if is_lua:
                if sb_backend == "none":
                    return 125, "refusing lualatex without an active OS sandbox (openin_any=p breaks luaotfload)\n"
                _seed_luatex_cache(texmf_var)
                cmd_env = _tex_env(openin_mode="r", tmp_dir=tex_tmp, texmf_var=texmf_var)
            elif sb_backend == "none" and cmd[0] == "biber":
                return 125, "refusing biber without an active OS sandbox (it runs Perl code that a paper can supply)\n"
            else:
                cmd_env = env or _tex_env(openin_mode="p", tmp_dir=tex_tmp)
            wrapped, _ = sb_mod.wrap_command(
                cmd,
                mode="tex",
                requested=sb_backend,
                build_dir=BUILD,
                tmp_dir=tex_tmp,
                allow_network=False,
                env=cmd_env,
            )
            try:
                r = sb_mod.run(wrapped, cwd=BUILD, env=cmd_env, capture_output=True, text=True,
                               errors="replace", stdin=subprocess.DEVNULL, timeout=timeout)
                return r.returncode, r.stdout + r.stderr
            except subprocess.TimeoutExpired as ex:
                # what it had printed comes as bytes, also with text=True, or as None
                out = "".join(part.decode("utf-8", "replace") if isinstance(part, bytes) else part or "" for part in (ex.stdout, ex.stderr))
                return 124, out + f"\n[TIMEOUT after {timeout}s]\n"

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
            return len(re.findall(r"\\(?:bibitem|harvarditem)(?![A-Za-z])|\\entry\{", t))

        shipped = sorted(BUILD.glob("*.bbl"), key=lambda f: -_bbl_entries(f))
        shipped_bbl = shipped[0].read_bytes() if shipped and _bbl_entries(shipped[0]) > 0 else b""      # biber deletes the file when it fails
        use_shipped = bool(bibs) and not have_bib and bool(shipped_bbl)
        if use_shipped and shipped[0].name != f"{stem}.bbl":
            # arXiv sources often ship the .bbl under the .bib's name, sometimes next to a stale empty <main>.bbl
            write_new(BUILD / f"{stem}.bbl", shipped_bbl)

        borrowed = []

        def until_no_font_is_missing(command, log, env=None):
            """Run command(); when it stops at a font that exists only as a bitmap, borrow shapes for that font and run it again."""
            for _ in range(20):
                code = run(command(), log, env=env)
                font = missing_bitmap_font((BUILD / log).read_text(errors="ignore")) if code else ""
                if not font or font in borrowed:
                    break
                borrowed.extend(f for f in font_sizes(font) if f not in borrowed)
            return code

        go_on, first_error, missed, stood_in = False, "", [], []

        def compile_paper(log):
            if go_on:           # the bookmarks of the pass before: nobody needs them, and an old class can fail on each one until TeX gives up
                (BUILD / f"{stem}.out").unlink(missing_ok=True)
            return until_no_font_is_missing(lambda: tex_command(engine, main_name, has_eps, borrowed, go_on), log)

        eps_failed = convert_eps(BUILD, sb_backend)
        for name, why in eps_failed.items():
            print(f"WARNING: EPS figure {name!r} not converted: {why}")
        has_eps = any(f.name.lower().endswith("-eps-converted-to.pdf") for f in BUILD.rglob("*"))

        codes = [compile_paper("l1.log")]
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
                codes = [compile_paper("l1.log")]
        # Many published papers have an error in their LaTeX (a wrong command in a formula, a letter in an old encoding). arXiv's own build goes on
        # after it, and so does this one; what the error costs is in the published PDF too, and every later check compares with that
        def said(log):
            text = (BUILD / log).read_text(errors="replace")
            error = " ".join((re.findall(r"(?m)^! (.+(?:\n(?!l\.\d|\n).+)?)", text) or ["an error"])[0].split())[:200]
            at = re.search(r"(?m)^l\.(\d+) (.*)", text)
            return error + (f" (line {at.group(1)}: {at.group(2).strip()[-80:]})" if at else "")

        if codes[0] not in (0, 124):
            first_error, go_on = said("l1.log"), True
            codes = [compile_paper("l1.log")]
            for _ in range(25):             # LaTeX stops at the first file it does not find
                missed += [x for x in missing_from_tex(BUILD) if x not in missed]
                if (BUILD / f"{stem}.pdf").exists() or not (new := stand_ins(BUILD, stood_in)):
                    break
                stood_in += new
                codes = [compile_paper("l1.log")]

        aux = (BUILD / f"{stem}.aux").read_text(errors="ignore") if (BUILD / f"{stem}.aux").exists() else ""
        bib_mode = "shipped .bbl" if use_shipped else "inline/none"
        bcf = BUILD / f"{stem}.bcf"
        if (is_biblatex or bcf.exists()) and not use_shipped:
            if bcf.exists() and shutil.which("biber"):
                brc = run(["biber", stem], "b.log")
                codes.append(brc)
                if brc == 125 and sb_backend == "none":
                    biber_said = "biber was not run: it needs an OS sandbox, and this computer has none"
                elif brc and (no_start := why_it_does_not_start(run(["biber", "--version"], "bv.log"), (BUILD / "bv.log").read_text(errors="replace"))):
                    biber_said = f"biber was not run: {no_start}"
                else:
                    biber_said = f"biber failed (exit {brc}; see build/b.log)"
                if brc == 0:
                    bib_mode = "biber"
                elif shipped_bbl:
                    write_new(BUILD / f"{stem}.bbl", shipped_bbl)
                    bib_mode = "shipped .bbl"
                    print(f"WARNING: {biber_said}; using shipped .bbl")
                else:
                    print(f"WARNING: {biber_said}; the paper ships no .bbl file, so its bibliography is missing")
                    bib_mode = "biber-failed"
            elif "\\bibdata" in aux:
                codes.append(run(["bibtex", stem], "b.log"))
                bib_mode = "bibtex"
        elif "\\bibdata" in aux and not use_shipped:
            codes.append(run(["bibtex", stem], "b.log"))
            bib_mode = "bibtex"

        for log in ("l2.log", "l3.log"):
            codes.append(compile_paper(log))
            if codes[-1] not in (0, 124) and not go_on:         # an error that only shows once LaTeX reads the files of the pass before it
                first_error, go_on = said(log), True
                codes[-1:] = [compile_paper("l1.log"), compile_paper(log)]          # that pass left an empty .aux
        driver_said = pstricks = ""
        if codes[-1] == 124:        # stopped while it wrote: what is there is not the whole paper
            driver_said = f"; {engine} was stopped after {TEX_TIMEOUT} seconds"
            for part in (f"{stem}.pdf", f"{stem}.xdv"):
                (BUILD / part).unlink(missing_ok=True)
        if engine == "xelatex" and (BUILD / f"{stem}.xdv").exists():
            if draws_with_pstricks((BUILD / f"{stem}.xdv").read_bytes()):
                print(f"WARNING: {(pstricks := PSTRICKS_LOST)}")
            folder = tempfile.mkdtemp(prefix="driver_", dir=tex_tmp)       # new, because biber could have put something into a known one
            plain = _tex_env(tmp_dir=tex_tmp)
            env = driver_command(stem, folder, plain, (), sb_backend)[1]
            codes.append(until_no_font_is_missing(lambda: driver_command(stem, folder, plain, borrowed, sb_backend)[0], "x.log", env))
            if codes[-1]:       # it stops at the first figure it cannot place, and leaves no usable PDF
                pdf_part = BUILD / f"{stem}.pdf"
                pdf_part.unlink(missing_ok=True)
                fatal = re.findall(r"xdvipdfmx:fatal: (.+)", (BUILD / "x.log").read_text(errors="replace"))
                driver_said = f"; xdvipdfmx stopped, see {BUILD}/x.log: " + (fatal[0][:160] if fatal else f"stopped after {TEX_TIMEOUT} seconds" if codes[-1] == 124 else f"exit {codes[-1]}")

    pdf = BUILD / f"{stem}.pdf"
    if not pdf.exists():
        lacks = missing_said(list(dict.fromkeys(missed + missing_from_tex(BUILD))), sb_backend)
        stop((f"{lacks}; " if lacks else "") + f"compile failed (engine={engine}, exit codes {codes}); see {BUILD}/l1.log{driver_said}"
             + "".join(f"; EPS figure {name!r} not converted: {why}" for name, why in list(eps_failed.items())[:2]))

    missing = [f"{name}: {eps_failed[name]}" if name in eps_failed else f"{name}: converted, but LaTeX did not put it into the PDF"
               for name in missing_eps_figures(BUILD, stem)]
    missing += [f"{name}: placed with a PostScript command such as \\epsfbox, which {engine} leaves out" for name in ignored_figures(BUILD, stem)]
    drawn, may_draw = raw_postscript(BUILD, stem)
    for count, what in ((drawn, "a drawing in PostScript code"), (may_draw, "a command in PostScript code that may draw something (a macro in it can hide what it does)")):
        if count:
            missing.append(f"{what} (\\special{{\" ...}}), which {engine} leaves out ({count} such place{'s' if count > 1 else ''})")
    def pages(path):
        if not path.exists():
            return None
        out = subprocess.run(["pdfinfo", "--", str(path)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Pages:\s+(\d+)", out)
        return int(m.group(1)) if m else None

    ours, theirs = pages(pdf), pages(P / "raw/paper.pdf")
    if go_on and theirs and (ours or 0) < 0.7 * theirs:
        pdf.unlink()
        stop((f"{lacks_now}; " if (lacks_now := missing_said(missed, sb_backend)) else "") + f"LaTeX stopped at an error ({first_error}) and made only {ours or 0} of the {theirs} pages; see {BUILD}/l1.log")
    if go_on:
        print(f"WARNING: the paper's LaTeX has an error; the build went on after it: {first_error}")
    lacks = missing_said(list(dict.fromkeys(missed + missing_from_tex(BUILD))), sb_backend)
    if lacks:
        print(f"WARNING: {lacks}")
    write_new(record, json.dumps({"version": BUILD_VERSION, "missing_figures": missing, "pages_built": ours, "pages_arxiv": theirs,
                                  **({"latex_error": first_error} if go_on else {}), **({"stood_in": stood_in} if stood_in else {}),
                                  **({"missing_from_tex": lacks} if lacks else {}),
                                  **({"pstricks": pstricks} if pstricks else {})}, indent=1) + "\n")
    for m in missing:
        print(f"WARNING: figure missing from the compiled paper: {m}")
    undefined = len(re.findall(r"undefined", (BUILD / f"{stem}.log").read_text(errors="ignore")))
    print(json.dumps({"main": main_name, "engine": engine, "bibliography": bib_mode,
                      "exit_codes": codes, "pages_built": ours, "pages_arxiv": theirs, "undefined_warnings": undefined, **({"fonts_with_borrowed_shapes": borrowed} if borrowed else {})}))
    if theirs is not None and ours != theirs:
        print("WARNING: page count differs from the arXiv PDF; numbering may still be fine, "
              "but check that the build used the same packages/fonts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], force="--force" in sys.argv[2:]))
