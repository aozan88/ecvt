# ADR 0040 — Methods of the code are graph nodes; a changed line belongs to its method (amends ADR 0028)

**Status:** Accepted (owner, 2026-12-08: the C# adapter and code commits carried the IKYS replay, 7 changes, G6-2)
**Date:** 2026-12-04
**Context:** M6-T4 replays real changes of IKYS (ADR 0038), an ASP.NET + MediatR
system. Its change → fix chains are calculation code: none of the six chosen moves the
contract, a setting or the schema, so the Swagger diff is empty and no adapter sees the
change. A model could read the C# diff, but the graph had no node for the code to start
a walk from. ADR 0028 closed the node and edge types; adding one needs an ADR.

**Decision:**
- **Graph schema 1.1.** Node type `code`: one per method with a body,
  `code:<namespace>.<class>.<method>` (overloads share it). Edge type `calls`: the
  caller depends on the callee, so a walk from a changed method climbs to its callers.
- **`CSharpAdapter`** (`ecvt/adapters/csharp.py`), regular expressions, no compiler.
  It is a framework reader, not a system's: ASP.NET routes and MediatR are conventions
  many systems share, so it is in `ecvt/adapters/`, and anything IKYS-specific stays in
  `plugins/ikys/` (rule 5).
  - `operation -calls-> code`, `explicit`: an action's route attributes and its
    class's `[Route]` state the operation; only the contract's operations are linked.
  - `code -calls-> code`, `inferred`: a call resolved by name. A bare call (or `this.`,
    `base.`) goes to the caller's own class when it has the method, any other to every
    method of that name. A MediatR request type named in a method goes to its handler's
    `Handle`. Comments and strings are blanked first.
- **A changed line belongs to its method** (`method_at`), as a document line belongs to
  its section (ADR 0039). A line outside any body (an interface signature, a field)
  belongs to none.
- **A commit is a change record** (`ecvt/code_changes.py`, M6-T4): kind `business_rule`,
  one `code` item per changed method (added / removed / changed), the message as its
  document and the diff as `document_diff`, so a model's quote is checked against it.
  The walk starts at each method; the model classifies what it reaches, as for a rule.

**Consequences:** On IKYS's Bordro service ($0, 1.3 s): 747 methods, 1,746 calls, and
all 199 contract operations linked to their action. In the four chains checked, the
changed lines land in the methods their fix commits later touched. The six changed
payroll methods each reach 2–4 operations, the same calculation endpoints: an
operation-level walk cannot tell them apart. Selection needs scenarios linked to the steps they check; the replay (M6-T4)
adds that next. The Domain Map shows `code` nodes. Every exported graph moves to
schema 1.1 (a minor bump: the envelope is unchanged).

**Alternatives Considered:**
- A model reads the C# diff and names the operation: rejected as the only path. It
  costs a call per change, and code already knows which method a line is in.
- Roslyn or a .NET call-graph tool: rejected for now. It needs a .NET build of every
  replayed commit; regex reads any checkout in about a second. It comes back if a
  measured miss needs it.
- Use `rule` or `workflow` nodes for methods: rejected. A rule is a statement a
  document makes, and a workflow a sequence of operations; a method is neither.
- Put the adapter in `plugins/ikys/`: rejected. Nothing in it names IKYS.
