"""Audit log viewer (Admin only) with a free-text action filter and CSV
export (FR-AUD-02)."""

from __future__ import annotations

import csv
import io

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import Role

st.set_page_config(page_title="RetainX — Audit Logs", page_icon="📜", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("📜 Audit logs")

if ctx.role is not Role.ADMIN:
    st.info("The audit log viewer is available to organization admins only.")
    st.stop()

action_filter = st.text_input("Filter by action (exact match, e.g. campaign.approved)")

try:
    page = facade.list_audit_logs(
        ctx, PageRequest(page=1, page_size=200), action=action_filter or None
    )
except RetainXError as exc:
    st.error(str(exc))
    st.stop()

if page.total == 0:
    st.info("No audit entries match this filter.")
    st.stop()


def _to_csv(entries: tuple[object, ...]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["occurred_at", "actor_id", "action", "entity_type", "entity_id", "detail"])
    for entry in entries:
        writer.writerow(
            [
                entry.occurred_at.isoformat(),  # type: ignore[attr-defined]
                entry.actor_id,  # type: ignore[attr-defined]
                entry.action,  # type: ignore[attr-defined]
                entry.entity_type,  # type: ignore[attr-defined]
                entry.entity_id,  # type: ignore[attr-defined]
                entry.detail,  # type: ignore[attr-defined]
            ]
        )
    return buf.getvalue()


st.download_button(
    "Export to CSV",
    data=_to_csv(page.items),
    file_name="audit_logs.csv",
    mime="text/csv",
)

st.dataframe(
    [
        {
            "Occurred at": f"{entry.occurred_at:%Y-%m-%d %H:%M} UTC",
            "Actor": str(entry.actor_id) if entry.actor_id else "system",
            "Action": entry.action,
            "Entity type": entry.entity_type or "—",
            "Entity id": str(entry.entity_id) if entry.entity_id else "—",
            "Detail": entry.detail,
        }
        for entry in page.items
    ],
    use_container_width=True,
    hide_index=True,
)

st.caption(f"{page.total} entr{'y' if page.total == 1 else 'ies'} (showing up to 200 most recent)")
