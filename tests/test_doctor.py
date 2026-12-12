"""`ecvt init` and `ecvt doctor` (M8-T2, ADR 0045). Offline: databases are SQLite files or
fakes, HTTP goes to a fake opener."""

from __future__ import annotations

import io
import json
import sqlite3
import urllib.error
from pathlib import Path

import pytest
import yaml

from ecvt import doctor, init_config, sources
from ecvt.cli import main

REPO_ROOT = Path(__file__).resolve().parent.parent
WALLET = REPO_ROOT / "examples" / "wallet-api"


def project(tmp_path: Path, *entries: dict) -> sources.Project:
    data = {"version": 1, "project": "demo", "sources": list(entries)}
    (tmp_path / "ecvt.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return sources.load(tmp_path / "ecvt.yaml")


def statuses(checks, source=None):
    return {(c.check, c.status) for c in checks if source is None or c.source == source}


class Response(io.BytesIO):
    def __init__(self, status: int = 200, body: bytes = b"{}"):
        super().__init__(body)
        self.status = status


def opener_for(routes: dict[str, object]):
    """A urlopen stand-in: URL → status code, a body dict, or an exception."""
    seen = []

    def opener(request, timeout):
        seen.append((request.full_url, dict(request.header_items())))
        hit = routes.get(request.full_url, 404)
        if isinstance(hit, Exception):
            raise hit
        if isinstance(hit, dict):
            return Response(200, json.dumps(hit).encode())
        if hit >= 400:
            raise urllib.error.HTTPError(request.full_url, hit, "x", {}, None)
        return Response(hit)

    opener.seen = seen
    return opener


# --- the wallet example


def test_the_wallet_example_passes_offline():
    checks = doctor.run(sources.load(WALLET), env={}, offline=True)
    assert doctor.exit_code(checks) == 0
    assert ("contract", "PASS") in statuses(checks, "api")
    assert ("schema schema.sql", "PASS") in statuses(checks, "store")
    assert ("reachable", "SKIP") in statuses(checks, "wallet")


# --- the database: stop on write permission


def sqlite_db(tmp_path: Path) -> Path:
    path = tmp_path / "app.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, balance INTEGER)")
    con.commit()
    con.close()
    return path


def test_doctor_stops_on_db_write_permission(tmp_path):
    db = sqlite_db(tmp_path)
    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    checks = doctor.run(p, env={"APP_DSN": f"sqlite:///{db}"})
    assert ("privileges", "STOP") in statuses(checks)
    assert doctor.exit_code(checks) == 3
    assert "schema-only user" in doctor.render(checks, p)
    assert sqlite3.connect(db).execute("PRAGMA user_version").fetchone()[0] == 0  # the probe changed nothing


def test_a_read_only_database_passes(tmp_path):
    db = sqlite_db(tmp_path)
    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    checks = doctor.run(p, env={"APP_DSN": f"sqlite:///{db}?mode=ro"})
    assert ("privileges", "PASS") in statuses(checks)
    assert doctor.exit_code(checks) == 0


class FakeCursor:
    def __init__(self, answers):
        self.answers, self.rows = answers, []

    def execute(self, sql):
        self.rows = next((rows for key, rows in self.answers if key in sql), [])
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConn:
    def __init__(self, answers):
        self.answers, self.closed = answers, False

    def cursor(self):
        return FakeCursor(self.answers)

    def close(self):
        self.closed = True


@pytest.mark.parametrize(
    "kind, answers, writes",
    [
        ("postgresql", [("pg_roles", [(False,)]), ("has_table_privilege", []), ("has_schema_privilege", [])], 0),
        ("postgresql", [("pg_roles", [(False,)]), ("has_table_privilege", [("public.accounts",)]),
                        ("has_schema_privilege", [("public",)])], 2),
        ("postgresql", [("pg_roles", [(True,)])], 1),
        ("mysql", [("SHOW GRANTS", [("GRANT SELECT, SHOW VIEW ON `app`.* TO `ecvt`@`%`",)])], 0),
        ("mysql", [("SHOW GRANTS", [("GRANT USAGE ON *.* TO `ecvt`@`%`",),
                                    ("GRANT SELECT, INSERT ON `app`.* TO `ecvt`@`%`",)])], 1),
        ("mysql", [("SHOW GRANTS", [("GRANT ALL PRIVILEGES ON *.* TO `root`@`%`",)])], 1),
        ("mssql", [("sysadmin", [(0,)]), ("fn_my_permissions", [("CONNECT",), ("SELECT",), ("VIEW DEFINITION",)])], 0),
        ("mssql", [("sysadmin", [(0,)]), ("fn_my_permissions", [("SELECT",), ("INSERT",), ("ALTER",)])], 2),
        ("mssql", [("sysadmin", [(1,)]), ("fn_my_permissions", [])], 1),
    ],
)
def test_privileges_are_read_from_the_catalog(kind, answers, writes):
    assert len(doctor.write_grants(kind, FakeConn(answers))) == writes


