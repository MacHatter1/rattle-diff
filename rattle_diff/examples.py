"""A tiny, deliberately incomplete interpreter for review examples.

No user expression is evaluated as Python. A witness only compares predicates.
There is no claim about which output either implementation actually returns.
"""

from __future__ import annotations

import itertools
import operator
from dataclasses import dataclass

from .model import Example, Fact

# precedence, input type, output type, operation
OPS = {
    "→": (1, bool, bool, lambda a, b: not a or b),
    "⊎": (2, bool, bool, operator.or_),
    "×": (3, bool, bool, operator.and_),
    "≡": (4, int, bool, operator.eq),
    "≤": (4, int, bool, operator.le),
    "<": (4, int, bool, operator.lt),
    "≥": (4, int, bool, operator.ge),
    ">": (4, int, bool, operator.gt),
    "+": (5, int, int, operator.add),
    "-": (5, int, int, lambda a, b: max(a - b, 0)),
    "*": (6, int, int, operator.mul),
    "/": (6, int, int, operator.floordiv),
}


class Unsupported(Exception):
    """The clause is outside the small modeled fragment."""


class Predicate:
    def __init__(self, tokens: tuple[str, ...], names: tuple[str, ...]):
        self.names, self.tokens, self.i = names, tokens, 0
        kind, self.test = self.expression(1)
        if self.i != len(tokens) or kind is not bool:
            raise Unsupported

    def take(self):
        if self.i == len(self.tokens):
            raise Unsupported
        self.i += 1
        return self.tokens[self.i - 1]

    def operand(self):
        # Applications bind more tightly than infix operators. A compound
        # operand must be parenthesized in the supported prelude fragment.
        if self.i < len(self.tokens) and self.tokens[self.i] == "cond":
            raise Unsupported
        kind, fn = self.expression(7)
        if kind is not int:
            raise Unsupported
        return fn

    def conditional(self):
        # These two names are part of the RattleGenerated.Prelude. Accept
        # exactly the indicated application shape, no arbitrary function calls.
        if (self.take(), self.take()) != ("(", "ltb"):
            raise Unsupported
        lower, upper = self.operand(), self.operand()
        if self.take() != ")":
            raise Unsupported
        yes, no = self.operand(), self.operand()
        return lambda env: yes(env) if lower(env) < upper(env) else no(env)

    def expression(self, minimum: int):
        token = self.take()
        if token == "(":
            kind, left = self.expression(1)
            if self.take() != ")":
                raise Unsupported
        elif token in self.names:
            kind, left = int, operator.itemgetter(token)
        elif token == "cond" and "ltb" not in self.names:
            kind, left = int, self.conditional()
        elif token.isascii() and token.isdigit() and len(token) <= 6:
            kind, left = int, lambda env, n=int(token): n
        elif token in {"⊤", "⊥"}:
            kind, left = bool, lambda env, ok=token == "⊤": ok
        else:
            raise Unsupported
        while self.i < len(self.tokens):
            op = OPS.get(self.tokens[self.i])
            if op is None or op[0] < minimum:
                break
            if self.tokens[self.i] == "/":
                denominator = self.tokens[self.i + 1:self.i + 2]
                if not denominator:
                    raise Unsupported
                divisor = denominator[0]
                if not (divisor.isascii() and divisor.isdigit() and len(divisor) <= 6 and int(divisor) > 0):
                    raise Unsupported
            self.i += 1
            precedence, arg, result, fn = op
            right_kind, right = self.expression(precedence + (precedence >= 4))
            if kind is not arg or right_kind is not arg:
                raise Unsupported
            kind, left = result, lambda env, a=left, b=right, f=fn: f(a(env), b(env))
        return kind, left


@dataclass
class Budget:
    """Bound the aggregate cost of the optional example search on large PRs."""
    remaining: int = 4_000_000

    def spend(self, count: int) -> bool:
        if count > self.remaining:
            return False
        self.remaining -= count
        return True


def _candidates(names, tokens):
    # Prefer useful boundary examples. Sample tuples, never infer equivalence
    # from the absence of an example.
    size = len(names)
    constants = [int(t) for t in tokens if t.isascii() and t.isdigit() and len(t) <= 3]
    boundaries = (n + d for n in constants for d in (-1, 0, 1))
    values = list(dict.fromkeys(n for n in (0, 255, 128, 1, 254, *boundaries) if 0 <= n <= 255))
    if size == 3:
        yield 128, 0, 255
    if size:
        yield from ((v,) * size for v in values)
        for base in (0, 1, 255):
            for v in values:
                if v != base:
                    for i in range(size):
                        yield (base,) * i + (v,) + (base,) * (size - i - 1)
    yield from itertools.product(values, repeat=size)


def illustrate(names: tuple[str, ...] | None, before: list[Fact], after: list[Fact],
               old: Fact | None, new: Fact | None, budget: Budget) -> Example | None:
    target = new or old
    if names is None or target is None or target.kind not in {"ensures", "requires"}:
        return None
    if target.kind == "ensures" and not old or target.kind == "requires" and not new:
        return None
    clauses = [f for f in before + after if f.kind not in {"signature", "total", "never_panics"}]
    if any(f.kind not in {"ensures", "requires"} or f.label == "io" for f in clauses):
        return None
    cost = sum(len(f.tokens) for f in clauses)
    if not 0 < cost <= 128:
        return None
    try:
        tests = {id(f): Predicate(f.tokens, names if f.kind == "requires" else (*names, "result")).test
                 for f in clauses}
    except Unsupported:
        return None

    def matches(facts, kind, env):
        return all(tests[id(f)](env) for f in facts if f.kind == kind)

    def outputs(facts, env):
        return "".join("1" if matches(facts, "ensures", {**env, "result": i}) else "0"
                       for i in range(256))

    tokens = (t for fact in clauses for t in fact.tokens)
    for values in itertools.islice(_candidates(names, tokens), 128):
        if not budget.spend(cost):
            return None
        env = dict(zip(names, values))
        if not matches(before, "requires", env):
            continue
        if target.kind == "requires":
            if not tests[id(new)](env):
                return Example("excluded_input", env)
            continue
        if not matches(after, "requires", env):
            continue
        if not budget.spend(cost * 256):
            return None
        current = outputs(after, env)
        for i, allowed in enumerate(current):
            if allowed == "1" and not tests[id(old)]({**env, "result": i}):
                return Example("new_output", env, i, outputs(before, env), current)
    return None
