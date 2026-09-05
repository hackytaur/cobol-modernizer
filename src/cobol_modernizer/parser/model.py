"""The ProgramAST contract.

Every downstream week reads this and nothing else. Week 4 builds the lineage
graph from it, Week 5 chunks from it, Week 6 and 7 prompt from it. Keep it
stable, and version it if it has to change.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Organization = Literal["sequential", "line_sequential", "indexed", "relative"]
AccessMode = Literal["sequential", "random", "dynamic"]


class SourceRef(BaseModel):
    """Where something came from. Line numbers are 1-based, original file."""

    file: str
    start_line: int
    end_line: int


class FileControlEntry(BaseModel):
    """One SELECT ... ASSIGN clause."""

    logical_name: str  # SELECT <this>
    assign_to: str  # ASSIGN TO <this> -- the DD name / env var
    organization: Organization
    access_mode: AccessMode | None = None
    record_key: str | None = None
    alternate_keys: list[str] = Field(default_factory=list)
    file_status_field: str | None = None
    source: SourceRef


class MoveStatement(BaseModel):
    """One MOVE source -> target pair, with the line it happened on.

    `line` is the original file line, mapped back through
    ReadResult.original_lineno -- continuation lines collapse during reading,
    so a raw tree-sitter row would drift from the file. Week 6 cites business
    rules back to source, and a citation that lands on the paragraph header
    instead of the statement is not a citation.
    """

    source: str
    target: str
    line: int


class RecordBinding(BaseModel):
    """READ <file> INTO <record>, or WRITE <record> FROM <record>.

    The FD declares a blob -- ACCTFILE's FD is FD-ACCT-ID plus a 289-byte
    FD-ACCT-DATA -- while the copybook 01 the bytes are read into carries the
    real layout. This binding is the only thing that connects them, and
    without it a field like ACCT-CURR-BAL belongs to no dataset and cannot be
    joined to a physical DSN.
    """

    file: str  # SELECT / FD logical name
    record: str  # the 01 the bytes are copied to or from
    mode: Literal["read_into", "write_from"]
    line: int


class CopyDirective(BaseModel):
    name: str
    replacing: dict[str, str] = Field(default_factory=dict)
    source: SourceRef


class Paragraph(BaseModel):
    """A paragraph or section in the PROCEDURE DIVISION.

    Also used for ProgramAST.main_body, which is a statement region rather
    than a real paragraph -- see that field.
    """

    name: str
    section: str | None = None
    performs: list[str] = Field(default_factory=list)  # PERFORM targets
    calls: list[str] = Field(default_factory=list)  # CALL 'PROG'
    reads: list[str] = Field(default_factory=list)  # file logical names
    writes: list[str] = Field(default_factory=list)
    moves: list[MoveStatement] = Field(default_factory=list)
    comments: list[str] = Field(default_factory=list)  # for Week 6
    source: SourceRef


class ProgramAST(BaseModel):
    # v2 added `main_body`. v1 silently dropped every statement between
    # PROCEDURE DIVISION and the first paragraph header, which in CBACT04C is
    # where the account, xref and disclosure-group lookup keys are built.
    # v3 gave every MOVE its own line number and added `record_bindings`.
    # Under v2 a lineage edge could only cite the paragraph it sat in, and
    # copybook fields could not be attached to the dataset they describe.
    schema_version: Literal[3] = 3
    program_id: str
    source_file: str
    parse_clean: bool  # no ERROR or MISSING nodes
    error_count: int = 0

    copybooks: list[CopyDirective] = Field(default_factory=list)
    files: list[FileControlEntry] = Field(default_factory=list)

    # READ ... INTO / WRITE ... FROM. Binds a file to the 01 record that
    # carries its real layout; see RecordBinding.
    record_bindings: list[RecordBinding] = Field(default_factory=list)
    paragraphs: list[Paragraph] = Field(default_factory=list)

    # Statements in the PROCEDURE DIVISION that precede the first paragraph
    # header. COBOL gives this region no name, so it is NOT a member of
    # `paragraphs` -- its `name` is the sentinel "(main)", which cannot
    # collide with a real paragraph name. This is where the top-level control
    # flow lives: without it the PERFORM graph has no root.
    #
    # To walk every statement region: [*ast.paragraphs, ast.main_body]
    # filtered for None.
    main_body: Paragraph | None = None

    # Populated in Week 3, once copybooks are resolved.
    working_storage_raw: list[str] = Field(default_factory=list)
