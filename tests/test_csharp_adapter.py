"""CSharpAdapter (M6-T4, ADR 0040): methods as `code` nodes, the operation each
controller action serves, calls resolved by name. The fixture is a made-up payroll
service: no line of a real system is in this repository."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ecvt.adapters import build_graph
from ecvt.adapters.api import APIAdapter
from ecvt.adapters.csharp import CSharpAdapter, blank, method_at, methods
from ecvt.graph import SCHEMA_VERSION, Graph

FIX = Path(__file__).parent / "fixtures" / "csharp"
SRC = FIX / "src"
CTRL = "code:Demo.Api.Controllers.PayrollController"
CALC = "code:Demo.Application.Features.CalculatePayrollCmdHandler"
GET = "code:Demo.Application.Features.GetPayrollQueryHandler"
BLL = "code:Demo.BLL.PayrollBLL"


@pytest.fixture(scope="module")
def graph() -> Graph:
    return build_graph("demo", spec=FIX / "openapi.json", code=[SRC], root=FIX)


def _line_of(path: Path, needle: str) -> int:
    return next(
        n for n, line in enumerate(path.read_text().splitlines(), start=1) if needle in line
    )


def test_methods_with_a_body_are_read_and_signatures_are_not():
    raw = (SRC / "BLL" / "PayrollBLL.cs").read_text()
    found = [(m.cls, m.name) for m in methods(raw)]
    assert found == [
        ("PayrollBLL", n)
        for n in ("GrossToNet", "CalcSsiBase", "CalcIncomeTax", "MinWage", "Unused")
    ]
    first = methods(raw)[0]
    assert first.qualified == "Demo.BLL.PayrollBLL.GrossToNet"
    assert first.line == _line_of(
        SRC / "BLL" / "PayrollBLL.cs", "public async Task<Calc> GrossToNet"
    )


def test_comments_and_strings_are_blanked_but_lines_are_kept():
    raw = 'a("{ x }"); // b(\n/* c(\n */ d(@"e""{")'
    out = blank(raw)
    assert out.count("\n") == raw.count("\n") and len(out) == len(raw)
    assert "{" not in out and "b(" not in out and "c(" not in out and "d(" in out


def test_every_method_is_a_code_node_and_build_output_is_skipped(graph):
    names = {n.name for n in graph.nodes.values() if n.type == "code"}
    assert "Demo.BLL.PayrollBLL.CalcSsiBase" in names
    assert "Demo.Api.Controllers.PayrollController.Preview" in names
    assert not any("Skipped" in n for n in names)  # under bin/
    node = graph.nodes[f"{BLL}.CalcSsiBase"]
    assert node.attrs["source"] == "cs:src/BLL/PayrollBLL.cs"
    assert graph.sources["cs:src/BLL/PayrollBLL.cs"].kind == "csharp"


def test_a_route_states_the_operation_an_action_serves(graph):
    edge = graph.edges[("operation:PUT /api/v1/Payroll/Calculate", f"{CTRL}.Calculate", "calls")]
    assert (
        edge.confidence == "explicit"
    )  # class [Route] + [HttpPut] + [Route("calculate")], any case
    assert (
        edge.evidence[0].pointer
        == f"/lines/{_line_of(SRC / 'Api/Controllers/PayrollController.cs', 'Calculate(')}"
    )
    assert ("operation:GET /api/v1/Payroll/{id}", f"{CTRL}.Get", "calls") in graph.edges  # {id:int}


def test_a_route_the_contract_lacks_links_nothing():
    api = APIAdapter(FIX / "openapi.json")
    adapter = CSharpAdapter([SRC], index=api.index())
    g = Graph(target="demo")
    api.emit(g)
    adapter.emit(g)
    assert adapter.unmatched == ["POST /api/v1/Payroll/Preview"]
    assert not graph_edges_into(g, f"{CTRL}.Preview")


def graph_edges_into(g: Graph, nid: str) -> list:
    return [e for e in g.edges.values() if e.target == nid]


def test_a_mediatr_request_reaches_its_handler(graph):
    edge = graph.edges[(f"{CTRL}.Calculate", f"{CALC}.Handle", "calls")]
    assert edge.confidence == "inferred"
    assert (f"{CTRL}.Get", f"{GET}.Handle", "calls") in graph.edges  # an expression body
    # the request named only in a comment is not sent
    assert not any(
        e.source == f"{CTRL}.Calculate" and "Archive" in e.target for e in graph.edges.values()
    )


def test_a_call_is_resolved_by_name_own_class_first(graph):
    assert (f"{CALC}.Handle", f"{BLL}.GrossToNet", "calls") in graph.edges  # through an interface
    assert (f"{GET}.Handle", f"{GET}.Map", "calls") in graph.edges
    assert (f"{GET}.Handle", f"{CALC}.Map", "calls") not in graph.edges  # a bare call stays home
    assert (f"{BLL}.GrossToNet", f"{BLL}.CalcIncomeTax", "calls") in graph.edges  # this.
    assert (f"{BLL}.CalcSsiBase", f"{BLL}.MinWage", "calls") in graph.edges
    edge = graph.edges[(f"{BLL}.GrossToNet", f"{BLL}.CalcSsiBase", "calls")]
    assert (
        edge.evidence[0].pointer
        == f"/lines/{_line_of(SRC / 'BLL/PayrollBLL.cs', 'c.Ssi = CalcSsiBase')}"
    )


def test_a_changed_step_reaches_only_the_operations_that_run_it(graph):
    reached = graph.dependents([f"{BLL}.MinWage"])
    ops = sorted(n for n in reached if n.startswith("operation:"))
    assert ops == ["operation:PUT /api/v1/Payroll/Calculate"]
    path = [e.target for e in reached["operation:PUT /api/v1/Payroll/Calculate"]]
    assert path == [
        f"{CTRL}.Calculate",
        f"{CALC}.Handle",
        f"{BLL}.GrossToNet",
        f"{BLL}.CalcSsiBase",
        f"{BLL}.MinWage",
    ]
    assert not any(n.startswith("operation:") for n in graph.dependents([f"{BLL}.Unused"]))


def test_a_changed_line_belongs_to_its_method():
    raw = (SRC / "BLL" / "PayrollBLL.cs").read_text()
    inside = _line_of(SRC / "BLL" / "PayrollBLL.cs", "var ceiling")
    assert method_at(raw, inside).name == "CalcSsiBase"
    assert (
        method_at(
            raw, _line_of(SRC / "BLL" / "PayrollBLL.cs", "Task<Calc> GrossToNet(int periodId);")
        )
        is None
    )


def test_the_graph_is_the_same_on_every_build_and_reads_back(graph, tmp_path):
    again = build_graph("demo", spec=FIX / "openapi.json", code=[SRC], root=FIX)
    assert json.dumps(again.to_dict(), sort_keys=True) == json.dumps(
        graph.to_dict(), sort_keys=True
    )
    back = Graph.read(graph.write(tmp_path / "graph.json"))
    assert back.counts()["code"] == graph.counts()["code"]
    assert json.loads((tmp_path / "graph.json").read_text())["schema_version"] == SCHEMA_VERSION


def test_same_class_name_in_two_namespaces_stays_two_classes(tmp_path):
    (tmp_path / "a.cs").write_text("namespace A { public class Calc { public int Run() { return Base(); }\n"
                                   "  private int Base() => 1; } }")  # fmt: skip
    (tmp_path / "b.cs").write_text("namespace B { public class Calc { private int Base() => 2; } }")
    g = Graph(target="t")
    CSharpAdapter([tmp_path], root=tmp_path).emit(g)
    assert ("code:A.Calc.Run", "code:A.Calc.Base", "calls") in g.edges
    assert ("code:A.Calc.Run", "code:B.Calc.Base", "calls") not in g.edges


PRIMARY = """namespace N;
internal sealed class Svc(IDb db)
{
    public async Task<int> GetAsync(int x) { return await db.Get(x); }
    public void Save() => db.Save();
}
public sealed class Child(IDb db) : Base(db) { public void C() { Save(); } }
public record Row<TK>(int X) where TK : class { public int D() => X; }
public readonly record struct Pair(int A, int B) { public int Sum() => A + B; }
public record Plain(int X);
"""


def test_a_type_with_a_primary_constructor_is_not_read_as_a_method():
    """C# 12: `class Svc(IDb db) { … }` declares a type, not a method. Read as one,
    its body swallowed every method inside it."""
    assert [(m.cls, m.name) for m in methods(PRIMARY)] == [
        ("Svc", "GetAsync"),
        ("Svc", "Save"),
        ("Child", "C"),
        ("Row", "D"),
        ("Pair", "Sum"),
    ]


def test_a_call_into_a_primary_constructor_type_is_linked(tmp_path):
    (tmp_path / "svc.cs").write_text(PRIMARY)
    g = Graph(target="t")
    CSharpAdapter([tmp_path], root=tmp_path).emit(g)
    assert ("code:N.Child.C", "code:N.Svc.Save", "calls") in g.edges
    assert "code:N.Svc" not in g.nodes
