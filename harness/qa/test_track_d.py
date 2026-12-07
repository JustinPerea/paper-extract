"""Offline runner regressions, no network calls or model charges."""
import argparse
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import run_track_d as runner


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.patch = mock.patch.object(runner, "REPO", self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.src = self.root / "papers/p/qa/frozen_heldout"
        self.src.mkdir(parents=True)
        (self.src / "questions.json").write_text(json.dumps([{"id": "h1"}]))

    def test_subset_grading_keeps_all_saved_conditions(self):
        dst = self.root / "papers/p/qa/frozen_heldout_test/answers"
        dst.mkdir(parents=True)
        for cond in ("full", "baseline"):
            (dst / f"{cond}.json").write_text("[]")
        with mock.patch.object(runner, "_carry_frozen_reviews") as carry, \
             mock.patch.object(runner.tb, "_grade", return_value="graded") as grade:
            self.assertEqual(runner._grade_existing("p", "frozen_heldout_test"), "graded")
        carry.assert_called_once_with("p", "frozen_heldout_test", ["baseline", "full"])
        grade.assert_called_once_with("p", "frozen_heldout_test", ["baseline", "full"])

    def test_partial_cross_family_failure_is_not_success(self):
        args = argparse.Namespace(papers=["p"], conds=["baseline"], tag="test",
                                  force=False, workers=1, model="test", effort="medium")
        with mock.patch.object(runner, "_answer_openrouter", side_effect=RuntimeError("HTTP 402")), \
             mock.patch.object(runner, "_grade_existing", return_value="") as grade, \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "Incomplete evaluation"):
                runner.cmd_xfamily_eval(args)
        grade.assert_called_once_with("p", "frozen_heldout_test")

    def test_partial_parser_failure_is_not_success(self):
        args = argparse.Namespace(papers=["p"], conds=["docling"], force=False,
                                  workers=1, model="test")
        with mock.patch.object(runner, "_answer_claude", side_effect=RuntimeError("no credit")), \
             mock.patch.object(runner, "_grade_existing", return_value="") as grade, \
             contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "Incomplete evaluation"):
                runner.cmd_parsers_eval(args)
        grade.assert_called_once_with("p", "frozen_heldout")

    def test_text_only_bundles_exclude_figure_images(self):
        out = self.root / "papers/p/out"
        (out / "figures").mkdir(parents=True)
        (out / "tables").mkdir(parents=True)
        (out / "parts").mkdir(parents=True)
        (out / "paper.md").write_text("# paper\n")
        (out / "paper.slim.md").write_text("# slim\n")
        (out / "index.json").write_text("{}\n")
        (out / "figures/fig1.json").write_text("{}\n")
        (out / "figures/fig1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (out / "tables/table01.csv").write_text("a,b\n1,2\n")
        with mock.patch.object(runner.tb, "REPO", self.root):
            for cond in ("full", "slim"):
                dst = self.root / f"stage_{cond}"
                runner.tb._build_bundle("p", cond, dst, [{"id": "h1", "question": "q", "answer_type": "text"}])
                pngs = list(dst.rglob("*.png"))
                self.assertEqual(pngs, [], f"{cond} bundle must not include figure PNGs")
                self.assertTrue((dst / "figures/fig1.json").exists())


if __name__ == "__main__":
    unittest.main()
