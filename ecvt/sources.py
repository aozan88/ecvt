"""The access layer: `ecvt.yaml` `sources:` names what ECVT may read, and how (ADR 0045, M8-T1).

One file at the target project's root lists every input as a source:

- `repo`: a checkout (path) or a remote (url); its contract and config files;
- `docs`: a folder or URL of decision / integration documents;
- `db`: a database, schema only. Live through a DSN read from an env var, or offline
  from DDL / migration files. Row reading is off unless `rows: true`;
- `integration`: an external contract (OpenAPI) or a webhook contract;
- `target`: the API ECVT replays against, its environment and its auth (API key, OAuth2
  client credentials, or one test user per role).

Every source has `id`, `type`, `send_to_model` (`false` | `redacted` | `true`, default
`false`) and an optional `owner`.

Credentials never enter the file. A field that names a credential ends in `_env` and
holds the *name* of an environment variable; the value is read when it is used
(`credential()`), never stored on a model, never printed. A value that looks like a
secret anywhere in the file is refused with its location, not its text.

This module only reads and checks the file. Adapters receive what it resolves; none
opens a path, URL or DSN by itself. `ecvt doctor` (M8-T2) checks reachability and
privilege; egress (M8-T3) reads `send_to_model`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from ecvt.test_data import TestDataContract

CONFIG_FILE = "ecvt.yaml"
CONFIG_VERSION = 1

ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
SOURCE_ID = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")

# What a secret looks like when someone pastes one where an env name belongs. Matched on
# every string in the file; the message names the field, never the text.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a password in a URL", re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^@\s/]+@", re.IGNORECASE)),
    ("an Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}")),
    ("an API key (sk-)", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("a GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("an AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("a bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("a JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")),
)
# Keys that would carry a credential value. `ecvt.yaml` has none: credentials are `*_env`.
SECRET_KEYS = re.compile(r"(^|_)(password|passwd|secret|token|api_?key|apikey|dsn|credential)s?$", re.IGNORECASE)

SendToModel = Literal["false", "redacted", "true"]


class SourcesError(ValueError):
    """`ecvt.yaml` cannot be used as written. The message never quotes a secret."""


class CredentialMissing(LookupError):
    """A source names an env var that is not set in this process."""


def _env_name(value: str | None) -> str | None:
    if value is not None and not ENV_NAME.match(value):
        raise ValueError(f"must be an environment variable name (A-Z, 0-9, _), not a value: {_hint(value)}")
    return value


def _hint(value: str) -> str:
    """Enough to find the field, never the text: a credential pasted here stays unseen."""
    return f"<{len(value)} characters>"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Source(_Model):
    id: str
    owner: str | None = None
    send_to_model: SendToModel = "false"

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not SOURCE_ID.match(value):
            raise ValueError("lowercase letters, digits, - and _, starting with a letter")
        return value

    @field_validator("send_to_model", mode="before")
    @classmethod
    def _send(cls, value: Any) -> Any:
        return str(value).lower() if isinstance(value, bool) else value

    def credential_envs(self) -> dict[str, str]:
        """Every env var this source names, by field path (for doctor and `ecvt sources`)."""
        found: dict[str, str] = {}

        def walk(prefix: str, node: Any) -> None:
            if isinstance(node, BaseModel):
                for name in type(node).model_fields:
                    walk(f"{prefix}.{name}" if prefix else name, getattr(node, name))
            elif isinstance(node, dict):
                for key, value in node.items():
                    walk(f"{prefix}.{key}", value)
            elif isinstance(node, str) and prefix.endswith("_env"):
                found[prefix] = node

        walk("", self)
        return found


class _Located(_Source):
    """A source found at a local path or a URL: exactly one of the two."""

    path: str | None = None
    url: str | None = None
    credential_env: str | None = None

    check_env = field_validator("credential_env")(lambda cls, v: _env_name(v))

    @model_validator(mode="after")
    def _one_location(self) -> _Located:
        if (self.path is None) == (self.url is None):
            raise ValueError("give exactly one of `path` or `url`")
        if self.url is not None and urllib.parse.urlsplit(self.url).scheme not in ("http", "https", "git", "ssh"):
            raise ValueError("`url` must be http(s), git or ssh")
        return self


class RepoSource(_Located):
    type: Literal["repo"]
    contract: str | None = None  # OpenAPI file, relative to the repo
    config: list[str] = Field(default_factory=list)  # config files the service reads
    tests: list[str] = Field(default_factory=list)  # existing tests (files or folders), M8-T8
    flags: list[str] = Field(default_factory=list)  # feature-flag files (flagd / `flags:`), M8-T9
    schedules: list[str] = Field(default_factory=list)  # crontab, Kubernetes CronJob or `schedules:`, M8-T9


class DocsSource(_Located):
    type: Literal["docs"]
    kind: Literal["decision", "integration"] = "decision"
    glob: str = "*.md"


class DbSource(_Source):
    type: Literal["db"]
    dsn_env: str | None = None
    schema_files: list[str] = Field(default_factory=list)  # DDL (.sql) / Alembic (.py), in order
    objects: list[Literal["tables", "columns", "constraints", "procedures", "views", "triggers"]] = Field(
        default_factory=lambda: ["tables", "columns", "constraints", "procedures", "views", "triggers"]
    )
    rows: bool = False

    check_env = field_validator("dsn_env")(lambda cls, v: _env_name(v))

    @model_validator(mode="after")
    def _shape(self) -> DbSource:
        if self.dsn_env is None and not self.schema_files:
            raise ValueError("give `dsn_env` (live, schema only) or `schema_files` (offline)")
        if self.rows and self.send_to_model == "true":
            raise ValueError("rows never reach a model unredacted: use send_to_model: redacted or false")
        return self


class IntegrationSource(_Located):
    type: Literal["integration"]
    kind: Literal["openapi", "webhook"] = "openapi"


class ApiKeyAuth(_Model):
    type: Literal["api_key"]
    key_env: str
    header: str = "X-API-Key"

    check_env = field_validator("key_env")(lambda cls, v: _env_name(v))


class OAuth2ClientCredentials(_Model):
    type: Literal["oauth2_client_credentials"]
    token_url: str
    client_id_env: str
    client_secret_env: str
    scope: str | None = None

    check_env = field_validator("client_id_env", "client_secret_env")(lambda cls, v: _env_name(v))


class RoleUser(_Model):
    username_env: str
    password_env: str

    check_env = field_validator("username_env", "password_env")(lambda cls, v: _env_name(v))


class RoleUsersAuth(_Model):
    type: Literal["role_users"]
    users: dict[str, RoleUser]

    @field_validator("users")
    @classmethod
    def _some(cls, value: dict[str, RoleUser]) -> dict[str, RoleUser]:
        if not value:
            raise ValueError("name at least one role")
        return value


class NoAuth(_Model):
    type: Literal["none"]


Auth = Annotated[ApiKeyAuth | OAuth2ClientCredentials | RoleUsersAuth | NoAuth, Field(discriminator="type")]


class TargetSource(_Source):
    type: Literal["target"]
    base_url: str | None = None
    base_url_env: str | None = None
    environment: Literal["dev", "staging", "prod"]  # no default: prod must be said (M8-T4)
    auth: Auth = Field(default_factory=lambda: NoAuth(type="none"))
    allowed_hosts: list[str] = Field(default_factory=list)  # besides the base URL's own host (M8-T4)
    rate_limit_per_s: float | None = Field(default=None, gt=0)  # default by environment (M8-T4)
    test_data: TestDataContract | None = None  # prefix, created resources, cleanup (M8-T5)

    check_env = field_validator("base_url_env")(lambda cls, v: _env_name(v))

    @model_validator(mode="after")
    def _one_url(self) -> TargetSource:
        if (self.base_url is None) == (self.base_url_env is None):
            raise ValueError("give exactly one of `base_url` or `base_url_env`")
        if self.base_url is not None and urllib.parse.urlsplit(self.base_url).scheme not in ("http", "https"):
            raise ValueError("`base_url` must be http(s)")
        return self


Source = Annotated[
    RepoSource | DocsSource | DbSource | IntegrationSource | TargetSource, Field(discriminator="type")
]


class AuditSettings(_Model):
    """`audit:` in ecvt.yaml (M8-T7, ADR 0046): how long a run's audit.jsonl is kept."""

    retention_days: int | None = Field(default=None, ge=1)  # None: keep every file


