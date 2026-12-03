"""ConfigAdapter: a YAML or JSON settings file as `config_key` nodes (M5-T2b).

One node per leaf value, named by its dotted path (`limits.daily`), with the value,
the JSON Pointer to it, and — for YAML — the comment on its line, which is often
the only statement of what the key means.

No edges in v1. A settings file says what a key is, not which rule or operation it
governs; that link is inferred (M5-T4), and an adapter writes only what its source
states (ADR 0028). A change to a key therefore shows up as a changed `config_key`
node; walking from it to scenarios waits for `governs` edges.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from ecvt.graph import Graph, Source, pointer

SOURCE_ID = "config"
_KEY_LINE = re.compile(r"^(?P<indent>\s*)(?P<key>[^\s#:'\"][^:#]*?)\s*:(?P<rest>.*)$")


def _line_comments(text: str) -> dict[tuple[str, ...], str]:
    """The trailing comment of each `key: value` line, keyed by dotted path. Only
    block-style mappings are read; flow style and lists are left without comments."""
    out: dict[tuple[str, ...], str] = {}
    stack: list[tuple[int, str]] = []
    for line in text.splitlines():
        m = _KEY_LINE.match(line)
        if not m:
            continue
        indent = len(m["indent"])
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, m["key"]))
        rest = m["rest"]
        if " #" in rest or rest.lstrip().startswith("#"):
            comment = rest.split("#", 1)[1].strip()
            if comment:
                out[tuple(k for _, k in stack)] = comment
    return out


def _leaves(node: Any, path: tuple[str, ...] = ()):
    if isinstance(node, dict) and node:
        for key in sorted(node, key=str):
            yield from _leaves(node[key], (*path, str(key)))
    elif path:
        yield path, node


class ConfigAdapter:
    def __init__(self, path: str | Path, *, root: str | Path | None = None, source_id: str = SOURCE_ID):
        self.path = Path(path)
        self.root = root
        self.source_id = source_id
        self.text = self.path.read_text(encoding="utf-8")
        is_json = self.path.suffix.lower() == ".json"
        data = json.loads(self.text) if is_json else yaml.safe_load(self.text)
        if not isinstance(data, dict | None):
            raise ValueError(f"{path}: a settings file must be a mapping")  # noqa: TRY004
        self.data: dict[str, Any] = data or {}
        self.comments = {} if is_json else _line_comments(self.text)

    def emit(self, graph: Graph) -> None:
        graph.add_source(Source.of_file(self.source_id, "config", self.path, self.root))
        for path, value in _leaves(self.data):
            nid = graph.add_node("config_key", ".".join(path), source=self.source_id, pointer=pointer(*path),
                                 comment=self.comments.get(path))  # fmt: skip
            graph.nodes[nid].attrs["value"] = value  # null is a value here: "no limit"
