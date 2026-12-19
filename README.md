# <img src="docs/icon.svg" width="42" alt=""> Twinspot · Rattle Diff

**See which outputs a pull request just made legal.**

Compare two [Rattle](https://github.com/anthropics/rattle) files, directories or Git commits. Review the changed clauses, inspect build assumptions and try concrete values in an offline report.

**[Explore a contract change ↗](https://machatter1.github.io/rattle-diff/demo.html)** &nbsp;·&nbsp; [Use the GitHub Action](docs/github-action.md) &nbsp;·&nbsp; [Analysis limits](docs/analysis.md)

[![A clamp edit allows a new output in the interactive comparison](docs/demo.gif)](https://machatter1.github.io/rattle-diff/demo.html)

In the [sample change](examples/after/src/lib.rt), the old contract requires a pixel with value 128 to stay at 128 when the bounds are 0 and 255. The revision allows **any byte**. Move the result slider to 128, then to 0, and watch which conditions accept it.

[Download the self-contained demo](demo.html?raw=1) and open it in any modern browser.

## Try it locally

From this directory, with Python 3.10 or newer, run the following command. It needs no third-party Python packages or Rattle toolchain.

```sh
python3 -m rattle_diff examples/before examples/after --html report.html
```

Open `report.html` in a browser. It includes the change list, a priority filter, search, individual review notes, JSON export and a printable view of all findings. Nothing is uploaded.

To install the `rattle-diff` command, use a virtual environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/rattle-diff examples/before/src/lib.rt examples/after/src/lib.rt
```

## Review a branch

Use two commits already present in the target repository. The command reads Git objects directly and leaves your working tree alone.

```sh
rattle-diff --git main HEAD --repo /path/to/repo --html report.html --json report.json
```

To review only your branch's changes, use its merge base as the first revision.

```sh
rattle-diff --git "$(git merge-base main HEAD)" HEAD --fail-on high
```

| Option | Effect |
| --- | --- |
| `--git` | Interpret the two arguments as Git revisions. Paths are the default. |
| `--repo DIR` | Select a Git repository. Defaults to the current directory. |
| `--html FILE` | Write a single offline report. |
| `--json FILE` | Write structured output. Use `-` to send only JSON to stdout. |
| `--fail-on never` | Report only. This is the default. |
| `--fail-on high` | Fail on high-priority changes. |
| `--fail-on review` | Fail on high and review priorities. |
| `--fail-on any` | Fail on any tracked change, including notes. |

Exit **0** means the chosen policy passed. Exit **1** means the scan completed and reached the policy threshold. Exit **2** means the inputs or command prevented a complete scan. Reports are written before a policy failure. Each output path replaces any previous file at that location.

## What to look for

- **Changed guarantees.** Named and anonymous `requires` and `ensures` clauses, memory and IO clauses, cancellation, totality, panic conditions, ghost fields and explicit specifications.
- **A different trust boundary.** New foreign interfaces, proof exclusions, disabled checks, allowed axioms, native extensions and AnTT holes.
- **Concrete examples.** Where supported, the tool finds input values excluded by the new caller conditions or return values accepted only after an edit.
- **Related definitions.** Edits to AnTT files can change what an unchanged clause means. The report includes the first changed region for review.

This is a source comparison. It does not execute either revision, verify a proof or establish an implementation bug. Priority labels guide review. A clean report says nothing about code outside the [documented coverage](docs/analysis.md).

## Contribute

Run the dependency-free suite with Git available. The revision tests create and remove their own temporary repository.

```sh
python3 -m unittest discover -s tests -v
python3 -m rattle_diff examples/before examples/after --html demo.html
```

For optional compatibility checks against a local [upstream checkout](https://github.com/anthropics/rattle), run `python3 scripts/check_upstream.py /path/to/rattle`. Add `--all` to scan the upstream language tree. These checks measure source handling, without building the upstream toolchain.

When adding syntax, include a small pair of sources, the expected report and a case where the same text in a comment or string must be ignored.

Rattle Diff is an independent community project under the [MIT license](LICENSE). Anthropic publishes Rattle as an unaudited research preview.

---

[Three-step tour](https://machatter1.github.io/rattle-arcade/guide/#diff/1) · [Rattle Field Guide](https://machatter1.github.io/rattle-arcade/guide/) · [Related project · Hognose (Rattle Arcade)](https://github.com/MacHatter1/rattle-arcade)
