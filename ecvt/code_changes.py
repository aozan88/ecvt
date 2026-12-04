"""A commit to C# code as a change record (M6-T4, ADR 0040).

A change to calculation code moves no contract, setting or schema. What it moves is
methods: `code_record(repo, commit)` reads the commit's diff and gives one change
item per method a changed line falls in (`method_at`), `added`, `removed` or
`changed`. A blank line changes nothing; a line outside every method body (an
interface signature, a field, a `using`) is counted, not itemised.

The record is a `business_rule` change. Its document is the commit message, its
`document_diff` the code diff, in the `- ` / `+ ` / `  ` form the other documents
use, so a model that classifies reached scenarios quotes the change itself.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ecvt.adapters.csharp import methods
from ecvt.changes import ChangeItem, ChangeRecord

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def git(repo: str | Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=True, encoding="utf-8", errors="replace").stdout  # fmt: skip


def _show(repo: str | Path, rev: str, path: str) -> str:
    try:
        return git(repo, "show", f"{rev}:{path}")
    except subprocess.CalledProcessError:  # the file does not exist on that side
        return ""


@dataclass
class FileDiff:
    old: str | None  # path before, None when added
    new: str | None  # path after, None when deleted
    removed: list[tuple[int, str]]  # (line in the old file, text)
    added: list[tuple[int, str]]  # (line in the new file, text)


def file_diffs(diff: str) -> list[FileDiff]:
    """A `git diff` (any context) as removed and added lines per file."""
    out: list[FileDiff] = []
    old_n = new_n = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            out.append(FileDiff(None, None, [], []))
        elif line.startswith("--- ") and out:
            out[-1].old = None if line == "--- /dev/null" else line[6:]
        elif line.startswith("+++ ") and out:
            out[-1].new = None if line == "+++ /dev/null" else line[6:]
        elif m := _HUNK.match(line):
            old_n, new_n = int(m.group(1)), int(m.group(3))
        elif out and line.startswith("-"):
            out[-1].removed.append((old_n, line[1:]))
            old_n += 1
        elif out and line.startswith("+"):
            out[-1].added.append((new_n, line[1:]))
            new_n += 1
        elif out and line.startswith(" "):
            old_n, new_n = old_n + 1, new_n + 1
    return out


def _pathspec(paths: list[str] | tuple[str, ...]) -> list[str]:
    return [f"{p.rstrip('/')}/*.cs" if not p.endswith(".cs") else p for p in paths] or ["*.cs"]


def changed_methods(repo: str | Path, commit: str, paths: list[str] | tuple[str, ...] = (),
                    base: str | None = None) -> tuple[list[ChangeItem], int]:  # fmt: skip
    """The methods a commit changes (from `base`, default its parent: a change made in
    several commits), and the count of changed lines in no method."""
    base = base or f"{commit}^"
    diff = git(repo, "diff", "-U0", base, commit, "--", *_pathspec(paths))
    items: dict[str, ChangeItem] = {}
    outside = 0
    for f in file_diffs(diff):
        old = methods(_show(repo, base, f.old)) if f.old else []
        new = methods(_show(repo, commit, f.new)) if f.new else []
        old_names, new_names = {m.qualified for m in old}, {m.qualified for m in new}
        for side, lines, path in ((old, f.removed, f.old), (new, f.added, f.new)):
            for n, text in lines:
                if not text.strip():
                    continue
                m = next((m for m in side if m.line <= n <= m.end_line), None)
                if m is None:
                    outside += 1
                    continue
                q = m.qualified
                change = ("changed" if q in old_names and q in new_names
                          else "added" if q in new_names else "removed")  # fmt: skip
                items.setdefault(q, ChangeItem(kind="code", element=f"code:{q}", change=change,
                                               pointer=f"/{path}/lines/{m.line}"))  # fmt: skip
    return sorted(items.values(), key=lambda i: i.element or ""), outside


def _as_document_diff(diff: str) -> str:
    """Git's diff in the form the other documents use: a two-character marker per line,
    `@@ <file> @@` between files (header lines are left out by `evidence_text`)."""
    out = []
    for line in diff.splitlines():
        if line.startswith("+++ "):
            out.append(f"@@ {line[6:] if line != '+++ /dev/null' else 'deleted'} @@")
        elif line.startswith(("diff --git", "index ", "--- ", "new file", "deleted file", "similarity",
                              "rename ", "old mode", "new mode", "Binary")):  # fmt: skip
            continue
        elif line.startswith("@@"):
            out.append(line)
        elif line[:1] in "+- ":
            out.append(f"{line[:1]} {line[1:]}")
    return "\n".join(out)


def code_record(repo: str | Path, commit: str, *, paths: list[str] | tuple[str, ...] = (),
                id: str | None = None, base: str | None = None) -> ChangeRecord:  # fmt: skip
    """One commit as a `business_rule` change: its message, its C# diff, and an item
    per method it changes."""
    rng = (
        [f"{base}..{commit}"] if base else ["-1", commit]
    )  # every message of a multi-commit change
    message = git(repo, "log", "--format=%B", *rng).strip()
    items, _ = changed_methods(repo, commit, paths, base)
    diff = git(repo, "diff", "-U3", base or f"{commit}^", commit, "--", *_pathspec(paths))
    return ChangeRecord(id=id or commit[:8], kind="business_rule", title=message.splitlines()[0] if message else commit,
                        document=message or commit, diffed=["code"], items=items,
                        document_diff=_as_document_diff(diff) or None)  # fmt: skip
