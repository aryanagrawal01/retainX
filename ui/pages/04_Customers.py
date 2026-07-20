"""Customer list with search, status filter, and a detail drawer (FR-DASH-03 core)."""

from __future__ import annotations

from uuid import UUID

import streamlit as st
from auth_gate import get_facade, require_authenticated

from retainx.core.exceptions import RetainXError
from retainx.core.pagination import PageRequest
from retainx.domain.enums import CustomerStatus
from retainx.domain.read_models import CustomerFilter

st.set_page_config(page_title="RetainX — Customers", page_icon="👤", layout="wide")

facade = get_facade()
ctx = require_authenticated(facade)

st.title("👤 Customers")

stats = facade.customer_stats(ctx)
if stats.total == 0:
    st.info("No customers yet. Import a customer file from the Import page to get started.")
    st.stop()

cols = st.columns(1 + len(stats.by_status))
cols[0].metric("Total", stats.total)
for col, (status, count) in zip(cols[1:], sorted(stats.by_status.items()), strict=False):
    col.metric(status.title(), count)

st.divider()

search_col, status_col, page_col = st.columns([3, 2, 1])
query = search_col.text_input("Search name, email, or ID", placeholder="Search…")
status_choice = status_col.selectbox(
    "Status", ["All", *[s.value for s in CustomerStatus]], format_func=lambda v: v.title()
)
page_number = page_col.number_input("Page", min_value=1, value=1, step=1)

filter_ = CustomerFilter(
    query=query or None,
    status=None if status_choice == "All" else CustomerStatus(status_choice),
)
page = facade.list_customers(ctx, filter_, PageRequest(page=int(page_number), page_size=25))

if page.total == 0:
    st.warning("No customers match your filters.")
    st.stop()

st.dataframe(
    [
        {
            "Name": c.name,
            "External ID": c.external_customer_id,
            "Email": c.email or "",
            "Region": c.region or "",
            "Product": c.product or "",
            "MRR": float(c.mrr),
            "Status": c.status.value,
        }
        for c in page.items
    ],
    use_container_width=True,
    hide_index=True,
)
st.caption(f"{page.total} customer(s) · page {page.page} of {max(page.total_pages, 1)}")

st.divider()
st.subheader("Customer detail")
options = {f"{c.name} ({c.external_customer_id})": c.id for c in page.items}
selection = st.selectbox("Open a customer", list(options), index=None, placeholder="Select…")
if selection is not None:
    customer_id: UUID = options[selection]
    try:
        customer = facade.get_customer(ctx, customer_id)
    except RetainXError as exc:
        st.error(str(exc))
    else:
        left, right = st.columns(2)
        left.write(f"**Name:** {customer.name}")
        left.write(f"**External ID:** {customer.external_customer_id}")
        left.write(f"**Email:** {customer.email or '—'}")
        left.write(f"**Phone:** {customer.phone or '—'}")
        left.write(f"**Status:** {customer.status.value}")
        right.write(f"**Region:** {customer.region or '—'}")
        right.write(f"**Country:** {customer.country or '—'}")
        right.write(f"**Product / plan:** {customer.product or '—'} / {customer.plan or '—'}")
        right.write(f"**MRR:** {float(customer.mrr):,.2f}")
        right.write(f"**Signed up:** {customer.signup_date or '—'}")
        if customer.attributes:
            with st.expander("Extra attributes"):
                st.json(customer.attributes)
