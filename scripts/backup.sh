#!/bin/sh
# Back up the RetainX database to a timestamped pg_dump custom-format archive
# (NFR-20). Custom format (-Fc) is compressed and restorable selectively or
# whole via pg_restore, and is portable across the same major Postgres version.
#
# Usage: DATABASE_URL=postgresql+psycopg://user:pass@host:port/db scripts/backup.sh [output_dir]
set -eu

: "${DATABASE_URL:?DATABASE_URL must be set (see .env.example)}"
OUTPUT_DIR="${1:-backups}"

# pg_dump/pg_restore speak libpq URLs; strip SQLAlchemy's "+psycopg" driver
# suffix from the dialect (postgresql+psycopg://... -> postgresql://...).
PG_URL=$(echo "$DATABASE_URL" | sed -E 's#^postgresql\+[a-zA-Z0-9]+://#postgresql://#')

mkdir -p "$OUTPUT_DIR"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DEST="$OUTPUT_DIR/retainx_${STAMP}.dump"

echo "retainx: backing up to $DEST ..."
pg_dump -Fc --no-owner --no-privileges -f "$DEST" "$PG_URL"
echo "retainx: backup complete ($(du -h "$DEST" | cut -f1))"
