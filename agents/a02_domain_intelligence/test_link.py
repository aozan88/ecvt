"""a02 · test link (M8-T8, ADR 0051): one strict model call for the tests code could not
link, so the existing-test adapter can still say what they exercise.

Strict means: targets only from the graph, a verbatim quote from the test's own text
for every link, a confidence, and nothing written below `MIN_CONFIDENCE`. A link that
breaks a rule is sent back as a correction; one that still breaks it is dropped. The
call is capped: at most `MAX_TESTS` tests, `MAX_CHARS` characters each, two attempts.
It goes through `structured_call`, so `send_to_model`, `--no-model`, `egress.jsonl`
and the audit apply. Returned links are `inferred`, `mapping_method:
model:a02-test-link`, with the quoted line as evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ecvt.adapters.tests import FoundTest, TestLink
from ecvt.graph import Evidence, Graph, pointer
from ecvt.llm import DEFAULT_SUBAGENT_MODEL, StructuredCallError, Usage, structured_call
from ecvt.untrusted import data_rule, fence

AGENT_DIR = Path(__file__).resolve().parent
TOOL_NAME = "link_tests"
MAPPING_METHOD = "model:a02-test-link"
MAX_TESTS = 40
MAX_CHARS = 2000
MIN_CONFIDENCE = 0.6
TARGET_TYPES = ("operation", "entity", "rule")

TOOL = {
    "name": TOOL_NAME,
    "description": "Links from tests to the targets their own text shows they exercise.",
    "input_schema": {
        "type": "object", "additionalProperties": False, "required": ["links"],
        "properties": {"links": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["test", "target", "quote", "confidence"],
            "properties": {
                "test": {"type": "string", "description": "The test id, as given."},
                "target": {"type": "string", "description": "A target, exactly as listed."},
                "quote": {"type": "string", "description": "One line of the test, verbatim."},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
        }}},
    },
}  # fmt: skip

SOURCE_RULE = data_rule("test_source", "the project's own tests, written by its developers")
TARGET_RULE = data_rule("link_targets", "node names from the target's contract and documents")


@dataclass
class LinkResult:
    links: list[TestLink] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)  # test nodes sent to the model
    not_sent: list[str] = field(default_factory=list)  # over the cap
    below: list[dict[str, Any]] = field(default_factory=list)  # under MIN_CONFIDENCE, not written
    usage: Usage | None = None
    error: str | None = None


def load_prompt() -> str:
    return (AGENT_DIR / "test_link_prompt.md").read_text(encoding="utf-8")


def targets(graph: Graph) -> list[str]:
    return sorted(n for n, node in graph.nodes.items() if node.type in TARGET_TYPES)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def quote_line(test: FoundTest, quote: str) -> int | None:
    """The line of the test's source the quote is on, or None if it is not verbatim there."""
    want = _norm(quote)
    if not want:
        return None
    for i, line in enumerate(test.body.splitlines()):
        if want in _norm(line):
            return test.first_line + i
    return test.first_line if want in _norm(test.body) else None


def build_user_prompt(tests: list[FoundTest], offered: list[str]) -> str:
    blocks = "\n".join(fence("test_source", t.body[:MAX_CHARS], id=t.node, framework=t.framework) for t in tests)
    return (f"{SOURCE_RULE}\n{TARGET_RULE}\n\n" + fence("link_targets", "\n".join(offered)) + "\n\n" + blocks
            + f"\n\nLink each test to the targets its text shows it exercises. Answer with {TOOL_NAME}.")  # fmt: skip


def infer_links(tests: list[FoundTest], graph: Graph, *, client: Any = None,
                model: str = DEFAULT_SUBAGENT_MODEL, max_tests: int = MAX_TESTS) -> LinkResult:  # fmt: skip
    """Ask once about `tests` (those without a static link)."""
    result = LinkResult(asked=[t.node for t in tests[:max_tests]], not_sent=[t.node for t in tests[max_tests:]])
    batch = {t.node: t for t in tests[:max_tests]}
    offered = targets(graph)
    if not batch or not offered:
        return result

    def validate(data: dict[str, Any]) -> None:
        bad = []
        for x in data["links"]:
            test = batch.get(x["test"])
            if test is None:
                bad.append(f"{x['test']!r} is not a test you were given")
            elif x["target"] not in offered:
                bad.append(f"{x['test']}: target {x['target']!r} is not in the list")
            elif quote_line(test, x["quote"]) is None:
                bad.append(f"{x['test']}: the quote {x['quote']!r} is not in that test's text, verbatim")
        if bad:
            raise ValueError("; ".join(bad))

    try:
        res = structured_call(system=load_prompt(), user=build_user_prompt(list(batch.values()), offered), tool=TOOL,
                              validate=validate, model=model, client=client, max_attempts=2, max_tokens=2000)  # fmt: skip
    except StructuredCallError as exc:
        result.error, result.usage = exc.explain(TOOL_NAME), exc.usage
        return result
    result.usage = res.usage
    for x in res.data["links"]:
        test = batch[x["test"]]
        conf = float(x["confidence"])
        if conf < MIN_CONFIDENCE:
            result.below.append({"test": x["test"], "target": x["target"], "confidence": conf})
            continue
        line = quote_line(test, x["quote"])
        ptr = test.pointer if test.framework == "postman" else pointer("lines", line)
        result.links.append(TestLink(test.node, x["target"], "inferred", MAPPING_METHOD,
                                     Evidence(test.source_id, ptr), round(conf, 3)))  # fmt: skip
    return result