def test_a_write_grant_on_a_server_database_stops_and_closes(tmp_path):
    conn = FakeConn([("pg_roles", [(False,)]), ("has_table_privilege", [("public.accounts",)])])
    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    checks = doctor.run(p, env={"APP_DSN": "postgresql://ecvt:pw" + "@db.example.org/app"},
                        connector=lambda dsn: ("postgresql", conn))  # fmt: skip
    assert doctor.exit_code(checks) == 3 and conn.closed
    assert "public.accounts" in doctor.render(checks, p)


def test_a_missing_driver_names_the_package(tmp_path):
    def no_driver(dsn):
        raise ImportError("psycopg")

    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    checks = doctor.run(p, env={"APP_DSN": "postgresql://ecvt:pw" + "@db.example.org/app"}, connector=no_driver)
    assert any("pip install psycopg" in c.detail for c in checks) and doctor.exit_code(checks) == 1


def test_a_connection_error_never_shows_the_dsn(tmp_path):
    dsn = "postgresql://ecvt:" + "s3cr3t-pw" + "@db.example.org/app"

    def refused(value):
        raise ConnectionError(f"could not connect to {value}")

    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    checks = doctor.run(p, env={"APP_DSN": dsn}, connector=refused)
    out = doctor.render(checks, p) + doctor.render(checks, p, as_json=True)
    assert "s3cr3t-pw" not in out and "<hidden>" in out


def test_db_without_its_dsn_fails_and_offline_skips(tmp_path):
    p = project(tmp_path, {"id": "db", "type": "db", "dsn_env": "APP_DSN"})
    assert ("dsn", "FAIL") in statuses(doctor.run(p, env={}))
    assert ("privileges", "SKIP") in statuses(doctor.run(p, env={"APP_DSN": "sqlite:///x.db"}, offline=True))


def test_rows_on_is_a_warning(tmp_path):
    (tmp_path / "s.sql").write_text("CREATE TABLE t (id INT PRIMARY KEY);\n")
    p = project(tmp_path, {"id": "db", "type": "db", "schema_files": ["s.sql"], "rows": True})
    assert ("rows", "WARN") in statuses(doctor.run(p, env={}, offline=True))


@pytest.mark.parametrize("dsn, kind", [("postgres://h/db", "postgresql"), ("postgresql+psycopg://h/db", "postgresql"),
                                       ("mysql://h/db", "mysql"), ("mariadb://h/db", "mysql"),
                                       ("Driver={ODBC Driver 18};Server=h", "mssql"), ("sqlite:///a.db", "sqlite")])  # fmt: skip
def test_dialect_from_the_dsn(dsn, kind):
    assert doctor.dialect(dsn) == kind


# --- files, URLs and the target


def test_missing_files_fail(tmp_path):
    (tmp_path / "openapi.json").write_text('{"info": {}}')
    p = project(tmp_path, {"id": "api", "type": "repo", "path": ".", "contract": "openapi.json", "config": ["c.yaml"]},
                {"id": "adr", "type": "docs", "path": "docs"},
                {"id": "db", "type": "db", "schema_files": ["none.sql"]})  # fmt: skip
    checks = doctor.run(p, env={}, offline=True)
    assert {("contract", "FAIL"), ("config c.yaml", "FAIL")} <= statuses(checks, "api")
    assert ("location", "FAIL") in statuses(checks, "adr")
    assert ("schema none.sql", "FAIL") in statuses(checks, "db")
    assert doctor.exit_code(checks) == 1


