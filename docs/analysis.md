# Reading a Rattle Diff report

The scanner reads still-uncompiled text from each side. The [Rattle reference](https://github.com/anthropics/rattle/blob/main/rattle/docs/REFERENCE.md) defines what a contract, build option or proof means in the language. The checked-in examples are scanner fixtures, including a deliberate regression. They have no verified build attached.

## Matching edits

1. Pair directories by relative file name. Two specific files may have different names. Git mode reads the two commit trees and their changed blobs, ignoring the index and working tree. File moves in a tree appear as removal plus addition.
2. Tokenize changed sources. Rattle comments, including nested block comments, are skipped. Strings, byte literals, character literals, raw strings and lifetimes keep their own boundaries. In embedded AnTT, the scanner recognizes `--`, nested `{- -}`, quoted names, bytes and strings. Spaces matter inside AnTT names. For example, `x+y` is a different token sequence from `x + y`.
3. Match clauses by enclosing module, trait or implementation, function name, clause type and optional clause name. Identical token sequences cancel first. Remaining occurrences of a repeated clause are paired in order. Independent clause reordering is quiet. Moving a clause to another function is visible.
4. For a changed contract, compare the old and new source. Attempt a concrete byte example only for the narrow subset below. Preserve the structural finding whenever the example search is unavailable or inconclusive.

## Coverage

| Source | What the report can show |
| --- | --- |
| `.rt` | Explicit `requires`, `ensures`, starred and named forms, `always io`, `ghost`, `spec`, `total_if`, `panics_only_if`, `canceled`, lifetime clauses and contract marks such as `#[total]`, `#[partial]`, `#[never_panics]` and `#[unconfined]`. |
| `.rt` declarations | Ghost imports, methods, trait declarations, module defaults, dialect and target marks, foreign declarations, changes to the signature of a matched contracted function and some macro templates. Anonymous blocks are numbered within each function. |
| `BUILD` and `BUILD.bazel` | Direct `rattle_*` calls and their `proved`, `unproved`, `unproved_tests`, `axioms`, `processor` and `logic` arguments. Literal exclusion and axiom lists are compared entry by entry. `proved = True` is the default. |
| `.antt` | Changed specification or proof source, the first changed region, named axioms, `?` holes and probes. Standalone files retain line breaks and indentation for layout. |
| `antt-project.json` | Changes to the allowed `axioms` and `native-extensions` lists. |

**High** includes removed guarantees, a newly disabled proof check, new trust assumptions, exclusions, proof holes and examples of a newly accepted output or excluded caller.

**Review** includes changed clauses without a concrete example, new caller requirements, changed signatures and AnTT source edits.

**Note** includes additional guarantees and removal of explicit assumptions. Review priority records the direction of the textual edit. An inherited rule or independent condition may preserve the original behavior.

## Byte examples

The interpreter handles plain functions with zero to three `u8` arguments and a `u8` result. Both versions must have the same argument names in order. It uses only written `requires` and `ensures` predicates. The scanner declines examples for custom logical imports, ghost parameters, IO, other clauses, unsupported operators and expressions outside the narrow fragment.

The supported syntax follows the [Rattle prelude](https://github.com/anthropics/rattle/blob/main/rattle/logic/generated/src/Prelude.antt), [native natural arithmetic](https://github.com/anthropics/rattle/blob/main/antt/crates/antt-native/modules/Nat.antt), [Boolean comparison](https://github.com/anthropics/rattle/blob/main/antt/lib/native/src/Bool.antt) and [conditional](https://github.com/anthropics/rattle/blob/main/antt/lib/src/Bool.antt).

- Values include decimal natural literals up to six digits, byte arguments, `result`, parentheses and the prelude form `cond (ltb a b) yes no`. Nested expressions in function arguments need parentheses.
- Arithmetic uses mathematical natural numbers. Subtraction stops at zero. Division rounds down and only accepts a positive literal divisor. Multiplication and division bind more tightly than addition and subtraction.
- Predicates use `≡`, `≤`, `<`, `≥`, `>`, `⊤`, `⊥`, conjunction `×`, disjunction `⊎` and implication `→`.
- The deterministic search tries up to 128 input tuples including boundaries and neighbors of constants. At a displayed output example it compares every possible byte result against all modeled postconditions. Both sets of preconditions accept the displayed inputs.
- An excluded caller example satisfies every modeled earlier requirement and fails the revised requirement. It says nothing about whether the codebase actually contains such a call.
- Each candidate function is limited to 128 tokens across its clauses. A shared work budget limits the total search in a report. Lack of an example is inconclusive. Use `--fail-on review` or `--fail-on any` to require review of structural changes regardless of model coverage.

A concrete example describes the **written predicates**. It cannot show whether a program reaches a state, returns a particular byte, compiles or has a valid proof. The model assumes ordinary prelude definitions. It does not resolve imports, global names, substitutions or dependencies.

## JSON

`--json -` emits one schema-versioned object. The same data is embedded in the HTML file. Reports contain excerpts from both revisions and should be handled like their source code.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`. |
| `analysis` | Source-comparison mode, bounded byte example model and explicit `program_executed: false`, `proof_checked: false` flags. |
| `base`, `head` | Input labels or full resolved commit IDs. |
| `scanned` | Number of changed, supported file pairs inspected. |
| `summary` | Counts for `changes`, `high`, `review`, `note` and `examples`. |
| `findings[]` | Each finding includes severity, kind, change, scope, label, title, detail, before, after and example. |
| `before`, `after` on a finding | Path, one-based line and excerpt. A missing side is null. |
| `example` | Null, or a `new_output` or `excluded_input` record with an input mapping. For outputs, `result` is one newly permitted value. The `before` and `after` strings have one bit per result, from 0 through 255. A 1 means the modeled clauses accept it. |

## Limits

This is a lexical review tool. It skips body-only changes, Rust `.rs` files, shell flags, Bazel wrappers, submodules and generated code. It does not run macros, infer inherited contracts or evaluate Starlark. An indirect build option can change its meaning without changing its spelling. A complex signature, a macro, a change in indentation inside a clause or a name that shadows a language keyword can confuse structural matching. The tool cannot validate full syntax. Use the actual compiler and checker separately on trusted sources.

Directory mode ignores `.git` and avoids directory symlinks. Changed file symlinks and malformed input encountered by the scanner produce exit 2. Inputs must be UTF-8. Limits include 4 MiB per file, 64 MiB combined changed sources per tree comparison, 50,000 supported files on either side, 5,000 findings, 256 levels of Rattle nesting and token limits on large files. Git tree listings are capped at 64 MiB each. Text excerpts are capped at 4,096 characters. Full AnTT diffs belong in your normal source review.
