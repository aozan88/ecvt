# ADR 0038 — IKYS is the owner's own system; its replay runs, documents are sanitised first

**Status:** Accepted (owner, 2026-12-08: the replay ran with no change in the IKYS repository; only aggregate rates entered ECVT, G6-2)
**Date:** 2026-12-03
**Context:** ADR 0032 kept every institution's system private until IKYS's ownership
was decided, and held M6-T4 and G6's replay item until then. The owner decided on
2026-12-03: IKYS has no institutional ownership. Its host, system and repository are
the owner's own, and its data has been altered. Only its documents may still hold
real, sensitive data. They are old, and have to be cloned and adapted before use.

**Decision:**
- **IKYS is not an institution's system.** ADR 0032's private-by-default rule no
  longer covers it; it still covers any other institution's system.
- **M6-T4 runs.** Its inputs are the owner's IKYS repository (git history:
  contracts, migrations, documents before and after each change) and host. The
  owner says which repository, host and folders ECVT may read. The session reaches
  them through the environment's allowed hosts, an attached repository or a folder
  on the owner's computer, each approved by the owner.
- **Documents are sanitised before any use.** A document is cloned, then names of
  people, institutions, hosts and any real record are replaced before ECVT or a
  model reads it. The real terms go into `ECVT_PRIVATE_TERMS` (`.env`, never the
  repository). G6-3b (the leak check with those terms) must pass on the sanitised
  set before anything from it enters this repository, a report or the Domain Map.
- **What enters this repository:** aggregate rates (selection P / R, catch rate, n)
  through G6-2 (`ECVT_PRIVATE_REPLAY`), and sanitised change records only if the
  leak check passes. The replay changes nothing in the IKYS repository and adds no
  dependency to it (owner, 2026-12-07). Its raw inputs (contracts built from the code,
  scenarios, labels, outputs) live in the replay session's working folder and are
  handed to the owner as files; a separate clone or branch may hold them later, if
  the owner chooses.
- `plugins/ikys/` may grow past its stub when M6-T4 needs code. Its stub rule in
  `gates/privacy.yaml` is removed in that PR, and the leak check then reads the
  code like any other file.

**Consequences:** G6 can close: its IKYS item no longer waits on an ownership answer.
Model calls of the replay send sanitised IKYS diffs to the Claude API, as for any
target. A missed sensitive term is caught only if it is in `ECVT_PRIVATE_TERMS`; the
pattern rules (ID numbers, IBANs, phones, e-mail) catch the rest.

**Alternatives Considered:**
- Keep IKYS private under ADR 0032: rejected. The ownership it waited for is decided.
- Use the documents as they are: rejected. They may hold real, sensitive data.
- Replace IKYS with a synthetic target: rejected, as in ADR 0032; it measures
  nothing a real change history would.
