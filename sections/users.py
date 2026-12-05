"""Administrator account and order-management page."""

import sqlite3

import streamlit as st

from shared.constants import WATER_PRICES
from shared.database import (
    create_privileged_user,
    delete_record_admin,
    delete_user_account,
    list_records_admin,
    list_users,
    update_record_admin,
    update_user_details,
)
from shared.ui_helpers import current_user, request_confirmation


def manage_users_page() -> None:
    user_id = st.session_state["user_id"]
    user = current_user(user_id)
    if user is None or user["role"] != "Admin":
        st.error("This page is available to administrators only.")
        st.stop()
    st.title("Users", icon=":material/manage_accounts:")
    st.caption(
        "Manage account details and order records. Public sign-up creates "
        "customer accounts only."
    )
    area = st.segmented_control(
        "Data to manage",
        ["Accounts", "Orders"],
        default="Accounts",
        key="admin_management_area",
    )
    if area == "Orders":
        _manage_order_records(user_id)
    else:
        _manage_user_accounts(user_id)


def _manage_user_accounts(user_id: int) -> None:
    notice = st.session_state.pop("account_management_notice", None)
    if notice:
        if notice["kind"] == "error":
            st.error(notice["message"])
        else:
            st.success(notice["message"])

    users = list_users(user_id)
    if users.empty:
        st.info("There are no accounts to manage.")
    else:
        st.subheader("Edit an account")
        st.caption(
            "Select a customer or staff account, change its details, then save. "
            "The account list below is read-only."
        )
        user_rows = users.to_dict(orient="records")
        user_by_id = {int(row["id"]): row for row in user_rows}
        target_id = st.selectbox(
            "Account to edit",
            list(user_by_id),
            format_func=lambda account_id: (
                f"{user_by_id[account_id]['name']} "
                f"({user_by_id[account_id]['email']}) — "
                f"{user_by_id[account_id]['role']}"
            ),
        )
        target = user_by_id[int(target_id)]
        password_epoch = st.session_state.get("account_password_epoch", 0)
        password_key = f"new_password_{target_id}_{password_epoch}"
        confirmation_key = f"confirm_new_password_{target_id}_{password_epoch}"
        with st.form(f"edit_account_{target_id}"):
            name = st.text_input(
                "Name",
                value=target["name"],
                key=f"edit_account_name_{target_id}",
                max_chars=120,
            )
            email = st.text_input(
                "Email",
                value=target["email"],
                key=f"edit_account_email_{target_id}",
            )
            role = st.selectbox(
                "Role",
                ["Customer", "Staff", "Admin"],
                index=["Customer", "Staff", "Admin"].index(target["role"]),
                key=f"edit_account_role_{target_id}",
            )
            is_active = st.checkbox(
                "Account is active",
                value=bool(target["is_active"]),
                key=f"edit_account_active_{target_id}",
            )
            new_password = st.text_input(
                "Set a new password (12+ characters; leave blank to keep current)",
                type="password",
                max_chars=1024,
                key=password_key,
            )
            confirmation = st.text_input(
                "Confirm new password",
                type="password",
                max_chars=1024,
                key=confirmation_key,
            )
            save_submitted = st.form_submit_button("Save account changes")

        if save_submitted:
            if new_password != confirmation:
                notice = {"kind": "error", "message": "The passwords do not match."}
            else:
                def save_account_changes() -> tuple[str, str]:
                    try:
                        update_user_details(
                            user_id,
                            int(target_id),
                            name,
                            email,
                            role,
                            is_active,
                            new_password or None,
                        )
                    except sqlite3.IntegrityError:
                        return "error", "An account with that email already exists."
                    except (PermissionError, ValueError) as error:
                        return "error", str(error)
                    st.session_state["account_password_epoch"] = password_epoch + 1
                    return "success", "Account changes saved."

                request_confirmation(
                    f"Save the account changes for {target['email']}?",
                    save_account_changes,
                )
                return
            st.session_state["account_management_notice"] = notice
            st.rerun()

        if int(target_id) == user_id:
            st.warning("You cannot delete your own administrator account.")
        else:
            linked_orders = int(target["linked_orders"])
            st.subheader("Delete account")
            st.warning(
                f"This permanently deletes the account and all {linked_orders} linked "
                "orders. This cannot be undone."
            )
            if st.button(
                "Delete account and linked orders",
                key=f"delete_account_button_{target_id}",
            ):
                def delete_account() -> tuple[str, str]:
                    try:
                        deleted_orders = delete_user_account(user_id, int(target_id))
                    except (PermissionError, ValueError) as error:
                        return "error", str(error)
                    return (
                        "success",
                        f"Account deleted with {deleted_orders} linked orders.",
                    )

                request_confirmation(
                    f"Permanently delete {target['email']} and its "
                    f"{linked_orders} linked orders?",
                    delete_account,
                )

    st.subheader("Provision a staff account")
    with st.form("provision_user_form"):
        name = st.text_input("Full name", max_chars=120)
        email = st.text_input("Email address")
        role = st.selectbox("Role", ["Staff", "Admin"])
        password = st.text_input(
            "Temporary password (at least 12 characters)",
            type="password",
            max_chars=1024,
        )
        confirmation = st.text_input(
            "Confirm temporary password", type="password", max_chars=1024
        )
        submitted = st.form_submit_button("Create account")
    if submitted:
        if password != confirmation:
            st.error("The passwords do not match.")
        else:
            def create_account() -> tuple[str, str]:
                try:
                    create_privileged_user(user_id, name, email, password, role)
                except (PermissionError, ValueError, sqlite3.IntegrityError) as error:
                    message = (
                        "An account with that email already exists."
                        if isinstance(error, sqlite3.IntegrityError)
                        else str(error)
                    )
                    return "error", message
                return "success", f"{role} account created."

            request_confirmation(
                f"Create a {role} account for {name} ({email})?",
                create_account,
            )

    st.subheader("Account list")
    st.caption("View-only list. Use the edit form above to modify account details.")
    st.dataframe(
        users,
        width="stretch",
        hide_index=True,
        alt="User accounts, roles, active status, and linked order counts",
        column_config={
            "id": st.column_config.NumberColumn("Account #", format="%d"),
            "name": "Name",
            "email": "Email",
            "role": "Role",
            "is_active": st.column_config.CheckboxColumn("Active"),
            "created_at": "Created",
            "linked_orders": st.column_config.NumberColumn(
                "Linked orders", format="%d"
            ),
        },
    )


