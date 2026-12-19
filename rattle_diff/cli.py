"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from . import __version__
from .compare import compare
from .model import InputError
from .render import as_html, as_json, as_text, printable
from .sources import Git, local_pairs


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="rattle-diff", allow_abbrev=False,
        description="Review Rattle contract and trust changes. No build or proof is run.",
    )
    cli.add_argument("base", help="old file or directory, or base revision with --git")
    cli.add_argument("head", help="new file or directory, or head revision with --git")
    cli.add_argument("--git", action="store_true", help="compare two revisions already in a local repository")
    cli.add_argument("--repo", type=Path, help="Git repository (default: current directory)")
    cli.add_argument("--html", type=Path, metavar="FILE", help="write an offline interactive report")
    cli.add_argument("--json", type=Path, metavar="FILE", help="write machine-readable JSON, or - for stdout")
    cli.add_argument("--fail-on", choices=("never", "high", "review", "any"), default="never",
                     help="exit 1 at or above this level (default: never)")
    cli.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return cli


def write(path: Path, content: str) -> None:
    """Avoid partially written reports and following destination symlinks."""
    if path.is_symlink():
        raise InputError(f"refusing to write through a symlink: {path}")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8",
                                         newline="\n", delete=False) as handle:
            temp = Path(handle.name)
            handle.write(content)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    cli = parser()
    args = cli.parse_args(argv)
    if args.repo and not args.git:
        cli.error("--repo requires --git")
    json_stdout = args.json == Path("-")
    try:
        outputs = [p for p in (args.html, None if json_stdout else args.json) if p]
        if len(set(p.resolve() for p in outputs)) != len(outputs):
            raise InputError("choose distinct HTML and JSON files")
        if args.html and args.html.suffix.lower() not in {".html", ".htm"}:
            raise InputError("--html requires an .html or .htm filename")
        if args.json and not json_stdout and (args.json.suffix.lower() != ".json" or args.json.name == "antt-project.json"):
            raise InputError("--json requires a report .json filename or -")
        if args.git:
            git = Git(args.repo or Path.cwd())
            base, head = git.resolve(args.base), git.resolve(args.head)
            pairs = git.pairs(base, head)
        else:
            left, right = Path(args.base), Path(args.head)
            base, head = left.name or left.resolve().name, right.name or right.resolve().name
            if base == head:
                base, head = args.base, args.head
            pairs = local_pairs(left, right)
        with closing(pairs):
            report = compare(base, head, pairs)
        if args.html:
            write(args.html, as_html(report))
        if args.json and not json_stdout:
            write(args.json, as_json(report))
        sys.stdout.write(as_json(report) if json_stdout else as_text(report))
        return int(report.fails(args.fail_on))
    except (OSError, InputError, UnicodeError, RuntimeError) as exc:
        print(f"rattle-diff: {printable(str(exc))}", file=sys.stderr)
        return 2
