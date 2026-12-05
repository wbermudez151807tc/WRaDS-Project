"""Request and complete a one-time password reset."""

import logging
import smtplib

import streamlit as st

from shared.database import (
    create_password_reset,
    discard_password_reset,
    reset_password,
)
from shared.email import EmailConfigurationError, send_password_reset_code
from shared.ui_helpers import request_confirmation


LOGGER = logging.getLogger(__name__)


def render_forgot_password() -> None:
    form_version = int(
        st.session_state.setdefault("forgot_password_form_version", 0)
    )
    st.subheader("Reset your password")
    st.caption(
        "Enter your account email. If it is registered, we will email a "
        "one-time code that expires in 10 minutes."
    )
    with st.form(f"request_reset_form_{form_version}"):
        reset_email = st.text_input(
            "Email address",
            key=f"reset_request_email_{form_version}",
            autocomplete="email",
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

    with st.form(f"complete_reset_form_{form_version}"):
        reset_email = st.text_input(
            "Account email",
            key=f"reset_complete_email_{form_version}",
            autocomplete="email",
        )
        code = st.text_input(
            "Six-digit code",
            max_chars=6,
            key=f"reset_code_{form_version}",
        )
        new_password = st.text_input(
            "New password (at least 12 characters)",
            type="password",
            max_chars=1024,
            key=f"reset_new_password_{form_version}",
            autocomplete="new-password",
        )
        confirmation = st.text_input(
            "Confirm new password",
            type="password",
            max_chars=1024,
            key=f"reset_confirm_password_{form_version}",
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
                    st.session_state["forgot_password_form_version"] = (
                        form_version + 1
                    )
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
