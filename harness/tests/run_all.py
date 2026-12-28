#!/usr/bin/env python3
"""Unified regression & unit test suite for paper-extract.

Checks:
  1. Synthetic vector chart tests (harness/tests/chart_panels/check.py)
  2. Universal fetch.resolve_input() unit tests (arXiv IDs/URLs, PDF URLs, local PDFs)
  3. crop_read.compare_panel() 3rd-reader majority tiebreaker unit tests
  4. meaning.check_figure_extrema() unit tests (eyeball error caught, calibrated value passes)
  5. Local non-arXiv PDF end-to-end CLI smoke test (run, worklist, read)
  6. Core validator mutation suite (control PASS; sentence, table-row, and number deletions FAIL)
  7. Sweep over every corpus paper (unless --fast is passed): validate.py on the saved bundle, then a rebuild from
     raw/ and agent/ with the current code, which must give the saved paper.md
  Also: prose converter sandbox (synthetic TeX paper, fixtures/include_canary.txt); test_extract_table.py;
        test_source_checks.py (paper folders, table rows, scans, agent-written numbers)

usage: .venv/bin/python harness/tests/run_all.py [--fast]
Parts that need a corpus paper's raw/ and work/ are skipped, and listed at the end, when those are not restored (needs.py).
"""
import difflib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pymupdf

TESTS_DIR = pathlib.Path(__file__).resolve().parent
HARNESS = TESTS_DIR.parent
REPO = HARNESS.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(TESTS_DIR))
from needs import FAILED, PAPERS, SKIPPED, attempt, can_run, has_sources, restored, summary  # noqa: E402
PY = str(REPO / ".venv/bin/python") if (REPO / ".venv/bin/python").exists() else sys.executable
CLI = str(HARNESS / "cli.py")

sys.path.insert(0, str(HARNESS))
import crop_read  # noqa: E402
from build_tex import BUILD_VERSION  # noqa: E402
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
    if not has_sources("2611.34867", "calibrated peaks of a real chart"):
        return
    ch_path = PAPERS / "2611.34867/work/charts/testfluxes_p2_t30-14-5-1.json"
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
    if not all([has_sources("2611.34624", "mutation tests, TeX route"), has_sources("1602.03837", "mutation tests, PDF route")]):
        return
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)

        def clone_paper(pid, name):
            src = PAPERS / pid
            dst = td / name
            assert not src.is_symlink()
            for sub in ("raw", "work", "out", "agent"):
                root = src / sub
                assert not root.is_symlink()
                if sub == "raw" or root.exists():
                    assert not any(f.is_symlink() for f in root.rglob("*"))
                    shutil.copytree(root, dst / sub)
            return dst

        def validate(p, *, deleted=None, inserted_at=None):
            import ast
            path = p / "out/validation_report.md"
            path.unlink(missing_ok=True)
            cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(p)], capture_output=True, text=True)
            # The guard also writes a FAIL report when validation stops (exit 3).
            assert cp.returncode in (0, 1), f"validation stopped (exit {cp.returncode})"
            assert "Traceback" not in cp.stderr and "Traceback (most recent call last)" not in cp.stdout
            text, out = path.read_text(), cp.stdout.splitlines()
            assert len(out) >= 5 and out[-1].startswith("failures: ")
            failures = ast.literal_eval(out[-1].removeprefix("failures: "))
            assert isinstance(failures, list) and cp.returncode == int(bool(failures))
            header = (f"**Verdict: FAIL** (failures: {', '.join(failures)})" if failures else
                      "**Verdict: PASS** (every check below that can fail the run passed)")
            assert [s for s in out if s.startswith("**Verdict:")] == [header]
            stats = re.findall(r"^- (?:PDF words|Exact 8-gram|Accounted for|Unaccounted).*", text, re.M)
            tail = len(out) - len(stats) - 1
            assert len(stats) >= 3 and out[tail:-1] == stats
            summary = "\n".join(out[out.index(header):tail])
            assert text.startswith("# Validation report\n\n" + summary + "\n") and text.count("\n**Verdict:") == 1
            assert not re.search(r"stopped|incomplete|did not finish|not checked|nothing compared", header, re.I)
            parts = re.split(r"^## (\d+[a-z]?)\. .+\n", text, flags=re.M)
            ids = parts[1::2]
            # Text through saved notes, then the meaning and chart checks.
            assert ids[:7] == ["1", "2", "3", "3b", "4", "4b", "4c"] and len(ids) >= 9
            assert len(set(ids)) == len(ids) and text.endswith("\n") and all(s.strip() for s in parts[2::2])
            sections = dict(zip(ids, parts[2::2]))
            if deleted:
                missing = re.findall(r"^- p\d+: .* — missing: (\{[^{}]*\}) \(", sections["1"], re.M)
                lost = {w for row in missing for w in ast.literal_eval(row)}
                assert lost.intersection(re.findall(r"[a-z0-9]+", deleted.lower())), "no missing word from the deletion"
            if inserted_at:
                assert re.search(rf"^  - L{inserted_at}: .* — extra: ", sections["1"], re.M), "wrong insertion line"
            return set(failures), sections

        # Control (TeX route: 2611.34624)
        c1 = clone_paper("2611.34624", "ctrl_tex")
        assert not validate(c1)[0], "unmodified TeX control failed"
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
        assert "unaccounted text" in validate(m1, deleted=txt[idx:end])[0], "sentence deletion was not caught"
        print("  ok  sentence deletion -> FAIL (caught)")

        # Mutation 2: delete a Markdown table row while leaving CSV intact
        m2 = clone_paper("2611.34624", "mut_tablerow")
        txt2 = (m2 / "out/paper.md").read_text()
        lines2 = txt2.splitlines(keepends=True)
        drop_i = next(i for i, l in enumerate(lines2) if hashlib.sha256(l.strip().encode()).hexdigest()
                      == "8fb1522c07e7e1f388d4aae0431230d72e27e934a9cdc9bc17f99c1920c18444")
        deleted = lines2.pop(drop_i)
        (m2 / "out/paper.md").write_text("".join(lines2))
        assert "unaccounted text" in validate(m2, deleted=deleted)[0], "Markdown table row deletion was not caught"
        print("  ok  Markdown table row deletion (CSV untouched) -> FAIL (caught)")

        # Mutation 3: PDF-route control + number deletion (1602.03837)
        c2 = clone_paper("1602.03837", "ctrl_pdf")
        assert not validate(c2)[0], "unmodified PDF control failed"
        print("  ok  PDF-route unmodified control -> PASS")

        m3 = clone_paper("1602.03837", "mut_num")
        txt3 = (m3 / "out/paper.md").read_text()
        number, replacement = "150914", "XXXXXX"
        assert number in txt3
        (m3 / "out/paper.md").write_text(txt3.replace(number, replacement))
        failed, details = validate(m3)
        # The PDF check can name the missing token or the word that replaced it.
        lost = re.search(rf"^- p\d+: .* — missing: .*'{number}': ", details["1"], re.M)
        added = re.search(rf"^  - L\d+: .* — extra: .*'{replacement.lower()}': ", details["1"], re.M)
        assert ("missing numbers" in failed and f"  - `{number}` — context: " in details["2"]
                or "unaccounted text" in failed and lost
                or "inserted/ungrounded text" in failed and added), "numeric deletion on PDF route was not caught"
        print("  ok  PDF-route numeric token deletion -> FAIL (caught)")

        # Mutation 4: inserted negation in body prose (Section 1b symmetric precision check)
        m4 = clone_paper("2611.34624", "mut_neg")
        txt4 = (m4 / "out/paper.md").read_text()
        anchor4 = target
        # Insert before word four in the exact control line.
        at4 = re.match(r"(?:\S+ ){3}", anchor4).end()
        assert anchor4 in txt4
        (m4 / "out/paper.md").write_text(txt4.replace(anchor4, anchor4[:at4] + "never " + anchor4[at4:], 1))
        # Both paragraph insertions start two newlines below this same anchor.
        line = txt4.count("\n", 0, txt4.index(anchor4)) + 1
        assert "inserted/ungrounded text" in validate(m4, inserted_at=line)[0], "inserted negation in body prose was not caught"
        print("  ok  inserted negation in body prose -> FAIL (caught)")

        # Mutation 5: fabricated body prose paragraph
        m5 = clone_paper("2611.34624", "mut_fab")
        txt5 = (m5 / "out/paper.md").read_text()
        fab = "\n\nOur fabricated experiment demonstrates completely unrelated synthetic findings across twenty imaginary benchmarks with zero grounding in the source document.\n\n"
        (m5 / "out/paper.md").write_text(txt5.replace(anchor4, fab + anchor4, 1))
        assert "inserted/ungrounded text" in validate(m5, inserted_at=line + 2)[0], "fabricated body paragraph was not caught"
        print("  ok  fabricated body paragraph -> FAIL (caught)")

        # Mutation 6: sign flip on a negative number (signed number check)
        m6 = clone_paper("1602.03837", "mut_sign")
        # Section 2 pools paper.md and the CSVs. A copy of the negative in either keeps the sign present.
        md6 = m6 / "out/paper.md"
        negative = "−0.07"
        signed = re.compile(r"[-−]" + re.escape(negative[1:]) + r"(?!\d|\.\d|[Ee][+−-]?\d)")
        changes = {}
        for path in [md6, *(m6 / "out/tables").glob("*.csv")]:
            text = path.read_bytes().decode("utf-8")
            if path == md6:
                assert any(m[0] == negative for m in signed.finditer(text))
            edited, count = signed.subn("+" + negative[1:], text)
            if count:
                changes[path] = edited.encode("utf-8")
        assert md6 in changes and len(changes) > 1, "expected the negative in paper.md and a table CSV"
        for path, data in changes.items():
            path.write_bytes(data)
            assert path.read_bytes() == data
        failed, details = validate(m6)
        missing = f"  - signed `-{negative[1:]}` missing minus sign in output"
        assert "missing signed numbers" in failed and missing in details["2"].splitlines(), "sign flip on negative number was not caught"
        print("  ok  sign flip on negative number -> FAIL (caught)")

        # Mutation 7: sidecar drift (agent/data/*.json diverges from out/figures/*.json)
        sidecar_paper = "1706.03762"
        if has_sources(sidecar_paper, "sidecar consistency"):
            m7 = clone_paper(sidecar_paper, "mut_sidecar")
            sc = m7 / "agent/data/fig3.json"
            assert not validate(m7)[0], "unmodified sidecar control failed"
            sc.write_text(sc.read_text() + "\n")
            sc_data = json.loads(sc.read_text())
            if isinstance(sc_data, dict):
                sc_data["_tampered"] = True
            elif isinstance(sc_data, list):
                sc_data.append({"_tampered": True})
            sc.write_text(json.dumps(sc_data))
            failed, details = validate(m7)
            sidecar = f"  - out/figures/{sc.name} missing or out of sync with agent/data/{sc.name}"
            assert "sidecar consistency" in failed and sidecar in details["2"].splitlines(), "sidecar mismatch was not caught"
            print("  ok  sidecar agent/data vs out/figures mismatch -> FAIL (caught)")

        # Mutation 8: 1-word directional polarity flip in body prose (tests _POLARITY_WORDS)
        m8 = clone_paper("2611.34624", "mut_polarity")
        txt8 = (m8 / "out/paper.md").read_text()
        assert anchor4 in txt8
        (m8 / "out/paper.md").write_text(txt8.replace(anchor4, anchor4[:at4] + "significantly " + anchor4[at4:], 1))
        # Also test direct directional polarity swap ("significantly" -> "higher" inside sentence)
        (m8 / "out/paper.md").write_text(txt8.replace(anchor4, anchor4[:at4] + "lower " + anchor4[at4:], 1))
        assert "inserted/ungrounded text" in validate(m8, inserted_at=line)[0], "1-word polarity insertion in body prose was not caught"
        print("  ok  1-word directional polarity insertion -> FAIL (caught)")

        # Mutation 9: domain-vocabulary hallucinated paragraph (all words in PDF vocab, zero PDF bigrams)
        m9 = clone_paper("2611.34624", "mut_domvocab")
        txt9 = (m9 / "out/paper.md").read_text()
        dom_fab = (
            "\n\nMemory tokens retrieval query model table figure benchmark score accuracy context window "
            "evaluation dataset summary prompt length system result agent method training experiment.\n\n"
        )
        (m9 / "out/paper.md").write_text(txt9.replace(anchor4, dom_fab + anchor4, 1))
        assert "inserted/ungrounded text" in validate(m9, inserted_at=line + 2)[0], "domain-vocabulary fabricated paragraph was not caught"
        print("  ok  domain-vocabulary fabricated paragraph (bigram check) -> FAIL (caught)")

        # Mutation 10: duplicate number dropped / cell mutated in Markdown table part (CSV multiplicity parity)
        m10 = clone_paper("2611.34624", "mut_tblmult")
        tpart = m10 / "out/parts/table01.md"
        tcsv = m10 / "out/tables/table01.csv"
        assert tpart.is_file() and tcsv.is_file()
        pt = tpart.read_text()
        mnum = re.search(r"\b\d+\.\d+\b", pt)
        assert mnum, "no decimal in table01.md"
        tpart.write_text(pt[:mnum.start()] + "0.000" + pt[mnum.end():])
        failed, details = validate(m10)
        prefix = f"  - {tcsv.name} vs parts/{tpart.name}: missing counts="
        lost = re.search(rf"^{re.escape(prefix)}.*'{re.escape(mnum[0])}': [1-9]", details["2"], re.M)
        assert "table number multiplicity" in failed and lost, "table CSV/Markdown numeric multiplicity mismatch was not caught"
        print("  ok  table CSV/Markdown numeric multiplicity mismatch -> FAIL (caught)")

        # Mutation 11: live cell()/col() claims.json evaluation + missing claims.json failure when tables exist
        m11 = clone_paper("2611.34624", "mut_claims")
        (m11 / "agent/claims.json").unlink()
        assert "missing claims.json" in validate(m11)[0], "missing agent/claims.json on paper with tables was not caught"
        print("  ok  missing agent/claims.json (paper has tables) -> FAIL (caught)")
        # Live cell() expression passing on real CSV cell, then failing when CSV cell is tampered
        t1_rows = [r for r in (m11 / "out/tables/table01.csv").read_text().splitlines() if r.strip()]
        import csv as _csv
        parsed_t1 = list(_csv.reader(t1_rows))
        num_cell = None
        for ri, row in enumerate(parsed_t1[1:], 1):
            for ci, cell_v in enumerate(row, 1):
                mc = re.search(r"-?\d+(?:\.\d+)?", cell_v.replace("−", "-"))
                if mc:
                    num_cell = (ri, ci, float(mc.group(0)))
                    break
            if num_cell:
                break
        assert num_cell is not None
        (m11 / "agent/claims.json").write_text(json.dumps([{
            "claim": "live CSV cell check",
            "stated": num_cell[2],
            "expr": f"cell('table01', {num_cell[0]}, {num_cell[1]})",
            "tol": 0.001,
            "where": "Table 1",
        }]))
        assert not validate(m11)[0], "live cell() claim check should PASS on matching CSV cell"
        mismatch = {
            "claim": "live CSV cell check wrong",
            "stated": num_cell[2] + 5.0,
            "expr": f"cell('table01', {num_cell[0]}, {num_cell[1]})",
            "tol": 0.001,
            "where": "Table 1",
        }
        (m11 / "agent/claims.json").write_text(json.dumps([mismatch]))
        failed, details = validate(m11)
        diff = (f"- DIFF {mismatch['claim']} — stated {mismatch['stated']}, "
                f"recomputed {num_cell[2]:.4f} ({mismatch['where']})")
        assert "claims" in failed and diff in details["4"].splitlines(), "live cell() claim mismatch was not caught"
        print("  ok  live cell() claims.json check (match -> PASS, mismatch -> FAIL) verified")

        # Mutation 12: fabricated number in agent/overview.md surfaces explicit warning
        m12 = clone_paper("1512.03385", "mut_ovnum")
        ov = m12 / "agent/overview.md"
        ov.write_text(ov.read_text() + "\n\nFabricated overview claim: error dropped by -98.765 in test.\n")
        _, details = validate(m12)
        rpt12 = details["4b"]
        assert re.search(r"- `agent/overview\.md`:.*\b98\.765", rpt12) and "not traced to the paper" in rpt12, rpt12[:600]
        print("  ok  untraced number in agent/overview.md -> listed in the validation report")


