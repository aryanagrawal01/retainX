"""Structured logging contract: JSON in prod, console in dev, context binding."""

from __future__ import annotations

import io
import json

from retainx.domain.enums import Environment
from retainx.observability.logging import (
    bind_context,
    clear_context,
    configure_logging,
    get_logger,
)
from tests.conftest import SettingsFactory


def _capture(environment: Environment, log_level: str = "INFO") -> io.StringIO:
    stream = io.StringIO()
    settings = SettingsFactory.build(environment=environment, log_level=log_level)
    configure_logging(settings, stream=stream)
    return stream


def test_prod_logs_are_json_lines() -> None:
    stream = _capture(Environment.PROD)
    get_logger("test").info("scoring_run_finished", customers=1200)
    record = json.loads(stream.getvalue())
    assert record["event"] == "scoring_run_finished"
    assert record["customers"] == 1200
    assert record["level"] == "info"
    assert "timestamp" in record


def test_dev_logs_are_human_readable() -> None:
    stream = _capture(Environment.DEV)
    get_logger("test").info("container_initialized")
    assert "container_initialized" in stream.getvalue()


def test_log_level_filtering() -> None:
    stream = _capture(Environment.PROD, log_level="WARNING")
    logger = get_logger("test")
    logger.info("should_be_dropped")
    logger.warning("should_be_kept")
    output = stream.getvalue()
    assert "should_be_dropped" not in output
    assert "should_be_kept" in output


def test_bound_context_is_inherited_and_clearable() -> None:
    stream = _capture(Environment.PROD)
    try:
        bind_context(request_id="req-1", org_id="11111111-1111-1111-1111-111111111111")
        get_logger("test").info("with_context")
    finally:
        clear_context()
    get_logger("test").info("without_context")

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert lines[0]["request_id"] == "req-1"
    assert lines[0]["org_id"] == "11111111-1111-1111-1111-111111111111"
    assert "request_id" not in lines[1]
