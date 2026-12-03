"""M6-T1 (ADR 0033): a DB schema change — SQL DDL or an Alembic migration — as a typed
change record, by code, with nothing the reader does not model dropped silently."""

import json
from pathlib import Path

import pytest

from ecvt.adapters import build_graph
from ecvt.adapters.sql import build_schema, normal_type, sql_ops
from ecvt.changes import diff_schema, ingest_change

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "schema-change"
WALLET = ROOT / "examples" / "wallet-api"


def _key(item):
    return (item.change, item.element, item.before, item.after)


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_a_sql_migration_becomes_typed_items():
    items = diff_schema([FIX / "schema.sql"], migration=[FIX / "0002_fee.sql"])
    got = {(i.change, i.element): (i.before, i.after) for i in items}
    assert got[("default", "attribute:db.accounts.balance")] == ("0", "10")
    assert got[("required", "attribute:db.accounts.owner")] == (True, False)
    assert got[("type", "attribute:db.transfers.amount")] == ("NUMERIC(12,2)", "NUMERIC(14,2)")
    assert got[("added", "attribute:db.transfers.fee")] == (
        None, {"type": "NUMERIC(12,2)", "required": True, "default": "0"},
    )  # fmt: skip
    # a rename is one item, named as it was: the node the impact walk starts from
    assert got[("renamed", "attribute:db.transfers.target")] == ("target", "destination")
    # a dropped unique index is a dropped unique constraint; a multi-column one names the table
    assert got[("unique", "attribute:db.accounts.owner")][1] is None
    assert ("unique", "entity:db.transfers") in got
    checks = [i for i in items if i.change == "check"]
    assert {(i.before or {}).get("name") or i.after["name"] for i in checks} == {
        "positive",
        "no_self",
    }
    # the data statement is kept, with its table and where it is
    unsupported = [i for i in items if i.change == "unsupported"]
    assert [(i.element, i.after, i.pointer) for i in unsupported] == [
        ("entity:db.transfers", "UPDATE transfers SET fee = 0", "/statements/0002_fee.sql:13")
    ]
    # the non-unique index, BEGIN and COMMIT change no behaviour and make no item
    assert len(items) == 11


def test_a_rename_carries_its_constraints():
    """`target` keeps its foreign key through the rename: no `reference` item."""
    items = diff_schema([FIX / "schema.sql"], migration=[FIX / "0002_fee.sql"])
    assert not [i for i in items if i.change == "reference"]


def test_alembic_and_sql_give_the_same_record():
    sql = diff_schema([FIX / "schema.sql"], migration=[FIX / "0002_fee.sql"])
    alembic = diff_schema(
        [FIX / "alembic" / "0001_init.py"], migration=[FIX / "alembic" / "0002_fee.py"]
    )
    assert sorted(map(_key, sql), key=str) == sorted(map(_key, alembic), key=str)


def test_a_snapshot_diff_sees_a_rename_as_removed_and_added(tmp_path):
    before = _write(
        tmp_path, "a.sql", "CREATE TABLE t (id int primary key, name varchar(10) not null);"
    )
    after = _write(tmp_path, "b.sql",
                   "create table T (ID integer primary key, full_name VARCHAR(10) NOT NULL, ok bool default true);")  # fmt: skip
    got = sorted((i.change, i.element) for i in diff_schema([before], after=[after]))
    assert got == [("added", "attribute:db.t.full_name"), ("added", "attribute:db.t.ok"),
                   ("removed", "attribute:db.t.name")]  # fmt: skip


def test_a_new_and_a_dropped_table(tmp_path):
    before = _write(tmp_path, "a.sql", "CREATE TABLE old (id int primary key);")
    mig = _write(
        tmp_path, "m.sql", "DROP TABLE old CASCADE; CREATE TABLE fresh (id int, note text);"
    )
    got = sorted((i.change, i.element) for i in diff_schema([before], migration=[mig]))
    assert got == [("added", "attribute:db.fresh.id"), ("added", "attribute:db.fresh.note"),
                   ("added", "entity:db.fresh"), ("removed", "attribute:db.old.id"),
                   ("removed", "entity:db.old")]  # fmt: skip


