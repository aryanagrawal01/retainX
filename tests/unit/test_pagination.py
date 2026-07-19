from __future__ import annotations

import pytest

from retainx.core.exceptions import ValidationError
from retainx.core.pagination import MAX_PAGE_SIZE, Page, PageRequest


class TestPageRequest:
    def test_defaults(self) -> None:
        request = PageRequest()
        assert request.page == 1
        assert request.page_size == 50
        assert request.offset == 0

    def test_offset_computation(self) -> None:
        assert PageRequest(page=3, page_size=20).offset == 40

    @pytest.mark.parametrize("page", [0, -1])
    def test_rejects_non_positive_page(self, page: int) -> None:
        with pytest.raises(ValidationError):
            PageRequest(page=page)

    @pytest.mark.parametrize("size", [0, MAX_PAGE_SIZE + 1])
    def test_rejects_out_of_bounds_page_size(self, size: int) -> None:
        with pytest.raises(ValidationError):
            PageRequest(page_size=size)


class TestPage:
    def test_build_and_metadata(self) -> None:
        page = Page.build(items=["a", "b"], total=5, request=PageRequest(page=1, page_size=2))
        assert page.items == ("a", "b")
        assert page.total_pages == 3
        assert page.has_next
        assert not page.has_previous

    def test_last_page(self) -> None:
        page = Page.build(items=["e"], total=5, request=PageRequest(page=3, page_size=2))
        assert not page.has_next
        assert page.has_previous

    def test_empty_result(self) -> None:
        page = Page.build(items=[], total=0, request=PageRequest())
        assert page.total_pages == 0
        assert not page.has_next
        assert not page.has_previous

    def test_rejects_negative_total(self) -> None:
        with pytest.raises(ValidationError):
            Page.build(items=[], total=-1, request=PageRequest())
