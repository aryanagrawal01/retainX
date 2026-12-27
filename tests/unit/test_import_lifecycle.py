from __future__ import annotations

import pytest

from retainx.core.exceptions import InvalidStateTransitionError
from retainx.domain.enums import ImportJobStatus
from retainx.features.imports.lifecycle import IMPORT_JOB_MACHINE


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ImportJobStatus.PENDING, ImportJobStatus.VALIDATING),
        (ImportJobStatus.PENDING, ImportJobStatus.FAILED),
        (ImportJobStatus.VALIDATING, ImportJobStatus.IMPORTING),
        (ImportJobStatus.VALIDATING, ImportJobStatus.FAILED),
        (ImportJobStatus.IMPORTING, ImportJobStatus.COMPLETED),
        (ImportJobStatus.IMPORTING, ImportJobStatus.PARTIALLY_COMPLETED),
        (ImportJobStatus.IMPORTING, ImportJobStatus.FAILED),
    ],
)
def test_legal_transitions(current: ImportJobStatus, target: ImportJobStatus) -> None:
    IMPORT_JOB_MACHINE.validate(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (ImportJobStatus.PENDING, ImportJobStatus.IMPORTING),
        (ImportJobStatus.PENDING, ImportJobStatus.COMPLETED),
        (ImportJobStatus.VALIDATING, ImportJobStatus.COMPLETED),
        (ImportJobStatus.COMPLETED, ImportJobStatus.IMPORTING),
        (ImportJobStatus.FAILED, ImportJobStatus.VALIDATING),
    ],
)
def test_illegal_transitions(current: ImportJobStatus, target: ImportJobStatus) -> None:
    with pytest.raises(InvalidStateTransitionError):
        IMPORT_JOB_MACHINE.validate(current, target)


def test_terminal_states() -> None:
    assert IMPORT_JOB_MACHINE.terminal_states() == frozenset(
        {
            ImportJobStatus.COMPLETED,
            ImportJobStatus.PARTIALLY_COMPLETED,
            ImportJobStatus.FAILED,
        }
    )
