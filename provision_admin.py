#[PURPOSE] Provide a command-line bootstrap tool for creating the first administrator account.
#[SECTION] Imports for secure password entry, SQLite errors, process exit, and database helpers.
import getpass
import sqlite3
import sys

from shared.database import create_initial_admin, init_db


#[PURPOSE] Initialize the database and interactively create the sole initial administrator.
def main() -> int:
    #[INITIALIZE] Create database tables before validating the bootstrap request.
    init_db()
    #[INPUT] Collect and trim account details from the administrator.
    name = input("Administrator name: ").strip()
    email = input("Administrator email: ").strip()
    password = getpass.getpass("Administrator password (12+ characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    #[VALIDATION] Stop immediately when the two entered passwords do not match.
    if password != confirmation:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    #[DATABASE] Create the initial administrator and convert domain errors into CLI errors.
    try:
        create_initial_admin(name, email, password)
    except (ValueError, PermissionError, sqlite3.IntegrityError) as error:
        print(f"Could not provision administrator: {error}", file=sys.stderr)
        return 1
    #[SUCCESS] Tell the operator that login provisioning is complete.
    print("Administrator account created. Sign in to provision staff accounts.")
    return 0


#[ENTRY] Convert the function's integer result into the process exit status.
if __name__ == "__main__":
    raise SystemExit(main())
