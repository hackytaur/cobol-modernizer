"""Copybook resolution and physical record layout.

WEEK 3 STATUS: contract and helpers only. The resolver is yours to write.

What you're building: given a copybook name, produce a `RecordLayout` -- a
nested field tree where every elementary item knows its byte offset, byte
length, and Python/Spark type. Week 5 embeds these alongside code chunks,
Week 7 injects them into translation prompts so the model can't invent column
names, and Week 8 uses them to generate synthetic fixed-width test data.

The four things that will bite you are documented in NOTES.md. Read it first.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from .grammar import error_nodes, find_all, get_parser, text_of
from .pic import PictureInfo, parse_picture
from .reader import read_fixed_format

# A copybook spliced into WORKING-STORAGE parses cleanly in 26/29 cases.
# The other three (CSSETATY, CSSTRPFY, CSUTLDPY) are PROCEDURE DIVISION
# copybooks -- paragraphs, not data. They need the procedure shell instead.
DATA_SHELL = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. SHELL.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
{body}
       PROCEDURE DIVISION.
       MAIN-PARA.
           STOP RUN.
"""

PROCEDURE_SHELL = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. SHELL.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       PROCEDURE DIVISION.
{body}
"""


class Field_(BaseModel):
    """One data item. Groups have children and no picture."""

    name: str
    level: int
    offset: int  # bytes from the start of the 01 record
    length: int  # bytes occupied, including all OCCURS repetitions
    picture: str | None = None
    usage: str = "DISPLAY"
    occurs: int | None = None
    redefines: str | None = None
    condition_values: dict[str, list[str]] = Field(default_factory=dict)  # 88 levels
    children: list[Field_] = Field(default_factory=list)

    @property
    def is_group(self) -> bool:
        return self.picture is None

    def info(self) -> PictureInfo | None:
        return parse_picture(self.picture, self.usage) if self.picture else None

    def flatten(self) -> list[Field_]:
        """Elementary items in physical order, plus any REDEFINES group.

        A group that REDEFINES is an overlay view of bytes that already have
        another name. It has no elementary item of its own to carry that
        fact, so callers comparing an overlay against its base would never
        see it if groups were dropped unconditionally.
        """
        if not self.is_group:
            return [self]
        out = [self] if self.redefines else []
        for child in self.children:
            out.extend(child.flatten())
        return out


Field_.model_rebuild()


class RecordLayout(BaseModel):
    schema_version: int = 1
    copybook: str
    record_name: str
    length: int  # total bytes -- must equal the registered record length
    root: Field_

    def field_at(self, offset: int) -> Field_ | None:
        return next(
            (f for f in self.root.flatten() if f.offset <= offset < f.offset + f.length),
            None,
        )


_LEVEL_LINE = re.compile(r"^\s*(0[1-9]|[1-4][0-9]|6[6-8]|7[7-8])\s+[\w-]", re.MULTILINE)
_OCCURS_N = re.compile(r"\d+")
_NOISE = re.compile(r"^(PIC|PICTURE|IS|USAGE|VALUE|VALUES|OCCURS|TIMES|REDEFINES)$", re.IGNORECASE)


class CopybookError(ValueError):
    """A copybook that cannot be resolved into a record layout."""


def _clause(node, clause_type: str) -> str | None:
    """Text of a named clause child, with its keywords stripped."""
    child = next((c for c in node.children if c.type == clause_type), None)
    if child is None:
        return None
    words = [w for w in text_of(child).split() if not _NOISE.match(w)]
    return " ".join(words) or None


def _place(field: Field_, offset: int) -> int:
    """Assign byte offsets depth-first. Returns the field's total length."""
    field.offset = offset

    if not field.is_group:
        info = parse_picture(field.picture, field.usage)
        field.length = info.size * (field.occurs or 1)
        return field.length

    cursor = offset  # where the next non-redefining child starts
    end = offset  # furthest byte any child reaches
    for child in field.children:
        if child.redefines:
            # An overlay restarts at the base field's offset and does not
            # advance the cursor -- it renames bytes, it does not add any.
            base = next((c for c in field.children if c.name == child.redefines), None)
            if base is None:
                raise CopybookError(f"{child.name} REDEFINES unknown field {child.redefines}")
            _place(child, base.offset)
        else:
            cursor += _place(child, cursor)
        end = max(end, child.offset + child.length)

    field.length = (end - offset) * (field.occurs or 1)
    return field.length


