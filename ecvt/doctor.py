"""`ecvt doctor`: check every source in `ecvt.yaml` before ECVT reads it (M8-T2, ADR 0045).

One line per check: PASS, WARN, FAIL, SKIP or STOP. Doctor writes nothing and sends no
source content anywhere. With `--offline` it touches no network or database.

- **repo / docs / integration**: the path exists and parses; a URL is reached with one GET
  (integration) or listed as not checked (a remote repo or document folder: check it out
  and point `path` at it).
- **db**: schema files exist and parse; a live DSN is read from its env var and the
  connection's privileges are read from the catalog. **Doctor stops (exit 3) when the user
  can write** — insert, update, delete, DDL or ownership — and says to give ECVT a
  schema-only user. It never tries a write on a server database; SQLite is probed with a
  no-op write inside a rolled-back transaction.
- **target**: the base URL resolves, each named credential is set, the URL answers, and an
  OAuth2 client can get a token. `environment: prod` is a warning (M8-T4 limits prod to
  safe methods).

Exit: 0 all PASS / WARN / SKIP · 1 a FAIL · 3 a STOP. A DSN or credential value never
appears in the output.
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from ecvt import sources

STATUSES = ("PASS", "WARN", "SKIP", "FAIL", "STOP")
TIMEOUT_S = 10


@dataclass(frozen=True)
class Check:
    source: str
    check: str
    status: str
    detail: str = ""


class WritePermission(RuntimeError):
    """The database user can change data or schema. ECVT reads schema only."""


# --- database privilege probes (read the catalog; never write)

POSTGRES_QUERIES = {
    "role": "SELECT rolsuper OR rolcreaterole OR rolcreatedb FROM pg_roles WHERE rolname = current_user",
    "tables": (
        "SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND n.nspname NOT LIKE 'pg_toast%' AND (has_table_privilege(c.oid, 'INSERT') "
        "OR has_table_privilege(c.oid, 'UPDATE') OR has_table_privilege(c.oid, 'DELETE') "
        "OR has_table_privilege(c.oid, 'TRUNCATE')) ORDER BY 1 LIMIT 5"
    ),
    "schemas": (
        "SELECT nspname FROM pg_namespace WHERE nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND nspname NOT LIKE 'pg\\_%' AND has_schema_privilege(oid, 'CREATE') ORDER BY 1 LIMIT 5"
    ),
}
MYSQL_WRITE = re.compile(
    r"\b(ALL PRIVILEGES|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|INDEX|TRIGGER|EVENT|SUPER)\b", re.IGNORECASE
)
MSSQL_WRITE = {
    "INSERT", "UPDATE", "DELETE", "ALTER", "CONTROL", "TAKE OWNERSHIP", "CREATE TABLE", "CREATE VIEW",
    "CREATE PROCEDURE", "CREATE FUNCTION", "CREATE SCHEMA", "ALTER ANY SCHEMA", "ALTER ANY USER",
}  # fmt: skip


def dialect(dsn: str) -> str:
    scheme = urllib.parse.urlsplit(dsn).scheme.split("+")[0].lower()
    aliases = {"postgres": "postgresql", "postgresql": "postgresql", "mysql": "mysql", "mariadb": "mysql",
               "mssql": "mssql", "sqlserver": "mssql", "sqlite": "sqlite"}  # fmt: skip
    if scheme in aliases:
        return aliases[scheme]
    if "driver=" in dsn.lower() or "server=" in dsn.lower():
        return "mssql"  # an ODBC connection string
    raise ValueError("unknown database scheme; use postgresql://, mysql://, mssql:// or sqlite:///")


def write_grants(kind: str, conn: Any) -> list[str]:
    """What this connection may change, read from the catalog. Empty = schema-only."""
    cur = conn.cursor()
    found: list[str] = []
    if kind == "postgresql":
        cur.execute(POSTGRES_QUERIES["role"])
        row = cur.fetchone()
        if row and row[0]:
            found.append("role is superuser or may create roles / databases")
        cur.execute(POSTGRES_QUERIES["tables"])
        found += [f"may insert / update / delete / truncate {r[0]}" for r in cur.fetchall()]
        cur.execute(POSTGRES_QUERIES["schemas"])
        found += [f"may create in schema {r[0]}" for r in cur.fetchall()]
    elif kind == "mysql":
        cur.execute("SHOW GRANTS FOR CURRENT_USER()")
        for (grant,) in cur.fetchall():
            privileges = str(grant).split(" ON ", 1)[0]
            if MYSQL_WRITE.search(privileges):
                found.append(f"grant: {privileges.strip()}")
    elif kind == "mssql":
        cur.execute("SELECT IS_SRVROLEMEMBER('sysadmin')")
        row = cur.fetchone()
        if row and row[0] == 1:
            found.append("login is sysadmin")
        cur.execute("SELECT permission_name FROM fn_my_permissions(NULL, 'DATABASE')")
        found += [f"database permission {r[0]}" for r in cur.fetchall() if str(r[0]).upper() in MSSQL_WRITE]
    elif kind == "sqlite":
        version = cur.execute("PRAGMA user_version").fetchone()[0]
        cur.execute("BEGIN")
        try:
            cur.execute(f"PRAGMA user_version = {int(version)}")  # same value, rolled back
            found.append("the database file is opened writable (use ?mode=ro)")
        except sqlite3.OperationalError:
            pass
        finally:
            cur.execute("ROLLBACK")
    return found


def connect(dsn: str) -> tuple[str, Any]:
    """Open the DSN with the dialect's driver. Raises ImportError naming the package to install."""
    kind = dialect(dsn)
    if kind == "sqlite":
        path = dsn.split(":///", 1)[1] if ":///" in dsn else dsn.split(":", 1)[1]
        file, _, query = path.partition("?")
        return kind, sqlite3.connect(f"file:{file}?{query}" if query else f"file:{file}", uri=True,
                                     isolation_level=None)  # fmt: skip
    if kind == "postgresql":
        try:
            import psycopg  # type: ignore[import-not-found]

            return kind, psycopg.connect(dsn.replace("+psycopg", ""), connect_timeout=TIMEOUT_S)
        except ImportError:
            import psycopg2  # type: ignore[import-not-found]

            return kind, psycopg2.connect(dsn.replace("+psycopg2", ""), connect_timeout=TIMEOUT_S)
    url = urllib.parse.urlsplit(dsn)
    if kind == "mysql":
        import pymysql  # type: ignore[import-not-found]

        return kind, pymysql.connect(host=url.hostname, port=url.port or 3306, user=urllib.parse.unquote(url.username or ""),
                                     password=urllib.parse.unquote(url.password or ""),
                                     database=url.path.lstrip("/") or None, connect_timeout=TIMEOUT_S)  # fmt: skip
    if "://" in dsn:
        raise ValueError("SQL Server: give an ODBC connection string (Driver=…;Server=…), not a URL")
    import pyodbc  # type: ignore[import-not-found]

    return kind, pyodbc.connect(dsn, timeout=TIMEOUT_S, readonly=True)


