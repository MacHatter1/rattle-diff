"""All fixtures here are small, standalone scanner inputs, not verified crates."""

import unittest

from rattle_diff.compare import compare
from rattle_diff.extract import extract
from rattle_diff.model import InputError
from rattle_diff.sources import Pair


def changed(a, b, file="src/lib.rt"):
    return compare("base", "head", [Pair(file, file, a, b)]).findings


class RattleTests(unittest.TestCase):
    def test_body_strings_chars_raw_literals_lifetimes_and_comments(self):
        previous = r'''
        /* pub fn fake() ensures { */ // fake
        /* /* nested */ fn wrong() { */
        fn read<'a>(s: &'a str) -> &'a str
            ensures { result.now ≡ s.now }
        {
            let a = "quoted \" } ensures { f }";
            let b = br###" // " fn add() ensures { x } "###;
            let c = b'}';
            let d = '\'';
            let e = '\u{7d}';
            s
        }'''
        new = previous.replace("fake", "abandoned").replace("add()", "sub()").replace("f }", "g }")
        self.assertEqual(changed(previous, new), [])
        facts = extract("x.rt", previous).facts
        self.assertEqual([(f.scope, f.kind) for f in facts], [("read", "ensures"), ("read", "signature")])

    def test_nested_antt_records_strings_bytes_escaped_names_and_comments(self):
        old = '''
        #[total]
        pub fn choose() -> u8
          ensures value {
            record { x = "}" ; y = b'}' ; z = «brace}» }
            {- }} {- nest -} -}
            -- }}}
            ≡ red
          }
        { 0 }'''
        new = old.replace("red", "blue")
        [f] = changed(old, new)
        self.assertEqual((f.scope, f.kind, f.label, f.after.line), ("choose", "ensures", "value", 4))
        self.assertIn("blue", f.after.text)
        self.assertEqual(changed(old, old.replace("nest", "ignored")), [])

    def test_whitespace_and_comments_outside_and_inside_conditions(self):
        old = "fn f(x:u8)->u8 requires { x < 4 } ensures { result ≡ x + 1 } { x+1 }"
        new = """
        fn f( x : u8 ) -> u8 /* comment */
           requires { x  <  4 }
           ensures {
             result  ≡  x  +  1   -- ignored
           }
        { x }"""
        self.assertFalse(changed(old, new))
        [row] = changed(old, old.replace("x + 1", "x+1"))
        self.assertEqual(row.kind, "ensures")
        self.assertIsNone(row.example)

    def test_reorder_named_and_repeated_clauses(self):
        a = "fn f() ensures a { A } ensures { P } ensures { Q } ensures { Q } {}"
        b = "fn f() ensures { Q } ensures { P } ensures a { A } ensures { Q } {}"
        self.assertFalse(changed(a, b))
        [row] = changed(a, b.replace("ensures { Q }", "", 1))
        self.assertEqual((row.kind, row.change, row.before.text), ("ensures", "removed", "ensures { Q }"))

    def test_named_and_starred_io_clauses(self):
        text = '''
        pub unsafe fn share(p:*mut u8)
            requires* bytes { ref p }
            ensures* bytes { owned p }
            always io { safe io.log }
            ensures io { done io.new }
            panics_only_if { ⊥ }
            total_if { ⊤ }
            spec { λ run. limited_to limit this-clauses run }
        {}'''
        facts = extract("x.rt", text).facts
        self.assertEqual([(f.kind, f.label) for f in facts[:-1]], [
            ("requires*", "bytes"), ("ensures*", "bytes"), ("always", "io"),
            ("ensures", "io"), ("panics_only_if", ""), ("total_if", ""), ("spec", "")
        ])
        self.assertEqual(facts[-1].text, "pub unsafe fn share(p:*mut u8)")

    def test_same_name_in_modules_traits_and_impls(self):
        base = """
        trait A { fn get(&self) -> u8 ensures { result ≡ 1 }; }
        impl A for X { fn get(&self) -> u8 ensures { result ≡ 2 } { 2 } }
        mod inner {
          impl<T> Y<T> where T: A { fn get(&self) -> u8 ensures { result ≡ 3 } { 3 } }
        }"""
        [row] = changed(base, base.replace("≡ 3", "≡ 4"))
        self.assertIn("inner::impl", row.scope)
        self.assertTrue(row.scope.endswith("::get"))
        self.assertIn("≡ 3", row.before.text)

    def test_ghost_model_field_import_and_default(self):
        src = """
        ghost { from module.A use value };
        pub struct X { x:u8, ghost positive: { 0 < x } }
        pub trait Level { ghost top: { ℕ } = { 8 }; }
        impl Level for X { ghost top = { 8 }; }
        """
        rows = changed(src, src.replace("0 < x", "1 < x").replace("8", "9").replace("module.A", "module.B"))
        self.assertEqual([r.kind for r in rows], ["import", "ghost", "ghost", "ghost"])
        self.assertEqual(rows[2].scope, "trait Level")
        self.assertEqual(rows[3].scope, "impl Level for X")

    def test_closure_and_async_bodies_do_not_merge_with_outer_function(self):
        src = """
        fn f() -> u8 ensures { result ≡ 0 } {
            let inc = |x: u8| -> u8 requires { x < 9 } ensures { result ≡ x + 1 } { x + 1 };
            run(async move ensures { result ≡ 1 } { 1 });
            0
        }"""
        rows = changed(src, src.replace("≡ x + 1", "≡ x + 2").replace("≡ 1", "≡ 2"))
        self.assertEqual([r.scope for r in rows], ["f::<block 1>", "f::<block 2>"])

    def test_macro_template_review_without_fake_extracted_function(self):
        src = "macro_rules! make { () => { fn gen() ensures { result ≡ 1 } { 1 } } }"
        [row] = changed(src, src.replace("≡ 1", "≡ 2"))
        self.assertEqual((row.scope, row.kind), ("make", "macro"))
        self.assertFalse(changed('log!(fn x() ensures { a });', 'log!(fn x() ensures { b });'))

    def test_foreign_interface_declared_once(self):
        src = 'extern "C" { fn write(buf: *const u8); }'
        [row] = changed("", src)
        self.assertEqual((row.kind, row.scope, row.severity), ("foreign", "write", "high"))
        self.assertFalse(changed("", src.replace('"C"', '"Rattle"')))

    def test_invalid_source_is_never_a_clean_scan(self):
        for invalid in ["fn x() ensures { missing", 'fn f() { "oops }', "/*",
                        "fn f() {", "fn f(", "fn f() { r##\"unterminated }"]:
            with self.subTest(invalid=invalid), self.assertRaises(InputError):
                changed("", invalid)

    def test_signature_requires_a_tracked_interface(self):
        self.assertFalse(changed("fn a(x:u8){}", "fn a(x:u16){}"))
        [row] = changed("pub fn a(x:u8) requires { x < 3 }{}",
                        "pub async fn a(x:u8) requires { x < 3 }{}")
        self.assertEqual(row.kind, "signature")

    def test_canceled_and_default_marks(self):
        src = "#![total]\n#[never_panics]\nasync fn send() canceled { safe } {}"
        rows = changed(src, "#![dialect(Rust)]\n#[partial]\nasync fn send() {}")
        self.assertCountEqual([f.kind for f in rows], ["total", "dialect", "partial", "never_panics", "canceled"])
        self.assertTrue(all(row.severity == "high" for row in rows if row.kind != "dialect"))


