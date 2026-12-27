"""The fixed vocabulary of operational metrics the System Health panel
counts (ARCHITECTURE.md section 24). Values are persisted in
``metric_events.metric_name``; never rename casually."""

from __future__ import annotations

from enum import StrEnum


class MetricName(StrEnum):
    LOGIN = "login"
    IMPORT_COMPLETED = "import_completed"
    IMPORT_FAILED = "import_failed"
    SCORING_RUN = "scoring_run"
    PREDICTION_LATENCY_MS = "prediction_latency_ms"
    COPILOT_ANSWERED = "copilot_answered"
    COPILOT_CANNOT_ANSWER = "copilot_cannot_answer"
    RULE_BLOCK = "rule_block"
