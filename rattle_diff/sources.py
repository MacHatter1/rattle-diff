"""Read local files or committed blobs without checking out or running the project."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .model import InputError

MAX_FILE = 4 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
MAX_FILES = 50_000
OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")


@dataclass
class Pair:
    before_path: str
    after_path: str
    before: str | None
    after: str | None


def supported(path: str) -> bool:
    return path.endswith((".rt", ".antt")) or path.split("/")[-1] in {
        "BUILD", "BUILD.bazel", "antt-project.json"
    }


def _decode(blob: bytes | None, path: str) -> str | None:
    if blob is None:
        return None
    try:
        return blob.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeError as exc:
        raise InputError(f"{path}: source must be UTF-8") from exc


def _paths(root: Path) -> dict[str, Path]:
    paths = {}

    def error(exc):
        raise exc

    for directory, subdirs, names in os.walk(root, onerror=error, followlinks=False):
        if ".git" in subdirs:
            subdirs.remove(".git")
        for name in names:
            if supported(name):
                path = Path(directory) / name
                key = path.relative_to(root).as_posix()
                try:
                    key.encode("utf-8")
                except UnicodeError as exc:
                    raise InputError("source filenames must be UTF-8") from exc
                paths[key] = path
                if len(paths) > MAX_FILES:
                    raise InputError("too many source files")
    return paths


def _read(path: Path | None) -> bytes | None:
    if path is None:
        return None
    if not stat.S_ISREG(path.lstat().st_mode):
        raise InputError(f"{path}: expected a regular file, not a symlink or device")
    with path.open("rb") as handle:
        data = handle.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise InputError(f"{path}: exceeds the 4 MiB file limit")
    return data


def local_pairs(base: Path, head: Path) -> Iterator[Pair]:
    if base.is_symlink() or head.is_symlink():
        raise InputError("pass regular files or directories instead of symlinks")
    if not base.exists() or not head.exists():
        raise InputError(f"path does not exist: {base if not base.exists() else head}")
    if not base.is_dir() and not head.is_dir():
        if not supported(base.name) or not supported(head.name):
            raise InputError("expected .rt, .antt, BUILD, BUILD.bazel or antt-project.json")
        if (base.name.endswith((".rt", ".antt")) and base.suffix != head.suffix
                or base.name == "antt-project.json" and head.name != base.name
                or base.name in {"BUILD", "BUILD.bazel"} and head.name not in {"BUILD", "BUILD.bazel"}):
            raise InputError("pass files of the same type")
        yield Pair(base.name, head.name, _decode(_read(base), base.name), _decode(_read(head), head.name))
        return
    if not (base.is_dir() and head.is_dir()):
        raise InputError("pass two files or two directories")
    left, right = _paths(base), _paths(head)
    if not left and not right:
        raise InputError("no supported source files found in either directory")
    total = 0
    for key in sorted(left.keys() | right.keys()):
        if (key in left and key in right and left[key].is_symlink() and right[key].is_symlink()
                and os.readlink(left[key]) == os.readlink(right[key])):
            continue  # Compare the link itself. Never dereference it.
        old, new = _read(left.get(key)), _read(right.get(key))
        if old == new:
            continue
        total += len(old or b"") + len(new or b"")
        if total > MAX_TOTAL:
            raise InputError("changed sources exceed 64 MiB")
        yield Pair(key, key, _decode(old, key), _decode(new, key))


class Git:
    def __init__(self, directory: Path):
        self.directory = directory
        self.env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                        GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")

    def command(self, *args: str):
        return ["git", "--no-pager", "-C", str(self.directory), *args]

    def read(self, *args: str, limit: int = 1024) -> bytes:
        with subprocess.Popen(self.command(*args), env=self.env, stdout=subprocess.PIPE,
                              stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            assert proc.stdout
            output = proc.stdout.read(limit + 1)
            if len(output) > limit:
                proc.kill()
                raise InputError("Git metadata exceeded its size limit")
            if proc.wait() != 0:
                raise InputError(f"git {args[0]} failed. Check the repository and fetch both revisions.")
            return output

    def resolve(self, revision: str) -> str:
        oid = self.read("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").strip()
        if not OID.fullmatch(oid):
            raise InputError("Git did not return a single commit")
        return oid.decode("ascii")

    def tree(self, commit: str) -> dict[str, tuple[bytes, bytes]]:
        data = self.read("ls-tree", "-r", "-z", "--full-tree", commit, limit=MAX_TOTAL)
        files = {}
        for row in data.split(b"\0"):
            if not row:
                continue
            meta, name = row.split(b"\t", 1)
            path = name.decode("utf-8", "surrogateescape")
            mode, kind, oid = meta.split()
            if kind != b"blob" or not supported(path):
                continue
            try:
                path.encode("utf-8")
            except UnicodeError as exc:
                raise InputError("Git source filenames must be UTF-8") from exc
            if not OID.fullmatch(oid):
                raise InputError("unexpected Git blob id")
            files[path] = mode, oid
            if len(files) > MAX_FILES:
                raise InputError("too many source files")
        return files

    def pairs(self, base: str, head: str) -> Iterator[Pair]:
        left, right = self.tree(base), self.tree(head)
        if not left and not right:
            raise InputError("no supported source files found in either revision")
        total = 0
        with subprocess.Popen(self.command("cat-file", "--batch"), env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            def blob(item, path):
                nonlocal total
                if item is None:
                    return None
                mode, oid = item
                if mode == b"120000":
                    raise InputError(f"{path}: refusing to treat a changed symlink as source")
                assert proc.stdin and proc.stdout
                proc.stdin.write(oid + b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline(256).split()
                if len(header) != 3 or header[:2] != [oid, b"blob"] or not header[2].isdigit():
                    raise InputError(f"could not read Git blob for {path}")
                size = int(header[2])
                total += size
                if size > MAX_FILE or total > MAX_TOTAL:
                    raise InputError(f"{path}: 4 MiB file or 64 MiB changed-source limit exceeded")
                content = proc.stdout.read(size)
                if len(content) != size or proc.stdout.read(1) != b"\n":
                    raise InputError("incomplete response from git cat-file")
                return _decode(content, path)

            try:
                for key in sorted(left.keys() | right.keys()):
                    if left.get(key) != right.get(key):
                        yield Pair(key, key, blob(left.get(key), key), blob(right.get(key), key))
                assert proc.stdin
                proc.stdin.close()
                if proc.wait() != 0:
                    raise InputError("git cat-file failed")
            finally:
                if proc.poll() is None:
                    proc.kill()
