"""Generic status-transition helper.

Every aggregate with a lifecycle (import jobs, campaigns, models,
recommendations) declares its legal transitions once with this class —
state-transition logic exists nowhere else (ARCHITECTURE.md section 11.4).
"""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from enum import Enum
from typing import Generic, TypeVar

from retainx.core.exceptions import InvalidStateTransitionError

S = TypeVar("S", bound=Enum)


class StateMachine(Generic[S]):
    """Declarative transition table over an enum of states."""

    def __init__(self, name: str, transitions: Mapping[S, AbstractSet[S]]) -> None:
        """Args:
        name: Human-readable machine name used in error messages.
        transitions: For each state, the set of states it may move to.
            Terminal states map to an empty set.
        """
        self._name = name
        self._transitions: dict[S, frozenset[S]] = {
            state: frozenset(targets) for state, targets in transitions.items()
        }

    @property
    def name(self) -> str:
        return self._name

    def can_transition(self, current: S, requested: S) -> bool:
        """Return True when ``current -> requested`` is a declared transition."""
        return requested in self._transitions.get(current, frozenset())

    def validate(self, current: S, requested: S) -> None:
        """Raise ``InvalidStateTransitionError`` when the move is illegal."""
        if not self.can_transition(current, requested):
            raise InvalidStateTransitionError(
                machine=self._name, current=str(current.value), requested=str(requested.value)
            )

    def terminal_states(self) -> frozenset[S]:
        """States with no outgoing transitions."""
        return frozenset(s for s, targets in self._transitions.items() if not targets)
