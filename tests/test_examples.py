import unittest
from pathlib import Path

from rattle_diff.compare import compare
from rattle_diff.examples import Predicate, Unsupported
from rattle_diff.lexer import antt
from rattle_diff.sources import Pair, local_pairs


def sample(old, new):
    return compare("v1", "v2", [Pair("a.rt", "a.rt", old, new)])


def predicate(text, names=("x", "result")):
    return Predicate(tuple(t.text for t in antt(text)[0]), names).test


class Examples(unittest.TestCase):
    def test_byte_clamp_has_the_expected_bitmap(self):
        root = Path(__file__).resolve().parents[1] / "examples"
        report = compare("before", "after", local_pairs(root / "before", root / "after"))
        self.assertEqual(report.summary, {"changes": 6, "high": 3, "review": 1, "note": 2, "examples": 2})
        demo = report.findings[0].example
        self.assertEqual(demo.inputs, {"x": 128, "lo": 0, "hi": 255})
        self.assertEqual(demo.result, 0)
        self.assertEqual(demo.before, "0" * 128 + "1" + "0" * 127)
        self.assertEqual(demo.after, "1" * 256)
        self.assertEqual(report.findings[1].example.kind, "excluded_input")
        self.assertFalse(report.json_dict()["analysis"]["proof_checked"])

    def test_preconditions_hold_on_both_sides(self):
        old = "fn f(x:u8)->u8 requires { x < 2 } ensures { result ≡ 1 } { 1 }"
        new = "fn f(x:u8)->u8 requires { 2 ≤ x } ensures { result < 2 } { 0 }"
        report = sample(old, new)
        self.assertEqual(report.summary["examples"], 1)
        self.assertEqual(report.findings[0].example.kind, "excluded_input")

    def test_remaining_clauses_still_constrain_the_result(self):
        old = "fn f(x:u8)->u8 ensures { result ≡ 1 } ensures { result < 2 } { 1 }"
        new = old.replace("ensures { result < 2 }", "")
        [row] = sample(old, new).findings
        self.assertIsNone(row.example)

    def test_unknown_names_disable_examples(self):
        for contract in ["specs.pos x", "unknown x", "x = result", "result ≡ impl x",
                         "result ≡ x+1", "result ≡ x / x", "result ≡ x / 0"]:
            a = "fn f(x:u8) -> u8 ensures { " + contract + " } { 1 }"
            b = a.replace(contract, "result ≤ 2")
            with self.subTest(contract=contract):
                [row] = sample(a, b).findings
                self.assertIsNone(row.example)
                self.assertEqual(row.severity, "review")

    def test_custom_import_disables_byte_examples(self):
        a = "ghost { from Foo use bar as cond }; fn f(x:u8)->u8 ensures { result ≡ x } { x }"
        b = a.replace("≡", "≤")
        [row] = sample(a, b).findings
        self.assertIsNone(row.example)

    def test_non_u8_and_io_are_outside_the_model(self):
        for src in ["fn f(x:u16)->u8", "fn f(x:u8)->u16", "fn f<T>(x:u8)->u8",
                    "async fn f(x:u8)->u8", "fn f(x:u8)->u8 requires io { io.old ≡ [] }"]:
            with self.subTest(signature=src):
                old = src + " ensures { result ≡ 0 } { 0 }"
                [row] = sample(old, old.replace("≡ 0", "≤ 1")).findings
                self.assertIsNone(row.example)

    def test_nested_conditional_and_native_comparisons(self):
        rule = predicate("result ≡ cond (ltb x 10) (x + 1) (cond (ltb 20 x) (x - 1) x)")
        for x in range(256):
            expected = x + 1 if x < 10 else x - 1 if x > 20 else x
            self.assertTrue(rule({"x": x, "result": expected}))
            self.assertFalse(rule({"x": x, "result": expected + 1}))

    def test_arithmetic_precedence_and_natural_subtraction(self):
        luma = predicate("result ≡ (77 * r + 150 * g + 29 * b + 128) / 256", ("r", "g", "b", "result"))
        self.assertTrue(luma({"r": 128, "g": 0, "b": 255, "result": 67}))
        self.assertTrue(predicate("result ≡ x - 200 + 1")({"x": 0, "result": 1}))
        self.assertTrue(predicate("result ≡ x / 64 * 85")({"x": 99, "result": 85}))
        self.assertTrue(predicate("result ≡ x + 3 * 5")({"x": 3, "result": 18}))

    def test_unsupported_syntax_is_never_evaluated(self):
        for text in ["result ≡ __import__(os)", "result ≡ x / (x + 1)",
                     "result ≡ cond (custom 1 x) 1 0", "x ≤ 10 ≤ result", "x × result",
                     "x -- comment", "result ≡ x /", "result ≡ ()"]:
            with self.subTest(source=text), self.assertRaises(Unsupported):
                predicate(text)

    def test_position_of_repeated_conditions(self):
        a = "fn check(x:u8)->u8 ensures { result ≡ x } ensures { result ≤ 4 } { x }"
        b = "fn check(x:u8)->u8 ensures { result ≤ 4 } { x }"
        [row] = sample(a, b).findings
        self.assertEqual(row.example.kind, "new_output")
        self.assertEqual(row.example.after, "1" * 5 + "0" * 251)
