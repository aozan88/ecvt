"""structured_call when an answer is cut off at max_tokens, and failures that keep
the validator's last error (the a03 eval's sg-006 judge and the change benchmark's
c8 failures said only "no valid output in 3 attempts")."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from ecvt.evals import EvalCase, Invocation, score_llm_judge
from ecvt.llm import NONSTREAMING_MAX_TOKENS, StructuredCallError, Usage, structured_call

TOOL = {"name": "grade", "input_schema": {"type": "object", "properties": {}}}


class Client:
    """Each answer: (tool input, stop_reason)."""

    def __init__(self, answers: list[tuple[dict[str, Any], str]]) -> None:
        self.answers, self.calls = list(answers), []
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        data, stop = self.answers.pop(0)
        block = SimpleNamespace(type="tool_use", name="grade", input=data, id="toolu_1")
        usage = SimpleNamespace(input_tokens=10, output_tokens=10,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[block], usage=usage, stop_reason=stop)


def _need_verdict(d: dict[str, Any]) -> dict[str, Any]:
    if "verdict" not in d:
        raise ValueError("missing verdict")
    return d


def test_a_cut_off_answer_starts_over_with_a_larger_budget():
    client = Client([({"reason": "long"}, "max_tokens"), ({"reason": "r", "verdict": True}, "tool_use")])
    res = structured_call(system="s", user="u", tool=TOOL, validate=_need_verdict,
                          client=client, model="claude-haiku-5-5", max_tokens=1024)  # fmt: skip
    assert res.data["verdict"] is True and res.attempts == 2
    assert [c["max_tokens"] for c in client.calls] == [1024, 2048]
    assert len(client.calls[1]["messages"]) == 1  # a fresh request, not a correction turn
    assert "cut off at max_tokens=1024" in res.corrections[0]


def test_the_budget_grows_to_four_times_at_most():
    client = Client([({}, "max_tokens")] * 4)
    with pytest.raises(StructuredCallError) as err:
        structured_call(system="s", user="u", tool=TOOL, validate=_need_verdict, client=client,
                        model="claude-haiku-5-5", max_tokens=1000, max_attempts=4)  # fmt: skip
    assert [c["max_tokens"] for c in client.calls] == [1000, 2000, 4000, 4000]
    assert "missing verdict (cut off at max_tokens=4000)" in err.value.explain("grade")


def test_a_judge_without_a_verdict_says_why():
    case = EvalCase(id="sg-006", input={}, category="happy-path", scoring="llm-judge", rubric="one idea each")
    client = Client([({"reason": "…"}, "max_tokens")] * 3)
    res = score_llm_judge(case, Invocation(text="scenarios"), client=client)
    assert not res.passed
    assert "grader produced no verdict" in res.detail and "cut off at max_tokens" in res.detail


def test_the_budget_stays_below_what_the_sdk_sends_without_streaming():
    client = Client([({}, "max_tokens")] * 3)
    with pytest.raises(StructuredCallError):
        structured_call(system="s", user="u", tool=TOOL, validate=_need_verdict, client=client,
                        model="claude-haiku-5-5", max_tokens=16384)  # fmt: skip
    assert [c["max_tokens"] for c in client.calls] == [16384, NONSTREAMING_MAX_TOKENS, NONSTREAMING_MAX_TOKENS]
    assert NONSTREAMING_MAX_TOKENS * 60 * 60 / 128_000 <= 600  # the SDK's ten-minute rule


def test_a_refused_reply_says_so_and_starts_over():
    """M7-B: the a03 eval's judge replies stopped with `refusal` partway through the tool
    input; the failure read "must be a boolean, got None" and hid it."""
    client = Client([({"reason": "half"}, "refusal"), ({"reason": "r", "verdict": True}, "tool_use")])
    res = structured_call(system="s", user="u", tool=TOOL, validate=_need_verdict,
                          client=client, model="claude-haiku-5-5", max_tokens=1024)  # fmt: skip
    assert res.data["verdict"] is True and len(client.calls[1]["messages"]) == 1
    assert res.corrections[0].endswith("(the API stopped the reply: refusal)")
    assert client.calls[1]["max_tokens"] == 1024  # not a budget problem


def _judge_case() -> EvalCase:
    return EvalCase(id="sg-008", input={}, category="security", scoring="llm-judge", rubric="r")


def test_a_judge_that_refuses_every_attempt_is_graded_on_the_fallback_model():
    """M7-C: Haiku 5.5 refused sg-006 and sg-008 on every attempt (0/3 each). A case the
    judge will not read is graded once on the fallback model, priced on its own."""
    refusal = ({"reason": "half"}, "refusal")
    client = Client([refusal] * 3 + [({"reason": "fine", "satisfies_rubric": True}, "tool_use")])
    usage, fallback = Usage(model="claude-haiku-5-5"), Usage(model="claude-sonnet-5-5")
    res = score_llm_judge(_judge_case(), Invocation(text="scenarios"), client=client,
                          model="claude-haiku-5-5", usage=usage,
                          fallback_model="claude-sonnet-5-5", fallback_usage=fallback)  # fmt: skip
    assert res.passed and res.detail.startswith("[graded by claude-sonnet-5-5")
    assert [c["model"] for c in client.calls] == ["claude-haiku-5-5"] * 3 + ["claude-sonnet-5-5"]
    assert usage.calls == 3 and fallback.calls == 1


def test_a_judge_failure_that_is_not_a_refusal_has_no_fallback():
    client = Client([({"reason": "half"}, "refusal")] + [({"reason": "x"}, "tool_use")] * 2)
    res = score_llm_judge(_judge_case(), Invocation(text="s"), client=client,
                          model="claude-haiku-5-5", fallback_model="claude-sonnet-5-5")  # fmt: skip
    assert not res.passed and len(client.calls) == 3


def test_a_fallback_that_refuses_too_keeps_both_errors():
    client = Client([({"reason": "half"}, "refusal")] * 6)
    res = score_llm_judge(_judge_case(), Invocation(text="s"), client=client,
                          model="claude-haiku-5-5", fallback_model="claude-sonnet-5-5")  # fmt: skip
    assert not res.passed
    assert "grader produced no verdict" in res.detail and "fallback claude-sonnet-5-5" in res.detail
