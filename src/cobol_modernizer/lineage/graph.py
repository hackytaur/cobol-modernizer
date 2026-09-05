"""Build the lineage graph from ProgramAST + RecordLayout + JCL.

Four passes, in this order -- each depends on the one before:

  1. programs, datasets, fields   nodes only, no edges
  2. READS / WRITES               program -> dataset
  3. jobs, physical DSNs, RUNS    job -> program, from JCL
  4. MOVES_TO                     field -> field, the week's real content

Every insert goes through ON CONFLICT DO NOTHING, which is what makes the
build idempotent. That only works because `edges` declares its UNIQUE
constraint as NULLS NOT DISTINCT: `paragraph` and `source_line` are nullable
and program-level edges leave them NULL, so under the SQL default two
identical NULL-paragraph edges would count as distinct and the conflict would
never fire. Do not let that clause get tidied out of schema.sql.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..parser.extract import parse_program
from ..parser.layout import CopybookError, resolve_copybook, resolve_record
from .jcl import parse_all


@dataclass
class NodeRef:
    kind: str  # program | dataset | field | job
    id: int


# MOVE sources that are values rather than fields. `MOVE -1025.00 TO
# ARR-ACCT-CURR-BAL` is a real statement in CBACT01C; treating the literal as
# a field would invent a node named "-1025.00".
_FIGURATIVE = frozenset(
    {
        "SPACE", "SPACES", "ZERO", "ZEROS", "ZEROES", "QUOTE", "QUOTES",
        "HIGH-VALUE", "HIGH-VALUES", "LOW-VALUE", "LOW-VALUES", "NULL", "NULLS", "ALL",
    }
)  # fmt: skip

_FD_LINE = re.compile(r"^FD\s+([\w-]+)", re.I)
_01_LINE = re.compile(r"^01\s+([\w-]+)", re.I)
_END_FILE_SECTION = re.compile(r"^(WORKING-STORAGE|LOCAL-STORAGE|LINKAGE|PROCEDURE)\b", re.I)
_WS_START = re.compile(r"^(WORKING-STORAGE|LOCAL-STORAGE)\s+SECTION", re.I)
_WS_END = re.compile(r"^(LINKAGE\s+SECTION|PROCEDURE\s+DIVISION)\b", re.I)


def _is_field_ref(token: str) -> str | None:
    """The field name a MOVE operand refers to, or None if it is a literal.

    Reference modification and subscripts (`WS-DATE(1:4)`, `ARR-BAL(3)`) are
    reduced to the base name rather than dropped: the byte range differs but
    the field the value came from does not, and a partial-field edge is more
    useful than a missing one. That is the "lower confidence" case from the
    notes -- recorded, but indistinguishable from a whole-field move until
    `edges` grows a confidence column.
    """
    raw = token.strip()
    name = raw.split("(", 1)[0].strip()
    if not name or name.upper() in _FIGURATIVE:
        return None
    if name[0] in "'\"" or name[0].isdigit():
        return None
    if name[0] in "+-" and name[1:2] and (name[1].isdigit() or name[1] == "."):
        return None
    return name.upper()


def _is_partial(token: str) -> bool:
    """True when the operand is reference-modified or subscripted."""
    return "(" in token


def _fd_records(source: str) -> dict[str, str]:
    """FD name -> the raw fixed-format text of its 01 record.

    Record layouts for a program's own files are declared inline in the FILE
    SECTION, not in a copybook -- CBACT01C's OUT-ACCT-* fields exist nowhere
    else -- so the field nodes the MOVES_TO pass needs have to come from here.
    Lines are kept verbatim so column positions, and the line break in the
    middle of CBACT01C's COMP-3 item, survive into the resolver.
    """
    records: dict[str, str] = {}
    fd_name: str | None = None
    buffer: list[str] = []
    in_file_section = False

    for raw in source.splitlines():
        code = raw[6:72].ljust(66)
        if code[0] in "*/":
            continue
        text = code[1:].strip()
        if not in_file_section:
            in_file_section = text.upper().startswith("FILE SECTION")
            continue
        if _END_FILE_SECTION.match(text):
            break
        if match := _FD_LINE.match(text):
            if fd_name and buffer:
                records[fd_name] = "\n".join(buffer)
            fd_name, buffer = match.group(1).upper(), []
            continue
        # Skip the FD's own continuation clauses (RECORDING MODE, BLOCK
        # CONTAINS ...) -- collecting starts at the 01 and runs to the next FD.
        if fd_name and (buffer or _01_LINE.match(text)):
            buffer.append(raw)

    if fd_name and buffer:
        records[fd_name] = "\n".join(buffer)
    return records


def _ws_records(source: str) -> list[str]:
    """Raw text of each 01 record in WORKING-STORAGE / LOCAL-STORAGE.

    These are program-local: six programs each declare their own IO-STATUS.
    Their field nodes carry the program name so they stay distinct -- one
    shared IO-STATUS node would let a MOVE in CBACT01C and a MOVE in CBACT04C
    meet, and field_lineage would report a data path between two programs
    that never exchange a byte.
    """
    blocks: list[list[str]] = []
    in_ws = False
    for raw in source.splitlines():
        code = raw[6:72].ljust(66)
        if code[0] in "*/":
            continue
        text = code[1:].strip()
        if not in_ws:
            in_ws = bool(_WS_START.match(text))
            continue
        if _WS_END.match(text):
            break
        if _01_LINE.match(text):
            blocks.append([raw])
        elif blocks:
            blocks[-1].append(raw)
    return ["\n".join(b) for b in blocks]


# --- node upserts ----------------------------------------------------------
# Each returns the node id. INSERT ... ON CONFLICT DO NOTHING cannot RETURNING
# an id on the conflict path, so every one is an insert followed by a select.


def _scalar(conn, sql: str, params: tuple):
    row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


def _program_node(conn, entry: dict, ast) -> int:
    conn.execute(
        """INSERT INTO programs (name, source_file, description, parse_clean, paragraph_cnt)
           VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (
            ast.program_id,
            entry["source"],
            entry.get("description"),
            ast.parse_clean,
            len(ast.paragraphs),
        ),
    )
    return _scalar(conn, "SELECT id FROM programs WHERE name = %s", (ast.program_id,))


