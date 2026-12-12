"""The impact report of one change (M6-T5): Dev, QA and Business, from a change flow.

    ecvt report runs/change-<id>/ [--lang tr] [--no-model]

A flow directory is what `ecvt impact … --flow-dir` writes (`change.json`,
`impact.json`, `route.json`, and after a replay `regression.json`, `delta.jsonl`).
Code reads it into `facts` — the selection, the route, the replay's outcome — and
lays out three reports, each Markdown and HTML:

- **Dev** (`report-impact-dev`): which tests the change touches and why — each
  changed element with its before and after, the links the model inferred and their
  quote, every selected scenario with its reason and the path the walk took.
- **QA** (`report-impact-qa`): what to do with the suite — update, re-run, ask a
  person, add — as checklists with ids, and what the replay saw.
- **Business** (`report-impact-business`): which business rules changed, in plain
  words, and what the change means.

Only the prose — the summary, the QA note, one sentence per changed rule — comes
from the model (`agent.summarize`, ADR 0017), in the report's language (`lang`,
ADR 0036). Headings and labels are tables in code (English and Turkish; another
language gets English labels around its prose). Every list, id and count is the same
whatever the language, and with or without the model: `impact-report.json` keeps
`facts` apart from `prose` so that can be checked. Ground truth is never read.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ecvt.audience_reports import Doc, render_html, render_markdown
from ecvt.change_flow import build_flow
from ecvt.egress import mask, mask_text

SCHEMA_VERSION = "1.0"

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "dev": "Impact report — Dev", "qa": "Impact report — QA", "business": "Impact report — Business",
        "change": "Change", "kind": "Kind", "route": "Route", "summary": "Summary",
        "elements": "Changed elements", "element": "Element", "what": "Change", "before": "Before",
        "after": "After", "reached": "Reaches scenarios", "yes": "yes", "no": "no",
        "links": "Links inferred from the document", "quote": "Quote",
        "unreached": "Changed but reaching no scenario", "selected": "Selected scenarios",
        "scenario": "Scenario", "class": "Class", "reason": "Reason", "path": "Path",
        "update": "Update, then run", "rerun": "Re-run as they are", "ask": "Ask a person",
        "new": "Add: new edge cases", "missed": "Changed although predicted untouched",
        "replay": "Replay before and after", "untouched": "Untouched (no action)",
        "qa_note": "What to watch", "rules": "Business rules that changed", "risk": "Risk",
        "none": "None.", "alarm": "ALARM: a scenario that passed now fails.",
        "no_alarm": "No scenario that passed now fails.", "not_replayed": "Not replayed yet.",
        "question": "Question", "suspect": "Lines of the change document read as written to "
        "a model; they were not followed. A person should read the document.",
        "prose_by": "Prose", "prose_model": "written by {model} in `{lang}`",
        "prose_code": "written by code (no model call)", "counts": "Counts",
        "invalidated": "update", "rerun_c": "re-run", "ambiguous": "ask", "new_c": "new",
        "verdict": "Verdict",
        "your_tests": "Your tests", "test": "Test", "link": "Link (kind · method · evidence)",
        "affected_t": "Affected: run these", "unaffected_t": "unaffected (nothing they call reaches the change)",
        "unlinked_t": "Not linked: ECVT cannot tell", "gap": "Coverage gap: changed, no test of yours reaches it",
    },
    "tr": {
        "dev": "Etki raporu — Geliştirici", "qa": "Etki raporu — QA", "business": "Etki raporu — İş birimi",
        "change": "Değişiklik", "kind": "Tür", "route": "Yol", "summary": "Özet",
        "elements": "Değişen öğeler", "element": "Öğe", "what": "Değişiklik", "before": "Önce",
        "after": "Sonra", "reached": "Senaryoya ulaşıyor", "yes": "evet", "no": "hayır",
        "links": "Dokümandan çıkarılan bağlar", "quote": "Alıntı",
        "unreached": "Değişen ama hiçbir senaryoya ulaşmayan", "selected": "Seçilen senaryolar",
        "scenario": "Senaryo", "class": "Sınıf", "reason": "Gerekçe", "path": "Yol",
        "update": "Güncelle, sonra koş", "rerun": "Olduğu gibi yeniden koş", "ask": "Bir kişiye sor",
        "new": "Ekle: yeni uç durumlar", "missed": "Etkilenmez denip değişenler",
        "replay": "Önce ve sonra tekrar koşum", "untouched": "Etkilenmeyen (işlem yok)",
        "qa_note": "Nelere dikkat", "rules": "Değişen iş kuralları", "risk": "Risk",
        "none": "Yok.", "alarm": "ALARM: önceden geçen bir senaryo artık kalıyor.",
        "no_alarm": "Önceden geçen hiçbir senaryo kalmıyor.", "not_replayed": "Henüz tekrar koşulmadı.",
        "question": "Soru", "suspect": "Değişiklik dokümanında bir modele yazılmış gibi okunan "
        "satırlar var; uygulanmadı. Dokümanı bir kişi okumalı.",
        "prose_by": "Metin", "prose_model": "{model} ile, `{lang}` dilinde yazıldı",
        "prose_code": "kodla yazıldı (model çağrısı yok)", "counts": "Sayılar",
        "invalidated": "güncelle", "rerun_c": "yeniden koş", "ambiguous": "sor", "new_c": "yeni",
        "verdict": "Karar",
        "your_tests": "Sizin testleriniz", "test": "Test", "link": "Bağ (tür · yöntem · kanıt)",
        "affected_t": "Etkilenen: bunları koşun", "unaffected_t": "etkilenmeyen (çağırdıkları değişikliğe ulaşmıyor)",
        "unlinked_t": "Bağlanamayan: ECVT bir şey söyleyemez", "gap": "Kapsama boşluğu: değişti, hiçbir testiniz ulaşmıyor",
    },
}  # fmt: skip
CLASS_KEY = {"invalidated": "invalidated", "rerun": "rerun_c", "ambiguous": "ambiguous", "new": "new_c"}


def labels(lang: str) -> dict[str, str]:
    return LABELS.get(lang.split("-")[0], LABELS["en"])


# ------------------------------------------------------------------ facts (code)


def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def facts_from_flow(flow: dict[str, Any]) -> dict[str, Any]:
    """Everything a reader acts on, by code. The same for every language."""
    by_label: dict[str, list[dict[str, Any]]] = {k: [] for k in ("invalidated", "rerun", "ambiguous", "new")}
    missed = []
    for s in flow["scenarios"]:
        row = {"id": s["id"], "title": s.get("title") or "", "reason": s.get("reason") or "",
               "elements": s.get("elements", [])}  # fmt: skip
        if s.get("quote"):
            row["quote"] = s["quote"]
        outcome = s.get("outcome") or {}
        if outcome:
            row["observed"] = outcome.get("change") if s["label"] != "new" else outcome.get("verdict")
        if s["label"] == "new" and s.get("request"):
            row["request"] = f"{s['request'].get('method')} {s['request'].get('path')}"
        if outcome.get("agreement") == "missed":
            missed.append(row)
        elif s["label"] in by_label:
            by_label[s["label"]].append(row)
    elements = [{"id": e["id"], "label": e["label"], "kind": e["kind"], "reached": e["reached"],
                 "changes": [{k: c.get(k) for k in ("change", "before", "after", "rationale") if c.get(k) is not None}
                             for c in e["changes"]],
                 "links": [{"to": x["to"], "quote": x.get("quote")} for x in e["links"]],
                 "scenarios": sorted(set(e["scenarios"]))}
                for e in flow["elements"]]  # fmt: skip
    regression = flow.get("regression")
    facts = {
        "schema_version": SCHEMA_VERSION,
        "change": {k: flow["change"].get(k) for k in ("id", "title", "kind")},
        "route": flow.get("route"),
        "elements": elements,
        "unreached": [e["id"] for e in elements if not e["reached"]],
        "update": by_label["invalidated"],
        "rerun": by_label["rerun"],
        "ask": by_label["ambiguous"],
        "new": by_label["new"],
        "missed": missed,
        "untouched": len(flow["quiet"]),
        "replay": None if regression is None else {"alarm": regression.get("alarm"),
                                                   "counts": regression.get("counts")},
        "suspect": len(flow["impact"].get("suspect") or []),
        "counts": {"update": len(by_label["invalidated"]), "rerun": len(by_label["rerun"]),
                   "ask": len(by_label["ambiguous"]), "new": len(by_label["new"]),
                   "missed": len(missed), "untouched": len(flow["quiet"])},
    }  # fmt: skip
    if tests := flow["impact"].get("tests"):  # M8-T8: the project's own tests, only when given
        facts["tests"] = {
            "affected": [{"id": t["id"], "location": t.get("location"), "elements": t["elements"],
                          "link": {k: t["link"].get(k) for k in ("kind", "mapping_method", "score")}
                          | {"evidence": [e["pointer"] for e in t["link"].get("evidence", [])]}}
                         for t in tests["affected"]],
            "unaffected": len(tests["unaffected"]),
            "unlinked": [t["id"] for t in tests["unlinked"]],
            "coverage_gap": tests["coverage_gap"],
        }  # fmt: skip
    return facts


def code_prose(facts: dict[str, Any], lang: str) -> dict[str, Any]:
    """The prose without a model: counts and before → after, in the label language."""
    c, title = facts["counts"], facts["change"]["title"] or facts["change"]["id"]
    route = (facts["route"] or {}).get("route") or "–"
    if labels(lang) is LABELS["tr"]:
        summary = (f"{title}: {len(facts['elements'])} değişen öğe. Mevcut testlerden {c['update']} "
                   f"güncellenecek, {c['rerun']} yeniden koşulacak, {c['ask']} bir kişinin kararını "
                   f"bekliyor; {c['new']} yeni uç durum. Yol: {route}.")  # fmt: skip
        note = f"{c['update'] + c['rerun']} senaryoyu koşun; {c['untouched']} senaryo etkilenmiyor."
    else:
        summary = (f"{title}: {len(facts['elements'])} changed element(s). Of the existing tests, "
                   f"{c['update']} to update, {c['rerun']} to re-run, {c['ask']} for a person to "
                   f"decide; {c['new']} new edge case(s). Route: {route}.")  # fmt: skip
        note = f"Run {c['update'] + c['rerun']} scenario(s); {c['untouched']} are untouched."
    rules = []
    for e in facts["elements"]:
        parts = [f"{x['change']}: {_short(x.get('before'), 80)} → {_short(x.get('after'), 80)}"
                 if "before" in x or "after" in x else x["change"] for x in e["changes"]]  # fmt: skip
        rules.append({"element": e["id"], "plain": f"`{e['label']}` — " + ("; ".join(parts) or "–")})
    return {"business_summary": summary, "qa_note": note, "rules": rules}


# ------------------------------------------------------------------ layouts


def _rows(items: list[dict[str, Any]], with_reason: bool = True) -> list[str]:
    out = []
    for s in items:
        line = f"`{s['id']}` {s['title']}".rstrip()
        if s.get("request"):
            line += f" — `{s['request']}`"
        if with_reason and s.get("reason"):
            line += f" — {_short(s['reason'])}"
        if s.get("observed"):
            line += f" (→ {s['observed']})"
        out.append(line)
    return out


def _head(doc: Doc, facts: dict[str, Any], L: dict[str, str]) -> None:
    ch, route = facts["change"], facts["route"] or {}
    doc.p(f"**{L['change']}:** `{ch['id']}` — {ch['title'] or ''} · **{L['kind']}:** {ch['kind']} · "
          f"**{L['route']}:** {route.get('route') or '–'}")  # fmt: skip
    if facts["suspect"]:
        doc.p(f"**{L['suspect']}**")


def _prose_line(doc: Doc, report: dict[str, Any], L: dict[str, str]) -> None:
    by = report.get("prose_by")
    text = L["prose_model"].format(model=by, lang=report["lang"]) if by else L["prose_code"]
    doc.p(f"{L['prose_by']}: {text}.")


def build_dev(report: dict[str, Any]) -> Doc:
    facts, L = report["facts"], labels(report["lang"])
    doc = Doc(f"{L['dev']}: {facts['change']['id']}")
    _head(doc, facts, L)
    doc.h(1, L["elements"])
    doc.table([L["element"], L["what"], L["before"], L["after"], L["reached"]],
              [[f"`{e['id']}`", x["change"], _short(x.get("before"), 80), _short(x.get("after"), 80),
                L["yes"] if e["reached"] else L["no"]]
               for e in facts["elements"] for x in (e["changes"] or [{"change": "–"}])])  # fmt: skip
    links = [[f"`{e['id']}`", f"`{x['to']}`", _short(x.get("quote") or "")]
             for e in facts["elements"] for x in e["links"]]  # fmt: skip
    if links:
        doc.h(2, L["links"])
        doc.table([L["element"], "→", L["quote"]], links)
    if facts["unreached"]:
        doc.h(2, L["unreached"])
        doc.ul([f"`{u}`" for u in facts["unreached"]])
    doc.h(1, L["selected"])
    rows = [[f"`{s['id']}`", L[CLASS_KEY[cls]], _short(s["reason"]), ", ".join(f"`{x}`" for x in s["elements"])]
            for cls, key in (("invalidated", "update"), ("rerun", "rerun"), ("ambiguous", "ask"), ("new", "new"))
            for s in facts[key]]  # fmt: skip
    doc.table([L["scenario"], L["class"], L["reason"], L["element"]], rows)
    if not rows:
        doc.p(L["none"])
    if facts["missed"]:
        doc.h(2, L["missed"])
        doc.ul(_rows(facts["missed"]))
    _your_tests(doc, facts, L)
    _prose_line(doc, report, L)
    return doc


def _test_name(test_id: str) -> str:
    return test_id.removeprefix("test:")


def _your_tests(doc: Doc, facts: dict[str, Any], L: dict[str, str], checklist: bool = False) -> None:
    """M8-T8: which of the project's own tests this change affects, with the evidence."""
    tests = facts.get("tests")
    if not tests:
        return
    doc.h(1, f"{L['your_tests']}: {L['affected_t']} ({len(tests['affected'])})")
    if checklist:
        doc.ul([f"[ ] `{_test_name(t['id'])}`" for t in tests["affected"]] or [L["none"]])
    else:
        doc.table([L["test"], L["element"], L["link"]],
                  [[f"`{_test_name(t['id'])}`", ", ".join(f"`{x}`" for x in t["elements"]),
                    f"{t['link']['kind']} · {t['link']['mapping_method']} · {', '.join(t['link']['evidence'])}"]
                   for t in tests["affected"]])  # fmt: skip
        if not tests["affected"]:
            doc.p(L["none"])
    doc.p(f"{tests['unaffected']} {L['unaffected_t']}.")
    if tests["unlinked"]:
        doc.h(2, f"{L['unlinked_t']} ({len(tests['unlinked'])})")
        doc.ul([f"`{_test_name(t)}`" for t in tests["unlinked"]])
    if tests["coverage_gap"]:
        doc.h(2, L["gap"])
        doc.ul([f"`{g}`" for g in tests["coverage_gap"]])


