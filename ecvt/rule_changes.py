"""Decision and integration documents as rule changes (M6-T2, ADR 0035).

A decision record (ADR, decision log) or an integration document (a partner's API
notes, a message contract in prose) changes what the system must do in words, not
in a contract. Code diffs the two versions line by line; one model call reads the
diff and states each rule it adds, removes or changes:

    {rule, change: added | removed | changed, before, after, rationale, quote}

`rule` becomes the element `rule:<rule>` of the change record (ADR 0028 node type
`rule`), so the impact mapper links it to operations and attributes (M5-T4's link
step) and walks from there. Every rule change carries its rationale and the
document's own words from a changed line, which code checks verbatim: a rule
quoted from an unchanged line, or from a line addressed to a model (ADR 0030), is
sent back as a correction. An empty list is a valid answer: a reworded document
changes no rule.

Both versions are outside text: they reach the model fenced, and the changed lines
are scanned (`ecvt.untrusted.scan`); what is flagged goes into the record's
`suspect`, so the routers hand the change to a person.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any

from ecvt.graph import pointer
from ecvt.llm import DEFAULT_SUBAGENT_MODEL, StructuredResult, structured_call
from ecvt.untrusted import Suspect, data_rule, fence, scan, without_suspects

RULE_TOOL = "state_rule_changes"
DOC_KINDS = ("decision", "integration")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")

SYSTEM = """\
You read a change to a {what} and state which rules of the system it adds, removes
or changes.

A rule is a statement of what the system does or must do that a test can check: a
condition and an outcome (a status, a value, a state, a message sent or not). Wording,
formatting, context, history, names of people and reasons given for a rule are not
rules. A changed line that alters no such statement changes no rule.

You get the change as it was announced, and the line diff of the document: lines
starting with `-` were removed, with `+` added, the rest are unchanged context.

For each rule change give:
- rule: a short id for the rule, lowercase words joined by hyphens, the same id for
  the rule before and after (e.g. `self-transfer-refused`);
- change: `added` (a new rule), `removed` (a rule that no longer holds) or `changed`
  (the same rule with another condition or outcome);
- before / after: the rule in one sentence each, as the document states it; empty
  for an added rule's before and a removed rule's after;
- rationale: one sentence on what behaviour this alters and why it is a rule change;
- quote: the document's words, verbatim, from a `+` line (a `-` line for a removed
  rule), that state it.

An empty list is the right answer when nothing testable changed.

