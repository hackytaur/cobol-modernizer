       IDENTIFICATION DIVISION.
       PROGRAM-ID. CEE3ABD.
      *****************************************************************
      * Portable stand-in for the z/OS Language Environment abend
      * service. CardDemo calls this on fatal error paths only.
      *****************************************************************
       DATA DIVISION.
       LINKAGE SECTION.
       01  LK-ABCODE             PIC S9(9) BINARY.
       01  LK-TIMING             PIC S9(9) BINARY.
       PROCEDURE DIVISION USING LK-ABCODE LK-TIMING.
       MAIN-PARA.
           DISPLAY 'CEE3ABD (stub): ABEND CODE=' LK-ABCODE
                   ' TIMING=' LK-TIMING
           MOVE 16 TO RETURN-CODE
           STOP RUN.
