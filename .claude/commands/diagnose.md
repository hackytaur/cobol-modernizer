---
description: Diagnose a failing COBOL run without touching the golden baseline
argument-hint: <PROGRAM>
allowed-tools: Bash(make run:*), Bash(cobc:*), Bash(cat:*), Bash(head:*), Bash(tail:*), Bash(xxd:*), Bash(grep:*), Read
---

Diagnose why `$1` is failing. Investigate first, propose second, edit only when I agree.

- Read `build/out/$1/stdout.txt` and `stderr.txt`.
- If a COBOL file status code appears, state what it means. Common ones:
  35 = file not found on OPEN INPUT; 37 = open mode incompatible with organization;
  39 = file attribute mismatch (record length or key structure disagrees with the
  FD — usually a missing alternate key); 23 = record not found; 46 = read past EOF.
- If it abends via `CEE3ABD`, trace back to the paragraph that called it and
  identify the condition that got there.
- If output is produced but looks wrong, dump the first record with
  `xxd | head` and check it against the FD byte by byte. Suspect overpunch signs
  and COMP-3 before suspecting logic.

Then give me: the root cause in one paragraph, the smallest fix, and anything this
implies for the Week 7 translation of the same program.

Do not run `make run-all`. Do not modify `corpus/golden/`.
