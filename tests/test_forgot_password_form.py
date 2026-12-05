import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest


class ForgotPasswordFormTests(unittest.TestCase):
    def test_successful_reset_renders_all_reset_fields_blank(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        app_source = f"""
import sys
from unittest.mock import patch
import streamlit as st

sys.path.insert(0, {str(project_root)!r})
import auth.forgot_password as page

def confirm(_message, action):
    action()
    st.rerun()

with patch.object(page, "reset_password", return_value=True):
    with patch.object(page, "request_confirmation", side_effect=confirm):
        page.render_forgot_password()
"""
        with tempfile.TemporaryDirectory() as directory:
            app_path = Path(directory) / "forgot_password_app.py"
            app_path.write_text(app_source, encoding="utf-8")
            app = AppTest.from_file(str(app_path)).run(timeout=30)

            app.text_input(key="reset_complete_email_0").set_value(
                "customer@example.com"
            )
            app.text_input(key="reset_code_0").set_value("123456")
            app.text_input(key="reset_new_password_0").set_value(
                "a long new password"
            )
            app.text_input(key="reset_confirm_password_0").set_value(
                "a long new password"
            )
            next(
                button for button in app.button if button.label == "Change password"
            ).click().run(timeout=30)

            self.assertFalse(
                app.exception,
                [str(error.value) for error in app.exception],
            )
            for key in (
                "reset_request_email_1",
                "reset_complete_email_1",
                "reset_code_1",
                "reset_new_password_1",
                "reset_confirm_password_1",
            ):
                self.assertEqual(app.text_input(key=key).value, "", key)
