"""In-memory fakes for the M3 customer/import repositories and file store.

Kept in a separate module from the M2 fakes to stay readable. Semantics mirror
the SQL implementations (org scoping, upsert-by-external-id, append-only event
inserts with unmatched reporting).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from retainx.core.exceptions import TenantIsolationError
from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import Customer, DataProfile, ImportJob
from retainx.domain.enums import CustomerStatus, ImportJobStatus
from retainx.domain.read_models import (
    CustomerFilter,
    CustomerUpsert,
    InsertResult,
    NpsResponseInsert,
    PaymentInsert,
    SupportTicketInsert,
    TransactionInsert,
    UpsertResult,
    UsageEventInsert,
)


class InMemoryCustomerRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, Customer] = {}

    def _for_org(self, org_id: UUID) -> list[Customer]:
        return [c for c in self.rows.values() if c.org_id == org_id]

    def get(self, org_id: UUID, customer_id: UUID) -> Customer | None:
        customer = self.rows.get(customer_id)
        return customer if customer is not None and customer.org_id == org_id else None

    def get_by_external_id(self, org_id: UUID, external_id: str) -> Customer | None:
        return next(
            (
                c
                for c in self.rows.values()
                if c.org_id == org_id and c.external_customer_id == external_id
            ),
            None,
        )

    def search(self, org_id: UUID, f: CustomerFilter, page: PageRequest) -> Page[Customer]:
        items = self._for_org(org_id)
        if f.status is not None:
            items = [c for c in items if c.status is f.status]
        if f.region is not None:
            items = [c for c in items if c.region == f.region]
        if f.product is not None:
            items = [c for c in items if c.product == f.product]
        if f.query:
            q = f.query.lower()
            items = [
                c
                for c in items
                if q in c.name.lower()
                or q in (c.email or "").lower()
                or q in c.external_customer_id.lower()
            ]
        items.sort(key=lambda c: (c.name, str(c.id)))
        window = items[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(items), request=page)

    def count_by_status(self, org_id: UUID) -> Mapping[str, int]:
        counts: dict[str, int] = {}
        for customer in self._for_org(org_id):
            counts[customer.status.value] = counts.get(customer.status.value, 0) + 1
        return counts

    def id_map_for_external_ids(
        self, org_id: UUID, external_ids: Sequence[str]
    ) -> Mapping[str, UUID]:
        wanted = set(external_ids)
        return {
            c.external_customer_id: c.id
            for c in self._for_org(org_id)
            if c.external_customer_id in wanted
        }

    def upsert_batch(self, org_id: UUID, rows: Sequence[CustomerUpsert]) -> UpsertResult:
        inserted = 0
        updated = 0
        for row in rows:
            existing = self.get_by_external_id(org_id, row.external_customer_id)
            if existing is None:
                new_customer = _customer_from_upsert(org_id, row)
                self.rows[new_customer.id] = new_customer
                inserted += 1
            else:
                _apply(existing, row)
                updated += 1
        return UpsertResult(inserted=inserted, updated=updated)


def _customer_from_upsert(org_id: UUID, row: CustomerUpsert) -> Customer:
    return Customer(
        id=uuid4(),
        org_id=org_id,
        external_customer_id=row.external_customer_id,
        name=row.name,
        email=row.email,
        phone=row.phone,
        region=row.region,
        country=row.country,
        product=row.product,
        plan=row.plan,
        signup_date=row.signup_date,
        mrr=row.mrr,
        contract_end_date=row.contract_end_date,
        status=row.status,
        churned_at=row.churned_at,
        attributes=dict(row.attributes),
    )


def _apply(customer: Customer, row: CustomerUpsert) -> None:
    customer.name = row.name
    customer.email = row.email
    customer.region = row.region
    customer.product = row.product
    customer.mrr = row.mrr
    customer.status = row.status
    customer.attributes = {**customer.attributes, **row.attributes}


class InMemoryEventRepository:
    def __init__(self) -> None:
        self.transactions: list[TransactionInsert] = []
        self.usage: list[UsageEventInsert] = []
        self.tickets: list[SupportTicketInsert] = []
        self.payments: list[PaymentInsert] = []
        self.nps: list[NpsResponseInsert] = []

    @staticmethod
    def _partition(
        id_map: Mapping[str, UUID], rows: Sequence[object]
    ) -> tuple[list[object], tuple[str, ...]]:
        matched: list[object] = []
        unmatched: list[str] = []
        for row in rows:
            ext = row.external_customer_id  # type: ignore[attr-defined]
            (matched if ext in id_map else unmatched).append(row if ext in id_map else ext)
        return matched, tuple(dict.fromkeys(unmatched))

    def insert_transactions(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[TransactionInsert]
    ) -> InsertResult:
        matched, unmatched = self._partition(id_map, rows)
        self.transactions.extend(matched)  # type: ignore[arg-type]
        return InsertResult(inserted=len(matched), unmatched_external_ids=unmatched)

    def insert_usage_events(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[UsageEventInsert]
    ) -> InsertResult:
        matched, unmatched = self._partition(id_map, rows)
        self.usage.extend(matched)  # type: ignore[arg-type]
        return InsertResult(inserted=len(matched), unmatched_external_ids=unmatched)

    def insert_support_tickets(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[SupportTicketInsert]
    ) -> InsertResult:
        matched, unmatched = self._partition(id_map, rows)
        self.tickets.extend(matched)  # type: ignore[arg-type]
        return InsertResult(inserted=len(matched), unmatched_external_ids=unmatched)

    def insert_payments(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[PaymentInsert]
    ) -> InsertResult:
        matched, unmatched = self._partition(id_map, rows)
        self.payments.extend(matched)  # type: ignore[arg-type]
        return InsertResult(inserted=len(matched), unmatched_external_ids=unmatched)

    def insert_nps_responses(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[NpsResponseInsert]
    ) -> InsertResult:
        matched, unmatched = self._partition(id_map, rows)
        self.nps.extend(matched)  # type: ignore[arg-type]
        return InsertResult(inserted=len(matched), unmatched_external_ids=unmatched)


class InMemoryImportJobRepository:
    def __init__(self) -> None:
        self.rows: dict[UUID, ImportJob] = {}

    def add(self, job: ImportJob) -> None:
        # Simulate the DB server default for the timestamp columns so DTOs
        # (which surface created_at) behave as they would after a real INSERT.
        now = datetime.now(UTC)
        if job.created_at is None:
            job.created_at = now
        if job.updated_at is None:
            job.updated_at = now
        self.rows[job.id] = job

    def get(self, org_id: UUID, job_id: UUID) -> ImportJob | None:
        job = self.rows.get(job_id)
        return job if job is not None and job.org_id == org_id else None

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[ImportJob]:
        items = [j for j in self.rows.values() if j.org_id == org_id]
        items.sort(key=lambda j: str(j.id), reverse=True)
        window = items[page.offset : page.offset + page.page_size]
        return Page.build(items=window, total=len(items), request=page)


class InMemoryDataProfileRepository:
    def __init__(self) -> None:
        self.rows: list[DataProfile] = []

    def add(self, profile: DataProfile) -> None:
        self.rows.append(profile)

    def get_for_job(self, org_id: UUID, import_job_id: UUID) -> DataProfile | None:
        return next(
            (p for p in self.rows if p.org_id == org_id and p.import_job_id == import_job_id),
            None,
        )

    def latest_for_entity(
        self, org_id: UUID, entity_type: str, jobs: InMemoryImportJobRepository | None = None
    ) -> DataProfile | None:
        # The real repo joins to import_jobs; the fake accepts the job repo so
        # tests exercising drift can resolve the entity type.
        if jobs is None:
            return None
        matching = [
            p
            for p in self.rows
            if p.org_id == org_id
            and (job := jobs.get(org_id, p.import_job_id)) is not None
            and job.entity_type.value == entity_type
            and job.status in (ImportJobStatus.COMPLETED, ImportJobStatus.PARTIALLY_COMPLETED)
        ]
        return matching[-1] if matching else None


class InMemoryFileStore:
    """Keyed by (org_id, relative_path). Enforces cross-org read isolation."""

    def __init__(self) -> None:
        self.files: dict[tuple[UUID, str], bytes] = {}

    def save_upload(self, org_id: UUID, filename: str, content: bytes) -> str:
        path = f"{org_id}/uploads/{uuid4().hex}__{filename}"
        self.files[(org_id, path)] = content
        return path

    def save_text(self, org_id: UUID, category: str, filename: str, text: str) -> str:
        path = f"{org_id}/{category}/{uuid4().hex}__{filename}"
        self.files[(org_id, path)] = text.encode("utf-8")
        return path

    def save_bytes(self, org_id: UUID, category: str, filename: str, content: bytes) -> str:
        path = f"{org_id}/{category}/{uuid4().hex}__{filename}"
        self.files[(org_id, path)] = content
        return path

    def read(self, org_id: UUID, relative_path: str) -> bytes:
        if not relative_path.startswith(f"{org_id}/"):
            raise TenantIsolationError(f"{relative_path} not owned by {org_id}")
        return self.files[(org_id, relative_path)]


def make_customer(
    org_id: UUID,
    external_id: str,
    name: str = "Acme",
    status: CustomerStatus = CustomerStatus.ACTIVE,
) -> Customer:
    from decimal import Decimal

    return Customer(
        id=uuid4(),
        org_id=org_id,
        external_customer_id=external_id,
        name=name,
        mrr=Decimal("100"),
        status=status,
        attributes={},
    )
