"""M8-T9 (ADR 0051): feature flags and scheduled jobs as `config_key` nodes, views and
routines as `view` / `procedure` nodes with what their bodies touch, and a09's
knowledge file pinned to the graph schema (and kept outside the repository)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.a09_knowledge.agent import Knowledge, learn
from ecvt import settings
from ecvt.adapters import build_graph
from ecvt.adapters.flags import CronAdapter, FlagAdapter, crontab_jobs
from ecvt.adapters.sql import SQLAdapter, build_schema
from ecvt.changes import ChangeRecord, diff_flags, diff_schedules, diff_schema, ingest_change
from ecvt.cli import main
from ecvt.graph import SCHEMA_VERSION, Graph
from ecvt.impact import _starts, map_impact
from ecvt.schema import read_scenarios_jsonl

ROOT = Path(__file__).resolve().parents[1]
WALLET = ROOT / "examples" / "wallet-api"
FROZEN = WALLET / "scenarios" / "frozen-v1.jsonl"


def _w(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _schema(tmp_path: Path, name: str, text: str):
    return build_schema([_w(tmp_path, name, text)])


# ------------------------------------------------------------------ routines, per dialect

PG = """CREATE TABLE accounts (id int PRIMARY KEY, balance numeric);
CREATE TABLE transfers (id int PRIMARY KEY, amount numeric);
CREATE TABLE audit_log (id int, note text);

CREATE OR REPLACE FUNCTION settle(p_id int) RETURNS void AS $$
DECLARE n int;
BEGIN
  UPDATE accounts SET balance = balance - 1 WHERE id = p_id;
  INSERT INTO audit_log (note) VALUES ('DELETE FROM transfers;');
  SELECT count(*) INTO n FROM transfers t JOIN accounts a ON a.id = t.id;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE fees (id int);
CREATE VIEW daily AS
  SELECT CASE WHEN amount > 0 THEN 1 END AS sign FROM transfers;
