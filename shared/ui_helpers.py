"""Shared Streamlit helpers used by authentication and workspace sections."""

from collections.abc import Callable

import pandas as pd
import streamlit as st

from shared.database import get_user_by_id, load_records_for_user


def request_confirmation(message: str, action: Callable[[], tuple[str, str]]) -> None:
    st.session_state["pending_confirmation"] = {
        "message": message,
        "action": action,
    }
    st.rerun()


@st.dialog(
    "Confirm this action",
    dismissible=False,
    icon=":material/warning:",
)
def _confirmation_dialog() -> None:
    pending = st.session_state.get("pending_confirmation")
    if pending is None:
        st.rerun()
    st.warning(pending["message"])
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Yes", type="primary", key="confirmation_yes"):
            st.session_state.pop("pending_confirmation", None)
            kind, message = pending["action"]()
            st.session_state["action_notice"] = {
                "kind": kind,
                "message": message,
            }
            st.rerun()
        if st.button("No", key="confirmation_no"):
            st.session_state.pop("pending_confirmation", None)
            st.rerun()


def show_confirmation_dialog() -> None:
    if "pending_confirmation" in st.session_state:
        _confirmation_dialog()


def show_action_notice() -> None:
    notice = st.session_state.pop("action_notice", None)
    if notice is None:
        return
    if notice["kind"] == "success":
        st.success(notice["message"])
    elif notice["kind"] == "error":
        st.error(notice["message"])
    elif notice["kind"] == "warning":
        st.warning(notice["message"])
    else:
        st.info(notice["message"])


def show_records(records: pd.DataFrame) -> None:
    if records.empty:
        st.info("There are no orders to show yet.")
        return
    displayed = records.copy()
    displayed["final_payable"] = (
        displayed["amount"].fillna(0) + displayed["peso_effect"].fillna(0)
    )
    columns = [
        "id",
        "customer_name",
        "order_type",
        "fulfillment",
        "water_type",
        "gallons",
        "status",
        "created_at",
        "final_payable",
    ]
    st.dataframe(
        displayed[columns],
        width="stretch",
        hide_index=True,
        alt="Order details and final amount due",
        column_config={
            "id": st.column_config.NumberColumn("Order #", format="%d"),
            "customer_name": "Customer",
            "order_type": "Order type",
            "fulfillment": "Fulfillment",
            "water_type": "Water",
            "gallons": st.column_config.NumberColumn("Gallons", format="%d"),
            "status": "Status",
            "created_at": "Created",
            "final_payable": st.column_config.NumberColumn(
                "Final payable", format="₱%.2f"
            ),
        },
    )


def load_orders(user_id: int) -> pd.DataFrame:
    return load_records_for_user(user_id)


def current_user(user_id: int) -> dict | None:
    return get_user_by_id(user_id)
