"""Customer repository (ARCHITECTURE.md section 14.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from uuid import UUID, uuid4

from sqlalchemy import func, insert, or_, select
from sqlalchemy.orm import Session

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import Customer
from retainx.domain.read_models import CustomerFilter, CustomerUpsert, UpsertResult
from retainx.infrastructure.repositories.base import OrgScopedRepository

# PostgreSQL rejects a query with more than 65535 bound parameters; chunking
# every external-id IN-lookup keeps large imports (NFR-03) well clear of that
# limit regardless of how many other columns a given query also binds.
_LOOKUP_CHUNK_SIZE = 10_000


class SqlCustomerRepository(OrgScopedRepository[Customer]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Customer)

    def get(self, org_id: UUID, customer_id: UUID) -> Customer | None:
        return self._session.execute(
            self._scoped(org_id).where(Customer.id == customer_id)
        ).scalar_one_or_none()

    def get_by_external_id(self, org_id: UUID, external_id: str) -> Customer | None:
        return self._session.execute(
            self._scoped(org_id).where(Customer.external_customer_id == external_id)
        ).scalar_one_or_none()

    def search(self, org_id: UUID, f: CustomerFilter, page: PageRequest) -> Page[Customer]:
        stmt = self._scoped(org_id)
        if f.status is not None:
            stmt = stmt.where(Customer.status == f.status)
        if f.region is not None:
            stmt = stmt.where(Customer.region == f.region)
        if f.product is not None:
            stmt = stmt.where(Customer.product == f.product)
        if f.query:
            pattern = f"%{f.query.strip()}%"
            stmt = stmt.where(
                or_(
                    Customer.name.ilike(pattern),
                    Customer.email.ilike(pattern),
                    Customer.external_customer_id.ilike(pattern),
                )
            )
        stmt = stmt.order_by(Customer.name.asc(), Customer.id.asc())
        return self._paginate(stmt, page)

    def count_by_status(self, org_id: UUID) -> Mapping[str, int]:
        rows = self._session.execute(
            select(Customer.status, func.count())
            .where(Customer.org_id == org_id)
            .group_by(Customer.status)
        ).all()
        return {str(status.value): count for status, count in rows}

    def id_map_for_external_ids(
        self, org_id: UUID, external_ids: Sequence[str]
    ) -> Mapping[str, UUID]:
        if not external_ids:
            return {}
        result: dict[str, UUID] = {}
        for chunk in _chunked(sorted(set(external_ids)), _LOOKUP_CHUNK_SIZE):
            rows = self._session.execute(
                select(Customer.external_customer_id, Customer.id).where(
                    Customer.org_id == org_id,
                    Customer.external_customer_id.in_(chunk),
                )
            ).all()
            result.update({external_id: customer_id for external_id, customer_id in rows})
        return result

    def upsert_batch(self, org_id: UUID, rows: Sequence[CustomerUpsert]) -> UpsertResult:
        """Insert new customers and update existing ones, keyed by external id.

        Existing rows in this batch are fetched once up front to classify each
        upsert as insert vs. update; ``attributes`` are merged so re-imports do
        not drop previously mapped custom columns.
        """
        if not rows:
            return UpsertResult(inserted=0, updated=0)

        external_ids = {row.external_customer_id for row in rows}
        existing: dict[str, Customer] = {}
        for chunk in _chunked(sorted(external_ids), _LOOKUP_CHUNK_SIZE):
            found = (
                self._session.execute(
                    self._scoped(org_id).where(Customer.external_customer_id.in_(chunk))
                )
                .scalars()
                .all()
            )
            existing.update({customer.external_customer_id: customer for customer in found})

        new_rows = []
        updated = 0
        for row in rows:
            current = existing.get(row.external_customer_id)
            if current is None:
                new_rows.append(row)
            else:
                _apply_upsert(current, row)
                updated += 1

        # A bulk Core INSERT rather than one ORM-tracked object per row --
        # NFR-03 (>= 5k validated rows/s): with a per-row `session.add`, the
        # ORM's identity-map/unit-of-work bookkeeping for a large first-time
        # import dominates commit time far more than the INSERT itself.
        if new_rows:
            self._session.execute(
                insert(Customer),
                [_new_customer_values(org_id, row) for row in new_rows],
            )
        return UpsertResult(inserted=len(new_rows), updated=updated)


def _chunked(items: Sequence[str], size: int) -> list[Sequence[str]]:
    return [items[start : start + size] for start in range(0, len(items), size)]


def _new_customer_values(org_id: UUID, row: CustomerUpsert) -> dict[str, object]:
    return {
        "id": uuid4(),
        "org_id": org_id,
        "external_customer_id": row.external_customer_id,
        "name": row.name,
        "email": row.email,
        "phone": row.phone,
        "region": row.region,
        "country": row.country,
        "product": row.product,
        "plan": row.plan,
        "signup_date": row.signup_date,
        "mrr": row.mrr,
        "contract_end_date": row.contract_end_date,
        "status": row.status,
        "churned_at": row.churned_at,
        "attributes": dict(row.attributes),
    }


def _apply_upsert(customer: Customer, row: CustomerUpsert) -> None:
    customer.name = row.name
    customer.email = row.email
    customer.phone = row.phone
    customer.region = row.region
    customer.country = row.country
    customer.product = row.product
    customer.plan = row.plan
    customer.signup_date = row.signup_date
    customer.mrr = row.mrr
    customer.contract_end_date = row.contract_end_date
    customer.status = row.status
    customer.churned_at = row.churned_at
    # Merge rather than replace so custom columns from earlier imports survive.
    customer.attributes = {**customer.attributes, **row.attributes}
