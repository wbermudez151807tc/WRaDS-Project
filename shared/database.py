#[PURPOSE] Centralize SQLite storage, authentication, password resets, account management, and order operations.
#[SECTION] Standard-library imports for hashing, time handling, context management, and file paths.
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import math
import os
import secrets
import sqlite3
from pathlib import Path
from typing import Generator

import pandas as pd


#[CONFIG] Resolve the SQLite database path from environment configuration or use the project database.
DB_PATH = Path(
    os.environ.get(
        "WRADS_DB_PATH",
        str(Path(__file__).resolve().parent.parent / "water_system.db"),
    )
)
#[SECURITY] Set password and reset-code hashing work factors and reset timing limits.
PASSWORD_ITERATIONS = 600_000
RESET_CODE_ITERATIONS = 200_000
RESET_CODE_TTL = timedelta(minutes=10)
RESET_REQUEST_COOLDOWN = timedelta(minutes=1)
MAX_RESET_ATTEMPTS = 5
#[VALIDATION] Define the account roles and order statuses accepted by the application.
ROLES = {"Customer", "Staff", "Admin"}
ORDER_STATUSES = {"Pending", "Out for Delivery", "Delivered", "Cancelled"}


#[DATABASE] Provide a transaction-safe SQLite connection for database operations.
@contextmanager
#[CONTEXT] Commit successful work, roll back exceptions, and always close the connection.
def get_conn() -> Generator[sqlite3.Connection, None, None]:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


#[TIME] Produce a timezone-aware UTC timestamp for security and audit records.
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


#[VALIDATION] Normalize and validate an email address before storage or lookup.
def _validate_email(email: str) -> str:
    normalized = email.strip().lower()
    local, separator, domain = normalized.partition("@")
    if (
        len(normalized) > 254
        or not separator
        or not local
        or not domain
        or normalized.count("@") != 1
        or any(character.isspace() for character in normalized)
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
    ):
        raise ValueError("Enter a valid email address.")
    return normalized


#[VALIDATION] Enforce minimum and maximum password lengths.
def _validate_password(password: str) -> None:
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")
    if len(password) > 1024:
        raise ValueError("Password must be 1024 characters or fewer.")


#[SECURITY] Derive a salted PBKDF2 digest for a password or reset code.
def _hash_secret(secret: str, *, iterations: int) -> tuple[str, str]:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt, iterations
    )
    return salt.hex(), digest.hex()


#[SECURITY] Encode a password with the configured PBKDF2 parameters for database storage.
def _password_hash(password: str) -> str:
    salt, digest = _hash_secret(password, iterations=PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt}${digest}"


#[SECURITY] Verify an encoded password using constant-time digest comparison.
def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt),
            int(iterations),
        ).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


#[MAPPING] Convert a database user row into the safe public fields used by the UI.
def _public_user(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
    }


#[DATABASE] Initialize tables, migrate older record columns, and create useful indexes.
def init_db() -> None:
    with get_conn() as conn:
        #[SCHEMA] Create the order table and add backward-compatible fulfillment columns.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT,
                customer_name TEXT,
                order_type TEXT,
                fulfillment TEXT NOT NULL DEFAULT 'Pickup / Walk-in',
                water_type TEXT,
                gallons INTEGER,
                delivery_distance_m INTEGER NOT NULL DEFAULT 0,
                containers_borrowed INTEGER,
                containers_returned INTEGER,
                amount REAL,
                peso_effect REAL,
                status TEXT,
                created_at TEXT,
                customer_user_id INTEGER,
                created_by_user_id INTEGER
            )
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(records)")}
        migrations = {
            "fulfillment": (
                "ALTER TABLE records ADD COLUMN fulfillment TEXT NOT NULL "
                "DEFAULT 'Pickup / Walk-in'"
            ),
            "delivery_distance_m": (
                "ALTER TABLE records ADD COLUMN delivery_distance_m INTEGER "
                "NOT NULL DEFAULT 0"
            ),
            "customer_user_id": (
                "ALTER TABLE records ADD COLUMN customer_user_id INTEGER"
            ),
            "created_by_user_id": (
                "ALTER TABLE records ADD COLUMN created_by_user_id INTEGER"
            ),
        }
        for column, migration in migrations.items():
            if column not in columns:
                conn.execute(migration)
        conn.execute(
            "UPDATE records SET fulfillment = 'Delivery' "
            "WHERE order_type = 'Delivery' AND fulfillment = 'Pickup / Walk-in'"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('Customer', 'Staff', 'Admin')),
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS password_resets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                code_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                used_at TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS records_customer_user_id "
            "ON records(customer_user_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS password_resets_user_id "
            "ON password_resets(user_id)"
        )


