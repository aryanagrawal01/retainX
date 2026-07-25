"""In-memory fakes for the M11 campaign repositories."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import Campaign, CampaignMember
from retainx.domain.enums import CampaignStatus


def _stamp(entity: Campaign | CampaignMember) -> None:
    # created_at/updated_at are server-side defaults (TimestampMixin); the
    # fakes never flush through a real session, so backfill them here —
    # mirrors InMemoryImportJobRepository.add (fakes_imports.py).
    now = datetime.now(UTC)
    if entity.created_at is None:
        entity.created_at = now
    if entity.updated_at is None:
        entity.updated_at = now


class InMemoryCampaignRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Campaign] = {}

    def add(self, campaign: Campaign) -> None:
        _stamp(campaign)
        self.rows[campaign.id] = campaign

    def get(self, org_id: UUID, campaign_id: UUID) -> Campaign | None:
        campaign = self.rows.get(campaign_id)
        return campaign if campaign is not None and campaign.org_id == org_id else None

    def list_page(
        self, org_id: UUID, page: PageRequest, status: CampaignStatus | None = None
    ) -> Page[Campaign]:
        items = [c for c in self.rows.values() if c.org_id == org_id]
        if status is not None:
            items = [c for c in items if c.status is status]
        items.sort(key=lambda c: (c.created_at, str(c.id)), reverse=True)
        window = items[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(items), request=page)


class InMemoryCampaignMemberRepository:
    def __init__(self) -> None:
        self.rows: list[CampaignMember] = []

    def add_batch(self, members: list[CampaignMember]) -> None:
        for member in members:
            _stamp(member)
        self.rows.extend(members)

    def get(self, org_id: UUID, member_id: UUID) -> CampaignMember | None:
        return next(
            (m for m in self.rows if m.org_id == org_id and m.id == member_id),
            None,
        )

    def list_for_campaign(self, org_id: UUID, campaign_id: UUID) -> list[CampaignMember]:
        items = [m for m in self.rows if m.org_id == org_id and m.campaign_id == campaign_id]
        items.sort(key=lambda m: (m.created_at, str(m.id)))
        return items

    def list_for_customer(self, org_id: UUID, customer_id: UUID) -> list[CampaignMember]:
        items = [m for m in self.rows if m.org_id == org_id and m.customer_id == customer_id]
        items.sort(key=lambda m: (m.created_at, str(m.id)), reverse=True)
        return items

    def count_by_outcome(self, org_id: UUID, campaign_id: UUID) -> Mapping[str, int]:
        counts: dict[str, int] = {}
        for member in self.list_for_campaign(org_id, campaign_id):
            key = member.outcome.value
            counts[key] = counts.get(key, 0) + 1
        return counts
