"""Composite action entry point. Run with -I -S -B using trusted action code."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from contextlib import closing
from pathlib import Path

# Never import Python packages from the pull request checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rattle_diff.cli import write
from rattle_diff.compare import compare
from rattle_diff.model import InputError
from rattle_diff.render import as_html, as_json
from rattle_diff.sources import Git


def main() -> int:
    base = os.environ.get("RATTLE_DIFF_BASE", "")
    head = os.environ.get("RATTLE_DIFF_HEAD", "")
    threshold = os.environ.get("RATTLE_DIFF_FAIL_ON", "never")
    if not all(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", rev) for rev in (base, head)):
        print("::error::Twinspot requires full lowercase commit IDs for base and head.")
        return 2
    if threshold not in {"never", "high", "review", "any"}:
        print("::error::Choose never, high, review or any for fail-on.")
        return 2
    try:
        git = Git(Path(os.environ["GITHUB_WORKSPACE"]))
        if git.resolve(base) != base or git.resolve(head) != head:
            raise InputError("expected commit objects")
        with closing(git.pairs(base, head)) as pairs:
            report = compare(base, head, pairs)
        folder = Path(tempfile.mkdtemp(prefix="rattle-diff-", dir=os.environ["RUNNER_TEMP"])).resolve()
        if "\n" in str(folder) or "\r" in str(folder):
            raise InputError("invalid runner directory")
        html_path = folder / "rattle-diff.html"
        json_path = folder / "rattle-diff.json"
        write(html_path, as_html(report))
        write(json_path, as_json(report))
        counts = report.summary
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            for key, value in {**counts, "html": html_path, "json": json_path}.items():
                print(f"{key}={value}", file=output)
        # The summary and workflow commands use only fixed text, validated SHAs
        # and counts. File names and program text stay in the report artifacts.
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print("### Twinspot\n", file=summary)
            print(f"\x60{base[:10]}\x60 → \x60{head[:10]}\x60 · {report.scanned} changed files inspected\n", file=summary)
            print("| Changes | High | Review | Notes | Examples |", file=summary)
            print("|---:|---:|---:|---:|---:|", file=summary)
            print(f"| {counts['changes']} | {counts['high']} | {counts['review']} | "
                  f"{counts['note']} | {counts['examples']} |\n", file=summary)
            print("Source comparison only. No program or proof was run.\n", file=summary)
    except (OSError, KeyError, InputError, RuntimeError, UnicodeError):
        print("::error::Twinspot could not inspect the sources. Fetch both commits and check the CLI locally.")
        return 2
    print(f"Twinspot found {counts['changes']} changes, including {counts['high']} high priority.")
    if report.fails(threshold):
        print(f"::error::Twinspot found changes at the configured threshold ({threshold}).")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