#[ACCOUNT] Create a regular customer account.
def create_customer(name: str, email: str, password: str) -> int:
    return _create_user(name, email, password, "Customer")


#[ACCOUNT] Allow an administrator to provision Staff or Admin accounts.
def create_privileged_user(
    actor_id: int, name: str, email: str, password: str, role: str
) -> int:
    actor = get_user_by_id(actor_id)
    if actor is None or actor["role"] != "Admin":
        raise PermissionError("Only an administrator can create staff accounts.")
    if role not in {"Staff", "Admin"}:
        raise ValueError("Only Staff or Admin accounts can be provisioned here.")
    return _create_user(name, email, password, role)


#[ACCOUNT] Create the first administrator only when no administrator already exists.
def create_initial_admin(name: str, email: str, password: str) -> int:
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        admins = conn.execute(
            "SELECT COUNT(*) AS count FROM users WHERE role = 'Admin'"
        ).fetchone()["count"]
        if admins:
            raise PermissionError(
                "An administrator already exists; use the Admin user-management page."
            )
        normalized_email = _validate_email(email)
        _validate_password(password)
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ValueError("Enter a name between 1 and 120 characters.")
        cursor = conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role, created_at)
            VALUES (?, ?, ?, 'Admin', ?)
            """,
            (
                clean_name,
                normalized_email,
                _password_hash(password),
                _utc_now().isoformat(),
            ),
        )
        return int(cursor.lastrowid)


#[ACCOUNT] Validate and insert a user with the requested role.
def _create_user(name: str, email: str, password: str, role: str) -> int:
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValueError("Enter a name between 1 and 120 characters.")
    normalized_email = _validate_email(email)
    _validate_password(password)
    if role not in ROLES:
        raise ValueError("Choose a valid account role.")
    with get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                clean_name,
                normalized_email,
                _password_hash(password),
                role,
                _utc_now().isoformat(),
            ),
        )
        return int(cursor.lastrowid)


#[AUTHENTICATION] Authenticate an active normalized email and password combination.
def authenticate_user(email: str, password: str) -> dict | None:
    normalized_email = _validate_email(email)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ? AND is_active = 1",
            (normalized_email,),
        ).fetchone()
    if row is None or not _verify_password(password, row["password_hash"]):
        return None
    return _public_user(row)


#[ACCOUNT] Look up an active public user profile by database ID.
def get_user_by_id(user_id: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ? AND is_active = 1", (user_id,)
        ).fetchone()
    return _public_user(row)


#[ACCOUNT] Return all accounts and linked-order counts to an administrator.
def list_users(actor_id: int) -> pd.DataFrame:
    actor = get_user_by_id(actor_id)
    if actor is None or actor["role"] != "Admin":
        raise PermissionError("Only administrators can view accounts.")
    with get_conn() as conn:
        return pd.read_sql_query(
            """
            SELECT id, name, email, role, is_active, created_at,
                   (
                       SELECT COUNT(*) FROM records
                       WHERE records.customer_user_id = users.id
                          OR records.created_by_user_id = users.id
                   ) AS linked_orders
            FROM users ORDER BY role, name
            """,
            conn,
        )


#[AUTHORIZATION] Confirm the current actor is an active administrator.
def _require_admin(conn: sqlite3.Connection, actor_id: int) -> sqlite3.Row:
    actor = conn.execute(
        "SELECT id, role FROM users WHERE id = ? AND is_active = 1", (actor_id,)
    ).fetchone()
    if actor is None or actor["role"] != "Admin":
        raise PermissionError("Only active administrators can manage records.")
    return actor


#[ACCOUNT] Validate and update account details, role, activity, and optional password.
def update_user_details(
    actor_id: int,
    target_id: int,
    name: str,
    email: str,
    role: str,
    is_active: bool,
    new_password: str | None = None,
) -> None:
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 120:
        raise ValueError("Enter a name between 1 and 120 characters.")
    normalized_email = _validate_email(email)
    if role not in ROLES:
        raise ValueError("Choose a valid account role.")
    if not isinstance(is_active, bool):
        raise ValueError("Account active state must be enabled or disabled.")
    if new_password:
        _validate_password(new_password)

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_admin(conn, actor_id)
        target = conn.execute(
            "SELECT role, is_active FROM users WHERE id = ?", (target_id,)
        ).fetchone()
        if target is None:
            raise ValueError("The selected account no longer exists.")
        if actor_id == target_id and (role != "Admin" or not is_active):
            raise PermissionError("You cannot remove your own administrator access.")
        is_removing_admin = target["role"] == "Admin" and (
            role != "Admin" or not is_active
        )
        if is_removing_admin:
            admin_count = conn.execute(
                "SELECT COUNT(*) AS count FROM users "
                "WHERE role = 'Admin' AND is_active = 1"
            ).fetchone()["count"]
            if admin_count <= 1:
                raise PermissionError("The last active administrator cannot be removed.")
        password_hash = _password_hash(new_password) if new_password else None
        if password_hash is None:
            conn.execute(
                """
                UPDATE users
                SET name = ?, email = ?, role = ?, is_active = ?
                WHERE id = ?
                """,
                (clean_name, normalized_email, role, int(is_active), target_id),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET name = ?, email = ?, role = ?, is_active = ?,
                    password_hash = ?
                WHERE id = ?
                """,
                (
                    clean_name,
                    normalized_email,
                    role,
                    int(is_active),
                    password_hash,
                    target_id,
                ),
            )


