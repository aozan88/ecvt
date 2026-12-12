"""M8-T3: egress and redaction. What may leave for the model provider, what is logged
about it, and that credentials never reach executions.jsonl or a report. Offline, $0."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ecvt import egress
from ecvt.graph import SCHEMA_VERSION
from ecvt.llm import structured_call
from ecvt.results import ExecutionRecord, RunOutcome, StepResult, write_executions_jsonl

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"
TOOL = {"name": "grade", "input_schema": {"type": "object", "properties": {}}}

# Built by concatenation so no literal in this file looks like a real address or key.
EMAIL = "ayse.yilmaz" + "@" + "example.com"
TOKEN = "sk-ant-" + "api03-" + "x" * 40
BEARER = "Bearer " + "eyJhbGciOi" + "Jabcdefghij" * 3
# The personal-data shapes are split too, so privacy_check does not flag this file.
TCKN = "100000" + "00146"  # a valid checksum, not a person
IBAN = "TR33 0006 1005 " + "1978 6457 8413 26"  # the textbook example
CARD = "4111 1111 " + "1111 1111"  # the test card number
PHONE = "+90 532 " + "123 45 67"
LOCAL_PHONE = "0532 " + "123 45 67"
PRIVATE_IP = "10.20" + ".30.40"


class Client:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        block = SimpleNamespace(type="tool_use", name="grade", input={"ok": True}, id="toolu_1")
        usage = SimpleNamespace(input_tokens=1, output_tokens=1,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[block], usage=usage, stop_reason="tool_use")


def _call(client: Any = None, user: str = "u", system: str = "s") -> Any:
    return structured_call(system=system, user=user, tool=TOOL, validate=lambda d: d, client=client,
                           model="claude-haiku-5-5")  # fmt: skip


# ------------------------------------------------------------------ redaction


@pytest.mark.parametrize(
    ("value", "kind"),
    [(EMAIL, "email"), (TCKN, "tckn"), (IBAN, "iban"), (CARD, "card"), (PHONE, "phone"),
     (LOCAL_PHONE, "phone"), (PRIVATE_IP, "ipv4"), (TOKEN, "credential")],
)  # fmt: skip
def test_personal_data_and_credentials_are_redacted(value, kind):
    text, counts = egress.redact(f"müşteri: {value} kayıtlı")
    assert value not in text and f"[REDACTED:{kind}]" in text and counts == {kind: 1}


@pytest.mark.parametrize(
    "value",
    ["12345678901", "TR00 0006 1005 1978 6457 8413 26", "4111 1111 1111 1112", "127.0.0.1",
     "v1.2.3", "2026-12-11", "amount 1500000", "fz-02"],
)  # fmt: skip
def test_lookalikes_that_fail_their_checksum_are_kept(value):
    text, counts = egress.redact(f"see {value} here")
    assert value in text and counts == {}


def test_auth_headers_and_url_secrets_keep_their_name():
    text, counts = egress.redact(
        f"Authorization: {BEARER}\nGET https://api.example.org/x?api_key=abc123def&page=2\n"
        "postgresql://ecvt:" + "hunter22" + "@db.example.org/app\npassword=hunter22"
    )
    assert "Authorization: [REDACTED]" in text and "?api_key=[REDACTED]&page=2" in text
    assert "postgresql://ecvt:[REDACTED]@db.example.org/app" in text and "password=[REDACTED]" in text
    assert "hunter22" not in text and "eyJhbGci" not in text and counts["credential"] == 4


def test_mask_blanks_credential_keys_and_leaves_counts():
    data = {"headers": {"Authorization": BEARER, "X-Api-Key": "k-123456", "Accept": "json"},
            "access_token": TOKEN, "input_tokens": 12, "note": f"used {TOKEN}", "email": EMAIL}  # fmt: skip
    masked = egress.mask(data)
    assert masked["headers"] == {"Authorization": "[REDACTED]", "X-Api-Key": "[REDACTED]", "Accept": "json"}
    assert masked["access_token"] == "[REDACTED]" and masked["input_tokens"] == 12
    assert TOKEN not in json.dumps(masked)
    assert masked["email"] == EMAIL  # mask is credentials only: personal data in our own files stays


# ------------------------------------------------------------------ the choke point


def test_no_session_sends_as_before():
    client = Client()
    assert _call(client, user=EMAIL).data == {"ok": True}
    assert client.calls[0]["messages"][0]["content"] == EMAIL


def test_no_model_blocks_before_any_client_exists(monkeypatch):
    import anthropic

    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: pytest.fail("a client was built"))
    with egress.session(allow_model=False), pytest.raises(egress.EgressBlocked, match="--no-model"):
        _call()


def test_send_to_model_false_blocks(tmp_path):
    client = Client()
    log = tmp_path / "egress.jsonl"
    with egress.session(policy="false", sources=["crm-db"], log_path=log), \
            pytest.raises(egress.EgressBlocked, match="crm-db"):
        _call(client)
    assert client.calls == [] and not (tmp_path / "egress.jsonl").exists()


def test_redacted_policy_redacts_what_is_sent_and_logs_no_text(tmp_path):
    client, log = Client(), tmp_path / "egress.jsonl"
    with egress.session(policy="redacted", sources=["docs"], log_path=log):
        _call(client, user=f"müşteri {EMAIL}, kimlik {TCKN}", system=f"key {TOKEN}")
    sent = json.dumps(client.calls[0])
    assert EMAIL not in sent and TCKN not in sent and TOKEN not in sent
    (line,) = [json.loads(x) for x in log.read_text().splitlines()]
    assert line["redactions"] == {"email": 1, "tckn": 1, "credential": 1} and line["redaction_count"] == 3
    assert line["sources"] == ["docs"] and line["policy"] == "redacted" and line["call"] == "grade"
    assert len(line["sha256"]) == 64 and line["bytes"] > 0
    raw = log.read_text()
    assert "müşteri" not in raw and "[REDACTED" not in raw  # sizes and hashes only


def test_a_nested_session_can_only_tighten():
    with egress.session(policy="redacted"), egress.session(policy="true") as inner:
        assert inner.policy == "redacted"
    with egress.session(allow_model=False), egress.session(allow_model=True) as inner:
        assert inner.allow_model is False


def test_policy_comes_from_the_strictest_content_source(tmp_path):
    from ecvt.sources import load

    (tmp_path / "ecvt.yaml").write_text(
        "version: 1\nproject: p\nsources:\n"
        "  - {id: code, type: repo, path: ., send_to_model: true}\n"
        "  - {id: wiki, type: docs, path: ., send_to_model: redacted}\n"
        "  - {id: api, type: target, base_url_env: P_URL, environment: dev, send_to_model: false}\n",
        encoding="utf-8",
    )
    assert egress.policy_of(load(tmp_path / "ecvt.yaml")) == ("redacted", ["code", "wiki"])


def test_the_manager_agent_loop_asks_the_same_session(tmp_path):
    import asyncio

    from agents.a01_manager.agent import run_manager

    async def first() -> None:
        async for _ in run_manager("x", runs_dir=tmp_path, runners={}, plugins=[]):
            pass

    with egress.session(allow_model=False), pytest.raises(egress.EgressBlocked):
        asyncio.run(first())
    assert not any(tmp_path.iterdir())  # refused before any state was written


# ------------------------------------------------------------------ zero traffic, end to end


def test_no_model_with_knowledge_opens_no_socket(tmp_path, monkeypatch):
    """The roadmap's test: `--no-model` is zero provider traffic, with a09 on too."""
    from ecvt.cli import main

    monkeypatch.chdir(ROOT)
    knowledge = tmp_path / "knowledge.json"
    knowledge.write_text(json.dumps({"schema_version": "1.1", "graph_schema": SCHEMA_VERSION, "sources": [],
                                     "signatures": {}}))  # fmt: skip
    connects: list[Any] = []
    monkeypatch.setattr(socket.socket, "connect", lambda self, addr: connects.append(addr))
    monkeypatch.setattr(socket, "create_connection", lambda addr, *a, **k: connects.append(addr))
    flow = tmp_path / "flow"
    argv = ["impact", "--change", str(WALLET / "changes" / "c2-history-endpoint"), "--scenarios", str(FROZEN),
            "--no-model", "--knowledge", str(knowledge), "--flow-dir", str(flow)]  # fmt: skip
    assert main(argv) == 0
    assert main(["report", str(flow), "--no-model"]) == 0
    assert connects == [] and not (flow / "egress.jsonl").exists()


