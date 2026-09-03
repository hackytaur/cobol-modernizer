# Week 4 handoff notes

## Install

```bash
tar xzf ../week4-lineage.tar.gz
pip install "psycopg[binary]>=3.2"
pytest tests/test_jcl.py -q                    # 8 passed -- jcl.py is done
pytest tests/test_lineage.py -q -m db          # 5 failed -- that's the week
```

`jcl.py` is finished and tested. `graph.py` has two `NotImplementedError`
stubs. `schema.sql` is the Postgres DDL.

Postgres via Docker (you need it in Week 5 for pgvector anyway):

```bash
docker run -d --name cm-pg -p 5432:5432 \
  -e POSTGRES_PASSWORD=cobol -e POSTGRES_DB=lineage pgvector/pgvector:pg16
psql postgresql://postgres:cobol@localhost:5432/lineage \
  -f src/cobol_modernizer/lineage/schema.sql
```

Use the `pgvector/pgvector` image rather than plain `postgres` -- it is the
same server with the extension available, and it saves you rebuilding the
container next week.

Add a `pg` fixture in `tests/conftest.py` that opens a connection and rolls
back per test, and register the `db` marker in pyproject so `-m "not db"`
works in CI.

## Three things I verified

**1. DD names line up.** The COBOL `ASSIGN TO` name and the JCL DD name are
the join key for the whole graph, and they match exactly:

| Program | registry DDs | JCL DDs | delta |
|---|---|---|---|
| CBACT01C | 4 | 4 | - |
| CBCUS01C | 1 | 1 | - |
| CBACT02C | 1 | 1 | - |
| CBACT03C | 1 | 1 | - |
| CBACT04C | 5 | 6 | +XREFFIL1 |
| CBTRN01C | 6 | **0** | no JCL at all |

**2. `XREFFIL1` is the alternate index.** It points at
`AWS.M2.CARDDEMO.CARDXREF.VSAM.AIX.PATH`. That is the same fact as the
`ALTERNATE RECORD KEY` you handled in Week 1, recorded on the JCL side.
The graph should resolve it to the same dataset node as `XREFFILE`, not a
separate one -- otherwise every query about the cross-reference file returns
half the answer.

**3. `CBTRN01C` has no JCL.** Nothing in `app/jcl/` or `app/proc/` runs it.
Not a bug in the parser -- the member genuinely is not there. Finding
unscheduled or dead programs is a headline output of real modernization work,
so make the graph surface it rather than quietly skip it. There is a gate for
this (`test_orphan_program_detected`) and it is good blog-post material.

## Bonus: the layout calculator is now confirmed three ways

The JCL DCB for CBACT01C says `LRECL=107` and `LRECL=110`.

- JCL DCB: 107 / 110
- Week 3 copybook layout: 107 / 110
- Week 1 golden bytes (5350/50, 5500/50): 107 / 110

Three independent sources, no hand-typed expectations. If your layout code
ever drifts, all three disagree at once. That is what a real test suite feels
like, and it is worth saying out loud in Week 12.

## Order I'd do it in

1. **Nodes first, no edges.** programs + datasets from `ProgramAST.files`,
   fields from `RecordLayout`. Get the counts right before adding edges.
2. **Program-to-dataset edges** (READS/WRITES) from `ASSIGN TO` plus the
   COBOL `OPEN` mode. Cross-check against JCL `DISP`: `SHR`/`OLD` reads,
   `NEW`/`MOD` writes. Where they disagree, the COBOL wins -- JCL describes
   allocation, not intent.
3. **Jobs and DSNs** from `parse_jcl`. This is what turns "ACCTFILE" into
   "AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS".
4. **MOVES_TO edges** between field nodes, from `Paragraph.moves`. This is the
   week's real content -- everything above it you could approximate with grep.
5. **`field_lineage`** as a recursive CTE. Guard against cycles: COBOL
   cheerfully moves A to B in one paragraph and B to A in another.

Steps 1-3 turn 3 of the 5 gates green. Step 4 is where the week actually is.

## Watch out for

**Idempotency.** `build_graph` must be safe to run twice. The `UNIQUE`
constraint on `edges` gives you `ON CONFLICT DO NOTHING` for free -- use it
rather than truncating, so you can rebuild incrementally later.

**Don't over-model MOVE.** Group moves, reference modification
(`FIELD(1:4)`), and `CORRESPONDING` all exist. Handle elementary-to-elementary
first and record the rest as a lower-confidence edge. A graph with 80% of
edges and honest confidence beats one with 100% of edges you cannot trust.

**Keep the paragraph and line number on every edge.** Week 6 cites rules back
to source, and retrofitting provenance onto an edge table you already built is
miserable.

## The query that has to work by Friday

> Which programs write to `ACCT-CURR-BAL`, in which paragraph, and which
> physical dataset does the value land in?

If you can answer that end to end, the graph is real. If you cannot, it is a
pile of rows. Screenshot the answer -- it goes in the README.
