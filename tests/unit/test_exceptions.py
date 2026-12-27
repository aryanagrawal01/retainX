"""The exception hierarchy is a public contract (ARCHITECTURE.md section 13.5)."""

from __future__ import annotations

import pytest

from retainx.core import exceptions as exc


@pytest.mark.parametrize(
    ("child", "parent"),
    [
        (exc.InvalidCredentialsError, exc.AuthError),
        (exc.SessionExpiredError, exc.AuthError),
        (exc.AccountLockedError, exc.AuthError),
        (exc.AuthError, exc.RetainXError),
        (exc.PermissionDeniedError, exc.RetainXError),
        (exc.TenantIsolationError, exc.RetainXError),
        (exc.ValidationError, exc.RetainXError),
        (exc.NotFoundError, exc.RetainXError),
        (exc.InvalidStateTransitionError, exc.RetainXError),
        (exc.UnsupportedFileError, exc.DataImportError),
        (exc.ValidationThresholdExceededError, exc.DataImportError),
        (exc.DataImportError, exc.RetainXError),
        (exc.InsufficientDataError, exc.MLError),
        (exc.ModelQualityBelowFloorError, exc.MLError),
        (exc.NoProductionModelError, exc.MLError),
        (exc.MLError, exc.RetainXError),
        (exc.CopilotCannotAnswerError, exc.RetainXError),
        (exc.ConfigurationError, exc.RetainXError),
    ],
)
def test_hierarchy(child: type[Exception], parent: type[Exception]) -> None:
    assert issubclass(child, parent)


def test_permission_denied_carries_context() -> None:
    error = exc.PermissionDeniedError(action="campaign.approve", role="analyst")
    assert error.action == "campaign.approve"
    assert error.role == "analyst"
    assert "campaign.approve" in str(error)


def test_not_found_carries_entity() -> None:
    error = exc.NotFoundError(entity_type="Customer", entity_id="abc-123")
    assert error.entity_type == "Customer"
    assert "abc-123" in str(error)


def test_state_transition_error_message() -> None:
    error = exc.InvalidStateTransitionError("Campaign", current="draft", requested="active")
    assert "draft" in str(error)
    assert "active" in str(error)


def test_copilot_cannot_answer_carries_hint() -> None:
    error = exc.CopilotCannotAnswerError(question="what is love?", needed="a retention metric")
    assert error.needed == "a retention metric"


def test_validation_threshold_carries_counts() -> None:
    error = exc.ValidationThresholdExceededError(invalid_rows=90, total_rows=100)
    assert error.invalid_rows == 90
    assert error.total_rows == 100
