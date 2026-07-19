"""Org-scoped repository base — isolation layer 2 (ARCHITECTURE.md section 14.2).

Subclasses build every query on top of :meth:`_scoped`, which appends
``WHERE org_id = :org_id`` unconditionally. There is deliberately no way to
obtain an unscoped selectable from this base.
"""

from __future__ import annotations

from typing import Generic, TypeVar
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities.base import OrgScopedMixin

TEntity = TypeVar("TEntity", bound=OrgScopedMixin)


class OrgScopedRepository(Generic[TEntity]):
    def __init__(self, session: Session, entity: type[TEntity]) -> None:
        self._session: Session = session
        self._entity: type[TEntity] = entity

    def _scoped(self, org_id: UUID) -> Select[tuple[TEntity]]:
        """The only permitted starting point for queries on this aggregate."""
        return select(self._entity).where(self._entity.org_id == org_id)

    def _paginate(self, stmt: Select[tuple[TEntity]], page: PageRequest) -> Page[TEntity]:
        total = self._session.execute(
            select(func.count()).select_from(stmt.order_by(None).subquery())
        ).scalar_one()
        items = (
            self._session.execute(stmt.offset(page.offset).limit(page.page_size)).scalars().all()
        )
        return Page.build(items=list(items), total=total, request=page)