{RULES}
"""


@dataclass(frozen=True)
class DocDiff:
    """A line diff of two versions of a document."""

    text: str  # unified diff with line numbers of the new version on `+` lines
    added: str  # the added lines, joined
    removed: str  # the removed lines, joined
    added_lines: dict[int, str]  # line number in `after` -> text
    removed_lines: dict[int, str]  # line number in `before` -> text

    @property
    def empty(self) -> bool:
        return not (self.added_lines or self.removed_lines)


def diff_documents(before: str | None, after: str) -> DocDiff:
    old, new = (before or "").splitlines(), after.splitlines()
    out: list[str] = []
    added: dict[int, str] = {}
    removed: dict[int, str] = {}
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for group in matcher.get_grouped_opcodes(2):
        out.append(f"@@ before {group[0][1] + 1} / after {group[0][3] + 1} @@")
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                out += [f"  {line}" for line in new[j1:j2]]
                continue
            for n in range(i1, i2):
                removed[n + 1] = old[n]
                out.append(f"- {old[n]}")
            for n in range(j1, j2):
                added[n + 1] = new[n]
                out.append(f"+ {new[n]}")
    return DocDiff(
        "\n".join(out), "\n".join(added.values()), "\n".join(removed.values()), added, removed
    )


_DIFF_MARK = re.compile(r"(^|\n)[ \t]*[-+](?=[ \t])")


def unmark(quote: str) -> str:
    """A quote without the `-` / `+` markers of the diff lines it was copied from.

    Measured 2026-12-09 (M7-B): the model quoted a removed line with its leading `-`
    and two added lines with the `+` between them; the words were the document's, the
    markers were not, and three attempts failed on them."""
    return _DIFF_MARK.sub(r"\1", quote)


def _norm(text: str) -> str:
    return " ".join(text.replace("`", "").split()).lower()


def _line_of(quote: str, lines: dict[int, str]) -> int | None:
    """The line a quote starts on; a quote may run over several lines."""
    q = _norm(unmark(quote).strip().strip("\"'“”"))
    starts, parts, pos = [], [], 0
    for n, line in lines.items():
        text = _norm(line)
        starts.append((pos, n))
        parts.append(text)
        pos += len(text) + 1
    at = " ".join(parts).find(q) if q else -1
    return max(n for p, n in starts if p <= at) if at >= 0 else None


def _quote_problem(quote: str, text: str, suspects: list[Suspect]) -> str | None:
    q = _norm(unmark(quote).strip().strip("\"'“”"))
    if not q or q not in _norm(text):
        return "not in the changed lines, verbatim"
    if suspects and q not in _norm(without_suspects(text, suspects)):
        return "from a line addressed to a model, not a statement about the system"
    return None


def tool_schema() -> dict[str, Any]:
    text = {"type": "string"}
    return {
        "name": RULE_TOOL,
        "description": "Return every rule the document change adds, removes or changes.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False, "required": ["changes"],
            "properties": {"changes": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "required": ["rule", "change", "before", "after", "rationale", "quote"],
                "properties": {"rule": text, "change": {"type": "string", "enum": ["added", "removed", "changed"]},
                               "before": text, "after": text, "rationale": text, "quote": text}}}},
        },
    }  # fmt: skip


def read_rule_changes(
    *,
    kind: str,
    announcement: str,
    before: str | None,
    after: str,
    client: Any = None,
    model: str = DEFAULT_SUBAGENT_MODEL,
) -> tuple[list[dict[str, Any]], DocDiff, list[Suspect], StructuredResult | None]:
    """The rule changes in a document diff, each with its line in `after` (or
    `before`, for a removed rule). No call when the versions are the same."""
    if kind not in DOC_KINDS:
        raise ValueError(f"kind must be one of {DOC_KINDS}, not {kind!r}")
    diff = diff_documents(before, after)
    added_suspects, removed_suspects = scan(diff.added), scan(diff.removed)
    suspects = added_suspects + removed_suspects
    if diff.empty:
        return [], diff, suspects, None

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        problems, seen = [], set()
        for c in data["changes"]:
            name = c["rule"]
            if not _SLUG.match(name):
                problems.append(f"{name!r}: the id is lowercase words joined by hyphens")
            if name in seen:
                problems.append(f"{name}: one entry per rule")
            seen.add(name)
            if (c["change"] == "added") != (not c["before"].strip()):
                problems.append(f"{name}: `before` is empty exactly when the rule is added")
            if (c["change"] == "removed") != (not c["after"].strip()):
                problems.append(f"{name}: `after` is empty exactly when the rule is removed")
            if not c["rationale"].strip():
                problems.append(f"{name}: give the rationale")
            side, sus = (
                (diff.removed, removed_suspects)
                if c["change"] == "removed"
                else (diff.added, added_suspects)
            )
            if why := _quote_problem(c["quote"], side, sus):
                where = "a `-` line" if c["change"] == "removed" else "a `+` line"
                problems.append(f"{name}: quote {c['quote']!r} is {why}; quote {where}")
        if problems:
            raise ValueError("; ".join(problems))
        return data

    what = "decision record" if kind == "decision" else "integration document"
    rules = "\n".join([data_rule("change_document", "the change as it was announced"),
                       data_rule("document_diff", f"the line diff of the {what}")])  # fmt: skip
    user = (
        fence("change_document", announcement)
        + "\n\n"
        + fence("document_diff", diff.text, kind=kind)
    )
    result = structured_call(system=SYSTEM.format(what=what, RULES=rules), user=user, tool=tool_schema(),
                             validate=validate, client=client, model=model, max_tokens=8192)  # fmt: skip
    changes = []
    for c in sorted(result.data["changes"], key=lambda c: c["rule"]):
        removed = c["change"] == "removed"
        line = _line_of(c["quote"], diff.removed_lines if removed else diff.added_lines)
        changes.append({**c, "pointer": pointer("before" if removed else "after", line or 0)})
    return changes, diff, suspects, result


def changed_sections(before: str | None, after: str, diff: DocDiff) -> list[dict[str, Any]]:
    """The sections a diff touches, by code (ADR 0039): an added line
    belongs to its section in `after`, a removed one to its section in `before`.
    Each: `{id, change, before, after, pointer}`, where `id` is the section's node
    name in an impact graph and `before` / `after` its statement in each version."""
    from ecvt.adapters.docs import section_at, section_id, sections

    secs = {"before": sections(before or "", ""), "after": sections(after, "")}
    first: dict[str, str] = {}
    for side, lines in (("after", diff.added_lines), ("before", diff.removed_lines)):
        for n in sorted(n for n, text in lines.items() if text.strip()):  # a blank line changes no section
            sec = section_at(secs[side], n)
            if sec is not None:
                first.setdefault(section_id(sec.slug), pointer(side, n))
    out = []
    for sid, ptr in sorted(first.items()):
        stated = {
            side: next((s.statement() for s in secs[side] if section_id(s.slug) == sid), None)
            for side in secs
        }
        change = "changed" if stated["before"] is not None and stated["after"] is not None else (
            "added" if stated["after"] is not None else "removed")  # fmt: skip
        out.append({"id": sid, "change": change, "before": stated["before"], "after": stated["after"],
                    "pointer": ptr})  # fmt: skip
    return out


def section_of(ptr: str, before: str | None, after: str) -> str | None:
    """The section name of a `/after/<n>` or `/before/<n>` pointer, if any."""
    from ecvt.adapters.docs import section_at, section_id, sections

    m = re.match(r"^/(before|after)/(\d+)$", ptr or "")
    if not m:
        return None
    sec = section_at(
        sections((after if m.group(1) == "after" else before) or "", ""), int(m.group(2))
    )
    return section_id(sec.slug) if sec is not None else None
