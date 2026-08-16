import subprocess, sys, textwrap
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
                  FILE STATUS  IS IDX-STATUS.
       DATA DIVISION.
       FILE SECTION.
       FD  FLAT-FILE.
       01  FLAT-REC              PIC X({reclen}).
       FD  IDX-FILE.
       01  IDX-REC.
           05 IDX-KEY            PIC X({keylen}).
           05 IDX-DATA           PIC X({datalen}).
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
def main():
    prog, reclen, keylen, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    src = TEMPLATE.format(prog=prog, reclen=reclen, keylen=keylen, datalen=reclen-keylen)
    open(out, "w").write(src)
    print(f"wrote {out} (reclen={reclen} keylen={keylen})")
main()
