# COBOL Modernizer

LLM-assisted comprehension, data lineage, and translation of legacy COBOL — with
**differential verification** against the compiled original.

The point of the project is not "an LLM wrote some Python." The point is a number:
*what percentage of generated translations produce byte-identical output to the
COBOL they replaced, on the same input?* Everything here exists to make that
number measurable.

## Status

| Week | Milestone | State |
|------|-----------|-------|
| 1 | Toolchain + corpus runs locally, golden outputs captured | in progress |
| 2 | tree-sitter COBOL parser → `ProgramAST` | |
| 3 | Copybook resolution, byte offsets, PIC → type mapping | |
| 4 | Lineage graph in Postgres | |
| 5 | Hybrid retrieval, recall@5 measured | |
| 6 | Business rule extraction with structured outputs | |
| 7 | Translation engine + self-repair loop | |
| 8 | **Differential eval harness** | |
| 9 | Langfuse tracing, prompt versioning, cost | |
| 10 | FastAPI + UI | |
| 11 | Docker, deploy, prompt-injection defense | |
| 12 | README, blog post, demo | |

## Quick start

```bash
make setup     # GnuCOBOL (with ISAM) + python deps
make corpus    # vendor AWS CardDemo
make run-all   # compile + execute every registered program, record golden output
make check     # re-run and diff against golden — must stay clean
```

## Corpus status

Six batch programs from AWS CardDemo are registered in `corpus/programs.yaml`.

| Program | What it does | State |
|---------|--------------|-------|
| `CBACT01C` | Account master → flat, array, and variable-length extracts | green |
| `CBCUS01C` | Customer master sequential read | green |
| `CBACT02C` | Card master sequential read | green |
| `CBACT03C` | Card cross-reference sequential read | green |
| `CBTRN01C` | Daily transaction validation across five files | wip — abends at end |
| `CBACT04C` | Interest calculation (richest logic in the corpus) | wip — won't compile |

Only the `CB*` batch programs are in scope. The `CO*` programs are CICS
online transactions (`EXEC CICS`) and need a preprocessor — out of scope.

## Four things that will cost you a day if nobody tells you

**1. Ubuntu's `gnucobol4` package has the indexed file handler disabled.**
Every VSAM program in CardDemo fails with
`compiler is not configured to support ORGANIZATION INDEXED`.
`gnucobol3` is built against Berkeley DB and works:

```bash
sudo apt remove gnucobol4 && sudo apt install gnucobol3
cobc --info | grep "indexed file handler"     # must say BDB, not disabled
```

**2. CardDemo ships flat ASCII extracts, but the programs want indexed files.**
`app/data/ASCII/acctdata.txt` is 300-byte fixed records, one per line.
`CBACT01C` declares `ORGANIZATION IS INDEXED`. You have to build the indexed
file first. `tools/gen_loader.py` generates a loader COBOL program per dataset
from its record length and key length; `tools/run_program.py` runs it
automatically before each program.

**3. `CBACT01C` calls `COBDATFT`, which is HLASM assembler.**
It won't run off z/OS. `cobol/stubs/COBDATFT.cbl` is a portable COBOL
replacement — it reads the `CODATECN` copybook from the real source tree, so
the linkage layout can't drift. It converts `YYYY-MM-DD` ⟷ `YYYYMMDD`.
`CEE3ABD` (the LE abend service) is stubbed the same way.

**4. Numeric fields use trailing overpunch signs, not minus signs.**
`00000001940{` is `PIC S9(10)V99 DISPLAY` = `+194.00`. The `{` carries both the
final digit (0) and the sign (+). `}` is negative zero, `A`–`I` are +1..+9,
`J`–`R` are −1..−9. Any Python translation that treats these as strings or
floats will be wrong. This is the single most common source of translation
bugs and it's worth a paragraph in your Week 12 blog post.

## Layout

```
corpus/programs.yaml     # registry: DD names, record layouts, keys, status
corpus/golden/           # committed reference output — the Week 8 baseline
cobol/stubs/             # portable replacements for z/OS-only modules
cobol/loaders/           # generated (gitignored)
tools/gen_loader.py      # emits a loader .cbl for a given reclen/keylen
tools/run_program.py     # compile → load → run → capture/diff golden
src/cobol_modernizer/    # parser, lineage, retrieval, generation, evals, api
vendor/carddemo/         # AWS CardDemo, shallow clone (gitignored)
```

`corpus/golden/` is committed on purpose. Once Week 8 lands, a translation is
"correct" iff its output matches these bytes.

## Known open items

- `CBACT04C` has `PROCEDURE DIVISION USING` (it takes a JCL PARM), which GnuCOBOL
  refuses to compile with `-x`. Either compile it as a module and add a driver,
  or pass the parm differently.
- `XREFFILE` declares an `ALTERNATE RECORD KEY` in `CBACT04C`. `gen_loader.py`
  only builds the primary key, so `OPEN` returns file status 39. Teach the
  generator about alternate keys.
- `CBTRN01C` opens `TRANFILE` as INPUT, but the transaction master is produced
  by `CBTRN02C` and has no shipped extract. It currently reads `dailytran.txt`
  as a stand-in and abends at the end.

## Corpus license

AWS CardDemo is Apache-2.0, © Amazon.com, Inc. It is vendored, not redistributed.
