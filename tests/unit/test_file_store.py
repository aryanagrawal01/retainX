from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from retainx.core.exceptions import TenantIsolationError
from retainx.infrastructure.file_store import LocalFileStore


def test_save_and_read_roundtrip(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org = uuid4()
    path = store.save_upload(org, "customers.csv", b"hello")
    assert store.read(org, path) == b"hello"


def test_paths_are_relative_and_org_partitioned(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org = uuid4()
    path = store.save_upload(org, "c.csv", b"x")
    assert path.startswith(f"{org}/uploads/")
    assert not Path(path).is_absolute()


def test_unsafe_filename_is_sanitized(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org = uuid4()
    path = store.save_upload(org, "../../etc/passwd", b"x")
    assert ".." not in path
    assert store.read(org, path) == b"x"


def test_save_text_report(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org = uuid4()
    path = store.save_text(org, "error_reports", "errors.csv", "row,msg\n1,bad\n")
    assert path.startswith(f"{org}/error_reports/")
    assert b"bad" in store.read(org, path)


def test_cannot_read_across_orgs(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org_a, org_b = uuid4(), uuid4()
    path = store.save_upload(org_a, "c.csv", b"secret")
    with pytest.raises(TenantIsolationError):
        store.read(org_b, path)  # org B cannot read org A's file


def test_traversal_path_rejected(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path)
    org = uuid4()
    with pytest.raises(TenantIsolationError):
        store.read(org, "../../../etc/passwd")
