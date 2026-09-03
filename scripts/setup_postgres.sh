#!/usr/bin/env bash
# Install and configure PostgreSQL + pgvector natively in WSL Ubuntu.
# No container runtime required. Docker is only needed in Week 11.
#
# Ubuntu 26.04 ships PostgreSQL 18 and has no postgresql-16 in the archive, so
# the major version is discovered rather than hardcoded. Anything >= 15 works:
# schema.sql needs UNIQUE NULLS NOT DISTINCT, which landed in PostgreSQL 15.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCHEMA="$REPO/src/cobol_modernizer/lineage/schema.sql"
[ -f "$SCHEMA" ] || { echo "schema not found: $SCHEMA" >&2; exit 1; }

sudo apt-get update

PGVER="$(apt-cache search --names-only '^postgresql-[0-9]+$' \
         | grep -oP 'postgresql-\K[0-9]+' | sort -n | tail -1)"
[ -n "$PGVER" ] || { echo "no postgresql server package found in apt" >&2; exit 1; }
if [ "$PGVER" -lt 15 ]; then
    echo "PostgreSQL $PGVER is too old: schema.sql needs NULLS NOT DISTINCT (15+)" >&2
    exit 1
fi
echo "installing PostgreSQL $PGVER"

sudo apt-get install -y \
    "postgresql-$PGVER" "postgresql-$PGVER-pgvector" "postgresql-client-$PGVER"

# pg_ctlcluster works whether or not systemd is supervising PID 1.
sudo pg_ctlcluster "$PGVER" main start || true

sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='cobol'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE USER cobol WITH PASSWORD 'cobol' CREATEDB;"

sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='lineage'" | grep -q 1 || \
  sudo -u postgres createdb -O cobol lineage

sudo -u postgres psql -d lineage -c "CREATE EXTENSION IF NOT EXISTS vector;"

PGPASSWORD=cobol psql -h localhost -U cobol -d lineage -f "$SCHEMA"

echo
PGPASSWORD=cobol psql -h localhost -U cobol -d lineage \
  -tc "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1"
echo "DATABASE_URL=postgresql://cobol:cobol@localhost:5432/lineage"
