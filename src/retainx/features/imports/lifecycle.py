"""Import job state machine (FR-IMP-04).

    pending -> validating -> importing -> completed | partially_completed | failed

A job may fail from any non-terminal state (bad file, validation threshold
exceeded, or an unexpected error during import). Terminal states have no
outgoing transitions.
"""

from __future__ import annotations

from retainx.core.state_machine import StateMachine
from retainx.domain.enums import ImportJobStatus

IMPORT_JOB_MACHINE: StateMachine[ImportJobStatus] = StateMachine(
    "ImportJob",
    {
        ImportJobStatus.PENDING: {ImportJobStatus.VALIDATING, ImportJobStatus.FAILED},
        ImportJobStatus.VALIDATING: {ImportJobStatus.IMPORTING, ImportJobStatus.FAILED},
        ImportJobStatus.IMPORTING: {
            ImportJobStatus.COMPLETED,
            ImportJobStatus.PARTIALLY_COMPLETED,
            ImportJobStatus.FAILED,
        },
        ImportJobStatus.COMPLETED: set(),
        ImportJobStatus.PARTIALLY_COMPLETED: set(),
        ImportJobStatus.FAILED: set(),
    },
)
