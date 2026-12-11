"""`ecvt init`: write a first `ecvt.yaml` from what a project folder holds (M8-T2, ADR 0045).

It looks, without reading content beyond file names, for:
- an OpenAPI contract (`openapi.*`, `swagger.*`, up to three levels down);
- the service's config files (`config.*`, `appsettings*.json`, `application.*`);
- DDL files and migrations (`*.sql` in the root, `db/`, `schema/`, `migrations/`, `sql/`;
  Alembic `*/versions/*.py`);
- decision and integration document folders (`docs/adr`, `docs/decisions`, `adr/`,
  `docs/integrations`).

Every source is written with `send_to_model: false`: the owner opens what may reach a
model. The target gets `base_url_env` and `environment: dev`; auth is left `none` for the
owner to fill. The file is checked by the same loader before it is written, and an
existing `ecvt.yaml` is kept unless `--force`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ecvt import sources

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "build", "dist", "bin", "obj", "__pycache__", "runs"}
CONTRACT = re.compile(r"^(openapi|swagger)\.(json|ya?ml)$", re.IGNORECASE)
CONFIG = re.compile(r"^(config\.(ya?ml|json)|appsettings(\.[\w-]+)?\.json|application(-[\w-]+)?\.(ya?ml|properties))$",
                    re.IGNORECASE)  # fmt: skip
SQL_DIRS = ("", "db", "schema", "migrations", "sql")
DECISION_DIRS = ("docs/adr", "docs/decisions", "docs/architecture/decisions", "adr", "decisions")
INTEGRATION_DIRS = ("docs/integrations", "docs/integration", "integrations")

HEADER = """\
# ECVT project config (ADR 0045), written by `ecvt init`. Check it, then run `ecvt doctor`.
# - Credentials are env var NAMES (fields ending in _env), never values.
# - send_to_model is false everywhere: open what may reach a model provider
#   (false | redacted | true), source by source.
# - A live database: `dsn_env: <ENV NAME>` with a schema-only user; doctor stops if it can write.
# - Target auth: none | api_key | oauth2_client_credentials | role_users (setup/ecvt-yaml.md).
"""


def _walk(root: Path, depth: int = 3) -> list[Path]:
    found: list[Path] = []

    def visit(folder: Path, level: int) -> None:
        for entry in sorted(folder.iterdir()):
            if entry.is_dir() and entry.name not in SKIP_DIRS and not entry.name.startswith(".") and level < depth:
                visit(entry, level + 1)
            elif entry.is_file():
                found.append(entry)

    visit(root, 0)
    return found


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_") or "project"
    return slug if slug[0].isalpha() else f"p-{slug}"


def discover(root: Path) -> dict[str, Any]:
    """The config `init` would write for this folder, as data."""
    root = root.resolve()
    files = _walk(root)
    rel = [f.relative_to(root) for f in files]
    contracts = sorted((p for p in rel if CONTRACT.match(p.name)), key=lambda p: (len(p.parts), str(p)))
    project = _slug(root.name)
    out: list[dict[str, Any]] = []
    if contracts:
        contract = contracts[0]
        base = contract.parent
        configs = sorted(str(p.relative_to(base)) for p in rel if p.parent == base and CONFIG.match(p.name))
        out.append({"id": "api", "type": "repo", "path": str(base) if str(base) != "." else ".",
                    "contract": contract.name, **({"config": configs[:1]} if configs else {}),
                    "send_to_model": False})  # fmt: skip
    ddl = [str(p) for p in rel if p.suffix.lower() == ".sql" and str(p.parent) in {d or "." for d in SQL_DIRS}]
    alembic = [str(p) for p in rel if p.suffix == ".py" and p.parent.name == "versions" and len(p.parts) >= 3]
    if ddl or alembic:
        out.append({"id": "db", "type": "db", "schema_files": sorted(ddl) + sorted(alembic), "send_to_model": False})
    for kind, folders in (("decision", DECISION_DIRS), ("integration", INTEGRATION_DIRS)):
        for folder in folders:
            if (root / folder).is_dir() and any((root / folder).glob("*.md")):
                out.append({"id": f"{kind}s", "type": "docs", "path": folder, "kind": kind, "send_to_model": False})
                break
    env_prefix = re.sub(r"[^A-Z0-9]+", "_", project.upper()).strip("_") or "TARGET"
    out.append({"id": "target", "type": "target", "base_url_env": f"{env_prefix}_BASE_URL",
                "environment": "dev", "auth": {"type": "none"}})  # fmt: skip
    return {"version": 1, "project": project, "sources": out}


def write(root: Path, *, force: bool = False) -> tuple[Path, dict[str, Any]]:
    root = Path(root)
    target = root / sources.CONFIG_FILE
    if target.exists() and not force:
        raise FileExistsError(f"{target} exists; keep it, or pass --force to replace it")
    data = discover(root)
    sources.parse(data, root=root.resolve(), file=target)  # the loader's rules hold before writing
    text = HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    target.write_text(text, encoding="utf-8")
    return target, data
