"""Upload fuzzing (M16 security pass, NFR-10): the import pipeline must fail
safely on adversarial input — a typed ``RetainXError``, never an unhandled
stdlib/pandas/openpyxl exception, an uncaught crash, or silently-accepted
oversized content. Path-traversal containment on the physical file store
itself is proven separately in ``tests/unit/test_file_store.py``
(``test_traversal_path_rejected``); this suite proves the import *service*
never bypasses that layer and never lets a malformed payload propagate an
unexpected exception type.
"""

from __future__ import annotations

import contextlib

import pytest

from retainx.core.exceptions import RetainXError, UnsupportedFileError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ImportEntityType, Role
from tests.harness import Harness

CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
}


@pytest.fixture()
def harness() -> Harness:
    return Harness()


@pytest.fixture()
def admin_ctx(harness: Harness):  # noqa: ANN201
    org = harness.seed_org()
    return harness.ctx_for(harness.seed_member(org, role=Role.ADMIN))


class TestOversizedUpload:
    def test_file_over_the_configured_limit_is_rejected(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        max_bytes = harness.settings.upload_max_mb * 1024 * 1024
        oversized = b"a" * (max_bytes + 1)
        with pytest.raises(UnsupportedFileError, match="upload limit"):
            harness.import_service.create_import_job(
                admin_ctx, ImportEntityType.CUSTOMERS, "huge.csv", oversized, CUSTOMER_MAPPING
            )
        # Nothing was persisted -- the size check runs before any parsing/storage.
        assert harness.jobs.list_page(admin_ctx.org_id, PageRequest()).total == 0


class TestMalformedContent:
    """Every payload here is designed to break a naive parser. The import
    service must answer each with a ``RetainXError`` (typically
    ``UnsupportedFileError``) -- never propagate the underlying
    ``UnicodeDecodeError``/``zipfile.BadZipFile``/etc."""

    @pytest.mark.parametrize(
        ("filename", "content"),
        [
            ("garbage.csv", bytes(range(256)) * 4),  # invalid UTF-8
            ("fake.xlsx", b"PK\x03\x04" + b"not a real zip payload" * 10),
            ("binary.xlsx", bytes([0, 1, 2, 3, 4, 5]) * 20),
            ("empty.csv", b""),
            ("just_a_dot", b"data"),  # no extension at all
        ],
        ids=["invalid-utf8-csv", "fake-zip-xlsx", "raw-binary-xlsx", "empty-csv", "no-extension"],
    )
    def test_unparseable_or_disallowed_payload_raises_a_typed_error(
        self, harness: Harness, admin_ctx, filename: str, content: bytes
    ) -> None:  # noqa: ANN001
        with pytest.raises(RetainXError):
            harness.import_service.create_import_job(
                admin_ctx, ImportEntityType.CUSTOMERS, filename, content, CUSTOMER_MAPPING
            )

    def test_null_bytes_in_an_otherwise_valid_csv_do_not_crash_the_pipeline(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        content = b"external_customer_id,name,mrr\nC\x00 1,Acme,100\n"
        # Either it's accepted (pandas tolerates embedded NULs in string
        # cells) or it's rejected as unsupported -- both are safe outcomes.
        # An uncaught exception of any other type is the failure this test
        # guards against.
        with contextlib.suppress(RetainXError):
            harness.import_service.create_import_job(
                admin_ctx, ImportEntityType.CUSTOMERS, "nulls.csv", content, CUSTOMER_MAPPING
            )

    def test_wildly_wide_csv_with_no_matching_columns_fails_the_job_cleanly(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        """5000 unrelated columns and zero data rows: the mapping itself is
        well-formed (validated against the target spec, not the file), so
        creation succeeds; the mismatch surfaces at validation time as a
        normal FAILED job with a clear message -- not an exception, and not
        a hang parsing 5000 columns."""
        header = ",".join(f"col{i}" for i in range(5000)) + "\n"
        job = harness.import_service.create_import_job(
            admin_ctx,
            ImportEntityType.CUSTOMERS,
            "wide.csv",
            header.encode(),
            CUSTOMER_MAPPING,
        )
        report = harness.import_service.validate_job(admin_ctx, job.id)
        assert report.will_fail is True
        assert report.total_rows == 0


class TestFilenameHandling:
    def test_path_traversal_filename_does_not_raise_from_the_service(
        self, harness: Harness, admin_ctx
    ) -> None:  # noqa: ANN001
        """The service delegates all filename sanitization to the file store
        (proven directly in test_file_store.py); this asserts the service
        itself has no special-cased path handling to fuzz around it."""
        content = b"external_customer_id,name,mrr\nC1,Acme,100\n"
        job = harness.import_service.create_import_job(
            admin_ctx,
            ImportEntityType.CUSTOMERS,
            "../../../../etc/passwd.csv",
            content,
            CUSTOMER_MAPPING,
        )
        assert job.file_name == "../../../../etc/passwd.csv"
