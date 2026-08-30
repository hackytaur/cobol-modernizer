"""Emit a loader .cbl that builds an indexed file from a flat ASCII extract.

The primary key is always assumed to start at offset 0. Alternate keys are
declared as offset:length pairs and become ALTERNATE RECORD KEY clauses --
without DUPLICATES, matching how CardDemo's FDs declare them. A duplicates
mismatch between the loader and the consuming program yields file status 39.

GnuCOBOL/BDB stores each alternate index in a sidecar file named <file>.1,
<file>.2, ... A program whose FD declares an alternate key that was never
built opens with status 35 (file not found), because the runtime reports the
missing sidecar rather than the missing index.

Declaring an alternate key is backward compatible: a program whose FD names
only the primary key reads a two-index file with identical results.

Usage:
    python tools/gen_loader.py LOADXREFF 50 16 out.cbl --alt 25:11
"""

import argparse
import sys

TEMPLATE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {prog}.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT FLAT-FILE ASSIGN TO FLATFILE
                  ORGANIZATION IS LINE SEQUENTIAL
                  FILE STATUS  IS FLAT-STATUS.
           SELECT IDX-FILE  ASSIGN TO IDXFILE
                  ORGANIZATION IS INDEXED
                  ACCESS MODE  IS RANDOM
                  RECORD KEY   IS IDX-KEY
{altsel}                  FILE STATUS  IS IDX-STATUS.
       DATA DIVISION.
       FILE SECTION.
       FD  FLAT-FILE.
       01  FLAT-REC              PIC X({reclen}).
       FD  IDX-FILE.
       01  IDX-REC.
{recfields}
       WORKING-STORAGE SECTION.
       01  FLAT-STATUS           PIC XX VALUE SPACES.
       01  IDX-STATUS            PIC XX VALUE SPACES.
       01  WS-EOF                PIC X  VALUE 'N'.
       01  WS-COUNT              PIC 9(9) COMP VALUE 0.
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT FLAT-FILE
           IF FLAT-STATUS NOT = '00'
              DISPLAY 'OPEN FLATFILE FAILED: ' FLAT-STATUS
              MOVE 12 TO RETURN-CODE
              STOP RUN
           END-IF
           OPEN OUTPUT IDX-FILE
           IF IDX-STATUS NOT = '00'
              DISPLAY 'OPEN IDXFILE FAILED: ' IDX-STATUS
              MOVE 12 TO RETURN-CODE
              STOP RUN
           END-IF
           PERFORM UNTIL WS-EOF = 'Y'
              READ FLAT-FILE
                 AT END MOVE 'Y' TO WS-EOF
                 NOT AT END
                    MOVE FLAT-REC TO IDX-REC
                    WRITE IDX-REC
                    IF IDX-STATUS NOT = '00'
                       DISPLAY 'WRITE FAILED ' IDX-STATUS
                               ' KEY=' IDX-KEY
                    ELSE
                       ADD 1 TO WS-COUNT
                    END-IF
              END-READ
           END-PERFORM
           CLOSE FLAT-FILE IDX-FILE
           DISPLAY '{prog}: RECORDS LOADED = ' WS-COUNT
           STOP RUN.
"""


def parse_alt(text: str) -> tuple[int, int]:
    try:
        offset, length = (int(part) for part in text.split(":", 1))
    except ValueError:
        raise SystemExit(f"--alt expects offset:length, got {text!r}") from None
    if offset < 0 or length < 1:
        raise SystemExit(f"--alt offset must be >= 0 and length >= 1, got {text!r}")
    return offset, length


def record_fields(reclen: int, keylen: int, alts: list[tuple[int, int]]) -> str:
    """Carve the record into key fields plus FILLER for everything between.

    Indexed keys must be elementary items subordinate to the record, so the
    layout is generated from byte offsets rather than copied from the FD.
    """
    regions = [(0, keylen, "IDX-KEY")]
    regions += [(off, ln, f"IDX-AKEY-{i}") for i, (off, ln) in enumerate(alts, 1)]
    regions.sort()

    lines, pos = [], 0
    for off, ln, name in regions:
        if off < pos:
            sys.exit(f"key {name} at offset {off} overlaps the field ending at {pos}")
        if off > pos:
            lines.append(f"           05 {'FILLER':<18} PIC X({off - pos}).")
        lines.append(f"           05 {name:<18} PIC X({ln}).")
        pos = off + ln
    if pos > reclen:
        sys.exit(f"key layout runs to {pos} bytes, past reclen {reclen}")
    if pos < reclen:
        lines.append(f"           05 {'IDX-DATA':<18} PIC X({reclen - pos}).")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prog")
    ap.add_argument("reclen", type=int)
    ap.add_argument("keylen", type=int)
    ap.add_argument("out")
    ap.add_argument(
        "--alt",
        action="append",
        default=[],
        metavar="OFFSET:LENGTH",
        help="alternate record key, repeatable; offset is 0-based",
    )
    args = ap.parse_args()

    alts = [parse_alt(a) for a in args.alt]
    altsel = "".join(
        f"                  ALTERNATE RECORD KEY IS IDX-AKEY-{i}\n" for i in range(1, len(alts) + 1)
    )
    src = TEMPLATE.format(
        prog=args.prog,
        reclen=args.reclen,
        altsel=altsel,
        recfields=record_fields(args.reclen, args.keylen, alts),
    )
    open(args.out, "w").write(src)
    note = f" alts={args.alt}" if args.alt else ""
    print(f"wrote {args.out} (reclen={args.reclen} keylen={args.keylen}{note})")


main()
