"""Unit-of-work protocol the service layer depends on.

``SqlAlchemyUnitOfWork`` is the production implementation; unit tests supply
fakes. One unit of work == one transaction == one service use case.
"""

from __future__ import annotations

from collections.abc import Callable
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from sqlalchemy.orm import Session


class UnitOfWork(Protocol):
    @property
    def session(self) -> Session: ...

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def bind_org(self, org_id: UUID) -> None: ...


UnitOfWorkFactory = Callable[[], UnitOfWork]
