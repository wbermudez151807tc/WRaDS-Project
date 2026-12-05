"""Pending-orders page."""

import streamlit as st

from shared.constants import ACTIVE_ORDER_STATUSES
from shared.database import update_record_status
from shared.ui_helpers import current_user, load_orders, request_confirmation, show_records


def pending_orders_page() -> None:
    user_id = st.session_state["user_id"]
    user = current_user(user_id)
    if user is None:
        st.stop()
    st.title("Pending orders", icon=":material/pending_actions:")
    records = load_orders(user_id)
    pending = records[records["status"].isin(ACTIVE_ORDER_STATUSES)]
    show_records(pending)
    if pending.empty:
        return

    status_orders = pending
    if user["role"] == "Staff":
        status_orders = pending[pending["customer_user_id"].notna()]

    if user["role"] in {"Staff", "Admin"} and not status_orders.empty:
        st.subheader("Update order status")
        with st.form("update_order_status_form"):
            order_id = st.selectbox(
                "Order number",
                status_orders["id"].astype(int).tolist(),
                format_func=lambda value: (
                    f"#{value} — "
                    f"{status_orders.loc[status_orders['id'] == value, 'customer_name'].iloc[0]}"
                ),
            )
            status = st.selectbox(
                "New status",
                ["Pending", "Out for Delivery", "Delivered", "Cancelled"],
            )
            submitted = st.form_submit_button("Update order")
        if submitted:
            old_status = str(
                pending.loc[pending["id"] == order_id, "status"].iloc[0]
            )

            def update_status() -> tuple[str, str]:
                try:
                    updated = update_record_status(user_id, int(order_id), status)
                except (PermissionError, ValueError) as error:
                    return "error", str(error)
                if updated:
                    return "success", "Order status updated."
                return "warning", "That order has already changed. Refresh and try again."

            request_confirmation(
                f"Change order #{order_id} from {old_status} to {status}?",
                update_status,
            )
    elif user["role"] == "Staff":
        st.info("There are no active orders linked to customer accounts to update.")
    elif user["role"] == "Customer":
        cancellable = pending[pending["status"] == "Pending"]
        if not cancellable.empty:
            st.subheader("Cancel a pending order")
            with st.form("cancel_order_form"):
                order_id = st.selectbox(
                    "Order number",
                    cancellable["id"].astype(int).tolist(),
                    key="cancel_order_id",
                )
                submitted = st.form_submit_button("Cancel order")
            if submitted:
                def cancel_order() -> tuple[str, str]:
                    try:
                        updated = update_record_status(
                            user_id, int(order_id), "Cancelled"
                        )
                    except (PermissionError, ValueError) as error:
                        return "error", str(error)
                    if updated:
                        return "success", "Order cancelled."
                    return "warning", "Only your pending orders can be cancelled."

                request_confirmation(
                    f"Cancel pending order #{order_id}?",
                    cancel_order,
                )
