"""Session factory and unit of work.

One ``UnitOfWork`` per service use case: commit on success, rollback on any
exception (ARCHITECTURE.md section 13.4).
"""

from __future__ import annotations

from types import TracebackType
from typing import Self
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Sessions are not autoflushed; writes become visible at commit."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class SqlAlchemyUnitOfWork:
    """Context manager owning exactly one transaction.

    Usage::

        with SqlAlchemyUnitOfWork(session_factory) as uow:
            uow.session.add(entity)
            uow.commit()

    Leaving the block without ``commit()`` — including via an exception —
    rolls the transaction back, so partial writes can never leak.
    """

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._session: Session | None = None
        self._committed = False

    @property
    def session(self) -> Session:
        if self._session is None:
            raise RuntimeError("UnitOfWork used outside its context block")
        return self._session

    def __enter__(self) -> Self:
        self._session = self._session_factory()
        self._committed = False
        return self

    def bind_org(self, org_id: UUID) -> None:
        """Set the transaction-local tenant GUC — RLS isolation layer 3.

        ``set_config(..., is_local=true)`` scopes the value to the current
        transaction, so it can never leak across pooled connections. Business
        tables gain policies keyed to ``app.current_org`` from M3 onward;
        identity tables are exempt by design (pre-auth access, ADR-0003).
        PostgreSQL only; a no-op on other dialects (SQLite unit tests).
        """
        bind = self.session.get_bind()
        if bind.dialect.name == "postgresql":
            self.session.execute(select(func.set_config("app.current_org", str(org_id), True)))

    def commit(self) -> None:
        self.session.commit()
        self._committed = True

    def rollback(self) -> None:
        self.session.rollback()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is not None or not self._committed:
                self.session.rollback()
        finally:
            self.session.close()
            self._session = None