DRIVERS = {"postgresql": "psycopg[binary]", "mysql": "pymysql", "mssql": "pyodbc (an ODBC connection string)"}


def _scrub(message: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "<hidden>")
    return message


# --- per source


def _check_repo(project: sources.Project, s: Any, out: list[Check]) -> None:
    if s.url is not None:
        out.append(Check(s.id, "location", "SKIP", "remote repo is not fetched; check it out and use `path`"))
        return
    root = project.path(s)
    if not root.is_dir():
        out.append(Check(s.id, "location", "FAIL", f"{root} is not a folder"))
        return
    out.append(Check(s.id, "location", "PASS", s.path))
    if s.contract:
        out.append(_contract(s.id, project.path(s, s.contract)))
    for name in s.config:
        path = project.path(s, name)
        out.append(Check(s.id, f"config {name}", "PASS" if path.is_file() else "FAIL",
                         "" if path.is_file() else f"{path} not found"))  # fmt: skip


def _contract(source_id: str, path: Path) -> Check:
    if not path.is_file():
        return Check(source_id, "contract", "FAIL", f"{path} not found")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return Check(source_id, "contract", "FAIL", f"{path.name} does not parse ({type(exc).__name__})")
    if not isinstance(data, dict) or not ("openapi" in data or "swagger" in data):
        return Check(source_id, "contract", "FAIL", f"{path.name} has no `openapi` / `swagger` key")
    methods = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}
    paths = data.get("paths") or {}
    count = sum(1 for v in paths.values() if isinstance(v, dict) for m in v if str(m).lower() in methods)
    return Check(source_id, "contract", "PASS", f"{path.name}: {len(paths)} paths, {count} operations")