#[ACCOUNT] Delete a selected account and its linked orders while protecting the final administrator.
def delete_user_account(actor_id: int, target_id: int) -> int:
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_admin(conn, actor_id)
        target = conn.execute(
            "SELECT role, is_active FROM users WHERE id = ?", (target_id,)
        ).fetchone()
        if target is None:
            raise ValueError("The selected account no longer exists.")
        if actor_id == target_id:
            raise PermissionError("You cannot delete your own administrator account.")
        if target["role"] == "Admin" and target["is_active"]:
            admin_count = conn.execute(
                "SELECT COUNT(*) AS count FROM users "
                "WHERE role = 'Admin' AND is_active = 1"
            ).fetchone()["count"]
            if admin_count <= 1:
                raise PermissionError("The last active administrator cannot be deleted.")
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (target_id,))
        deleted_orders = conn.execute(
            """
            DELETE FROM records
            WHERE customer_user_id = ? OR created_by_user_id = ?
            """,
            (target_id, target_id),
        ).rowcount
        conn.execute("DELETE FROM users WHERE id = ?", (target_id,))
    return deleted_orders


#[RESET] Create a short-lived one-time password-reset code for an active account.
def create_password_reset(email: str) -> str | None:
    normalized_email = _validate_email(email)
    now = _utc_now()
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt, digest = _hash_secret(code, iterations=RESET_CODE_ITERATIONS)
    with get_conn() as conn:
        user = conn.execute(
            "SELECT id FROM users WHERE email = ? AND is_active = 1",
            (normalized_email,),
        ).fetchone()
        if user is None:
            return None
        latest = conn.execute(
            """
            SELECT created_at FROM password_resets
            WHERE user_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (user["id"],),
        ).fetchone()
        if latest and now - datetime.fromisoformat(latest["created_at"]) < RESET_REQUEST_COOLDOWN:
            return None
        conn.execute(
            "DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL",
            (user["id"],),
        )
        conn.execute(
            """
            INSERT INTO password_resets
                (user_id, code_hash, salt, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                digest,
                salt,
                (now + RESET_CODE_TTL).isoformat(),
                now.isoformat(),
            ),
        )
    return code


#[RESET] Mark outstanding reset requests as used after email delivery fails.
def discard_password_reset(email: str) -> None:
    normalized_email = _validate_email(email)
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE password_resets SET used_at = ?
            WHERE used_at IS NULL AND user_id IN (
                SELECT id FROM users WHERE email = ?
            )
            """,
            (_utc_now().isoformat(), normalized_email),
        )


#[RESET] Validate a reset code and replace the account password if all checks pass.
def reset_password(email: str, code: str, new_password: str) -> bool:
    normalized_email = _validate_email(email)
    _validate_password(new_password)
    if len(code) != 6 or not code.isdigit():
        return False
    now = _utc_now()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT password_resets.id, password_resets.user_id,
                   password_resets.code_hash, password_resets.salt,
                   password_resets.expires_at, password_resets.attempts
            FROM password_resets
            JOIN users ON users.id = password_resets.user_id
            WHERE users.email = ? AND users.is_active = 1
                  AND password_resets.used_at IS NULL
            ORDER BY password_resets.id DESC LIMIT 1
            """,
            (normalized_email,),
        ).fetchone()
        if row is None or row["attempts"] >= MAX_RESET_ATTEMPTS:
            return False
        if datetime.fromisoformat(row["expires_at"]) <= now:
            conn.execute(
                "UPDATE password_resets SET used_at = ? WHERE id = ?",
                (now.isoformat(), row["id"]),
            )
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            code.encode("utf-8"),
            bytes.fromhex(row["salt"]),
            RESET_CODE_ITERATIONS,
        ).hex()
        if not hmac.compare_digest(actual, row["code_hash"]):
            conn.execute(
                "UPDATE password_resets SET attempts = attempts + 1 WHERE id = ?",
                (row["id"],),
            )
            return False
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (_password_hash(new_password), row["user_id"]),
        )
        conn.execute(
            "UPDATE password_resets SET used_at = ? WHERE id = ?",
            (now.isoformat(), row["id"]),
        )
    return True


