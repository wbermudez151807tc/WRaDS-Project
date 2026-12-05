"""Application entry point and workspace navigation."""

from collections.abc import Callable

import streamlit as st

from auth import render_authentication
from sections import (
    about_page,
    create_order_page,
    dashboard_page,
    history_page,
    logout_page,
    manage_users_page,
    pending_orders_page,
    reports_page,
)
from shared.database import get_user_by_id, init_db
from shared.ui_helpers import show_action_notice, show_confirmation_dialog


st.set_page_config(
    page_title="WRaDS | Water refilling and delivery",
    page_icon=":material/water_drop:",
    layout="wide",
)
init_db()


def _require_authentication(page: Callable[[], None]) -> Callable[[], None]:
    def render_page() -> None:
        active_user_id = st.session_state.get("user_id")
        active_user = (
            get_user_by_id(active_user_id) if active_user_id is not None else None
        )
        if active_user is None:
            st.session_state.pop("user_id", None)
            render_authentication(dashboard_page_spec)
            return
        page()

    return render_page


user_id = st.session_state.get("user_id")
user = get_user_by_id(user_id) if user_id is not None else None
if user is None:
    st.session_state.pop("user_id", None)

is_admin = user is not None and user["role"] == "Admin"

dashboard_page_spec = st.Page(
    _require_authentication(dashboard_page),
    title="Dashboard",
    icon=":material/dashboard:",
    url_path="dashboard",
    default=True,
    help="A quick view of your orders and their current status.",
)
page_specs = [
    dashboard_page_spec,
    st.Page(
        _require_authentication(create_order_page),
        title="Create order",
        icon=":material/add_shopping_cart:",
        url_path="create-order",
        help="Create a water refill or container order.",
    ),
    st.Page(
        _require_authentication(pending_orders_page),
        title="Pending orders",
        icon=":material/pending_actions:",
        url_path="pending-orders",
        help="Review open orders and, where permitted, update their status.",
    ),
    st.Page(
        _require_authentication(history_page),
        title="Order history",
        icon=":material/history:",
        url_path="order-history",
        help="Review completed, cancelled, and in-progress order history.",
    ),
    st.Page(
        _require_authentication(manage_users_page),
        title="Users",
        icon=":material/manage_accounts:",
        url_path="users",
        visibility="visible" if is_admin else "hidden",
        help="Provision staff accounts and manage account access.",
    ),
    st.Page(
        _require_authentication(reports_page),
        title="Reports",
        icon=":material/assessment:",
        url_path="reports",
        visibility="visible" if is_admin else "hidden",
        help="Review order totals and status summaries.",
    ),
    st.Page(
        _require_authentication(about_page),
        title="About",
        icon=":material/info:",
        url_path="about",
        help="Learn how WRaDS handles refills, delivery, and containers.",
    ),
    st.Page(
        _require_authentication(logout_page),
        title="Log out",
        icon=":material/logout:",
        url_path="logout",
        help="End this session and return to sign in.",
    ),
    st.Page(
        _require_authentication(dashboard_page),
        title="Account access",
        url_path="account",
        visibility="hidden",
    ),
]
navigation = st.navigation(
    {"Workspace": page_specs},
    position="sidebar" if user is not None else "hidden",
)
if user is not None:
    with st.sidebar:
        st.caption(f"Signed in as **{user['name']}**")
        st.badge(user["role"])
show_confirmation_dialog()
show_action_notice()
navigation.run()
