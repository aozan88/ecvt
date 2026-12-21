# Installing and running ECVT outside this repository (M8-T11)

ECVT is one Python package with the `ecvt` command. It is published by
`.github/workflows/release.yml` when the owner pushes a version tag.

## Install

| Where | How |
|---|---|
| pip (PyPI, once published) | `pip install ecvt` (Python ≥ 3.11) |
| pip, before PyPI | `pip install "git+https://github.com/aozan88/ecvt@v2.1.0"` |
| Container | `docker run --rm -v "$PWD:/work" ghcr.io/aozan88/ecvt:2.1.0 graph --sources ecvt.yaml` |
| GitHub Actions | `uses: aozan88/ecvt@<commit sha>` (`action.yml`) |
| GitLab | `templates/ci/gitlab-ci.yml` |
| Azure DevOps | `templates/ci/azure-pipelines.yml` |

Pin a version: a tag for pip and the image, a commit SHA for the action. A database
driver is an extra: `pip install "ecvt[db-postgres]"` (or `db-mysql`, `db-mssql`).
The image runs as a non-root user (uid 10001). It holds `ecvt`, its agents and its
plugins, plus `git`, and nothing else.

## Your first ten minutes

`examples/fixture-library` is a small public project (a library's loans: contract,
settings, schema, six scenarios and one pending change). `scripts/fixture_walk.sh` does
what a new user does, with no secret and no model:

```bash
pip install .            # or the PyPI / git line above
scripts/fixture_walk.sh examples/fixture-library /tmp/library
# ecvt init → ecvt doctor --offline → ecvt graph → commit the change → ecvt pr prepare (walk, $0)
```

`.github/workflows/fixture.yml` runs it on every PR and push, inside 10 minutes (gate
G8-12a).

## A repository you may not write to (M8-T12)

`ecvt init <checkout> --out work/ecvt.yaml` writes the config in a working folder; its
paths point back into the checkout, and nothing is written there. The real-repo
measurement (ADR 0054) runs from that folder:

```bash
git clone https://github.com/aozan88/ecvt && pip install ./ecvt   # beside the checkout
mkdir work && ecvt init ../app --out work/ecvt.yaml   # add `tests:` if none was found
ecvt doctor work/ecvt.yaml --offline
# work/real-repo.yaml: config: ecvt.yaml · code: [../app/src] · rev: <sha> · n: 5 · labels: labels.yaml
python ecvt/scripts/real_repo.py work/real-repo.yaml --select   # changes.yaml, label-sheet.md
# label the changes the sheet lists into work/labels.yaml BEFORE the next line (method B)
python ecvt/scripts/real_repo.py work/real-repo.yaml --runs 1   # walk, $0; locks the truth
python ecvt/scripts/real_repo.py work/real-repo.yaml --model --runs 10   # spend.measurement
python ecvt/scripts/real_repo.py work/real-repo.yaml --score --rates work/real-repo-rates.json
```

The contract may be an OpenAPI exported from the running service, outside the checkout:
it is then one fixed file for every change. The model arm needs the repo source opened (`send_to_model: redacted` or `true`). Only
the rates file is copied into `docs/09-evaluation/real-repo.md`.

## The pull-request check, in any CI or none

Four steps, the same in every template and in the action:

```bash
ecvt pr prepare --base <base sha> --config ecvt.yaml --scenarios <set.jsonl> \
  --title-file title.txt --body-file body.md --out runs/pr          # walk, $0
# start the target at the base and at the head, then replay what it selected:
ecvt run --target <target> --scenarios runs/pr/rerun.jsonl --base-url <base url> --out-dir runs/pr/before --no-judge
ecvt run --target <target> --scenarios runs/pr/rerun.jsonl --base-url <head url> --out-dir runs/pr/replay --no-judge
ecvt pr finish --out runs/pr                                        # runs/pr/comment.md
```

`ecvt.yaml` names the target's contract, settings and schema (ADR 0045), so no path is
fixed. Without it, `--target <folder>` reads that folder's `openapi.json`, `config.yaml`
and `schema.sql`. The same commands run on a laptop before a push.

`--model` lets the model read the PR text, under `--max-usd` (default $0.25, M8-T10).
It needs `ANTHROPIC_API_KEY`. Keep the key from fork PRs: GitHub hands no secret to a
`pull_request` from a fork; GitLab and Azure do the same for protected / secret
variables. The PR title and body go to ECVT as files, never on a command line.

### GitHub Action inputs

`command` (prepare · delta · finish · summary), `config` or `target`, `scenarios`,
`mode` (walk · model), `max-usd`, `base` (default: the PR's base), `out`, `cache`,
`run`, `python-version`, `install`. Outputs: `comment`, `rerun`, `delta-hash`.
`.github/workflows/impact-on-pr.yml` is the worked example. It shows the fork rules,
the labels that turn the model on and the comment that is updated in place.

## Supply chain

| What | Where |
|---|---|
| Least privilege | every workflow declares `permissions:`; only `release.yml` can publish |
| Pinned actions | every third-party action is pinned to a full commit SHA, the version in a comment |
| SBOM | CycloneDX JSON of the runtime dependencies on every CI run (`ci.yml` artifact) and per release; the image carries an SPDX SBOM attestation and provenance |
| Vulnerabilities | `pip-audit` on the runtime set, every CI run |
| Licences | `pip-licenses`: permissive only (MIT, BSD, Apache, MPL-2.0, PSF, ISC). Anything else fails CI until someone decides |
| Contributions | DCO sign-off on outside PRs (`CONTRIBUTING.md`, `dco.yml`) |

## Owner, once

1. **PyPI.** At pypi.org, add a *pending trusted publisher* with these values:
   - project `ecvt`;
   - owner `aozan88`, repository `ecvt`;
   - workflow `release.yml`, environment `pypi`.

   Then set the repository variable `ECVT_PYPI_PUBLISH` to `true`. No token is stored.
   Until then the PyPI job is skipped.
2. **GHCR.** Nothing to set up. After the first tag, make the `ecvt` package public in
   its settings.
3. **Release.** Bump `version` in `pyproject.toml` in the release PR. Merge it, then
   tag: `git tag -a v2.1.0 -m v2.1.0 && git push origin v2.1.0`. The workflow refuses a
   tag that differs from `pyproject.toml` (PEP 440: `v3.0.0-beta.1` is `3.0.0b1`).
