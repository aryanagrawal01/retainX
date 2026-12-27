#!/bin/sh
# Restore a RetainX database from a pg_dump custom-format archive (NFR-20).
# DESTRUCTIVE: drops and recreates every object in the target database before
# loading the archive. Never point this at a database you have not deliberately
# chosen to overwrite; restore into a fresh/scratch database to verify a
# backup, and only point it at a real environment during an actual incident.
#
# Usage: DATABASE_URL=postgresql+psycopg://user:pass@host:port/db scripts/restore.sh <dump_file>
set -eu

: "${DATABASE_URL:?DATABASE_URL must be set (see .env.example)}"
DUMP_FILE="${1:?Usage: restore.sh <dump_file>}"

if [ ! -f "$DUMP_FILE" ]; then
    echo "retainx: dump file not found: $DUMP_FILE" >&2
    exit 1
fi

PG_URL=$(echo "$DATABASE_URL" | sed -E 's#^postgresql\+[a-zA-Z0-9]+://#postgresql://#')

echo "retainx: restoring $DUMP_FILE into $(echo "$PG_URL" | sed -E 's#://[^@]*@#://***@#') ..."
pg_restore --clean --if-exists --no-owner --no-privileges -d "$PG_URL" "$DUMP_FILE"
echo "retainx: restore complete. Run 'alembic upgrade head' to confirm the schema is current."
