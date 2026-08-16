---
description: End-of-week checkpoint against the 12-week plan
allowed-tools: Bash(make check:*), Bash(make test:*), Bash(make lint:*), Bash(git log:*), Bash(git status:*), Read
---

Run `make check`, `make test`, and `make lint`. Read `corpus/programs.yaml` and the
status table in `README.md`. Skim `git log --oneline -30`.

Report:

1. **Green count** — how many programs run clean, which are wip and why.
2. **Drift** — anything failing `make check` that was passing before.
3. **Debt** — TODOs, stubs, or shortcuts that will block a later week. Say which week.
4. **Plan delta** — what the plan said this week should deliver vs. what exists.
5. **Next three actions**, most blocking first.

Then update the status table in `README.md` and the "Current state" section of
`CLAUDE.md` to match reality. Show me those diffs before writing them.

Be blunt about what isn't done. A checkpoint that overstates progress is worse
than no checkpoint.
