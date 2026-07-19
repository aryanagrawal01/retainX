"""SQLAlchemy engine construction from validated settings."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from retainx.config.settings import Settings


def create_db_engine(settings: Settings) -> Engine:
    """Build the process-wide engine.

    ``pool_pre_ping`` transparently replaces connections dropped by the
    database or network, which matters for long-lived Streamlit processes.
    """
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )
