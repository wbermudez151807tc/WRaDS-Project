# WRaDS

WRaDS is a Streamlit water-refilling and delivery app with separate Customer,
Staff, and Admin access. Customers can only view their own orders; Staff can
process orders; Admins can also provision accounts and view reports.

## Run locally

Install Streamlit and pandas in your Python environment, then run:

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

The SQLite database is created as `water_system.db` beside the app. Existing
order records are preserved during the schema migration. Legacy records without
a customer account remain visible to Staff and Admin, but are not assigned to a
new Customer account.

## Create the first administrator

Before any admin account exists, run:

```powershell
.\.venv\Scripts\python.exe provision_admin.py
```

The password is entered through a hidden prompt. Once signed in, an Admin can
create Staff or additional Admin accounts from **Users**. Public sign-up only
creates Customer accounts.

The Admin **Users** page also supports editing account names, emails, roles,
active access, and setting a new password. Its **Orders** section can edit
order details or delete individual orders. Deleting a user permanently deletes
orders that belong to that user or were created by them. Account IDs, order IDs,
password hashes, and order creator/audit metadata are system-managed; passwords
can be replaced but never retrieved in plaintext.

## Configure password-reset email

Copy `.streamlit\secrets.toml.example` to `.streamlit\secrets.toml` and enter
your SMTP provider's settings. Keep the real secrets file private; it is
excluded from Git. Password-reset emails use a one-time six-digit code that
expires after 10 minutes. The app needs SMTP access to send reset codes.

`host`, `port`, and `from_email` are required. For authenticated SMTP, set both
`username` and `password`. Use `use_tls = true` for STARTTLS, or choose
`use_ssl = true` for an SSL connection (not both). If your provider needs an
app-specific password, use that instead of your normal account password.
