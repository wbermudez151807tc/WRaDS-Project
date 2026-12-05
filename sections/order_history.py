"""Order-history page."""

import streamlit as st

from shared.constants import ACTIVE_ORDER_STATUSES
from shared.ui_helpers import current_user, load_orders, show_records


def history_page() -> None:
    user_id = st.session_state["user_id"]
    if current_user(user_id) is None:
        st.stop()
    st.title("Order history", icon=":material/history:")
    records = load_orders(user_id)
    history = records[~records["status"].isin(ACTIVE_ORDER_STATUSES)]
    show_records(history)
