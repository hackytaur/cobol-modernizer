-- Lineage graph. Nodes are programs, datasets, and fields; edges are the
-- relationships between them. Deliberately a single edge table rather than one
-- per relationship: the interesting queries are recursive traversals, and a
-- uniform edge shape keeps the recursive CTE simple.
--
-- Requires PostgreSQL 15 or later (for UNIQUE NULLS NOT DISTINCT -- see the
-- comment on edges_unique below).

CREATE TABLE IF NOT EXISTS programs (
    id            SERIAL PRIMARY KEY,
    name          TEXT UNIQUE NOT NULL,
    source_file   TEXT NOT NULL,
    description   TEXT,
    parse_clean   BOOLEAN NOT NULL DEFAULT FALSE,
    paragraph_cnt INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS datasets (
    id            SERIAL PRIMARY KEY,
    dd_name       TEXT NOT NULL,          -- ASSIGN TO / JCL DD name
    dsn           TEXT,                   -- physical dataset, from JCL
    organization  TEXT,                   -- indexed | sequential | ...
    lrecl         INTEGER,
    recfm         TEXT,
    is_alt_index  BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT datasets_unique UNIQUE NULLS NOT DISTINCT (dd_name, dsn)
);

CREATE TABLE IF NOT EXISTS fields (
    id            SERIAL PRIMARY KEY,
    dataset_id    INTEGER REFERENCES datasets(id) ON DELETE CASCADE,
    copybook      TEXT,
    name          TEXT NOT NULL,
    level         INTEGER NOT NULL,
    byte_offset   INTEGER NOT NULL,
    byte_length   INTEGER NOT NULL,
    picture       TEXT,
    usage         TEXT,
    python_type   TEXT,
    CONSTRAINT fields_unique UNIQUE NULLS NOT DISTINCT (dataset_id, name)
);

CREATE TABLE IF NOT EXISTS jobs (
    id            SERIAL PRIMARY KEY,
    name          TEXT UNIQUE NOT NULL,
    source_file   TEXT NOT NULL
);

-- edge_type is constrained rather than free text so a typo becomes an error
-- instead of a node that silently never matches a query.
CREATE TABLE IF NOT EXISTS edges (
    id            SERIAL PRIMARY KEY,
    source_kind   TEXT NOT NULL CHECK (source_kind IN ('program','dataset','field','job')),
    source_id     INTEGER NOT NULL,
    target_kind   TEXT NOT NULL CHECK (target_kind IN ('program','dataset','field','job')),
    target_id     INTEGER NOT NULL,
    edge_type     TEXT NOT NULL CHECK (edge_type IN (
                      'READS','WRITES','CALLS','PERFORMS',
                      'MOVES_TO','COMPUTES_FROM','RUNS','DEFINED_BY'
                  )),
    paragraph     TEXT,                   -- where in the program, for citations
    source_line   INTEGER,

    -- NULLS NOT DISTINCT is load-bearing. `paragraph` and `source_line` are
    -- nullable, and under the SQL default two rows whose only difference is a
    -- NULL in those columns are considered DISTINCT -- so a plain UNIQUE lets
    -- duplicate program-level edges through and ON CONFLICT DO NOTHING never
    -- fires. Verified: with plain UNIQUE, inserting the same NULL-paragraph
    -- edge twice yields 2 rows; with NULLS NOT DISTINCT it yields 1.
    CONSTRAINT edges_unique UNIQUE NULLS NOT DISTINCT
        (source_kind, source_id, target_kind, target_id, edge_type, paragraph, source_line)
);

CREATE INDEX IF NOT EXISTS idx_edges_source ON edges (source_kind, source_id, edge_type);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges (target_kind, target_id, edge_type);
CREATE INDEX IF NOT EXISTS idx_fields_name  ON fields (name);
