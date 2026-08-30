"""Masking volatile fields must hide the clock and nothing else.

If this ever loosens, `make check` starts passing runs it should reject and
the project's one real number stops meaning anything.
"""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())

_spec = importlib.util.spec_from_file_location("run_program", ROOT / "tools" / "run_program.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

SPEC = {"reclen": 10, "fields": [{"name": "TS", "offset": 4, "length": 3}]}


def test_masks_the_declared_range_in_every_record():
    data = b"ABCD123EFG" + b"ABCD456EFG"
    assert rp.mask_volatile(data, SPEC, "t") == b"ABCD~~~EFG" + b"ABCD~~~EFG"


def test_records_differing_only_in_the_masked_range_compare_equal():
    a = rp.mask_volatile(b"ABCD123EFG", SPEC, "t")
    b = rp.mask_volatile(b"ABCD999EFG", SPEC, "t")
    assert a == b


@pytest.mark.parametrize("offset", [0, 3, 7, 9])
def test_a_change_outside_the_masked_range_survives_masking(offset):
    data = bytearray(b"ABCD123EFG")
    data[offset] = ord("X")
    assert rp.mask_volatile(bytes(data), SPEC, "t") != rp.mask_volatile(b"ABCD123EFG", SPEC, "t")


def test_masking_is_idempotent():
    once = rp.mask_volatile(b"ABCD123EFG", SPEC, "t")
    assert rp.mask_volatile(once, SPEC, "t") == once


def test_partial_record_is_rejected_rather_than_silently_masked():
    with pytest.raises(SystemExit):
        rp.mask_volatile(b"ABCD123EF", SPEC, "t")


def test_field_outside_the_record_is_rejected():
    bad = {"reclen": 10, "fields": [{"name": "TS", "offset": 8, "length": 3}]}
    with pytest.raises(SystemExit):
        rp.mask_volatile(b"ABCD123EFG", bad, "t")


def test_declared_volatile_fields_fit_inside_their_record():
    for prog in CFG["programs"]:
        for fname, spec in (prog.get("volatile") or {}).items():
            for field in spec["fields"]:
                end = field["offset"] + field["length"]
                assert end <= spec["reclen"], f"{prog['name']} {fname} {field['name']}"


def test_volatile_files_are_declared_outputs():
    for prog in CFG["programs"]:
        outputs = set(prog.get("outputs") or [])
        for fname in prog.get("volatile") or {}:
            assert fname in outputs, f"{prog['name']} masks {fname}, which it never writes"


def test_committed_golden_is_already_masked():
    """Golden is stored masked so the baseline never churns between runs."""
    for prog in CFG["programs"]:
        for fname, spec in (prog.get("volatile") or {}).items():
            gold = ROOT / "corpus" / "golden" / prog["name"] / fname
            if not gold.exists():
                continue
            data = gold.read_bytes()
            assert rp.mask_volatile(data, spec, fname) == data, f"{prog['name']}/{fname}"
