"""Match source-level changes; prioritize edits that deserve human scrutiny."""

from __future__ import annotations

import itertools
from collections import defaultdict, deque
from dataclasses import replace
from typing import Iterable

from .examples import Budget, illustrate
from .extract import extract
from .model import SEVERITIES, Fact, Finding, InputError, Location, Report, Scan
from .sources import Pair

# Each entry describes what a reviewer should check, independent of the diff.
GUIDES = {
    "ensures": ("Return condition", "Check which outputs callers can rely on when the function returns."),
    "requires": ("Caller condition", "Check every caller against the new input requirements."),
    "ensures*": ("Memory guarantee", "Review the raw memory returned to the caller."),
    "requires*": ("Memory requirement", "Review the raw memory the caller has to supply."),
    "always": ("IO invariant", "Check what must hold after every system call."),
    "canceled": ("Cancellation guarantee", "Check what remains true when the future is dropped."),
    "total_if": ("Termination condition", "Check which inputs require the function to finish."),
    "panics_only_if": ("Panic condition", "Review the cases in which the function may panic."),
    "spec": ("Explicit specification", "Inspect all effects, constraints and clauses referenced here."),
    "ghost": ("Ghost declaration", "Review the type invariant, model or logical parameter."),
    "for": ("Lifetime condition", "Inspect the assumptions made for each lifetime."),
    "import": ("Logical import", "Check whether any contract name now refers to a different definition."),
    "signature": ("Function signature", "Revisit how the types and arguments map to the unchanged or revised clauses."),
    "foreign": ("Foreign interface", "Review the underlying implementation separately. A foreign contract can be an assumption."),
    "total": ("Totality mark", "Check termination and panic behavior, including any crate defaults."),
    "never_panics": ("Panic freedom mark", "Check whether panic freedom still follows from other clauses or defaults."),
    "partial": ("Partial mark", "This mark can override a default totality requirement."),
    "unconfined": ("Unconfined IO mark", "Review permission to perform IO or exit."),
    "dialect": ("Dialect", "Check the default contracts, panic behavior and IO rules for this module."),
    "targets": ("Target selection", "Review architecture and pointer-width assumptions."),
    "intrinsic": ("Compiler intrinsic", "Review the primitive and its trusted semantics."),
    "system_call": ("System call", "Review the kernel interface and environmental assumptions."),
    "macro": ("Macro template", "Review generated contracts manually. The scanner does not expand macros."),
    "proved": ("Proof setting", "False skips proofs for this target and dependencies in this build."),
    "unproved": ("Proof exclusion", "Review which modules may be omitted from the theorem."),
    "unproved_tests": ("Test proof exclusion", "Review which test modules can skip checking."),
    "logic": ("Logic dependency", "Inspect the imported library and its declared assumptions."),
    "processor": ("Processor setting", "Check hardware-specific assumptions in assembly code."),
    "axioms": ("Allowed axiom", "Check why the build or project allows this assumption and which proofs may use it."),
    "native-extensions": ("Native extension", "Review the native code that the checker may trust."),
    "axiom": ("Axiom declaration", "Review the statement and how it enters the trusted assumptions."),
    "hole": ("AnTT hole", "Finish the term and run the checker without allowing holes."),
    "specification": ("Specification source", "Review the changed AnTT file. An unchanged clause may refer to a changed definition."),
    "proof_source": ("AnTT source", "Review this logical source and rerun the relevant checks."),
}

GUARANTEES = {"ensures", "ensures*", "always", "canceled", "total", "never_panics"}
TRUST = {"foreign", "unconfined", "partial", "unproved", "unproved_tests", "axiom",
         "axioms", "native-extensions", "hole", "intrinsic", "system_call"}


def _priority(kind: str, change: str, new: Fact | None) -> str:
    if kind in GUARANTEES:
        return {"removed": "high", "changed": "review", "added": "note"}[change]
    if kind in TRUST:
        return "note" if change == "removed" else "high"
    if kind == "proved":
        if not new or new.tokens == ("True",):
            return "note"
        return "high" if new.tokens == ("False",) else "review"
    return "review"


def _differences(left: list[Fact], right: list[Fact]):
    """Cancel exact matches first, then pair unmatched occurrences in order."""
    indexes = defaultdict(deque)
    for i, fact in enumerate(right):
        indexes[fact.tokens].append(i)
    remaining = []
    matched = set()
    for fact in left:
        if indexes[fact.tokens]:
            matched.add(indexes[fact.tokens].popleft())
        else:
            remaining.append(fact)
    yield from itertools.zip_longest(remaining, (f for i, f in enumerate(right) if i not in matched))


