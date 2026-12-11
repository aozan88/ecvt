"""The access layer: `ecvt.yaml` `sources:` (ADR 0045, M8-T1). Offline, no network."""

from __future__ import annotations

import io
import json
import re
import urllib.parse
from pathlib import Path

import pytest
import yaml

from ecvt import sources
from ecvt.cli import main

REPO_ROOT = Path(__file__).resolve().parent.parent
WALLET = REPO_ROOT / "examples" / "wallet-api"


def project(tmp_path: Path, *entries: dict, **top) -> sources.Project:
    data = {"version": 1, "project": "demo", "sources": list(entries), **top}
    (tmp_path / "ecvt.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return sources.load(tmp_path / "ecvt.yaml")


def target(**over) -> dict:
    return {"id": "api", "type": "target", "base_url": "http://127.0.0.1:8000", "environment": "dev", **over}


# --- shape


def test_the_wallet_example_loads_with_every_source_type_it_uses():
    p = sources.load(WALLET)  # a folder means its ecvt.yaml
    assert p.name == "wallet-api"
    assert [s.type for s in p.sources] == ["repo", "db", "target"]
    assert p.path(p.get("api"), "openapi.json").is_file()
    assert all(f.is_file() for f in p.schema_files(p.get("store")))


def test_each_source_type_and_auth_kind_parses(tmp_path):
    p = project(
        tmp_path,
        {"id": "code", "type": "repo", "url": "https://example.org/r.git", "credential_env": "REPO_TOKEN"},
        {"id": "adr", "type": "docs", "path": "docs", "kind": "decision"},
        {"id": "db", "type": "db", "dsn_env": "APP_DB_DSN"},
        {"id": "pay", "type": "integration", "url": "https://example.org/openapi.json", "kind": "openapi"},
        target(id="k", auth={"type": "api_key", "key_env": "APP_KEY"}),
        target(id="o", auth={"type": "oauth2_client_credentials", "token_url": "https://id.example.org/token",
                             "client_id_env": "CID", "client_secret_env": "CSECRET"}),
        target(id="r", environment="staging",
               auth={"type": "role_users", "users": {"admin": {"username_env": "A_USER", "password_env": "A_PASS"}}}),
    )
    assert [s.type for s in p.sources] == ["repo", "docs", "db", "integration", "target", "target", "target"]


def test_defaults_are_the_safe_side(tmp_path):
    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DB_DSN"}, {"id": "d", "type": "docs", "path": "."})
    db = p.get("db")
    assert db.rows is False  # row reading is off by default
    assert p.send_to_model("db") == "false" and p.send_to_model("d") == "false"
    assert set(db.objects) == {"tables", "columns", "constraints", "procedures", "views", "triggers"}


@pytest.mark.parametrize("raw, want", [(True, "true"), (False, "false"), ("redacted", "redacted")])
def test_send_to_model_takes_yaml_booleans(tmp_path, raw, want):
    p = project(tmp_path, {"id": "d", "type": "docs", "path": ".", "send_to_model": raw})
    assert p.send_to_model("d") == want


# --- what is refused


@pytest.mark.parametrize(
    "entry, message",
    [
        (target(environment=None), "environment"),  # prod must be said, never defaulted
        ({**target(), "base_url_env": "X_URL"}, "exactly one of `base_url`"),
        ({"id": "d", "type": "docs"}, "exactly one of `path` or `url`"),
        ({"id": "d", "type": "docs", "path": ".", "url": "https://x.org"}, "exactly one"),
        ({"id": "d", "type": "docs", "url": "file:///etc"}, "http(s), git or ssh"),
        ({"id": "db", "type": "db"}, "dsn_env"),
        ({"id": "db", "type": "db", "dsn_env": "D", "rows": True, "send_to_model": True}, "rows never reach"),
        ({"id": "Bad Id", "type": "docs", "path": "."}, "lowercase"),
        ({"id": "x", "type": "ftp", "path": "."}, "type"),
        ({"id": "d", "type": "docs", "path": ".", "colour": "red"}, "colour"),  # unknown field
        ({"id": "db", "type": "db", "dsn_env": "postgres-dsn"}, "environment variable name"),
        ({**target(), "send_to_model": "maybe"}, "send_to_model"),
    ],
)
def test_bad_entries_are_refused_with_where(tmp_path, entry, message):
    with pytest.raises(sources.SourcesError, match=re.escape(message)):
        project(tmp_path, entry)


def test_duplicate_ids_are_refused(tmp_path):
    with pytest.raises(sources.SourcesError, match="duplicate source id: d"):
        project(tmp_path, {"id": "d", "type": "docs", "path": "."}, {"id": "d", "type": "docs", "path": "a"})


def test_version_and_project_are_required(tmp_path):
    (tmp_path / "ecvt.yaml").write_text("sources: []\n", encoding="utf-8")
    with pytest.raises(sources.SourcesError, match="version"):
        sources.load(tmp_path)


def test_unreadable_or_invalid_yaml_says_so(tmp_path):
    with pytest.raises(sources.SourcesError, match="cannot read"):
        sources.load(tmp_path / "missing.yaml")
    (tmp_path / "ecvt.yaml").write_text("version: [1\n", encoding="utf-8")
    with pytest.raises(sources.SourcesError, match="not valid YAML"):
        sources.load(tmp_path)


# --- credentials never live in the config

FAKE = {  # shaped like secrets, made up for the test
    "url": "postgres://app:" + "pw" * 6 + "@" + "db.example.org:5432/app",  # split: not an address
    "anthropic": "sk-ant-api03-" + "A" * 40,
    "github": "ghp_" + "b" * 36,
    "aws": "AKIA" + "C" * 16,
    "pem": "-----BEGIN RSA PRIVATE KEY-----",
    "bearer": "Bearer " + "d" * 32,
}


@pytest.mark.parametrize("name, value", sorted(FAKE.items()))
def test_a_secret_anywhere_in_the_file_is_refused_without_echoing_it(tmp_path, name, value):
    with pytest.raises(sources.SourcesError) as err:
        project(tmp_path, {"id": "d", "type": "docs", "path": ".", "owner": value})
    text = str(err.value)
    assert "sources[0].owner" in text and "credentials belong in the environment" in text
    assert value not in text and value[-8:] not in text


@pytest.mark.parametrize("key", ["password", "api_key", "token", "dsn", "client_secret"])
def test_a_credential_key_with_a_value_is_refused(tmp_path, key):
    entry = target(auth={"type": "none"})
    entry[key] = "plain-value-123"
    with pytest.raises(sources.SourcesError, match=rf"{key}: a credential value") as err:
        project(tmp_path, entry)
    assert "plain-value-123" not in str(err.value)


def test_an_env_field_holding_a_value_is_refused_without_echoing_it(tmp_path):
    with pytest.raises(sources.SourcesError, match="environment variable name") as err:
        project(tmp_path, target(auth={"type": "api_key", "key_env": "abc123secretvalue"}))
    assert "abc123secretvalue" not in str(err.value)


def test_describe_names_env_vars_and_whether_set_never_values(tmp_path):
    p = project(tmp_path, target(auth={"type": "api_key", "key_env": "APP_KEY"}),
                {"id": "db", "type": "db", "dsn_env": "APP_DB_DSN"})  # fmt: skip
    env = {"APP_KEY": "the-real-key-value"}
    rows = p.describe(env)
    assert rows[0]["credentials"] == {"auth.key_env": {"env": "APP_KEY", "set": True}}
    assert rows[1]["credentials"] == {"dsn_env": {"env": "APP_DB_DSN", "set": False}}
    assert rows[1]["location"] == "env APP_DB_DSN"
    assert "the-real-key-value" not in json.dumps(rows)


def test_credentials_are_read_at_use_and_never_stored(tmp_path):
    p = project(tmp_path, target(auth={"type": "api_key", "key_env": "APP_KEY", "header": "X-Key"}))
    src = p.get("api")
    assert sources.auth_headers(src, env={"APP_KEY": "k1"}) == {"X-Key": "k1"}
    assert "k1" not in src.model_dump_json()
    with pytest.raises(sources.CredentialMissing, match="APP_KEY is not set"):
        sources.auth_headers(src, env={})


def test_role_users_need_a_role_when_there_are_several(tmp_path):
    users = {"admin": {"username_env": "A_U", "password_env": "A_P"},
             "viewer": {"username_env": "V_U", "password_env": "V_P"}}  # fmt: skip
    src = project(tmp_path, target(auth={"type": "role_users", "users": users})).get("api")
    env = {"A_U": "ann", "A_P": "pw1", "V_U": "vic", "V_P": "pw2"}
    assert sources.role_credentials(src, "viewer", env) == ("vic", "pw2")
    assert sources.auth_headers(src, role="admin", env=env)["Authorization"].startswith("Basic ")
    with pytest.raises(sources.SourcesError, match="name one: admin, viewer"):
        sources.role_credentials(src, None, env)
    with pytest.raises(sources.SourcesError, match="no role 'root'"):
        sources.role_credentials(src, "root", env)


def test_oauth2_client_credentials_sends_the_secret_to_the_token_url_only(tmp_path):
    auth = {"type": "oauth2_client_credentials", "token_url": "https://id.example.org/token",
            "client_id_env": "CID", "client_secret_env": "CSECRET", "scope": "read"}  # fmt: skip
    src = project(tmp_path, target(auth=auth)).get("api")
    sent = {}

    def opener(request, timeout):
        sent["url"] = request.full_url
        sent["form"] = dict(urllib.parse.parse_qsl(request.data.decode()))
        return io.BytesIO(json.dumps({"access_token": "tok-1", "token_type": "Bearer"}).encode())

    headers = sources.auth_headers(src, env={"CID": "app", "CSECRET": "s3"}, opener=opener)
    assert headers == {"Authorization": "Bearer tok-1"}
    assert sent["url"] == "https://id.example.org/token"
    assert sent["form"] == {"grant_type": "client_credentials", "client_id": "app", "client_secret": "s3",
                            "scope": "read"}  # fmt: skip


def test_base_url_may_come_from_the_environment(tmp_path):
    src = project(tmp_path, {**target(base_url=None), "base_url_env": "APP_URL"}).get("api")
    assert sources.target_base_url(src, {"APP_URL": "https://staging.example.org"}) == "https://staging.example.org"


# --- commands read sources, not paths


def test_graph_from_sources_equals_the_graph_from_flags(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert main(["graph", "--sources", str(WALLET / "ecvt.yaml"), "-o", str(a)]) == 0
    assert main(["graph", "--target", str(WALLET), "--schema", str(WALLET / "schema.sql"), "-o", str(b)]) == 0
    assert a.read_bytes() == b.read_bytes()


def test_graph_from_sources_reads_docs_by_kind(tmp_path):
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "d1.md").write_text("# D-1\n\n`POST /wallets` requires `owner`.\n", encoding="utf-8")
    for name in ("openapi.json", "config.yaml"):
        (tmp_path / name).write_bytes((WALLET / name).read_bytes())
    project(tmp_path, {"id": "api", "type": "repo", "path": ".", "contract": "openapi.json", "config": ["config.yaml"]},
            {"id": "adr", "type": "docs", "path": "decisions", "kind": "decision"},
            {"id": "ext", "type": "docs", "url": "https://example.org/int.md", "kind": "integration"})  # fmt: skip
    out = tmp_path / "g.json"
    assert main(["graph", "--sources", str(tmp_path / "ecvt.yaml"), "-o", str(out)]) == 0
    kinds = {n["type"] for n in json.loads(out.read_text())["nodes"]}
    assert "decision" in kinds


def test_graph_from_sources_refuses_mixed_flags(tmp_path, capsys):
    assert main(["graph", "--sources", str(WALLET / "ecvt.yaml"), "--schema", "x.sql", "-o", str(tmp_path / "g")]) == 1
    assert "--sources replaces" in capsys.readouterr().err


def test_sources_command_prints_names_not_values(tmp_path, capsys, monkeypatch):
    project(tmp_path, target(auth={"type": "api_key", "key_env": "APP_KEY"}))
    monkeypatch.setenv("APP_KEY", "value-that-must-not-print")
    assert main(["sources", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "$APP_KEY (set)" in out and "value-that-must-not-print" not in out
    assert main(["sources", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sources"][0]["auth"] == "api_key"


def test_sources_command_reports_a_bad_config(tmp_path, capsys):
    (tmp_path / "ecvt.yaml").write_text("version: 1\nproject: x\nsources:\n  - {id: d, type: docs}\n")
    assert main(["sources", str(tmp_path)]) == 1
    assert "exactly one of `path` or `url`" in capsys.readouterr().err
