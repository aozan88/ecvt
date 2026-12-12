# Your existing tests: which ones a change affects (M8-T8)

ECVT reads the project's own tests and links each one to the operations it calls. A
change's impact then lists your tests beside ECVT's scenarios. This step reads code
only and costs $0. The optional model step is described at the end.

| Framework | What becomes a test | A link, by code |
|---|---|---|
| pytest (`.py`) | `test*` functions, `Test*` class methods | `client.get / post / put / patch / delete("/path")`, `.request("POST", "/path")`; one level into a helper in the same file or `self.<method>` |
| xUnit (`.cs`) | `[Fact]` / `[Theory]` methods | `GetAsync`, `PostAsJsonAsync`, … and `new HttpRequestMessage(HttpMethod.X, "/path")` |
| Postman (collection `.json`) | every request, in its folders | the request's method and URL |

A base URL, `{BASE}` / `{{baseUrl}}` prefixes and query strings are removed. Postman
`:id` matches the contract's `{id}`. A link is written only when the method and path
match an operation in the contract.

## Every link says where it came from

Each `tests` edge in `graph.json` (schema 1.3, ADR 0051) carries four things:

- `kind`: `explicit` (found by code) or `inferred` (found by the model);
- `mapping_method`: e.g. `static:pytest-request`, `static:pytest-helper` or `model:a02-test-link`;
- `evidence`: the test file (with its sha256) and the line or Postman item;
- `confidence`: a score from 0 to 1.

A link that lacks any of the four, or that points at something the graph does not
have, is not written. A test with no link stays in the graph as `unlinked`.

## Commands

    ecvt graph --tests tests/ e2e/wallet.postman_collection.json
    ecvt impact --change changes/c7 --scenarios scenarios.jsonl --tests tests/

You can also name the tests in `ecvt.yaml`, on the repo source. Then
`ecvt graph --sources` reads them:

```yaml
  - id: app
    type: repo
    path: ../shop
    contract: openapi.json
    tests: [tests, e2e/shop.postman_collection.json]
```

`impact.json` gains `tests`. Its lists are:

- `affected`: the tests a change reaches, each with the path and the link's evidence;
- `unaffected`: tests whose calls do not reach the change, each with a reason;
- `unlinked`: tests ECVT has no link for, so it cannot say anything about them;
- `coverage_gap`: changed elements that none of your tests reach.

The impact report (`ecvt report <flow>`) shows them in two places:

- the Dev report gets a "Your tests" table;
- the QA report gets a checklist.

## The model step (optional, paid)

`--link-tests-with-model` sends the tests code left unlinked to one strict a02 call.

What a returned link has to meet:

- its target comes from the graph;
- it quotes one line of the test verbatim;
- its confidence is at least 0.6, or it is not written.

A link that breaks a rule is sent back once for correction, then dropped. The call is
capped: 40 tests per call, 2,000 characters per test, two attempts. `send_to_model`
and `--no-model` apply to it, and it is recorded in `egress.jsonl` and the audit.
The eval is `agents/a02_domain_intelligence/test_link_eval.jsonl`. It scores whether a
wrong link appears, not only whether the right ones do.
