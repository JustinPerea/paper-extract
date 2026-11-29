#!/usr/bin/env python3
"""Stage 1b: compile the arXiv TeX source so prepare_tex.py can read .aux/.bbl.

The .aux file gives ground-truth numbers for sections, figures, tables and equations, and the
.bbl file gives formatted references and author-year labels. Compiling ourselves is more
reliable than re-implementing LaTeX numbering or natbib formatting.

Copies raw/src to <paper_dir>/build, runs pdflatex -> bibtex (if a .bib/.bst is used) ->
pdflatex x2, then compares the page count with raw/paper.pdf. Skips work if build/main.aux
already exists unless --force is given.
usage: build_tex.py <paper_dir> [--force]
"""
import json, pathlib, re, shutil, subprocess, sys

P = pathlib.Path(sys.argv[1]).resolve()
SRC, BUILD = P / "raw/src", P / "build"
force = "--force" in sys.argv

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from texmath import find_main

main_name = find_main(SRC)
stem = pathlib.Path(main_name).stem

if (BUILD / f"{stem}.aux").exists() and not force:
    print(f"build exists ({BUILD}); use --force to rebuild")
    sys.exit(0)
if BUILD.exists():
    shutil.rmtree(BUILD)
shutil.copytree(SRC, BUILD)


def run(cmd, log):
    r = subprocess.run(cmd, cwd=BUILD, capture_output=True, text=True, errors="replace")
    (BUILD / log).write_text(r.stdout + r.stderr)
    return r.returncode


tex = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", main_name]
main_src = (BUILD / main_name).read_text(errors="ignore")
bibs = [b.strip() for m in re.finditer(r"^[^%\n]*\\bibliography\{([^}]*)\}", main_src, re.M) for b in m.group(1).split(",")]
have_bib = bibs and all((BUILD / (b if b.endswith(".bib") else b + ".bib")).exists() for b in bibs)
shipped = sorted(BUILD.glob("*.bbl"), key=lambda f: -f.read_text(errors="ignore").count("\\bibitem"))
use_shipped = bool(bibs) and not have_bib and shipped and "\\bibitem" in shipped[0].read_text(errors="ignore")
if use_shipped and shipped[0].name != f"{stem}.bbl":
    # arXiv sources often ship the .bbl under the .bib's name, sometimes next to a stale empty <main>.bbl
    shutil.copy(shipped[0], BUILD / f"{stem}.bbl")
codes = [run(tex, "l1.log")]
aux = (BUILD / f"{stem}.aux").read_text(errors="ignore") if (BUILD / f"{stem}.aux").exists() else ""
if "\\bibdata" in aux and not use_shipped:
    codes.append(run(["bibtex", stem], "b.log"))
codes += [run(tex, "l2.log"), run(tex, "l3.log")]

pdf = BUILD / f"{stem}.pdf"
if not pdf.exists():
    sys.exit(f"compile failed (exit codes {codes}); see {BUILD}/l1.log")


def pages(path):
    out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", out)
    return int(m.group(1)) if m else None


ours, theirs = pages(pdf), pages(P / "raw/paper.pdf")
undefined = len(re.findall(r"undefined", (BUILD / f"{stem}.log").read_text(errors="ignore")))
print(json.dumps({"main": main_name, "bibliography": "shipped .bbl" if use_shipped else "bibtex" if have_bib else "inline/none",
                  "exit_codes": codes, "pages_built": ours, "pages_arxiv": theirs, "undefined_warnings": undefined}))
if ours != theirs:
    print("WARNING: page count differs from the arXiv PDF; numbering may still be fine, "
          "but check that the build used the same packages/fonts")