def test_a_table_rename_is_one_item(tmp_path):
    before = _write(
        tmp_path, "a.sql", "CREATE TABLE ledger (id int primary key, amount numeric(5,2));"
    )
    mig = _write(
        tmp_path,
        "m.sql",
        "ALTER TABLE ledger RENAME TO entries; ALTER TABLE entries ADD COLUMN memo text;",
    )
    got = sorted(_key(i) for i in diff_schema([before], migration=[mig]))
    assert got == [("added", "attribute:db.entries.memo", None, {"type": "TEXT"}),
                   ("renamed", "entity:db.ledger", "ledger", "entries")]  # fmt: skip


@pytest.mark.parametrize("statement", [
    "ALTER TABLE nowhere ADD COLUMN x int",          # names a table the state lacks
    "ALTER TABLE t DROP CONSTRAINT not_there",       # names a constraint it lacks
    "CREATE VIEW v AS SELECT 1",                     # not modelled
    "CREATE UNIQUE INDEX u ON t (lower(name))",      # an expression index
    "ALTER TABLE t MODIFY name varchar(20)",         # another dialect's syntax
])  # fmt: skip
def test_what_the_reader_does_not_model_is_kept(tmp_path, statement):
    before = _write(tmp_path, "a.sql", "CREATE TABLE t (id int primary key, name varchar(10));")
    mig = _write(tmp_path, "m.sql", statement + ";")
    items = diff_schema([before], migration=[mig])
    assert [i.change for i in items] == ["unsupported"]
    assert items[0].pointer == "/statements/m.sql:1"


def test_comments_and_quoted_semicolons_do_not_split_statements():
    ops = sql_ops(
        "-- a; b\nCREATE TABLE t (/* x; */ s text DEFAULT 'a;b');\n\nALTER TABLE t ADD c int;",
        "f.sql",
    )
    assert [(o.action, o.at) for o in ops] == [
        ("create_table", "f.sql:2"),
        ("add_column", "f.sql:4"),
    ]
    assert ops[0].args["columns"][0].default == "'a;b'"


def test_types_are_compared_by_meaning_not_spelling():
    assert normal_type("numeric( 12 , 2 )") == normal_type("DECIMAL(12,2)") == "NUMERIC(12,2)"
    assert normal_type("int") == normal_type("INTEGER") and normal_type("bool") == "BOOLEAN"


def test_alembic_execute_is_read_as_sql_and_data_changes_are_kept(tmp_path):
    before = _write(tmp_path, "a.sql", "CREATE TABLE t (id int primary key, name varchar(10));")
    mig = _write(tmp_path, "0002.py", (
        "from alembic import op\n\ndef upgrade():\n"
        "    op.execute('ALTER TABLE t ALTER COLUMN name SET NOT NULL')\n"
        "    op.bulk_insert(None, [])\n"
    ))  # fmt: skip
    got = [(i.change, i.element, i.pointer) for i in diff_schema([before], migration=[mig])]
    assert got[0] == ("required", "attribute:db.t.name", "/tables/t/columns/name")
    assert got[1][0] == "unsupported" and got[1][2] == "/statements/0002.py:5"


def test_a_python_file_without_upgrade_is_refused(tmp_path):
    with pytest.raises(ValueError, match="not an Alembic migration"):
        build_schema([_write(tmp_path, "x.py", "print(1)\n")])


# ------------------------------------------------------------------ change folder, graph, CLI


def test_change_folder_with_a_schema_block():
    record = ingest_change(FIX, root=ROOT)
    assert record.kind == "schema" and record.diffed == ["schema"]
    assert [s.id for s in record.sources] == ["schema_before", "schema_migration"]
    assert record.counts()["unsupported"] == 1 and len(record.items) == 11


@pytest.mark.parametrize("block", [
    "schema: {before: schema.sql}\n",                                         # neither
    "schema: {before: schema.sql, after: schema.sql, migration: 0002_fee.sql}\n",  # both
    "schema: {before: schema.sql, migrations: 0002_fee.sql}\n",               # misspelt
])  # fmt: skip
def test_a_schema_block_names_after_or_migration(tmp_path, block):
    for name in ("schema.sql", "0002_fee.sql"):
        (tmp_path / name).write_text((FIX / name).read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "change.yaml").write_text(
        "id: x\nkind: schema\ntitle: x\ndocument: x\n" + block, encoding="utf-8"
    )
    with pytest.raises(ValueError, match="schema"):
        ingest_change(tmp_path)


