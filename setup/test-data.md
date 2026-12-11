# Test data: prefix, teardown, cleanup check (M8-T5)

A run that writes to a target leaves data behind unless the target says how to remove
it. The contract sits on the `target` source in `ecvt.yaml`:

```yaml
  - id: api
    type: target
    base_url_env: SHOP_BASE_URL
    environment: staging
    test_data:
      prefix: ecvt-                   # names start with ecvt-<run tag>-
      name_fields: [owner, name]      # body fields that carry a name
      resources:
        - create: POST /accounts      # a 2xx answer creates one resource
          id: id                      # its id in the response (dotted path)
          delete: DELETE /accounts/{id}
          verify: GET /accounts/{id}  # optional; default GET on the delete path
          gone_status: [404, 410]     # optional; what "gone" answers
      required: false                 # true: data left behind fails the run
```

## What a run does

1. **Stamps** every `name_fields` value in setup and action bodies with
   `<prefix><run tag>-` (placeholders like `{acc0}` are left alone), so what the
   run made is findable even when cleanup fails.
2. **Records** each resource a matching step created (`created` in `executions.jsonl`).
3. **Tears down** each scenario right after its probes, before the next one starts:
   the scenario's own `teardown` steps, then one delete per created resource, newest
   first, also when setup failed halfway.
4. **Verifies** at the end that every created resource answers `gone_status`, and
   writes `cleanup.json`: created, deleted, verified, and each leftover with its reason.

The summary line reads, e.g. `test data: 4 created (ecvt-3fa2c1-…), 4 deleted, 4 verified gone`.

## Without a contract

Nothing is stamped or deleted. `cleanup.json` still counts the successful writes
(`"contract": false, "writes": N`), so data left behind is never silent.

## With the other run-safety rules (M8-T4)

- `prod` refuses writes, so a prod run creates nothing to clean.
- The kill switch also stops teardown: what it left is listed in `cleanup.json`.
- Deletes count towards the rate limit.