CREATE TRIGGER log_it AFTER INSERT ON transfers FOR EACH ROW EXECUTE FUNCTION settle(1);
"""


def test_postgres_dollar_bodies_views_and_triggers(tmp_path):
    s = _schema(tmp_path, "pg.sql", PG)
    assert set(s.tables) == {"accounts", "transfers", "audit_log", "fees"}  # the table after a body still parses
    assert {n: r.kind for n, r in s.routines.items()} == {"settle": "function", "daily": "view", "log_it": "trigger"}
    assert not s.unsupported
    refs = s.routines["settle"].references(set(s.tables), {"daily"}, {"settle", "log_it"})
    # a quoted DELETE is data, not a write; `t` and `a` are aliases, not tables
    assert refs == {"reads": ["accounts", "transfers"], "writes": ["accounts", "audit_log"]}
    assert s.routines["log_it"].on == "transfers"
    assert s.routines["settle"].at == "pg.sql:5"


def test_sql_server_batches_split_on_go(tmp_path):
    s = _schema(tmp_path, "ms.sql", "CREATE TABLE dbo.orders (id int)\nGO\n"
                "CREATE PROCEDURE dbo.close_day AS\n  DELETE FROM dbo.orders;\n  EXEC dbo.notify;\nGO\n"
                "CREATE PROC notify AS SELECT 1 FROM orders;\nGO\n"
                "ALTER PROCEDURE close_day AS\n  TRUNCATE TABLE orders;\nGO\n")  # fmt: skip
    assert set(s.tables) == {"orders"} and not s.unsupported
    assert set(s.routines) == {"close_day", "notify"}
    assert "TRUNCATE" in s.routines["close_day"].text  # ALTER under GO replaces the definition
    refs = s.routines["close_day"].references({"orders"}, set(), {"close_day", "notify"})
    assert refs == {"writes": ["orders"]}


def test_mysql_delimiter_blocks(tmp_path):
    s = _schema(tmp_path, "my.sql", "CREATE TABLE stock (id int, qty int);\nDELIMITER //\n"
                "CREATE PROCEDURE restock(IN n INT)\nBEGIN\n  UPDATE stock SET qty = qty + n;\n"
                "  IF n > 10 THEN CALL warn(); END IF;\nEND //\n"
                "CREATE PROCEDURE warn() BEGIN SELECT 1; END //\nDELIMITER ;\nCREATE TABLE after_block (id int);\n")  # fmt: skip
    assert set(s.tables) == {"stock", "after_block"} and not s.unsupported
    refs = s.routines["restock"].references(set(s.tables), set(), {"restock", "warn"})
    assert refs == {"calls": ["warn"], "writes": ["stock"]}


def test_oracle_declare_section_and_run_mark(tmp_path):
    s = _schema(tmp_path, "ora.sql", "CREATE TABLE ledger (id int);\n"
                "CREATE OR REPLACE PROCEDURE post_all IS\n  v NUMBER;\nBEGIN\n  MERGE INTO ledger l USING ledger s ON (1=1)\n"
                "  WHEN MATCHED THEN UPDATE SET l.id = s.id;\n  CASE WHEN v > 1 THEN v := 2; END CASE;\nEND post_all;\n/\n"
                "CREATE TABLE later (id int);\n")  # fmt: skip
    assert set(s.tables) == {"ledger", "later"} and not s.unsupported
    assert s.routines["post_all"].references({"ledger", "later"}, set(), set()) == {"reads": ["ledger"],
                                                                                    "writes": ["ledger"]}


def test_drop_and_replace_and_an_unknown_drop(tmp_path):
    base = _w(tmp_path, "a.sql", "CREATE TABLE t (id int);\nCREATE VIEW v AS SELECT id FROM t;\n"
              "CREATE FUNCTION f() RETURNS int AS $$ SELECT 1 $$ LANGUAGE sql;\n")  # fmt: skip
    mig = _w(tmp_path, "m.sql", "DROP VIEW IF EXISTS v;\nCREATE OR REPLACE FUNCTION f() RETURNS int AS $$ SELECT 2 $$ "
             "LANGUAGE sql;\nDROP PROCEDURE nowhere;\n")  # fmt: skip
    s = build_schema([base, mig])
    assert set(s.routines) == {"f"} and "SELECT 2" in s.routines["f"].text
    assert [u.at for u in s.unsupported] == ["m.sql:3"]  # dropping what is not there is kept, not lost


# ------------------------------------------------------------------ the graph


def test_routines_in_the_graph_are_explicit_edges_to_db_entities(tmp_path):
    g = Graph("t")
    SQLAdapter.from_files([_w(tmp_path, "pg.sql", PG)]).emit(g)
    assert g.nodes["procedure:db.settle"].attrs["kind"] == "function"
    assert g.nodes["view:db.daily"].attrs["pointer"] == "/routines/daily"
    assert g.nodes["procedure:db.log_it"].attrs["on"] == "transfers"
    edges = {(e.source, e.target, e.type): e for e in g.edges.values()}
    assert ("procedure:db.settle", "entity:db.accounts", "writes") in edges
    assert ("view:db.daily", "entity:db.transfers", "reads") in edges
    assert ("procedure:db.log_it", "procedure:db.settle", "calls") in edges
    assert ("procedure:db.log_it", "entity:db.transfers", "reads") in edges
    assert {e.confidence for k, e in edges.items() if k[0].startswith(("procedure:", "view:"))} == {"explicit"}


def test_a_db_source_objects_list_limits_the_routines(tmp_path):
    g = Graph("t")
    SQLAdapter.from_files([_w(tmp_path, "pg.sql", PG)], objects=["tables", "columns", "views"]).emit(g)
    assert "view:db.daily" in g.nodes and not any(n.startswith("procedure:") for n in g.nodes)


def test_flags_and_schedules_reach_the_graph_through_ecvt_yaml(tmp_path):
    for name in ("openapi.json", "schema.sql"):
        (tmp_path / name).write_bytes((WALLET / name).read_bytes())
    _w(tmp_path, "flags.yaml", "flags:\n  instant_transfers: false  # off until the bank signs\n")
    _w(tmp_path, "crontab", "# name: nightly-settlement\n0 2 * * * /app/settle --all\n")
    _w(tmp_path, "ecvt.yaml", "version: 1\nproject: demo\nsources:\n"
       "  - {id: api, type: repo, path: ., contract: openapi.json, flags: [flags.yaml], schedules: [crontab]}\n"
       "  - {id: db, type: db, schema_files: [schema.sql]}\n")  # fmt: skip
    out = tmp_path / "g.json"
    assert main(["graph", "--sources", str(tmp_path / "ecvt.yaml"), "-o", str(out)]) == 0
    nodes = {n["id"]: n["attrs"] for n in json.loads(out.read_text())["nodes"]}
    assert nodes["config_key:flag.instant_transfers"]["kind"] == "flag"
    assert nodes["config_key:cron.nightly-settlement"]["schedule"] == "0 2 * * *"


# ------------------------------------------------------------------ flags and cron


def test_flagd_and_plain_flags(tmp_path):
    g = Graph("t")
    FlagAdapter(_w(tmp_path, "f.json", json.dumps({"flags": {"new-checkout": {
        "state": "DISABLED", "variants": {"on": True, "off": False}, "defaultVariant": "off"}}}))).emit(g)
    FlagAdapter(_w(tmp_path, "f.yaml", "features:\n  fee_v2: true\n  limit: 500\n"), source_id="flags_2").emit(g)
    a = g.nodes["config_key:flag.new-checkout"].attrs
    assert (a["kind"], a["enabled"], a["default"], a["pointer"]) == ("flag", False, False, "/flags/new-checkout")
    assert g.nodes["config_key:flag.limit"].attrs["default"] == 500
    with pytest.raises(ValueError, match="flags"):
        FlagAdapter(_w(tmp_path, "x.yaml", "limits: {daily: 1}\n"))


def test_crontab_kubernetes_and_schedules_files(tmp_path):
    jobs = crontab_jobs("SHELL=/bin/sh\n# name: settle\n0 2 * * * /app/settle\n\n@hourly /app/ping > /dev/null\n")
    assert [(j["name"], j["schedule"], j["line"]) for j in jobs] == [("settle", "0 2 * * *", 3),
                                                                     ("app_ping", "@hourly", 5)]  # fmt: skip
    with pytest.raises(ValueError, match="line 1"):
        crontab_jobs("every night run it\n")
    k8s = _w(tmp_path, "jobs.yaml", "kind: ConfigMap\nmetadata: {name: x}\n---\nkind: CronJob\n"
             "metadata: {name: report}\nspec:\n  schedule: '*/15 * * * *'\n  jobTemplate:\n    spec:\n      template:\n"
             "        spec:\n          containers: [{image: app, command: [python, report.py]}]\n")  # fmt: skip
    g = Graph("t")
    CronAdapter(k8s).emit(g)
    CronAdapter(_w(tmp_path, "s.yaml", "schedules:\n  report: {cron: '0 6 * * 1', command: weekly}\n"),
                source_id="s2").emit(g)  # fmt: skip
    assert g.nodes["config_key:cron.report"].attrs["value"] == {"schedule": "*/15 * * * *",
                                                                "command": "python report.py"}  # fmt: skip
    assert g.nodes["config_key:cron.report_2"].attrs["schedule"] == "0 6 * * 1"  # same name: suffixed, not lost


def test_flag_and_schedule_changes_are_config_items(tmp_path):
    items = diff_flags(_w(tmp_path, "a.yaml", "flags: {fee_v2: false, old: true}\n"),
                       _w(tmp_path, "b.yaml", "flags: {fee_v2: true, new: 1}\n"))  # fmt: skip
    assert sorted((i.kind, i.element, i.change) for i in items) == [
        ("config", "config_key:flag.fee_v2", "value"), ("config", "config_key:flag.new", "added"),
        ("config", "config_key:flag.old", "removed")]  # fmt: skip
    items = diff_schedules(_w(tmp_path, "c1", "# name: settle\n0 2 * * * /app/settle\n"),
                           _w(tmp_path, "c2", "# name: settle\n0 3 * * * /app/settle\n"))  # fmt: skip
    assert [(i.element, i.change, i.after["schedule"]) for i in items] == [("config_key:cron.settle", "value", "0 3 * * *")]


def test_a_change_folder_with_a_flags_block(tmp_path):
    _w(tmp_path, "before.yaml", "flags: {instant: false}\n")
    _w(tmp_path, "after.yaml", "flags: {instant: true}\n")
    _w(tmp_path, "change.yaml", "id: f1\nkind: config\ntitle: t\ndocument: d\nflags: {before: before.yaml, "
       "after: after.yaml}\n")  # fmt: skip
    record = ingest_change(tmp_path, root=tmp_path)
    assert record.diffed == ["flags"] and [i.element for i in record.items] == ["config_key:flag.instant"]
    assert [s.id for s in record.sources] == ["flags_before", "flags_after"]


# ------------------------------------------------------------------ diff and impact


def test_a_routine_diff_ignores_reformatting_and_sees_a_new_body(tmp_path):
    before = _w(tmp_path, "a.sql", "CREATE TABLE t (id int);\nCREATE VIEW v AS SELECT id FROM t;\n")
    same = _w(tmp_path, "b.sql", "CREATE TABLE t (id int);\ncreate view v as\n   select id\n   from t;\n")
    assert diff_schema([before], after=[same]) == []
    mig = _w(tmp_path, "m.sql", "CREATE OR REPLACE VIEW v AS SELECT id FROM t WHERE id > 0;\n"
             "CREATE PROCEDURE p() BEGIN DELETE FROM t; END;\n")  # fmt: skip
    got = {(i.element, i.change) for i in diff_schema([before], migration=[mig])}
    assert got == {("view:db.v", "changed"), ("procedure:db.p", "added")}


def test_a_changed_procedure_starts_at_the_tables_it_writes(tmp_path):
    proc = "CREATE PROCEDURE book(a int) BEGIN INSERT INTO transfers (id) VALUES (a); END;\n"
    before = _w(tmp_path, "a.sql", WALLET.joinpath("schema.sql").read_text() + proc)
    mig = _w(tmp_path, "m.sql", proc.replace("BEGIN", "BEGIN UPDATE accounts SET balance = 0;").replace(
        "CREATE", "CREATE OR REPLACE"))  # fmt: skip
    items = diff_schema([before], migration=[mig])
    assert [(i.element, i.change) for i in items] == [("procedure:db.book", "changed")]
    graph = build_graph("wallet-api", spec=WALLET / "openapi.json", schema=[before], scenarios=FROZEN, root=ROOT)
    assert _starts(items[0], graph) == ["procedure:db.book", "entity:db.accounts", "entity:db.transfers"]
    record = ChangeRecord(id="p1", kind="schema", title="t", document="d", diffed=["schema"], items=items)
    impact = map_impact(record, graph, read_scenarios_jsonl(FROZEN), use_model=False)
    assert impact.counts()["rerun"] > 0  # the operations on those tables, and their scenarios


# ------------------------------------------------------------------ knowledge pinned to the graph schema


def _flow(base: Path, cid: str, graph_schema: str | None) -> Path:
    flow = base / f"change-{cid}"
    (flow / "before").mkdir(parents=True)
    (flow / "before" / "scenarios.jsonl").write_text(FROZEN.read_text())
    path = [{"type": "exercises"}, {"type": "accepts"}]
    (flow / "change.json").write_text(json.dumps({"id": cid, "items": [{"element": "attribute:TransferIn.amount",
                                                                         "change": "type"}]}))  # fmt: skip
    (flow / "impact.json").write_text(json.dumps({"change": cid, "kind": "contract", "scenarios": [
        {"id": "fz-01", "elements": ["attribute:TransferIn.amount"], "path": path}]}))
    (flow / "regression.json").write_text(json.dumps({"scenarios": [{"id": "fz-01", "change": "newly_failing"}]}))
    if graph_schema:
        (flow / "graph.json").write_text(json.dumps({"schema_version": graph_schema}))
    return flow


def test_knowledge_records_the_graph_schema_its_flows_were_walked_on(tmp_path):
    k = learn([_flow(tmp_path, "a", "1.3"), _flow(tmp_path, "b", "1.3")])
    assert k.graph_schema == "1.3" and not k.unpinned
    back = Knowledge.read(k.write(tmp_path / "k.json"), graph_schema="1.3")
    assert back.signatures == k.signatures and back.graph_schema == "1.3"
    old = learn([_flow(tmp_path, "c", None)])  # a flow from before graph.json was kept
    assert old.unpinned == [(tmp_path / "change-c").as_posix()] and old.graph_schema == SCHEMA_VERSION


def test_a_1_2_knowledge_file_is_refused_against_a_1_3_graph(tmp_path):
    stale = learn([_flow(tmp_path, "a", "1.2")]).write(tmp_path / "k.json")
    assert json.loads(stale.read_text())["graph_schema"] == "1.2"
    with pytest.raises(ValueError, match=r"learned on graph schema 1\.2, but the graph is 1\.3.*Rebuild"):
        Knowledge.read(stale, graph_schema="1.3")
    unrecorded = _w(tmp_path, "old.json", json.dumps({"schema_version": "1.0", "signatures": {}}))
    with pytest.raises(ValueError, match="unrecorded graph schema"):
        Knowledge.read(unrecorded, graph_schema="1.3")
    assert Knowledge.read(unrecorded).graph_schema is None  # unpinned reads (benchmarks) still work


def test_flows_walked_on_different_graph_schemas_are_not_mixed(tmp_path):
    with pytest.raises(ValueError, match="different graph schemas"):
        learn([_flow(tmp_path, "a", "1.2"), _flow(tmp_path, "b", "1.3")])


def test_ecvt_impact_refuses_stale_knowledge(tmp_path, capsys):
    stale = learn([_flow(tmp_path, "a", "1.2")]).write(tmp_path / "k.json")
    argv = ["impact", "--change", str(WALLET / "changes" / "c3-transfer-fee"), "--scenarios", str(FROZEN),
            "--no-model", "--knowledge", str(stale), "-o", str(tmp_path / "i.json")]  # fmt: skip
    assert main(argv) == 1
    assert "Rebuild it" in capsys.readouterr().err and not (tmp_path / "i.json").exists()


def test_the_knowledge_path_lives_outside_the_repository(tmp_path, monkeypatch, capsys):
    base = settings.load_settings(root=tmp_path, environ={})
    assert settings.knowledge_path(base) is None
    inside = {**base, "knowledge": {"path": "runs/knowledge.json"}}
    with pytest.raises(ValueError, match="inside the repository"):
        settings.knowledge_path(inside)
    outside = {**base, "knowledge": {"path": str(tmp_path / "private" / "knowledge.json")}}
    assert settings.knowledge_path(outside) == tmp_path / "private" / "knowledge.json"
    monkeypatch.setattr(settings, "load_settings", lambda *a, **k: outside)
    assert main(["knowledge", str(_flow(tmp_path, "a", SCHEMA_VERSION))]) == 0
    assert (tmp_path / "private" / "knowledge.json").is_file()
    assert "graph schema " + SCHEMA_VERSION in capsys.readouterr().out
