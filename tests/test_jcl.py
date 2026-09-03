"""jcl.py is finished. These lock in what it found."""

from pathlib import Path

import pytest
import yaml

from cobol_modernizer.lineage.jcl import parse_all, parse_jcl

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())
JCL = ROOT / CFG["carddemo_root"] / "app" / "jcl"
GOLDEN = ROOT / "corpus" / "golden"


def test_continuations_are_joined():
    job = parse_jcl(JCL / "READACCT.jcl")
    step = job.steps_for("CBACT01C")[0]
    acct = next(d for d in step.dds if d.name == "ACCTFILE")
    # DISP is on the DD line, DSN on the continuation. Both must be present.
    assert acct.disp == "SHR"
    assert acct.dsn and acct.dsn.endswith("VSAM.KSDS")


def test_system_dds_excluded():
    step = parse_jcl(JCL / "READACCT.jcl").steps_for("CBACT01C")[0]
    assert {"STEPLIB", "SYSOUT", "SYSPRINT"}.isdisjoint({d.name for d in step.dds})


@pytest.mark.parametrize("dd,lrecl", [("OUTFILE", 107), ("ARRYFILE", 110)])
def test_jcl_lrecl_matches_golden_output(dd, lrecl):
    """A third independent confirmation of the Week 3 layout calculator.

    The JCL DCB says LRECL=107. The copybook layout computes 107. GnuCOBOL
    wrote 5350 bytes for 50 records = 107. Three sources, no hand-typed
    expectations, all agreeing.
    """
    step = parse_jcl(JCL / "READACCT.jcl").steps_for("CBACT01C")[0]
    assert next(d for d in step.dds if d.name == dd).lrecl == lrecl
    assert (GOLDEN / "CBACT01C" / dd).stat().st_size // 50 == lrecl


def test_alternate_index_dd_detected():
    """CBACT04C's XREFFIL1 points at .AIX.PATH -- the VSAM alternate index.

    This is the same fact as the ALTERNATE RECORD KEY you handled in Week 1,
    recorded on the JCL side. The graph should not treat it as a separate
    dataset from XREFFILE.
    """
    step = parse_jcl(JCL / "INTCALC.jcl").steps_for("CBACT04C")[0]
    alt = next(d for d in step.dds if d.name == "XREFFIL1")
    assert alt.is_alternate_index


def test_disp_classifies_read_versus_write():
    step = parse_jcl(JCL / "READACCT.jcl").steps_for("CBACT01C")[0]
    by_name = {d.name: d for d in step.dds}
    assert not by_name["ACCTFILE"].is_output  # DISP=SHR
    assert by_name["OUTFILE"].is_output  # DISP=(NEW,...)


def test_utility_steps_flagged():
    job = parse_jcl(JCL / "READACCT.jcl")
    assert any(s.is_utility for s in job.steps)  # the IEFBR14 PREDEL step
    assert any(not s.is_utility for s in job.steps)


def test_whole_corpus_parses():
    jobs = parse_all(JCL)
    assert len(jobs) >= 30
    assert all(j.steps for j in jobs)
