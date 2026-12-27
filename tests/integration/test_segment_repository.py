"""Segment & membership repositories against real PostgreSQL (with RLS active).

Covers the SQL the fake-based unit tests cannot: idempotent upsert, per-scheme
listing/ordering, the JOIN-based membership counts and per-customer lookup, and
scheme-scoped membership deletion (the replace-on-rerun primitive).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import SegmentMembership
from retainx.domain.enums import SegmentScheme
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlSegmentMembershipRepository,
    SqlSegmentRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("segrepo"),
            password=KNOWN_PASSWORD,
            full_name="Seg Repo Admin",
        )
    )
    return result.organization.id


class TestSegmentUpsert:
    def test_upsert_is_idempotent_and_updates(self, app_container: Container, org_id: UUID) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlSegmentRepository(uow.session)
            first = repo.upsert(org_id, SegmentScheme.RFM, "Champions", "top", {"criteria": "RF"})
            second = repo.upsert(
                org_id, SegmentScheme.RFM, "Champions", "changed", {"criteria": "RF2"}
            )
            uow.commit()
            # Same (org, scheme, name) -> updated in place, not duplicated.
            assert first.id == second.id

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            segments = SqlSegmentRepository(uow.session).list_by_scheme(org_id, SegmentScheme.RFM)
            assert len(segments) == 1
            assert segments[0].description == "changed"
            assert segments[0].profile == {"criteria": "RF2"}

    def test_list_by_scheme_orders_by_name_and_filters(
        self, app_container: Container, org_id: UUID
    ) -> None:
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlSegmentRepository(uow.session)
            repo.upsert(org_id, SegmentScheme.RFM, "Loyal", None, {})
            repo.upsert(org_id, SegmentScheme.RFM, "At Risk", None, {})
            repo.upsert(org_id, SegmentScheme.VALUE, "Platinum", None, {})
            uow.commit()

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            repo = SqlSegmentRepository(uow.session)
            rfm = [s.name for s in repo.list_by_scheme(org_id, SegmentScheme.RFM)]
            value = [s.name for s in repo.list_by_scheme(org_id, SegmentScheme.VALUE)]
        assert rfm == ["At Risk", "Loyal"]  # alphabetical
        assert value == ["Platinum"]  # scheme-filtered


class TestMemberships:
    def _seed_scheme(
        self, app_container: Container, org_id: UUID, scheme: SegmentScheme, name: str
    ) -> tuple[UUID, UUID]:
        """Create a segment with one member; return (segment_id, customer_id)."""
        customer_id = uuid4()
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            segment = SqlSegmentRepository(uow.session).upsert(org_id, scheme, name, None, {})
            SqlSegmentMembershipRepository(uow.session).add(
                SegmentMembership(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=customer_id,
                    segment_id=segment.id,
                    assigned_at=NOW,
                )
            )
            uow.commit()
            return segment.id, customer_id

    def test_counts_and_customer_lookup(self, app_container: Container, org_id: UUID) -> None:
        _, cust_rfm = self._seed_scheme(app_container, org_id, SegmentScheme.RFM, "Champions")
        self._seed_scheme(app_container, org_id, SegmentScheme.VALUE, "Platinum")

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            memberships = SqlSegmentMembershipRepository(uow.session)
            rfm_counts = memberships.counts_by_scheme(org_id, SegmentScheme.RFM)
            segment_names = [s.name for s in memberships.segments_for_customer(org_id, cust_rfm)]
        assert rfm_counts == {"Champions": 1}
        # The customer was only placed in the RFM scheme here.
        assert segment_names == ["Champions"]

    def test_delete_scheme_is_scheme_scoped(self, app_container: Container, org_id: UUID) -> None:
        _, cust = self._seed_scheme(app_container, org_id, SegmentScheme.RFM, "Champions")
        # Same customer also gets a VALUE membership.
        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            value_seg = SqlSegmentRepository(uow.session).upsert(
                org_id, SegmentScheme.VALUE, "Platinum", None, {}
            )
            SqlSegmentMembershipRepository(uow.session).add(
                SegmentMembership(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=cust,
                    segment_id=value_seg.id,
                    assigned_at=NOW,
                )
            )
            uow.commit()

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            deleted = SqlSegmentMembershipRepository(uow.session).delete_scheme(
                org_id, SegmentScheme.RFM
            )
            uow.commit()
        assert deleted == 1

        with app_container.unit_of_work() as uow:
            uow.bind_org(org_id)
            remaining = [
                s.scheme
                for s in SqlSegmentMembershipRepository(uow.session).segments_for_customer(
                    org_id, cust
                )
            ]
        # Only the VALUE membership survives the RFM-scoped delete.
        assert remaining == [SegmentScheme.VALUE]