class BudgetSettings(_Model):
    """`budget:` in ecvt.yaml (M8-T10): spend caps; reached, the model is off and the
    walk goes on (`ecvt/budget.py`)."""

    run_max_usd: float | None = Field(default=None, ge=0)  # one command
    day_max_usd: float | None = Field(default=None, ge=0)  # every command of the project on one UTC day
    ledger: str | None = None  # the day ledger, relative to ecvt.yaml (default runs/budget-ledger.jsonl)


class ProjectConfig(_Model):
    version: Literal[1]
    project: str
    sources: list[Source]
    audit: AuditSettings | None = None
    budget: BudgetSettings | None = None

    @field_validator("sources")
    @classmethod
    def _unique(cls, value: list[Any]) -> list[Any]:
        ids = [s.id for s in value]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate source id: {', '.join(dupes)}")
        return value


class Project:
    """A loaded `ecvt.yaml`: its sources, resolved against the file's folder."""

    def __init__(self, config: ProjectConfig, root: Path, file: Path | None = None) -> None:
        self.config = config
        self.root = root
        self.file = file

    @property
    def name(self) -> str:
        return self.config.project

    @property
    def sources(self) -> list[Any]:
        return list(self.config.sources)

    def get(self, source_id: str) -> Any:
        for source in self.config.sources:
            if source.id == source_id:
                return source
        raise SourcesError(f"no source {source_id!r} in {self.file or CONFIG_FILE}")

    def of_type(self, kind: str) -> list[Any]:
        return [s for s in self.config.sources if s.type == kind]

    def path(self, source: Any, relative: str | None = None) -> Path:
        """A local source's path (or a file inside it), resolved against `ecvt.yaml`'s folder."""
        if getattr(source, "path", None) is None:
            raise SourcesError(f"source {source.id!r} is a URL; it has no local path")
        base = Path(source.path)
        base = base if base.is_absolute() else self.root / base
        return base / relative if relative else base

    def schema_files(self, source: DbSource) -> list[Path]:
        return [p if p.is_absolute() else self.root / p for p in map(Path, source.schema_files)]

    def doc_files(self, source: DocsSource) -> list[Path]:
        folder = self.path(source)
        return [folder] if folder.is_file() else sorted(p for p in folder.glob(source.glob) if p.is_file())

    def send_to_model(self, source_id: str) -> str:
        """What of this source may reach a model provider: `false`, `redacted` or `true` (M8-T3)."""
        return str(self.get(source_id).send_to_model)

    def describe(self, env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        """One row per source, safe to print: env var names and whether each is set, never a value."""
        env = os.environ if env is None else env
        rows = []
        for source in self.config.sources:
            location = getattr(source, "path", None) or getattr(source, "url", None)
            if source.type == "db":
                location = f"env {source.dsn_env}" if source.dsn_env else ", ".join(source.schema_files)
            if source.type == "target":
                location = source.base_url or f"env {source.base_url_env}"
            rows.append({
                "id": source.id,
                "type": source.type,
                "location": location,
                "send_to_model": source.send_to_model,
                "owner": source.owner,
                "credentials": {field: {"env": name, "set": bool(env.get(name))}
                                for field, name in source.credential_envs().items()},
                **({"environment": source.environment, "auth": source.auth.type} if source.type == "target" else {}),
                **({"rows": source.rows} if source.type == "db" else {}),
            })  # fmt: skip
        return rows


def credential(name: str, env: Mapping[str, str] | None = None) -> str:
    """The value of a credential env var, read at the moment of use. Never stored on a source."""
    env = os.environ if env is None else env
    value = env.get(name)
    if not value:
        raise CredentialMissing(f"environment variable {name} is not set")
    return value


def target_base_url(source: TargetSource, env: Mapping[str, str] | None = None) -> str:
    return source.base_url or credential(str(source.base_url_env), env)


def auth_headers(source: TargetSource, *, role: str | None = None, env: Mapping[str, str] | None = None,
                 opener: Any = None) -> dict[str, str]:  # fmt: skip
    """The headers one request to the target carries. API key: its header. OAuth2 client
    credentials: one token request, then `Authorization: Bearer`. Role users: HTTP Basic
    for `role` (the plugin may log in otherwise; it reads `role_credentials`)."""
    auth = source.auth
    if isinstance(auth, NoAuth):
        return {}
    if isinstance(auth, ApiKeyAuth):
        return {auth.header: credential(auth.key_env, env)}
    if isinstance(auth, OAuth2ClientCredentials):
        return {"Authorization": f"Bearer {oauth2_token(auth, env=env, opener=opener)}"}
    import base64

    user, password = role_credentials(source, role, env=env)
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def role_credentials(source: TargetSource, role: str | None, env: Mapping[str, str] | None = None) -> tuple[str, str]:
    auth = source.auth
    if not isinstance(auth, RoleUsersAuth):
        raise SourcesError(f"target {source.id!r} has no role users")
    if role is None:
        if len(auth.users) != 1:
            raise SourcesError(f"target {source.id!r} has several roles; name one: {', '.join(sorted(auth.users))}")
        role = next(iter(auth.users))
    if role not in auth.users:
        raise SourcesError(f"target {source.id!r} has no role {role!r}")
    user = auth.users[role]
    return credential(user.username_env, env), credential(user.password_env, env)


def oauth2_token(auth: OAuth2ClientCredentials, *, env: Mapping[str, str] | None = None, opener: Any = None) -> str:
    """One client-credentials grant (RFC 6749 § 4.4). The secret is sent in the body to the
    token URL only, and the token is returned to the caller, not kept."""
    form = {"grant_type": "client_credentials", "client_id": credential(auth.client_id_env, env),
            "client_secret": credential(auth.client_secret_env, env)}  # fmt: skip
    if auth.scope:
        form["scope"] = auth.scope
    request = urllib.request.Request(auth.token_url, data=urllib.parse.urlencode(form).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})  # fmt: skip
    with (opener or urllib.request.urlopen)(request, timeout=30) as response:
        body = json.loads(response.read().decode())
    token = body.get("access_token")
    if not token:
        raise SourcesError(f"the token endpoint of {auth.token_url} returned no access_token")
    return str(token)


