"""Build a ProgramAST from COBOL source.

WEEK 2 STATUS: this is a working vertical slice, not the finished extractor.

Implemented:
  - PROGRAM-ID
  - COPY directives
  - paragraph names and their source spans
  - PERFORM targets and CALL targets per paragraph
  - FileControlEntry extraction, including ALTERNATE RECORD KEY
  - MOVE source/target pairs  <- Week 4's lineage graph needs these
  - parse-cleanliness reporting

Deliberately left for you (see tools/parse_program.py --report):
  - READ / WRITE / REWRITE statements per paragraph
  - comment capture per paragraph  <- Week 6's rule extractor needs these
  - section grouping

Do these by inspecting the tree, not by regex over the source. Run
`python tools/parse_program.py CBACT01C --dump-types` to see what node types
the grammar actually produces before you write an extractor for one.

Grammar node names that are not what you would guess, measured across the
registered corpus rather than assumed:

  - the alternate key node is `alternative_record_key` -- singular, and with
    no `_clause` suffix, unlike every sibling around it.
  - `file_status_clause` puts a bare `FILE` token before the field name, so
    the first child is not the one you want.
  - subscripts and reference modifications are *sibling* `subref` / `refmod`
    nodes, not children of the name they qualify -- and they contain
    qualified_words of their own. Operand extraction therefore walks direct
    children only; see _move_pairs.
"""

from __future__ import annotations

from pathlib import Path

from tree_sitter import Node

from .grammar import error_nodes, find_all, get_parser, text_of, walk
from .model import (
    CopyDirective,
    FileControlEntry,
    MoveStatement,
    Paragraph,
    ProgramAST,
    RecordBinding,
    SourceRef,
)
from .reader import ReadResult, read_fixed_format

# Grammar token -> model literal. The grammar emits the COBOL keyword as the
# node type, so these are the only spellings that reach us.
_ORGANIZATION = {
    "INDEXED": "indexed",
    "SEQUENTIAL": "sequential",
    "RELATIVE": "relative",
}
_ACCESS_MODE = {
    "SEQUENTIAL": "sequential",
    "RANDOM": "random",
    "DYNAMIC": "dynamic",
}


def _flat(node: Node) -> str:
    """Node text with continuation-line whitespace collapsed."""
    return " ".join(text_of(node).split())


def _child(node: Node, node_type: str) -> Node | None:
    """First *direct* child of a type. Deliberately not a subtree search."""
    return next((c for c in node.children if c.type == node_type), None)


def _child_text(node: Node, clause_type: str, value_type: str = "qualified_word") -> str | None:
    clause = _child(node, clause_type)
    if clause is None:
        return None
    value = _child(clause, value_type)
    return _flat(value) if value is not None else None


def _ref(node: Node, result: ReadResult, filename: str) -> SourceRef:
    return SourceRef(
        file=filename,
        start_line=result.original_lineno(node.start_point[0]),
        end_line=result.original_lineno(node.end_point[0]),
    )


def _program_id(root: Node) -> str:
    for node in walk(root):
        if node.type == "program_name":
            return text_of(node).strip().rstrip(".")
    return "UNKNOWN"


def _copybooks(root: Node, result: ReadResult, filename: str) -> list[CopyDirective]:
    out = []
    for node in find_all(root, "copy_statement"):
        words = text_of(node).replace(".", " ").split()
        if len(words) >= 2:
            out.append(CopyDirective(name=words[1], source=_ref(node, result, filename)))
    return out


def _keyword(node: Node, clause_type: str, table: dict[str, str]) -> str | None:
    """Map a clause whose meaning is carried by its child token type.

    `ORGANIZATION IS INDEXED` parses as organization_clause(INDEXED), so the
    child's *type* is the value -- there is no name node to read.
    """
    clause = _child(node, clause_type)
    if clause is None:
        return None
    return next((table[c.type] for c in clause.children if c.type in table), None)


def _file_control(root: Node, result: ReadResult, filename: str) -> list[FileControlEntry]:
    """One FileControlEntry per SELECT.

    Shape, verified across all six registered programs:

        select_statement( WORD assign_clause organization_clause
                          access_mode_clause [record_key_clause]
                          [alternative_record_key] file_status_clause . )

    ORGANIZATION defaults to sequential when the clause is absent, per COBOL.
    """
    out: list[FileControlEntry] = []
    for node in find_all(root, "select_statement"):
        logical = _child(node, "WORD")
        assign_to = _child_text(node, "assign_clause")
        if logical is None or assign_to is None:
            continue  # not a shape we understand; better to omit than to guess

        alternates = [
            _flat(word)
            for alt in node.children
            if alt.type == "alternative_record_key"
            for word in alt.children
            if word.type == "qualified_word"
        ]

        out.append(
            FileControlEntry(
                logical_name=_flat(logical),
                assign_to=assign_to,
                organization=_keyword(node, "organization_clause", _ORGANIZATION) or "sequential",
                access_mode=_keyword(node, "access_mode_clause", _ACCESS_MODE),
                record_key=_child_text(node, "record_key_clause"),
                alternate_keys=alternates,
                file_status_field=_child_text(node, "file_status_clause"),
                source=_ref(node, result, filename),
            )
        )
    return out


