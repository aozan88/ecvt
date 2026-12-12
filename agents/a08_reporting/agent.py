"""Reporting Agent — ECVT (v1.3, M6-T5): the impact report's one model step.

ADR 0017: a08 is code plus one LLM step. Code decides everything a reader acts on —
which scenarios to update, re-run, ask about or add, the replay's outcome — and lays
out the Dev, QA and Business reports (`report.py`). The model writes only prose:

- `business_summary` — what the change means for the business, in plain words;
- `qa_note` — what to watch for when re-running;
- `rules` — one plain sentence per changed element: the rule as it now stands.

It writes them in the report's language (`lang`, ADR 0036). Nothing it writes feeds
back into a selection or a verdict, so the language cannot change either.

Checked by code and sent back as a correction: every changed element exactly once,
and no number that the facts and the change document do not hold (a figure the
reader would trust and nobody gave). The change document is outside text, fenced
and scanned (ADR 0030).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ecvt.llm import DEFAULT_SUBAGENT_MODEL, StructuredResult, structured_call
from ecvt.untrusted import fence

_AGENT_DIR = Path(__file__).parent
SUMMARY_TOOL = "impact_summary"
LANGUAGES = {"en": "English", "tr": "Turkish"}  # others: the code is passed as given
_LANG = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
_NUMBER = re.compile(r"\d+(?:[.,  ]\d+)*")


def load_system_prompt() -> str:
    return (_AGENT_DIR / "system_prompt.md").read_text(encoding="utf-8")


def check_lang(lang: str) -> str:
    if not _LANG.match(lang or ""):
        raise ValueError(f"lang must be a language code such as en or tr, not {lang!r}")
    return lang


def language_name(lang: str) -> str:
    return LANGUAGES.get(lang.split("-")[0], lang)


def _canonical(token: str) -> str:
    """One number, written one way. A group of exactly three digits after a separator
    is thousands (`10 000`, `10.000`, `10,000` → `10000`); a last `.` or `,` before any
    other count of digits, or a different separator after grouping, is the decimal mark
    (`1.5`, `1,5` → `1.5`; `10.000,5` → `10000.5`). `1.500` stays thousands, as in Turkish."""
    parts = re.split(r"([.,\u00a0 ])", token)
    digits, seps = parts[0::2], parts[1::2]
    if seps and seps[-1] in ".," and (len(digits[-1]) != 3 or (len(seps) > 1 and seps[-1] != seps[0])):
        return "".join(digits[:-1]) + "." + digits[-1]
    return "".join(digits)


def numbers(text: str) -> set[str]:
    """Every number in `text`, canonical: `10 000`, `10.000` and `10,000` are one
    (`10000`), and `1.5` is `1.5`, never `15` (M8-T13)."""
    return {_canonical(m) for m in _NUMBER.findall(text)}


def build_summary_tool(elements: list[str]) -> dict[str, Any]:
    element = {"type": "string", "enum": elements} if elements else {"type": "string"}
    return {
        "name": SUMMARY_TOOL,
        "description": "Write the report's prose. It is the only way to answer.",
        "strict": True,
        "input_schema": {
            "type": "object", "additionalProperties": False,
            "required": ["business_summary", "qa_note", "rules"],
            "properties": {
                "business_summary": {"type": "string"},
                "qa_note": {"type": "string"},
                "rules": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["element", "plain"],
                    "properties": {"element": element, "plain": {"type": "string"}}}},
            },
        },
    }  # fmt: skip


def model_input(facts: dict[str, Any], document: str, document_diff: str | None = None) -> str:
    """What the model reads: the change as communicated (fenced) and the facts code
    established. The facts hold no expectation of what to write."""
    out = fence("change_document", document)
    if document_diff:
        out += "\n\n" + fence("document_diff", document_diff)
    return out + "\n\n" + fence("impact_facts", json.dumps(facts, ensure_ascii=False, indent=1))


def summarize(
    facts: dict[str, Any], *, document: str, document_diff: str | None = None, lang: str = "en",
    client: Any | None = None, model: str = DEFAULT_SUBAGENT_MODEL,
) -> tuple[dict[str, Any], StructuredResult]:  # fmt: skip
    """One call: the summary, the QA note and one plain sentence per changed element,
    in `lang`. Returns the checked answer and the call's result (usage)."""
    check_lang(lang)
    elements = [e["id"] for e in facts.get("elements", [])]
    source = model_input(facts, document, document_diff)
    allowed = numbers(source)

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        problems = []
        got = [r["element"] for r in data["rules"]]
        if sorted(got) != sorted(elements):
            problems.append(f"write one rule sentence for each element exactly once: {', '.join(elements) or 'none'}")
        if not data["business_summary"].strip() or not data["qa_note"].strip():
            problems.append("business_summary and qa_note must not be empty")
        texts = [data["business_summary"], data["qa_note"], *(r["plain"] for r in data["rules"])]
        invented = sorted({n for t in texts for n in numbers(t)} - allowed, key=lambda n: (len(n), n))
        if invented:
            problems.append("use only numbers the change document or the facts hold; these are in "
                            f"neither: {', '.join(invented)}")  # fmt: skip
        if problems:
            raise ValueError("; ".join(problems))
        return data

    user = source + f"\n\nWrite the report's prose in {language_name(lang)} (`{lang}`)."
    result = structured_call(system=load_system_prompt(), user=user, tool=build_summary_tool(elements),
                             validate=validate, client=client, model=model, max_tokens=8192)  # fmt: skip
    data = result.data
    order = {e: i for i, e in enumerate(elements)}
    data["rules"] = sorted(data["rules"], key=lambda r: order.get(r["element"], 0))
    return data, result


async def run(payload: dict) -> dict:
    """Agent entry point: `payload` = {"flow_dir", "lang"?, "use_model"?}."""
    from agents.a08_reporting.report import write_impact_reports

    written, _ = write_impact_reports(payload["flow_dir"], lang=payload.get("lang", "en"),
                                      use_model=payload.get("use_model", True))  # fmt: skip
    return {"written": [str(p) for p in written]}
