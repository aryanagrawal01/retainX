#!/bin/sh
# Container startup: wait for DB -> apply migrations -> launch Streamlit.
set -eu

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

echo "retainx: applying migrations..."
alembic upgrade head

echo "retainx: starting application..."
exec streamlit run ui/Home.py \
    --server.address 0.0.0.0 \
    --server.port 8501 \
    --server.headless true \
    --browser.gatherUsageStats false