def test_target_checks_credentials_environment_and_reachability(tmp_path):
    p = project(tmp_path, {"id": "t", "type": "target", "base_url": "https://api.example.org", "environment": "prod",
                           "auth": {"type": "api_key", "key_env": "APP_KEY", "header": "X-Key"}})  # fmt: skip
    opener = opener_for({"https://api.example.org": 200})
    checks = doctor.run(p, env={"APP_KEY": "k-123"}, opener=opener)
    assert {("environment", "WARN"), ("credentials", "PASS"), ("reachable", "PASS")} <= statuses(checks)
    assert opener.seen[0][1].get("X-key") == "k-123"
    missing = doctor.run(p, env={}, opener=opener)
    assert ("credentials", "FAIL") in statuses(missing) and doctor.exit_code(missing) == 1
    down = doctor.run(p, env={"APP_KEY": "k"}, opener=opener_for({"https://api.example.org": OSError("refused")}))
    assert ("reachable", "FAIL") in statuses(down)


def test_oauth2_target_gets_a_token(tmp_path):
    auth = {"type": "oauth2_client_credentials", "token_url": "https://id.example.org/token",
            "client_id_env": "CID", "client_secret_env": "CSECRET"}  # fmt: skip
    p = project(tmp_path, {"id": "t", "type": "target", "base_url": "https://api.example.org", "environment": "staging",
                           "auth": auth})  # fmt: skip
    opener = opener_for({"https://id.example.org/token": {"access_token": "tok"}, "https://api.example.org": 401})
    checks = doctor.run(p, env={"CID": "app", "CSECRET": "sec-value"}, opener=opener)
    assert {("token", "PASS"), ("reachable", "PASS")} <= statuses(checks)
    bad = opener_for({"https://id.example.org/token": 401})
    out = doctor.render(doctor.run(p, env={"CID": "app", "CSECRET": "sec-value"}, opener=bad), p)
    assert "token" in out and "sec-value" not in out


def test_integration_url_needing_auth_is_a_warning(tmp_path):
    p = project(tmp_path, {"id": "pay", "type": "integration", "url": "https://pay.example.org/openapi.json"})
    checks = doctor.run(p, env={}, opener=opener_for({"https://pay.example.org/openapi.json": 403}))
    assert ("reachable", "WARN") in statuses(checks)


def test_a_url_source_credential_must_be_set(tmp_path):
    p = project(tmp_path, {"id": "code", "type": "repo", "url": "https://git.example.org/r.git",
                           "credential_env": "REPO_TOKEN"})  # fmt: skip
    assert ("credential_env", "FAIL") in statuses(doctor.run(p, env={}, offline=True))


# --- CLI


def test_cli_exit_codes_and_json(tmp_path, capsys):
    assert main(["doctor", str(WALLET), "--offline"]) == 0
    db = sqlite_db(tmp_path)
    project(tmp_path, {"id": "db", "type": "db", "dsn_env": "ECVT_TEST_DSN"})
    import os

    os.environ["ECVT_TEST_DSN"] = f"sqlite:///{db}"
    try:
        capsys.readouterr()
        assert main(["doctor", str(tmp_path), "--json"]) == 3
        report = json.loads(capsys.readouterr().out)
        assert report["exit"] == 3 and any(c["status"] == "STOP" for c in report["checks"])
    finally:
        del os.environ["ECVT_TEST_DSN"]


# --- init


def make_service(root: Path) -> None:
    (root / "api").mkdir(parents=True)
    (root / "api" / "openapi.yaml").write_text("openapi: 3.0.0\ninfo: {title: x, version: '1'}\npaths: {}\n")
    (root / "api" / "appsettings.json").write_text("{}")
    (root / "db").mkdir()
    (root / "db" / "001_init.sql").write_text("CREATE TABLE t (id INT PRIMARY KEY);\n")
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "docs" / "adr" / "0001-x.md").write_text("# ADR 1\n")
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "node_modules" / "pkg" / "openapi.json").write_text("{}")  # never picked


