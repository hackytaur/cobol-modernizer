# COBOL Modernizer

LLM-assisted comprehension, lineage, and translation of legacy COBOL, verified by
**differential testing** against the compiled original.

The project succeeds or fails on one number: the percentage of generated Python
translations that produce byte-identical output to the COBOL they replace, given
identical input. Every design decision serves that measurement. If a change makes
the codebase nicer but the number less trustworthy, it's the wrong change.

## Commands

```bash
make setup      # GnuCOBOL (with ISAM) + python deps
make corpus     # vendor AWS CardDemo into vendor/
make run PROG=CBACT01C
make run-all    # compile + execute all registered programs, REWRITE golden
make check      # re-run and diff against golden — must stay clean
make test       # pytest
make lint       # ruff check + format --check
```

## Hard rules

**Never run `make run-all` to "fix" a failing `make check`.** `run-all` overwrites
the golden outputs. If `check` fails, something regressed — diagnose it. Rewriting
the baseline to make a test pass destroys the only ground truth in the project.
Rewriting golden output requires an explicit instruction from me saying so.

**Never edit anything under `vendor/carddemo/`.** It's a vendored upstream corpus
and it's gitignored. If a program won't run, the fix goes in `cobol/stubs/`,
`tools/`, or `corpus/programs.yaml` — never in the COBOL source. The whole premise
is translating code we don't control.

**Never add a dependency without asking.** Small dependency surface is deliberate.

**Ask before installing system packages** (`apt`, `brew`). Say what and why first.

**No network calls in tests.** Eval runs that need an LLM are marked
`@pytest.mark.llm` and excluded from the default `pytest` run.

## Environment constraints

Ubuntu's `gnucobol4` package is built with the indexed file handler **disabled** —
every VSAM program fails with `compiler is not configured to support ORGANIZATION
INDEXED`. Use `gnucobol3` (Berkeley DB). Verify:

```bash
cobc --info | grep "indexed file handler"   # must print BDB, not disabled
```

CardDemo ships flat ASCII extracts but the programs declare `ORGANIZATION IS
INDEXED`. Indexed files are built at run time by generated loaders
(`tools/gen_loader.py`), driven from record length and key length in
`corpus/programs.yaml`.

Two z/OS-only modules are stubbed in `cobol/stubs/`: `COBDATFT` (HLASM date
formatter) and `CEE3ABD` (LE abend service). `COBDATFT.cbl` `COPY`s the real
`CODATECN` copybook from the vendored tree so the linkage layout cannot drift —
keep it that way.

## COBOL semantics that break naive translation

**Overpunch signs.** `PIC S9(10)V99 DISPLAY` stores the sign in the final byte.
`00000001940{` is `+194.00`; `{` is +0, `}` is −0, `A`–`I` are +1..+9, `J`–`R` are
−1..−9. Never parse these as plain strings or floats.

**COMP-3 packed decimal.** Two digits per byte, sign in the low nibble of the last
byte. `PIC S9(10)V99 COMP-3` occupies 7 bytes, not 12.

**Fixed-point arithmetic.** COBOL truncates to the target `PIC` scale. Always use
`decimal.Decimal` with explicit quantization in translations. A single float in the
arithmetic path will silently break exact-match tests.

**`REDEFINES` is an overlay, not a copy.** Same bytes, different view.

**`OCCURS` is 1-indexed.**

Whenever a differential test fails, check these five before suspecting the LLM.

## Layout

```
corpus/programs.yaml   registry: DD names, record layouts, keys, per-program status
corpus/golden/         committed reference output — the correctness baseline
cobol/stubs/           portable replacements for z/OS-only modules
cobol/loaders/         generated, gitignored
tools/gen_loader.py    emits a loader .cbl for a given reclen/keylen
tools/run_program.py   compile → load → run → capture/diff golden
src/cobol_modernizer/  parser, lineage, retrieval, generation, evals, api
vendor/carddemo/       AWS CardDemo shallow clone, gitignored, read-only
```

## Scope

Batch programs only — the `CB*` members. The `CO*` programs are CICS online
transactions (`EXEC CICS`) and need a preprocessor. They are out of scope for all
twelve weeks. If asked to make one work, push back before starting.

## Current state

Week 1. Green: `CBACT01C`, `CBCUS01C`, `CBACT02C`, `CBACT03C`, `CBACT04C`.
WIP: `CBTRN01C` (abends at end — output is stable and matches golden, but the
abend itself is unresolved).

`CBACT04C` needed three things, all now in place: it is compiled with `-m` and
reached through a generated driver (`tools/gen_driver.py`) because `cobc -x`
rejects `PROCEDURE DIVISION USING`; `XREFFILE` is built with its alternate key
so the BDB sidecar exists; and its `TRANSACT` output declares `volatile:` byte
ranges, because the program stamps the wall clock into `TRAN-ORIG-TS` and
`TRAN-PROC-TS`. Those 52 bytes per record are masked on both sides of the diff.
The other 298 are still compared byte for byte.

## Working style

I'm switching careers into AI engineering and I'm learning this codebase as I
build it, so:

- Explain the *why* behind a fix, not just the diff. One or two sentences.
- Prefer the smallest change that works over a rewrite.
- When there's a real design fork, name the options and the tradeoff and let me
  pick. Don't silently choose.
- Point out when I'm about to do something that will bite me in a later week.
- If I ask for something that contradicts a rule above, say so instead of complying.
