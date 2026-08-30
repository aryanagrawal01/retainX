#!/bin/sh
# Container startup: wait for DB -> apply migrations -> launch one process.
#
# The same image serves two roles, selected by RETAINX_PROCESS:
#   ui  (default) - the Streamlit application
#   api           - the HTTP adapter (src/retainx/api)
# A host exposes a single port, so each role runs as its own service bound to
# $PORT. Defaulting to "ui" keeps existing single-service deployments working.
set -eu

# Managed Postgres providers (Render, Heroku, Railway, ...) commonly hand out
# a bare postgresql:// or postgres:// URL; normalize to the psycopg3 driver
# dialect this app's engine requires, so operators never have to hand-edit a
# provider-supplied connection string.
case "${DATABASE_URL:-}" in
    postgresql://*) DATABASE_URL="postgresql+psycopg://${DATABASE_URL#postgresql://}" ;;
    postgres://*) DATABASE_URL="postgresql+psycopg://${DATABASE_URL#postgres://}" ;;
esac
export DATABASE_URL

echo "retainx: waiting for database..."
python - <<'PY'
import sys
import time

from retainx.config.settings import load_settings
from retainx.infrastructure.db.engine import create_db_engine
from retainx.observability.health import check_database

settings = load_settings()
engine = create_db_engine(settings)
try:
    for attempt in range(30):
        if check_database(engine).ok:
            sys.exit(0)
        time.sleep(2)
finally:
    engine.dispose()
sys.exit("retainx: database not reachable after 60s")
PY

# Both roles run this. Alembic serializes on the alembic_version row, so a
# concurrent deploy of the two services resolves to one migrating and the
# other seeing head and moving on.
echo "retainx: applying migrations..."
alembic upgrade head

case "${RETAINX_PROCESS:-ui}" in
    api)
        echo "retainx: starting HTTP API..."
        exec uvicorn retainx.api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
        ;;
    ui)
        echo "retainx: starting Streamlit UI..."
        exec streamlit run ui/Home.py \
            --server.address 0.0.0.0 \
            --server.port "${PORT:-8501}" \
            --server.headless true \
            --browser.gatherUsageStats false
        ;;
    *)
        echo "retainx: unknown RETAINX_PROCESS '${RETAINX_PROCESS}' (expected ui or api)" >&2
        exit 1
        ;;
esac
