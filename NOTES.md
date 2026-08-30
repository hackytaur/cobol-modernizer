# Week 3 handoff notes

## Install

```bash
tar xzf ../week3-layout.tar.gz
pytest tests/test_pic.py -q      # 21 passed  -- pic.py is done
pytest tests/test_layout.py -q   # 10 failed  -- that's the week
```

`pic.py` is finished and tested. `layout.py` is a contract with two
`NotImplementedError` stubs: `resolve_copybook` and `expand_copy`.

## Four things I verified so you don't have to guess

**1. The grammar cannot parse a copybook standalone.**
A `.cpy` has no IDENTIFICATION DIVISION, so tree-sitter treats the whole thing
as garbage -- one ERROR node and 14 bogus `comment_entry`s. Splice it into a
synthetic program shell first. `DATA_SHELL` in layout.py does this, and takes
copybooks from unparseable to **26/29 clean**.

**2. Copybooks come in two flavours.**
The 3 that still fail (`CSSETATY`, `CSSTRPFY`, `CSUTLDPY`) are PROCEDURE
DIVISION copybooks -- paragraphs and statements, not data items. They need
`PROCEDURE_SHELL` instead. Detect the flavour before choosing a shell;
guessing wrong produces confident nonsense.

**3. A data item is not a line.**
In CBACT01C:

```
          05  OUT-ACCT-CURR-CYC-DEBIT    PIC S9(10)V99
                                         USAGE IS COMP-3.
```

The `USAGE` clause is on the *next physical line*. An item runs until its
terminating period, however many lines that takes. A line-based sweep sizes
this field at 12 bytes instead of 7, and the record comes out 112 instead of
107. Nothing errors -- you just get silently wrong offsets. Assemble logical
items first, then parse them.

**4. `CODATECN.cpy` has CRLF line endings.** The only one in the corpus. A
stray `\r` at the end of every token will produce baffling failures. Strip it
in the reader, not at the call site.

## The tests validate themselves

I deliberately avoided hand-written expected values. Every gate is anchored to
an artifact that already exists:

| Gate | Ground truth |
|---|---|
| 7 record layouts | registered record lengths from `corpus/programs.yaml` |
| offsets contiguous | must sum to the same total |
| first record decodes | `acctdata.txt` record 1 = account 1, balance +194.00 |
| COMP-3 sizing | `corpus/golden/CBACT01C/OUTFILE` = 5350 bytes / 50 = **107** |
| OCCURS handling | `corpus/golden/CBACT01C/ARRYFILE` = 5500 / 50 = **110** |
| REDEFINES overlays | offsets must coincide with the base field |

The 107 and 110 are the good ones. They come from bytes GnuCOBOL actually
wrote in Week 1, so if your layout calculator is wrong, real output disagrees
with it. That is exactly the shape of the Week 8 harness, at small scale.

Arithmetic worth checking by hand once:
- OUTFILE: `11+1+12+12+12+10+10+10+12+7+10 = 107` (the 7 is the COMP-3 field)
- ARRYFILE: `11 + 5*(12+7) + 4 = 110`

## Sizing rules encoded in pic.py

- `V` is an implied decimal point -- **no byte**. Scale is metadata.
- `S` is an overpunch sign folded into the last digit -- **no byte**, unless
  `SIGN IS SEPARATE`. CardDemo never uses it.
- `P` is a scaling position outside the stored digits -- no byte.
- COMP-3: `(digits // 2) + 1`. `S9(10)V99` = 12 digits = **7 bytes**.
- COMP/BINARY: sized by digit count, not digits. 1-4 -> 2, 5-9 -> 4, 10-18 -> 8.

`decode_overpunch` / `encode_overpunch` round-trip. Week 8's synthetic data
generator needs the encoder, so it is written now rather than later.

## Where OCCURS and REDEFINES actually appear

- OCCURS: `COADM02Y`, `COMEN02Y`, `CVEXPORT`, and CBACT01C's ARRYFILE FD
- REDEFINES: `COADM02Y`, `CODATECN`, `COMEN02Y`, `CSDAT01Y`, `CSUTLDWY`,
  `CVCRD01Y`, `CVEXPORT`
- COMP-3: `CVEXPORT`, and CBACT01C's OUTFILE/ARRYFILE FDs

None of the seven *record* copybooks use them, which is why a naive flat sum
gets 300/500/150/50/50/50/350 right. Do not let that fool you -- the FDs in
the programs do use them, and Week 7 translates those.

## Order I'd do it in

1. Logical item assembly (multi-line -> one item). Everything rests on this.
2. Level tree + offsets, no OCCURS/REDEFINES. Gets you the 7 record layouts.
3. OCCURS: multiplies group length.
4. REDEFINES: resets the cursor to the base field's offset.
5. `expand_copy` with REPLACING last -- CardDemo barely uses REPLACING, so it
   is the lowest-value piece despite being the most fiddly.

Steps 1-2 turn 7 of the 10 failing gates green. Do not start step 5 until then.