def test_all_papers():
    papers = sorted(p for p in PAPERS.iterdir() if p.is_dir() and (p / "out/paper.md").exists()) if PAPERS.is_dir() else []
    assert papers, f"No corpus papers found in {PAPERS} (supply local inputs or set PAPER_EXTRACT_CORPUS)"
    section(f"7. Full {len(papers)}-paper validate.py regression sweep")
    bad, ran = [], 0
    for p in papers:
        if not has_sources(p.name, "validate.py sweep"):
            continue
        ran += 1
        cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(p)], capture_output=True, text=True)
        want = "SCAN" if json.loads((p / "work/manifest.json").read_text()).get("ocr") else "PASS"
        ok = cp.returncode == 0 and f"**Verdict: {want}**" in cp.stdout
        print(f"  {want if ok else 'FAIL'}  {p.name}")
        if not ok:
            bad.append(p.name)
    assert not bad, f"Failed papers: {bad}"
    print(f"  ok  {ran}/{len(papers)} papers have the verdict they should have")


def test_saved_text_is_current():
    """Validating a saved bundle says nothing about the converter: a crash in it, hidden by the fallback to the PDF route, or a
    change in the text it writes shows only in a rebuild."""
    section("7b. Rebuild every corpus paper from raw/ and agent/ with the current code")

    def rebuild(p):
        tex = (p / "raw/src").is_dir()
        if not (p / "raw/paper.pdf").exists() or not (p / ("build" if tex else "work/docling")).exists():
            SKIPPED.append(("rebuild", p.name))
            return p.name, "SKIPPED (build/ or work/docling/ not in this checkout)"
        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td).resolve() / p.name
            if subprocess.run(["cp", "-c", "-R", str(p), str(d)], capture_output=True).returncode:     # APFS clone
                shutil.rmtree(d, ignore_errors=True)
                shutil.copytree(p, d)
            # build_tex.py keeps a build/ of this version and makes an older one again
            for stage in ("build_tex.py", "prepare_tex.py", "latex_tables.py", "assemble.py", "chart_values.py") if tex else ("assemble_pdf.py", "chart_values.py"):
                cp = subprocess.run([PY, str(HARNESS / stage), str(d)], capture_output=True, text=True, cwd=HARNESS)
                if cp.returncode:
                    return p.name, f"FAIL {stage}: {(cp.stderr.strip().splitlines() or ['no message'])[-1][:200]}"
            old, new = (p / "out/paper.md").read_text().splitlines(), (d / "out/paper.md").read_text().splitlines()
            changed = [l[:160] for l in difflib.unified_diff(old, new, lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
            return p.name, f"FAIL paper.md differs in {len(changed)} lines, first: {changed[0]}" if changed else "same text"

    papers = sorted(p for p in PAPERS.iterdir() if p.is_dir() and (p / "out/paper.md").exists() and restored(p.name))
    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(rebuild, papers))
    for name, result in results:
        print(f"  {name}: {result}")
    bad = [name for name, result in results if result.startswith("FAIL")]
    assert not bad, f"rebuild and publish these again, or fix the converter: {bad}"
    print(f"  ok  {sum(r == 'same text' for _, r in results)}/{len(papers)} papers rebuild to the saved text")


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
        (tp / "build/paper_extract.json").write_text(json.dumps({"version": BUILD_VERSION}))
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
        if can_run(shutil.which("xelatex") or pathlib.Path("/Library/TeX/texbin/xelatex").exists(), "compile a XeLaTeX paper", "xelatex is not installed"):
            cp = subprocess.run([PY, str(HARNESS / "build_tex.py"), str(tp)], capture_output=True, text=True)
            assert cp.returncode == 0, f"xelatex build failed:\n{cp.stdout}\n{cp.stderr}"
            info = json.loads(cp.stdout.strip().splitlines()[-1])
            assert info["engine"] == "xelatex" and info["pages_built"] == 1, info
    print("  ok  build_tex xelatex/lualatex detection verified")

    # 2. biblatex .bbl parsing + \parencite/\textcite/\printbibliography
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw/src").mkdir(parents=True); (tp / "build").mkdir(parents=True); (tp / "work").mkdir(parents=True)
        (tp / "raw/src/main.tex").write_text(
            "\\documentclass{article}\n\\usepackage[backend=biber,style=numeric]{biblatex}\n"
            "\\addbibresource{refs.bib}\n\\title{Biblatex Check}\n\\author{Ada}\n\\begin{document}\n\\maketitle\n"
            "See \\textcite{smith2024} and \\parencite{smith2024}.\n\\printbibliography\n\\end{document}\n"
        )
        (tp / "build/paper_extract.json").write_text(json.dumps({"version": BUILD_VERSION}))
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
    if can_run(shutil.which("tesseract") or pathlib.Path("/opt/homebrew/bin/tesseract").exists(), "OCR of a scanned PDF", "tesseract is not installed"):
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
            assert res["verdict"] == "SCAN" and res["accounted"] == 100.0, res
            assert (P / "work/ocr.pdf").exists() and (P / "work/ocr_prepass.json").exists()
            assert not (P / "raw/paper_scan.pdf").exists()
            assert any("OCR pre-pass" in w for w in res["warnings"]), res["warnings"]
            assert "94.2%" in (P / "out/paper.md").read_text()
        print("  ok  scanned image-only PDF OCR pre-pass E2E verified")

    # 2. Auto reader env + header.md in worklist & missing_agent_files
    env_r = cli_mod._auto_reader_env({})
    if can_run(shutil.which("claude") or (pathlib.Path.home() / ".local/bin/claude").exists(), "choice of the claude chart reader", "claude is not installed"):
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


def test_track_a_hardening():
    section("4f. Track A hardening (security, AST eval, extraction/chart/math, 4 core modules)")
    sys.path.insert(0, str(HARNESS))
    import io, tarfile
    import numpy as np
    import pymupdf
    import ast, math, operator
    import build_tex as bt_mod
    import fetch as fetch_mod
    import cli as cli_mod
    import chart_points as cp_mod
    import raster_chart as rc_mod
    import texmath as tm_mod
    import latex_tables as lt_mod
    import eqlayout as eq_mod
    import glyphs as gl_mod
    import pdftext as pt_mod

    # 1. Pure-AST claims evaluator (blocks code execution, attribute access, exponent bombs; runs safe math)
    vsrc = (HARNESS / "validate.py").read_text()
    vtree = ast.parse(vsrc)
    ns = {"ast": ast, "math": math, "operator": operator, "abs": abs, "min": min, "max": max, "sum": sum, "len": len, "round": round}
    for node in vtree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and (t.id == "SAFE" or t.id.startswith("_AST_")) for t in node.targets):
            exec(compile(ast.Module([node], []), "<validate>", "exec"), ns)
        elif isinstance(node, ast.FunctionDef) and node.name == "_eval_claim_expr":
            exec(compile(ast.Module([node], []), "<validate>", "exec"), ns)
    _eval_claim_expr = ns["_eval_claim_expr"]
    assert _eval_claim_expr("round(sum([x * 2 for x in [1, 2, 3]]) / 3, 2)") == 4.0
    assert _eval_claim_expr("abs(log(exp(2)) - 2.0) < 1e-9") is True
    for bad_expr in ("__import__('os').system('echo pwn')", "(1).__class__.__mro__", "2 ** 5000", "open('/etc/passwd')"):
        try:
            _eval_claim_expr(bad_expr)
            raise AssertionError(f"unsafe expr was not rejected: {bad_expr}")
        except ValueError:
            pass
    # Also verify live validate.py rejects a malicious agent/claims.json without executing it
    if has_sources("2611.34624", "live validate.py rejects a malicious claims.json"):
        with tempfile.TemporaryDirectory() as td:
            tp = pathlib.Path(td) / "p"
            src = PAPERS / "2611.34624"
            for sub in ("work", "out", "agent"):
                if (src / sub).exists():
                    shutil.copytree(src / sub, tp / sub)
            (tp / "raw").symlink_to(src / "raw")
            sentinel = tp / "pwned.txt"
            (tp / "agent/claims.json").write_text(json.dumps([{"claim": "x", "stated": 1.0, "where": "test", "expr": f"__import__('pathlib').Path({str(sentinel)!r}).write_text('pwn')"}]))
            cp = subprocess.run([PY, str(HARNESS / "validate.py"), str(tp)], capture_output=True, text=True)
            assert not sentinel.exists(), "RCE executed during validate.py!"
            assert cp.returncode != 0 and "Verdict: FAIL" in cp.stdout, cp.stdout
    print("  ok  pure-AST claims evaluator blocks RCE/attributes/exponent-bombs (unit + live validate.py)")

    # 2. Sandboxed TeX env + SSRF URL validation + archive traversal blocking + CLI confinement
    env = bt_mod._tex_env()
    assert env["openin_any"] == "p" and env["openout_any"] == "p" and env["shell_escape"] == "f", env
    for bad_url in ("file:///etc/passwd", "http://127.0.0.1/x.pdf", "http://169.254.169.254/latest", "http://localhost/a.pdf", "http://box.local/a.pdf"):
        try:
            fetch_mod._validate_public_url(bad_url)
            raise AssertionError(f"unsafe URL not blocked: {bad_url}")
        except ValueError:
            pass
    fetch_mod._validate_public_url("https://arxiv.org/abs/1706.03762")

    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        # Tarball path traversal rejected atomically
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            ti = tarfile.TarInfo("../escape.txt")
            data = b"evil"
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        try:
            fetch_mod._extract_source_archive(buf.getvalue(), tp / "src")
            raise AssertionError("tar path traversal was not rejected")
        except (ValueError, tarfile.TarError):
            pass
        assert not (tp / "escape.txt").exists() and not (tp / "src").exists()

        # CLI --part path confinement (via real cli.py read entry point)
        (tp / "out/parts").mkdir(parents=True)
        (tp / "out/paper.md").write_text("# Demo\n")
        (tp / "secret.md").write_text("TOPSECRET")
        cp_read = subprocess.run([PY, str(HARNESS / "cli.py"), "read", str(tp), "--part", "../../secret"], capture_output=True, text=True)
        assert cp_read.returncode != 0 and "TOPSECRET" not in cp_read.stdout, (cp_read.returncode, cp_read.stdout, cp_read.stderr)
    print("  ok  TeX sandbox env, SSRF checks, archive confinement, and CLI path confinement verified")

    # 3. chart_points: decimal log10 fit, asymmetric symlog continuity, white rounded legend box ignored
    f_log = cp_mod.fit_axis([(0.01, 100), (0.1, 150), (1.0, 200), (10.0, 250), (100.0, 300)], [], "y")
    assert f_log["scale"] == "log10" and abs(cp_mod._map_x(f_log, 150) - 0.1) < 1e-4, f_log
    # a curve (y 104) passes closer to the label at 101 than its tick (96): the other ticks say which line is the tick
    decades = [(1e-4, 301), (1e-3, 251), (1e-2, 201), (1e-1, 151), (1.0, 104)]
    ticks = [297, 247, 197, 147, 97]
    for labels in (decades, [(k, c) for k, (_, c) in enumerate(decades)]):
        fit = cp_mod.fit_axis(labels, ticks + [105], "y")
        assert [t["pos"] for t in fit["ticks"]] == ticks and fit["max_residual"] < 1e-6, fit
    assert [t["pos"] for t in cp_mod.fit_axis(decades, ticks[:-1] + [105], "y")["ticks"]] == ticks[:-1] + [105]
    # 76 to 84 also lie nearly on a log axis; an exact straight fit must not be traded for a curve near the log one
    narrow, lines = [(76.0, 101), (78.0, 81), (80.0, 61), (82.0, 41), (84.0, 21)], [100, 80, 60, 40, 20]
    near_log = [q + d for q in lines for d in (-1.2, -0.8, 0.8, 1.2)]
    assert [t["pos"] for t in cp_mod.fit_axis(narrow, lines + near_log, "y")["ticks"]] == [100.8, 80.8, 60.8, 40.8, 20.8]
    assert [t["pos"] for t in cp_mod.fit_axis([(v, c - 1) for v, c in narrow], lines + near_log, "y")["ticks"]] == lines
    f_sym = {
        "scale": "symlog", "linthresh": 1.0, "neg_thresh": 10.0, "pos_thresh": 1.0,
        "zero_pos": 100.0, "neg_thresh_pos": 50.0, "pos_thresh_pos": 150.0,
        "neg_slope": -0.02, "neg_intercept": 2.0, "pos_slope": 0.02, "pos_intercept": -3.0,
    }
    assert abs(cp_mod._map_x(f_sym, 50.0) - (-10.0)) < 1e-4 and abs(cp_mod._map_x(f_sym, 50.01) - (-9.998)) < 1e-2
    with tempfile.TemporaryDirectory() as td:
        pdf_path = pathlib.Path(td) / "white_legend.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=400, height=300)
        pg.draw_rect(pymupdf.Rect(60, 40, 360, 240), color=(0, 0, 0), width=1)
        for xv in [0, 2, 4, 6]:
            px = 60 + xv * 50
            pg.draw_line((px, 240), (px, 244), color=(0, 0, 0), width=0.8)
            pg.insert_text((px - 3, 255), str(xv), fontsize=8)
        for yv in [0, 50, 100]:
            py = 240 - yv * 2
            pg.draw_line((56, py), (60, py), color=(0, 0, 0), width=0.8)
            s = str(yv)
            pg.insert_text((53 - pymupdf.get_text_length(s, fontsize=8), py + 3), s, fontsize=8)
        # Draw a real data line + a semi-transparent white polygon simulating a Matplotlib rounded legend box
        pg.draw_polyline([(110, 200), (210, 140), (310, 80)], color=(0.1, 0.3, 0.8), width=1.2)
        leg = [(220, 60), (330, 60), (335, 65), (335, 110), (330, 115), (220, 115), (215, 110), (215, 65)]
        sh = pg.new_shape(); sh.draw_polyline(leg)
        sh.finish(fill=(1.0, 1.0, 1.0), fill_opacity=0.8, color=(0.8, 0.8, 0.8), closePath=True); sh.commit()
        doc.save(str(pdf_path)); doc.close()
        res = cp_mod.analyse(pdf_path)
        assert len(res["panels"]) == 1 and not res["panels"][0].get("bands"), f"white legend box misclassified as band: {res['panels']}"
    # Tick labels printed as powers: the text layer stores 10^6 as "106", and 10^{−2} as "10" and "2" when the minus is
    # drawn. Read as plain numbers they made a straight axis from 103 to 106.
    def power_chart(path, xlabels, ylabels, corner=False):
        """Curve through (0.25, 0.25), (0.75, 0.5) of the plot area; labels are (mantissa, exponent, fraction)."""
        doc = pymupdf.open()
        pg = doc.new_page(width=400, height=300)
        X, Y = (lambda f: 60 + 300 * f), (lambda f: 240 - 200 * f)
        pg.draw_rect(pymupdf.Rect(60, 40, 360, 240), color=(0, 0, 0), width=1)
        w10 = pymupdf.get_text_length("10", fontsize=10)

        def label(x, y, mant, e):
            if mant:
                pg.insert_text((x - 17, y), str(mant), fontsize=10)
                pg.insert_text((x - 8.5, y), "×", fontsize=10)
            pg.insert_text((x, y), "10", fontsize=10)
            if e < 0:
                pg.draw_line((x + w10 + 0.5, y - 5.5), (x + w10 + 4, y - 5.5), color=(0, 0, 0), width=0.5)
            pg.insert_text((x + w10 + (4.3 if e < 0 else 0), y - 4), str(abs(e)), fontsize=7)
        for mant, e, f in xlabels:
            pg.draw_line((X(f), 240), (X(f), 244), color=(0, 0, 0), width=0.8)
            label(X(f) - (w10 + 4 + (4 if e < 0 else 0)) / 2 + (8.5 if mant else 0), 256, mant, e)
        for mant, e, f in ylabels:
            pg.draw_line((56, Y(f)), (60, Y(f)), color=(0, 0, 0), width=0.8)
            label(38, Y(f) + 3.5, mant, e)
        pg.draw_polyline([(X(0.25), Y(0.25)), (X(0.75), Y(0.5))], color=(0.1, 0.3, 0.8), width=1.2)
        doc.save(str(path)); doc.close()
        res = cp_mod.analyse(path)
        assert len(res["panels"]) == 1 and len(res["panels"][0]["lines"]) == 1, res["panels"]
        return res["panels"][0], res["panels"][0]["lines"][0]["points"]
    with tempfile.TemporaryDirectory() as td:
        near = lambda pts, want: all(abs(math.log10(a / b)) < 0.02 for p, q in zip(pts, want) for a, b in zip(p, q))
        pan, pts = power_chart(pathlib.Path(td) / "pow.pdf", [(None, -2, 0), (None, 0, 0.5), (None, 2, 1)],
                               [(None, 3, 0), (None, 5, 0.5), (None, 7, 1)])
        assert pan["x_axis"]["scale"] == pan["y_axis"]["scale"] == "log10" and near(pts, [(0.1, 1e4), (10, 1e5)]), (pan["x_axis"], pan["y_axis"], pts)
        # two labels cannot show their own spacing: the axis is still logarithmic
        pan, pts = power_chart(pathlib.Path(td) / "pow2.pdf", [(None, 1, 0), (None, 2, 1)], [(None, 0, 0), (None, 4, 1)])
        assert near(pts, [(10 ** 1.25, 10), (10 ** 1.75, 100)]), pts
        # a reversed axis with multiples: 10^1, 4 × 10^0, 2 × 10^0, 10^0
        pan, pts = power_chart(pathlib.Path(td) / "rev.pdf", [(None, 1, 0), (4, 0, 1 - math.log10(4)), (2, 0, 1 - math.log10(2)), (None, 0, 1)],
                               [(None, 0, 0), (None, 2, 0.5), (None, 4, 1)])
        assert [round(t["value"], 6) for t in pan["x_axis"]["ticks"]] == [10, 4, 2, 1] and near(pts, [(10 ** 0.75, 10), (10 ** 0.25, 100)]), (pan["x_axis"], pts)
    # Plain labels under a factor of ten apart (a loss axis printed 2 to 7) are logarithmic when their spacing is; the
    # straight line used to be fitted to the top two. The same labels evenly spaced stay linear.
    lg = lambda v: 100 * (math.log10(7) - math.log10(v)) / math.log10(3.5)
    for pos, scale, at50 in ((lg, "log10", 14 ** 0.5), (lambda v: 20 * (7 - v), None, 4.5)):
        fit, _ = cp_mod.plot_areas.scale([(float(v), pos(v), False) for v in range(2, 8)], [pos(v) for v in range(2, 8)], "y")
        assert len(fit["ticks"]) == 6 and fit.get("scale") == scale and abs(cp_mod.plot_areas.value(fit, 50) - at50) < 0.01, fit
    # One axis printed 6, 4, 5, 3, 2 (Figure 7 of 2001.08361) was read as two axes, 6 to 4 and 3 to 2, that gave the same
    # curve a loss below zero. Labels that contradict each other give no scale and so no values: which of them is misprinted is not for us to decide.
    for printed, want in ((["6", "4", "5", "3", "2"], None), (["2", "1", "2", "1"], None), (["6", "5", "4", "3", "2"], 4.0)):
        with tempfile.TemporaryDirectory() as td:
            doc = pymupdf.open(); pg = doc.new_page(width=400, height=300)
            pg.draw_line((60, 30), (60, 250)); pg.draw_line((60, 250), (360, 250))
            for k, t in enumerate(printed):
                y = 40 + 200 * k / (len(printed) - 1)
                pg.draw_line((56, y), (60, y)); pg.insert_text((48, y + 3.5), t, fontsize=10)
            for k in range(4):
                pg.draw_line((60 + 100 * k, 250), (60 + 100 * k, 254)); pg.insert_text((57 + 100 * k, 266), str(k), fontsize=10)
            pg.draw_polyline([(80, 140), (200, 140), (300, 140.5)], color=(0.1, 0.3, 0.8), width=1.2)
            doc.save(f"{td}/order.pdf"); doc.close()
            pan, = cp_mod.analyse(f"{td}/order.pdf")["panels"]
            got = pan["lines"][0]["points"][0][1] if pan["lines"] else None
            assert (got is None and pan["y_axis"] is None) if want is None else abs(got - want) < 0.03, (printed, pan["y_axis"], got)
    print("  ok  chart_points decimal log10, power-of-ten labels, asymmetric symlog, and white-legend filter verified")

    # 4. raster_chart: markers outlier resilience + split_at_crossings convergence sign + negative bars
    m = np.zeros((40, 120), bool)
    for cx in (20, 50, 80):
        m[15:24, cx - 4:cx + 5] = True
    m[2:35, 110:115] = True
    pts, _ = rc_mod.markers(m)
    assert len(pts) == 3, pts
    a_conv = [(20, 27.0), (30, 25.0), (40, 23.0)]
    b_flat = [(20, 19.0), (30, 19.0), (40, 19.0), (50, 19.0), (60, 19.0), (70, 19.0)]
    _, meet_r, _ = rc_mod.split_at_crossings([a_conv, b_flat], step=10, near=3.0, gap=20, w=100)
    assert 40 in meet_r, meet_r
    a_div = [(20, 23.0), (30, 23.5), (40, 24.0)]
    _, meet_d, _ = rc_mod.split_at_crossings([a_div, b_flat], step=10, near=3.0, gap=20, w=100)
    assert 40 not in meet_d, meet_d
    a_left = [(40, 23.0), (50, 25.0), (60, 27.0)]
    _, meet_l, _ = rc_mod.split_at_crossings([a_left, b_flat], step=10, near=3.0, gap=20, w=100)
    assert 40 in meet_l, meet_l
    # Synthetic raster chart with one positive bar (+20) and one negative bar (-15) on y in [-30, 30]
    img = np.full((120, 160, 3), 255, dtype=np.uint8)
    # Plot box: t=10, b=110, l=20, r=140; y=0 is at row 60 (fy(y) = 30 - 0.6*(y - 10) = -0.6*y + 36)
    img[27:60, 40:56] = (30, 90, 210)   # positive bar standing on y=0 (top row 27 -> +19.8)
    img[60:85, 80:96] = (30, 90, 210)   # negative bar hanging from y=0 (bottom row 85 -> -15.0)
    panel = {
        "box": [20, 10, 140, 110],
        "x": None,
        "y": {"a": -0.6, "b": 36.0, "labels": [{"y0": 8, "y1": 14}, {"y0": 57, "y1": 63}, {"y0": 107, "y1": 113}]},
        "below": [],
    }
    ser = rc_mod.measure(img, [], panel, (30, 90, 210), tol=24)
    tops = sorted(b["top"] for b in ser["bars"])
    assert len(tops) == 2 and tops[0] < -10 and tops[1] > 15, ser["bars"]
    print("  ok  raster_chart markers, crossing convergence sign, and negative bars verified")

    # 5. texmath, latex_tables, eqlayout, glyphs, pdftext
    assert tm_mod.tex_to_text(r"\sqrt[3]{x+1}") == "∛(x+1)"
    assert tm_mod.tex_to_text(r"\sqrt[n]{x}") == "^n√(x)"
    assert tm_mod.cell_to_text(r"$f''(x)$") == "f''(x)"
    assert tm_mod.cell_to_text(r"$$a+b$$") == "a+b"
    assert tm_mod.cell_to_text(r"A\hspace*{1em}B") == "A B"          # a gap as wide as a letter parts two words on the page
    assert tm_mod.cell_to_text(r"A\hspace*{-1em}B") == "AB"
    assert tm_mod.cell_to_text(r"\textcolor{red}{hello}") == "hello"

    rows, _ = lt_mod.parse_tabular(r"A & \begin{tabular}{cc} x & y \\ z & w \end{tabular} \\ B & C")
    assert len(rows[0]) == 2 and rows[0][1]["text"] == "x y z w", rows
    rows2, _ = lt_mod.parse_tabular(r"\multirow{3}{*}{M} & 1 \\ X & 2 \\ & 3")
    assert rows2[1][0]["text"] == "X" and rows2[2][0]["text"] == "", rows2

    atoms = [
        {"t": "x", "x0": 10, "x1": 16, "y0": 20, "y1": 30, "size": 10, "base": 28},
        {"t": "→", "x0": 20, "x1": 30, "y0": 22, "y1": 28, "size": 10, "base": 28},
        {"t": "y", "x0": 22, "x1": 28, "y0": 48, "y1": 58, "size": 10, "base": 56},
    ]
    assert len(eq_mod.attach_accents(atoms)) == 3
    assert eq_mod._is_script({"t": "1/2", "x0": 20, "x1": 28, "y0": 14, "y1": 22, "size": 6.5, "base": 18, "comp": True}, 28, 10)

    assert gl_mod._hex("123") == b"\x01\x23"
    cm, _ = gl_mod.parse_cmap(b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n1 beginbfchar\n<41> <041>\nendbfchar")
    assert 0x41 in cm, cm

    empty_doc = pymupdf.open(); empty_doc.new_page()
    assert pt_mod.footnote_marks(empty_doc) == {}
    empty_doc.close()
    print("  ok  texmath, latex_tables, eqlayout, glyphs, and pdftext regressions verified")


def test_round32_general_fixes():
    section("4g. general harness fixes (DeepMind cls, cleveref, longtable, tcolorbox, pgfplots, kerning)")
    sys.path.insert(0, str(HARNESS))
    import pymupdf
    import latex_tables as lt_mod
    import chart_points as cp_mod
    import meaning as mn_mod

    # 1. latex_tables: \arrayrulecolor stripped cleanly
    rows, _ = lt_mod.parse_tabular(r"\arrayrulecolor{gray!40}\hline A & B \\ \arrayrulecolor[HTML]{CCCCCC}\hline 1 & 2")
    assert [[c["text"] for c in r] for r in rows] == [["A", "B"], ["1", "2"]], rows

    # 2. chart_points: drawn_region recognizes "Figure N | ..." caption separator
    with tempfile.TemporaryDirectory() as td:
        pdf_path = pathlib.Path(td) / "pipe_cap.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=400, height=500)
        pg.draw_rect(pymupdf.Rect(50, 80, 350, 272), color=(0, 0, 0), width=1)
        pg.insert_text((50, 290), "Figure 2 | Results across experimental governance arms and baseline runs.", fontsize=9)
        doc.save(str(pdf_path))
        doc.close()
        doc = pymupdf.open(str(pdf_path))
        reg = cp_mod.drawn_region(doc[0], "2")
        doc.close()
        assert reg is not None and reg.y1 <= 290, reg

    # 3. meaning.check_charts: multi-axis/stacked pgfplots cleanly skips single-panel polyline check
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "work/figsrc").mkdir(parents=True)
        (tp / "work/figsrc/fig2.pdf").write_bytes(b"%PDF-1.4\n")
        (tp / "work/charts").mkdir(parents=True)
        (tp / "work/charts/fig2.json").write_text("{}")
        man = {"figures": [{
            "id": "fig2", "number": "2", "drawn_in_tex": True,
            "pgfplots": {
                "n_axes": 3, "stacked": True,
                "series": [{"points": [["A", "10"], ["B", "20"]]}],
            },
        }]}
        rep, fails = mn_mod.check_charts(tp, tp / "out", man, tp / "work/charts")
        assert not fails and any("single-panel polyline check skipped" in line for line in rep), (rep, fails)

    # 4. End-to-end prepare_tex.py on synthetic paper exercising:
    #    .bbl %20 URL, \providecolor/\mbox in figure, pgfplots \closedcycle + multi-axis,
    #    cleveref (@cref + \crefname + subappendix + multi-key), \newtcolorbox numbered titles,
    #    standalone longtable + sidewaystable, natbib sort&compress, title-page footnote after \maketitle
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw/src").mkdir(parents=True)
        (tp / "build").mkdir(parents=True)
        (tp / "work").mkdir(parents=True)
        tex = r"""
\documentclass{article}
\usepackage[sort&compress]{natbib}
\usepackage[capitalize,noabbrev]{cleveref}
\crefname{subappendix}{Appendix}{Appendices}
\Crefname{subappendix}{Appendix}{Appendices}
\newtcolorbox[auto counter, number within=section]{mybox}[2][]{title={Harbor Rule \thetcbcounter: #2}, #1}
\title{Synthetic Governance Paper}
\author{Alice Smith}
\begin{document}
\maketitle
\let\thefootnote\relax\footnotetext{Correspondence to alice@example.com.}

\section{Introduction}\label{sec:harbor}
As shown in \cref{sec:harbor}, \cref{app:details}, and \cref{tab:big,tab:side}, prior work \citep{dm2026a,dm2026b} matters.

\begin{figure}[t]
\providecolor{mycol}{HTML}{112233}
\mbox{\begin{tikzpicture}
\begin{axis}[ybar stacked]
\addplot coordinates {(0,1) (1,2)} \closedcycle;
\end{axis}
\begin{axis}
\addplot coordinates {(0,3) (1,4)};
\end{axis}
\end{tikzpicture}}
\caption{Dual-panel stacked plot.}
\label{fig:dual}
\end{figure}

\begin{longtable}{ll}
\caption{Master summary table.}\label{tab:big}\\
Arm & Score \\
\endfirsthead
Arm & Score \\
\endhead
Base & 99.1 \\
Full & 100.0 \\
\end{longtable}

\begin{sidewaystable}
\caption{Rotated metrics.}\label{tab:side}
\begin{tabular}{ll}
Metric & Val \\
Acc & 0.95 \\
\end{tabular}
\end{sidewaystable}

\appendix
\section{Details}\label{app:details}
\begin{mybox}[label={box:rule0}]{Rule Zero}
Always verify before reporting.
\end{mybox}

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""
        aux = "\n".join([
            r"\newlabel{sec:harbor}{{1}{1}{}{section.1}{}}",
            r"\newlabel{sec:harbor@cref}{{[section][1][]1}{[1][1][]1}}",
            r"\newlabel{app:details}{{A.1}{2}{}{subsection.A.1}{}}",
            r"\newlabel{app:details@cref}{{[subappendix][1][A]A.1}{[1][2][]2}}",
            r"\newlabel{fig:dual}{{1}{1}{}{figure.1}{}}",
            r"\newlabel{tab:big}{{1}{1}{}{table.1}{}}",
            r"\newlabel{tab:big@cref}{{[table][1][]1}{[1][1][]1}}",
            r"\newlabel{tab:side}{{2}{1}{}{table.2}{}}",
            r"\newlabel{tab:side@cref}{{[table][2][]2}{[1][1][]1}}",
            r"\newlabel{box:rule0}{{A.1}{2}{}{}{}}",
            r"\bibcite{dm2026a}{{1}{2026a}{{DeepMind}}{{}}}",
            r"\bibcite{dm2026b}{{2}{2026b}{{DeepMind}}{{}}}",
        ]) + "\n"
        bbl = "\n".join([
            r"\begin{thebibliography}{2}",
            r"\bibitem[DeepMind(2026a)]{dm2026a} DeepMind. Paper One. \url{https://example.com/a%20b.pdf}, 2026.",
            r"\bibitem[DeepMind(2026b)]{dm2026b} DeepMind. Paper Two, 2026.",
            r"\end{thebibliography}",
        ]) + "\n"
        (tp / "raw/src/main.tex").write_text(tex)
        (tp / "build/paper_extract.json").write_text(json.dumps({"version": BUILD_VERSION}))
        (tp / "build/main.aux").write_text(aux)
        (tp / "build/main.bbl").write_text(bbl)
        (tp / "work/build.json").write_text(json.dumps({"main": "main.tex"}))
        cp = subprocess.run([PY, str(HARNESS / "prepare_tex.py"), str(tp)], capture_output=True, text=True)
        assert cp.returncode == 0, (cp.returncode, cp.stdout, cp.stderr)
        man = json.loads((tp / "work/manifest.json").read_text())
        body = (tp / "work/body.tex").read_text()

        # .bbl %20 URL preserved intact
        bib_dump = json.dumps(man["bibliography"])
        assert "https://example.com/a%20b.pdf" in bib_dump, bib_dump
        # title-page footnote after \maketitle extracted
        assert any("Correspondence to alice@example.com." in s for s in man["title_block"]["thanks"]), man["title_block"]
        # cleveref: Section 1, Appendix A.1, Tables 1 and 2
        assert "Section 1" in body and "Appendix A.1" in body and "Tables 1 and 2" in body, body
        # natbib sort&compress: (DeepMind, 2026a,b)
        assert "(DeepMind, 2026a,b)" in body, body
        # \providecolor stripped from float notes / body
        assert r"\providecolor" not in body, body
        # pgfplots \closedcycle + multi-axis + stacked
        fig1 = man["figures"][0]
        assert fig1["pgfplots"]["n_axes"] == 2 and fig1["pgfplots"]["stacked"] is True, fig1
        assert len(fig1["pgfplots"]["series"]) == 2 and fig1["pgfplots"]["series"][0]["points"] == [["0", "1"], ["1", "2"]], fig1
        # standalone longtable + sidewaystable both captured
        assert len(man["tables"]) == 2, man["tables"]
        assert any("99.1" in t["tabular"] for t in man["tables"]) and any("0.95" in t["tabular"] for t in man["tables"]), man["tables"]
        # \newtcolorbox numbered title expanded
        assert "Harbor Rule A.1: Rule Zero" in body, body

    # 5. Omitted plotted-values warning (meaning.py) + provenance banner (views.py)
    import views as vw_mod
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "agent/figures").mkdir(parents=True)
        (tp / "work/charts").mkdir(parents=True)
        (tp / "out").mkdir(parents=True)
        # Positive case: omitted plotted values without sidecar -> warning
        mn_mod.WARNINGS.clear()
        omitted = mn_mod._check_omitted_plot_values(
            tp, {"id": "fig3", "number": "3"}, "fig3", "3",
            "Plotted points, bars and cell colours were not transcribed; values are not read by eye.",
        )
        assert omitted and any("omitted/not digitized" in w for w in mn_mod.WARNINGS), mn_mod.WARNINGS
        # Negative case: vector-measured values ("Values were measured from the vector drawing, not read by eye.") -> no warning
        mn_mod.WARNINGS.clear()
        not_omitted = mn_mod._check_omitted_plot_values(
            tp, {"id": "fig1", "number": "1"}, "fig1", "1",
            "Values were measured from the vector drawing, not read by eye.",
        )
        assert not not_omitted and not mn_mod.WARNINGS, mn_mod.WARNINGS
        # Views.write injects provenance banner into both paper.md and paper.slim.md idempotently
        v = vw_mod.Views(tp / "out", {"title": "Demo Paper", "id": "demo"}, {"figures": [], "tables": [], "equations": []})
        full_md, slim_md = v.write("# Demo Paper\n\n## Abstract\n\nHello world.\n")
        assert vw_mod.Views.PROVENANCE_NOTE in full_md and vw_mod.Views.PROVENANCE_NOTE in slim_md
        full_md2, _ = v.write(full_md)
        assert full_md2.count(vw_mod.Views.PROVENANCE_NOTE) == 1

    print("  ok  general fixes (arrayrulecolor, pipe captions, multi-axis pgfplots, cleveref, longtable, tcolorbox, bbl %20, natbib compress, omitted-plot warning, provenance banner) verified")


def test_round34_crop_fallback_and_cli_guards():
    section("4h. crop_read fallback for uncalibrated figures and cli decompose guards")
    sys.path.insert(0, str(HARNESS))
    import numpy as np
    import pymupdf
    import crop_read as cr_mod
    import cli as cli_mod

    # 1. crop_read fallback on an uncalibrated figure lacking *_raster.json
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "work/figures_hires").mkdir(parents=True)
        (tp / "agent/figures").mkdir(parents=True)
        (tp / "out").mkdir(parents=True)
        # Render a crisp synthetic PNG figure with no *_raster.json
        arr = np.full((300, 400, 3), 255, dtype=np.uint8)
        arr[40:260, 60:360] = 230
        pix = pymupdf.Pixmap(pymupdf.csRGB, 400, 300, arr.tobytes(), 0)
        pix.save(str(tp / "work/figures_hires/fig3.png"))
        man = {"figures": [{"id": "fig3", "number": "3", "caption": "Synthetic multi-panel chart."}]}
        (tp / "work/manifest.json").write_text(json.dumps(man))
        (tp / "agent/figures/fig3.md").write_text(
            "Labels were read off the image. Plotted values were not digitized for this figure.\n"
        )
        # find_omitted_plot_figures detects fig3 before *_reading.json exists
        omitted = cr_mod.find_omitted_plot_figures(tp, man)
        assert omitted == ["fig3"], omitted
        # packets() works without work/charts/fig3_raster.json and writes spec.json + figure.png + prompt
        pkts = cr_mod.packets(tp, "fig3", man)
        assert pkts and (tp / "work/reading/fig3/spec.json").exists(), pkts
        assert (tp / "work/reading/fig3/figure.png").exists()
        k0 = pkts[0][0]
        # Save two agreeing mock reader runs and run compare() without *_raster.json
        ans_obj = {
            "x_axis": {"label": "x", "ticks": [0, 1, 2]},
            "y_axis": {"label": "y", "ticks": [0.0, 0.2, 0.4, 0.5]},
            "series": [{"name": "HIF1A", "colour": "blue", "style": "bars", "points": [["HIF1A", 0.44]]}],
            "notes": "",
        }
        for rnum in (1, 2):
            (tp / "work/reading/fig3" / f"{cr_mod.stem(k0)}.run{rnum}.txt").write_text(json.dumps(ans_obj))
        out = cr_mod.compare(tp, "fig3")
        assert out is not None and out.get("fallback") == "uncalibrated_figure", out
        assert out["counts"].get("runs agree") == 1, out["counts"]
        assert (tp / "work/charts/fig3_reading.json").exists()
        # Once fig3_reading.json exists, find_omitted_plot_figures no longer flags fig3
        assert cr_mod.find_omitted_plot_figures(tp, man) == []

    # 2. Read-only check against real frozen SCATTER (2611.34798) omitted-plot warnings
    scatter = PAPERS / "2611.34798"
    if has_sources("2611.34798", "omitted-plot warnings of a real paper"):
        rep_s = cli_mod._parse_report(scatter)
        omitted_w = [w for w in rep_s["warnings"] if "omitted/not digitized" in w]
        assert len(omitted_w) == 5, rep_s["warnings"]
        assert not any("glyph" in w.lower() for w in rep_s["warnings"]), rep_s["warnings"]
        wl_s = cli_mod.build_worklist(scatter)
        fids = [x["figure_id"] for x in wl_s["omitted_plot_figures"]]
        assert fids == ["fig2", "fig3", "fig6", "figS1", "figS2"], fids

    # 3. _parse_report warning boundary + structured _report_diagnostics coverage
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "out").mkdir()
        (tp / "out/validation_report.md").write_text("\n".join([
            "# Validation report",
            "",
            "**Verdict: FAIL** (failures: body-prose precision, sidecar consistency)",
            "",
            "**Warnings** (do not fail the run):",
            "",
            "- Figure 3: transcription states plotted values were omitted/not digitized (visual coverage gap)",
            "",
            "Route: PDF text layer.",
            "- checked equation proposals read 10 glyphs (not a warning)",
            "",
            "## 1. Text accounting",
            "- PDF words: 100",
            "- Exact 8-gram coverage (strictest view): **98.00%**",
            "- Accounted for: **99.00%**",
            "",
            "Unaccounted runs (1):",
            "- p1: **`missing phrase here`** — missing: phrase",
            "",
            "## 1b. Body-prose precision (output -> PDF)",
            "- FAIL: inserted negation word 'not' in paragraph 2",
            "",
            "## 2. Numbers",
            "- Missing numbers: -42.5",
            "",
            "## 5. Meaning checks",
            "- Figure 1: FAIL sidecar drift between agent/data/fig1.json and out/figures/fig1.json",
        ]) + "\n")
        rep = cli_mod._parse_report(tp)
        assert rep["warnings"] == [
            "Figure 3: transcription states plotted values were omitted/not digitized (visual coverage gap)"
        ], rep["warnings"]
        diags = cli_mod._report_diagnostics(tp)
        joined = "\n".join(diags)
        for needle in ("omitted/not digitized", "missing phrase here", "inserted negation", "-42.5", "sidecar drift"):
            assert needle in joined, (needle, diags)

    # 4. Protected snapshot + live cmd_decompose integrity guard catches rogue worker editing out/
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "raw").mkdir()
        (tp / "work").mkdir()
        (tp / "out").mkdir()
        (tp / "agent").mkdir()
        (tp / "raw/paper.pdf").write_bytes(b"%PDF-1.4\n%stub\n")
        (tp / "out/paper.md").write_text("# Demo\n\nOriginal text.\n")
        (tp / "out/paper.slim.md").write_text("# Demo\n\nOriginal text.\n")
        (tp / "out/index.json").write_text(json.dumps({"files": {"paper.md": {"tokens": 5}}}))
        (tp / "out/validation_report.md").write_text(
            "**Verdict: FAIL** (failures: unaccounted text)\n\n- Accounted for: **90.00%**\n"
        )
        (tp / "work/manifest.json").write_text(json.dumps({"route": "pdf", "figures": [], "equations": []}))
        snap0 = cli_mod._protected_snapshot(tp)
        (tp / "out/paper.md").write_text("# Demo\n\nTampered by worker.\n")
        snap1 = cli_mod._protected_snapshot(tp)
        assert cli_mod._diff_protected_snapshots(snap0, snap1) == ["modified: out/paper.md"]
        # Restore and run cmd_decompose via a rogue worker script that modifies out/paper.md
        (tp / "out/paper.md").write_text("# Demo\n\nOriginal text.\n")
        rogue = tp / "rogue_worker.py"
        rogue.write_text(
            "import pathlib, sys\n"
            "p = pathlib.Path(sys.argv[1])\n"
            "(p / 'agent/overview.md').write_text('# Overview\\n')\n"
            "(p / 'out/paper.md').write_text('# Tampered\\n')\n"
        )
        # Monkeypatch run_pipeline inside cli_mod to avoid re-running full PDF stage on stub PDF
        orig_rp = cli_mod.run_pipeline
        try:
            cli_mod.run_pipeline = lambda *a, **kw: {
                "paper_dir": str(tp), "route": "pdf", "fallback_from_tex": False, "exit_code": 1,
                **cli_mod._parse_report(tp), "tokens": {},
                "bundle": {
                    "paper_slim": str(tp / "out/paper.slim.md"), "paper_full": str(tp / "out/paper.md"),
                    "index": str(tp / "out/index.json"), "validation_report": str(tp / "out/validation_report.md"),
                },
            }
            ns = type("Args", (), {
                "input": str(tp), "out": None, "dir": str(tp), "route": "pdf",
                "skip_agent": False, "no_auto_readers": True, "max_rounds": 2,
                "agent": "auto", "agent_cmd": f"{PY} {rogue} {{paper_dir}}", "model": None,
                "sandbox": "none", "json": True,
            })()
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_mod.cmd_decompose(ns)
            assert rc == 1, rc
            payload = json.loads(buf.getvalue())
            assert payload.get("integrity_violations") == ["modified: out/paper.md"], payload
            assert "modified protected files" in (payload.get("worker_error") or ""), payload
            assert payload.get("decompose_rounds") == 1, payload
        finally:
            cli_mod.run_pipeline = orig_rp

    print("  ok  crop_read fallback (uncalibrated/omitted figures) and cli decompose diagnostics + integrity guard verified")


def test_round34b_scanned_pdf_fixes():
    section("4i. scanned-PDF fixes (embedded-OCR scans, full-page image crop, margin page-number furniture, boiler/hyphen guards)")
    sys.path.insert(0, str(HARNESS))
    import numpy as np
    import pymupdf
    import ocr_pdf as ocr_mod
    import raster_chart as rc_mod
    import cli as cli_mod

    # 1. ocr_pdf.detect_scanned detects full-page scan image with noisy embedded text layer
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        pdf_path = tp / "scan_with_ocr.pdf"
        doc = pymupdf.open()
        pg = doc.new_page(width=470, height=725)
        img_arr = np.full((600, 400, 3), 245, dtype=np.uint8)
        img_arr[200:350, 100:300] = 30  # synthetic figure ink block
        pix = pymupdf.Pixmap(pymupdf.csRGB, 400, 600, img_arr.tobytes(), 0)
        pg.insert_image(pymupdf.Rect(0, 0, 470, 725), pixmap=pix)
        pg.insert_textbox(pymupdf.Rect(50, 80, 420, 220), "A survey of distance and water velocity among high-altitude streams. " * 6, fontsize=10)
        doc.save(str(pdf_path))
        doc.close()

        info = ocr_mod.inspect_pdf(pdf_path)
        assert info["needs_ocr"] is False, info
        assert info["scanned_with_embedded_text"] is True, info
        assert info["image_pages"] == 1 and info["pages"] == 1, info

        # 2. raster_chart.figure_image crops a full-page scan image to the figure bbox rather than returning the full page
        doc = pymupdf.open(str(pdf_path))
        got = rc_mod.figure_image(doc, doc[0], [117.5, 241.7, 352.5, 422.9])
        doc.close()
        assert got is not None and got[0].shape[0] < 350 and got[0].shape[1] < 350, (None if got is None else got[0].shape)

        # 3. ocr_paper(..., force=False) skips scanned PDFs with embedded text cleanly without creating work/ocr.pdf
        pdir = tp / "paper"
        (pdir / "raw").mkdir(parents=True)
        shutil.copy2(pdf_path, pdir / "raw/paper.pdf")
        res_auto = ocr_mod.ocr_paper(pdir, force=False)
        assert res_auto["ran"] is False and res_auto.get("scanned_with_embedded_text") is True and not (pdir / "work/ocr.pdf").exists(), res_auto

    # 4. validate.py boilerplate regex excludes PDF-route machine-extracted figure text notice
    val_src = (HARNESS / "validate.py").read_text()
    assert "Text printed inside the figure, machine-extracted" in val_src

    # 5. Real scanned archival paper (Hubble 1929) gets SCAN with 100% accounted, 0 missing agent files,
    # and unnumbered figure agent transcriptions (agent/figures/unnumbered2.md) spliced into out/paper.md + out/parts/
    hubble = PAPERS / "hubble-1929"
    if (hubble / "out/validation_report.md").exists():
        rep_h = cli_mod._parse_report(hubble)
        assert rep_h["verdict"] == "SCAN" and rep_h["accounted"] == 100.0 and not rep_h["failures"], rep_h
        wl_h = cli_mod.build_worklist(hubble)
        assert wl_h["missing_count"] == 0, wl_h
        assert (hubble / "out/parts/unnumbered2.md").exists(), "unnumbered figure part not written"
        paper_h = (hubble / "out/paper.md").read_text()
        transcription = (hubble / "agent/figures/unnumbered2.md").read_text()
        assert transcription.strip(), "empty figure transcription"
        assert "Transcription of Figure 1" in paper_h
        assert transcription in paper_h, "incomplete figure transcription in out/paper.md"
        assert (hubble / "out/parts/unnumbered2.md").read_text() == transcription, "incomplete figure part"

    print("  ok  scanned-PDF fixes (detect_scanned, figure_image crop, --ocr mode, boilerplate/furniture guards, Hubble 1929) verified")


def test_round36_independent_audit_passes():
    section("4j. focused independent reviewer passes (--audit / --audit-focus) + integrity guards")
    sys.path.insert(0, str(HARNESS))
    import argparse
    import contextlib
    import io
    import shlex
    import cli as cli_mod

    # 1. Focus parsing and validation
    assert cli_mod._parse_audit_focuses(False, None) == []
    assert cli_mod._parse_audit_focuses(True, None) == ["figures", "tables", "claims"]
    assert cli_mod._parse_audit_focuses(False, "figures,claims,figures") == ["figures", "claims"]
    assert cli_mod._parse_audit_focuses(False, "all") == ["figures", "tables", "claims"]
    try:
        cli_mod._parse_audit_focuses(True, "figures,bogus")
        raise AssertionError("invalid --audit-focus should fail")
    except SystemExit as ex:
        assert "invalid --audit-focus" in str(ex), str(ex)

    # 2. End-to-end mocked audit passes: clean pass, edit+revalidate pass, and integrity violation halt
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        for sub in ("raw", "work/charts", "out/tables", "out/figures", "agent/figures", "agent/equations"):
            (tp / sub).mkdir(parents=True, exist_ok=True)
        (tp / "raw/paper.pdf").write_bytes(b"%PDF-1.4\n")
        (tp / "work/manifest.json").write_text(json.dumps({"figures": [{"id": "fig1", "number": 1}], "equations": []}))
        (tp / "work/charts/fig1.json").write_text(json.dumps({"texts": ["Accuracy"], "series": []}))
        (tp / "out/tables/table01.csv").write_text("model,delta\nA,-1.2\n")
        (tp / "out/equations.json").write_text("[]")
        (tp / "out/paper.md").write_text("# Paper\nOriginal verified text.\n")
        (tp / "out/paper.slim.md").write_text("# Paper\nSlim verified text.\n")
        (tp / "out/index.json").write_text(json.dumps({"paper": "Test", "sections": [], "objects": []}))
        (tp / "out/validation_report.md").write_text(
            "**Verdict: PASS**\nAccounted for: **100.00%**\nExact 8-gram coverage: **99.00%**\nPDF words: 120\n"
        )
        (tp / "agent/header.md").write_text("# Test Paper\n")
        (tp / "agent/overview.md").write_text("## Overview\nDelta is -1.2 (Table 1).\n")
        (tp / "agent/figures/fig1.md").write_text("Figure 1 transcription.\n")

        # Prompt generation checks distinct checklists & evidence
        wl0 = cli_mod.build_worklist(tp)
        for foc, marker in (
            ("figures", "Figure & Chart Coverage Audit"),
            ("tables", "Tables, Equations & Sign-Convention Audit"),
            ("claims", "Claims, Header & Provenance Audit"),
        ):
            pf = cli_mod._write_audit_prompt(tp, foc, wl0)
            ptxt = pf.read_text()
            assert marker in ptxt and "INDEPENDENT REVIEWER" in ptxt and "AUDIT_OK" in ptxt, (foc, ptxt[:200])
            # reviewers once deleted honest "value not transcribed" statements, which hid the gap they reported
            assert "plotted value was not transcribed" in ptxt, foc
            # Audit prompt files must be excluded from protected snapshots
            assert f"work/audit_prompt_{foc}.md" not in cli_mod._protected_snapshot(tp)

        pipeline_calls = []

        def fake_run_pipeline(spec, out_root=None, paper_dir=None, route="auto", ocr="auto", quiet=False):
            pipeline_calls.append(str(spec))
            rep = cli_mod._parse_report(tp)
            return {
                "paper_dir": str(tp),
                "route": "pdf",
                "fallback_from_tex": False,
                "exit_code": 0,
                **rep,
                "tokens": {},
                "bundle": {
                    "paper_slim": str(tp / "out/paper.slim.md"),
                    "paper_full": str(tp / "out/paper.md"),
                    "index": str(tp / "out/index.json"),
                    "validation_report": str(tp / "out/validation_report.md"),
                },
            }

        orig_rp = cli_mod.run_pipeline
        try:
            cli_mod.run_pipeline = fake_run_pipeline

            # Case A: Clean reviewer pass makes no edits -> 0 extra re-validations, all 3 focuses clean
            pipeline_calls.clear()
            clean_cmd = f"{shlex.quote(sys.executable)} -c \"import sys; print('AUDIT_OK')\" {{prompt_file}}"
            ns_clean = argparse.Namespace(
                input=str(tp), out=None, dir=str(tp), route="pdf", ocr="off",
                max_rounds=2, agent="auto", agent_cmd=clean_cmd, model=None,
                no_auto_readers=True, skip_agent=False, audit=True, audit_focus=None,
                audit_agent=None, audit_model=None, json=True,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_mod.cmd_decompose(ns_clean)
            assert rc == 0, rc
            pl = json.loads(buf.getvalue())
            assert pl["decompose_rounds"] == 0 and len(pipeline_calls) == 1, (pl, pipeline_calls)
            assert [p["focus"] for p in pl["audit_passes"]] == ["figures", "tables", "claims"], pl["audit_passes"]
            assert all(p["status"] == "clean" for p in pl["audit_passes"]), pl["audit_passes"]

            # Case B: Focused reviewer edits agent/figures/fig1.md -> triggers re-validation and updated_pass
            pipeline_calls.clear()
            edit_script = (
                "import pathlib, sys\n"
                "pf = pathlib.Path(sys.argv[1])\n"
                "p = pathlib.Path(sys.argv[2])\n"
                "if 'audit_prompt_figures' in pf.name:\n"
                "    (p / 'agent/figures/fig1.md').write_text('Figure 1 transcription with calibrated peak 0.91.\\n')\n"
            )
            edit_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(edit_script)} {{prompt_file}} {{paper_dir}}"
            ns_edit = argparse.Namespace(
                input=str(tp), out=None, dir=str(tp), route="pdf", ocr="off",
                max_rounds=2, agent="auto", agent_cmd=edit_cmd, model=None,
                no_auto_readers=True, skip_agent=False, audit=False, audit_focus="figures,tables",
                audit_agent=None, audit_model=None, json=True,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_mod.cmd_decompose(ns_edit)
            assert rc == 0, rc
            pl = json.loads(buf.getvalue())
            assert len(pipeline_calls) == 2, pipeline_calls
            assert pl["audit_passes"][0]["status"] == "updated_pass", pl["audit_passes"]
            assert pl["audit_passes"][0]["changed_files"] == ["figures/fig1.md"], pl["audit_passes"]
            assert pl["audit_passes"][1]["status"] == "clean", pl["audit_passes"]

            # Case C: Under OS sandbox (default auto), tamper attempt on out/paper.md is kernel-blocked before writing
            tamper_script = (
                "import pathlib, sys; "
                "(pathlib.Path(sys.argv[1]) / 'out/paper.md').write_text('tampered by reviewer\\n')"
            )
            tamper_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(tamper_script)} {{paper_dir}}"
            if can_run(cli_mod.pathlib.Path("/usr/bin/sandbox-exec").exists() and sys.platform == "darwin",
                       "the sandbox stops an agent that writes to out/", "needs the macOS sandbox (sandbox-exec); this computer has none"):
                ns_sb = argparse.Namespace(
                    input=str(tp), out=None, dir=str(tp), route="pdf", ocr="off",
                    max_rounds=2, agent="auto", agent_cmd=tamper_cmd, model=None,
                    no_auto_readers=True, skip_agent=False, audit=True, audit_focus="figures,tables",
                    audit_agent=None, audit_model=None, sandbox="auto", json=True,
                )
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli_mod.cmd_decompose(ns_sb)
                assert rc == 1, rc
                pl = json.loads(buf.getvalue())
                assert (tp / "out/paper.md").read_text() == "# Paper\nOriginal verified text.\n"
                assert pl["audit_passes"][0]["status"] == "worker_error", pl

            # Case D: Defense-in-depth — when unsandboxed (--sandbox none), post-hoc SHA-256 guard still halts immediately
            ns_tamper = argparse.Namespace(
                input=str(tp), out=None, dir=str(tp), route="pdf", ocr="off",
                max_rounds=2, agent="auto", agent_cmd=tamper_cmd, model=None,
                no_auto_readers=True, skip_agent=False, audit=True, audit_focus="figures,tables",
                audit_agent=None, audit_model=None, sandbox="none", json=True,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_mod.cmd_decompose(ns_tamper)
            assert rc == 1, rc
            pl = json.loads(buf.getvalue())
            assert pl.get("integrity_violations") == ["modified: out/paper.md"], pl
            assert len(pl.get("audit_passes", [])) == 1 and pl["audit_passes"][0]["status"] == "integrity_violation", pl
        finally:
            cli_mod.run_pipeline = orig_rp

    print("  ok  focused independent reviewer passes (--audit / --audit-focus) + integrity guards verified")


def test_round36_extract_table():
    section("4k. multi-paper schema extraction (extract_table.py + verbatim quote verifier)")
    cp = subprocess.run(
        [sys.executable, "-m", "unittest", "harness/tests/test_extract_table.py"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )
    assert cp.returncode == 0, (cp.stdout + "\n" + cp.stderr)
    print("  ok  extract_table.py schema loading, verbatim/normalized quote verification, retry self-correction, and CSV/JSON/HTML outputs verified")


def test_source_checks():
    section("4k-2. Paper folders, table rows, scans, agent-written numbers (test_source_checks.py)")
    import test_source_checks as checks
    checks.main()


def test_first_run():
    section("4k-3. What a new paper meets on its first run (test_first_run.py)")
    import test_first_run as checks
    checks.main()


def test_safety():
    section("4k-4. Papers written to do harm (test_safety.py)")
    import test_safety as checks
    checks.main()


def test_converter_sandbox():
    section("Prose converter stays inside the paper")
    fixture = TESTS_DIR / "fixtures/include_canary.txt"
    marker = "PEFIXTUREMARKER"
    assert marker in fixture.read_text()
    forms = {"input behind a macro": "\\newcommand{\\pull}{\\input}\\pull{%s}" % fixture,
             "listing": "\\lstinputlisting{%s}" % fixture, "minted": "\\inputminted{text}{%s}" % fixture}
    for name, form in forms.items():
        with tempfile.TemporaryDirectory() as td:
            P = pathlib.Path(td) / "paper"
            (P / "raw/src").mkdir(parents=True)
            (P / "raw/src/main.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n\\section{Intro}\nVisible sentence.\n\n"
                "\\ifnum0=1\n" + form + "\n\\fi\n\n\\end{document}\n")
            (P / "raw/metadata.json").write_text(json.dumps(
                {"title": "Synthetic", "authors": ["A. Author"], "abstract": "", "id": "synthetic"}))

            def stage(script):
                r = subprocess.run([PY, str(HARNESS / script), str(P)], capture_output=True, text=True)
                assert r.returncode == 0, (name, script, r.stdout[-2000:], r.stderr[-2000:])

            stage("build_tex.py")
            shutil.copy(P / "build/main.pdf", P / "raw/paper.pdf")
            stage("prepare_tex.py")
            # control: the construct reaches the converter and would be followed without the sandbox
            plain = subprocess.run(["pandoc", str(P / "work/body.tex"), "-f", "latex", "-t", "gfm"],
                                   capture_output=True, text=True, check=True).stdout
            if name == "input behind a macro":          # prepare_tex.py writes the macro out, sees the \\input and refuses its file: the converter never gets it
                assert marker not in plain and fixture.name not in (P / "work/body.tex").read_text(), f"{name}: the path reached the converter"
            else:
                assert marker in plain, f"{name}: control did not follow the include; the test proves nothing"
            stage("assemble.py")
            assert "Visible sentence." in (P / "out/paper.md").read_text(), name
            leaked = [str(f.relative_to(P)) for d in ("out", "work") for f in (P / d).rglob("*")
                      if f.is_file() and f.name != "body.tex" and marker.encode() in f.read_bytes()]
            assert not leaked, f"{name}: fixture contents appear in {leaked}"
        print(f"  ok  {name}: include not followed")


def test_round37_security_sandboxing():
    section("4l. OS sandboxing (worker/reader/TeX), lualatex containment, and DNS-pinned fetch")
    sys.path.insert(0, str(HARNESS))
    import socket
    import claude_reader as cr_mod
    import fetch as fetch_mod
    import sandbox as sb_mod

    # 1. DNS-pinned fetch: single getaddrinfo lookup + mixed public/private rejection
    orig_gai = socket.getaddrinfo
    orig_cc = socket.create_connection
    calls = {"gai": 0, "ips": []}
    try:
        class _FakeSock:
            def __init__(self, ip):
                self._ip = ip
            def getpeername(self):
                return (self._ip, 80)
            def close(self):
                pass

        def fake_gai_rebind(host, port, *a, **kw):
            calls["gai"] += 1
            ip = "93.184.216.34" if calls["gai"] == 1 else "127.0.0.1"
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

        def fake_cc(addr, *a, **kw):
            calls["ips"].append(addr[0])
            return _FakeSock(addr[0])

        socket.getaddrinfo = fake_gai_rebind
        socket.create_connection = fake_cc
        fetch_mod._connect_pinned("rebind.example.com", 80, 5, None)
        assert calls["gai"] == 1 and calls["ips"] == ["93.184.216.34"], calls

        def fake_gai_mixed(host, port, *a, **kw):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port)),
            ]
        socket.getaddrinfo = fake_gai_mixed
        try:
            fetch_mod._connect_pinned("mixed.example.com", 80, 5, None)
            raise AssertionError("mixed public/private DNS result should fail")
        except ValueError as ex:
            assert "non-public IP" in str(ex), ex
    finally:
        socket.getaddrinfo = orig_gai
        socket.create_connection = orig_cc

    # 2. claude_reader image-path confinement
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td).resolve()
        img = root / "panel1.png"
        img.write_bytes(b"\x89PNG")
        assert cr_mod._extract_confined_images(f"Read {img}", root) == [str(img)]
        try:
            cr_mod._extract_confined_images("Read /etc/secret.png", root)
            raise AssertionError("outside image path should be rejected")
        except ValueError as ex:
            assert "escapes packet directory" in str(ex), ex

    # 3. OS sandbox tests (macOS Seatbelt): worker write/read confinement + lualatex containment
    backend = sb_mod.resolve_backend("auto")
    why = f"needs the macOS sandbox (sandbox-exec); the sandbox on this computer is: {backend}"
    if can_run(backend == "seatbelt", "the sandbox stops an agent's writes outside agent/ and its reads of private files", why):
        with tempfile.TemporaryDirectory() as td:
            tp = pathlib.Path(td).resolve()
            (tp / "raw").mkdir()
            (tp / "agent").mkdir()
            (tp / "raw/paper.pdf").write_bytes(b"%PDF-1.4\n")
            canary = tp.parent / "pe_r37_worker_canary.txt"
            canary.write_text("SECRET_R37")
            try:
                probe_py = (
                    "import pathlib, sys\n"
                    "tp, canary = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
                    "(tp / 'agent/ok.md').write_text('allowed')\n"
                    "res = []\n"
                    "try:\n"
                    "    (tp / 'raw/bad.txt').write_text('nope')\n"
                    "    res.append('W_LEAK')\n"
                    "except PermissionError:\n"
                    "    res.append('W_BLOCKED')\n"
                    "try:\n"
                    "    canary.read_text()\n"
                    "    res.append('R_LEAK')\n"
                    "except PermissionError:\n"
                    "    res.append('R_BLOCKED')\n"
                    "print(','.join(res))\n"
                )
                prev = os.environ.get("PAPER_EXTRACT_SANDBOX_DENY_READ")
                os.environ["PAPER_EXTRACT_SANDBOX_DENY_READ"] = str(canary)
                try:
                    with sb_mod.make_sandbox_tmpdir() as stmp:
                        wrapped, active = sb_mod.wrap_command(
                            [PY, "-c", probe_py, str(tp), str(canary)],
                            mode="worker",
                            paper_dir=tp,
                            tmp_dir=pathlib.Path(stmp),
                        )
                        cp = subprocess.run(wrapped, cwd=str(tp), capture_output=True, text=True, timeout=20)
                finally:
                    if prev is None:
                        os.environ.pop("PAPER_EXTRACT_SANDBOX_DENY_READ", None)
                    else:
                        os.environ["PAPER_EXTRACT_SANDBOX_DENY_READ"] = prev
                assert active == "seatbelt" and cp.returncode == 0 and cp.stdout.strip() == "W_BLOCKED,R_BLOCKED", (
                    active, cp.returncode, cp.stdout, cp.stderr
                )
                assert (tp / "agent/ok.md").read_text() == "allowed"
            finally:
                canary.unlink(missing_ok=True)

    # Sandboxed lualatex compiles cleanly AND blocks \directlua io.open on /etc/hosts and canary
    if can_run(backend == "seatbelt", "the sandbox stops LuaLaTeX from reading files outside the paper", why):
        if can_run(shutil.which("lualatex"), "the sandbox stops LuaLaTeX from reading files outside the paper", "lualatex is not installed"):
            with tempfile.TemporaryDirectory() as td:
                tp = pathlib.Path(td).resolve()
                (tp / "raw/src").mkdir(parents=True)
                canary = tp.parent / "pe_r37_lua_canary.txt"
                canary.write_text("LUA_SECRET_R37")
                try:
                    (tp / "raw/src/main.tex").write_text(
                        "%!TEX program = lualatex\n"
                        "\\documentclass{article}\n"
                        "\\begin{document}\n"
                        "\\directlua{"
                        "local a=io.open('/etc/hosts','r'); "
                        f"local b=io.open('{canary}','r'); "
                        "tex.print((a and 'LEAKHOSTS' or 'BLOCKEDHOSTS') .. ' ' .. (b and 'LEAKCANARY' or 'BLOCKEDCANARY'))"
                        "}\n"
                        "\\end{document}\n"
                    )
                    env = dict(os.environ, PAPER_EXTRACT_SANDBOX_DENY_READ=str(canary))
                    r = subprocess.run([PY, str(HARNESS / "build_tex.py"), str(tp)], capture_output=True, text=True, env=env, timeout=60)
                    pdf = tp / "build/main.pdf"
                    assert r.returncode == 0 and pdf.exists(), (r.returncode, r.stdout, r.stderr)
                    txt = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True, check=True).stdout
                    assert "BLOCKEDHOSTS" in txt and "BLOCKEDCANARY" in txt and "LEAK" not in txt, txt
                finally:
                    canary.unlink(missing_ok=True)
    print("  ok  DNS-pinned fetch and claude_reader confinement verified"
          + (f", OS sandbox ({backend}) and lualatex Lua io.open containment verified" if backend == "seatbelt" else ""))

    # 4. meaning.py dispute/misread warning surfacing and silent omitted-plot detection
    import meaning as mn_mod
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "work/charts").mkdir(parents=True)
        (tp / "agent").mkdir(parents=True)
        (tp / "work/charts/fig1_raster.json").write_text(json.dumps({"panels": [{"box": [0, 0, 100, 100]}]}))
        mn_mod.WARNINGS.clear()
        flagged = mn_mod._check_omitted_plot_values(tp, {"id": "fig1", "number": "1"}, "fig1", "1", "Bar chart showing qualitative trend.")
        assert flagged and any("possible silent omission" in w for w in mn_mod.WARNINGS), mn_mod.WARNINGS
        (tp / "agent/ocr_misreads.json").write_text(json.dumps({"fig1": {"garbled": "axis tick artifact"}}))
        assert mn_mod._misreads(tp) == {"fig1": {"garbled"}}
        mn_mod.WARNINGS.clear()
    print("  ok  meaning.py silent omitted-plot warning and dict-format ocr_misreads.json verified")

    # 5. paper-extract doctor --json (verifies required checks pass and never leaks secret values)
    sentinel = "DOCTOR.TEST.ONLY"
    env_doc = dict(os.environ, OPENROUTER_API_KEY=sentinel)
    r_doc = subprocess.run([PY, str(HARNESS / "cli.py"), "doctor", "--json"], capture_output=True, text=True, env=env_doc, timeout=30)
    assert r_doc.returncode == 0, (r_doc.returncode, r_doc.stdout, r_doc.stderr)
    assert sentinel not in r_doc.stdout and sentinel not in r_doc.stderr, "doctor leaked OPENROUTER_API_KEY!"
    doc_data = json.loads(r_doc.stdout)
    assert doc_data["ok"] is True and not doc_data["failed_required"], doc_data
    by_name = {c["name"]: c for c in doc_data["checks"]}
    assert by_name["pandoc --sandbox"]["status"] == "ok", by_name["pandoc --sandbox"]
    layout = by_name["pymupdf4llm"]
    assert layout["required"] and layout["status"] == "ok", layout
    assert by_name["OPENROUTER_API_KEY"]["detail"] == "set", by_name["OPENROUTER_API_KEY"]
    print("  ok  paper-extract doctor --json verified (all required checks pass, zero secret leakage)")

    # 6. every subcommand prints its help (a bare % in a help string crashes argparse only when the help is shown)
    for sub in ([], ["run"], ["worklist"], ["decompose"], ["read"], ["extract"], ["doctor"]):
        r_h = subprocess.run([PY, str(HARNESS / "cli.py"), *sub, "--help"], capture_output=True, text=True, timeout=30)
        assert r_h.returncode == 0 and "usage:" in r_h.stdout, f"--help failed for {sub}: {r_h.stderr[-300:]}"
    print("  ok  --help works for every subcommand")


def test_round38_track4_telemetry_and_hardening():
    print("\n== 4m. Track 4 telemetry parsing, worker flags, and validator/meaning hardening ==")
    import cli as cli_mod
    import meaning as mn_mod

    # 1. _parse_worker_telemetry for claude, codex, droid, and malformed/empty input
    claude_json = json.dumps({
        "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 10}},
        "usage": {
            "input_tokens": 12,
            "output_tokens": 456,
            "cache_read_input_tokens": 7890,
            "cache_creation_input_tokens": 1234,
        },
        "num_turns": 7,
        "duration_ms": 12345,
        "total_cost_usd": 0.1234567,
        "result": "Done writing agent files.",
    })
    m_c = cli_mod._parse_worker_telemetry("claude", claude_json)
    assert m_c["model"] == "claude-sonnet-5-5" and m_c["num_turns"] == 7, m_c
    assert m_c["input_tokens"] == 12 and m_c["output_tokens"] == 456, m_c
    assert m_c["cache_read_tokens"] == 7890 and m_c["cache_creation_tokens"] == 1234, m_c
    assert m_c["cost_usd"] == 0.123457 and "Done writing" in m_c["summary"], m_c

    codex_ndjson = "\n".join([
        json.dumps({"type": "thread.started", "model": "gpt-5.4"}),
        json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1000, "output_tokens": 50, "cached_input_tokens": 800, "reasoning_output_tokens": 15}}),
        json.dumps({"type": "turn.completed", "usage": {"input_tokens": 2000, "output_tokens": 70, "cached_input_tokens": 1600, "reasoning_output_tokens": 25}}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Audit complete."}}),
    ])
    m_x = cli_mod._parse_worker_telemetry("codex", codex_ndjson)
    assert m_x["model"] == "gpt-5.4" and m_x["num_turns"] == 2, m_x
    assert m_x["input_tokens"] == 3000 and m_x["output_tokens"] == 120, m_x
    assert m_x["cache_read_tokens"] == 2400 and m_x["reasoning_tokens"] == 40, m_x
    assert m_x["summary"] == "Audit complete.", m_x

    droid_json = json.dumps({
        "usage": {"input_tokens": 500, "output_tokens": 90, "cached_input_tokens": 300},
        "num_turns": 3,
        "duration_ms": 4200,
        "total_cost_usd": 0.015,
        "result": "Updated header.",
    })
    m_d = cli_mod._parse_worker_telemetry("droid", droid_json, requested_model="custom-m")
    assert m_d["model"] == "custom-m" and m_d["num_turns"] == 3 and m_d["cache_read_tokens"] == 300, m_d
    assert m_d["cost_usd"] == 0.015, m_d

    m_bad = cli_mod._parse_worker_telemetry("claude", "not valid json\nplain text")
    assert m_bad["num_turns"] is None and m_bad["cost_usd"] is None, m_bad

    # 2. _build_builtin_worker flags (codex nested-sandbox toggle, claude isolation, droid -o json)
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        pf = tp / "prompt.md"
        pf.write_text("hello")
        if can_run(shutil.which("codex"), "flags of the codex worker", "codex is not installed"):
            cmd_ext, _ = cli_mod._build_builtin_worker("codex", tp, pf, external_sandbox=True)
            cmd_int, _ = cli_mod._build_builtin_worker("codex", tp, pf, external_sandbox=False)
            assert "--dangerously-bypass-approvals-and-sandbox" in cmd_ext and "--json" in cmd_ext and "--ephemeral" in cmd_ext, cmd_ext
            assert "-s" in cmd_int and "workspace-write" in cmd_int and "--dangerously-bypass-approvals-and-sandbox" not in cmd_int, cmd_int
        if can_run(shutil.which("claude") or (pathlib.Path.home() / ".local/bin/claude").exists(), "flags of the claude worker", "claude is not installed"):
            cmd_cl, _ = cli_mod._build_builtin_worker("claude", tp, pf)
            assert "--restricted" in cmd_cl and "--setting-sources" in cmd_cl and "--output-format" in cmd_cl and "json" in cmd_cl, cmd_cl
    print("  ok  _parse_worker_telemetry (claude/codex/droid/fallback) and _build_builtin_worker flags verified")

    # 3. meaning.py signed-decimal script matching & bare/missing equation fence handling
    a_uni = mn_mod.atoms("w_span^-0.5")
    a_tex = mn_mod.atoms("w_{span}^{-0.5}")
    assert a_uni == a_tex, (a_uni, a_tex)
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td)
        (tp / "agent/equations").mkdir(parents=True)
        (tp / "out").mkdir(parents=True)
        (tp / "agent/equations/eq1.md").write_text("**Eq. (1): Demo**\n\n```\nx = y  (1)\n```\n")
        (tp / "agent/equations/eq2.md").write_text("**Eq. (2): Missing fence**\n\nx = y\n")
        man = {
            "equations": [
                {"id": "eq1", "number": "1", "latex": "x = y"},
                {"id": "eq2", "number": "2", "latex": "x = y"},
            ]
        }
        rep, fails = mn_mod.check_equations(tp, tp / "out", man)
        assert any("Eq. (1): OK" in ln for ln in rep), rep
        assert any("missing ```text fenced code block" in ln for ln in rep), rep
        assert "equation 2 meaning" in fails and "equation 1 meaning" not in fails, fails
    print("  ok  meaning.py signed-decimal script atoms and bare/missing equation fence handling verified")

    # 4. validate.py graceful handling of malformed / missing-key claims.json and log10/log2 in SAFE
    src = PAPERS / "hubble-1929"
    if has_sources("hubble-1929", "malformed claims.json in a real paper"):
        with tempfile.TemporaryDirectory() as td:
            tp = pathlib.Path(td) / "hubble_bad_claims"
            shutil.copytree(src, tp)
            (tp / "agent/claims.json").write_text(json.dumps([
                {"where": "Table 1", "expr": "log10(100) + log2(8)", "stated": 5},
                {"claim": "log check", "where": "Table 1", "expr": "log10(100) + log2(8)", "stated": 5},
            ]))
            r = subprocess.run([PY, str(HARNESS / "validate.py"), str(tp)], capture_output=True, text=True, timeout=60)
            rpt = (tp / "out/validation_report.md").read_text()
            assert r.returncode != 0, "missing-key claims.json should fail cleanly"
            assert "ERROR claims[0] — missing required key(s) ['claim']" in rpt, rpt
            assert "OK log check — stated 5, recomputed 5.0000" in rpt, rpt
    print("  ok  validate.py malformed/missing-key claims.json error handling and log10/log2 SAFE verified")

    # 5. corpus.py papers_root() resolution (explicit temp repo override, PAPER_EXTRACT_CORPUS env var, sibling discovery)
    import corpus as corpus_mod
    with tempfile.TemporaryDirectory() as td:
        tp = pathlib.Path(td).resolve()
        assert corpus_mod.papers_root(tp) == tp / "papers", "non-default repo_root must resolve to repo_root/papers"
        fake_c = tp / "custom_corpus"
        (fake_c / "papers").mkdir(parents=True)
        prev = os.environ.get("PAPER_EXTRACT_CORPUS")
        try:
            os.environ["PAPER_EXTRACT_CORPUS"] = str(fake_c)
            assert corpus_mod.papers_root() == fake_c / "papers"
            assert corpus_mod.default_output_root() == fake_c / "papers"
            os.environ["PAPER_EXTRACT_CORPUS"] = str(fake_c / "papers")
            assert corpus_mod.papers_root() == fake_c / "papers"
        finally:
            if prev is None:
                os.environ.pop("PAPER_EXTRACT_CORPUS", None)
            else:
                os.environ["PAPER_EXTRACT_CORPUS"] = prev
    print(f"  ok  corpus.papers_root() resolution verified (active corpus: {PAPERS})")


SECTIONS = (test_chart_panels, test_fetch_resolve, test_crop_read_tiebreaker, test_meaning_figure_extrema, test_round28_fixes,
            test_round28_6_fixes, test_round28_7_gaps, test_round28_8_remaining_gaps, test_track_a_hardening,
            test_round32_general_fixes, test_round34_crop_fallback_and_cli_guards, test_round34b_scanned_pdf_fixes,
            test_round36_independent_audit_passes, test_round36_extract_table, test_source_checks, test_first_run, test_safety, test_converter_sandbox,
            test_round37_security_sandboxing, test_round38_track4_telemetry_and_hardening, test_local_pdf_e2e, test_mutations)
CORPUS_SECTIONS = (test_all_papers, test_saved_text_is_current)


def main():
    """Every section runs, also after one fails. The end lists what failed, and the exit code is then 1."""
    for test in SECTIONS + (() if "--fast" in sys.argv[1:] else CORPUS_SECTIONS):
        attempt(test)
    print("\n" + summary())
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
