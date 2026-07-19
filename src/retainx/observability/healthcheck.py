"""Container healthcheck CLI: ``python -m retainx.observability.healthcheck``.

Exit code 0 when ready, 1 otherwise. Prints one JSON line so container logs
show why a health probe failed.
"""

from __future__ import annotations

import json
import sys

from retainx.config.settings import load_settings
from retainx.core.exceptions import ConfigurationError
from retainx.infrastructure.db.engine import create_db_engine
from retainx.observability.health import readiness


def main() -> int:
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    engine = create_db_engine(settings)
    try:
        report = readiness(engine, settings.alembic_ini)
    finally:
        engine.dispose()
    print(
        json.dumps(
            {
                "ok": report.ok,
                "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in report.checks],
            }
        )
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
