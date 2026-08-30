#!/usr/bin/env python3
"""Compile and execute a CardDemo batch program outside z/OS.

Pipeline per program:
  1. compile the portable stubs (COBDATFT, CEE3ABD) as shared modules
  2. generate + compile a loader for each indexed input
  3. run each loader to build the indexed file from the ASCII extract
  4. compile the program
  5. run it with DD names bound to environment variables
  6. capture stdout/stderr and every output file under golden/<PROGRAM>/

Usage:
    python tools/run_program.py CBACT01C
    python tools/run_program.py --all
    python tools/run_program.py CBACT01C --check   # diff against golden
"""

from __future__ import annotations

import argparse
import filecmp
import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "corpus" / "programs.yaml"
BUILD = ROOT / "build"
BIN = BUILD / "bin"
WORK = BUILD / "work"
OUT = BUILD / "out"
GOLDEN = ROOT / "corpus" / "golden"

# Ubuntu's gnucobol4 package ships with the indexed file handler DISABLED,
# which breaks every VSAM program in CardDemo. gnucobol3 (BDB) works.
MIN_ISAM_HINT = (
    "GnuCOBOL has no indexed file handler.\n"
    "On Ubuntu/Debian: apt remove gnucobol4 && apt install gnucobol3\n"
    "Verify with: cobc --info | grep 'indexed file handler'"
)


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def check_toolchain() -> None:
    if shutil.which("cobc") is None:
        sys.exit("cobc not found. Run scripts/setup_gnucobol.sh")
    info = sh(["cobc", "--info"]).stdout
    for line in info.splitlines():
        if "indexed file handler" in line.lower():
            if "disabled" in line.lower():
                sys.exit(MIN_ISAM_HINT)
            print(f"  toolchain: {line.strip()}")
            return


def load_config() -> dict:
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["_carddemo"] = ROOT / cfg["carddemo_root"]
    if not cfg["_carddemo"].exists():
        sys.exit(f"CardDemo not found at {cfg['_carddemo']}. Run scripts/fetch_corpus.sh")
    return cfg


def compile_stubs() -> None:
    BIN.mkdir(parents=True, exist_ok=True)
    cpy = load_config()["_carddemo"] / "app" / "cpy"
    for src in sorted((ROOT / "cobol" / "stubs").glob("*.cbl")):
        target = BIN / f"{src.stem}.so"
        r = sh(["cobc", "-m", "-I", str(cpy), str(src), "-o", str(target)])
        if r.returncode:
            sys.exit(f"stub compile failed: {src.name}\n{r.stderr}")
    print(f"  stubs: {len(list(BIN.glob('*.so')))} compiled")


def build_dataset(dd: str, spec: dict, carddemo: Path) -> Path:
    """Build an indexed file from a flat ASCII extract via a generated loader."""
    WORK.mkdir(parents=True, exist_ok=True)
    target = WORK / dd
    flat = carddemo / spec["flat"]
    if not flat.exists():
        sys.exit(f"missing extract for {dd}: {flat}")

    if spec.get("organization") != "indexed":
        shutil.copy(flat, target)
        return target

    alt_args = []
    for alt in spec.get("alt_keys") or []:
        alt_args += ["--alt", f"{alt['offset']}:{alt['length']}"]

    loader_src = ROOT / "cobol" / "loaders" / f"LOAD{dd}.cbl"
    r = sh(
        [
            sys.executable,
            str(ROOT / "tools" / "gen_loader.py"),
            f"LOAD{dd}"[:8],
            str(spec["reclen"]),
            str(spec["keylen"]),
            str(loader_src),
            *alt_args,
        ]
    )
    if r.returncode:
        sys.exit(f"loader generation failed for {dd}\n{r.stdout}{r.stderr}")

    loader_bin = BIN / f"LOAD{dd}"
    r = sh(["cobc", "-x", str(loader_src), "-o", str(loader_bin)])
    if r.returncode:
        sys.exit(f"loader compile failed for {dd}\n{r.stderr}")

    # BDB keeps each alternate index in a sidecar (<file>.1, <file>.2, ...).
    # Unlinking only the primary would leave a stale index behind.
    if target.exists():
        target.unlink()
    for sidecar in sorted(WORK.glob(f"{dd}.*")):
        sidecar.unlink()
    env = {**os.environ, "FLATFILE": str(flat), "IDXFILE": str(target)}
    r = sh([str(loader_bin)], env=env)
    if r.returncode or "FAILED" in r.stdout:
        sys.exit(f"loader run failed for {dd}\n{r.stdout}{r.stderr}")
    print(f"  {dd}: {r.stdout.strip()}")
    return target


MASK_BYTE = b"~"


def mask_volatile(data: bytes, spec: dict, label: str) -> bytes:
    """Blank byte ranges that legitimately change every run.

    CBACT04C stamps the wall clock into TRAN-ORIG-TS and TRAN-PROC-TS, so
    TRANSACT can never be byte-identical between runs. Rather than drop the
    file from verification, the volatile fields are declared in
    corpus/programs.yaml and masked on both sides of the diff. Every other
    byte still has to match exactly.

    Golden output is stored already masked, so the committed baseline never
    churns and `git diff` on corpus/golden/ stays meaningful.
    """
    reclen = spec["reclen"]
    if reclen <= 0:
        sys.exit(f"volatile spec for {label}: reclen must be positive")
    if len(data) % reclen:
        sys.exit(
            f"volatile spec for {label}: {len(data)}B is not a whole number of {reclen}B records"
        )

    buf = bytearray(data)
    for field in spec["fields"]:
        off, length = field["offset"], field["length"]
        if off < 0 or length < 1 or off + length > reclen:
            sys.exit(
                f"volatile field {field.get('name', '?')} in {label} "
                f"falls outside a {reclen}B record"
            )
        for start in range(0, len(data), reclen):
            buf[start + off : start + off + length] = MASK_BYTE * length
    return bytes(buf)


