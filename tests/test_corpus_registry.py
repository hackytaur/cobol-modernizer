"""Week 1 smoke tests: the registry must stay internally consistent."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((ROOT / "corpus" / "programs.yaml").read_text())


def test_every_program_input_resolves_to_a_declared_dataset():
    declared = set(CFG["datasets"])
    for prog in CFG["programs"]:
        for dd, dataset in (prog.get("inputs") or {}).items():
            assert dataset in declared, f"{prog['name']} DD {dd} -> unknown dataset {dataset}"


def test_indexed_key_fits_inside_record():
    for name, spec in CFG["datasets"].items():
        if spec["organization"] != "indexed":
            continue
        assert 0 < spec["keylen"] < spec["reclen"], name


def test_green_programs_have_golden_output():
    for prog in CFG["programs"]:
        if prog["status"] != "green":
            continue
        gold = ROOT / "corpus" / "golden" / prog["name"] / "stdout.txt"
        assert gold.exists(), f"{prog['name']} marked green but no golden output committed"
