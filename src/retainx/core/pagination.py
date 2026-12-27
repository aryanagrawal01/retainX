"""Pagination primitives used by every list endpoint (ARCHITECTURE.md section 11.2)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

from retainx.core.exceptions import ValidationError

T = TypeVar("T")

MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50


@dataclass(frozen=True, slots=True)
class PageRequest:
    """A 1-indexed page request with a bounded page size."""

    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE

    def __post_init__(self) -> None:
        if self.page < 1:
            raise ValidationError(f"page must be >= 1, got {self.page}")
        if not 1 <= self.page_size <= MAX_PAGE_SIZE:
            raise ValidationError(
                f"page_size must be in [1, {MAX_PAGE_SIZE}], got {self.page_size}"
            )

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """One page of results plus the metadata needed to render pagination UI."""

    items: tuple[T, ...]
    total: int
    page: int
    page_size: int

    @classmethod
    def build(cls, items: list[T] | tuple[T, ...], total: int, request: PageRequest) -> Page[T]:
        if total < 0:
            raise ValidationError(f"total must be >= 0, got {total}")
        return cls(items=tuple(items), total=total, page=request.page, page_size=request.page_size)

    @property
    def total_pages(self) -> int:
        return (self.total + self.page_size - 1) // self.page_size

    @property
    def has_next(self) -> bool:
        return self.page < self.total_pages

    @property
    def has_previous(self) -> bool:
        return self.page > 1
