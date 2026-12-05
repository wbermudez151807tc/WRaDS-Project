"""Reports page."""

import streamlit as st

from shared.ui_helpers import current_user, load_orders


def reports_page() -> None:
    user_id = st.session_state["user_id"]
    user = current_user(user_id)
    if user is None or user["role"] != "Admin":
        st.error("This page is available to administrators only.")
        st.stop()
    records = load_orders(user_id)
    st.title("Reports", icon=":material/assessment:")
    st.caption("Order activity across all customers.")
    if records.empty:
        st.info("Reports will appear after the first order is placed.")
        return
    counts = (
        records.groupby("status", dropna=False)
        .size()
        .rename("Orders")
        .sort_values(ascending=False)
    )
    chart_data = counts.rename_axis("Status").reset_index()
    st.bar_chart(
        chart_data,
        x="Status",
        y="Orders",
        alt="Number of orders by status",
    )
    delivered = records[records["status"] == "Delivered"]
    sales = float(
        (delivered["amount"].fillna(0) + delivered["peso_effect"].fillna(0)).sum()
    )
    st.metric("Delivered order total", f"₱{sales:,.2f}")
