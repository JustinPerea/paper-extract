"""Offline unit tests for Track E single-query RAG/cost runner (no network or model charges)."""
import argparse
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import run_single_query as sq


class SingleQueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        for mod in (sq, sq.td, sq.tb):
            p = mock.patch.object(mod, "REPO", self.root)
            p.start()
            self.addCleanup(p.stop)

        out = self.root / "papers/p1/out"
        (out / "figures").mkdir(parents=True)
        (out / "tables").mkdir(parents=True)
        (out / "parts").mkdir(parents=True)
        (out / "paper.md").write_text("# Demo Paper\n\nFull text with big table 42.\n")
        (out / "paper.slim.md").write_text("# Demo Paper\n\nCompact view. [see parts/table01.md]\n")
        (out / "parts/table01.md").write_text("| Metric | Value |\n|---|---|\n| Score | 42 |\n")
        (out / "index.json").write_text(json.dumps({"files": {"paper.md": {"tokens": 20}, "paper.slim.md": {"tokens": 10}}}))
        (out / "figures/fig1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (out / "figures/fig1.json").write_text("{}\n")

        qa = self.root / "papers/p1/qa/frozen_heldout"
        qa.mkdir(parents=True)
        (qa / "questions.json").write_text(json.dumps([
            {"id": "h1", "category": "table", "question": "What is Score?", "answer": "42", "answer_type": "number"},
            {"id": "h2", "category": "prose", "question": "What is X?", "answer": "NOT FOUND", "answer_type": "text"},
        ]))

    def test_single_query_session_and_png_stripping(self):
        # Mock two OpenRouter turns: read_file -> submit_answer
        calls = []
        def fake_or_call(payload, api_key, retries=6):
            calls.append(payload)
            if len(calls) == 1:
                return {
                    "usage": {"prompt_tokens": 500, "completion_tokens": 40, "cost": 0.0001, "prompt_tokens_details": {"cached_tokens": 0}},
                    "choices": [{"message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "tc1",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": json.dumps({"path": "parts/table01.md"})},
                        }],
                    }}],
                }
            return {
                "usage": {"prompt_tokens": 620, "completion_tokens": 30, "cost": 0.00012, "prompt_tokens_details": {"cached_tokens": 400}},
                "choices": [{"message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "tc2",
                        "type": "function",
                        "function": {"name": "submit_answer", "arguments": json.dumps({"answer": "42", "where": "parts/table01.md", "confidence": "high"})},
                    }],
                }}],
            }

        with mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}), \
             mock.patch.object(sq.td, "_or_call", side_effect=fake_or_call):
            ans, tel = sq.answer_single_question(
                "p1", "slim",
                {"id": "h1", "category": "table", "question": "What is Score?", "answer_type": "number"},
                "mock/model", reasoning_effort="low",
            )
        self.assertEqual(ans, {"id": "h1", "answer": "42", "where": "parts/table01.md", "confidence": "high"})
        self.assertEqual(tel["num_turns"], 2)
        self.assertEqual(tel["input_tokens"], 1120)
        self.assertEqual(tel["cache_read_input_tokens"], 400)
        self.assertEqual(tel["uncached_input_tokens"], 720)
        self.assertEqual(tel["images_read"], 0)
        self.assertGreater(tel["bytes_read"], 0)
        # Ensure slim prompt never exposed fig1.png
        self.assertNotIn("fig1.png", calls[0]["messages"][1]["content"])

    def test_checkpoint_resume_and_budget_cap(self):
        # Pre-populate h1 checkpoint; run with tight budget cap so h2 triggers budget cleanly
        set_dir = self.root / "papers/p1/qa/single_query_t1/per_question/slim"
        set_dir.mkdir(parents=True)
        (set_dir / "h1.json").write_text(json.dumps({
            "answer": {"id": "h1", "answer": "42", "where": "parts/table01.md", "confidence": "high"},
            "telemetry": {"id": "h1", "total_cost_usd": 0.001, "input_tokens": 100, "output_tokens": 10, "num_turns": 1, "wall_ms": 500, "bytes_read": 50, "images_read": 0},
        }))
        called_ids = []
        def fake_answer(pid, cond, q, model, reasoning_effort="low", max_turns=16):
            called_ids.append(q["id"])
            return (
                {"id": q["id"], "answer": "NOT FOUND", "where": "none", "confidence": "high"},
                {"id": q["id"], "model": model, "total_cost_usd": 0.50, "input_tokens": 200, "output_tokens": 20, "num_turns": 2, "wall_ms": 800, "bytes_read": 80, "images_read": 0},
            )

        args = argparse.Namespace(
            model="mock/model", tag="t1", effort="low", papers=["p1"], conds=["slim"],
            workers=1, max_turns=8, budget_usd=0.25, limit_per_paper=0, force=False,
        )
        with mock.patch.object(sq, "answer_single_question", side_effect=fake_answer), \
             mock.patch.object(sq.tb, "_grade", return_value="| **all** | 2/2 |"), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "Budget cap"):
                sq.cmd_run(args)
        # h1 was skipped from checkpoint; only h2 ran
        self.assertEqual(called_ids, ["h2"])
        # Both answers were assembled into answers/slim.json and telemetry.json
        self.assertTrue((self.root / "papers/p1/qa/single_query_t1/answers/slim.json").exists())
        tel = json.loads((self.root / "papers/p1/qa/single_query_t1/telemetry.json").read_text())
        self.assertEqual(tel["slim"]["summary"]["n"], 2)
        self.assertAlmostEqual(tel["slim"]["summary"]["cost_usd"]["sum"], 0.501, places=4)

    def test_build_report_tables(self):
        base = self.root / "papers/p1/qa/single_query_demo"
        base.mkdir(parents=True)
        (base / "questions.json").write_text(json.dumps([
            {"id": "h1", "category": "table"},
            {"id": "h2", "category": "chart"},
        ]))
        (base / "results.json").write_text(json.dumps({
            "slim": [{"id": "h1", "verdict": "correct"}, {"id": "h2", "verdict": "correct"}],
            "full": [{"id": "h1", "verdict": "correct"}, {"id": "h2", "verdict": "wrong"}],
        }))
        (base / "telemetry.json").write_text(json.dumps({
            "slim": {"per_question": [
                {"id": "h1", "model": "mock/small", "input_tokens": 2000, "total_cost_usd": 0.001, "num_turns": 2, "wall_ms": 1000, "images_read": 0},
                {"id": "h2", "model": "mock/small", "input_tokens": 3000, "total_cost_usd": 0.002, "num_turns": 2, "wall_ms": 1200, "images_read": 0},
            ]},
            "full": {"per_question": [
                {"id": "h1", "model": "mock/small", "input_tokens": 10000, "total_cost_usd": 0.005, "num_turns": 4, "wall_ms": 2000, "images_read": 0},
                {"id": "h2", "model": "mock/small", "input_tokens": 12000, "total_cost_usd": 0.006, "num_turns": 6, "wall_ms": 3000, "images_read": 0},
            ]},
        }))
        md = sq.build_report(["demo"], papers=["p1"])
        self.assertIn("Category accuracy breakdown", md)
        self.assertIn("Per-paper single-query efficiency", md)
        self.assertIn("**2/2 (100.0%)**", md)
        self.assertIn("**1/2 (50.0%)**", md)


if __name__ == "__main__":
    unittest.main()