def _dataset_node(conn, dd_name: str, *, organization=None, lrecl=None) -> int:
    """One node per DD name.

    Looked up by dd_name alone, never by (dd_name, dsn). Pass 1 creates the
    row with a NULL dsn and pass 3 fills the real one in, so a second build
    that matched on the pair would miss and insert a duplicate node.
    """
    existing = _scalar(
        conn, "SELECT id FROM datasets WHERE dd_name = %s ORDER BY id LIMIT 1", (dd_name,)
    )
    if existing is not None:
        return existing
    conn.execute(
        """INSERT INTO datasets (dd_name, organization, lrecl)
           VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
        (dd_name, organization, lrecl),
    )
    return _scalar(
        conn, "SELECT id FROM datasets WHERE dd_name = %s ORDER BY id LIMIT 1", (dd_name,)
    )


def _field_node(
    conn, dataset_id: int | None, copybook: str, field, program: str | None = None
) -> int:
    info = field.info()
    conn.execute(
        """INSERT INTO fields (dataset_id, program, copybook, name, level, byte_offset,
                               byte_length, picture, usage, python_type)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (
            dataset_id,
            program,
            copybook,
            field.name,
            field.level,
            field.offset,
            field.length,
            field.picture,
            field.usage,
            info.python_type if info else None,
        ),
    )
    return _scalar(
        conn,
        """SELECT id FROM fields
           WHERE dataset_id IS NOT DISTINCT FROM %s
             AND program IS NOT DISTINCT FROM %s
             AND name = %s ORDER BY id LIMIT 1""",
        (dataset_id, program, field.name),
    )


def _job_node(conn, job) -> int:
    conn.execute(
        "INSERT INTO jobs (name, source_file) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (job.name, job.source_file),
    )
    return _scalar(conn, "SELECT id FROM jobs WHERE name = %s", (job.name,))


