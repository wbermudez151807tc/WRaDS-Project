"""Public customer account-creation form."""

import sqlite3

import streamlit as st

from shared.database import create_customer
from shared.ui_helpers import request_confirmation


def render_create_account() -> None:
    st.subheader("Create a customer account")
    st.caption("Staff and Admin accounts are provisioned by an administrator.")
    with st.form("sign_up_form"):
        name = st.text_input("Full name", max_chars=120, autocomplete="name")
        email = st.text_input("Email address", autocomplete="email")
        password = st.text_input(
            "Password (at least 12 characters)",
            type="password",
            max_chars=1024,
            autocomplete="new-password",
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
