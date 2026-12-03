"""Export the Domain Map's static demo to GitHub Pages (`landing/map/`, M6-T6).

For every change of the benchmark (`examples/wallet-api/changes/benchmark.yaml`, all
sets) it writes the prediction the impact mapper makes at no cost — change ingestion
without the model, the walk-only impact, the rule router — and publishes, per change,
the flow view (`data/change-<id>.json`) and the graph the walk ran on
(`data/change-<id>.graph.json`). The page is `ecvt/map.html` itself, switched to
static mode; the graph library is the vendored copy (ADR 0037).

    python scripts/export_map.py            # write landing/map/
    python scripts/export_map.py --check    # offline: the published copy is current

No model is called and no truth.yaml is read: the demo shows what ECVT predicts,
not the labelled answer.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ecvt.change_flow import build_flow, write_prediction

CHANGES = ROOT / "examples" / "wallet-api" / "changes"
FROZEN = ROOT / "examples" / "wallet-api" / "scenarios" / "frozen-v1.jsonl"
PAGE = ROOT / "ecvt" / "map.html"
VENDOR = ROOT / "ecvt" / "vendor"
OUT = ROOT / "landing" / "map"
API_MODE = 'const MODE = "api";'


def static_page() -> str:
    text = PAGE.read_text(encoding="utf-8")
    if text.count(API_MODE) != 1:
        raise ValueError(f"{PAGE.name} must set {API_MODE!r} exactly once")
    return text.replace(API_MODE, 'const MODE = "static";')


def _dump(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8"
    )


def export(out: Path) -> list[str]:
    sets = yaml.safe_load((CHANGES / "benchmark.yaml").read_text(encoding="utf-8"))["sets"]
    ids = [c for name in sorted(sets) for c in sets[name]]
    index = []
    with tempfile.TemporaryDirectory(prefix="ecvt-map-") as tmp:
        for cid in ids:
            flow_dir = write_prediction(
                CHANGES / cid, FROZEN, Path(tmp) / f"change-{cid}", root=ROOT
            )
            flow = build_flow(flow_dir)
            _dump(out / "data" / f"{flow_dir.name}.json", flow)
            shutil.copyfile(flow_dir / "graph.json", out / "data" / f"{flow_dir.name}.graph.json")
            index.append({"flow": flow_dir.name, "change": cid, "title": flow["change"]["title"],
                          "kind": flow["change"]["kind"], "route": (flow["route"] or {}).get("route")})  # fmt: skip
    _dump(
        out / "data" / "index.json",
        {"changes": index, "source": "prediction without a model (walk)"},
    )
    (out / "index.html").write_text(static_page(), encoding="utf-8")
    (out / "vendor").mkdir(parents=True, exist_ok=True)
    for name in ("cytoscape.min.js", "LICENSE-cytoscape.txt"):
        shutil.copyfile(VENDOR / name, out / "vendor" / name)
    return ids


def check() -> int:
    """0 when landing/map/ is exactly what `export` writes now."""
    with tempfile.TemporaryDirectory(prefix="ecvt-map-check-") as tmp:
        export(Path(tmp))
        fresh = sorted(p.relative_to(tmp) for p in Path(tmp).rglob("*") if p.is_file())
        published = (
            sorted(p.relative_to(OUT) for p in OUT.rglob("*") if p.is_file())
            if OUT.is_dir()
            else []
        )
        problems = (
            [f"missing or extra: {sorted(set(map(str, fresh)) ^ set(map(str, published)))}"]
            if fresh != published
            else []
        )
        problems += [
            f"stale: {rel}"
            for rel in fresh
            if rel in published and not filecmp.cmp(Path(tmp) / rel, OUT / rel, shallow=False)
        ]
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        print("landing/map/ is not current: run python scripts/export_map.py", file=sys.stderr)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check", action="store_true", help="Compare landing/map/ with a fresh export."
    )
    args = parser.parse_args(argv)
    if args.check:
        return check()
    ids = export(OUT)
    print(f"landing/map/: {len(ids)} changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
