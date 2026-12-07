#!/usr/bin/env python3
"""Unified regression & unit test suite for paper-extract.

Checks:
  1. Synthetic vector chart tests (harness/tests/chart_panels/check.py)
  2. Universal fetch.resolve_input() unit tests (arXiv IDs/URLs, PDF URLs, local PDFs)
  3. crop_read.compare_panel() 3rd-reader majority tiebreaker unit tests
  4. meaning.check_figure_extrema() unit tests (eyeball error caught, calibrated value passes)
  5. Local non-arXiv PDF end-to-end CLI smoke test (run, worklist, read)
  6. Core validator mutation suite (control PASS; sentence, table-row, and number deletions FAIL)
  7. Full 17-paper validate.py sweep (unless --fast is passed)

usage: .venv/bin/python harness/tests/run_all.py [--fast]
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import pymupdf

TESTS_DIR = pathlib.Path(__file__).resolve().parent
HARNESS = TESTS_DIR.parent
REPO = HARNESS.parent
PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable
CLI = str(HARNESS / "cli.py")

sys.path.insert(0, str(HARNESS))
import crop_read  # noqa: E402
import fetch  # noqa: E402
import meaning  # noqa: E402


def section(title):
    print(f"\n=== {title} ===")


def test_chart_panels():
    section("1. Synthetic chart_panels")
    cp = subprocess.run([PY, str(TESTS_DIR / "chart_panels/check.py")], capture_output=True, text=True)
    print(cp.stdout.strip())
    assert cp.returncode == 0 and "PASS" in cp.stdout, cp.stdout + cp.stderr


def test_fetch_resolve():
    section("2. Universal fetch.resolve_input()")
    with tempfile.TemporaryDirectory() as td:
        loc = pathlib.Path(td) / "My Technical Report 2026.pdf"
        loc.write_bytes(b"%PDF-1.4\n%%EOF\n")
        cases = [
            ("2611.34624", "arxiv", "2611.34624"),
            ("arXiv:2611.34624v2", "arxiv", "2611.34624v2"),
            ("https://arxiv.org/abs/1602.03837", "arxiv", "1602.03837"),
            ("https://arxiv.org/pdf/2001.08361v1.pdf", "arxiv", "2001.08361v1"),
            ("https://openreview.net/pdf?id=AbCdEf123", "url", "AbCdEf123"),
            ("https://example.org/papers/scaling_2026.pdf", "url", "scaling_2026"),
            (str(loc), "local", "My-Technical-Report-2026"),
        ]
        for spec, exp_kind, exp_slug in cases:
            got = fetch.resolve_input(spec)
            assert got["kind"] == exp_kind and got["slug"] == exp_slug, f"{spec}: got {got}"
            print(f"  ok  {spec} -> {got['kind']}:{got['slug']}")


def test_crop_read_tiebreaker():
    section("3. crop_read 3rd-reader tiebreaker")
    panel = {"y_axis": {"ticks": [[0, 100], [10, 0]], "units_per_pixel": 0.01}, "x_axis": {"ticks": [[0, 0], [10, 100]]}, "series": []}
    run1 = {"series": [{"name": "A", "style": "solid", "points": [[1, 5.00]]}]}
    run2 = {"series": [{"name": "A", "style": "solid", "points": [[1, 5.40]]}]}
    run3_agree = {"series": [{"name": "A", "style": "solid", "points": [[1, 5.01]]}]}
    run3_diff = {"series": [{"name": "A", "style": "solid", "points": [[1, 5.90]]}]}

    s2, _, _ = crop_read.compare_panel([run1, run2], panel)
    assert s2[0]["points"][0]["status"] == "check", s2
    print("  ok  2 disagreeing runs -> check")

    s3, _, _ = crop_read.compare_panel([run1, run2, run3_agree], panel)
    pt = s3[0]["points"][0]
    assert pt["status"] == "runs agree" and pt.get("tiebreak") is True and abs(pt["y"] - 5.005) < 0.01, pt
    print(f"  ok  3 runs with 2/3 majority -> {pt['status']} (y={pt['y']}, tiebreak={pt['tiebreak']})")

    s3b, _, _ = crop_read.compare_panel([run1, run2, run3_diff], panel)
    assert s3b[0]["points"][0]["status"] == "check", s3b
    print("  ok  3 disagreeing runs -> stays check")


def test_meaning_figure_extrema():
    section("4. meaning.check_figure_extrema()")
    ch_path = REPO / "papers/2611.34867/work/charts/testfluxes_p2_t30-14-5-1.json"
    ch = json.loads(ch_path.read_text())
    ext = meaning._chart_extrema(ch)
    assert not meaning._extrema_match(0.05, ext), "eyeball 0.05 should NOT match calibrated peak 0.0263"
    assert meaning._extrema_match(0.026, ext), "calibrated 0.026 should match peak 0.0263"
    assert meaning._extrema_match(-8.15e11, ext), "calibrated -8.15e11 should match symlog peak"
    print("  ok  catches eyeball 0.05, accepts calibrated 0.026 and -8.15e11")


def _make_sample_local_pdf(pdf_path):
    """Build a crisp 2-page non-arXiv technical note PDF with prose, numbers, and a vector bar chart."""
    doc = pymupdf.open()
    p1 = doc.new_page(width=612, height=792)
    p1.insert_text((72, 72), "Synthetic Benchmark Note on Verified Extraction", fontsize=16)
    p1.insert_text((72, 98), "Alex Rivera and Morgan Chen", fontsize=11)
    body1 = (
        "1. Introduction\n\n"
        "Automated paper extraction systems convert portable document format files into structured "
        "representations that software agents can query reliably without viewing page images. "
        "Across our three benchmark conditions, baseline accuracy reached 68.4 percent while the "
        "calibrated pipeline achieved 99.2 percent over 120 test items with zero dropped tokens. "
        "Each run records exact word coverage, distinct numeric tokens, and vector chart coordinates "
        "so downstream readers can verify every claim against the source pages.\n\n"
        "2. Method\n\n"
        "The ingestion stage accepts arXiv identifiers, direct web links, and local files without "
        "requiring LaTeX source tarballs. Layout analysis orders text blocks while preserving every "
        "printed word verbatim from the PDF text layer. Figure 1 summarizes the measured accuracy "
        "across three configurations using an embedded vector graphic on page two."
    )
    p1.insert_textbox(pymupdf.Rect(72, 130, 540, 720), body1, fontsize=10.5)

    p2 = doc.new_page(width=612, height=792)
    p2.insert_text((72, 72), "3. Results and Discussion", fontsize=13)
    body2 = (
        "We compare plain text extraction, neural layout conversion, and verified vector extraction "
        "on identical hardware. The verified pipeline preserves all 148 printed words on page one "
        "and reports an average runtime of 4.7 seconds per document. Future work will extend this "
        "framework to multi-column chemistry supplements and scanned historical monographs."
    )
    p2.insert_textbox(pymupdf.Rect(72, 100, 540, 260), body2, fontsize=10.5)
    # Draw a simple vector figure box with caption
    p2.draw_rect(pymupdf.Rect(100, 290, 480, 460), color=(0, 0, 0), width=1)
    p2.draw_rect(pymupdf.Rect(140, 350, 200, 460), color=(0.2, 0.4, 0.8), fill=(0.2, 0.4, 0.8))
    p2.draw_rect(pymupdf.Rect(260, 320, 320, 460), color=(0.2, 0.7, 0.4), fill=(0.2, 0.7, 0.4))
    p2.draw_rect(pymupdf.Rect(380, 300, 440, 460), color=(0.8, 0.3, 0.2), fill=(0.8, 0.3, 0.2))
    p2.insert_text((100, 482), "Figure 1: Accuracy comparison across baseline (68.4%), neural (81.5%), and verified (99.2%) methods.", fontsize=9.5)
    doc.set_metadata({"title": "Synthetic Benchmark Note on Verified Extraction", "author": "Alex Rivera, Morgan Chen"})
    doc.save(str(pdf_path))
    doc.close()


def test_local_pdf_e2e():
    section("5. Local non-arXiv PDF end-to-end CLI smoke test")
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        pdf = td / "synthetic_note.pdf"
        _make_sample_local_pdf(pdf)
        out_dir = td / "bundle"
        env = dict(os.environ, PAPER_EXTRACT_DOCLING="off")

        cp = subprocess.run(
            [PY, CLI, "run", str(pdf), "--dir", str(out_dir), "--json"],
            capture_output=True, text=True, env=env,
        )
        assert cp.returncode == 0, f"run failed:\n{cp.stdout}\n{cp.stderr}"
        res = json.loads(cp.stdout)
        assert res["verdict"] == "PASS" and res["accounted"] == 100.0 and res["route"] == "pdf", res
        print(f"  ok  run local PDF -> PASS (accounted={res['accounted']}%, exact={res['exact']}%, words={res['pdf_words']})")

        wl_cp = subprocess.run([PY, CLI, "worklist", str(out_dir), "--json"], capture_output=True, text=True)
        assert wl_cp.returncode == 0, wl_cp.stderr
        wl = json.loads(wl_cp.stdout)
        assert any(it["target"] == "agent/overview.md" for it in wl["items"]), wl
        print(f"  ok  worklist -> {wl['missing_count']} missing agent file(s)")

        st_cp = subprocess.run([PY, CLI, "read", str(out_dir), "--status", "--json"], capture_output=True, text=True)
        assert st_cp.returncode == 0, st_cp.stderr
        st_data = json.loads(st_cp.stdout)
        assert st_data["verdict"] == "PASS", st_data

        sr_cp = subprocess.run([PY, CLI, "read", str(out_dir), "--search", "99\\.2"], capture_output=True, text=True)
        assert sr_cp.returncode == 0 and "99.2" in sr_cp.stdout, sr_cp.stdout
        print("  ok  read --status and --search verified")
        # Exercise decompose loop end-to-end with a custom deterministic worker command
        worker_script = td / "fake_agent.py"
        worker_script.write_text(
            "import json, pathlib, sys\n"
            "P = pathlib.Path(sys.argv[1])\n"
            "(P / 'agent/figures').mkdir(parents=True, exist_ok=True)\n"
            "(P / 'agent/header.md').write_text('# Synthetic Benchmark Note on Verified Extraction\\n\\n**Authors:** Alex Rivera and Morgan Chen\\n')\n"
            "(P / 'agent/overview.md').write_text('Overview of the synthetic benchmark note.\\n')\n"
            "(P / 'agent/figures/fig1.md').write_text("
            "'Bar chart read off the image showing baseline (68.4%), neural (81.5%), and verified (99.2%) methods.\\n')\n"
        )
        dec_cp = subprocess.run(
            [
                PY, CLI, "decompose", str(pdf), "--dir", str(out_dir), "--max-rounds", "2",
                "--agent-cmd", f"{PY} {worker_script} {{paper_dir}}", "--json",
            ],
            capture_output=True, text=True, env=env,
        )
        assert dec_cp.returncode == 0, f"decompose failed:\n{dec_cp.stdout}\n{dec_cp.stderr}"
        dec = json.loads(dec_cp.stdout)
        assert dec["verdict"] == "PASS" and dec["missing_agent_files"] == [] and dec["decompose_rounds"] == 1, dec
        print("  ok  decompose loop -> PASS with 0 missing agent files in 1 round")

        # Exercise fail-fast when agent worker fails without writing anything
        out_dir2 = td / "bundle_fail"
        bad_cp = subprocess.run(
            [
                PY, CLI, "decompose", str(pdf), "--dir", str(out_dir2), "--max-rounds", "3",
                "--agent-cmd", f"{PY} -c 'import sys; sys.exit(2)'", "--json",
            ],
            capture_output=True, text=True, env=env,
        )
        assert bad_cp.returncode != 0, "expected non-zero exit on failing worker"
        bad_res = json.loads(bad_cp.stdout)
        assert bad_res["decompose_rounds"] == 1 and bad_res.get("worker_error"), bad_res
        print("  ok  decompose fail-fast on broken worker (stopped after 1 round)")


def test_mutations():
    section("6. Core validator mutation suite")
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)

        def clone_paper(pid, name):
            src = REPO / "papers" / pid
            dst = td / name
            for sub in ("raw", "work", "out", "agent"):
                if (src / sub).exists():
                    if sub == "raw":
                        dst.mkdir(parents=True, exist_ok=True)
                        (dst / "raw").symlink_to(src / "raw")
                    else:
                        shutil.copytree(src / sub, dst / sub)
            return dst

        def validate_ok(p):
            cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(p)], capture_output=True, text=True)
            return cp.returncode == 0 and "**Verdict: PASS**" in cp.stdout

        # Control (TeX route: 2611.34624)
        c1 = clone_paper("2611.34624", "ctrl_tex")
        assert validate_ok(c1), "unmodified TeX control failed"
        print("  ok  TeX unmodified control -> PASS")

        # Mutation 1: delete a body sentence
        m1 = clone_paper("2611.34624", "mut_sent")
        txt = (m1 / "out/paper.md").read_text()
        import hashlib
        # Identify the exact control passage without embedding the source text.
        target, = (l for l in txt.splitlines() if hashlib.sha256(l.encode()).hexdigest()
                   == "74c33e2fe7813d5f0bca010a2045d80a36761e655c7c6f92e5a8aaef839169be")
        idx = txt.index(target)
        end = txt.index(".", idx) + 1
        (m1 / "out/paper.md").write_text(txt[:idx] + txt[end:])
        assert not validate_ok(m1), "sentence deletion was not caught"
        print("  ok  sentence deletion -> FAIL (caught)")

        # Mutation 2: delete a Markdown table row while leaving CSV intact
        m2 = clone_paper("2611.34624", "mut_tablerow")
        txt2 = (m2 / "out/paper.md").read_text()
        lines2 = txt2.splitlines(keepends=True)
        drop_i = next(i for i, l in enumerate(lines2) if hashlib.sha256(l.strip().encode()).hexdigest()
                      == "8fb1522c07e7e1f388d4aae0431230d72e27e934a9cdc9bc17f99c1920c18444")
        del lines2[drop_i]
        (m2 / "out/paper.md").write_text("".join(lines2))
        assert not validate_ok(m2), "Markdown table row deletion was not caught"
        print("  ok  Markdown table row deletion (CSV untouched) -> FAIL (caught)")

        # Mutation 3: PDF-route control + number deletion (1602.03837)
        c2 = clone_paper("1602.03837", "ctrl_pdf")
        assert validate_ok(c2), "unmodified PDF control failed"
        print("  ok  PDF-route unmodified control -> PASS")

        m3 = clone_paper("1602.03837", "mut_num")
        txt3 = (m3 / "out/paper.md").read_text()
        assert "150914" in txt3
        (m3 / "out/paper.md").write_text(txt3.replace("150914", "XXXXXX"))
        assert not validate_ok(m3), "numeric deletion on PDF route was not caught"
        print("  ok  PDF-route numeric token deletion -> FAIL (caught)")


def test_all_17_papers():
    section("7. Full 17-paper validate.py regression sweep")
    papers = sorted(p for p in (REPO / "papers").iterdir() if (p / "out/paper.md").exists())
    bad = []
    for p in papers:
        cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(p)], capture_output=True, text=True)
        ok = cp.returncode == 0 and "**Verdict: PASS**" in cp.stdout
        print(f"  {'PASS' if ok else 'FAIL'}  {p.name}")
        if not ok:
            bad.append(p.name)
    assert not bad, f"Failed papers: {bad}"
    print(f"  ok  {len(papers)}/{len(papers)} PASS")


def test_round28_fixes():
    print("\n=== 4b. Indirect landing pages, braced bibcite accents, and CLI report parser ===")
    sys.path.insert(0, str(HARNESS))
    import fetch
    import cli as cli_mod
    from texmath import find_group, cell_to_text

    # 1. Indirect arXiv URLs (HuggingFace Papers, alphaXiv, arXiv DOI)
    for spec, want_id in [
        ("https://huggingface.co/papers/2612.04545", "2612.04545"),
        ("https://alphaxiv.org/abs/2612.04545", "2612.04545"),
        ("https://doi.org/10.48550/arXiv.2612.04545", "2612.04545"),
        ("doi:10.48550/arXiv.2612.04545", "2612.04545"),
    ]:
        r = fetch.resolve_input(spec)
        assert r["kind"] == "arxiv" and r["id"] == want_id, (spec, r)
    # 2. HTML landing page with <a href="https://arxiv.org/abs/..."> and OpenReview forum rewrite
    pdf_u, aid, _, _ = fetch._parse_html_meta(
        '<html><body><a href="https://arxiv.org/abs/2612.04545">Read Paper</a></body></html>',
        "https://example.org/blog/post",
    )
    assert aid == "2612.04545", (pdf_u, aid)
    pdf_u2, aid2, _, _ = fetch._parse_html_meta(
        "<html><body>No meta tags</body></html>",
        "https://openreview.net/forum?id=XyZ123",
    )
    assert pdf_u2 == "https://openreview.net/pdf?id=XyZ123" and aid2 is None, (pdf_u2, aid2)
    print("  ok  indirect landing page & mirror/DOI discovery verified")

    # 3. Braced TeX accents inside natbib \bibcite (Pro{\v {s}}ek et~al.)
    aux_sample = r"\bibcite{prosek2024boats}{{43}{2024{a}}{{Pro{\v {s}}ek et~al.}}{{Pro{\v {s}}ek, Lake}}}"
    m = re.search(r"\\bibcite\{([^}]*)\}\{", aux_sample)
    raw, _ = find_group(aux_sample, m.end() - 1)
    p, fields = 0, []
    while p < len(raw) and len(fields) < 4:
        while p < len(raw) and raw[p] in " \t\n":
            p += 1
        grp, p = find_group(raw, p)
        fields.append(grp)
    short_raw, _ = find_group(fields[2], 0)
    label = cell_to_text(short_raw.replace("~", " "), bold_markdown=False).strip()
    assert label == "Prošek et al.", f"got {label!r}"
    print(f"  ok  braced TeX accent in bibcite -> {label!r}")

    # 4. CLI _parse_report parses FAIL (failures: ...) and **Warnings** bullets
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "out").mkdir()
        (tp / "out/validation_report.md").write_text(
            "# Validation report\n\n"
            "**Verdict: FAIL** (failures: unaccounted text, figure 1 text)\n\n"
            "**Warnings** (do not fail the run):\n\n"
            "- agent files not written yet: ['overview.md']\n\n"
            "## 1. Text accounting\n- PDF words: 100\n- Exact 8-gram coverage: **95.00%**\n- Accounted for: **98.50%**\n"
        )
        rep = cli_mod._parse_report(tp)
        assert rep["verdict"] == "FAIL", rep
        assert rep["failures"] == ["unaccounted text", "figure 1 text"], rep
        assert len(rep["warnings"]) == 1 and "overview.md" in rep["warnings"][0], rep
    print("  ok  cli._parse_report parses failures and warnings accurately")

def test_round28_6_fixes():
    print("\n=== 4c. Stress-test regressions (bot challenge, texmath \\\\$/shortstack, acmart, captionof, algorithm) ===")
    sys.path.insert(0, str(HARNESS))
    import fetch
    from texmath import cell_to_text

    # 1. Bot-challenge detection (OpenReview / Cloudflare)
    assert fetch._is_bot_challenge("<html><title>Verifying your browser</title></html>", "https://openreview.net/challenge?redirect=%2Fforum")
    assert not fetch._is_bot_challenge("<html><title>ICML Paper</title></html>", "https://proceedings.mlr.press/v235/paper.html")
    print("  ok  bot-challenge detection verified")

    # 2. texmath.cell_to_text: \\$ line break before math, escaped \$, and \shortstack / \makecell
    ss = cell_to_text(r"\shortstack{$0.101$\\$[0.080,0.122]$}")
    assert "0.101" in ss and "[0.080,0.122]" in ss and "shortstack" not in ss, f"got {ss!r}"
    mc = cell_to_text(r"\makecell[c]{Row A\\$x=1$}")
    assert "Row A" in mc and "x=1" in mc and "makecell" not in mc, f"got {mc!r}"
    esc = cell_to_text(r"Cost is \$5 for $n=2$")
    assert "$5" in esc and "n=2" in esc, f"got {esc!r}"
    print(f"  ok  texmath \\\\$, \\$, \\shortstack, \\makecell verified ({ss!r})")

    # 3. Synthetic prepare_tex.py check: acmart (.bbl %\n + \bibfield + numeric cites + \begin{acks} + prose \text{}),
    #    \captionof{table} inside figure* and standalone center, and \begin{algorithm}/\begin{algorithmic}[1]
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw/src").mkdir(parents=True)
        (tp / "build").mkdir(parents=True)
        (tp / "work").mkdir(parents=True)
        (tp / "raw/src/fig1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (tp / "raw/src/main.tex").write_text(
            "\\documentclass[sigconf]{acmart}\n"
            "\\title{Test ACM Paper}\n"
            "\\author{Jane Doe}\n"
            "\\affiliation{\\institution{Uni Test}\\city{Melbourne}\\country{Australia}}\n"
            "\\email{jane@uni.test}\n"
            "\\begin{document}\n"
            "\\begin{abstract}Short abstract.\\end{abstract}\n"
            "\\maketitle\n"
            "\\section{Intro}\n"
            "See \\cite{alpha2024}. Where \\text{Dependent\\_Variable} is tested.\n"
            "\\begin{figure*}[t]\n"
            "\\includegraphics{fig1.png}\n"
            "\\caption{Main plot.}\\label{fig:main}\n"
            "\\begin{tabular}{lc}\\toprule A & B \\\\\\midrule 1 & 2 \\\\\\bottomrule\\end{tabular}\n"
            "\\captionof{table}{Stacked ablation.}\\label{tab:stack}\n"
            "\\end{figure*}\n"
            "\\begin{center}\n"
            "\\begin{tabular}{lc}\\toprule X & Y \\\\\\midrule 3 & 4 \\\\\\bottomrule\\end{tabular}\n"
            "\\captionof{table}{Standalone table.}\\label{tab:stand}\n"
            "\\end{center}\n"
            "\\begin{algorithm}[t]\n"
            "\\caption{Demo loop}\\label{alg:demo}\n"
            "\\begin{algorithmic}[1]\n"
            "\\REQUIRE input $x$\n"
            "\\FOR{$t=1$ \\TO $T$}\n"
            "  \\STATE $y \\leftarrow x + t$\n"
            "\\ENDFOR\n"
            "\\RETURN $y$\n"
            "\\end{algorithmic}\n"
            "\\end{algorithm}\n"
            "\\begin{acks}Supported by Grant 42.\\end{acks}\n"
            "\\bibliography{refs}\n"
            "\\end{document}\n"
        )
        (tp / "build/main.aux").write_text(
            "\\bibcite{alpha2024}{{1}{2024}{{Alpha}}{{Alpha}}}\n"
            "\\newlabel{fig:main}{{1}{1}{Main plot}{figure.1}{}}\n"
            "\\newlabel{tab:stack}{{1}{1}{Stacked ablation}{table.1}{}}\n"
            "\\newlabel{tab:stand}{{A2}{2}{Standalone table}{table.2}{}}\n"
            "\\newlabel{alg:demo}{{1}{2}{Demo loop}{algorithm.1}{}}\n"
        )
        (tp / "build/main.bbl").write_text(
            "\\begin{thebibliography}{1}\n"
            "\\bibitem[Alpha(2024)]%\n"
            "        {alpha2024}\n"
            "\\bibfield{author}{\\bibinfo{person}{Ada Alpha}.} \\bibinfo{year}{2024}\\natexlab{}.\n"
            "\\newblock \\showarticletitle{First Paper}.\n"
            "\\newblock \\bibinfo{journal}{\\emph{Proc. Test}} (2024).\n"
            "\\newblock \\showISSN{1234-5678}\n"
            "\\urldef\\tempurl%\n"
            "\\url{https://example.org/p1}\n"
            "\\showURL{%\n\\tempurl}\n"
            "\\end{thebibliography}\n"
        )
        cp = subprocess.run([PY, str(HARNESS / "prepare_tex.py"), str(tp)], capture_output=True, text=True)
        assert cp.returncode == 0, f"prepare_tex failed:\n{cp.stdout}\n{cp.stderr}"
        man = json.loads((tp / "work/manifest.json").read_text())
        body = (tp / "work/body.tex").read_text()
        assert man["citation_style"] == "numeric", man["citation_style"]
        assert len(man["bibliography"]) == 1 and "First Paper" in man["bibliography"][0]["title"] and "1234-5678" not in " ".join(man["bibliography"][0]["printed"]), man["bibliography"]
        assert "Australia" in " ".join(man["title_block"].get("author", [])), man["title_block"]
        assert len(man["figures"]) == 1 and len(man["tables"]) == 2, (len(man["figures"]), len(man["tables"]))
        assert {t["number"] for t in man["tables"]} == {"1", "A2"}, [t["number"] for t in man["tables"]]
        assert "[1]" in body and "Dependent\\_Variable" in body and "\\section*{Acknowledgments}" in body, body
        assert "Algorithm 1:" in body and "Require:" in body and "\\textbf{for}" in body and "\\textbf{return}" in body, body
    print("  ok  acmart (.bbl/numeric/acks/affiliation), prose \\text{}, \\captionof{table}, and \\begin{algorithm} verified")


def test_round28_7_gaps():
    print("\n=== 4d. Gaps 1-3 regressions (PDF vector crop, xelatex/biblatex/fallback, tables/meaning/decompose) ===")
    sys.path.insert(0, str(HARNESS))
    import build_tex, cli as cli_mod, meaning, pymupdf
    from texmath import tex_to_text

    # 1. Engine detection + real xelatex compile (when xelatex is installed)
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw/src").mkdir(parents=True)
        (tp / "raw/src/main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{fontspec}\n"
            "\\begin{document}\nXeLaTeX unicode check: α + β = γ.\n\\end{document}\n"
        )
        assert build_tex.detect_engine((tp / "raw/src/main.tex").read_text()) == "xelatex"
        assert build_tex.detect_engine("%!TEX program = lualatex\n\\documentclass{article}\n\\begin{document}Hi\\end{document}\n") == "lualatex"
        if shutil.which("xelatex") or pathlib.Path("/Library/TeX/texbin/xelatex").exists():
            cp = subprocess.run([PY, str(HARNESS / "build_tex.py"), str(tp)], capture_output=True, text=True)
            assert cp.returncode == 0, f"xelatex build failed:\n{cp.stdout}\n{cp.stderr}"
            info = json.loads(cp.stdout.strip().splitlines()[-1])
            assert info["engine"] == "xelatex" and info["pages_built"] == 1, info
    print("  ok  build_tex xelatex/lualatex detection + compile verified")

    # 2. biblatex .bbl parsing + \parencite/\textcite/\printbibliography
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw/src").mkdir(parents=True); (tp / "build").mkdir(parents=True); (tp / "work").mkdir(parents=True)
        (tp / "raw/src/main.tex").write_text(
            "\\documentclass{article}\n\\usepackage[backend=biber,style=numeric]{biblatex}\n"
            "\\addbibresource{refs.bib}\n\\title{Biblatex Check}\n\\author{Ada}\n\\begin{document}\n\\maketitle\n"
            "See \\textcite{smith2024} and \\parencite{smith2024}.\n\\printbibliography\n\\end{document}\n"
        )
        (tp / "build/main.aux").write_text("\\abx@aux@cite{0}{smith2024}\n")
        (tp / "build/main.bbl").write_text(
            "\\entry{smith2024}{article}{}\n"
            "  \\name{author}{1}{}{{{{hash=a}{family={Smith},given={Alice}}}{}}}\n"
            "  \\field{title}{Verified Extraction}\n"
            "  \\field{journaltitle}{Proc. Bench}\n"
            "  \\field{year}{2024}\n"
            "\\endentry\n"
        )
        cp = subprocess.run([PY, str(HARNESS / "prepare_tex.py"), str(tp)], capture_output=True, text=True)
        assert cp.returncode == 0, f"biblatex prepare_tex failed:\n{cp.stdout}\n{cp.stderr}"
        man = json.loads((tp / "work/manifest.json").read_text())
        body = (tp / "work/body.tex").read_text()
        assert len(man["bibliography"]) == 1 and "Verified Extraction" in man["bibliography"][0]["title"], man["bibliography"]
        assert "[1]" in body and "ZZREFERENCESZZ" in body, body
    print("  ok  biblatex .bbl parsing + parencite/textcite/printbibliography verified")

    # 3. Automatic PDF-route fallback when TeX build fails + unnumbered PDF-route vector figure cropping
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td) / "fallback_paper"
        (tp / "raw/src").mkdir(parents=True)
        (tp / "raw/src/main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{nonexistent_pkg_xyz_test}\n\\begin{document}Hi\\end{document}\n"
        )
        doc = pymupdf.open()
        pg = doc.new_page(width=612, height=792)
        pg.insert_text((72, 72), "Fallback And Vector Crop Test", fontsize=16)
        pg.insert_text((72, 98), "Alex Rivera and Sam Chen", fontsize=11)
        pg.insert_textbox(pymupdf.Rect(72, 130, 540, 250),
            "1. Introduction\n\nThis paper verifies automatic PDF fallback when TeX fails, and also "
            "verifies that an unnumbered vector bar chart is cropped to work/figsrc for calibrated extraction.",
            fontsize=10.5)
        pg.draw_rect(pymupdf.Rect(110, 300, 420, 460), color=(0, 0, 0), width=1)
        for yv, lab in [(460, "0"), (380, "50"), (300, "100")]:
            pg.draw_line((105, yv), (110, yv), color=(0, 0, 0), width=1)
            pg.insert_text((88, yv + 3), lab, fontsize=8)
        for x0, h in [(150, 60), (240, 110), (330, 140)]:
            pg.draw_rect(pymupdf.Rect(x0, 460 - h, x0 + 40, 460), color=(0.2, 0.4, 0.8), fill=(0.2, 0.4, 0.8))
        doc.set_metadata({"title": "Fallback And Vector Crop Test", "author": "Alex Rivera, Sam Chen"})
        doc.save(str(tp / "raw/paper.pdf"))
        doc.close()
        (tp / "raw/metadata.json").write_text(json.dumps({
            "id": "fallback_paper", "title": "Fallback And Vector Crop Test",
            "authors": ["Alex Rivera", "Sam Chen"], "source_type": "local_pdf",
        }))
        env = dict(os.environ, PAPER_EXTRACT_DOCLING="off")
        cp_tex = subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(tp), "--dir", str(tp), "--route", "tex", "--json"],
                                capture_output=True, text=True, env=env)
        assert cp_tex.returncode != 0, "expected --route tex to fail on broken TeX"
        cp_auto = subprocess.run([PY, str(HARNESS / "cli.py"), "run", str(tp), "--dir", str(tp), "--route", "auto", "--json"],
                                 capture_output=True, text=True, env=env)
        assert cp_auto.returncode == 0, f"auto fallback failed:\n{cp_auto.stdout}\n{cp_auto.stderr}"
        res = json.loads(cp_auto.stdout)
        assert res["route"] == "pdf" and res["fallback_from_tex"] is True and res["verdict"] == "PASS" and res["accounted"] == 100.0, res
        assert (tp / "work/figsrc/unnumbered1.pdf").exists(), "expected unnumbered vector figure crop in work/figsrc"
        assert (tp / "work/charts/unnumbered1.json").exists(), "expected chart_points JSON for unnumbered vector figure"
    print("  ok  auto PDF fallback (--route auto vs tex) + unnumbered PDF vector crop verified")

    # 4. latex_tables \addlinespace[0.25em] + meaning.atoms Unicode superscripts & adjacent big ops + cli decompose prompt
    import latex_tables
    tex_tbl = (
        "\\toprule\nA & B \\\\\n\\midrule\n1 & 2 \\\\\n"
        "\\addlinespace[0.25em]\n\\multicolumn{2}{@{}l@{}}{\\small Note.} \\\\\n\\bottomrule\n"
    )
    rows, _ = latex_tables.parse_tabular(tex_tbl)
    texts = [c["text"] for r in rows for c in r if c.get("text")]
    assert any("Note." in t and "multicolumn" not in t and "0.25em" not in t for t in texts), texts
    w_sum = meaning.atoms(tex_to_text(r"\sum_{n=1}^{N}\sum_{h=1}^{H}(\ell_{n,h}-m)^2"))
    h_sum = meaning.atoms("Σ_{n=1}^N Σ_{h=1}^H (ℓ_{n,h} − m)²")
    assert not {k: n - h_sum[k] for k, n in w_sum.items() if h_sum[k] < n}, f"double-sum/superscript mismatch: {w_sum - h_sum}"
    w_inv = meaning.atoms(tex_to_text(r"N^{-1}\sum_{i=1}^{N}(y_i-\hat\mu_i)^2"))
    h_inv = meaning.atoms("N⁻¹ Σ_{i=1}^N (y_i − μ̂_i)²")
    assert not {k: n - h_inv[k] for k, n in w_inv.items() if h_inv[k] < n}, f"unicode N^-1 mismatch: {w_inv - h_inv}"
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "out").mkdir()
        (tp / "out/validation_report.md").write_text(
            "# Validation report\n\n**Verdict: FAIL**\n- p3: foo — missing: {'bar': 1}\n- Eq. (2): FAIL; missing {'=': 1}\n"
        )
        diags = cli_mod._report_diagnostics(tp)
        assert len(diags) == 2 and any("missing:" in d for d in diags) and any("FAIL" in d for d in diags), diags
        pf = cli_mod._write_decompose_prompt(tp, {"verdict": "FAIL", "accounted": 99.9, "failures": ["unaccounted text"], "warnings": [], "items": []}, 2)
        ptxt = pf.read_text()
        assert str(HARNESS / "README.md") in ptxt and "missing: {'bar': 1}" in ptxt, ptxt
    print("  ok  latex_tables \\addlinespace[...], meaning.atoms (Unicode scripts & double-sum), and cli diagnostics verified")


def test_round28_8_remaining_gaps():
    print("\n=== 4e. regressions (scanned-PDF OCR, auto-readers/header.md, DOI/OpenAlex mirrors, shaded bands) ===")
    sys.path.insert(0, str(HARNESS))
    import chart_points, cli as cli_mod, fetch, pymupdf

    # 1. Scanned / image-only PDF OCR pre-pass E2E (when tesseract is installed)
    if shutil.which("tesseract") or pathlib.Path("/opt/homebrew/bin/tesseract").exists():
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            src = pymupdf.open()
            p1 = src.new_page(width=612, height=792)
            p1.insert_text((72, 84), "Scanned Historical Benchmark Paper", fontsize=16)
            p1.insert_text((72, 112), "Jordan Lee and Casey Kim", fontsize=11)
            p1.insert_textbox(pymupdf.Rect(72, 145, 540, 340),
                "1. Introduction\n\nThis scanned report has no embedded text layer. "
                "Accuracy improves from 71.4% to 94.2% after OCR pre-processing.", fontsize=11)
            scan = pymupdf.open()
            pix = p1.get_pixmap(dpi=250)
            sp = scan.new_page(width=p1.rect.width, height=p1.rect.height)
            sp.insert_image(sp.rect, pixmap=pix)
            src.close()
            scan_pdf = td / "scan_only.pdf"
            scan.save(str(scan_pdf))
            scan.close()
            env = dict(os.environ, PAPER_EXTRACT_DOCLING="off")
            cp = subprocess.run([PY, CLI, "run", str(scan_pdf), "--out", str(td / "papers"), "--json"],
                                capture_output=True, text=True, env=env)
            assert cp.returncode == 0, f"scanned PDF run failed:\n{cp.stdout}\n{cp.stderr}"
            res = json.loads(cp.stdout)
            P = pathlib.Path(res["paper_dir"])
            assert res["verdict"] == "PASS" and res["accounted"] == 100.0, res
            assert (P / "raw/paper_scan.pdf").exists() and (P / "work/ocr_prepass.json").exists()
            assert any("OCR pre-pass" in w for w in res["warnings"]), res["warnings"]
            assert "94.2%" in (P / "out/paper.md").read_text()
        print("  ok  scanned image-only PDF OCR pre-pass E2E verified")

    # 2. Auto reader env + header.md in worklist & missing_agent_files
    env_r = cli_mod._auto_reader_env({})
    if shutil.which("claude") or (pathlib.Path.home() / ".local/bin/claude").exists():
        assert "claude_reader.py" in env_r.get("PAPER_EXTRACT_READER", ""), env_r
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "work").mkdir()
        (tp / "work/manifest.json").write_text(json.dumps({"route": "tex", "figures": [], "equations": []}))
        miss = cli_mod._find_missing_agent_files(tp)
        wl = cli_mod.build_worklist(tp)
        assert "agent/header.md" in miss and any(it["target"] == "agent/header.md" for it in wl["items"]), (miss, wl)
    print("  ok  _auto_reader_env and header.md worklist alignment verified")

    # 3. DOI input + OpenAlex mirror extraction (offline deterministic)
    assert fetch.resolve_input("doi:10.1145/3613904.3642000")["url"] == "https://doi.org/10.1145/3613904.3642000"
    assert fetch._extract_doi_from_url("https://dl.acm.org/doi/pdf/10.1145/3613904.3642000") == "10.1145/3613904.3642000"
    arx, pdf_u, title, authors = fetch._extract_openalex_mirrors({
        "display_name": "Demo Paper",
        "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
        "locations": [{"landing_page_url": "https://arxiv.org/abs/2611.34624", "pdf_url": "https://arxiv.org/pdf/2611.34624"}],
    })
    assert arx == "2611.34624" and pdf_u == "https://arxiv.org/pdf/2611.34624" and title == "Demo Paper" and authors == ["Ada Lovelace"]
    print("  ok  DOI resolution and OpenAlex mirror parser verified")

    # 4. Shaded uncertainty band / CI ribbon extraction in chart_points.py
    with tempfile.TemporaryDirectory() as td:
        pdf_path = pathlib.Path(td) / "band.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=400, height=300)
        pg.draw_rect(pymupdf.Rect(60, 40, 360, 240), color=(0, 0, 0), width=1)
        for xv in [0, 2, 4, 6]:
            px = 60 + xv * 50
            pg.draw_line((px, 240), (px, 244), color=(0, 0, 0), width=0.8)
            pg.insert_text((px - 3, 255), str(xv), fontsize=8)
        for yv in [0, 25, 50, 75, 100]:
            py = 240 - yv * 2
            pg.draw_line((56, py), (60, py), color=(0, 0, 0), width=0.8)
            s = str(yv)
            pg.insert_text((53 - pymupdf.get_text_length(s, fontsize=8), py + 3), s, fontsize=8)
        xs, lo, hi = [1, 2, 3, 4, 5], [20, 30, 40, 45, 50], [40, 55, 70, 75, 85]
        poly = [(60 + x * 50, 240 - y * 2) for x, y in zip(xs, hi)] + \
               [(60 + x * 50, 240 - y * 2) for x, y in zip(reversed(xs), reversed(lo))]
        sh = pg.new_shape(); sh.draw_polyline(poly)
        sh.finish(fill=(0.2, 0.4, 0.8), fill_opacity=0.25, color=None, closePath=True); sh.commit()
        doc.save(str(pdf_path)); doc.close()
        res = chart_points.analyse(pdf_path)
        pts = res["panels"][0]["bands"][0]["points"]
        assert len(pts) == 5 and abs(pts[2]["lo"] - 40.0) < 0.05 and abs(pts[2]["hi"] - 70.0) < 0.05, pts
    print("  ok  chart_points shaded uncertainty-band extraction verified")


def main():
    fast = "--fast" in sys.argv[1:]
    test_chart_panels()
    test_fetch_resolve()
    test_crop_read_tiebreaker()
    test_meaning_figure_extrema()
    test_round28_fixes()
    test_round28_6_fixes()
    test_round28_7_gaps()
    test_round28_8_remaining_gaps()
    test_local_pdf_e2e()
    test_mutations()
    if not fast:
        test_all_17_papers()
    print("\nALL TESTS PASSED")


if __name__ == "__main__":
    main()
