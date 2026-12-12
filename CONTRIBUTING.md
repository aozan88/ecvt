# Contributing to ECVT

Thank you for looking. ECVT is MIT-licensed (`LICENSE`). Outside contributions are
accepted under the Developer Certificate of Origin (DCO), not a CLA.

## Sign off every commit (DCO)

By signing off you certify the [Developer Certificate of Origin 1.1](https://developercertificate.org/):
you wrote the change, or have the right to submit it under the project's licence.
`git commit -s` adds the line:

```
Signed-off-by: Your Name <you@example.com>
```

The name and address must be the commit author's. The `dco` workflow checks every
commit of a pull request and fails the ones without it. To fix a branch:
`git rebase --signoff main`, then push again. Pull requests from the repository's
owner and members are not checked.

## Before you open a pull request

- Branch from `main` as `feature/<topic>`; never push to `main`.
- Commit messages: `<type>(<scope>): <subject>` (`docs/conventions.md`).
- Run the offline checks (no API key, no spend):

  ```bash
  pip install -r requirements.txt
  ruff check . && pytest -q && python scripts/privacy_check.py
  ```

- System-specific logic goes in `plugins/`; the core stays domain-agnostic.
- A design decision is an ADR in `docs/11-decisions/` (start as `Proposed`). An
  `Accepted` ADR is not edited; a new one amends it.
- No credentials, personal data or another organisation's code or data in a commit.
  `ecvt.yaml` holds environment variable *names* only.

## What CI checks

| Workflow | What |
|---|---|
| `ci` | ruff, the test suite, the leak check; SBOM, known vulnerabilities and licences of the runtime dependencies |
| `dco` | `Signed-off-by` on every commit of an outside pull request |
| `impact-on-pr` | ECVT on its own demo target, when a PR changes it |

Paid model calls never run on a pull request from a fork.