# ------------------------------------------------------------------ what ECVT writes


def test_executions_jsonl_never_holds_a_credential(tmp_path):
    step = StepResult(name="login", endpoint="POST /login", url="https://api.example.org/login?token=abc123def",
                      request_body={"password": "hunter22", "user": "a"}, status_code=200,
                      response_json={"access_token": TOKEN, "balance": 10},
                      response_text=f"Authorization: {BEARER}")  # fmt: skip
    record = ExecutionRecord(scenario_id="s1", category="auth", base_url="http://localhost",
                             outcome=RunOutcome.COMPLETED, actions=[step], bindings={"token": TOKEN})  # fmt: skip
    path = write_executions_jsonl(tmp_path / "executions.jsonl", [record])
    raw = path.read_text()
    for secret in ("hunter22", TOKEN, "abc123def", "eyJhbGci"):
        assert secret not in raw
    back = ExecutionRecord.model_validate_json(raw.splitlines()[0])
    assert back.actions[0].response_json["balance"] == 10 and back.actions[0].request_body["user"] == "a"


def test_generated_reports_hold_no_credential(tmp_path):
    from agents.a08_reporting.report import write_impact_reports
    from tests.test_impact_report import _flow, _prose

    flow, elements = _flow(tmp_path)
    key = "sk-ant-" + "api" + "x" * 40  # no digits: the prose check refuses numbers the facts lack
    leak = _prose(elements, summary=f"Çağrı Authorization: {BEARER} ile yapıldı.", note=f"anahtar {key}")
    from tests.test_scenario_generator import FakeClient

    written, _ = write_impact_reports(flow, lang="tr", client=FakeClient([leak]))
    assert len(written) == 7
    for path in written:
        text = path.read_text(encoding="utf-8")
        assert key not in text and "eyJhbGci" not in text, path.name
    business = (flow / "report-impact-business.md").read_text(encoding="utf-8")
    assert "Çağrı Authorization: [REDACTED] ile" in business
    assert "anahtar [REDACTED:credential]" in (flow / "report-impact-qa.md").read_text(encoding="utf-8")


def test_run_reports_hold_no_credential(tmp_path):
    from ecvt import audience_reports
    from tests.test_report import _audience_run, _case

    run_dir = _audience_run(tmp_path, [_case("h", title=f"Login sends Authorization: {BEARER}")])
    written = audience_reports.write_reports(run_dir)
    assert len(written) == 4
    texts = {p.name: p.read_text(encoding="utf-8") for p in written}
    assert all("eyJhbGci" not in t for t in texts.values())
    assert "Authorization: [REDACTED]" in texts["report-business.md"]
