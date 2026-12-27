"""Structured logging via structlog.

JSON lines in prod/test, pretty console rendering in dev. Request/job context
(request_id, org_id, user_id, job_id, ...) is bound once via contextvars and
inherited by every subsequent log line (ARCHITECTURE.md section 23).
"""

from __future__ import annotations

import logging
import sys
from typing import Any, TextIO

import structlog
from structlog.typing import FilteringBoundLogger, Processor

from retainx.config.settings import Settings
from retainx.domain.enums import Environment


def _build_processors(environment: Environment) -> list[Processor]:
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]
    if environment is Environment.DEV:
        processors.append(structlog.dev.ConsoleRenderer())
    else:
        processors.append(structlog.processors.JSONRenderer())
    return processors


def configure_logging(settings: Settings, stream: TextIO | None = None) -> None:
    """Configure structlog for this process. Safe to call more than once.

    Args:
        settings: Validated application settings (log level, environment).
        stream: Output stream override, used by tests; defaults to stdout.
    """
    level = getattr(logging, settings.log_level)
    structlog.configure(
        processors=_build_processors(settings.environment),
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str) -> FilteringBoundLogger:
    """Named logger; call after ``configure_logging``."""
    logger: FilteringBoundLogger = structlog.get_logger(name)
    return logger


def bind_context(**values: Any) -> None:
    """Bind key/value pairs to all log lines on the current context.

    Never pass secrets or PII — identifiers must be UUIDs only
    (ARCHITECTURE.md section 23).
    """
    structlog.contextvars.bind_contextvars(**values)


def clear_context() -> None:
    """Clear all context-bound values (end of request or job)."""
    structlog.contextvars.clear_contextvars()