def _edge(
    conn,
    src: NodeRef,
    dst: NodeRef,
    edge_type: str,
    *,
    paragraph=None,
    source_line=None,
    confidence: str = "high",
):
    conn.execute(
        """INSERT INTO edges (source_kind, source_id, target_kind, target_id,
                              edge_type, paragraph, source_line, confidence)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        (src.kind, src.id, dst.kind, dst.id, edge_type, paragraph, source_line, confidence),
    )


def build_graph(conn, *, carddemo_root, registry) -> dict[str, int]:
    """Populate the lineage graph. Returns totals per node and edge type.

    Idempotent: the counts are totals rather than insert tallies, and every
    write is ON CONFLICT DO NOTHING, so a second run returns the same dict.
    """
    root = Path(carddemo_root)
    cpy_dir = root / "app" / "cpy"

    programs: dict[str, int] = {}
    datasets: dict[str, int] = {}
    fields: dict[str, int] = {}  # field name -> id, for resolving MOVE operands
    asts: dict[str, tuple[dict, object]] = {}

    # ---- pass 1: nodes only -------------------------------------------------
    for entry in registry["programs"]:
        ast = parse_program(root / entry["source"])
        asts[entry["name"]] = (entry, ast)
        programs[entry["name"]] = _program_node(conn, entry, ast)

    for dd_name, spec in registry.get("datasets", {}).items():
        datasets[dd_name] = _dataset_node(
            conn,
            dd_name,
            organization=spec.get("organization"),
            lrecl=spec.get("reclen"),
        )

    for _entry, ast in asts.values():
        for file_entry in ast.files:
            if file_entry.assign_to not in datasets:
                datasets[file_entry.assign_to] = _dataset_node(
                    conn, file_entry.assign_to, organization=file_entry.organization
                )

    # record name -> DD name, pooled across every program before any field
    # node is made. CBACT02C binds CARD-RECORD to CARDFILE via READ ... INTO;
    # CBTRN01C copies CVACT02Y but never reads into it. Resolving per program
    # would give CBTRN01C a second, dataset-less copy of every CVACT02Y field,
    # splitting one logical field across two nodes.
    record_to_dd: dict[str, str] = {}
    fd_records: dict[str, dict[str, str]] = {}
    sources: dict[str, str] = {}
    for entry, ast in asts.values():
        sources[entry["name"]] = (root / entry["source"]).read_text()
        fd_records[entry["name"]] = _fd_records(sources[entry["name"]])
        by_logical = {f.logical_name.upper(): f.assign_to for f in ast.files}
        for binding in ast.record_bindings:
            dd_name = by_logical.get(binding.file.upper())
            if dd_name is None:
                # WRITE names the FD's own 01 record, not the SELECT name.
                for fd_name, block in fd_records[entry["name"]].items():
                    if re.search(rf"^\s*01\s+{re.escape(binding.file)}\b", block, re.I | re.M):
                        dd_name = by_logical.get(fd_name)
                        break
            if dd_name:
                record_to_dd.setdefault(binding.record.upper(), dd_name)

    # Three sources of field nodes, in increasing distance from the dataset:
    #
    #   1. FD records            attached by DD name -- but the FD is a blob
    #                            (ACCTFILE's is FD-ACCT-ID + 289 filler bytes)
    #   2. copybook records      attached via READ ... INTO / WRITE ... FROM,
    #                            which is what makes ACCT-CURR-BAL joinable to
    #                            a physical DSN at all
    #   3. WORKING-STORAGE 01s   never a dataset; scoped to their program
    seen_copybooks: set[str] = set()
    for entry, ast in asts.values():
        for fd_name, block in fd_records[entry["name"]].items():
            dd_name = {f.logical_name.upper(): f.assign_to for f in ast.files}.get(fd_name)
            try:
                layout = resolve_record(block, f"{ast.program_id}:{fd_name}")
            except CopybookError:
                continue
            for field in layout.root.flatten():
                node = _field_node(conn, datasets.get(dd_name), layout.copybook, field)
                fields.setdefault(field.name.upper(), node)

        for copybook in ast.copybooks:
            if copybook.name in seen_copybooks:
                continue
            try:
                layout = resolve_copybook(copybook.name, cpy_dir)
            except CopybookError:
                continue  # PROCEDURE DIVISION copybooks carry no data items
            seen_copybooks.add(copybook.name)
            dd_name = record_to_dd.get(layout.record_name.upper())
            dataset_id = datasets.get(dd_name) if dd_name else None
            for field in layout.root.flatten():
                node = _field_node(conn, dataset_id, layout.copybook, field)
                fields.setdefault(field.name.upper(), node)

        for block in _ws_records(sources[entry["name"]]):
            try:
                layout = resolve_record(block, f"{ast.program_id}:WS")
            except CopybookError:
                continue
            for field in layout.root.flatten():
                node = _field_node(conn, None, layout.copybook, field, program=ast.program_id)
                # Program-local, so keyed by program: a bare name would let
                # six programs' IO-STATUS collapse into one node.
                fields.setdefault(f"{ast.program_id}:{field.name.upper()}", node)

    # ---- pass 2: READS / WRITES --------------------------------------------
    # Direction comes from the COBOL side (the registry mirrors how each file
    # is opened). JCL DISP is cross-checked in pass 3; where they disagree the
    # COBOL wins, because DISP describes allocation rather than intent.
    # `paragraph` stays NULL: a SELECT lives in the ENVIRONMENT DIVISION, not
    # in a paragraph. That is the exact case NULLS NOT DISTINCT exists for.
    for entry, ast in asts.values():
        program = NodeRef("program", programs[entry["name"]])
        outputs = set(entry.get("outputs") or [])
        for file_entry in ast.files:
            dataset = NodeRef("dataset", datasets[file_entry.assign_to])
            edge_type = "WRITES" if file_entry.assign_to in outputs else "READS"
            _edge(
                conn,
                program,
                dataset,
                edge_type,
                source_line=file_entry.source.start_line,
            )

    # ---- pass 3: jobs, physical DSNs, RUNS ---------------------------------
    jcl_dir = root / "app" / "jcl"
    for job in parse_all(jcl_dir) if jcl_dir.is_dir() else []:
        job_node = NodeRef("job", _job_node(conn, job))
        for step in job.steps:
            if step.program not in programs:
                continue
            _edge(
                conn,
                job_node,
                NodeRef("program", programs[step.program]),
                "RUNS",
                paragraph=step.step_name or None,
            )

            # Real DDs first, so an alternate-index DD can find its base.
            for dd in (d for d in step.dds if not d.is_alternate_index):
                dataset_id = datasets.setdefault(dd.name, _dataset_node(conn, dd.name))
                conn.execute(
                    """UPDATE datasets SET dsn = COALESCE(dsn, %s),
                                           lrecl = COALESCE(lrecl, %s),
                                           recfm = COALESCE(recfm, %s)
                       WHERE id = %s""",
                    (dd.dsn, dd.lrecl, dd.recfm, dataset_id),
                )

            # A VSAM alternate index path is a second view of a file that
            # already has a node, not a second file. CBACT04C's XREFFIL1 ->
            # ...CARDXREF.VSAM.AIX.PATH resolves onto XREFFILE ->
            # ...CARDXREF.VSAM.KSDS by their shared stem. Splitting them makes
            # every cross-reference query return half the answer.
            for dd in (d for d in step.dds if d.is_alternate_index):
                stem = (dd.dsn or "").upper().split(".AIX", 1)[0]
                base = (
                    _scalar(
                        conn,
                        "SELECT id FROM datasets WHERE dsn LIKE %s ORDER BY id LIMIT 1",
                        (f"{stem}%",),
                    )
                    if stem
                    else None
                )
                if base is not None:
                    # Alias the DD name onto the base node; create no row.
                    datasets.setdefault(dd.name, base)
                    continue
                # No resolvable base: keep it as its own node flagged as an
                # index, rather than dropping the DD silently.
                dataset_id = datasets.setdefault(dd.name, _dataset_node(conn, dd.name))
                conn.execute(
                    """UPDATE datasets SET dsn = COALESCE(dsn, %s), is_alt_index = TRUE
                       WHERE id = %s""",
                    (dd.dsn, dataset_id),
                )

    # ---- pass 4: MOVES_TO ---------------------------------------------------
    # An operand resolves against the program's own WORKING-STORAGE first, then
    # against the shared record-field namespace. Confidence records which:
    # record-to-record is `high`, anything routed through working storage is
    # `medium`, and a reference-modified or subscripted operand is `low`
    # because the field is right but the byte range is not.
    for _entry, ast in asts.values():
        regions = [*ast.paragraphs] + ([ast.main_body] if ast.main_body else [])

        def resolve(name: str, program=ast.program_id) -> tuple[int | None, bool]:
            """(node id, is_working_storage)."""
            local = fields.get(f"{program}:{name}")
            if local is not None:
                return local, True
            return fields.get(name), False

        for region in regions:
            for move in region.moves:
                src_name = _is_field_ref(move.source)
                dst_name = _is_field_ref(move.target)
                if not src_name or not dst_name:
                    continue
                src_id, src_ws = resolve(src_name)
                dst_id, dst_ws = resolve(dst_name)
                if src_id is None or dst_id is None:
                    continue
                if _is_partial(move.source) or _is_partial(move.target):
                    confidence = "low"
                elif src_ws or dst_ws:
                    confidence = "medium"
                else:
                    confidence = "high"
                _edge(
                    conn,
                    NodeRef("field", src_id),
                    NodeRef("field", dst_id),
                    "MOVES_TO",
                    paragraph=region.name,
                    source_line=move.line,
                    confidence=confidence,
                )

    counts = {
        "programs": _scalar(conn, "SELECT count(*) FROM programs", ()),
        "datasets": _scalar(conn, "SELECT count(*) FROM datasets", ()),
        "fields": _scalar(conn, "SELECT count(*) FROM fields", ()),
        "jobs": _scalar(conn, "SELECT count(*) FROM jobs", ()),
        "edges": _scalar(conn, "SELECT count(*) FROM edges", ()),
    }
    for edge_type, total in conn.execute(
        "SELECT edge_type, count(*) FROM edges GROUP BY edge_type"
    ).fetchall():
        counts[f"edges:{edge_type}"] = total
    return counts


_LINEAGE_SQL = """
WITH RECURSIVE trace AS (
    SELECT e.source_id, sf.name AS source_field, tf.name AS target_field,
           e.paragraph, e.source_line, 1 AS depth,
           ARRAY[e.target_id, e.source_id] AS visited
    FROM edges e
    JOIN fields tf ON tf.id = e.target_id
    JOIN fields sf ON sf.id = e.source_id
    WHERE e.edge_type = 'MOVES_TO'
      AND e.source_kind = 'field' AND e.target_kind = 'field'
      AND tf.name = %(name)s

    UNION ALL

    SELECT e.source_id, sf.name, tf.name,
           e.paragraph, e.source_line, t.depth + 1, t.visited || e.source_id
    FROM trace t
    JOIN edges e ON e.target_id = t.source_id
                AND e.edge_type = 'MOVES_TO'
                AND e.source_kind = 'field' AND e.target_kind = 'field'
    JOIN fields tf ON tf.id = e.target_id
    JOIN fields sf ON sf.id = e.source_id
    WHERE t.depth < %(depth)s
      AND NOT (e.source_id = ANY(t.visited))
)
SELECT DISTINCT source_field, target_field, paragraph, source_line, depth
FROM trace
ORDER BY depth, source_field, target_field
"""


def field_lineage(conn, field_name: str, *, depth: int = 5) -> list[dict]:
    """Trace a field backwards through MOVES_TO edges.

    `visited` carries the node ids already on the path and the recursive term
    excludes them. Without that guard this does not terminate: COBOL happily
    moves A to B in one paragraph and B to A in another, and CardDemo does.
    """
    rows = conn.execute(_LINEAGE_SQL, {"name": field_name.upper(), "depth": depth}).fetchall()
    return [
        {
            "source_field": source_field,
            "target_field": target_field,
            "paragraph": paragraph,
            "source_line": source_line,
            "depth": step_depth,
        }
        for source_field, target_field, paragraph, source_line, step_depth in rows
    ]


# The query that has to work by Friday. If you can answer this, the graph is
# real; if you cannot, it is a pile of rows.
DEMO_QUESTION = """
    Which programs write to ACCT-CURR-BAL, which paragraph does it,
    and which physical dataset does the value land in?
"""
