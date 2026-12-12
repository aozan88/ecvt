#!/usr/bin/env bash
# The public fixture's walk (M8-T12, gate G8-12a): what a new user does with ECVT on a
# project of their own, with no secret and no model. CI runs it after `pip install .`
# (.github/workflows/fixture.yml); tests/test_fixture_walk.py runs it too.
#
#   scripts/fixture_walk.sh examples/fixture-library <work dir>
#
# 1. a fresh git project from the fixture (its `change/` folder held back)
# 2. `ecvt init` writes ecvt.yaml; `ecvt doctor --offline` checks it
# 3. `ecvt graph` builds the domain graph from ecvt.yaml
# 4. the change is committed; `ecvt pr prepare` walks it ($0) and writes the PR comment
set -euo pipefail
src=$(cd "$1" && pwd)
work=$2
unset ANTHROPIC_API_KEY  # the walk needs none, and must not find one

rm -rf "$work" "$work.change"
mkdir -p "$work"
cp -R "$src/." "$work/"
mv "$work/change" "$work.change"
cd "$work"
git init -q
git add -A
git -c user.name=fixture -c user.email=fixture@localhost commit -qm "base"

echo "== ecvt init"
ecvt init .
url_env=$(python3 -c 'import yaml; s=yaml.safe_load(open("ecvt.yaml"))["sources"]; print(next(x["base_url_env"] for x in s if x["type"] == "target"))')
export "$url_env=http://127.0.0.1:9"  # nothing serves the fixture; doctor runs offline

echo "== ecvt doctor --offline"
ecvt doctor --offline

echo "== ecvt graph"
mkdir -p runs
ecvt graph --sources ecvt.yaml -o runs/graph.json

echo "== the change, then ecvt pr prepare (walk)"
cp -R "$work.change/." .
git -c user.name=fixture -c user.email=fixture@localhost commit -qam "loans name their branch; at most 3 at once"
printf '%s' "Loans name their branch" > runs/title.txt
printf '%s' "A loan now names the lending branch, and a member may hold at most 3 loans." > runs/body.md
ecvt pr prepare --base HEAD~1 --config ecvt.yaml --scenarios scenarios/scenarios.jsonl \
  --title-file runs/title.txt --body-file runs/body.md --out runs/pr

python3 - <<'PY'
import json
s = json.load(open("runs/pr/state.json"))
assert s["changed"] and not s["model"] and s["spent_usd"] == 0.0, s
assert set(s["diffed"]) == {"contract", "config"}, s["diffed"]
reached = s["counts"].get("rerun", 0) + s["counts"].get("invalidated", 0)
assert reached >= 1, s["counts"]
comment = open("runs/pr/comment.md").read()
assert comment.startswith("<!-- ecvt-impact -->")
print(f"FIXTURE WALK OK: {s['counts']}; replay {len(s['rerun'])}; $0")
PY
