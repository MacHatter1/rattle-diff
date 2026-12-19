"""Opt-in compatibility check against a trusted checkout of anthropics/rattle."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rattle_diff.compare import compare
from rattle_diff.extract import extract
from rattle_diff.model import InputError
from rattle_diff.sources import Pair, supported


def check_files(root: Path) -> None:
    def facts(name):
        return extract(name, (root / name).read_text(encoding="utf8")).facts

    file = "tests/programs/by_hand/clauses/src/lib.rt"
    original = (root / file).read_text(encoding="utf8")
    clauses = [f for f in facts(file) if f.kind != "signature"]
    kinds = {f.kind for f in clauses}
    expected = {"requires", "ensures", "ghost", "total_if", "panics_only_if", "canceled",
                "always", "requires*", "ensures*", "spec"}
    if not expected <= kinds:
        raise SystemExit(f"Missing upstream clause forms: {sorted(expected - kinds)}")
    for fact in clauses:
        # The upstream sample uses a complete single line for each clause.
        lines = original.splitlines(keepends=True)
        if lines[fact.line - 1].strip() != fact.text:
            raise SystemExit(f"Unexpected source span in {file}:{fact.line}")
        lines[fact.line - 1] = "\n"
        pair = Pair(file, file, original, "".join(lines))
        rows = compare("base", "removed", [pair]).findings
        if not any((r.kind, r.label, r.change) == (fact.kind, fact.label, "removed") for r in rows):
            raise SystemExit(f"Deletion missed in {file}:{fact.line}")
    print(f"Found {len(clauses)} clause deletions across {len(kinds)} upstream forms.")
    probes = [
        ("tests/prover/imports/src/lib.rt", "ghost", "Small", "is_small"),
        ("tests/programs/cancel/src/main.rt", "canceled", "take_ticket", ""),
        ("tests/programs/blocks/src/main.rt", "ensures", "main::<block 1>", ""),
        ("tests/prover/axioms/BUILD.bazel", "axioms", ":logic", "Postulates.digit"),
        ("tests/prover/axioms/postulates/src/Lib.antt", "axiom", "Lib", "digit"),
    ]
    for name, kind, scope, label in probes:
        if (kind, scope, label) not in {(f.kind, f.scope, f.label) for f in facts(name)}:
            raise SystemExit(f"Missing {kind} in {name} at {scope}")
    print(f"Found all {len(probes)} additional source markers.")


def corpus(root: Path) -> None:
    # Both fixtures intentionally contain unterminated blocks.
    invalid = {"tests/errors/syntax.rt", "tests/errors/tests/unread_text.rt"}
    rejected = set()
    counts = Counter()
    for path in root.rglob("*"):
        if path.is_symlink() or not supported(path.name) or not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        try:
            extract(name, path.read_text(encoding="utf8"))
        except InputError as exc:
            if name not in invalid:
                raise SystemExit(f"Unexpected scan failure: {name}: {exc}") from exc
            rejected.add(name)
        else:
            counts[path.suffix or path.name] += 1
    if rejected != invalid:
        raise SystemExit(f"Expected both deliberate syntax errors, found {sorted(rejected)}")
    print(f"Scanner accepted {sum(counts.values())} regular files ({dict(counts)}).")
    print("Rejected both malformed fixtures. This exercise checks parsing, not proof validity.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="root of the upstream repository")
    parser.add_argument("--all", action="store_true", help="also scan all supported regular files")
    args = parser.parse_args()
    language = args.checkout / "rattle"
    check_files(language)
    if args.all:
        corpus(language)
