"""Sign-in form."""

import streamlit as st

from shared.database import authenticate_user


def render_sign_in(dashboard_page_spec) -> None:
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