def _build_tree(entries: list[Field_]) -> Field_:
    """Nest a flat, document-order item list by level number."""
    root = entries[0]
    stack = [root]
    for item in entries[1:]:
        while len(stack) > 1 and item.level <= stack[-1].level:
            stack.pop()
        parent = stack[-1]
        # USAGE on a group applies to every item beneath it.
        if item.usage == "DISPLAY" and parent.usage != "DISPLAY":
            item.usage = parent.usage
        parent.children.append(item)
        stack.append(item)
    return root


def resolve_record(source: str, label: str) -> RecordLayout:
    """Resolve one raw fixed-format 01 block into a RecordLayout.

    Same machinery as `resolve_copybook`, but fed text rather than a file, so
    that record layouts declared inline in a program's FILE SECTION can be
    resolved too. CBACT01C's OUT-ACCT-* and ARR-ACCT-* records live in FDs,
    not in any .cpy, and the lineage graph needs field nodes for them.

    A copybook has no IDENTIFICATION DIVISION, so it cannot be parsed on its
    own -- it is spliced into DATA_SHELL first. Letting the grammar find item
    boundaries matters: an item runs to its terminating period, which may be
    several physical lines away, and a line-based sweep would size

        05  OUT-ACCT-CURR-CYC-DEBIT   PIC S9(10)V99
                                      USAGE IS COMP-3.

    at 12 bytes instead of 7 without reporting anything wrong.
    """
    body = read_fixed_format(source).text
    if not _LEVEL_LINE.search(body):
        raise CopybookError(
            f"{label} has no level numbers -- it is a PROCEDURE DIVISION copybook, "
            "not a data layout, and needs PROCEDURE_SHELL"
        )
    name = label

    tree = get_parser().parse(DATA_SHELL.format(body=body).encode())
    if errors := error_nodes(tree.root_node):
        raise CopybookError(f"{name} did not parse clean: {len(errors)} error node(s)")

    entries: list[Field_] = []
    for node in find_all(tree.root_node, "data_description"):
        level_node = next((c for c in node.children if c.type == "level_number"), None)
        name_node = next((c for c in node.children if c.type == "entry_name"), None)
        if level_node is None or name_node is None:
            continue
        level = int(text_of(level_node))
        item_name = text_of(name_node)

        if level == 88:  # a condition name, not storage
            if entries:
                raw_values = _clause(node, "value_clause") or ""
                values = re.findall(r"""["']([^"']*)["']|\b(\S+)\b""", raw_values)
                entries[-1].condition_values[item_name] = [a or b for a, b in values]
            continue

        occurs_text = _clause(node, "occurs_clause")
        occurs = max(int(n) for n in _OCCURS_N.findall(occurs_text)) if occurs_text else None

        entries.append(
            Field_(
                name=item_name,
                level=level,
                offset=0,
                length=0,
                picture=_clause(node, "picture_clause"),
                usage=(_clause(node, "usage_clause") or "DISPLAY").upper(),
                occurs=occurs,
                redefines=_clause(node, "redefines_clause"),
            )
        )

    if not entries:
        raise CopybookError(f"{name} declares no data items")
    if entries[0].level != 1:
        raise CopybookError(f"{name} does not open with an 01 level")

    # A copybook may declare several 01s; a record layout describes the first.
    tail = next((i for i, f in enumerate(entries[1:], 1) if f.level == 1), len(entries))
    root = _build_tree(entries[:tail])
    total = _place(root, 0)

    return RecordLayout(copybook=name, record_name=root.name, length=total, root=root)


def resolve_copybook(name: str, search_path: Path) -> RecordLayout:
    """Resolve a .cpy member from `search_path` into a RecordLayout."""
    path = Path(search_path) / f"{name}.cpy"
    if not path.exists():
        raise CopybookError(f"copybook not found: {path}")
    # Bytes, not text: CODATECN.cpy is the one CRLF file in the corpus.
    return resolve_record(path.read_bytes().decode("utf-8", "replace"), name)


def expand_copy(source: str, search_path: Path, *, seen: frozenset[str] = frozenset()) -> str:
    """TODO(week3): splice COPY members inline, honouring REPLACING.

    REPLACING is textual substitution over the copybook body:
        COPY CVACT01Y REPLACING ==:TAG:== BY ==ACCT==.
    Handle nesting and guard against cycles with `seen`.
    """
    raise NotImplementedError("week 3")