def _manage_order_records(user_id: int) -> None:
    records = list_records_admin(user_id)
    if records.empty:
        st.info("There are no order records to manage.")
        return
    st.caption(
        "Order details are editable below. Record IDs and creator/audit metadata "
        "are read-only; deleting a customer account also deletes its linked orders."
    )
    st.dataframe(
        records,
        width="stretch",
        hide_index=True,
        alt="Order records available for administrator editing",
    )

    rows = records.to_dict(orient="records")
    record_by_id = {int(row["id"]): row for row in rows}
    st.subheader("Edit an order")
    record_id = st.selectbox(
        "Order record",
        list(record_by_id),
        format_func=lambda order_id: (
            f"#{order_id} — {record_by_id[order_id]['customer_name']} "
            f"({record_by_id[order_id]['status'] or 'No status'})"
        ),
    )
    record = record_by_id[int(record_id)]
    users = list_users(user_id)
    customer_options: list[dict | None] = [None]
    customer_options.extend(
        users.loc[users["role"] == "Customer"].to_dict(orient="records")
    )
    current_customer_index = next(
        (
            index
            for index, customer in enumerate(customer_options)
            if customer is not None
            and customer["id"] == record["customer_user_id"]
        ),
        0,
    )
    statuses = ["Pending", "Out for Delivery", "Delivered", "Cancelled"]
    current_status = record["status"]
    if current_status not in statuses:
        statuses.insert(0, current_status or "Pending")
        current_status = statuses[0]
    status_index = statuses.index(current_status)
    created_at = record["created_at"]
    with st.form(f"edit_order_{record_id}"):
        customer = st.selectbox(
            "Linked customer account",
            customer_options,
            index=current_customer_index,
            format_func=lambda item: (
                "Unassigned / historical order"
                if item is None
                else f"{item['name']} ({item['email']})"
                + ("" if item["is_active"] else " — inactive")
            ),
            key=f"order_customer_{record_id}",
        )
        customer_name = st.text_input(
            "Customer name",
            value=record["customer_name"] or "",
            key=f"order_customer_name_{record_id}",
            max_chars=120,
        )
        order_type = st.selectbox(
            "Order type",
            ["Refill", "New Container"],
            index=["Refill", "New Container"].index(
                record["order_type"]
                if record["order_type"] in {"Refill", "New Container"}
                else "Refill"
            ),
            key=f"order_type_{record_id}",
        )
        fulfillment = st.selectbox(
            "Fulfillment",
            ["Pickup / Walk-in", "Delivery"],
            index=(
                ["Pickup / Walk-in", "Delivery"].index(record["fulfillment"])
                if record["fulfillment"] in {"Pickup / Walk-in", "Delivery"}
                else 0
            ),
            key=f"order_fulfillment_{record_id}",
        )
        water_type = st.selectbox(
            "Water type",
            list(WATER_PRICES),
            index=(
                list(WATER_PRICES).index(record["water_type"])
                if record["water_type"] in WATER_PRICES
                else 0
            ),
            key=f"order_water_type_{record_id}",
        )
        gallons = st.number_input(
            "Gallons / jugs",
            min_value=1,
            value=max(1, int(record["gallons"] or 1)),
            step=1,
            key=f"order_gallons_{record_id}",
        )
        distance = st.number_input(
            "Delivery distance in meters",
            min_value=0,
            value=max(0, int(record["delivery_distance_m"] or 0)),
            step=100,
            key=f"order_distance_{record_id}",
        )
        containers_borrowed = st.number_input(
            "Containers borrowed",
            min_value=0,
            value=max(0, int(record["containers_borrowed"] or 0)),
            step=1,
            key=f"order_borrowed_{record_id}",
        )
        containers_returned = st.number_input(
            "Containers returned",
            min_value=0,
            value=max(0, int(record["containers_returned"] or 0)),
            step=1,
            key=f"order_returned_{record_id}",
        )
        amount = st.number_input(
            "Order amount",
            min_value=0.0,
            value=max(0.0, float(record["amount"] or 0)),
            step=5.0,
            format="%.2f",
            key=f"order_amount_{record_id}",
        )
        peso_effect = st.number_input(
            "Container deposit / credit",
            value=float(record["peso_effect"] or 0),
            step=5.0,
            format="%.2f",
            key=f"order_peso_effect_{record_id}",
        )
        status = st.selectbox(
            "Status",
            statuses,
            index=status_index,
            key=f"order_status_{record_id}",
        )
        created_at = st.text_input(
            "Created at (ISO date/time)",
            value=str(created_at or ""),
            key=f"order_created_at_{record_id}",
        )
        save_submitted = st.form_submit_button("Save order changes")
    if save_submitted:
        def save_order_changes() -> tuple[str, str]:
            try:
                update_record_admin(
                    actor_id=user_id,
                    record_id=int(record_id),
                    customer_user_id=int(customer["id"]) if customer else None,
                    customer_name=customer_name,
                    order_type=order_type,
                    fulfillment=fulfillment,
                    water_type=water_type,
                    gallons=int(gallons),
                    delivery_distance_m=int(distance),
                    containers_borrowed=int(containers_borrowed),
                    containers_returned=int(containers_returned),
                    amount=float(amount),
                    peso_effect=float(peso_effect),
                    status=status,
                    created_at=created_at,
                )
            except (PermissionError, ValueError) as error:
                return "error", str(error)
            return "success", "Order changes saved."

        request_confirmation(
            f"Save the changes to order #{record_id}?",
            save_order_changes,
        )

    st.subheader("Delete an order")
    if st.button("Delete order", key=f"delete_order_button_{record_id}"):
        def delete_order() -> tuple[str, str]:
            if delete_record_admin(user_id, int(record_id)):
                return "success", f"Order #{record_id} deleted."
            return "warning", "That order no longer exists."

        request_confirmation(
            f"Permanently delete order #{record_id}?",
            delete_order,
        )