def find_secrets(data: Any, path: str = "") -> list[str]:
    """Where in the parsed file a credential value sits: `<field path>: <what it looks like>`."""
    found: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            where = f"{path}.{key}" if path else str(key)
            if SECRET_KEYS.search(str(key)) and isinstance(value, str | int) and value != "":
                found.append(f"{where}: a credential value under a credential key (use `{key}_env`)")
            found += find_secrets(value, where)
    elif isinstance(data, list):
        for i, value in enumerate(data):
            found += find_secrets(value, f"{path}[{i}]")
    elif isinstance(data, str):
        found += [f"{path}: looks like {what}" for what, pattern in SECRET_PATTERNS if pattern.search(data)]
    return found


def parse(data: Any, root: Path, file: Path | None = None) -> Project:
    where = file or CONFIG_FILE
    if not isinstance(data, dict):
        raise SourcesError(f"{where}: expected a mapping with `version`, `project`, `sources`")
    secrets = find_secrets(data)
    if secrets:
        raise SourcesError(f"{where}: credentials belong in the environment, not the config:\n  "
                           + "\n  ".join(secrets))  # fmt: skip
    try:
        config = ProjectConfig.model_validate(data)
    except ValidationError as exc:
        lines = []
        for err in exc.errors(include_input=False, include_url=False):
            loc = ".".join(str(p) for p in err["loc"])
            lines.append(f"{loc}: {err['msg']}")
        raise SourcesError(f"{where}:\n  " + "\n  ".join(lines)) from None
    return Project(config, root=root, file=file)


def load(path: str | Path = CONFIG_FILE) -> Project:
    """Read and check `ecvt.yaml`. Paths in it are relative to its folder."""
    file = Path(path)
    if file.is_dir():
        file = file / CONFIG_FILE
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SourcesError(f"cannot read {file}: {exc.strerror}") from None
    except yaml.YAMLError as exc:
        raise SourcesError(f"{file}: not valid YAML ({type(exc).__name__})") from None
    return parse(data, root=file.resolve().parent, file=file)