def _check_docs(project: sources.Project, s: Any, out: list[Check]) -> None:
    if s.url is not None:
        out.append(Check(s.id, "location", "SKIP", "URL documents are not fetched yet; check them out and use `path`"))
        return
    files = project.doc_files(s) if project.path(s).exists() else []
    out.append(Check(s.id, "location", "PASS" if files else "FAIL",
                     f"{len(files)} file(s) matching {s.glob}" if files else f"no {s.glob} under {project.path(s)}"))  # fmt: skip


def _check_db(project: sources.Project, s: Any, out: list[Check], env: Mapping[str, str], offline: bool,
              connector: Callable[[str], tuple[str, Any]]) -> None:  # fmt: skip
    if s.rows:
        out.append(Check(s.id, "rows", "WARN", "row reading is on; rows reach a model only redacted"))
    for path in project.schema_files(s):
        if not path.is_file():
            out.append(Check(s.id, f"schema {path.name}", "FAIL", f"{path} not found"))
            continue
        try:
            from ecvt.adapters.sql import SQLAdapter

            SQLAdapter.from_files([path])
            out.append(Check(s.id, f"schema {path.name}", "PASS", "parses"))
        except Exception as exc:  # noqa: BLE001 - any parse failure is a finding
            out.append(Check(s.id, f"schema {path.name}", "FAIL", f"does not parse: {type(exc).__name__}"))
    if not s.dsn_env:
        return
    dsn = env.get(s.dsn_env, "")
    if not dsn:
        out.append(Check(s.id, "dsn", "FAIL", f"${s.dsn_env} is not set"))
        return
    if offline:
        out.append(Check(s.id, "privileges", "SKIP", "--offline: database not contacted"))
        return
    try:
        kind, conn = connector(dsn)
    except ImportError:
        kind = dialect(dsn)
        out.append(Check(s.id, "connect", "FAIL", f"no driver for {kind}: pip install {DRIVERS.get(kind, kind)}"))
        return
    except Exception as exc:  # noqa: BLE001 - reported, never raised with the DSN in it
        out.append(Check(s.id, "connect", "FAIL", _scrub(f"{type(exc).__name__}: {exc}", dsn)))
        return
    try:
        grants = write_grants(kind, conn)
    except Exception as exc:  # noqa: BLE001
        out.append(Check(s.id, "privileges", "FAIL", _scrub(f"could not read privileges: {exc}", dsn)))
        return
    finally:
        conn.close()
    out.append(Check(s.id, "connect", "PASS", f"{kind}, schema readable"))
    if grants:
        shown = "; ".join(grants[:5]) + (f" (+{len(grants) - 5})" if len(grants) > 5 else "")
        out.append(Check(s.id, "privileges", "STOP",
                         f"this user can write: {shown}. Give ECVT a schema-only user (ADR 0045)"))  # fmt: skip
    else:
        out.append(Check(s.id, "privileges", "PASS", "schema only, no write permission"))


def _get(url: str, headers: Mapping[str, str], opener: Callable[..., Any]) -> tuple[int | None, str]:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with opener(request, timeout=TIMEOUT_S) as response:
            return int(response.status), ""
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, str(getattr(exc, "reason", exc))


def _check_integration(project: sources.Project, s: Any, out: list[Check], offline: bool,
                       opener: Callable[..., Any]) -> None:  # fmt: skip
    if s.path is not None:
        path = project.path(s)
        out.append(_contract(s.id, path) if s.kind == "openapi"
                   else Check(s.id, "location", "PASS" if path.exists() else "FAIL", str(path)))  # fmt: skip
        return
    if offline:
        out.append(Check(s.id, "reachable", "SKIP", "--offline"))
        return
    status, error = _get(s.url, {}, opener)
    if status is None:
        out.append(Check(s.id, "reachable", "FAIL", error))
    elif status in (401, 403):
        out.append(Check(s.id, "reachable", "WARN", f"HTTP {status}: the contract needs a credential to read"))
    else:
        out.append(Check(s.id, "reachable", "PASS" if status < 400 else "FAIL", f"HTTP {status}"))


