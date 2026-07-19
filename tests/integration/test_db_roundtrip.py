"""M1 exit criterion: a domain round-trip against real PostgreSQL.

Covers the declarative base, timestamp mixin server defaults, session
factory, and unit-of-work semantics on the production database engine.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import String, Uuid, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, mapped_column

from retainx.domain.entities import Base, TimestampMixin
from retainx.infrastructure.db.session import SqlAlchemyUnitOfWork, create_session_factory

pytestmark = pytest.mark.integration


class RoundtripWidget(TimestampMixin, Base):
    """Test-only entity; the table exists only for the duration of the test."""

    __tablename__ = "m1_roundtrip_widgets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


@pytest.fixture()
def widget_table(db_engine: Engine) -> None:
    Base.metadata.create_all(db_engine, tables=[RoundtripWidget.__table__])
    yield
    Base.metadata.drop_all(db_engine, tables=[RoundtripWidget.__table__])


@pytest.fixture()
def factory(db_engine: Engine):  # noqa: ANN201
    return create_session_factory(db_engine)


@pytest.mark.usefixtures("widget_table")
def test_roundtrip_with_server_side_timestamps(factory) -> None:  # noqa: ANN001
    widget_id = uuid.uuid4()
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.add(RoundtripWidget(id=widget_id, name="m1"))
        uow.commit()

    with SqlAlchemyUnitOfWork(factory) as uow:
        loaded = uow.session.execute(
            select(RoundtripWidget).where(RoundtripWidget.id == widget_id)
        ).scalar_one()
        assert loaded.name == "m1"
        # TimestampMixin server defaults must be applied by PostgreSQL.
        assert loaded.created_at is not None
        assert loaded.created_at.tzinfo is not None
        assert loaded.updated_at is not None


@pytest.mark.usefixtures("widget_table")
def test_uncommitted_work_is_rolled_back(factory) -> None:  # noqa: ANN001
    widget_id = uuid.uuid4()
    with SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.add(RoundtripWidget(id=widget_id, name="discarded"))
        # no commit

    with SqlAlchemyUnitOfWork(factory) as uow:
        found = uow.session.execute(
            select(RoundtripWidget).where(RoundtripWidget.id == widget_id)
        ).scalar_one_or_none()
        assert found is None


@pytest.mark.usefixtures("widget_table")
def test_exception_inside_uow_persists_nothing(factory) -> None:  # noqa: ANN001
    widget_id = uuid.uuid4()
    with pytest.raises(RuntimeError, match="boom"), SqlAlchemyUnitOfWork(factory) as uow:
        uow.session.add(RoundtripWidget(id=widget_id, name="discarded"))
        raise RuntimeError("boom")

    with SqlAlchemyUnitOfWork(factory) as uow:
        found = uow.session.execute(
            select(RoundtripWidget).where(RoundtripWidget.id == widget_id)
        ).scalar_one_or_none()
        assert found is None
