"""Week 2 gates. These should fail until the extractors are finished."""

from pathlib import Path

import pytest
import yaml

from cobol_modernizer.parser.extract import parse_program
from cobol_modernizer.parser.reader import read_fixed_format

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())
CARDDEMO = ROOT / CFG["carddemo_root"]
NAMES = [p["name"] for p in CFG["programs"]]


def src(name):
    entry = next(p for p in CFG["programs"] if p["name"] == name)
    return CARDDEMO / entry["source"]


def test_reader_drops_identification_area():
    line = "000100 IDENTIFICATION DIVISION.".ljust(72) + "SEQ00010"
    assert "SEQ00010" not in read_fixed_format(line).text


def test_reader_normalizes_tight_relational_operator():
    line = "           IF WS-FIRST-TIME NOT= 'Y'"
    assert "NOT =" in read_fixed_format(line).text


def test_reader_joins_continuation_lines():
    source = "\n".join(
        [
            "           MOVE 'ABC" + " " * 40,
            "      -    'DEF' TO WS-FIELD",
        ]
    )
    out = read_fixed_format(source).text
    assert len([ln for ln in out.splitlines() if ln.strip()]) == 1


@pytest.mark.parametrize("name", NAMES)
def test_every_registered_program_parses_clean(name):
    ast = parse_program(src(name))
    assert ast.parse_clean, f"{name}: {ast.error_count} parse errors"


@pytest.mark.parametrize("name", NAMES)
def test_program_id_matches_filename(name):
    assert parse_program(src(name)).program_id.upper() == name.upper()


@pytest.mark.parametrize("name", NAMES)
def test_paragraphs_found(name):
    assert len(parse_program(src(name)).paragraphs) > 0


# --- Gates for the extractors you still have to write ---


def test_file_control_entries_extracted():
    ast = parse_program(src("CBACT01C"))
    assert {f.assign_to for f in ast.files} >= {"ACCTFILE", "OUTFILE"}
    acct = next(f for f in ast.files if f.assign_to == "ACCTFILE")
    assert acct.organization == "indexed"
    assert acct.record_key is not None


def test_alternate_keys_captured():
    """CBACT04C's XREFFILE has an ALTERNATE RECORD KEY. Week 1 proved it
    matters -- an indexed file built without it fails OPEN with status 39."""
    ast = parse_program(src("CBACT04C"))
    xref = next(f for f in ast.files if f.assign_to == "XREFFILE")
    assert xref.alternate_keys


def test_moves_captured_for_lineage():
    """Week 4 cannot build field-level lineage without these."""
    ast = parse_program(src("CBACT01C"))
    assert any(p.moves for p in ast.paragraphs)


def test_assembler_call_detected():
    ast = parse_program(src("CBACT01C"))
    assert "COBDATFT" in {c for p in ast.paragraphs for c in p.calls}


# --- schema v2: the un-named main body ---


def test_schema_version_is_2():
    assert parse_program(src("CBACT01C")).schema_version == 2


def test_main_body_captures_the_unnamed_region():
    """CBACT04C builds every lookup key before the first paragraph header.

    Under schema v1 these 8 MOVEs belonged to no paragraph and were dropped,
    so the AST showed keyed reads whose keys nothing ever populated.
    """
    mb = parse_program(src("CBACT04C")).main_body
    assert mb is not None
    targets = {t for _, t in mb.moves}
    assert {"FD-ACCT-ID", "FD-XREF-ACCT-ID", "FD-DIS-ACCT-GROUP-ID"} <= targets


def test_main_body_is_the_root_of_the_perform_graph():
    mb = parse_program(src("CBACT04C")).main_body
    assert "0000-TCATBALF-OPEN" in mb.performs


def test_main_body_is_not_also_a_paragraph():
    ast = parse_program(src("CBACT04C"))
    assert ast.main_body.name not in {p.name for p in ast.paragraphs}


def test_main_body_absent_when_procedure_opens_with_a_paragraph():
    """CBTRN01C's PROCEDURE DIVISION is followed straight by MAIN-PARA."""
    assert parse_program(src("CBTRN01C")).main_body is None


@pytest.mark.parametrize("name", NAMES)
def test_no_move_statement_is_silently_dropped(name):
    """Every MOVE in the source must land in some region of the AST.

    This is the gate that would have caught the v1 bug. It compares the AST
    against the raw tree rather than against itself.
    """
    from cobol_modernizer.parser.extract import _move_pairs
    from cobol_modernizer.parser.grammar import get_parser, walk

    path = src(name)
    result = read_fixed_format(path.read_text(errors="replace"))
    root = get_parser().parse(result.text.encode()).root_node
    in_tree = sum(len(_move_pairs(n)) for n in walk(root) if n.type == "move_statement")

    ast = parse_program(path)
    regions = [*ast.paragraphs, *([ast.main_body] if ast.main_body else [])]
    in_ast = sum(len(r.moves) for r in regions)
    assert in_ast == in_tree, f"{name}: {in_tree - in_ast} MOVE pairs unattributed"