def test_the_graph_holds_the_schema_and_builds_the_same_twice(tmp_path):
    def build(paths, out):
        g = build_graph("wallet-api", spec=WALLET / "openapi.json", schema=paths, root=ROOT)
        return g, g.write(tmp_path / out).read_bytes()

    g, first = build([FIX / "schema.sql"], "a.json")
    assert "entity:db.transfers" in g.nodes and "entity:TransferIn" in g.nodes
    col = g.nodes["attribute:db.transfers.source"].attrs
    assert col["references"] == "accounts(id)" and col["required"] is True
    assert ("entity:db.transfers", "attribute:db.transfers.amount", "has_attribute") in g.edges
    assert build([FIX / "schema.sql"], "b.json")[1] == first
    # the Alembic history of the same schema gives the same nodes
    g2, _ = build([FIX / "alembic" / "0001_init.py"], "c.json")

    def db(gr):
        return {n: {k: v for k, v in x.attrs.items() if k not in ("source", "defined_at")}
                for n, x in gr.nodes.items() if ":db." in n}  # fmt: skip

    assert db(g2) == db(g)


def test_ecvt_change_on_a_schema_change(tmp_path, capsys):
    from ecvt.cli import main

    assert main(["change", str(FIX), "-o", str(tmp_path / "c.json")]) == 0
    out = capsys.readouterr().out
    assert "(schema; schema)" in out and "renamed=1" in out
    assert json.loads((tmp_path / "c.json").read_text())["kind"] == "schema"


def test_operations_are_linked_to_the_tables_their_paths_name():
    """M6-T3 (ADR 0033): the inferred `reads` / `writes` edges, by name, with the
    operation and the table or column as evidence."""
    graph = build_graph("wallet-api", spec=WALLET / "openapi.json", schema=[FIX / "schema.sql"], root=ROOT)
    edges = {(e.source, e.type, e.target): e for e in graph.edges.values() if e.type in ("reads", "writes")}
    assert set(edges) == {
        ("operation:POST /accounts", "writes", "entity:db.accounts"),
        ("operation:POST /accounts", "writes", "attribute:db.accounts.owner"),  # a field of that name
        ("operation:POST /transfers", "writes", "entity:db.transfers"),
        ("operation:POST /transfers", "writes", "attribute:db.transfers.amount"),
        ("operation:GET /accounts/{account_id}/balance", "reads", "entity:db.accounts"),
        ("operation:GET /accounts/{account_id}/transactions", "reads", "entity:db.accounts"),
    }  # `source` / `target` are no field of TransferIn: no column edge
    e = edges[("operation:POST /accounts", "writes", "attribute:db.accounts.owner")]
    assert e.confidence == "inferred"
    assert [(x.source, x.pointer) for x in e.evidence] == [
        ("openapi", "/paths/~1accounts/post"), ("schema", "/tables/accounts/columns/owner")]
    no_schema = build_graph("wallet-api", spec=WALLET / "openapi.json")
    assert not [e for e in no_schema.edges.values() if e.type in ("reads", "writes")]


def test_a_schema_change_reaches_scenarios_through_the_inferred_links():
    """Before M6-T3 nothing linked a table to the contract and the walk reached no
    scenario. Now it reaches the scenarios that call an operation on a changed table;
    the contract's rules decide none of them (a column is not a request field), so
    each is a candidate for the model, or `rerun` without it."""
    from agents.a01_manager.change_router import route_by_rules
    from ecvt.impact import map_impact
    from ecvt.schema import read_scenarios_jsonl

    record = ingest_change(FIX, root=ROOT)
    scenarios = WALLET / "scenarios" / "frozen-v1.jsonl"
    graph = build_graph("wallet-api", spec=WALLET / "openapi.json", scenarios=scenarios,
                        schema=[FIX / "schema.sql"], root=ROOT)  # fmt: skip
    impact = map_impact(record, graph, read_scenarios_jsonl(scenarios), use_model=False)
    assert impact.unreached == []  # added columns start from the operations writing the table
    assert impact.counts()["invalidated"] == 0 and impact.counts()["rerun"] == 28
    via = {e["type"] for s in impact.scenarios for e in s.path if e["confidence"] == "inferred"}
    assert via == {"reads", "writes"}
    assert route_by_rules(record, impact).route == "generate_delta"


def test_nothing_in_ecvt_depends_on_graphify():
    """ADR 0034: the spike found no column model to map from, so Graphify is
    neither imported nor an extra."""
    sources = [p for d in ("ecvt", "agents", "plugins", "scripts") for p in (ROOT / d).rglob("*.py")]
    assert not [p for p in sources if "graphify" in p.read_text(encoding="utf-8")]
    assert "graphify" not in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
