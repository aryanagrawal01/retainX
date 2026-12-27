from __future__ import annotations

from enum import StrEnum

import pytest

from retainx.core.exceptions import InvalidStateTransitionError
from retainx.core.state_machine import StateMachine


class _JobState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@pytest.fixture()
def machine() -> StateMachine[_JobState]:
    return StateMachine(
        "Job",
        {
            _JobState.PENDING: {_JobState.RUNNING, _JobState.FAILED},
            _JobState.RUNNING: {_JobState.COMPLETED, _JobState.FAILED},
            _JobState.COMPLETED: set(),
            _JobState.FAILED: set(),
        },
    )


def test_legal_transition(machine: StateMachine[_JobState]) -> None:
    assert machine.can_transition(_JobState.PENDING, _JobState.RUNNING)
    machine.validate(_JobState.PENDING, _JobState.RUNNING)  # must not raise


def test_illegal_transition_raises_with_context(machine: StateMachine[_JobState]) -> None:
    with pytest.raises(InvalidStateTransitionError) as excinfo:
        machine.validate(_JobState.COMPLETED, _JobState.RUNNING)
    assert excinfo.value.machine == "Job"
    assert excinfo.value.current == "completed"
    assert excinfo.value.requested == "running"


def test_skipping_states_is_illegal(machine: StateMachine[_JobState]) -> None:
    assert not machine.can_transition(_JobState.PENDING, _JobState.COMPLETED)


def test_self_transition_is_illegal_unless_declared(machine: StateMachine[_JobState]) -> None:
    assert not machine.can_transition(_JobState.RUNNING, _JobState.RUNNING)


def test_unknown_state_has_no_transitions(machine: StateMachine[_JobState]) -> None:
    # A state absent from the table is terminal by definition.
    assert not machine.can_transition(_JobState.FAILED, _JobState.PENDING)


def test_terminal_states(machine: StateMachine[_JobState]) -> None:
    assert machine.terminal_states() == frozenset({_JobState.COMPLETED, _JobState.FAILED})
