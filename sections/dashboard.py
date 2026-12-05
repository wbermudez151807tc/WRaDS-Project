"""Dashboard page."""

import streamlit as st

from shared.constants import ACTIVE_ORDER_STATUSES
from shared.ui_helpers import current_user, load_orders, show_records


def dashboard_page() -> None:
    user_id = st.session_state["user_id"]
    user = current_user(user_id)
    if user is None:
        st.stop()
    records = load_orders(user_id)
    st.title("Dashboard", icon=":material/dashboard:")
    st.caption(f"Welcome, {user['name']}. Here is your order overview.")

    pending_count = int(records["status"].isin(ACTIVE_ORDER_STATUSES).sum())
    completed_count = int((records["status"] == "Delivered").sum())
    total_spent = float(
        (
            records.loc[records["status"] == "Delivered", "amount"].fillna(0)
            + records.loc[records["status"] == "Delivered", "peso_effect"].fillna(0)
        ).sum()
    )
    first, second, third = st.columns(3)
    first.metric("Total orders", len(records), border=True)
    second.metric("Open orders", pending_count, border=True)
    if user["role"] == "Customer":
        third.metric("Delivered", completed_count, border=True)
        st.metric("Total paid", f"₱{total_spent:,.2f}")
    else:
        third.metric("Delivered", completed_count, border=True)

    st.subheader("Recent orders")
    show_records(records.head(5))