def test_init_writes_a_config_the_loader_accepts(tmp_path):
    make_service(tmp_path / "My Service")
    path, _ = init_config.write(tmp_path / "My Service")
    p = sources.load(path)
    assert p.name == "my-service"
    by_id = {s.id: s for s in p.sources}
    assert by_id["api"].path == "api" and by_id["api"].contract == "openapi.yaml"
    assert by_id["api"].config == ["appsettings.json"]
    assert by_id["db"].schema_files == ["db/001_init.sql"]
    assert by_id["decisions"].path == "docs/adr"
    assert by_id["target"].base_url_env == "MY_SERVICE_BASE_URL" and by_id["target"].environment == "dev"
    assert all(s.send_to_model == "false" for s in p.sources)  # the owner opens, init does not
    assert path.read_text().startswith("# ECVT project config")


def test_init_keeps_an_existing_config_unless_forced(tmp_path, capsys):
    make_service(tmp_path)
    assert main(["init", str(tmp_path)]) == 0
    assert main(["init", str(tmp_path)]) == 1
    assert "--force" in capsys.readouterr().err
    assert main(["init", str(tmp_path), "--force"]) == 0


def _files(folder: Path) -> dict[str, float]:
    return {str(f.relative_to(folder)): f.stat().st_mtime for f in folder.rglob("*")}


def test_init_out_writes_outside_the_project_with_rebased_paths(tmp_path):
    """M8-T12: the checkout stays untouched; the config's paths point back into it."""
    make_service(tmp_path / "checkout" / "svc")
    before = _files(tmp_path / "checkout")
    out = tmp_path / "work" / "ecvt.yaml"
    assert main(["init", str(tmp_path / "checkout" / "svc"), "--out", str(out)]) == 0
    assert _files(tmp_path / "checkout") == before  # nothing written in the project
    p = sources.load(out)
    by_id = {s.id: s for s in p.sources}
    assert p.name == "svc"
    assert by_id["api"].path == "../checkout/svc/api"
    assert by_id["db"].schema_files == ["../checkout/svc/db/001_init.sql"]
    assert by_id["decisions"].path == "../checkout/svc/docs/adr"
    assert p.path(by_id["api"], "openapi.yaml").resolve() == (tmp_path / "checkout/svc/api/openapi.yaml").resolve()
    failing = {(c.source, c.check) for c in doctor.run(p, env={}, offline=True) if c.status == "FAIL"}
    assert failing == {("target", "base_url")}  # every rebased path resolves


def test_init_out_keeps_an_existing_file_and_refuses_a_folder(tmp_path, capsys):
    make_service(tmp_path / "svc")
    (tmp_path / "work").mkdir()
    assert main(["init", str(tmp_path / "svc"), "--out", str(tmp_path / "work")]) == 1
    assert "is a folder" in capsys.readouterr().err
    out = tmp_path / "work" / "ecvt.yaml"
    assert main(["init", str(tmp_path / "svc"), "--out", str(out)]) == 0
    assert main(["init", str(tmp_path / "svc"), "--out", str(out)]) == 1
    assert main(["init", str(tmp_path / "svc"), "--out", str(out), "--force"]) == 0
    assert main(["init", str(tmp_path / "missing"), "--out", str(tmp_path / "w2" / "ecvt.yaml")]) == 1
    assert not (tmp_path / "w2").exists()


def test_init_finds_test_folders_relative_to_the_repo_source(tmp_path):
    make_service(tmp_path)
    (tmp_path / "tests" / "Api.Tests").mkdir(parents=True)
    (tmp_path / "tests" / "Api.Tests" / "LoansTests.cs").write_text("class LoansTests {}\n")
    (tmp_path / "latest").mkdir()
    (tmp_path / "latest" / "test_x.py").write_text("def test_x(): pass\n")  # not a test folder name
    (tmp_path / "Empty.Tests").mkdir()  # no test file: skipped
    _, data = init_config.write(tmp_path)
    api = next(s for s in data["sources"] if s["id"] == "api")
    assert api["tests"] == ["../tests"]
    out = tmp_path / "work" / "ecvt.yaml"
    init_config.write(tmp_path, out=out)
    p = sources.load(out)
    repo = p.get("api")
    assert p.path(repo, repo.tests[0]).resolve() == (tmp_path / "tests").resolve()


def test_init_then_doctor_only_asks_for_the_target_url(tmp_path):
    make_service(tmp_path)
    init_config.write(tmp_path)
    checks = doctor.run(sources.load(tmp_path), env={}, offline=True)
    failing = {(c.source, c.check) for c in checks if c.status == "FAIL"}
    assert failing == {("target", "base_url")}