def _move_pairs(node: Node) -> list[tuple[str, str]]:
    """MOVE <source> TO <target> [<target> ...] -> one pair per target.

    Only direct named children are considered. Subscripts and reference
    modifications are siblings that carry qualified_words of their own, so a
    subtree search would invent targets that do not exist: `MOVE VBRC-REC1 TO
    VBR-REC(1:WS-RECD-LEN)` would record WS-RECD-LEN as a destination.

    Literal sources are kept verbatim ('0', "'Y'", 'SPACES', 'FUNCTION
    CURRENT-DATE') rather than dropped. Week 4 can filter to field-to-field
    edges, but it cannot recover a constant initialiser that was discarded here.
    """
    operands = node.named_children
    if len(operands) < 2:
        return []
    source = _flat(operands[0])
    return [(source, _flat(t)) for t in operands[1:] if t.type == "qualified_word"]


def _scan_region(root: Node, start_byte: int, end_byte: int, result: ReadResult) -> dict:
    """Collect the statements of one byte range of the PROCEDURE DIVISION."""
    performs: list[str] = []
    calls: list[str] = []
    moves: list[MoveStatement] = []
    for node in walk(root):
        if not (start_byte <= node.start_byte < end_byte):
            continue
        if node.type == "perform_procedure":
            performs.append(text_of(node).strip().split()[0])
        elif node.type == "call_statement":
            target = text_of(node).split()
            if len(target) >= 2:
                calls.append(target[1].strip("'\""))
        elif node.type == "move_statement":
            # The statement's own row, not the enclosing paragraph's.
            line = result.original_lineno(node.start_point[0])
            moves.extend(
                MoveStatement(source=src, target=dst, line=line) for src, dst in _move_pairs(node)
            )
    return {
        "performs": sorted(set(performs)),
        "calls": sorted(set(calls)),
        # Source order, duplicates kept: a field moved twice in one region is
        # two lineage events, not one.
        "moves": moves,
    }


def _headers(root: Node) -> list[Node]:
    headers = [n for n in walk(root) if n.type == "paragraph_header"]
    headers.sort(key=lambda n: n.start_byte)
    return headers


def _procedure_end(root: Node) -> int:
    procedure = next((n for n in walk(root) if n.type == "procedure_division"), None)
    return procedure.end_byte if procedure else root.end_byte


def _main_body(root: Node, result: ReadResult, filename: str) -> Paragraph | None:
    """The un-named statement region before the first paragraph header.

    CBACT04C builds FD-ACCT-ID, FD-XREF-ACCT-ID and the disclosure-group key
    here, and drives the whole run from a PERFORM UNTIL. Attributing those to
    no paragraph loses the root of the call graph and the lineage edges that
    explain how every keyed read gets its key.
    """
    procedure = next((n for n in walk(root) if n.type == "procedure_division"), None)
    if procedure is None:
        return None

    headers = _headers(root)
    end_byte = headers[0].start_byte if headers else procedure.end_byte
    found = _scan_region(root, procedure.start_byte, end_byte, result)
    if not any(found.values()):
        return None

    start_row = procedure.start_point[0]
    end_row = max(start_row, (headers[0].start_point[0] - 1) if headers else start_row)
    return Paragraph(
        name="(main)",
        **found,
        source=SourceRef(
            file=filename,
            start_line=result.original_lineno(start_row),
            end_line=result.original_lineno(end_row),
        ),
    )


def _record_bindings(root: Node, result: ReadResult) -> list[RecordBinding]:
    """READ <file> INTO <record> and WRITE <record> FROM <record>.

    The grammar gives no node for the INTO/FROM keyword, so the keyword is
    checked in the statement text before the second operand is trusted:
    `READ XREF-FILE KEY IS FD-XREF-CARD-NUM` has the same child shape as a
    READ ... INTO, and reading the key as a record layout would attach a
    dataset to the wrong copybook.
    """
    out: list[RecordBinding] = []
    for node in walk(root):
        if node.type not in ("read_statement", "write_statement"):
            continue
        words = text_of(node).upper().split()
        operands = node.named_children
        line = result.original_lineno(node.start_point[0])

        if node.type == "read_statement":
            if "INTO" not in words or len(operands) < 2:
                continue
            out.append(
                RecordBinding(
                    file=_flat(operands[0]),
                    record=_flat(operands[1]),
                    mode="read_into",
                    line=line,
                )
            )
        else:
            if "FROM" not in words or len(operands) < 2:
                continue
            # WRITE <fd-record> FROM <working-storage record>: the FD record
            # names the file, the FROM operand carries the real layout.
            out.append(
                RecordBinding(
                    file=_flat(operands[0]),
                    record=_flat(operands[1]),
                    mode="write_from",
                    line=line,
                )
            )
    return out


def _paragraphs(root: Node, result: ReadResult, filename: str) -> list[Paragraph]:
    """Paragraphs span from their own header to the next one."""
    headers = _headers(root)
    end_byte = _procedure_end(root)

    out: list[Paragraph] = []
    for i, header in enumerate(headers):
        name = text_of(header).strip().rstrip(".").split()[0]
        body_end = headers[i + 1].start_byte if i + 1 < len(headers) else end_byte
        out.append(
            Paragraph(
                name=name,
                **_scan_region(root, header.end_byte, body_end, result),
                source=_ref(header, result, filename),
            )
        )
    return out


def parse_program(path: str | Path) -> ProgramAST:
    path = Path(path)
    result = read_fixed_format(path.read_text(errors="replace"))
    tree = get_parser().parse(result.text.encode())
    root = tree.root_node
    errors = error_nodes(root)

    return ProgramAST(
        program_id=_program_id(root),
        source_file=str(path),
        parse_clean=not errors,
        error_count=len(errors),
        copybooks=_copybooks(root, result, path.name),
        files=_file_control(root, result, path.name),
        record_bindings=_record_bindings(root, result),
        paragraphs=_paragraphs(root, result, path.name),
        main_body=_main_body(root, result, path.name),
    )
