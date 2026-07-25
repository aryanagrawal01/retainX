"""Shared cohort resolution: every customer matching a filter, in full.

Used by campaign activation (M11) and the ROI simulator (M12) to turn a
``CustomerFilter`` into a concrete customer list — a single source of truth
rather than two copies of the same "walk pages at the API's own size cap"
loop.
"""

from __future__ import annotations

from uuid import UUID

from retainx.core.pagination import MAX_PAGE_SIZE, PageRequest
from retainx.domain.entities import Customer
from retainx.domain.interfaces.repositories import CustomerRepository
from retainx.domain.read_models import CustomerFilter


def resolve_cohort(
    customers_repo: CustomerRepository, org_id: UUID, cohort_filter: CustomerFilter
) -> list[Customer]:
    """Every customer matching the cohort filter, walking pages at
    ``MAX_PAGE_SIZE`` (``PageRequest`` rejects anything larger)."""
    items: list[Customer] = []
    page_number = 1
    while True:
        page = customers_repo.search(
            org_id, cohort_filter, PageRequest(page=page_number, page_size=MAX_PAGE_SIZE)
        )
        items.extend(page.items)
        if len(items) >= page.total or not page.items:
            break
        page_number += 1
    return items
