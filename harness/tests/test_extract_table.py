#!/usr/bin/env python3
"""Offline unit tests for harness/extract_table.py (multi-paper schema extraction & verbatim quote verification)."""
import csv
import argparse
import contextlib
import io
import json
import os
import re
import threading
import time
from unittest import mock
import pathlib
import sys
import tempfile
import unittest
import urllib.error

HARNESS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
import extract_table as et  # noqa: E402


def _make_fake_paper(root: pathlib.Path, pid: str, title: str, slim_text: str, csv_text: str | None = None) -> pathlib.Path:
    P = root / pid
    O = P / "out"
    (O / "parts").mkdir(parents=True, exist_ok=True)
    (O / "tables").mkdir(parents=True, exist_ok=True)
    (O / "paper.slim.md").write_text(slim_text, encoding="utf-8")
    (O / "paper.md").write_text(slim_text + "\n\n## Appendix\nFull paper text only.\n", encoding="utf-8")
    (O / "index.json").write_text(json.dumps({"paper": title, "sections": [], "objects": []}), encoding="utf-8")
    (O / "validation_report.md").write_text(
        "**Verdict: PASS**\nAccounted for: **100.00%**\nExact 8-gram coverage: **99.10%**\nPDF words: 400\n",
        encoding="utf-8",
    )
    if csv_text is not None:
        (O / "tables/table01.csv").write_text(csv_text, encoding="utf-8")
        md_rows = ["| " + " | ".join(r.split(",")) + " |" for r in csv_text.strip().splitlines()]
        (O / "parts/table01.md").write_text("# Table 1\n" + "\n".join(md_rows) + "\n", encoding="utf-8")
    return P


