"""Gateway protocols implemented by infrastructure (file store, and later the
model store and PDF renderer). Kept separate from repositories because these
talk to the filesystem/artifacts rather than the database.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class FileStore(Protocol):
    """Org-partitioned artifact storage.

    All paths returned and accepted are *relative* to the store root, so the
    database never holds absolute host paths and artifacts stay portable
    across deployments. Every method is scoped by ``org_id`` (section 18).
    """

    def save_upload(self, org_id: UUID, filename: str, content: bytes) -> str:
        """Persist an uploaded file; return its store-relative path."""
        ...

    def read(self, org_id: UUID, relative_path: str) -> bytes:
        """Read back a previously stored file for this org."""
        ...

    def save_text(self, org_id: UUID, category: str, filename: str, text: str) -> str:
        """Persist a generated text artifact (e.g. an error-report CSV);
        return its store-relative path."""
        ...

    def save_bytes(self, org_id: UUID, category: str, filename: str, content: bytes) -> str:
        """Persist a generated binary artifact (e.g. a serialized model);
        return its store-relative path."""
        ...
