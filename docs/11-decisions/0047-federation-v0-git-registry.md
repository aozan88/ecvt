# ADR 0047 — Federation v0: one ECVT per domain, surfaces in a git registry (hub-spoke)

**Status:** Proposed (decided in M10; Master Plan v9 D-12: RC ships the surface schema and this ADR, the live two-domain demo is first on the RC cut list)
**Date:** 2026-12-11
**Context:** ECVT runs as one process over one graph (`graph.json`, ADR 0028) and one set
of credentials. A large organisation breaks that four ways (Master Plan v8 § 8):
no single instance should hold every credential; each domain owns its graph; one
graph of everything is expensive to rebuild on every change; and domains affect each
other indirectly, through shared tables, events, files and rules. In DDD terms each
bounded context needs its own ECVT, and the context map between them needs an owner.

**Decision (proposed):**
- **Spoke:** each domain runs its own ECVT with its own `ecvt.yaml` and credentials
  (ADR 0045). It publishes only its **surface**: operations it serves, events it
  produces / consumes, shared tables and files, owners. `ecvt surface export` writes it
  as versioned JSON (`surface_schema_version`); internal nodes and evidence stay home.
- **Hub (registry):** a git repository of surfaces. It builds producer → consumer edges
  (the context map) from the surfaces alone and never reads a domain's internals.
- **Flow:** a change in A → A's local impact + the changed surface items → the hub finds
  consumers → an **impact request** to B and C → each walks / models its own graph → a
  summary **impact response** → the hub merges and notifies units (M10).
- **v0 transport is git + the existing n8n / webhook path:** pull-based, every request and
  response a committed file, so the registry's history is its audit. No new service.
- **Hub, not peer-to-peer:** discovery, trust and audit sit in one place.
- **Fixed now:** the surface schema and the request / response contract. The transport may
  change after GA (HTTP hub, queue, OIDC / mTLS, signed messages) without touching them.

**Consequences:** Security improves on one big ECVT: the hub holds no credentials and no
internals. Latency is git-pull latency, fine for change review, not for runtime. The
Beta evidence is a two-domain demo (wallet + a second example service), no claim of
scale. Kesme sırası item 4: the live demo can slip; surface export + this ADR stay.

**Alternatives Considered:**
- One ECVT over all domains: rejected (credentials, ownership, rebuild cost).
- Peer-to-peer requests: rejected. Discovery and trust in N places.
- A hub service with a database now: deferred to post-GA demand. New infrastructure.
- Pact Broker / a schema registry as the hub: rejected as the core. API contracts only;
  ECVT's surface also carries DB, config, decision and integration items.
