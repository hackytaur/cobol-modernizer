"""Emit a driver .cbl that CALLs a batch program with a JCL-style PARM.

GnuCOBOL's -x refuses to build an executable from a program whose PROCEDURE
DIVISION has a USING clause -- there is no entry-point shim to bind command
line arguments to the LINKAGE SECTION. CardDemo programs launched by JCL as
`EXEC PGM=X,PARM='...'` declare exactly that, so they are compiled as modules
(-m) and reached through a generated driver instead.

The parm is laid out the way z/OS passes it: a binary halfword length followed
by the text. CBACT04C's LINKAGE SECTION reads

    01  EXTERNAL-PARMS.
        05  PARM-LENGTH         PIC S9(04) COMP.
        05  PARM-DATE           PIC X(10).

so a 10-character parm lines up field for field.

Usage:
    python tools/gen_driver.py CBACT04C 2022071800 out.cbl
"""

import argparse

TEMPLATE = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {driver}.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  EXTERNAL-PARMS.
           05  PARM-LENGTH         PIC S9(04) COMP.
           05  PARM-TEXT           PIC X({parmlen}).
       PROCEDURE DIVISION.
           MOVE {parmlen} TO PARM-LENGTH
           MOVE '{parm}' TO PARM-TEXT
           CALL '{prog}' USING EXTERNAL-PARMS
           STOP RUN.
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("prog")
    ap.add_argument("parm")
    ap.add_argument("out")
    args = ap.parse_args()

    if "'" in args.parm:
        raise SystemExit("parm may not contain a single quote")
    if not args.parm:
        raise SystemExit("parm may not be empty")

    src = TEMPLATE.format(
        driver=f"DRV{args.prog}",
        prog=args.prog,
        parm=args.parm,
        parmlen=len(args.parm),
    )
    open(args.out, "w").write(src)
    print(f"wrote {args.out} (calls {args.prog} with PARM='{args.parm}')")


main()
