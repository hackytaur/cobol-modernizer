---
description: Register a CardDemo batch program and drive it to green
argument-hint: <PROGRAM> (e.g. CBACT04C)
allowed-tools: Bash(make:*), Bash(cobc:*), Bash(python3 tools/*), Bash(grep:*), Bash(sed:*), Bash(ls:*), Bash(wc:*), Read, Edit, Write
---

Get `$1` compiling and running under GnuCOBOL, then register it.

Work through this in order and report what you find at each step — do not jump
straight to editing files.

1. Read `vendor/carddemo/app/cbl/$1.cbl`. Report: what the program does in two
   sentences, and every `SELECT` with its `ASSIGN TO` name, `ORGANIZATION`,
   `RECORD KEY`, and any `ALTERNATE RECORD KEY`.

2. Confirm it is in scope. If it contains `EXEC CICS` or `EXEC SQL`, stop and say so.

3. List every `CALL 'name'` target. Check whether each exists in
   `vendor/carddemo/app/asm/` (assembler — needs a stub in `cobol/stubs/`) or in
   `app/cbl/` (COBOL — compile it as a module).

4. For each input file, derive record length and key length from the `FD`.
   Cross-check the record length against the ASCII extract:
   `filesize / linecount - 1`. If they disagree, say so and stop — a wrong
   record length produces silently corrupt data, not an error.

5. Add any new datasets and the program entry to `corpus/programs.yaml` with
   `status: wip`.

6. Run `make run PROG=$1`. Iterate on failures.

7. Only when the run is clean and the output looks plausible, flip `status: green`
   and run `make check` to confirm the golden output is stable across two runs.

Constraints: never edit anything under `vendor/`. Fixes go in `cobol/stubs/`,
`tools/`, or `corpus/programs.yaml`.
