"""Unit and adversarial tests for harness/qa/grade.py."""
import unittest

import grade


class QuantityTests(unittest.TestCase):
    def test_leading_qualifiers_and_units(self):
        self.assertEqual(grade.quantity("64.3K tokens"), 64300.0)
        self.assertEqual(grade.quantity("13.7M"), 13700000.0)
        self.assertEqual(grade.quantity("~108"), 108.0)
        self.assertEqual(grade.quantity("approx. 13.2%"), 13.2)
        self.assertEqual(grade.quantity("Approximately -9.156"), -9.156)
        self.assertEqual(grade.quantity("about 2.83 × 10^9"), 2.83e9)
        self.assertAlmostEqual(grade.quantity("10⁻³ yr"), 1e-3)
        self.assertEqual(grade.quantity("3.70 million JPY"), 3.7)
        self.assertEqual(grade.quantity("$42.5 USD"), 42.5)
        self.assertEqual(grade.quantity("15 ms"), 15.0)
        self.assertEqual(grade.quantity("3.2 GHz"), 3.2)
        self.assertEqual(grade.quantity("500 km/s"), 500.0)
        self.assertEqual(grade.quantity("1024 px"), 1024.0)
        self.assertEqual(grade.quantity("86% (85.7%)"), 86.0)


class AutoGradingTests(unittest.TestCase):
    def test_no_q42_hardcoded_tolerance_hack(self):
        # q42 with tolerance 0 must reject wrong numbers instead of using a 50,000 tolerance
        q_strict = {"id": "q42", "answer": "4", "answer_type": "number", "tolerance": 0, "accept": []}
        self.assertEqual(grade.auto(q_strict, "4"), "correct")
        self.assertEqual(grade.auto(q_strict, "500"), "wrong")
        # q42 with explicit tolerance 50000 in questions.json works properly
        q_million = {"id": "q42", "answer": "13.7M", "answer_type": "text", "tolerance": 50000, "accept": ["13.7 million", "13,700,000"]}
        self.assertEqual(grade.auto(q_million, "13.74M"), "correct")
        self.assertEqual(grade.auto(q_million, "13.8M"), "wrong")

    def test_numeric_accept_alternatives(self):
        q = {"id": "q22", "answer": "173", "answer_type": "number", "tolerance": 0, "accept": ["-173"]}
        self.assertEqual(grade.auto(q, "−173"), "correct")
        self.assertEqual(grade.auto(q, "90"), "wrong")

        q2 = {"id": "q34", "answer": "-9.15", "answer_type": "number", "tolerance": 0, "accept": ["-9.156"]}
        self.assertEqual(grade.auto(q2, "Approximately −9.156"), "correct")

        # No tolerance stacking onto accept[] alternatives
        q3 = {"id": "h8", "answer": "0.625", "answer_type": "number", "tolerance": 0.02, "accept": ["0.62", "0.63"]}
        self.assertEqual(grade.auto(q3, "0.6"), "wrong")
        self.assertEqual(grade.auto(q3, "0.62"), "correct")

        # No 100x bare-number false pass via pct/points accept[]
        q4 = {"id": "h2", "answer": "0.09", "answer_type": "number", "tolerance": 0.02, "accept": ["0.09", "9%"]}
        self.assertEqual(grade.auto(q4, "9"), "wrong")
        self.assertEqual(grade.auto(q4, "9%"), "correct")

    def test_parenthetical_clarifications_and_wrong_guesses(self):
        q = {"id": "h2", "answer": "31", "answer_type": "number", "tolerance": 1.5, "accept": ["31", "~31", "31%"]}
        self.assertEqual(grade.auto(q, "About 31% (read from Fig. 4 right)"), "correct")
        self.assertEqual(grade.auto(q, "About 26% (closest verified value is 26.07% in Table 2)"), "wrong")

        q_pp = {"id": "h23", "answer": "0.35", "answer_type": "number", "tolerance": 0.01, "accept": ["0.35", "35 points", "35%"]}
        self.assertEqual(grade.auto(q_pp, "35 percentage points (68% minus 33%)"), "correct")

    def test_word_boundary_and_hedging_guards(self):
        # Word boundary prevents 'cat' matching 'category' or 'concatenation'
        q_cat = {"id": "t1", "answer": "cat", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_cat, "category"), "review")
        self.assertEqual(grade.auto(q_cat, "concatenation"), "review")
        self.assertEqual(grade.auto(q_cat, "cat (class with 73.4 AP)"), "correct")

        # Negation and contradictory multi-value hedging must NOT auto-grade as correct
        q_net = {"id": "h3", "answer": "trial-17", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_net, "not trial-17"), "review")
        self.assertEqual(grade.auto(q_net, "either trial-17 or trial-26"), "review")
        self.assertEqual(grade.auto(q_net, "trial-17 (ends lower than trial-26)"), "correct")

        # Gold mentioned only as a foil inside a parenthetical must NOT auto-grade as correct
        q_best = {"id": "h5", "answer": "Group of 12", "answer_type": "text", "accept": ["Group-of-12"]}
        self.assertEqual(grade.auto(q_best, "Control (outperforms Group of 12 on day six)"), "review")
        self.assertEqual(grade.auto(q_best, "Group of 12 (win rate ~0.682)"), "correct")

        # Foil inside parenthetical for formula/fraction must NOT auto-grade as correct
        q_exp = {"id": "q33", "answer": "-17/3", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_exp, "-17/5 (overall; -17/3 inside the bracket)"), "review")

        # Non-word-boundary numeric prefix must NOT match text answer
        q_ver = {"id": "t2", "answer": "v1.2", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_ver, "v1.25"), "review")

    def test_math_compact_and_list_colon_prefixes(self):
        q_math = {"id": "h16", "answer": "1/(|X|A)", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_math, "1 / (|X| A)"), "correct")

        q_bar = {"id": "h14", "answer": "−W_start / W", "answer_type": "text", "accept": []}
        self.assertEqual(grade.auto(q_bar, "-(W_{start})/W"), "correct")

        q_list = {"id": "h10", "answer": "Time to harvest; Rainfall before harvest", "answer_type": "list", "accept": []}
        self.assertEqual(
            grade.auto(q_list, 'Horizontal-axis label: "Time to harvest"; peak label: "Rainfall before harvest"'),
            "correct",
        )
        self.assertEqual(grade.auto(q_list, "Time to harvest; Soil Acidity"), "review")

    def test_multipart_direction_guard(self):
        q_dir = {
            "id": "h6",
            "question": "What is the error rate of trial B, and is it above or below trial A?",
            "answer": "9",
            "answer_type": "number",
            "tolerance": 1.0,
            "accept": ["9", "~9", "about 9, above trial A"],
        }
        self.assertEqual(grade.auto(q_dir, "9 (above trial A)"), "correct")
        self.assertEqual(grade.auto(q_dir, "9 (below trial A)"), "wrong")


if __name__ == "__main__":
    unittest.main()
