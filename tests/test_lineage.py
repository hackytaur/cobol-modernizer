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
