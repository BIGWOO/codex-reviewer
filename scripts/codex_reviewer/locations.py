"""Bind review locations to actual files and revisions before presenting them."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
import re

from .scope import GitInspector


def file_digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def index_blob(git: GitInspector, relative: str) -> str | None:
    """Match the exact stage-zero path, even for names such as '0:notes'."""
    index = git._run(["--literal-pathspecs", "ls-files", "--stage", "-z", "--", relative], text=False)
    if index.returncode:
        raise ValueError(f"無法讀取 {relative} 的暫存版本")
    for entry in index.stdout.split(b"\0"):
        metadata, _, path = entry.partition(b"\t")
        if path == os.fsencode(relative):
            _, oid, stage = metadata.split()
            if stage != b"0":
                raise ValueError(f"{relative} 仍有未解決的合併衝突")
            return oid.decode("ascii")
    return None


def worktree_file(root: Path, path: str) -> bytes | None:
    target = root / path
    if (not target.is_relative_to(root) or ".." in target.parts
            or target.parent.resolve() != target.parent):
        raise ValueError("檔案路徑超出範圍或經過符號連結")
    if target.is_symlink():
        return os.fsencode(os.readlink(target))
    return target.read_bytes() if target.is_file() else None


def _hunks(patch):
    for match in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", patch, re.M):
        a, b, c, d = match.groups()
        yield int(a), int(b or 1), int(c), int(d or 1)


def _in_packet(record, start, end, deleted):
    if "ranges" in record:
        return any(r["start"] <= start <= end <= r["end"] for r in record["ranges"])
    if "lines" in record:
        return end <= len(record["lines"])
    staged = list(_hunks(record.get("staged_patch", "")))
    last = list(_hunks(record.get("patch") or record.get("unstaged_patch", "")))
    if deleted:
        return any(a <= start <= end < a + b for a, b, _, _ in last or staged)

    # Map visible index intervals through the second patch. Inside each hunk
    # we already have the complete worktree side, even for replacements.
    ranges = [(c, c + d) for _, _, c, d in last if d]
    for _, _, first, count in staged:
        stop = first + count
        offset = 0
        for a, b, c, d in last:
            left, right = a + (b == 0), c + (d == 0)
            if left >= stop:
                break
            if first < left:
                ranges.append((first + offset, left + offset))
            first = max(first, left + b)
            offset = right + d - left - b
        if first < stop:
            ranges.append((first + offset, stop + offset))
    cursor = start
    for lo, hi in sorted(ranges):
        if lo <= cursor < hi:
            cursor = hi
    return cursor > end


def validate_locations(scope, findings, packet=None, *, errors=None):
    if not findings:
        return []
    root = Path(scope["repository"])
    git = GitInspector(str(root))
    records = {r["path"]: r for r in json.loads(packet.prompt)["files"]} if packet else {}
    paths = set(records) if packet else set(scope["metrics"]["paths"])
    revision = scope.get("resolved_commit") or scope.get("resolved_head")
    if scope["kind"] == "commit":
        revision = scope["resolved_value"]
    locations = []
    sources = {}

    def locate(item):
        location = item["code_location"]
        relative = Path(location["absolute_file_path"]).relative_to(root).as_posix()
        if relative not in paths or ".." in Path(relative).parts:
            raise ValueError(f"{relative} 不在審查範圍內")
        start, end = (location["line_range"][key] for key in ("start", "end"))
        if relative not in sources:
            content = None if revision else worktree_file(root, relative)
            ref = revision or "worktree"
            if revision:
                blob = git._run(["cat-file", "blob", f"{revision}:{relative}"], text=False)
                if blob.returncode == 0:
                    content = blob.stdout
            deleted = content is None
            if deleted:
                if revision:
                    ref = git._run(["rev-parse", "--verify", revision + "^1"]).stdout.strip()
                else:
                    ref = git._run(["rev-parse", "--verify", "HEAD"]).stdout.strip()
                if scope["kind"] == "base":
                    base = git._run(["merge-base", scope["resolved_value"], revision])
                    if base.returncode:
                        raise ValueError("找不到比較基準")
                    ref = base.stdout.strip()
                # An unstaged deletion has the index as its preimage.
                index_ref = None if revision else index_blob(git, relative)
                if index_ref:
                    original = git._run(["cat-file", "blob", index_ref], text=False)
                    ref = "blob:" + index_ref
                else:
                    original = git._run(["cat-file", "blob", f"{ref}:{relative}"], text=False)
                if original.returncode:
                    raise ValueError(f"找不到 {relative} 的受審版本")
                content = original.stdout
            sources[relative] = (
                ref,
                deleted,
                len(content.decode("utf-8").splitlines()),
                file_digest(content),
            )
        ref, deleted, count, digest = sources[relative]
        if end > count or (packet and not _in_packet(records[relative], start, end, deleted)):
            raise ValueError(f"{relative} 第 {start}–{end} 行超出受審內容")
        return dict(path=relative, start=start, end=end, revision=ref, sha256=digest,
                    deleted=deleted, symlink=not revision and not deleted and (root / relative).is_symlink())

    for index, item in enumerate(findings):
        if errors is not None and str(index) in errors:
            locations.append(None)
            continue
        try:
            locations.append(locate(item))
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            if errors is None:
                raise
            errors[str(index)] = str(exc)
            locations.append(None)
    return locations
