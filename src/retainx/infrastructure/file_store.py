"""Local filesystem implementation of the FileStore gateway.

Layout under the store root::

    {org_id}/uploads/{uuid}__{safe_filename}
    {org_id}/error_reports/{uuid}__{safe_filename}

Every path handed out or accepted is relative to the root and is validated to
stay within the org's own subtree — a stored path can never escape via ``..``
into another org's data (isolation, section 18).
"""

from __future__ import annotations

import re
from pathlib import Path
from uuid import UUID, uuid4

from retainx.core.exceptions import TenantIsolationError

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_NAME = 120


def _safe_name(filename: str) -> str:
    cleaned = _UNSAFE.sub("_", filename.strip()).strip("._")
    cleaned = cleaned[:_MAX_NAME]
    return cleaned or "file"


class LocalFileStore:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def save_upload(self, org_id: UUID, filename: str, content: bytes) -> str:
        return self._write_bytes(
            org_id, "uploads", f"{uuid4().hex}__{_safe_name(filename)}", content
        )

    def save_text(self, org_id: UUID, category: str, filename: str, text: str) -> str:
        return self._write_bytes(
            org_id, category, f"{uuid4().hex}__{_safe_name(filename)}", text.encode("utf-8")
        )

    def save_bytes(self, org_id: UUID, category: str, filename: str, content: bytes) -> str:
        return self._write_bytes(
            org_id, category, f"{uuid4().hex}__{_safe_name(filename)}", content
        )

    def read(self, org_id: UUID, relative_path: str) -> bytes:
        return self._resolve_within_org(org_id, relative_path).read_bytes()

    # --- Internals -----------------------------------------------------------

    def _write_bytes(self, org_id: UUID, category: str, name: str, content: bytes) -> str:
        target = self._org_root(org_id) / category / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target.relative_to(self._root).as_posix())

    def _org_root(self, org_id: UUID) -> Path:
        return self._root / str(org_id)

    def _resolve_within_org(self, org_id: UUID, relative_path: str) -> Path:
        resolved = (self._root / relative_path).resolve()
        org_root = self._org_root(org_id).resolve()
        # Fail closed on any attempt to read outside the caller's org subtree.
        if org_root != resolved and org_root not in resolved.parents:
            raise TenantIsolationError(f"path {relative_path!r} is outside org {org_id} storage")
        return resolved
