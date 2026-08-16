       IDENTIFICATION DIVISION.
       PROGRAM-ID. COBDATFT.
      *****************************************************************
      * Portable COBOL stand-in for the HLASM module app/asm/COBDATFT.
      * Converts between YYYY-MM-DD and YYYYMMDD.
      *   CODATECN-TYPE    '1' = input is YYYYMMDD
      *                    '2' = input is YYYY-MM-DD
      *   CODATECN-OUTTYPE '1' = output as YYYY-MM-DD
      *                    '2' = output as YYYYMMDD
      *****************************************************************
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-YYYY               PIC X(4).
       01  WS-MM                 PIC X(2).
       01  WS-DD                 PIC X(2).
       LINKAGE SECTION.
       COPY CODATECN.
       PROCEDURE DIVISION USING CODATECN-REC.
       MAIN-PARA.
           MOVE SPACES TO CODATECN-0UT-DATE
           MOVE SPACES TO CODATECN-ERROR-MSG

           EVALUATE CODATECN-TYPE
             WHEN '1'
               MOVE CODATECN-INP-DATE(1:4) TO WS-YYYY
               MOVE CODATECN-INP-DATE(5:2) TO WS-MM
               MOVE CODATECN-INP-DATE(7:2) TO WS-DD
             WHEN '2'
               MOVE CODATECN-INP-DATE(1:4) TO WS-YYYY
               MOVE CODATECN-INP-DATE(6:2) TO WS-MM
               MOVE CODATECN-INP-DATE(9:2) TO WS-DD
             WHEN OTHER
               MOVE 'INVALID INPUT TYPE' TO CODATECN-ERROR-MSG
               GOBACK
           END-EVALUATE

           EVALUATE CODATECN-OUTTYPE
             WHEN '1'
               STRING WS-YYYY '-' WS-MM '-' WS-DD
                 DELIMITED BY SIZE INTO CODATECN-0UT-DATE
             WHEN '2'
               STRING WS-YYYY WS-MM WS-DD
                 DELIMITED BY SIZE INTO CODATECN-0UT-DATE
             WHEN OTHER
               MOVE 'INVALID OUTPUT TYPE' TO CODATECN-ERROR-MSG
           END-EVALUATE

           GOBACK.