#[ACCOUNT] Return active customer choices for staff and administrator order forms.
def list_customers(actor_id: int) -> pd.DataFrame:
    actor = get_user_by_id(actor_id)
    if actor is None or actor["role"] not in {"Staff", "Admin"}:
        raise PermissionError("Only staff can select customer accounts.")
    with get_conn() as conn:
        return pd.read_sql_query(
            """
            SELECT id, name, email FROM users
            WHERE role = 'Customer' AND is_active = 1
            ORDER BY name
            """,
            conn,
        )


#[ORDER] Persist a validated order and associate it with actor and customer users.
def save_record(
    *,
    actor_id: int,
    customer_user_id: int,
    customer_name: str,
    order_type: str,
    fulfillment: str,
    water_type: str,
    gallons: int,
    delivery_distance_m: int,
    containers_borrowed: int,
    containers_returned: int,
    amount: float,
    peso_effect: float,
    created_at: str,
) -> None:
    actor = get_user_by_id(actor_id)
    if actor is None:
        raise PermissionError("Sign in to create an order.")
    if actor["role"] == "Customer":
        if customer_user_id != actor_id or customer_name != actor["name"]:
            raise PermissionError("Customers can only create orders for themselves.")
    elif actor["role"] not in {"Staff", "Admin"}:
        raise PermissionError("Your account cannot create orders.")
    customer = get_user_by_id(customer_user_id)
    if customer is None or customer["role"] != "Customer":
        raise ValueError("Choose an active customer account.")
    if order_type not in {"Refill", "New Container"}:
        raise ValueError("Choose a valid order type.")
    if fulfillment not in {"Pickup / Walk-in", "Delivery"}:
        raise ValueError("Choose a valid fulfillment method.")
    if water_type not in {"Purified", "Mineral", "Alkaline"}:
        raise ValueError("Choose a valid water type.")
    if gallons < 1 or delivery_distance_m < 0:
        raise ValueError("Order quantities and delivery distance must be valid.")
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO records (
                role, customer_user_id, created_by_user_id, customer_name,
                order_type, fulfillment, water_type, gallons,
                delivery_distance_m, containers_borrowed, containers_returned,
                amount, peso_effect, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?)
            """,
            (
                actor["role"],
                customer_user_id,
                actor_id,
                customer["name"],
                order_type,
                fulfillment,
                water_type,
                gallons,
                delivery_distance_m,
                containers_borrowed,
                containers_returned,
                amount,
                peso_effect,
                created_at,
            ),
        )


#[DATA] Query orders visible to the signed-in role and return them newest first.
def load_records_for_user(user_id: int) -> pd.DataFrame:
    #[AUTHORIZATION] Customers see only their own orders; staff and admins see all orders.
    user = get_user_by_id(user_id)
    if user is None:
        raise PermissionError("Sign in to view orders.")
    query = "SELECT * FROM records"
    params: tuple[int, ...] = ()
    if user["role"] == "Customer":
        query += " WHERE customer_user_id = ?"
        params = (user_id,)
    elif user["role"] not in {"Staff", "Admin"}:
        raise PermissionError("Your account cannot view orders.")
    query += " ORDER BY id DESC"
    with get_conn() as conn:
        return pd.read_sql_query(query, conn, params=params)


#[ORDER] Return every order record to an authorized administrator.
def list_records_admin(actor_id: int) -> pd.DataFrame:
    with get_conn() as conn:
        _require_admin(conn, actor_id)
        return pd.read_sql_query(
            "SELECT * FROM records ORDER BY id DESC", conn
        )


#[ORDER] Validate and update all editable fields of an administrator-managed order.
def update_record_admin(
    actor_id: int,
    record_id: int,
    customer_user_id: int | None,
    customer_name: str,
    order_type: str,
    fulfillment: str,
    water_type: str,
    gallons: int,
    delivery_distance_m: int,
    containers_borrowed: int,
    containers_returned: int,
    amount: float,
    peso_effect: float,
    status: str,
    created_at: str,
) -> None:
    clean_customer_name = customer_name.strip()
    if not clean_customer_name or len(clean_customer_name) > 120:
        raise ValueError("Enter a customer name between 1 and 120 characters.")
    if order_type not in {"Refill", "New Container"}:
        raise ValueError("Choose a valid order type.")
    if fulfillment not in {"Pickup / Walk-in", "Delivery"}:
        raise ValueError("Choose a valid fulfillment method.")
    if water_type not in {"Purified", "Mineral", "Alkaline"}:
        raise ValueError("Choose a valid water type.")
    if status not in ORDER_STATUSES:
        raise ValueError("Choose a valid order status.")
    if (
        not isinstance(gallons, int)
        or not isinstance(delivery_distance_m, int)
        or not isinstance(containers_borrowed, int)
        or not isinstance(containers_returned, int)
        or gallons < 1
        or delivery_distance_m < 0
        or containers_borrowed < 0
        or containers_returned < 0
    ):
        raise ValueError("Order quantities and delivery distance must be valid.")
    try:
        amount_value = float(amount)
        peso_effect_value = float(peso_effect)
        clean_created_at = created_at.strip()
        datetime.fromisoformat(clean_created_at)
    except (AttributeError, TypeError, ValueError) as error:
        raise ValueError("Enter valid order amounts and an ISO-format date/time.") from error
    if (
        not math.isfinite(amount_value)
        or amount_value < 0
        or not math.isfinite(peso_effect_value)
    ):
        raise ValueError("Order amounts must be finite and the order amount cannot be negative.")

    #[DATABASE] Run the update inside an explicit transaction with administrator authorization.
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_admin(conn, actor_id)
        record = conn.execute(
            "SELECT id FROM records WHERE id = ?", (record_id,)
        ).fetchone()
        if record is None:
            raise ValueError("The selected order no longer exists.")
        if customer_user_id is not None:
            customer = conn.execute(
                "SELECT id FROM users WHERE id = ? AND role = 'Customer'",
                (customer_user_id,),
            ).fetchone()
            if customer is None:
                raise ValueError("Choose a valid customer account or unassigned order.")
        conn.execute(
            """
            UPDATE records
            SET customer_user_id = ?, customer_name = ?, order_type = ?,
                fulfillment = ?, water_type = ?, gallons = ?,
                delivery_distance_m = ?, containers_borrowed = ?,
                containers_returned = ?, amount = ?, peso_effect = ?,
                status = ?, created_at = ?
            WHERE id = ?
            """,
            (
                customer_user_id,
                clean_customer_name,
                order_type,
                fulfillment,
                water_type,
                gallons,
                delivery_distance_m,
                containers_borrowed,
                containers_returned,
                amount_value,
                peso_effect_value,
                status,
                clean_created_at,
                record_id,
            ),
        )

#[ORDER] Delete a selected order only when the acting user is an administrator.
def delete_record_admin(actor_id: int, record_id: int) -> bool:
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_admin(conn, actor_id)
        cursor = conn.execute("DELETE FROM records WHERE id = ?", (record_id,))
        return cursor.rowcount == 1


#[ORDER] Apply a status change with customer cancellation restrictions or staff/admin access.
def update_record_status(actor_id: int, record_id: int, status: str) -> bool:
    if status not in ORDER_STATUSES:
        raise ValueError("Choose a valid order status.")
    actor = get_user_by_id(actor_id)
    if actor is None:
        raise PermissionError("Sign in to update orders.")
    with get_conn() as conn:
        if actor["role"] == "Customer":
            if status != "Cancelled":
                raise PermissionError("Customers may only cancel pending orders.")
            cursor = conn.execute(
                """
                UPDATE records SET status = ?
                WHERE id = ? AND customer_user_id = ? AND status = 'Pending'
                """,
                (status, record_id, actor_id),
            )
        elif actor["role"] == "Staff":
            cursor = conn.execute(
                """
                UPDATE records SET status = ?
                WHERE id = ?
                  AND EXISTS (
                      SELECT 1 FROM users
                      WHERE users.id = records.customer_user_id
                        AND users.role = 'Customer'
                  )
                """,
                (status, record_id),
            )
        elif actor["role"] == "Admin":
            cursor = conn.execute(
                "UPDATE records SET status = ? WHERE id = ?",
                (status, record_id),
            )
        else:
            raise PermissionError("Your account cannot update orders.")
        return cursor.rowcount == 1


#[COMPATIBILITY] Load every order for scripts outside the role-scoped Streamlit pages.
def load_records() -> pd.DataFrame:
    """Compatibility helper for local scripts; app pages must use role-scoped queries."""
    with get_conn() as conn:
        return pd.read_sql_query("SELECT * FROM records ORDER BY id DESC", conn)
