# ADR 0043 — The change router is code with one capped open-case check; a01's model router is removed

**Status:** Accepted (2026-12-09, after M7-B: the model router stays removed; `rules` is
the default and the check is opt-in, since it did not beat the constant and added false asks)
**Date:** 2026-12-09
**Context:** M7-T0 measured three routers on the eight benchmark changes, n = 10
(`docs/09-evaluation/change-impact-m7.md`):
- a01's model router (`manager`): mean 7.0 / 8, and it never asked a person;
- a constant `always_generate_delta`: 7.0 / 8;
- the rules: 6.1 / 8.

The rule to drop the model router held: it did not beat both. The rules lost on one
question only: *must a person decide?* They answered it with the impact mapper's
`ambiguous` label. That label asked on c1, c6, c7 and c8 in 2–4 of 10 runs, and on c3,
the one change whose label expects a person, in 2. The owner chose improved rules
(2026-12-09), with a cost cap.

**Decision:**
- **The model router goes.** `route_by_manager`, `router_prompt.md` and `--router manager`
  are removed. The routers are `rules` (code, $0) and `rules+check`.
- **`rules` is the default; `rules+check` is opt-in** (`--router rules+check`).
  Amended after M7-B (below): the check was first the default whenever the impact
  used a model. Code decides everything it decided before:
  - a suspect document goes to a person (ADR 0030);
  - so does a change nothing links;
  - a behavioural change or an invalidated scenario calls for a delta;
  - anything else is a re-run.
- **The open-case check.** This one strict call replaces the `ambiguous` label in this
  decision:
  - It reads the change document, the typed diff and the reached scenarios.
  - Per scenario it answers `decided` or `open`. `open` names the case the document
    neither includes nor excludes, and quotes the rule that leaves it open; code
    checks the quote verbatim.
  - A person is asked only for a named, quoted open case. Otherwise the route is the
    rules' own, and settled `ambiguous` scenarios stay listed.
  - The check runs only where a reading can change the route: not on a suspect
    document, not on an unlinked change, and not on a plain re-run.
- **The cost cap** is `router.max_usd`, $0.01 per check by default. Before the call,
  code bounds its cost: about 3 characters per input token, the full `max_tokens`
  out, times the 3 attempts. Above the cap, with no price for the model, or after a
  failed call, the rules decide alone, and `route.json` says so (`check`). A wallet
  change bounds at about $0.002–0.006.
- **Measurement:**
  - `route_benchmark.py` compares `rules`, `rules+check` and the constant;
  - `check_wins` holds only when `rules+check` beats both;
  - n = 10, reported "on these 8 changes".

**Consequences:**
- a01 keeps planning `ecvt run` (ADR 0020). Change routing is no longer one of its
  roles; the code stays in `agents/a01_manager/change_router.py` as the pipeline's
  router.
- A route can now cost a little, inside the cap.
- **M7-B measured it** (n = 10, `change-impact-m7.md` § M7-B): `rules+check` 5.5 / 8,
  rules 6.0, the constant 7.0, so `check_wins` is false. The check found c3 in 10 of 10
  runs, but it did not stop the false asks it was kept for: it asked on c2 in 10 runs
  and on c1, c6, c7, c8 in 3–6. So it is opt-in, not the default. 8 changes are too
  few to tune it; the IKYS changes are its next test.
- The check's prompt names no benchmark case.

**Alternatives Considered:**
- **Keep the model router:** rejected. It never asked, and it tied a constant.
- **The constant `generate_delta`:** rejected. It never asks a person, and asking is
  the failure mode that matters on a real system.
- **Ask on `ambiguous` only after a second classification agrees:** rejected. It cuts
  false asks but finds c3 less often, since both depend on the same label.
- **Tune the classify prompt's `ambiguous` to c3:** rejected. That fits the one
  labelled case.
