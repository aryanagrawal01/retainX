"""Typed exception hierarchy for RetainX.

Every error raised by the service layer is (a subclass of) ``RetainXError``.
The UI maps exception types to user-facing messages in one central handler;
stack traces never reach the browser (ARCHITECTURE.md section 13.5).
"""

from __future__ import annotations


class RetainXError(Exception):
    """Base class for all RetainX application errors."""


# --- Authentication ---------------------------------------------------------


class AuthError(RetainXError):
    """Base class for authentication failures."""


class InvalidCredentialsError(AuthError):
    """Email/password combination did not match an active account."""


class SessionExpiredError(AuthError):
    """Session passed its idle or absolute expiry, or was revoked."""


class AccountLockedError(AuthError):
    """Account is temporarily locked after repeated failed logins (FR-AUTH-04)."""

    def __init__(self, locked_until_iso: str) -> None:
        super().__init__(f"Account locked until {locked_until_iso}")
        self.locked_until_iso = locked_until_iso


# --- Authorization & tenancy ------------------------------------------------


class PermissionDeniedError(RetainXError):
    """Caller's role does not permit the attempted action (FR-RBAC-03)."""

    def __init__(self, action: str, role: str) -> None:
        super().__init__(f"Role '{role}' is not permitted to perform '{action}'")
        self.action = action
        self.role = role


class TenantIsolationError(RetainXError):
    """A cross-organization access attempt was detected.

    Always audit-logged with severity ``security`` (ARCHITECTURE.md section 18).
    """


# --- Domain -----------------------------------------------------------------


class ValidationError(RetainXError):
    """Domain-level invariant violation (beyond Pydantic schema shape)."""


class NotFoundError(RetainXError):
    """Requested entity does not exist within the caller's organization."""

    def __init__(self, entity_type: str, entity_id: str) -> None:
        super().__init__(f"{entity_type} '{entity_id}' not found")
        self.entity_type = entity_type
        self.entity_id = entity_id


class InvalidStateTransitionError(RetainXError):
    """An aggregate was asked to move between states its lifecycle forbids."""

    def __init__(self, machine: str, current: str, requested: str) -> None:
        super().__init__(f"{machine}: illegal transition {current!r} -> {requested!r}")
        self.machine = machine
        self.current = current
        self.requested = requested


# --- Data import ------------------------------------------------------------


class DataImportError(RetainXError):
    """Base class for customer-data import failures (FR-IMP)."""


class UnsupportedFileError(DataImportError):
    """Uploaded file failed the extension/MIME/size whitelist (FR-IMP-01)."""


class ValidationThresholdExceededError(DataImportError):
    """Too many invalid rows; the import job is failed and nothing persisted."""

    def __init__(self, invalid_rows: int, total_rows: int) -> None:
        super().__init__(f"Import rejected: {invalid_rows}/{total_rows} rows invalid")
        self.invalid_rows = invalid_rows
        self.total_rows = total_rows


# --- Machine learning -------------------------------------------------------


class MLError(RetainXError):
    """Base class for ML pipeline failures."""


class InsufficientDataError(MLError):
    """Training data is below the minimum viable sample size (section 15.4)."""


class ModelQualityBelowFloorError(MLError):
    """Trained model failed the evaluation quality gate; it stays in staging."""


class NoProductionModelError(MLError):
    """No production model exists; callers should use the heuristic fallback."""


class IncompatibleFeatureSetError(MLError):
    """A customer's latest feature snapshot uses a feature-set version the
    production model was not trained on, so it cannot be scored."""


# --- Copilot ----------------------------------------------------------------


class CopilotCannotAnswerError(RetainXError):
    """The question maps to no registered intent/metric (FR-COP-03).

    Carries a human-readable hint describing what data would be needed,
    so the UI can render an honest, actionable response.
    """

    def __init__(self, question: str, needed: str) -> None:
        super().__init__(f"Cannot answer from available data: {question!r}")
        self.question = question
        self.needed = needed


# --- Configuration ----------------------------------------------------------


class ConfigurationError(RetainXError):
    """Application configuration is missing or invalid; raised at boot."""
