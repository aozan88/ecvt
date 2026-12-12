#!/usr/bin/env python3
"""DCO check (M8-T11, Master Plan v9 D-6): every commit of an outside contribution carries
a `Signed-off-by:` line that names its author, as `git commit -s` writes it.

    gh api repos/<owner>/<repo>/pulls/<n>/commits --paginate | python scripts/dco_check.py

Reads the GitHub commits JSON (a list, or several pages of lists) from stdin. Exit 0 when
every commit is signed off by its author, 1 otherwise, with one line per commit that is
not. The workflow skips the repository's owner and members: the DCO is for outside
contributions (CONTRIBUTING.md).
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

SIGNED = re.compile(r"^Signed-off-by:\s*(?P<name>.+?)\s*<(?P<email>[^>]+)>\s*$", re.MULTILINE)


def _pages(text: str) -> list[dict[str, Any]]:
    """`gh api --paginate` prints one JSON array per page, back to back."""
    decoder, out, i = json.JSONDecoder(), [], 0
    text = text.strip()
    while i < len(text):
        value, end = decoder.raw_decode(text, i)
        out.extend(value if isinstance(value, list) else [value])
        i = end
        while i < len(text) and text[i].isspace():
            i += 1
    return out


def problems(commits: list[dict[str, Any]]) -> list[str]:
    found = []
    for c in commits:
        commit = c.get("commit") or {}
        author = commit.get("author") or {}
        sha = str(c.get("sha", "?"))[:10]
        signers = [m.group("email").strip().lower() for m in SIGNED.finditer(commit.get("message") or "")]
        if not signers:
            found.append(f"{sha}: no Signed-off-by line (git commit -s)")
        elif str(author.get("email", "")).strip().lower() not in signers:
            found.append(f"{sha}: signed off, but not by its author")
    return found


def main() -> int:
    commits = _pages(sys.stdin.read())
    found = problems(commits)
    for line in found:
        print(line)
    print(f"DCO: {len(commits) - len(found)} of {len(commits)} commit(s) signed off by their author")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
