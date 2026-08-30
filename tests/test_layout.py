"""Week 3 gates.

These are self-validating: expected sizes come from data that already exists
(registered record lengths, and golden output byte counts from Week 1), not
from numbers written by hand. If a layout is wrong, a real artifact disagrees.
"""

from pathlib import Path

import pytest
import yaml

from cobol_modernizer.parser.layout import resolve_copybook

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())
CPY = ROOT / CFG["carddemo_root"] / "app" / "cpy"
CBL = ROOT / CFG["carddemo_root"] / "app" / "cbl"
GOLDEN = ROOT / "corpus" / "golden"


def fd_record_source(program: str, record_name: str) -> str:
    """Lift one FD's 01 record definition out of a program, verbatim.

    The record layouts that exercise COMP-3 and OCCURS live in FDs inside
    CBACT01C, not in a copybook. Lines are copied unchanged so the fixed-format
    columns -- and the line break in the middle of the COMP-3 item -- survive
    into the resolver exactly as the compiler saw them.
    """
    out: list[str] = []
    collecting = False
    for raw in (CBL / f"{program}.cbl").read_text().splitlines():
        code = raw[6:72].ljust(66)
        text = code[1:].strip()
        if code[0] in "*/":
            continue
        starts_record = text.startswith("01 ") and record_name in text
        if collecting and (
            text.startswith("FD ") or (text.startswith("01 ") and not starts_record)
        ):
            break
        collecting = collecting or starts_record
        if collecting:
            out.append(raw)
    if not out:
        raise AssertionError(f"{record_name} not found in {program}.cbl")
    return "\n".join(out) + "\n"


# copybook -> registered record length, proven working in Week 1
RECORD_COPYBOOKS = {
    "CVACT01Y": 300,  # ACCTFILE
    "CVCUS01Y": 500,  # CUSTFILE
    "CVACT02Y": 150,  # CARDFILE
    "CVACT03Y": 50,  # XREFFILE
    "CVTRA01Y": 50,  # TCATBALF
    "CVTRA02Y": 50,  # DISCGRP
    "CVTRA05Y": 350,  # TRANFILE
}


@pytest.mark.parametrize("name,expected", RECORD_COPYBOOKS.items())
def test_layout_matches_registered_record_length(name, expected):
    assert resolve_copybook(name, CPY).length == expected


def test_offsets_are_contiguous_and_gapless():
    layout = resolve_copybook("CVACT01Y", CPY)
    cursor = 0
    for field in layout.root.flatten():
        assert field.offset == cursor, f"{field.name} at {field.offset}, expected {cursor}"
        cursor += field.length
    assert cursor == layout.length


def test_first_account_record_decodes_correctly():
    """Offsets are right only if they read the real data correctly.

    Record 1 of acctdata.txt: account 00000000001, balance +194.00.
    CBACT01C's golden stdout displays exactly these values.
    """
    from decimal import Decimal

    from cobol_modernizer.parser.pic import decode_overpunch

    layout = resolve_copybook("CVACT01Y", CPY)
    raw = (ROOT / CFG["carddemo_root"] / "app/data/ASCII/acctdata.txt").read_text().splitlines()[0]

    acct_id = next(f for f in layout.root.flatten() if f.name == "ACCT-ID")
    balance = next(f for f in layout.root.flatten() if f.name == "ACCT-CURR-BAL")

    assert raw[acct_id.offset : acct_id.offset + acct_id.length] == "00000000001"
    bal_raw = raw[balance.offset : balance.offset + balance.length]
    assert decode_overpunch(bal_raw, balance.info().scale) == Decimal("194.00")


def test_comp3_shrinks_the_record(tmp_path):
    """CBACT01C's OUTFILE golden output is 5350 bytes / 50 records = 107.

    That 107 is only correct if OUT-ACCT-CURR-CYC-DEBIT is treated as COMP-3
    (7 bytes) rather than DISPLAY (12). Note the USAGE IS COMP-3 sits on a
    SEPARATE PHYSICAL LINE from the PIC clause -- a line-based parser misses
    it and computes 112.

    The 107 is not a hand-written number: it is bytes GnuCOBOL actually wrote
    in Week 1. If the resolver disagrees, real compiler output is the referee.
    """
    (tmp_path / "OUTREC.cpy").write_text(fd_record_source("CBACT01C", "OUT-ACCT-REC"))
    layout = resolve_copybook("OUTREC", tmp_path)

    size = (GOLDEN / "CBACT01C" / "OUTFILE").stat().st_size
    assert size % 50 == 0
    assert layout.length == size // 50 == 107

    debit = next(f for f in layout.root.flatten() if f.name == "OUT-ACCT-CURR-CYC-DEBIT")
    assert debit.usage == "COMP-3", "USAGE on the following line was not picked up"
    assert debit.length == 7, "COMP-3 sized as DISPLAY"


def test_occurs_multiplies_group_length(tmp_path):
    """ARRYFILE is 110 bytes: 11 + 5 * (12 + 7) + 4.

    Wrong OCCURS handling gives 11 + 19 + 4 = 34, and the trailing FILLER
    lands at offset 30 instead of 106.
    """
    (tmp_path / "ARRREC.cpy").write_text(fd_record_source("CBACT01C", "ARR-ARRAY-REC"))
    layout = resolve_copybook("ARRREC", tmp_path)

    size = (GOLDEN / "CBACT01C" / "ARRYFILE").stat().st_size
    assert size % 50 == 0
    assert layout.length == size // 50 == 110

    group = next(f for f in layout.root.children if f.name == "ARR-ACCT-BAL")
    assert group.occurs == 5
    assert group.length == 5 * (12 + 7), "OCCURS did not multiply the group"

    tail = next(f for f in layout.root.flatten() if f.name == "ARR-FILLER")
    assert tail.offset == 11 + 5 * (12 + 7)


def test_redefines_overlays_rather_than_appends():
    """CODATECN has four REDEFINES over two base fields. If REDEFINES
    appended instead of overlaying, the record would be far larger."""
    layout = resolve_copybook("CODATECN", CPY)
    redefined = [f for f in layout.root.flatten() if f.redefines]
    assert redefined
    for field in redefined:
        base = next(f for f in layout.root.flatten() if f.name == field.redefines)
        assert field.offset == base.offset
