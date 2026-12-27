"""Notification center: each user's own in-app inbox (FR-NOT-01)."""

from __future__ import annotations

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest

st.set_page_config(page_title="RetainX — Notifications", page_icon="🔔", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("🔔 Notifications")

unread_only = st.toggle("Unread only", value=False)

try:
    page = facade.list_notifications(
        ctx, PageRequest(page=1, page_size=100), unread_only=unread_only
    )
except RetainXError as exc:
    st.error(str(exc))
    st.stop()

if page.total == 0:
    st.info("No notifications yet.")
    st.stop()

unread_ids = [n.id for n in page.items if n.read_at is None]
if unread_ids and st.button(f"Mark all {len(unread_ids)} unread as read"):
    facade.mark_notifications_read(ctx, unread_ids)
    st.rerun()

for notification in page.items:
    icon = "🔵" if notification.read_at is None else "⚪"
    with st.container(border=True):
        col_body, col_action = st.columns([5, 1])
        with col_body:
            st.write(f"{icon} **{notification.title}**")
            if notification.body:
                st.caption(notification.body)
            st.caption(f"{notification.created_at:%Y-%m-%d %H:%M} UTC")
        with col_action:
            if notification.read_at is None and st.button(
                "Mark read", key=f"read_{notification.id}"
            ):
                facade.mark_notifications_read(ctx, [notification.id])
                st.rerun()

st.caption(f"{page.total} notification(s)")
