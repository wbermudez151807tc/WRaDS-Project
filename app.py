#[PURPOSE] Main Streamlit entry point for authentication, session control, and application navigation.
#[SECTION] Standard and Streamlit imports.
from collections.abc import Callable
import logging
import smtplib
import sqlite3

import streamlit as st

#[SECTION] Email and database helpers used by the entry point.
from auth_mail import EmailConfigurationError, send_password_reset_code
from db import (
    authenticate_user,
    create_customer,
    create_password_reset,
    discard_password_reset,
    get_user_by_id,
    init_db,
    reset_password,
)
#[SECTION] Page rendering functions supplied by the UI module.
from ui import (
    about_page,
    create_order_page,
    dashboard_page,
    history_page,
    logout_page,
    manage_users_page,
    pending_orders_page,
    reports_page,
    request_confirmation,
    show_action_notice,
    show_confirmation_dialog,
)

#[STATE] Module logger used to record password-email delivery failures.
LOGGER = logging.getLogger(__name__)

#[CONFIG] Configure the browser title, icon, layout, and database before rendering UI.
st.set_page_config(
    page_title="WRaDS | Water refilling and delivery",
    page_icon=":material/water_drop:",
    layout="wide",
)
init_db()

#[PURPOSE] Render sign-in, account creation, and password-reset views.
def render_authentication() -> None:
    #[UI] Render the authentication heading and available access modes.
    st.title("WRaDS")
    st.caption("Water refilling and delivery, made simple.")
    st.session_state.setdefault("auth_view", "Sign in")
    auth_view = st.segmented_control(
        "Account access",
        ["Sign in", "Create account", "Forgot password"],
        key="auth_view",
        label_visibility="collapsed",
    )
    if auth_view is None:
        auth_view = "Sign in"

    #[FLOW] Sign-in branch authenticates credentials and stores the active user ID.
    if auth_view == "Sign in":
        st.subheader("Welcome back")
        with st.form("sign_in_form"):
            email = st.text_input("Email address", autocomplete="email")
            password = st.text_input(
                "Password", type="password", autocomplete="current-password"
            )
            submitted = st.form_submit_button(
                "Sign in", type="primary", width="stretch"
            )
        if submitted:
            try:
                user = authenticate_user(email, password)
            except ValueError:
                user = None
            if user is None:
                st.error("Email or password is incorrect, or the account is inactive.")
            else:
                st.session_state["user_id"] = user["id"]
                st.switch_page(dashboard_page_spec)

    #[FLOW] Account-creation branch validates matching passwords and provisions a customer.
    elif auth_view == "Create account":
        st.subheader("Create a customer account")
        st.caption("Staff and Admin accounts are provisioned by an administrator.")
        with st.form("sign_up_form"):
            name = st.text_input("Full name", max_chars=120, autocomplete="name")
            email = st.text_input("Email address", autocomplete="email")
            password = st.text_input(
                "Password (at least 12 characters)",
                type="password",
                max_chars=1024,
                autocomplete="new-password"
            )
            confirmation = st.text_input(
                "Confirm password",
                type="password",
                max_chars=1024,
                autocomplete="new-password",
            )
            submitted = st.form_submit_button(
                "Create customer account", type="primary", width="stretch"
            )
        if submitted:
            if password != confirmation:
                st.error("The passwords do not match.")
            else:
                def create_customer_account() -> tuple[str, str]:
                    try:
                        create_customer(name, email, password)
                    except (ValueError, sqlite3.IntegrityError) as error:
                        message = (
                            "An account with that email already exists."
                            if isinstance(error, sqlite3.IntegrityError)
                            else str(error)
                        )
                        return "error", message
                    return (
                        "success",
                        "Your customer account is ready. Sign in to continue.",
                    )

                request_confirmation(
                    f"Create a customer account for {name} ({email})?",
                    create_customer_account,
                )

    #[FLOW] Password-reset branch requests and completes a one-time reset code.
    else:
        st.subheader("Reset your password")
        st.caption(
            "Enter your account email. If it is registered, we will email a "
            "one-time code that expires in 10 minutes."
        )
        with st.form("request_reset_form"):
            reset_email = st.text_input(
                "Email address", key="reset_request_email", autocomplete="email"
            )
            request_submitted = st.form_submit_button(
                "Send temporary code", width="stretch"
            )
        if request_submitted:
            def send_reset_code() -> tuple[str, str]:
                try:
                    code = create_password_reset(reset_email)
                    if code is not None:
                        try:
                            send_password_reset_code(reset_email.strip(), code)
                        except (
                            EmailConfigurationError,
                            OSError,
                            smtplib.SMTPException,
                            ValueError,
                        ):
                            discard_password_reset(reset_email)
                            LOGGER.exception("Could not deliver a password reset email.")
                            return (
                                "error",
                                "We could not send the reset email. Please contact "
                                "the system administrator.",
                            )
                except ValueError as error:
                    return "error", str(error)
                return (
                    "info",
                    "If the address is registered, a code has been sent. "
                    "Wait one minute before requesting another.",
                )

            request_confirmation(
                "Send a password reset code if this email belongs to an account?",
                send_reset_code,
            )

        with st.form("complete_reset_form"):
            reset_email = st.text_input(
                "Account email",
                key="reset_complete_email",
                autocomplete="email",
            )
            code = st.text_input("Six-digit code", max_chars=6)
            new_password = st.text_input(
                "New password (at least 12 characters)",
                type="password",
                max_chars=1024,
                autocomplete="new-password",
            )
            confirmation = st.text_input(
                "Confirm new password",
                type="password",
                max_chars=1024,
                autocomplete="new-password",
            )
            reset_submitted = st.form_submit_button(
                "Change password", type="primary", width="stretch"
            )
        if reset_submitted:
            if new_password != confirmation:
                st.error("The passwords do not match.")
            else:
                def change_password() -> tuple[str, str]:
                    try:
                        changed = reset_password(reset_email, code, new_password)
                    except ValueError as error:
                        return "error", str(error)
                    if changed:
                        return (
                            "success",
                            "Password changed. Sign in with your new password.",
                        )
                    return (
                        "error",
                        "The code is invalid, expired, or has already been used.",
                    )

                request_confirmation(
                    "Change the password for this account?",
                    change_password,
                )


#[PURPOSE] Wrap a page with authentication so signed-out users see the access form.
def _require_authentication(page: Callable[[], None]) -> Callable[[], None]:
    #[FLOW] Resolve the active user on every page render and protect the supplied page.
    def render_page() -> None:
        active_user_id = st.session_state.get("user_id")
        active_user = (
            get_user_by_id(active_user_id) if active_user_id is not None else None
        )
        if active_user is None:
            st.session_state.pop("user_id", None)
            render_authentication()
            return
        page()

    return render_page

#[SESSION] Resolve the current user and remove stale session state before navigation is built.
user_id = st.session_state.get("user_id")
user = get_user_by_id(user_id) if user_id is not None else None
if user is None:
    st.session_state.pop("user_id", None)

is_admin = user is not None and user["role"] == "Admin"

#[NAVIGATION] Define the dashboard as the default page and apply authentication to every page.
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