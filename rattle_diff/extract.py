"""Extract explicit, source-level review facts. No expansion or name resolution."""

from __future__ import annotations

import ast
import io
import json
import textwrap
import tokenize
from collections import defaultdict
from pathlib import PurePosixPath

from . import lexer
from .model import InputError, Scan

MARKS = {"total", "never_panics", "partial", "unconfined", "dialect", "targets",
         "intrinsic", "system_call"}
BUILD_OPTIONS = {"proved", "unproved", "unproved_tests", "axioms", "logic", "processor"}


def _clean(text: str) -> str:
    """Dedent lines following a keyword without changing the first line."""
    head, sep, tail = text.partition("\n")
    return head + sep + textwrap.dedent(tail)


def _args(signature: tuple[str, ...]) -> tuple[str, ...] | None:
    """Only accept plain, monomorphic functions with <=3 byte arguments."""
    if (len(signature) < 6 or signature[0] != "fn" or signature[2] != "("
            or signature[-3:] != (")", "->", "u8")):
        return None
    args = signature[3:-3]
    names = []
    while args:
        if len(names) == 3 or len(args) < 3 or args[1:3] != (":", "u8"):
            return None
        if not args[0].isidentifier() or args[0] in {*names, "result", "_"}:
            return None
        names.append(args[0])
        if len(args) > 3 and args[3] != ",":
            return None
        args = args[4:]
    return tuple(names)


def _path(parent: str, member: str) -> str:
    return f"{parent}::{member}" if parent else member