class TrustTests(unittest.TestCase):
    def test_build_change_and_literals(self):
        old = '''# rattle_library(name="fake", proved=False)
        '''
        old += 'rattle_library(name="m", proved=True, unproved=["old"])'
        new = '''
rattle_library(
    name = "m",
    axioms = ["Prim.Axiom.lem", "Prim.Axiom.ac"],
    proved = False,   # deliberately unproved
    unproved = ["old", "added"],
    unproved_tests = ["stress"],
    deps = select({"//conditions:default": ["@rattle//library/std"]}),
)
'''
        rows = changed(old, new, "BUILD.bazel")
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(f.severity == "high" for f in rows))
        proved = next(r for r in rows if r.kind == "proved")
        self.assertEqual(proved.before.text, "proved = True")
        self.assertEqual(proved.after.text, "proved = False")
        self.assertEqual(proved.scope, ":m")

    def test_build_handles_direct_dynamic_options_without_execution(self):
        a = 'rattle_binary(name="job", proved=choose("yes", False))'
        b = 'rattle_binary(name="job", proved=choose("no",False))'
        [row] = changed(a, b, "BUILD")
        self.assertEqual(row.severity, "review")
        self.assertFalse(changed('rattle_library(name="a")', 'rattle_library(name="a", proved=True)', "BUILD"))

    def test_non_rattle_rule_ignored(self):
        self.assertFalse(changed("", 'cc_library(name="a",unproved=["b"])', "BUILD"))

    def test_project_settings_checked_without_duplicate_keys(self):
        rows = changed("{}", '{"axioms":["A"],"native-extensions":["nat"]}', "antt-project.json")
        self.assertEqual({f.kind for f in rows}, {"axioms", "native-extensions"})
        with self.assertRaises(InputError):
            changed("{}", '{"axioms":["A"],"axioms":[]}', "antt-project.json")

    def test_antt_holes_axioms_and_probe(self):
        content = """-- axiom pub bad : Goal
axiom pub accepted : Goal
foo = ?name
bar = ?
probe = {! guess !}
auto = ?12
other = get_elem?
s = "?bad"
"""
        rows = changed("", content, "proofs/A.antt")
        self.assertEqual(sum(r.kind == "hole" for r in rows), 3)
        self.assertEqual(sum(r.kind == "axiom" for r in rows), 1)
        self.assertEqual(sum(r.kind == "proof_source" for r in rows), 1)

    def test_antt_preserves_layout_and_ignores_comments(self):
        a = "abbrev x : ℕ\nx = 0 -- a\n"
        self.assertFalse(changed(a, a.replace("-- a", "-- b"), "specs/Lib.antt"))
        [row] = changed(a, a.replace("x = 0", "  x = 0"), "specs/Lib.antt")
        self.assertEqual(row.kind, "specification")

    def test_untrusted_json_and_incomplete_build(self):
        for path, src in [("antt-project.json", "[]"), ("BUILD", "rattle_binary(")]:
            with self.assertRaises(InputError):
                changed("", src, path)