class TestExtractTable(unittest.TestCase):
    def test_load_schema_file_and_inline_cols(self):
        with tempfile.TemporaryDirectory() as td:
            sp = pathlib.Path(td) / "schema.json"
            sp.write_text(json.dumps({
                "title": "Benchmarks",
                "columns": [
                    {"id": "method", "label": "Method", "description": "Core method"},
                    {"label": "Sample Size", "description": "Number of samples", "type": "number"},
                ],
            }))
            sc = et.load_schema(str(sp), cols=["Main Result:Headline accuracy metric", "Method:Duplicate check"])
            self.assertEqual(sc["title"], "Benchmarks")
            self.assertEqual([c["id"] for c in sc["columns"]], ["method", "sample_size", "main_result", "method_2"])
            self.assertEqual(sc["columns"][2]["description"], "Headline accuracy metric")

    def test_verify_quote_exact_normalized_not_found_and_unverified(self):
        with tempfile.TemporaryDirectory() as td:
            P = _make_fake_paper(
                pathlib.Path(td),
                "p1",
                "Demo Paper",
                "# Demo Paper\n\n## Results\nOur model achieves **94.2%** accuracy (Δ = −1.5 ms) on the held-out set.\n",
                csv_text="model,acc\nOurs,94.2\nBaseline,88.1\n",
            )
            O = P / "out"

            # 1. Exact verbatim match
            v_exact = et.verify_quote(
                O,
                "Our model achieves **94.2%** accuracy (Δ = −1.5 ms) on the held-out set.",
                source_file="paper.slim.md",
                value="94.2%",
            )
            self.assertTrue(v_exact["verified"])
            self.assertEqual(v_exact["status"], "exact")
            self.assertEqual(v_exact["matched_file"], "paper.slim.md")
            self.assertEqual(v_exact["line_start"], 4)
            self.assertEqual(v_exact["section"], "Results")
            self.assertTrue(any(ln["highlight"] and ln["line"] == 4 for ln in v_exact["context"]))

            # 2. Normalized match (stripped markdown bold + ASCII hyphen instead of minus sign)
            v_norm = et.verify_quote(
                O,
                "Our model achieves 94.2% accuracy (Δ = -1.5 ms) on the held-out set.",
                source_file="paper.slim.md",
                value="94.2%",
            )
            self.assertTrue(v_norm["verified"])
            self.assertEqual(v_norm["status"], "normalized")
            self.assertEqual(v_norm["line_start"], 4)

            # 3. Fallback search into CSV sidecar when source_file is omitted
            v_csv = et.verify_quote(O, "Ours,94.2", source_file="", value="94.2")
            self.assertTrue(v_csv["verified"])
            self.assertEqual(v_csv["status"], "exact")
            self.assertEqual(v_csv["matched_file"], "tables/table01.csv")

            # 4. Fabricated quote fails verification
            v_bad = et.verify_quote(O, "Our model achieves 99.9% accuracy on ImageNet.", source_file="paper.slim.md", value="99.9%")
            self.assertFalse(v_bad["verified"])
            self.assertEqual(v_bad["status"], "unverified")

            # 5. NOT FOUND with empty quote is cleanly separated from verified extractions (verified=None)
            v_nf = et.verify_quote(O, "", source_file="", value="NOT FOUND")
            self.assertIsNone(v_nf["verified"])
            self.assertEqual(v_nf["status"], "not_found")

            # 6. Non-NOT FOUND with missing/tiny quote fails
            v_empty = et.verify_quote(O, "94%", source_file="paper.slim.md", value="94%")
            self.assertFalse(v_empty["verified"])
            self.assertEqual(v_empty["status"], "missing_quote")

            # 7. Real verbatim quote paired with fabricated numeric value -> value_mismatch (verified=False)
            v_mis = et.verify_quote(
                O,
                "Our model achieves **94.2%** accuracy (Δ = −1.5 ms) on the held-out set.",
                source_file="paper.slim.md",
                value="99.9%",
            )
            self.assertFalse(v_mis["verified"])
            self.assertEqual(v_mis["status"], "value_mismatch")
            self.assertEqual(v_mis["source_kind"], "paper_verbatim")

            # 8. Real verbatim quote inside agent-authored section is tagged source_kind='agent_note'
            (O / "paper.slim.md").write_text(
                "# Demo Paper\n\n## About this file (added during extraction, not part of the paper)\n"
                "Extractor summary cites gain of 12.3%.\n\n## Results\n"
                "Our model achieves **94.2%** accuracy (Δ = −1.5 ms) on the held-out set.\n",
                encoding="utf-8",
            )
            v_agent = et.verify_quote(
                O, "Extractor summary cites gain of 12.3%.", source_file="paper.slim.md", value="12.3%"
            )
            self.assertTrue(v_agent["verified"])
            self.assertEqual(v_agent["source_kind"], "agent_note")

    def test_value_must_be_supported_by_its_own_quote(self):
        ctx = lambda *ls: [{"line": i, "text": t, "highlight": i == 1} for i, t in enumerate(ls, 1)]
        ok = lambda v, q, *near: et._check_value_grounded(v, q, ctx(q, *near))[0]
        accepted = [
            ("142", "We tested 142 patients."), ("36,992", "It has 36992 parameters."), ("8 GPUs", "trained on eight P100 GPUs"),
            ("94.2%", "an accuracy of 0.942"), ("0.942", "94.2% accuracy"), ("37K", "36,992 parameters"),
            ("65M", "| base | 65 | (params in millions)"), ("3.3e18 FLOPs", "3.3 \u00b7 10\u00b9\u2078 FLOPs"),
            ("-1.5 ms", "\u0394 = \u22121.5 ms"), ("1.5 ms lower", "\u0394 = \u22121.5 ms"), ("28.4", "28.41 BLEU"),
            ("not effective", "Treatment was not effective."), ("Yes", "The code is released on GitHub."),
            ("ResNet-50", "a ResNet-50 backbone"), ("3 to 5 layers", "between 3\u20135 layers"),
            ("224x224", "crops of 224\u00d7224 pixels"), ("224 \u00d7 224", "224x224 crops"), ("3x10^6", "3 \u00d7 10\u2076 steps"),
            ("WMT 2014", "the WMT2014 test set"), ("WMT2014", "WMT-2014 data"), ("GPT-3", "we use GPT 3"), ("ImageNet 1k", "on ImageNet-1k"),
            ("The method was effective", "No drug was given; the method was effective."), ("effective", "It did not stop. Effective doses fell."),
        ]
        rejected = [
            ("42", "We tested 142 patients."), ("8900", "a loss of 0.31"), ("9.2", "94.2% accuracy"),
            ("1.5 ms", "\u0394 = \u22121.5 ms"), ("-1.5 ms", "\u0394 = 1.5 ms"), ("65B", "65M parameters"),
            ("50", "a ResNet-50 backbone"), ("Treatment was effective", "Treatment was not effective."),
            ("Accuracy increased", "Accuracy decreased with depth."), ("WMT 2014", "the WMT2015 test set"),
            ("GPT-3", "Table 3 shows GPT-4"), ("224x224", "crops of 256\u00d7256 pixels"), ("effective", "It fell by 0.5 and was not very effective."),
            ("gradient clipping schedule", "We use label smoothing."),
        ]
        for v, q in accepted:
            self.assertTrue(ok(v, q), (v, q, et._check_value_grounded(v, q, ctx(q))[1]))
        for v, q in rejected:
            self.assertFalse(ok(v, q), (v, q))
        good, why = et._check_value_grounded("88.1", "Ours reaches 94.2.", ctx("Ours reaches 94.2.", "The baseline reaches 88.1."))
        self.assertFalse(good)
        self.assertIn("nearby line", why)

    def test_agent_text_in_parts_is_not_labelled_paper_text(self):
        with tempfile.TemporaryDirectory() as td:
            P = _make_fake_paper(pathlib.Path(td), "p1", "Demo", "# Demo\n\n## Results\nLoss falls to 0.31.\n")
            line = "- the blue curve ends at about 0.27"
            (P / "agent/figures").mkdir(parents=True)
            (P / "agent/figures/fig1.md").write_text(line + "\n", encoding="utf-8")
            (P / "out/parts/fig1.md").write_text("**Figure 1.** Loss.\n" + "\n" * 30 + line + "\n", encoding="utf-8")
            v = et.verify_quote(P / "out", line, source_file="parts/fig1.md", value="0.27")
            self.assertEqual((v["verified"], v["source_kind"]), (True, "agent_note"))
            v = et.verify_quote(P / "out", "Loss falls to 0.31.", value="0.31")
            self.assertEqual((v["verified"], v["source_kind"]), (True, "paper_verbatim"))
            # a separator row is the same line in the agent's table and in the paper's
            (P / "agent/figures/fig1.md").write_text("| a | b |\n|---|---|\n| 1 | 2 |\n", encoding="utf-8")
            table = "| Model | Loss |\n|---|---|\n| Ours | 0.31 |"
            (P / "out/paper.slim.md").write_text(f"# Demo\n\n## Results\n\n{table}\n", encoding="utf-8")
            v = et.verify_quote(P / "out", table, value="0.31")
            self.assertEqual((v["verified"], v["source_kind"]), (True, "paper_verbatim"))

    def test_missing_submission_is_not_reported_as_verified(self):
        with tempfile.TemporaryDirectory() as td:
            P = _make_fake_paper(pathlib.Path(td), "p1", "Demo", "# Demo\n\n## Results\nLoss falls to 0.31.\n")
            schema = et.load_schema(cols=["loss:Final loss", "n:Sample size"])

            def silent(payload, api_key):
                return {"usage": {}, "choices": [{"message": {"role": "assistant", "content": "I am done."}}]}

            def partial(payload, api_key):
                cells = [{"column_id": "loss", "value": "0.31", "quote": "Loss falls to 0.31.", "source_file": "paper.slim.md",
                          "where": "Results", "confidence": "high"}]
                tc = {"id": "t", "type": "function",
                      "function": {"name": "submit_extraction", "arguments": json.dumps({"cells": cells})}}
                return {"usage": {}, "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [tc]}}]}

            for fn, want_bad, want_rate in ((silent, 2, 0.0), (partial, 1, 50.0)):
                s = et.extract_matrix([P], schema=schema, api_key="x", workers=1, max_turns=3, or_call_fn=fn, quiet=True)["summary"]
                self.assertEqual((s["unverified"], s["no_answer"], s["quote_verification_rate"]), (want_bad, want_bad, want_rate))

    def _submit(self, value="0.31"):
        cells = [{"column_id": "loss", "value": value, "quote": "Loss falls to 0.31.", "source_file": "paper.slim.md", "where": "Results", "confidence": "high"}]
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": "t", "type": "function", "function": {"name": "submit_extraction", "arguments": json.dumps({"cells": cells})}}]}

    def _read(self):
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": "r", "type": "function", "function": {"name": "read_file", "arguments": json.dumps({"path": "paper.slim.md"})}}]}

    def test_budget_holds_between_calls_and_across_workers(self):
        """Every call of the stand-in costs the most it can. With four workers the money spent never goes over the limit, and finished rows stay."""
        prices = [{"in": 1e-6, "out": 5e-6}]
        with tempfile.TemporaryDirectory() as td:
            papers = [_make_fake_paper(pathlib.Path(td), f"p{n}", "Demo", "# Demo\n\n## Results\nLoss falls to 0.31.\n") for n in range(8)]
            schema = et.load_schema(cols=["loss:Final loss"])
            lock, spent, running, peak = threading.Lock(), [0.0], [0], [0]

            def dear(payload, api_key):
                cost = et.Budget(None, prices).most(payload)
                with lock:
                    spent[0] += cost
                    running[0] += 1
                    peak[0] = max(peak[0], running[0])
                time.sleep(0.01)
                with lock:
                    running[0] -= 1
                read = len(payload["messages"]) < 5
                return {"usage": {"cost": cost}, "choices": [{"message": self._read() if read else self._submit()}]}

            one = et.Budget(None, prices).most({"max_tokens": 8000})
            for limit in (one * 0.5, one * 7, one * 100):
                spent[0] = 0.0
                m = et.extract_matrix(papers, schema=schema, api_key="x", workers=4, budget_usd=limit, or_call_fn=dear, quiet=True, prices=prices)
                self.assertLessEqual(spent[0], limit)
                self.assertAlmostEqual(m["summary"]["spent_usd"], spent[0], places=5)
                self.assertEqual(len(m["rows"]) + len(m["unfinished"]), 8)
                self.assertEqual(m["summary"]["budget_exceeded"], bool(m["unfinished"]))
            self.assertEqual(len(m["rows"]), 8)
            self.assertGreater(peak[0], 1)
            # an answer without a price, and a call that got no answer, count with the most they can have cost
            m = et.extract_matrix(papers[:1], schema=schema, api_key="x", or_call_fn=lambda p, k: {"usage": {}, "lost_calls": 1, "choices": [{"message": self._submit()}]},
                                  quiet=True, prices=prices)
            self.assertGreater(m["summary"]["spent_usd"], 2 * one)

    def test_every_try_of_a_call_is_under_the_limit(self):
        """A call that gets no answer is sent again, and each time it may be charged: no try is sent whose highest cost does not fit under the limit any more."""
        prices = [{"in": 1e-6, "out": 2e-6, "call": 0.0, "from": 0}]

        class Answer(io.BytesIO):
            pass

        with tempfile.TemporaryDirectory() as td:
            paper = _make_fake_paper(pathlib.Path(td), "p1", "Demo", "# Demo\n\n## Results\nLoss falls to 0.31.\n")
            schema = et.load_schema(cols=["loss:Final loss"])
            sent = []

            def server(faults):
                def urlopen(req, timeout=0):
                    sent.append(et.Budget(None, prices).most(json.loads(req.data)))
                    fault = faults[len(sent) - 1] if len(sent) <= len(faults) else None
                    if fault == "timeout":
                        raise TimeoutError("own test")
                    if fault:
                        raise urllib.error.HTTPError("https://example.org", fault, "own test", {}, io.BytesIO(b"busy"))
                    return Answer(json.dumps({"usage": {"cost": 0.0001}, "choices": [{"message": self._submit()}]}).encode())
                return urlopen

            for faults, times, rows, tries in ((["timeout"] * 9, 2.5, 0, 2), ([504] * 9, 2.5, 0, 2), (["timeout"] * 9, 100, 0, 6), (["timeout"], 2.5, 1, 2), ([429] * 3, 1.5, 1, 4), ([400] * 9, 100, 0, 1)):
                sent.clear()
                one = et.Budget(None, prices).most({"max_tokens": 8000}) * 1.2
                with mock.patch.object(et.urllib.request, "urlopen", server(faults)), mock.patch.object(et.time, "sleep", lambda s: None):
                    m = et.extract_matrix([paper], schema=schema, api_key="x", budget_usd=one * times, quiet=True, prices=prices)
                charged = sum(c for c, f in zip(sent, faults + [None] * 9) if f in ("timeout", 504))
                self.assertEqual((len(m["rows"]), len(sent)), (rows, tries), (faults[0], times, m["unfinished"]))
                self.assertLessEqual(charged, one * times)
                self.assertGreaterEqual(m["summary"]["spent_usd"] + 1e-6, charged)
                self.assertLessEqual(m["summary"]["spent_usd"], one * times)

    def test_an_error_keeps_the_paid_rows_and_resume_asks_only_for_the_rest(self):
        with tempfile.TemporaryDirectory() as td:
            papers = [_make_fake_paper(pathlib.Path(td), f"p{n}", "Demo", "# Demo\n\n## Results\nLoss falls to 0.31.\n") for n in range(3)]
            out, asked, broken = pathlib.Path(td) / "table", [], ["p1"]

            def stand_in(payload, api_key, retries=6, before_retry=None):
                pid = re.search(r"\((p\d)\)", payload["messages"][1]["content"]).group(1)
                asked.append(pid)
                if pid in broken:
                    raise RuntimeError("HTTP 500: own test")
                return {"usage": {"cost": 0.01}, "choices": [{"message": self._submit()}]}

            def run(*more):
                err = io.StringIO()
                with mock.patch.object(et, "_or_call", stand_in), mock.patch.object(et, "model_prices", lambda m: [{"in": 1e-7, "out": 1e-7}]), \
                        mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "no-real-key"}), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    ap = argparse.ArgumentParser()
                    et.add_extract_args(ap)
                    rc = et.run_cli(ap.parse_args([*map(str, papers), "--cols", "loss:Final loss", "--out-dir", str(out), *more]))
                return rc, err.getvalue(), json.loads((out / "matrix.json").read_text()), (out / "matrix.csv").read_text(), (out / "matrix.html").read_text()

            rc, err, m, table, page = run()
            self.assertEqual((rc, [r["paper_id"] for r in m["rows"]], [u["paper_id"] for u in m["unfinished"]]), (1, ["p0", "p2"], ["p1"]))
            self.assertIn("--resume", err)
            self.assertIn("p1,,NOT EXTRACTED", table)
            self.assertIn("1 paper not extracted: p1", page)
            asked.clear(), broken.clear()
            rc, err, m, table, page = run("--resume")
            self.assertEqual((rc, asked, [r["paper_id"] for r in m["rows"]], m["unfinished"]), (0, ["p1"], ["p0", "p1", "p2"], []))
            with self.assertRaises(SystemExit):          # other questions: the old rows are no answers to them
                run("--resume", "--cols", "n:Sample size")

    def test_unknown_price_spends_nothing(self):
        def no_price(model):
            raise ValueError("no price")
        with mock.patch.object(et, "model_prices", no_price), self.assertRaises(SystemExit) as e:
            et._prices(argparse.Namespace(price=None, model="own/model"))
        self.assertIn("Nothing was spent", str(e.exception))
        self.assertEqual(et._prices(argparse.Namespace(price="1.25,5", model="own/model")), [{"in": 1.25e-6, "out": 5e-6}])

    def test_extract_paper_self_correction_and_matrix_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            p1 = _make_fake_paper(
                root,
                "paper-a",
                "Alpha Method",
                "# Alpha Method\n\n## Abstract\nAlphaNet reaches 91.4% F1 on 2,400 clinical records.\n",
            )
            p2 = _make_fake_paper(
                root,
                "paper-b",
                "Beta Study",
                "# Beta Study\n\n## Abstract\nBetaFormer achieves 87.0% F1; sample size is not reported.\n",
            )
            schema = et.load_schema(cols=["f1:Reported F1 score", "sample_size:Number of evaluated records"])

            # Mock OpenRouter:
            # - paper-a: turn 1 reads paper.slim.md, turn 2 submits paraphrased quote -> triggers 1 verify retry,
            #   turn 3 submits exact verbatim quote -> accepted!
            # - paper-b: turn 1 submits exact quote + NOT FOUND -> accepted immediately!
            calls_by_paper = {"paper-a": 0, "paper-b": 0}

            def fake_or_call(payload, api_key):
                user0 = payload["messages"][1]["content"]
                pid = "paper-a" if "(paper-a)" in user0 else "paper-b"
                calls_by_paper[pid] += 1
                n = calls_by_paper[pid]

                if pid == "paper-a" and n == 1:
                    tc = {
                        "id": "tc_read",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": json.dumps({"path": "paper.slim.md"})},
                    }
                elif pid == "paper-a" and n == 2:
                    tc = {
                        "id": "tc_sub1",
                        "type": "function",
                        "function": {
                            "name": "submit_extraction",
                            "arguments": json.dumps({
                                "cells": [
                                    {
                                        "column_id": "f1",
                                        "value": "91.4%",
                                        "quote": "Paraphrased F1 score of 91.4 percent.",
                                        "source_file": "paper.slim.md",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                    {
                                        "column_id": "sample_size",
                                        "value": "2,400 clinical records",
                                        "quote": "AlphaNet reaches 91.4% F1 on 2,400 clinical records.",
                                        "source_file": "paper.slim.md",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                ]
                            }),
                        },
                    }
                elif pid == "paper-a" and n >= 3:
                    # Confirm the retry tool feedback reached the model
                    last_tool_msg = payload["messages"][-1]["content"]
                    assert "QUOTE VERIFICATION FAILED" in last_tool_msg and "f1" in last_tool_msg, last_tool_msg
                    tc = {
                        "id": "tc_sub2",
                        "type": "function",
                        "function": {
                            "name": "submit_extraction",
                            "arguments": json.dumps({
                                "cells": [
                                    {
                                        "column_id": "f1",
                                        "value": "91.4%",
                                        "quote": "AlphaNet reaches 91.4% F1 on 2,400 clinical records.",
                                        "source_file": "paper.slim.md",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                    {
                                        "column_id": "sample_size",
                                        "value": "2,400 clinical records",
                                        "quote": "AlphaNet reaches 91.4% F1 on 2,400 clinical records.",
                                        "source_file": "paper.slim.md",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                ]
                            }),
                        },
                    }
                else:
                    tc = {
                        "id": "tc_b1",
                        "type": "function",
                        "function": {
                            "name": "submit_extraction",
                            "arguments": json.dumps({
                                "cells": [
                                    {
                                        "column_id": "f1",
                                        "value": "87.0%",
                                        "quote": "BetaFormer achieves 87.0% F1; sample size is not reported.",
                                        "source_file": "paper.slim.md",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                    {
                                        "column_id": "sample_size",
                                        "value": "NOT FOUND",
                                        "quote": "",
                                        "source_file": "",
                                        "where": "Abstract",
                                        "confidence": "high",
                                    },
                                ]
                            }),
                        },
                    }
                return {
                    "usage": {"prompt_tokens": 500, "completion_tokens": 80, "cost": 0.0012},
                    "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [tc]}}],
                }

            mat = et.extract_matrix(
                [p1, p2], schema=schema, model="mock/model", bundle="slim",
                api_key="dummy", workers=1, or_call_fn=fake_or_call, quiet=True,
            )
            s = mat["summary"]
            self.assertEqual(s["papers_count"], 2)
            self.assertEqual(s["cells_total"], 4)
            self.assertEqual(s["verified_exact"], 3)
            self.assertEqual(s["not_found"], 1)
            self.assertEqual(s["unverified"], 0)
            self.assertEqual(s["quote_verification_rate"], 100.0)
            self.assertEqual(mat["rows"][0]["telemetry"]["verify_retries"], 1)

            out_dir = root / "out_matrix"
            written = et.write_outputs(mat, out_dir=out_dir)
            self.assertTrue(pathlib.Path(written["json"]).exists())
            self.assertTrue(pathlib.Path(written["csv"]).exists())
            self.assertTrue(pathlib.Path(written["html"]).exists())

            with open(written["csv"], encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 2)
            self.assertEqual(csv_rows[0]["f1"], "91.4%")
            self.assertEqual(csv_rows[0]["f1__status"], "exact")
            self.assertEqual(csv_rows[1]["sample_size__status"], "not_found")

            html_txt = pathlib.Path(written["html"]).read_text(encoding="utf-8")
            self.assertIn("AlphaNet reaches 91.4% F1", html_txt)
            self.assertIn("Download CSV", html_txt)
            self.assertNotIn("border-left: 3px", html_txt)

    def test_slim_mode_blocks_paper_md_and_path_escape(self):
        with tempfile.TemporaryDirectory() as td:
            P = _make_fake_paper(pathlib.Path(td), "p1", "Demo", "# Demo\nHello world.\n")
            O = P / "out"
            self.assertNotIn("paper.md", et._list_bundle_files(O, bundle="slim"))
            self.assertIn("paper.slim.md", et._list_bundle_files(O, bundle="slim"))
            self.assertIn("ERROR", et._read_bundle_file(O, "paper.md", bundle="slim"))
            with self.assertRaises(ValueError):
                et._safe_path(O, "../../etc/passwd")

    def test_paper_metadata_prefers_agent_header_title(self):
        with tempfile.TemporaryDirectory() as td:
            P = _make_fake_paper(pathlib.Path(td), "scan-1929", "noisy preceding journal snippet", "# Text\nBody.\n")
            (P / "agent").mkdir(parents=True, exist_ok=True)
            (P / "agent/header.md").write_text("# Canonical Paper Title\n\n**Author:** E. Hubble\n", encoding="utf-8")
            meta = et._paper_metadata(P)
            self.assertEqual(meta["title"], "Canonical Paper Title")


if __name__ == "__main__":
    unittest.main()
