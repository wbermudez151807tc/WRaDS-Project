"""Log-out page."""

import streamlit as st

from shared.ui_helpers import request_confirmation


def logout_page() -> None:
    def logout() -> tuple[str, str]:
        st.session_state.pop("user_id", None)
        return "success", "You have been logged out."

    st.title("Log out", icon=":material/logout:")
    st.warning("Confirm that you want to end your WRaDS session.")
    if st.button("Log out", type="primary"):
        request_confirmation("Log out of WRaDS?", logout)