def build_qa(report: dict[str, Any]) -> Doc:
    facts, prose, L = report["facts"], report["prose"], labels(report["lang"])
    doc = Doc(f"{L['qa']}: {facts['change']['id']}")
    _head(doc, facts, L)
    doc.p(prose["qa_note"])
    for key in ("update", "rerun", "ask", "new", "missed"):
        doc.h(1, f"{L[key]} ({len(facts[key])})")
        doc.ul([f"[ ] {r}" for r in _rows(facts[key], with_reason=key != "rerun")] or [L["none"]])
        if key == "ask" and (q := (facts["route"] or {}).get("question")):
            doc.p(f"**{L['question']}:** {q}")
    _your_tests(doc, facts, L, checklist=True)
    doc.h(1, L["replay"])
    replay = facts["replay"]
    if replay is None:
        doc.p(L["not_replayed"])
    else:
        doc.p(L["alarm"] if replay["alarm"] else L["no_alarm"])
        doc.table([k for k in (replay["counts"] or {})], [[str(v) for v in (replay["counts"] or {}).values()]])
    doc.p(f"{L['untouched']}: {facts['untouched']}")
    _prose_line(doc, report, L)
    return doc


def build_business(report: dict[str, Any]) -> Doc:
    facts, prose, L = report["facts"], report["prose"], labels(report["lang"])
    doc = Doc(f"{L['business']}: {facts['change']['title'] or facts['change']['id']}")
    _head(doc, facts, L)
    doc.h(1, L["summary"])
    doc.p(prose["business_summary"])
    doc.h(1, L["rules"])
    doc.ul([r["plain"] for r in prose["rules"]] or [L["none"]])
    doc.h(1, L["risk"])
    replay = facts["replay"]
    doc.p(L["not_replayed"] if replay is None else (L["alarm"] if replay["alarm"] else L["no_alarm"]))
    if route := facts["route"]:
        doc.p(f"**{L['route']}:** {route.get('route')} — {route.get('reason') or ''}")
    c = facts["counts"]
    doc.table([L["update"], L["rerun"], L["ask"], L["new"], L["untouched"]],
              [[str(c["update"]), str(c["rerun"]), str(c["ask"]), str(c["new"]), str(c["untouched"])]])  # fmt: skip
    _prose_line(doc, report, L)
    return doc


