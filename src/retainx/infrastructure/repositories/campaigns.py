"""Campaign repositories: lifecycle and per-customer membership."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import Campaign, CampaignMember
from retainx.domain.enums import CampaignStatus
from retainx.infrastructure.repositories.base import OrgScopedRepository


class SqlCampaignRepository(OrgScopedRepository[Campaign]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Campaign)

    def add(self, campaign: Campaign) -> None:
        self._session.add(campaign)

    def get(self, org_id: UUID, campaign_id: UUID) -> Campaign | None:
        return self._session.execute(
            self._scoped(org_id).where(Campaign.id == campaign_id)
        ).scalar_one_or_none()

    def list_page(
        self, org_id: UUID, page: PageRequest, status: CampaignStatus | None = None
    ) -> Page[Campaign]:
        stmt = self._scoped(org_id)
        if status is not None:
            stmt = stmt.where(Campaign.status == status)
        stmt = stmt.order_by(Campaign.created_at.desc(), Campaign.id.desc())
        return self._paginate(stmt, page)


class SqlCampaignMemberRepository(OrgScopedRepository[CampaignMember]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, CampaignMember)

    def add_batch(self, members: Sequence[CampaignMember]) -> None:
        self._session.add_all(members)

    def get(self, org_id: UUID, member_id: UUID) -> CampaignMember | None:
        return self._session.execute(
            self._scoped(org_id).where(CampaignMember.id == member_id)
        ).scalar_one_or_none()

    def list_for_campaign(self, org_id: UUID, campaign_id: UUID) -> list[CampaignMember]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.created_at.asc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def list_for_customer(self, org_id: UUID, customer_id: UUID) -> list[CampaignMember]:
        rows = (
            self._session.execute(
                self._scoped(org_id)
                .where(CampaignMember.customer_id == customer_id)
                .order_by(CampaignMember.created_at.desc())
            )
            .scalars()
            .all()
        )
        return list(rows)

    def count_by_outcome(self, org_id: UUID, campaign_id: UUID) -> Mapping[str, int]:
        rows = self._session.execute(
            select(CampaignMember.outcome, func.count())
            .where(CampaignMember.org_id == org_id, CampaignMember.campaign_id == campaign_id)
            .group_by(CampaignMember.outcome)
        ).all()
        return {str(outcome.value): count for outcome, count in rows}