def _check_target(s: Any, out: list[Check], env: Mapping[str, str], offline: bool,
                  opener: Callable[..., Any]) -> None:  # fmt: skip
    if s.environment == "prod":
        out.append(Check(s.id, "environment", "WARN", "prod: replay is limited to GET / HEAD / OPTIONS (M8-T4)"))
    else:
        out.append(Check(s.id, "environment", "PASS", s.environment))
    creds = {f: n for f, n in s.credential_envs().items() if f != "base_url_env"}  # the URL is checked below
    missing = [name for name in creds.values() if not env.get(name)]
    out.append(Check(s.id, "credentials", "FAIL" if missing else "PASS",
                     f"not set: {', '.join('$' + m for m in missing)}" if missing
                     else f"{len(creds)} env var(s) set"))  # fmt: skip
    try:
        base = sources.target_base_url(s, env)
    except sources.CredentialMissing as exc:
        out.append(Check(s.id, "base_url", "FAIL", str(exc)))
        return
    if offline:
        out.append(Check(s.id, "reachable", "SKIP", "--offline"))
        return
    headers: dict[str, str] = {}
    if not missing:
        try:
            headers = sources.auth_headers(s, env=env, opener=opener) if s.auth.type != "role_users" else {}
            if s.auth.type == "oauth2_client_credentials":
                out.append(Check(s.id, "token", "PASS", "the token endpoint issued a token"))
        except Exception as exc:  # noqa: BLE001
            secrets = [env.get(n, "") for n in creds.values()]
            out.append(Check(s.id, "token", "FAIL", _scrub(f"{type(exc).__name__}: {exc}", *secrets)))
    status, error = _get(base, headers, opener)
    if status is None:
        out.append(Check(s.id, "reachable", "FAIL", error))
    else:
        out.append(Check(s.id, "reachable", "PASS", f"HTTP {status} from the base URL"))


def run(project: sources.Project, *, env: Mapping[str, str], offline: bool = False,
        opener: Callable[..., Any] | None = None,
        connector: Callable[[str], tuple[str, Any]] | None = None) -> list[Check]:  # fmt: skip
    """Every check for every source, in file order."""
    opener = opener or urllib.request.urlopen
    connector = connector or connect
    out: list[Check] = []
    for s in project.sources:
        for field, name in s.credential_envs().items():
            if s.type in ("repo", "docs", "integration") and not env.get(name):
                out.append(Check(s.id, field, "FAIL", f"${name} is not set"))
        if s.type == "repo":
            _check_repo(project, s, out)
        elif s.type == "docs":
            _check_docs(project, s, out)
        elif s.type == "db":
            _check_db(project, s, out, env, offline, connector)
        elif s.type == "integration":
            _check_integration(project, s, out, offline, opener)
        elif s.type == "target":
            _check_target(s, out, env, offline, opener)
        out.append(Check(s.id, "send_to_model", "PASS", s.send_to_model))
    return out


def exit_code(checks: list[Check]) -> int:
    statuses = {c.status for c in checks}
    return 3 if "STOP" in statuses else 1 if "FAIL" in statuses else 0


def render(checks: list[Check], project: sources.Project, as_json: bool = False) -> str:
    if as_json:
        return json.dumps({"project": project.name, "exit": exit_code(checks),
                           "checks": [asdict(c) for c in checks]}, indent=2)  # fmt: skip
    lines = [f"{project.file} · project {project.name}"]
    lines += [f"  {c.status:<4}  {c.source:<14} {c.check:<18} {c.detail}".rstrip() for c in checks]
    counts = {s: sum(c.status == s for c in checks) for s in STATUSES}
    summary = " · ".join(f"{n} {s}" for s, n in counts.items() if n)
    verdict = {3: "STOP: fix the privileges above before ECVT reads this system",
               1: "FAIL: fix the checks above", 0: "OK"}[exit_code(checks)]  # fmt: skip
    lines.append(f"{verdict} ({summary})")
    return "\n".join(lines)