class RattleFile:
    def __init__(self, source: str):
        self.source = source
        self.tokens, self.pairs = lexer.rattle(source)
        self.words = [tok.text for tok in self.tokens]
        self.openings = {closing: opening for opening, closing in self.pairs.items()}
        self.result = Scan()
        self.anonymous: dict[str, int] = defaultdict(int)

    def snippet(self, start: int, stop: int) -> str:
        return _clean(self.source[self.tokens[start].start:self.tokens[stop - 1].end])

    def fact(self, scope: str, kind: str, start: int, stop: int, label: str = "",
             tokens: tuple[str, ...] | None = None) -> None:
        self.result.add(scope or "crate", kind, label, self.tokens[start].line,
                        self.snippet(start, stop),
                        tokens if tokens is not None else tuple(self.words[start:stop]))

    def mark(self, scope: str, start: int, stop: int) -> None:
        index = start + (3 if self.words[start + 1] == "!" else 2)
        if index < stop - 1 and self.words[index] in MARKS:
            self.fact(scope, self.words[index], start, stop)

    def clause(self, scope: str, i: int) -> None:
        block = self.tokens[i]
        first = i - block.prefix
        kind = self.words[first]
        stop = i + 1
        content = block.inner or ()
        if kind == "prove":
            # An inline proof is a body detail, outside the interface.
            return
        if kind == "ghost" and block.prefix == 1:
            kind = "import"
        if kind == "ghost" and stop + 1 < len(self.tokens):
            second = self.tokens[stop + 1]
            if self.words[stop] == "=" and second.inner is not None:
                content += ("=",) + second.inner
                stop += 2
        if kind == "=":
            return  # ghost default, handled alongside its declaration
        rest = self.words[first + 1:i]
        if rest and rest[0] == "*":
            kind += "*"
            rest = rest[1:]
        label = " ".join(rest).rstrip(":=").strip()
        self.fact(scope, kind, first, stop, label, content)

    def boundary(self, start: int, end: int) -> int:
        """Find the first body or semicolon outside parameter and array groups."""
        i = start
        while i < end:
            word = self.words[i]
            if word == ";" or (word == "{" and self.words[i - 1] not in {"=", "<"}):
                break
            i = self.pairs.get(i, i) + 1
        return i

    def walk(self, i: int, end: int, parent: str = "", *, body: bool = False,
             foreign: str = "") -> None:
        attrs = []
        words, tokens, pairs = self.words, self.tokens, self.pairs
        while i < end:
            word = words[i]
            if word == "#" and i + 1 < end:
                inner = words[i + 1] == "!"
                opening = i + (2 if inner else 1)
                if opening < end and words[opening] == "[":
                    stop = pairs[opening] + 1
                    if inner:
                        self.mark(parent, i, stop)
                    else:
                        attrs.append((i, stop))
                    i = stop
                    continue
            if word in {"macro_rules", "macro"}:
                j = i + (2 if words[i + 1:i + 2] == ["!"] else 1)
                if j + 1 < end and words[j + 1] in {"(", "[", "{"}:
                    stop = pairs[j + 1] + 1
                    if any(t.inner is not None or t.text in MARKS for t in tokens[j + 1:stop]):
                        self.fact(_path(parent, words[j]), "macro", i, stop)
                    attrs.clear()
                    i = stop
                    continue
            if word == "!" and i + 1 in pairs:
                # An invocation's token tree is data. It is not a declaration.
                attrs.clear()
                i = pairs[i + 1] + 1
                continue
            if word == "extern" and i + 2 < end and words[i + 1].startswith('"') and words[i + 2] == "{":
                self.walk(i + 3, pairs[i + 2], parent, foreign=words[i + 1])
                i = pairs[i + 2] + 1
                attrs.clear()
                continue
            if word == "fn" and i + 1 < end and lexer.WORD.fullmatch(words[i + 1]):
                scope = _path(parent, words[i + 1])
                stop = self.boundary(i + 2, end)
                if stop == end:
                    raise InputError(f"incomplete declaration of {scope} on line {tokens[i].line}")
                for start, close in attrs:
                    self.mark(scope, start, close)
                attrs.clear()
                header_end = stop
                for j in range(i + 2, stop):
                    if tokens[j].inner is not None:
                        header_end = min(header_end, j - tokens[j].prefix)
                        self.clause(scope, j)
                sig = tuple(words[i:header_end])
                sig_start = i
                while sig_start > 0:
                    previous = words[sig_start - 1]
                    if previous in {"unsafe", "async", "asm", "const", "pub", "extern", "final"}:
                        sig_start -= 1
                    elif previous.startswith('"') and sig_start >= 2 and words[sig_start - 2] == "extern":
                        sig_start -= 2
                    elif previous == ")" and sig_start - 1 in self.openings:
                        opening = self.openings[sig_start - 1]
                        if not opening or words[opening - 1] != "pub":
                            break
                        sig_start = opening - 1
                    else:
                        break
                self.fact(scope, "signature", sig_start, header_end)
                self.result.byte_args[scope] = (
                    None if (scope in self.result.byte_args or foreign or
                             set(words[sig_start:i]) & {"async", "extern", "asm"}) else _args(sig)
                )
                abi = foreign or (words[i - 1] if i >= 2 and words[i - 2] == "extern" else "")
                if abi and abi != '"Rattle"':
                    self.fact(scope, "foreign", i, header_end, abi)
                if words[stop] == "{":
                    self.walk(stop + 1, pairs[stop], scope, body=True)
                i = pairs.get(stop, stop) + 1
                continue
            if word in {"mod", "struct", "trait", "enum", "impl"} and i + 1 < end:
                stop = self.boundary(i + 1, end)
                if stop < end:
                    name = words[i + 1]
                    if word == "impl":
                        name = " ".join(words[i:stop])
                    elif word == "trait":
                        name = "trait " + name
                    scope = _path(parent, name)
                    for start, close in attrs:
                        self.mark(scope, start, close)
                    attrs.clear()
                    if words[stop] == "{":
                        self.walk(stop + 1, pairs[stop], scope)
                    i = pairs.get(stop, stop) + 1
                    continue
            if tokens[i].inner is not None:
                scope = parent
                if body and words[i - tokens[i].prefix] not in {"ghost", "prove", "="}:
                    # Closure or async block. Number adjacent runs of clauses,
                    # independently of line numbers and edits to the body.
                    first = i - tokens[i].prefix
                    if not first or tokens[first - 1].inner is None:
                        self.anonymous[parent] += 1
                    scope = _path(parent, f"<block {self.anonymous[parent]}>")
                self.clause(scope, i)
            if i in pairs:
                self.walk(i + 1, pairs[i], parent, body=body, foreign=foreign)
                i = pairs[i] + 1
                continue
            if word == ";":
                attrs.clear()
            i += 1


