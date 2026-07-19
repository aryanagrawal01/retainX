"""Unit-of-work transaction semantics (SQLite in-memory; PG parity in integration)."""

from __future__ import annotations

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from retainx.infrastructure.db.session import SqlAlchemyUnitOfWork, create_session_factory

_metadata = MetaData()
_notes = Table(
    "uow_notes",
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("body", String(50), nullable=False),
)


@pytest.fixture()
def engine() -> Engine:
    # StaticPool keeps one shared connection so the in-memory DB survives
    # across sessions within a test.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    _metadata.create_all(engine)
    yield engine
    engine.dispose()


def _count(engine: Engine) -> int:
    factory = create_session_factory(engine)
    with SqlAlchemyUnitOfWork(factory) as uow:
        return len(uow.session.execute(select(_notes)).all())


def test_commit_persists(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.execute(insert(_notes).values(body="kept"))
        uow.commit()
    assert _count(engine) == 1


def test_exit_without_commit_rolls_back(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.execute(insert(_notes).values(body="discarded"))
    assert _count(engine) == 0


def test_exception_rolls_back_and_propagates(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with pytest.raises(RuntimeError, match="boom"), SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.execute(insert(_notes).values(body="discarded"))
        raise RuntimeError("boom")
    assert _count(engine) == 0


def test_explicit_rollback(engine: Engine) -> None:
    factory = create_session_factory(engine)
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.execute(insert(_notes).values(body="discarded"))
        uow.rollback()
    assert _count(engine) == 0


def test_session_outside_context_raises(engine: Engine) -> None:
    uow = SqlAlchemyUnitOfWork(create_session_factory(engine))
    with pytest.raises(RuntimeError, match="outside"):
        _ = uow.session
