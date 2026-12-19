"""Tokenize Rattle and its embedded AnTT. Neither language is evaluated.

AnTT's identifier boundaries are quite different from Rust's. In particular
"x+y" can be a single name, so stripping spaces would hide real changes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import InputError

CLAUSES = {"requires", "ensures", "always", "panics_only_if", "total_if", "spec", "canceled"}
RAW = re.compile(r'(?:b|c)?r(#{0,255})"')
WORD = re.compile(r"(?:r#)?\w+")
CHAR = re.compile(r"'(?:[^'\\\n]|\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]+\}|.))'")
ANTT_NAME = re.compile(r'[^\s(){}⦃⦄.;,@"«»]+')
MAX_TOKENS = 200_000


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    line: int
    start: int
    end: int
    # An AnTT block is one atomic Rattle token. Prefix counts the preceding
    # tokens which introduce the block, e.g. "ensures * bytes".
    inner: tuple[str, ...] | None = None
    prefix: int = 0


def quoted(source: str, start: int, closing: str = '"') -> int:
    index = start + 1
    while index < len(source):
        if source[index] == closing:
            return index + 1
        index += 2 if source[index] == "\\" else 1
    raise InputError(f"unterminated literal on line {source.count(chr(10), 0, start) + 1}")


def block_comment(source: str, start: int, opener: str, closer: str) -> int:
    depth, pos = 1, start + 2
    while pos < len(source):
        if source.startswith(opener, pos):
            depth += 1
            pos += 2
        elif source.startswith(closer, pos):
            depth -= 1
            pos += 2
            if depth == 0:
                return pos
        else:
            pos += 1
    raise InputError(f"unterminated comment on line {source.count(chr(10), 0, start) + 1}")


def antt(source: str, start: int = 0, line: int = 1, *, embedded: bool = False) -> tuple[list[Token], int]:
    """Return source tokens and, when embedded, the end of the closing brace."""
    result = []
    pos, depth = start, 0
    while pos < len(source):
        char = source[pos]
        keep = True
        if char.isspace():
            line += char == "\n"
            pos += 1
            continue
        if source.startswith("--", pos):
            end = source.find("\n", pos)
            end = len(source) if end < 0 else end
            keep = False
        elif source.startswith("{-", pos):
            end = block_comment(source, pos, "{-", "-}")
            keep = False
        elif source.startswith("b'", pos) and (byte := CHAR.match(source, pos + 1)):
            end = byte.end()
        elif char in {'"', "«"}:
            end = quoted(source, pos, "»" if char == "«" else '"')
        elif char == "{" or char == "}":
            if char == "}" and depth == 0:
                if embedded:
                    return result, pos + 1
                raise InputError(f"unmatched AnTT closing brace on line {line}")
            depth += 1 if char == "{" else -1
            end = pos + 1
        elif match := ANTT_NAME.match(source, pos):
            end = match.end()
        else:
            end = pos + 1
        if keep:
            result.append(Token(source[pos:end], line, pos, end))
            if len(result) > (MAX_TOKENS if embedded else 700_000):
                raise InputError("too many tokens in AnTT source")
        line += source.count("\n", pos, end)
        pos = end
    if embedded or depth:
        raise InputError(f"unclosed AnTT block at end of line {line}")
    return result, pos


def prefix_size(tokens: list[Token]) -> int:
    """Recognize clause, ghost, and inline proof prefixes before a brace."""
    if not tokens:
        return 0
    last = tokens[-1].text
    if len(tokens) >= 3 and tokens[-3].text == "ghost" and last in {":", "="}:
        return 3
    if len(tokens) >= 2:
        prev = tokens[-2].text
        if prev == "for" and last.startswith("'"):
            return 2
        if prev == "prove" and last == "!":
            return 2
        if last == "=" and tokens[-2].inner is not None:
            return 1
    if last == "ghost":
        return 1
    index = len(tokens) - 1
    if last not in CLAUSES and last != "*" and WORD.fullmatch(last):
        index -= 1
    if index >= 0 and tokens[index].text == "*":
        index -= 1
    if index < 0 or tokens[index].text not in CLAUSES:
        return 0
    # Expressions like 'if spec { ... }' can use clause words as identifiers.
    if index and tokens[index - 1].text in {"if", "while", "match", ".", "=", "::", "->", ":", "mod", "struct", "trait", "enum"}:
        return 0
    return len(tokens) - index


def rattle(source: str) -> tuple[list[Token], dict[int, int]]:
    result: list[Token] = []
    pairs: dict[int, int] = {}
    stack: list[int] = []
    closing = {")": "(", "]": "[", "}": "{"}
    pos, line, count = 0, 1, 0
    while pos < len(source):
        char = source[pos]
        if char.isspace():
            line += char == "\n"
            pos += 1
            continue
        if source.startswith("//", pos):
            pos = source.find("\n", pos)
            if pos < 0:
                break
            continue
        if source.startswith("/*", pos):
            end = block_comment(source, pos, "/*", "*/")
            line += source.count("\n", pos, end)
            pos = end
            continue
        inner, prefix = None, 0
        if char == "{" and (prefix := prefix_size(result)):
            content, end = antt(source, pos + 1, line, embedded=True)
            inner = tuple(t.text for t in content)
            count += len(content)
        elif char == '"':
            end = quoted(source, pos)
        elif char == "'":
            # A character has a trailing quote. A lifetime does not.
            char_match = CHAR.match(source, pos)
            lifetime = WORD.match(source, pos + 1)
            end = char_match.end() if char_match else lifetime.end() if lifetime else pos + 1
        elif char in "rbc" and (raw := RAW.match(source, pos)):
            marker = '"' + raw.group(1)
            stop = source.find(marker, raw.end())
            if stop == -1:
                raise InputError(f"unterminated raw string on line {line}")
            end = stop + len(marker)
        elif word := WORD.match(source, pos):
            end = word.end()
        elif source[pos:pos + 2] in {"->", "::", "=>"}:
            end = pos + 2
        else:
            end = pos + 1
            if char in "([{":
                stack.append(len(result))
                if len(stack) > 256:
                    raise InputError("more than 256 nested delimiters")
            elif char in closing:
                if not stack or result[stack[-1]].text != closing[char]:
                    raise InputError(f"unmatched {char!r} on line {line}")
                opening = stack.pop()
                pairs[opening] = len(result)
        result.append(Token(source[pos:end], line, pos, end, inner, prefix))
        count += 1
        if count > MAX_TOKENS:
            raise InputError("too many tokens in Rattle source")
        line += source.count("\n", pos, end)
        pos = end
    if stack:
        token = result[stack[-1]]
        raise InputError(f"unclosed {token.text!r} on line {token.line}")
    return result, pairs
