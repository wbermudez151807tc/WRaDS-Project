# WRaDS

WRaDS is a web app for managing water refills, container deposits, and
deliveries. It has three account roles:

- **Customer** — creates and reviews their own orders.
- **Staff** — processes eligible customer orders.
- **Admin** — manages accounts and can view reports.

This guide explains how to set up and run WRaDS on Windows. The commands use
PowerShell and do not require activating the Python environment.

## What you need

- Windows 10 or later.
- Python 3.10 or later. Download it from
  [python.org](https://www.python.org/downloads/windows/). During setup, enable
  **Add Python to PATH**.
- An internet connection for the first-time package installation and, if
  enabled, password-reset email and delivery route lookup.

## How the project is organized

- `app.py` starts the app and connects each page to the sidebar.
- `auth\` contains sign-in, customer account creation, and password reset.
- `sections\` contains the separate pages shown in the workspace menu.
- `shared\` contains the database, email, constants, and shared page helpers.
- `delivery_location.py` handles delivery distance and route lookup.
- `provision_admin.py` creates the first Admin account.
- `tests\` contains automated checks for key app behavior.

This layout keeps related features together. For example, a change to the
password-reset form belongs in `auth\forgot_password.py`, while common database
operations belong in `shared\database.py`.

## 1. Open the project folder

Open PowerShell and change to the folder that contains `app.py`. For example:

```powershell
cd "C:\path\to\WRaDS Project"
```

Check that you are in the right folder:

```powershell
Get-ChildItem app.py
```

If PowerShell says it cannot find `app.py`, change to the folder where you
saved or cloned the project.

## 2. Create a private Python environment

A virtual environment keeps this app's Python packages separate from other
projects on your computer. Create it once:

```powershell
py -m venv .venv
```

If `py` is not recognized, use `python` instead:

```powershell
python -m venv .venv
```

If `.venv` already exists, you can skip this step. The next commands use the
environment directly, so PowerShell script-activation settings do not need to
be changed.

## 3. Install the app packages

Run these commands from the project folder:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` lists the app's packages, including Streamlit for the web
pages, Folium for the map, and Pandas for order tables and reports.

## 4. Create the first Admin account

WRaDS does not come with a default Admin login. Before signing in for the first
time, run:

```powershell
.\.venv\Scripts\python.exe provision_admin.py
```

Enter the Admin name and email address when asked. Enter a password with at
least 12 characters twice to confirm it. The password prompt does not show the
characters as you type; that is normal.

This command creates the local database if it does not exist and adds the first
Admin account. Run it only for the first Admin. After that, sign in and use the
**Users** page to add Staff or other Admin accounts.

## 5. Start WRaDS

Start the app from the project folder:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Keep this PowerShell window open while you use WRaDS. Streamlit prints a local
address, usually `http://localhost:8501`, and may open it in your browser. If
the browser does not open, copy that address into your browser yourself.

To stop the app, select the PowerShell window and press **Ctrl+C**.

## 6. Sign in and create accounts

1. Sign in with the Admin email and password created in Step 4.
2. Customers can choose **Create account** on the sign-in page. New public
   accounts have the Customer role.
3. To add Staff or another Admin, open **Users** and create the account there.
4. Use **Create order** to enter an order. Use the other pages to review
   pending orders, order history, and reports.

Only an Admin can manage accounts. Deleting a user also deletes orders linked
to that user, so check the confirmation details before approving a deletion.

## Optional: Set up password-reset email

You can run and use the app without email setup. Email is needed only for the
**Forgot password** feature.

1. Open the settings file. If it does not exist yet, Notepad will let you
   create it. The `.streamlit\secrets.toml` file is ignored by Git so your
   email password is not added to source control.

   ```powershell
   New-Item -ItemType Directory -Force .streamlit | Out-Null
   notepad .streamlit\secrets.toml
   ```

2. Enter the SMTP settings from your email provider. Replace the sample values
   below with your own settings:

   ```toml
   [email]
   host = "smtp.provider.example"
   port = 587
   username = "your-email-login"
   password = "your-email-app-password"
   from_email = "your-sender-address"
   use_tls = true
   use_ssl = false
   ```

   Use the host and port supplied by your provider. If your provider requires
   sign-in, enter both `username` and `password`. Some providers require an
   app-specific password instead of your normal email password. Use either
   STARTTLS (`use_tls = true`) or SSL (`use_ssl = true`), not both.

3. Save the file and restart WRaDS.

Reset codes are one-time codes that expire after 10 minutes. Never share a
reset code with another person. The real secrets file is excluded from Git;
do not commit it or paste its contents into an issue or chat.

## Data and privacy

- WRaDS creates `water_system.db` in the project folder. It holds account and
  order information and is kept on the computer running the app.
- Passwords are stored as salted, one-way hashes, not as readable passwords.
  The app cannot show a saved password; an Admin can set a new one instead.
- Names, email addresses, and order details are stored in the local database.
  SQLite does not encrypt this file automatically. Keep the computer and the
  database file protected, and make a safe backup before moving or replacing
  it.
- The database is excluded from Git. Do not upload it when sharing source code
  or asking for help.
- The local setup is intended for use on your own computer. Before making the
  app available to other computers or to the public internet, arrange secure
  hosting, HTTPS, access controls, and protected backups.

## Troubleshooting

### PowerShell says `py` or `python` is not recognized

Install Python 3.10 or later from python.org, select **Add Python to PATH**
during setup, then close and reopen PowerShell. Check again with:

```powershell
py --version
```

If `py` still does not work but `python --version` does, use `python` in the
virtual-environment creation command in Step 2.

### PowerShell cannot find `.venv\Scripts\python.exe`

Make sure PowerShell is in the project folder and complete Step 2. Check that
`.venv\Scripts\python.exe` exists:

```powershell
Test-Path .venv\Scripts\python.exe
```

The result should be `True`.

### The app says `No module named ...`

Install the packages using the project environment's Python:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Using `pip` from a different Python installation may install packages where
this app cannot find them.

### The browser does not open, or the page cannot be reached

Keep the Streamlit command running in PowerShell. Open the local address it
prints, usually `http://localhost:8501`. If that port is already in use, stop
the other app or start WRaDS on another port:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8502
```

Then open `http://localhost:8502`.

### I cannot sign in as Admin

Check that you completed Step 4 and use the same email address you entered
there. The password must match exactly. If the first Admin already exists,
do not keep rerunning the setup command; sign in or ask an existing Admin for
help.

### A password-reset email does not arrive

Email setup is optional. If you need password resets, check the SMTP settings
in `.streamlit\secrets.toml`, including the host, port, sender address, and
login details. Confirm that your provider allows SMTP and check your spam
folder. Make sure only one of `use_tls` and `use_ssl` is enabled, then restart
WRaDS after changing the file.

### The database is locked or orders are not saving

Close other WRaDS windows that are using the same database, then restart the
app. Do not delete `water_system.db` to try to fix the problem; deleting it
removes the saved accounts and orders. Make a backup and ask an Admin for help
if the issue continues.