# ------------------------------------------------------------------ files


def build_report(flow_dir: str | Path, *, lang: str = "en", use_model: bool = True,
                 client: Any | None = None, model: str | None = None) -> dict[str, Any]:  # fmt: skip
    """`impact-report.json`: the facts (code), the prose and who wrote it."""
    from agents.a08_reporting.agent import check_lang, summarize
    from ecvt.llm import DEFAULT_SUBAGENT_MODEL

    check_lang(lang)
    flow_dir = Path(flow_dir)
    facts = facts_from_flow(build_flow(flow_dir))
    report: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "lang": lang, "facts": facts,
                              "prose_by": None, "usage": None}  # fmt: skip
    if use_model:
        change = json.loads((flow_dir / "change.json").read_text(encoding="utf-8"))
        prose, result = summarize(facts, document=change.get("document") or "",
                                  document_diff=change.get("document_diff"), lang=lang, client=client,
                                  model=model or DEFAULT_SUBAGENT_MODEL)  # fmt: skip
        report |= {"prose": prose, "prose_by": model or DEFAULT_SUBAGENT_MODEL,
                   "usage": result.usage.as_dict()}  # fmt: skip
    else:
        report["prose"] = code_prose(facts, lang)
    return report


def write_impact_reports(flow_dir: str | Path, *, lang: str = "en", use_model: bool = True,
                         client: Any | None = None, model: str | None = None) -> tuple[list[Path], dict[str, Any]]:  # fmt: skip
    """Write `impact-report.json` and the Dev, QA and Business reports (Markdown and
    HTML) into `flow_dir`."""
    flow_dir = Path(flow_dir)
    report = build_report(flow_dir, lang=lang, use_model=use_model, client=client, model=model)
    out = flow_dir / "impact-report.json"
    out.write_text(json.dumps(mask(report), indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    written = [out]
    for name, build in (("dev", build_dev), ("qa", build_qa), ("business", build_business)):
        doc = build(report)
        for ext, render in (("md", render_markdown), ("html", lambda d: render_html(d, lang=lang))):
            path = flow_dir / f"report-impact-{name}.{ext}"
            path.write_text(mask_text(render(doc)), encoding="utf-8")  # M8-T3
            written.append(path)
    return written, report
