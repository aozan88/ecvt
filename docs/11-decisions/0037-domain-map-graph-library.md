# ADR 0037 — Domain Map draws with Cytoscape.js, vendored, no build step

**Status:** Accepted (owner, 2026-12-08: the Domain Map ships in `ecvt serve` and on Pages; G6-4 checks it is current)
**Date:** 2026-12-03
**Context:** M6-T6 shows the domain graph a change impact was mapped on (`graph.json`:
operations, fields, settings, rules, tables, scenarios) with filters by node type and
edge confidence, the path from the changed element to each affected test, and a
"what does this change reach" view. ROADMAP asks for a JS graph library chosen by
ADR and no build step. The page runs in two places: under `ecvt serve` (local, often
offline, CSP `script-src 'self'`) and as a static demo on GitHub Pages. The graph is
small (wallet-api: ~50 nodes, ~250 edges), but scenarios fan out to many fields.

**Decision:**
- **Cytoscape.js 3.35.0** (MIT, no runtime dependencies), one UMD file vendored in
  `ecvt/vendor/cytoscape.min.js` with its licence, shipped in the wheel and copied to
  `landing/map/vendor/` by `scripts/export_map.py`. No CDN: the page works offline
  and under a CSP that allows only its own origin.
- **Pinned by hash.** npm integrity
  `sha512-sMvBIXiGMnhkCaWz2R06FwF/27MNlS+Tqvi17foO9UhnUg3XGZccKjxsvEqQFAQYMSSZmN5SxYzUYlQ0DOJJ3g==`;
  sha256 of the file `71fa9ebec21a7ca2c40cff6aacc30d1f6464e363662ad4b2c197e1adc770cd94`.
  A test checks the sha256, and that the Pages copy is the same file. An upgrade is a
  new download, a new hash and an ADR note.
- **One page, two modes.** `ecvt/map.html` sets `const MODE = "api"` (reads `/changes`,
  `/changes/<flow>/graph` with the token); the export swaps it for `"static"` (reads
  `data/*.json`). The page and its vendor file are public; flow and graph data stay
  behind the token, as for the run view.
- **The paths are the mapper's, not the page's.** The page draws `impact.json`'s
  recorded paths; it computes no reachability of its own. The static demo shows the
  prediction without a model (walk), never `truth.yaml`.
- Text reaches the DOM only through `textContent`; no `innerHTML`.

**Consequences:** +443 KB of vendored JS in the repo and the wheel. Layout runs in the
browser (breadthfirst from the changed elements; concentric by type for the whole
graph). A graph of thousands of nodes would need a server-side layout or WebGL.

**Alternatives Considered:**
- D3 (force layout): rejected. Pan, zoom, selection and styling by class would be our
  code; Cytoscape has them.
- vis-network: rejected. Larger, and its standalone build bundles more than we use.
- sigma.js + graphology: rejected. Two packages, WebGL; built for far larger graphs.
- Load from a CDN: rejected. Breaks offline `ecvt serve` and the `'self'` CSP, and
  trusts a third party at every page load.
- Mermaid / static SVG: rejected. No interactive filtering or path focus.
