"""Views, stored procedures, functions and triggers in a schema file (M8-T9, ADR 0051).

The table parser splits a file on `;`, which cuts a procedure body in pieces. So the
routines are cut out first, whole, and the rest goes to the table parser as before.
A routine's end is found by code, per dialect:

- PostgreSQL: the body is a dollar quote (`$$ … $$`, `$fn$ … $fn$`); the statement
  ends at the `;` after it;
- SQL Server: a `GO` line ends the batch, and a procedure is the whole batch;
- MySQL: `DELIMITER //` names the end mark until the next `DELIMITER`;
- otherwise (Oracle, SQL standard): `BEGIN` / `CASE` open and `END` closes; the
  statement ends at the first `;` where nothing is open. A lone `/` after it is
  Oracle's run mark and is read with it.

What a routine touches is read from its body by code, never by a model and never by
running it (ADR 0045: no rows):
- writes: `INSERT INTO`, `UPDATE`, `DELETE FROM`, `MERGE INTO`, `TRUNCATE`, `REPLACE INTO`;
- reads: `FROM`, `JOIN`, `USING` (a `DELETE FROM` target is a write, not a read);
- calls: `CALL`, `EXEC`, `EXECUTE`, `PERFORM`, or `name(` of another routine.
Only names the schema knows are kept: an alias, a CTE or a temporary table is not a
table. Text in single quotes (dynamic SQL) is not read.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_KINDS = {"VIEW": "view", "MATERIALIZED VIEW": "materialized_view", "PROCEDURE": "procedure",
          "PROC": "procedure", "FUNCTION": "function", "TRIGGER": "trigger"}  # fmt: skip
_HEAD = re.compile(
    r"\b(?P<verb>CREATE(?:\s+OR\s+(?:REPLACE|ALTER))?|ALTER)\s+"
    r"(?:DEFINER\s*=\s*\S+\s+|ALGORITHM\s*=\s*\w+\s+|SQL\s+SECURITY\s+\w+\s+|"
    r"(?:TEMP|TEMPORARY|RECURSIVE|CONSTRAINT)\s+)*"
    r"(?P<kind>MATERIALIZED\s+VIEW|VIEW|PROCEDURE|PROC|FUNCTION|TRIGGER)\b",
    re.IGNORECASE,
)
_NAME = r"(?:\"[^\"]+\"|\[[^\]]+\]|`[^`]+`|[\w$#@]+)(?:\s*\.\s*(?:\"[^\"]+\"|\[[^\]]+\]|`[^`]+`|[\w$#@]+))*"
_GO = re.compile(r"^[ \t]*GO[ \t]*(?:\d+[ \t]*)?$", re.IGNORECASE | re.MULTILINE)
_DELIMITER = re.compile(r"^[ \t]*DELIMITER[ \t]+(\S+)[ \t]*$", re.IGNORECASE | re.MULTILINE)
_DOLLAR = re.compile(r"\$(?:[A-Za-z_]\w*)?\$")
_WRITES = re.compile(r"\b(?:INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO|UPDATE(?:\s+ONLY)?|DELETE(?:\s+FROM)?"
                     r"|MERGE(?:\s+INTO)?|TRUNCATE(?:\s+TABLE)?)\s+(" + _NAME + ")", re.IGNORECASE)  # fmt: skip
_READS = re.compile(r"\b(?:FROM|JOIN|USING)\s+(?:ONLY\s+)?(" + _NAME + ")", re.IGNORECASE)
_CALLS = re.compile(r"\b(?:CALL|EXEC|EXECUTE|PERFORM)\s+(?:PROCEDURE\s+|FUNCTION\s+)?(" + _NAME + ")",
                    re.IGNORECASE)  # fmt: skip
_TRIGGER_ON = re.compile(r"\bON\s+(" + _NAME + ")", re.IGNORECASE)
_DROP = re.compile(r"^\s*DROP\s+(MATERIALIZED\s+VIEW|VIEW|PROCEDURE|PROC|FUNCTION|TRIGGER)\s+"
                   r"(?:IF\s+EXISTS\s+)?(" + _NAME + ")", re.IGNORECASE)  # fmt: skip


@dataclass
class Routine:
    """One view or routine: its name, kind and the text that defines it."""

    name: str
    kind: str  # view | materialized_view | procedure | function | trigger
    text: str
    at: str = ""
    on: str | None = None  # a trigger's table

    @property
    def node_type(self) -> str:
        return "view" if self.kind in ("view", "materialized_view") else "procedure"

    @property
    def node_id(self) -> str:
        return f"{self.node_type}:db.{self.name}"

    @property
    def body_sha256(self) -> str:
        """The definition with case and spacing folded: reformatting is not a change."""
        return hashlib.sha256(re.sub(r"\s+", " ", self.text.strip()).lower().encode()).hexdigest()

    def references(self, tables: set[str], views: set[str], procedures: set[str]) -> dict[str, list[str]]:
        """The known tables and views it reads, the tables it writes, the procedures
        and functions it calls."""
        body = _readable(self.text)
        writes, write_spans = set(), set()
        for m in _WRITES.finditer(body):
            write_spans.add(m.start(1))
            writes.add(ident(m.group(1)))
        reads = {ident(m.group(1)) for m in _READS.finditer(body) if m.start(1) not in write_spans}
        calls = {ident(m.group(1)) for m in _CALLS.finditer(body)}
        calls |= {p for p in procedures if re.search(r"(?<![\w.$])" + re.escape(p) + r"\s*\(", body, re.IGNORECASE)}
        if self.on:
            reads.add(self.on)
        out = {"reads": sorted((reads & (tables | views)) - {self.name}), "writes": sorted(writes & tables),
               "calls": sorted((calls & procedures) - {self.name})}  # fmt: skip
        return {k: v for k, v in out.items() if v}


def ident(token: str) -> str:
    """The same folding as the table parser's (`sql._ident`): quotes off, unquoted
    names lower-cased, a default schema prefix dropped."""
    parts = [p.strip() for p in re.findall(r"\"[^\"]+\"|\[[^\]]+\]|`[^`]+`|[^.\s]+", token)]
    names = [p[1:-1] if p[0] in '"`[' else p.lower() for p in parts]
    if len(names) > 1 and names[0] in ("public", "dbo", "main"):
        names = names[1:]
    return ".".join(names)


def _readable(text: str) -> str:
    """The text with single-quoted strings blanked and dollar quotes opened: the body
    of a PostgreSQL function is code; a string is data."""
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch == "'":
            end = i + 1
            while end < len(text):
                if text[end] == "'" and text[end + 1 : end + 2] == "'":
                    end += 2
                    continue
                if text[end] == "'":
                    break
                end += 1
            out.append(" " * (end + 1 - i))
            i = end + 1
            continue
        m = _DOLLAR.match(text, i)
        if m:
            out.append(" " * len(m.group()))
            i = m.end()
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _blank(text: str, start: int, end: int) -> str:
    """Spaces over [start, end), newlines kept, so line numbers hold."""
    return text[:start] + "".join(c if c == "\n" else " " for c in text[start:end]) + text[end:]


def _skip_quote(text: str, i: int) -> int:
    """The index after the quote that opens at `i` (', ", `, [ or a dollar quote)."""
    m = _DOLLAR.match(text, i)
    if m:
        close = text.find(m.group(), m.end())
        return len(text) if close < 0 else close + len(m.group())
    closer = {"'": "'", '"': '"', "`": "`", "[": "]"}[text[i]]
    j = i + 1
    while j < len(text):
        if text[j] == closer:
            if closer == "'" and text[j + 1 : j + 2] == "'":
                j += 2
                continue
            return j + 1
        j += 1
    return len(text)


def _end_by_blocks(text: str, start: int, routine: bool) -> int:
    """The end of a statement whose body nests BEGIN / CASE … END: the first `;`
    where nothing is open. In a routine, a bare `IS` / `AS` opens a declare section
    (Oracle), whose `;` do not end it until its BEGIN … END has closed."""
    depth = parens = 0
    declare = begun = False
    i, n = start, len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"`[" or _DOLLAR.match(text, i):
            i = _skip_quote(text, i)
            continue
        if ch in "()":
            parens += 1 if ch == "(" else -1
        elif ch == ";" and depth <= 0 and (not declare or begun):
            return i + 1
        elif ch.isalpha() and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_$#@")):
            word = re.match(r"[A-Za-z_]\w*", text[i:]).group()
            up, nxt = word.upper(), text[i + len(word) : i + len(word) + 20].upper().split()
            head = nxt[0].rstrip(";") if nxt else ""
            if up == "BEGIN" and head not in ("TRANSACTION", "TRAN", "WORK") or up == "CASE":
                depth += 1
                begun = begun or up == "BEGIN"
            elif up == "END":  # END IF / LOOP / … close what was never counted; END CASE closes a CASE
                depth -= head not in ("IF", "LOOP", "WHILE", "REPEAT", "FOR")
                if head in ("IF", "LOOP", "WHILE", "REPEAT", "FOR", "CASE"):
                    i = text.upper().index(head, i + 3) + len(head)
                    continue
            elif routine and up in ("IS", "AS") and parens == 0 and depth == 0 and not begun:
                rest = text[i + len(word) :].lstrip()
                declare = declare or not (rest[:1] in ("'", "$") or rest.upper().startswith("BEGIN"))
            i += len(word)
            continue
        i += 1
    return n


def _statement_start(text: str, pos: int, delim: str) -> bool:
    """`pos` begins a statement: only space since the previous end mark or the start."""
    before = text[:pos].rstrip()
    return not before or before.endswith((";", delim))


def _regions(text: str) -> list[tuple[int, int, str]]:
    """(start, end, end mark) of each stretch a `DELIMITER` line governs."""
    marks = [(0, ";")] + [(m.end(), m.group(1)) for m in _DELIMITER.finditer(text)]
    return [(at, marks[k + 1][0] if k + 1 < len(marks) else len(text), d) for k, (at, d) in enumerate(marks)]


def _trim(body: str, delim: str) -> str:
    body = re.sub(r"\n[ \t]*/[ \t]*$", "", body.rstrip()).rstrip()
    for mark in {delim, ";"}:
        if body.endswith(mark):
            body = body[: -len(mark)].rstrip()
    return body


def split_routines(clean: str, label: str) -> tuple[str, list[Routine]]:
    """Cut the routines out of comment-free SQL. Returns the rest (routines blanked,
    `GO` lines and `DELIMITER` end marks turned into `;`, `DELIMITER` lines blanked)
    and the routines in order. A `DROP VIEW` … stays in the rest for the table parser."""
    go = [m.start() for m in _GO.finditer(clean)]
    text = _GO.sub(lambda m: ";" + " " * (len(m.group()) - 1), clean)
    regions = _regions(text)
    text = _DELIMITER.sub(lambda m: " " * len(m.group()), text)
    found: list[Routine] = []
    pos = 0
    while m := _HEAD.search(text, pos):
        delim = next((d for at, end, d in regions if at <= m.start() < end), ";")
        if not _statement_start(text, m.start(), delim) or (m["verb"].upper() == "ALTER" and not go):
            pos = m.end()
            continue
        if delim != ";":
            close = text.find(delim, m.end())
            end = len(text) if close < 0 else close + len(delim)
        elif go:  # a routine is its whole batch, up to the `;` a GO line left
            end = next((g + 1 for g in go if g > m.end()), len(text))
        else:
            end = _end_by_blocks(text, m.end(), "VIEW" not in m["kind"].upper())
            slash = re.match(r"[ \t]*\n[ \t]*/[ \t]*(?=\n|$)", text[end:])
            end += slash.end() if slash else 0
        routine = _routine(_trim(text[m.start() : end], delim), m, f"{label}:{clean.count(chr(10), 0, m.start()) + 1}")
        if routine is not None:
            found.append(routine)
        text = _blank(text, m.start(), end)
        pos = end
    for at, end, delim in regions:  # the rest of a DELIMITER stretch ends statements with its mark
        if delim != ";":
            text = text[:at] + text[at:end].replace(delim, ";" + " " * (len(delim) - 1)) + text[end:]
    return text, found


def _routine(body: str, head: re.Match, at: str) -> Routine | None:
    kind = _KINDS[re.sub(r"\s+", " ", head["kind"].upper())]
    rest = body[head.end() - head.start() :]
    rest = re.sub(r"^\s*IF\s+NOT\s+EXISTS\s+", "", rest, flags=re.IGNORECASE)
    name = re.match(r"\s*(" + _NAME + ")", rest)
    if not name:
        return None
    on = None
    if kind == "trigger":
        t = _TRIGGER_ON.search(rest)
        on = ident(t.group(1)) if t else None
    return Routine(ident(name.group(1)), kind, body, at, on)


def dropped(statement: str) -> str | None:
    """The routine a `DROP VIEW` / `DROP PROCEDURE` … statement names, or None."""
    m = _DROP.match(statement)
    return ident(m.group(2)) if m else None


__all__ = ["Routine", "dropped", "ident", "split_routines"]
