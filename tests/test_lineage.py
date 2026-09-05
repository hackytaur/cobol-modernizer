"""Week 4 gates. All fail until graph.py is written."""

from pathlib import Path

import pytest
import yaml

from cobol_modernizer.lineage.graph import build_graph, field_lineage

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())

pytestmark = pytest.mark.db  # needs Postgres; skip with -m "not db"


def test_graph_builds(pg):
    counts = build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    assert counts["programs"] == len(CFG["programs"])
    assert counts["datasets"] >= len(CFG["datasets"])
    assert counts["fields"] > 100


def test_build_is_idempotent(pg):
    first = build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    second = build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    assert first == second


def test_dd_names_agree_with_registry(pg):
    """The COBOL ASSIGN TO name and the JCL DD name are the join key.

    Measured before you start: they match exactly for CBACT01C, CBCUS01C,
    CBACT02C, CBACT03C. CBACT04C has one extra (XREFFIL1, the alternate
    index). CBTRN01C has NO JCL AT ALL -- see NOTES.md.
    """
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    rows = pg.execute("""
        SELECT p.name, d.dd_name FROM edges e
        JOIN programs p ON e.source_kind='program' AND e.source_id=p.id
        JOIN datasets d ON e.target_kind='dataset' AND e.target_id=d.id
        WHERE p.name='CBACT01C'
    """).fetchall()
    assert {r[1] for r in rows} >= {"ACCTFILE", "OUTFILE", "ARRYFILE", "VBRCFILE"}


def test_orphan_program_detected(pg):
    """CBTRN01C is in the corpus but no JCL member runs it.

    Finding dead or unscheduled programs is a headline output of real
    modernization work. The graph should surface it, not hide it.
    """
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    rows = pg.execute("""
        SELECT p.name FROM programs p
        WHERE NOT EXISTS (
            SELECT 1 FROM edges e
            WHERE e.target_kind='program' AND e.target_id=p.id AND e.edge_type='RUNS'
        )
    """).fetchall()
    assert "CBTRN01C" in {r[0] for r in rows}


def test_field_level_lineage(pg):
    """The query that justifies the whole week."""
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    trace = field_lineage(pg, "OUT-ACCT-CURR-BAL")
    assert trace
    assert any(step["source_field"] == "ACCT-CURR-BAL" for step in trace)
    assert all(step.get("paragraph") for step in trace)


def test_copybook_fields_are_attached_to_their_dataset(pg):
    """The FD is a blob; READ ... INTO names the record with the real layout.

    Without that binding ACCT-CURR-BAL has no dataset_id and Friday's question
    has no join to make -- you can trace the value but not say where it lands.
    """
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    row = pg.execute("""
        SELECT d.dd_name, f.byte_offset, f.byte_length
        FROM fields f JOIN datasets d ON d.id = f.dataset_id
        WHERE f.name = 'ACCT-CURR-BAL'
    """).fetchone()
    assert row is not None, "ACCT-CURR-BAL is not attached to any dataset"
    assert row[0] == "ACCTFILE"
    assert (row[1], row[2]) == (12, 12)


def test_the_demo_question_reaches_a_physical_dataset(pg):
    """Which programs write ACCT-CURR-BAL, where, and into which DSN."""
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    rows = pg.execute("""
        SELECT p.name, e.paragraph, e.source_line, d.dsn
        FROM edges e
        JOIN fields sf ON sf.id = e.source_id AND e.source_kind = 'field'
        JOIN fields tf ON tf.id = e.target_id AND e.target_kind = 'field'
        JOIN datasets d ON d.id = tf.dataset_id
        JOIN edges we ON we.target_kind = 'dataset' AND we.target_id = d.id
                     AND we.edge_type = 'WRITES'
        JOIN programs p ON p.id = we.source_id AND we.source_kind = 'program'
        WHERE e.edge_type = 'MOVES_TO' AND sf.name = 'ACCT-CURR-BAL'
    """).fetchall()
    assert rows, "the demo question returns nothing"
    assert {r[3] for r in rows} == {
        "AWS.M2.CARDDEMO.ACCTDATA.PSCOMP",
        "AWS.M2.CARDDEMO.ACCTDATA.ARRYPS",
    }
    assert all(r[2] for r in rows)


def test_move_edges_cite_the_statement_not_the_paragraph_header(pg):
    """1300-POPUL-ACCT-RECORD's header is line 215; its MOVEs are 216-239.

    Under ProgramAST v2 every edge from this paragraph cited 215, because
    Paragraph.moves carried no per-statement line.
    """
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    lines = [
        r[0]
        for r in pg.execute("""
            SELECT source_line FROM edges
            WHERE edge_type = 'MOVES_TO' AND paragraph = '1300-POPUL-ACCT-RECORD'
        """).fetchall()
    ]
    assert lines
    assert min(lines) > 215, "an edge still cites the paragraph header"
    assert len(set(lines)) > 1, "every edge shares one line"


def test_working_storage_fields_do_not_merge_across_programs(pg):
    """Six programs each declare their own `01 IO-STATUS` with an IO-STAT1.

    One shared node would let a MOVE in CBACT01C meet a MOVE in CBACT04C and
    field_lineage would report a data path between programs that never
    exchange a byte. (IO-STATUS itself is a group, and flatten() yields
    elementary items, so IO-STAT1 is the node to check.)
    """
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    rows = pg.execute(
        "SELECT program, count(*) FROM fields WHERE name = 'IO-STAT1' GROUP BY program"
    ).fetchall()
    assert len(rows) > 1, "IO-STAT1 collapsed into a single shared node"
    assert all(program is not None for program, _ in rows)
    assert all(count == 1 for _, count in rows)


def test_move_edges_carry_a_confidence(pg):
    """Record-to-record moves are distinguishable from WS-mediated ones."""
    build_graph(pg, carddemo_root=ROOT / CFG["carddemo_root"], registry=CFG)
    by_confidence = dict(
        pg.execute(
            "SELECT confidence, count(*) FROM edges WHERE edge_type='MOVES_TO' GROUP BY 1"
        ).fetchall()
    )
    assert by_confidence.get("high", 0) > 0
    assert by_confidence.get("medium", 0) > 0