def _excerpt(old: Fact | None, new: Fact | None) -> tuple[Fact | None, Fact | None]:
    """First changed region only. Keep huge AnTT files out of the report."""
    a = old.text.splitlines() if old else []
    b = new.text.splitlines() if new else []
    pos = 0
    while pos < min(len(a), len(b)) and a[pos] == b[pos]:
        pos += 1

    def cut(fact, lines):
        if fact is None:
            return None
        start = max(0, pos - 2)
        while start < pos and start < len(lines) and not lines[start].strip():
            start += 1
        end = min(len(lines), pos + 6)
        text = "\n".join(lines[start:end])
        if end < len(lines):
            text += "\n…"
        return replace(fact, line=start + 1, text=text)

    return cut(old, a), cut(new, b)


def _location(path: str, fact: Fact | None) -> Location | None:
    if not fact:
        return None
    text = fact.text
    if len(text) > 4096:
        text = text[:4096] + "\n… [excerpt shortened]"
    return Location(path, fact.line, text)


def _partition(scan: Scan):
    groups, scopes = defaultdict(list), defaultdict(list)
    for fact in scan.facts:
        groups[fact.key].append(fact)
        scopes[fact.scope].append(fact)
    return groups, scopes


def _changes(pair: Pair, left: Scan, right: Scan, budget: Budget):
    prev, prev_scopes = _partition(left)
    curr, curr_scopes = _partition(right)
    for scope, kind, label in sorted(prev.keys() | curr.keys()):
        key = (scope, kind, label)
        if kind == "signature":
            if not prev[key] or not curr[key]:
                continue
            if all(f.kind == "signature" for f in prev_scopes[scope] + curr_scopes[scope]):
                continue
        for old, new in _differences(prev[key], curr[key]):
            if kind == "proved" and (old is None or new is None) and (old or new).tokens == ("True",):
                continue  # Explicit True is also the default.
            change = "added" if not old else "removed" if not new else "changed"
            priority = _priority(kind, change, new)
            title, detail = GUIDES.get(kind, ("Contract clause", "Check the revised conditions."))
            title += " " + change
            if kind == "proved" and new and new.tokens == ("False",):
                title = "Proof checks disabled"
            if kind == "ensures" and label == "io":
                title = "IO guarantee " + change
                detail = "Check the permitted system calls on return."
            if kind in {"specification", "proof_source"}:
                old, new = _excerpt(old, new)
            example = None
            if kind in {"requires", "ensures"} and left.byte_args.get(scope) == right.byte_args.get(scope):
                example = illustrate(left.byte_args.get(scope), prev_scopes[scope],
                                     curr_scopes[scope], old, new, budget)
            if example:
                priority = "high"
                if example.kind == "new_output":
                    detail = "The revised clauses allow a return value the earlier clauses excluded."
                else:
                    detail = "An input accepted by the earlier caller conditions now fails a requirement."
            yield Finding(priority, kind, change, scope, label, title, detail,
                          _location(pair.before_path, old), _location(pair.after_path, new), example)


def _read(path: str, source: str | None) -> Scan:
    if source is None:
        return Scan()
    try:
        return extract(path, source)
    except (InputError, RecursionError) as exc:
        raise InputError(f"{path}: {exc}") from exc


def compare(base: str, head: str, pairs: Iterable[Pair]) -> Report:
    findings = []
    scanned, size = 0, 0
    budget = Budget()
    for pair in pairs:
        if pair.before == pair.after:
            continue
        scanned += 1
        left = _read(pair.before_path, pair.before)
        right = _read(pair.after_path, pair.after)
        for row in _changes(pair, left, right, budget):
            size += len(row.scope) + len(row.label) + sum(len(loc.path) + len(loc.text)
                                                         for loc in (row.before, row.after) if loc)
            if len(findings) >= 5000 or size > 12_000_000:
                raise InputError("report too large. Compare a smaller set of sources.")
            findings.append(row)
    findings.sort(key=lambda f: (SEVERITIES.index(f.severity), not f.example,
                                 f.location.path, f.location.line, f.kind, f.label))
    return Report(base, head, scanned, findings)
