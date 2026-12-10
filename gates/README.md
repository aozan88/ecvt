# Gates

One file per milestone (`M0.yaml` … `M7.yaml`), plus `privacy.yaml`. Each check is a shell
command with an expected exit code or output; `scripts/gate_check.py` runs them and prints
PASS / FAIL / SKIP. The field reference is the script's docstring.

```
python scripts/gate_check.py M7 --format plain -v     # the full gate
python scripts/gate_check.py M7 --only G7-4           # one check (not a closing run)
python scripts/gate_check.py M7 --pre-tag             # every check but the tag
```

## When a milestone closes

1. **Before the tag**, every check except the tag checks PASSes. `--pre-tag` skips the
   tag checks (those reading `git ls-remote --tags … refs/tags/…`), says so, and reports
   `PASS BEFORE THE TAG`. Any FAIL or other SKIP means no tag.
2. **The owner tags** the release (`vX.Y.Z`) on `main`.
3. **After the tag**, the gate runs again without `--pre-tag`. The full PASS (n / n) is
   recorded in `ROADMAP.md` with the date, and the milestone is marked closed.

A SKIP is not a PASS: a check that needs a private input (`requires_env`) or spend
(`requires_spend`) closes the gate only once it has run.
