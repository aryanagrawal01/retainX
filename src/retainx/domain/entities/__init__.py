"""SQLAlchemy ORM entities, one module per aggregate.

Import every entity module here so ``Base.metadata`` is fully populated for
Alembic autogeneration and ``create_all`` in tests.
"""

from retainx.domain.entities.base import Base, TimestampMixin

__all__ = ["Base", "TimestampMixin"]
