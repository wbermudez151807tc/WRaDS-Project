#[PURPOSE] Send password-reset codes through SMTP using Streamlit secrets or environment variables.
#[SECTION] Standard-library imports for environment access and email construction.
import os
import smtplib
from email.message import EmailMessage

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


#[PURPOSE] Identify SMTP or sender configuration problems separately from delivery failures.
class EmailConfigurationError(RuntimeError):
    pass


#[PURPOSE] Build and send a password-reset email to the supplied recipient.
def send_password_reset_code(recipient: str, code: str) -> None:
    #[CONFIG] Prefer Streamlit secrets, then fall back to WRADS_SMTP_* environment variables.
    try:
        settings = st.secrets.get("email", {})
    except StreamlitSecretNotFoundError:
        settings = {}

    host = settings.get("host") or os.getenv("WRADS_SMTP_HOST")
    port = int(settings.get("port") or os.getenv("WRADS_SMTP_PORT", "587"))
    username = settings.get("username") or os.getenv("WRADS_SMTP_USERNAME")
    password = settings.get("password") or os.getenv("WRADS_SMTP_PASSWORD")
    sender = settings.get("from_email") or os.getenv("WRADS_SMTP_FROM")
    use_ssl = settings.get("use_ssl", False)
    if "use_ssl" not in settings:
        use_ssl = os.getenv("WRADS_SMTP_USE_SSL", "false").lower() == "true"
    use_tls = settings.get("use_tls", True)
    if "use_tls" not in settings:
        use_tls = os.getenv("WRADS_SMTP_USE_TLS", "true").lower() == "true"

    #[VALIDATION] Require a host and sender, and prevent conflicting SMTP security modes.
    if not host or not sender:
        raise EmailConfigurationError(
            "Email delivery is not configured. Set the [email] Streamlit secrets."
        )
    if bool(username) != bool(password):
        raise EmailConfigurationError(
            "Configure both email username and password, or neither."
        )
    if use_ssl and use_tls:
        raise EmailConfigurationError("Choose SMTP SSL or STARTTLS, not both.")

    #[MESSAGE] Create an email with a subject, sender, recipient, code, and expiration notice.
    message = EmailMessage()
    message["Subject"] = "Your WRaDS password reset code"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"Your WRaDS password reset code is {code}.\n\n"
        "It expires in 10 minutes and can only be used once. "
        "If you did not request this change, you can ignore this email."
    )

    #[FLOW] Use SMTP_SSL directly when SSL is enabled.
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=15) as server:
            if username:
                server.login(username, password)
            server.send_message(message)
        return

    #[FLOW] Otherwise connect with SMTP and optionally upgrade the connection with STARTTLS.
    with smtplib.SMTP(host, port, timeout=15) as server:
        server.ehlo()
        if use_tls:
            server.starttls()
            server.ehlo()
        if username:
            server.login(username, password)
        server.send_message(message)
