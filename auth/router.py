"""Select the sign-in, account-creation, or password-reset view."""

import streamlit as st

from auth.create_account import render_create_account
from auth.forgot_password import render_forgot_password
from auth.sign_in import render_sign_in


def render_authentication(dashboard_page_spec) -> None:
    st.title("WRaDS")
    st.caption("Water refilling and delivery, made simple.")
    st.session_state.setdefault("auth_view", "Sign in")
    auth_view = st.segmented_control(
        "Account access",
        ["Sign in", "Create account", "Forgot password"],
        key="auth_view",
        label_visibility="collapsed",
    )
    if auth_view == "Create account":
        render_create_account()
    elif auth_view == "Forgot password":
        render_forgot_password()
    else:
        render_sign_in(dashboard_page_spec)