def _antt(path: str, source: str) -> Scan:
    scan = Scan()
    tokens, _ = lexer.antt(source)
    if not tokens:
        return scan
    lines = source.split("\n")
    role = "specification" if "specs" in PurePosixPath(path).parts else "proof_source"
    name = PurePosixPath(path).stem
    # Preserve layout in standalone AnTT files. Their indentation is significant.
    logical = []
    last = 0
    for i, token in enumerate(tokens):
        word, line = token.text, token.line
        if last != line:
            text = lines[line - 1]
            logical.append("\n" + text[:len(text) - len(text.lstrip())])
            last = line
        logical.append(word)
        if word == "axiom" and i + 1 < len(tokens):
            j = i + 1
            if tokens[j].text == "pub" and j + 1 < len(tokens):
                j += 1
            ident = tokens[j].text
            scan.add(name, "axiom", ident, line, lines[line - 1].strip(), (ident,))
        elif ((word.startswith("?") and not word[1:].isdigit())
              or (word == "{" and i + 1 < len(tokens) and tokens[i + 1].text == "!")):
            scan.add(name, "hole", "", line, lines[line - 1].strip(), (word,))
    scan.add(name, role, "", 1, source, tuple(logical))
    return scan


def _project(source: str) -> Scan:
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise InputError("duplicate key in antt-project.json")
            result[key] = value
        return result

    project = json.loads(source, object_pairs_hook=unique)
    if not isinstance(project, dict):
        raise InputError("expected an AnTT project object")
    scan = Scan()
    for option in ("axioms", "native-extensions"):
        values = project.get(option, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise InputError(f"expected a list of names for {option}")
        for value in values:
            scan.add("AnTT project", option, value, 1, f"{option} = {value}", (value,))
    return scan


def _literal(token: tokenize.TokenInfo) -> str | None:
    if token.type != tokenize.STRING:
        return None
    try:
        # Only one string token. In particular, never evaluate calls or names.
        value = ast.literal_eval(token.string)
        return value if isinstance(value, str) else None
    except (ValueError, SyntaxError):
        return None


def _build(source: str) -> Scan:
    """Locate direct Starlark calls using Python's lexical subset, never exec."""
    result = Scan()
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
            tokenize.DEDENT, tokenize.ENDMARKER}
    tokens = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type not in skip:
            tokens.append(tok)
            if len(tokens) > lexer.MAX_TOKENS:
                raise InputError("too many tokens in build file")
    words = [t.string for t in tokens]
    i = 0
    while i + 1 < len(tokens):
        if not words[i].split(".")[-1].startswith("rattle_") or words[i + 1] != "(":
            i += 1
            continue
        rule = words[i]
        fields = {}
        start = i + 2
        depth = 0
        j = start
        while j < len(tokens):
            word = words[j]
            if depth == 0 and word in {",", ")"}:
                if start + 2 < j and words[start + 1] == "=":
                    fields[words[start]] = (start, j)
                if word == ")":
                    break
                start = j + 1
            elif word in {"(", "[", "{"}:
                depth += 1
            elif word in {")", "]", "}"}:
                depth -= 1
            j += 1
        if j == len(tokens):
            raise InputError(f"unclosed {rule} call on line {tokens[i].start[0]}")
        target = _literal(tokens[fields["name"][0] + 2]) if "name" in fields else None
        scope = ":" + (target or rule)
        for option, (left, right) in fields.items():
            if option not in BUILD_OPTIONS:
                continue
            values = tokens[left + 2:right]
            line = tokens[left].start[0]
            raw = " ".join(words[left + 2:right])
            if option in {"unproved", "unproved_tests", "axioms"} and raw.startswith("[") and raw.endswith("]"):
                names = [(_literal(t), t.start[0]) for t in values[1:-1] if t.string != ","]
                if all(name is not None for name, _ in names):
                    for name, lineno in names:
                        result.add(scope, option, name, lineno,
                                   f"{option} = [{json.dumps(name, ensure_ascii=False)}]", (name,))
                    continue
            result.add(scope, option, "", line, f"{option} = {raw}", tuple(t.string for t in values))
        i = j + 1
    return result


def extract(path: str, source: str) -> Scan:
    if "\x00" in source:
        raise InputError("binary data in source file")
    if path.endswith(".rt"):
        parsed = RattleFile(source)
        parsed.walk(0, len(parsed.tokens))
        # A custom logical import can change operators or the meaning of a
        # prelude name. Conservatively skip examples for the whole file.
        if any(f.kind == "import" for f in parsed.result.facts):
            parsed.result.byte_args.clear()
        return parsed.result
    if path.endswith(".antt"):
        return _antt(path, source)
    try:
        if path.endswith("antt-project.json"):
            return _project(source)
        return _build(source)
    except (SyntaxError, tokenize.TokenError, json.JSONDecodeError, RecursionError) as exc:
        raise InputError(str(exc)) from exc
