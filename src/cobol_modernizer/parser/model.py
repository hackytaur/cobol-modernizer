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
    moves: list[tuple[str, str]] = Field(default_factory=list)  # (from, to)
    comments: list[str] = Field(default_factory=list)  # for Week 6
    source: SourceRef


class ProgramAST(BaseModel):
    # v2 added `main_body`. v1 silently dropped every statement between
    # PROCEDURE DIVISION and the first paragraph header, which in CBACT04C is
    # where the account, xref and disclosure-group lookup keys are built.
    schema_version: Literal[2] = 2
    program_id: str
    source_file: str
    parse_clean: bool  # no ERROR or MISSING nodes
    error_count: int = 0

    copybooks: list[CopyDirective] = Field(default_factory=list)
    files: list[FileControlEntry] = Field(default_factory=list)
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
