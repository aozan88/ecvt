# Setup — Langfuse (self-hosted run traces)

> Requires `Docker.md` first. Decision: ADR 0024. Optional: ECVT runs the same
> without it.

`ecvt run` can send each run as one OpenTelemetry trace: run → stage →
scenario / model call, with latency, tokens and cost on every model call. Any
OTLP backend works; this page sets up a local Langfuse.

## 1. Secrets

`setup/langfuse/.env` is git-ignored. Generate it once:

```bash
cd setup/langfuse && umask 077 && r(){ openssl rand -hex ${1:-16}; } && cat > .env <<EOF
POSTGRES_PASSWORD=$(r)
CLICKHOUSE_PASSWORD=$(r)
REDIS_AUTH=$(r)
SALT=$(r)
NEXTAUTH_SECRET=$(r 32)
ENCRYPTION_KEY=$(r 32)
LANGFUSE_PUBLIC_KEY=pk-lf-$(r)
LANGFUSE_SECRET_KEY=sk-lf-$(r)
LANGFUSE_USER_PASSWORD=$(r 12)
EOF
```

The first start creates the org, the `ecvt` project with these keys, and a user
`admin@ecvt.local` with `LANGFUSE_USER_PASSWORD`.

## 2. Start

```bash
docker compose -f setup/langfuse/docker-compose.yml up -d
curl -s http://127.0.0.1:3000/api/public/health    # {"status":"OK",...} after ~1 min
```

Six containers: Langfuse web and worker, Postgres, ClickHouse, Redis, and
SeaweedFS as the S3 store. Every port is bound to 127.0.0.1. `LANGFUSE_IMAGE_TAG`
pins a version (default `4`).

## 3. Point ECVT at it

```bash
set -a; . setup/langfuse/.env; set +a
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:3000/api/public/otel
export OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic%20$(printf '%s:%s' \
  "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64 | tr -d '\n')"
ecvt run --target examples/wallet-api
```

Open http://localhost:3000 → Tracing. Each run also writes `trace.json` to its
run directory. `ECVT_TRACE_SESSION=<name>` groups runs into one session;
`scripts/n_run.py` sets it to its `--label`.

Unset `OTEL_EXPORTER_OTLP_ENDPOINT` to turn tracing off.

## What is in a trace

| Span | Attributes |
|---|---|
| `ecvt run` / `ecvt run --manager` | target, plugin, run dir, scenarios, verdict counts, cost, tokens |
| `generate`, `execute`, `evaluate` / `stage <name>` | stage, attempt |
| `scenario <id>` | category, outcome, request count |
| `judge <id>` | scenario id |
| model call (tool name) | `gen_ai.*`: model, tokens, cost, finish reason; attempt |

No prompt or response text is sent (ADR 0024).

## Common issues

| Symptom | Fix |
|---|---|
| `trace export … failed: … 401` | headers: the Basic value is `base64(public:secret)`, space as `%20` |
| `… failed: ConnectError` behind a proxy | `export NO_PROXY=127.0.0.1,localhost` |
| a run shows no model calls | Manager agent mode: only stage spans (ADR 0024) |
| stop and delete everything | `docker compose -f setup/langfuse/docker-compose.yml down -v` |
