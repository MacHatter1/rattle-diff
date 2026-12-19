"""Local CLI, Git, HTML escaping and composite action integration."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rattle_diff.cli import main
from rattle_diff.compare import compare
from rattle_diff.render import as_html, as_text
from rattle_diff.sources import Pair

ROOT = Path(__file__).resolve().parents[1]
OLD = "pub fn limit(x:u8)->u8 ensures { result ≡ x } { x }"
NEW = "pub fn limit(x:u8)->u8 ensures { result ≤ x } { 0 }"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = main(list(map(str, args)))
    return result, out.getvalue(), err.getvalue()


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="rattle diff ")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.left = self.path / "left side"
        self.right = self.path / "right side"
        self.left.mkdir()
        self.right.mkdir()
        self.before = self.left / "test case.rt"
        self.after = self.right / "test case.rt"
        self.before.write_text(OLD, encoding="utf-8")
        self.after.write_text(NEW, encoding="utf-8")

    def test_explicit_files_with_different_names(self):
        new = self.after.rename(self.right / "renamed.rt")
        status, output, errors = run(self.before, new, "--json", "-")
        self.assertEqual((status, errors), (0, ""))
        [finding] = json.loads(output)["findings"]
        self.assertEqual(finding["before"]["path"], "test case.rt")
        self.assertEqual(finding["after"]["path"], "renamed.rt")

    def test_all_report_formats_even_on_threshold_failure(self):
        html = self.path / "my report.html"
        data = self.path / "my report.json"
        status, output, errors = run(self.left, self.right, "--html", html, "--json", data, "--fail-on", "high")
        self.assertEqual(status, 1)
        self.assertEqual(errors, "")
        self.assertIn("Example:", output)
        self.assertEqual(json.loads(data.read_text())["summary"]["examples"], 1)
        self.assertIn("Contract review", html.read_text())

    def test_thresholds_and_empty_views(self):
        self.before.write_text("fn x() {}", encoding="utf8")
        self.after.write_text("#[total] fn x() {}", encoding="utf8")
        self.assertEqual(run(self.left, self.right, "--fail-on", "high")[0], 0)
        self.assertEqual(run(self.left, self.right, "--fail-on", "review")[0], 0)
        self.assertEqual(run(self.left, self.right, "--fail-on", "any")[0], 1)
        self.assertIn("No tracked changes", run(self.left, self.left)[1])

    def test_deletions_and_additions_are_explicit(self):
        self.after.rename(self.right / "renamed.rt")
        status, output, _ = run(self.left, self.right, "--json", "-")
        data = json.loads(output)
        self.assertEqual(status, 0)
        self.assertEqual(data["scanned"], 2)
        self.assertEqual({r["change"] for r in data["findings"]}, {"removed", "added"})

    def test_malformed_missing_and_empty_sources_exit_two(self):
        self.after.write_bytes(b"\x00\xff")
        self.assertEqual(run(self.left, self.right)[0], 2)
        self.assertEqual(run(self.left, self.after)[0], 2)
        self.assertEqual(run(self.left / "missing", self.after)[0], 2)
        self.before.unlink()
        self.after.unlink()
        self.assertEqual(run(self.left, self.right)[0], 2)

    def test_output_path_guard(self):
        self.assertEqual(run(self.left, self.right, "--json", self.after)[0], 2)
        self.assertEqual(run(self.left, self.right, "--html", self.before)[0], 2)
        self.assertEqual(self.after.read_text(), NEW)
        self.assertEqual(self.before.read_text(), OLD)

    @unittest.skipIf(sys.platform == "win32", "Windows symlinks require additional privileges")
    def test_symlinks_are_not_followed(self):
        unsafe = self.left / "shortcut.rt"
        unsafe.symlink_to(self.after)
        self.assertEqual(run(self.left, self.right)[0], 2)
        self.assertEqual(run(self.before, unsafe)[0], 2)
        output = self.path / "out.html"
        output.symlink_to(self.before)
        self.assertEqual(run(self.before, self.after, "--html", output)[0], 2)
        self.assertEqual(self.before.read_text(), OLD)

    def test_serialized_html_is_inert_and_hashes_match(self):
        text = '</script><script>alert("x")</script>'
        source = 'fn x() ensures { "one" } {}'
        edited = source.replace("one", text.replace('"', "'"))
        report = compare("before", "after", [Pair("old.rt", text + ".rt", source, edited)])
        page = as_html(report)
        self.assertNotIn(text, page)
        self.assertEqual(page.count("</script>"), 2)
        payload = re.search('<script type="application/json" id="data">(.*?)</script>', page, re.S)[1]
        self.assertEqual(json.loads(payload), report.json_dict())
        for tag in ("script", "style"):
            asset = re.search(f"<{tag}>(.*?)</{tag}>", page, re.S)[1]
            digest = base64.b64encode(hashlib.sha256(asset.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", page)

    def test_text_escapes_terminal_and_direction_controls(self):
        report = compare("before", "after", [Pair("x.rt", "\x1b[2J\u202e.rt", OLD, NEW)])
        self.assertNotIn("\x1b", as_text(report))
        self.assertNotIn("\u202e", as_text(report))


@unittest.skipUnless(shutil.which("git"), "Git is required for the revision and action tests")
class Revisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="rattle diff fixture ")
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name)
        cls.repo = cls.path / "untrusted checkout"
        cls.repo.mkdir()
        cls.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                       GIT_AUTHOR_NAME="Local test", GIT_AUTHOR_EMAIL="local@example.invalid",
                       GIT_COMMITTER_NAME="Local test", GIT_COMMITTER_EMAIL="local@example.invalid")
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            cls.env.pop(key, None)
        git = lambda *args: subprocess.check_output(["git", "-C", str(cls.repo), *args],
                                                   text=True, env=cls.env).strip()
        git("init", "-q", "--initial-branch=sample-revisions")
        name = "::warning::file name.rt" if os.name != "nt" else "file name.rt"
        source = cls.repo / name
        source.write_text(OLD, encoding="utf-8")
        git("add", "--all")
        git("commit", "-qm", "Initial clause")
        cls.base = git("rev-parse", "HEAD")
        source.write_text(NEW, encoding="utf-8")
        (cls.repo / "rattle_diff.py").write_text('raise RuntimeError("must never run")\n')
        git("add", "--all")
        git("commit", "-qm", "Change the contract")
        cls.head = git("rev-parse", "HEAD")
        source.write_text("uncommitted content", encoding="utf-8")
        cls.action_dir = cls.path / "trusted action"
        shutil.copytree(ROOT / "rattle_diff", cls.action_dir / "rattle_diff")
        shutil.copytree(ROOT / "scripts", cls.action_dir / "scripts")

    def test_committed_files_only_with_space_in_repo_path(self):
        status, out, err = run("--git", "HEAD~1", "HEAD", "--repo", self.repo, "--json", "-")
        self.assertEqual((status, err), (0, ""))
        report = json.loads(out)
        self.assertEqual(report["base"], self.base)
        self.assertEqual(report["head"], self.head)
        [row] = report["findings"]
        self.assertEqual(row["after"]["text"], "ensures { result ≤ x }")

    def test_unknown_revision(self):
        self.assertEqual(run("--git", "nonexistent-branch", "HEAD", "--repo", self.repo)[0], 2)

    def run_action(self, base, threshold):
        out = self.path / "action outputs"
        summary = self.path / "action summary"
        out.write_text("")
        summary.write_text("")
        env = dict(self.env, RATTLE_DIFF_BASE=base, RATTLE_DIFF_HEAD=self.head,
                   RATTLE_DIFF_FAIL_ON=threshold, GITHUB_OUTPUT=str(out),
                   RUNNER_TEMP=str(self.path), GITHUB_STEP_SUMMARY=str(summary),
                   GITHUB_WORKSPACE=str(self.repo), GITHUB_ACTION_PATH=str(self.action_dir),
                   PYTHONPATH=str(self.repo))
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", self.action_dir / "scripts/action.py"],
                              cwd=self.repo, env=env, text=True, capture_output=True, check=False)
        return proc, dict(line.split("=", 1) for line in out.read_text().splitlines()), summary.read_text()

    def test_action_artifacts_and_sanitized_summary(self):
        for threshold, status in [("never", 0), ("high", 1)]:
            proc, outputs, summary = self.run_action(self.base, threshold)
            self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
            self.assertEqual(outputs["high"], "1")
            self.assertEqual(outputs["examples"], "1")
            self.assertEqual(json.loads(Path(outputs["json"]).read_text())["summary"]["high"], 1)
            self.assertTrue(Path(outputs["html"]).is_file())
            self.assertNotIn("::warning::", summary + proc.stdout)
            self.assertIn("No program or proof was run", summary)

    def test_action_rejects_non_sha_or_unexpected_threshold(self):
        for base, threshold in [("HEAD", "never"), ("::warning::test", "never"), (self.base, "oops")]:
            proc, outputs, summary = self.run_action(base, threshold)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(outputs, {})
            self.assertEqual(summary, "")
            self.assertNotIn("::warning::", proc.stdout)