def outputs_match(fresh: Path, gold: Path, spec: dict | None) -> bool:
    if not gold.exists():
        return False
    if spec is None:
        return filecmp.cmp(fresh, gold, shallow=False)
    return mask_volatile(fresh.read_bytes(), spec, fresh.name) == mask_volatile(
        gold.read_bytes(), spec, gold.name
    )


def write_golden(rundir: Path, gold: Path, volatile: dict) -> None:
    gold.mkdir(parents=True)
    for f in sorted(rundir.iterdir()):
        spec = volatile.get(f.name)
        if spec is None:
            shutil.copy(f, gold / f.name)
        else:
            (gold / f.name).write_bytes(mask_volatile(f.read_bytes(), spec, f.name))


def run_program(name: str, cfg: dict, check: bool = False) -> bool:
    entry = next((p for p in cfg["programs"] if p["name"] == name), None)
    if entry is None:
        sys.exit(f"{name} not in corpus/programs.yaml")

    carddemo = cfg["_carddemo"]
    print(f"\n=== {name} — {entry['description']}")

    for _dd, dataset in (entry.get("inputs") or {}).items():
        spec = cfg["datasets"].get(dataset)
        if spec is None:
            print(f"  SKIP: dataset {dataset} not declared")
            return False
        build_dataset(dataset, spec, carddemo)

    src = carddemo / entry["source"]
    cpy = carddemo / "app" / "cpy"
    parm = entry.get("parm")

    if parm is None:
        exe = BIN / name
        r = sh(["cobc", "-x", "-I", str(cpy), str(src), "-o", str(exe)])
        if r.returncode:
            print(f"  COMPILE FAILED\n{r.stderr}")
            return False
        print("  compiled")
    else:
        # PROCEDURE DIVISION USING: -x cannot bind linkage, so build a module
        # and reach it through a driver that supplies the JCL parm.
        r = sh(["cobc", "-m", "-I", str(cpy), str(src), "-o", str(BIN / f"{name}.so")])
        if r.returncode:
            print(f"  COMPILE FAILED\n{r.stderr}")
            return False

        driver_src = ROOT / "cobol" / "drivers" / f"DRV{name}.cbl"
        driver_src.parent.mkdir(parents=True, exist_ok=True)
        r = sh(
            [
                sys.executable,
                str(ROOT / "tools" / "gen_driver.py"),
                name,
                str(parm),
                str(driver_src),
            ]
        )
        if r.returncode:
            print(f"  DRIVER GENERATION FAILED\n{r.stdout}{r.stderr}")
            return False

        exe = BIN / f"DRV{name}"
        r = sh(["cobc", "-x", str(driver_src), "-o", str(exe)])
        if r.returncode:
            print(f"  DRIVER COMPILE FAILED\n{r.stderr}")
            return False
        print(f"  compiled as module, driver PARM='{parm}'")

    rundir = OUT / name
    if rundir.exists():
        shutil.rmtree(rundir)
    rundir.mkdir(parents=True)

    env = {**os.environ, "COB_LIBRARY_PATH": str(BIN)}
    for dd, dataset in (entry.get("inputs") or {}).items():
        env[dd] = str(WORK / dataset)
    for dd in entry.get("outputs") or []:
        env[dd] = str(rundir / dd)

    r = sh([str(exe)], env=env)
    (rundir / "stdout.txt").write_text(r.stdout)
    (rundir / "stderr.txt").write_text(r.stderr)
    print(
        f"  ran: rc={r.returncode} stdout={len(r.stdout)}B "
        f"outputs={[f.name for f in sorted(rundir.iterdir())]}"
    )

    gold = GOLDEN / name
    volatile = entry.get("volatile") or {}
    masked = sorted(volatile)
    if masked:
        print(f"  volatile fields masked in {masked}")

    if check:
        if not gold.exists():
            print("  no golden output recorded yet")
            return False
        diffs = [
            f.name
            for f in sorted(rundir.iterdir())
            if not outputs_match(f, gold / f.name, volatile.get(f.name))
        ]
        if diffs:
            print(f"  DRIFT in {diffs}")
            return False
        print("  matches golden")
        return True

    if gold.exists():
        shutil.rmtree(gold)
    write_golden(rundir, gold, volatile)
    print(f"  golden output written to {gold.relative_to(ROOT)}")
    return True


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("program", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument(
        "--check",
        action="store_true",
        help="compare against recorded golden output instead of rewriting it",
    )
    args = ap.parse_args()

    check_toolchain()
    cfg = load_config()
    compile_stubs()

    names = [p["name"] for p in cfg["programs"]] if args.all else [args.program]
    if not names or names == [None]:
        ap.error("pass a program name or --all")

    results = {n: run_program(n, cfg, args.check) for n in names}
    ok = sum(results.values())
    print(
        f"\n{ok}/{len(results)} green: "
        + ", ".join(f"{n}={'ok' if v else 'FAIL'}" for n, v in results.items())
    )
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
